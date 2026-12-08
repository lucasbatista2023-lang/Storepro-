(function () {
  "use strict";
  const byId = (id) => document.getElementById(id);
  let latestBackup = null;
  let pendingPlan = null;

  function run(args, options = {}) {
    return cockpit.spawn(args, Object.assign({ err: "message", superuser: "require" }, options));
  }
  function status(message, isError = false) {
    const el = byId("backupStatus");
    if (el) {
      el.textContent = message;
      el.style.color = isError ? "#c9190b" : "";
    }
  }
  async function storageCall(request) {
    const out = await run(["/usr/local/sbin/storcore-storage-ops"], { stdin: JSON.stringify(request) });
    let result;
    try { result = JSON.parse(out); } catch (_) { throw new Error("Resposta inválida do helper de storage."); }
    if (result.error) throw new Error(result.error);
    return result;
  }
  async function refreshStorage() {
    try {
      const state = await storageCall({ action: "status" });
      byId("masterState").textContent = state.master_configured ? "Senha mestre configurada. Cada operação pedirá autenticação." : "Senha mestre ainda não configurada.";
      byId("masterSetup").hidden = state.master_configured;
      const disks = byId("diskSelect");
      disks.replaceChildren(new Option("Selecione um disco identificado por serial", ""));
      state.disks.forEach(d => {
        const label = `${d.path} · ${d.model || "modelo desconhecido"} · serial ${d.serial || "indisponível"} · ${Math.round(d.size_bytes / 1024 ** 3)} GiB`;
        disks.add(new Option(label, d.serial || ""));
      });
      const vgs = byId("vgSelect");
      vgs.replaceChildren(new Option("Selecione um grupo StorCore", ""));
      (state.vgs.report || []).flatMap(r => r.vg || []).filter(v => /^storcore_[a-f0-9]{10}$/.test(v.vg_name.trim())).forEach(v =>
        vgs.add(new Option(`${v.vg_name.trim()} · ${Number(v.vg_free).toFixed(1)} GiB livres`, v.vg_name.trim())));
      const portals = byId("portalSelect");
      portals.replaceChildren(new Option(state.portals.length ? "Selecione uma interface iSCSI isolada" : "Nenhuma interface iSCSI dedicada ativa", ""));
      state.portals.forEach(p => portals.add(new Option(`${p.address} · ${p.interface}`, p.address)));
      byId("disks").textContent = JSON.stringify(state.disks, null, 2);
    } catch (e) {
      byId("masterState").textContent = "Helper de operações indisponível: " + e.message;
    }
  }
  function showPlan(plan, kind) {
    pendingPlan = { ...plan, kind };
    byId("planDetails").textContent = JSON.stringify(plan.details, null, 2) + `\n\nPlano expira em ${plan.expires_in_seconds} segundos. A senha autoriza somente este plano.`;
    byId("confirmationPhrase").textContent = plan.confirmation;
    byId("confirmationInput").value = "";
    byId("masterPassword").value = "";
    byId("operationStatus").textContent = "";
    byId("operationReview").hidden = false;
    document.querySelectorAll(".grid > .card").forEach(card => { if (card.id !== "operationReview") card.classList.add("review-locked"); });
  }
  function clearPlan() {
    pendingPlan = null;
    byId("masterPassword").value = "";
    byId("chapPassword").value = "";
    byId("operationReview").hidden = true;
    document.querySelectorAll(".review-locked").forEach(card => card.classList.remove("review-locked"));
  }
  async function executePlan() {
    if (!pendingPlan) return;
    const button = byId("executePlan"); button.disabled = true;
    try {
      const request = { action: "execute", token: pendingPlan.token, plan_hash: pendingPlan.plan_hash,
        confirmation: byId("confirmationInput").value, master_password: byId("masterPassword").value };
      if (pendingPlan.kind === "lun") request.chap_password = byId("chapPassword").value;
      const result = await storageCall(request);
      byId("operationStatus").textContent = result.message;
      byId("masterPassword").value = ""; byId("chapPassword").value = "";
      clearPlan(); await refreshStorage();
    } catch (e) {
      byId("operationStatus").textContent = e.message;
    } finally {
      byId("masterPassword").value = ""; byId("chapPassword").value = "";
      button.disabled = false;
    }
  }
  async function refresh() {
    byId("refresh").disabled = true;
    const tasks = [
      cockpit.spawn(["bash", "-lc", "hostname; . /etc/os-release; echo \"$PRETTY_NAME\"; uname -r; uptime -p"], { err: "message" }).catch(e => "Indisponível: " + e.message),
      cockpit.spawn(["lsblk", "-o", "NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT,MODEL"], { err: "message" }).catch(e => "Indisponível: " + e.message),
      cockpit.spawn(["bash", "-lc", "lspci -nn | grep -Ei 'raid|sas|scsi|storage' || true"], { err: "message" }).catch(e => "Indisponível: " + e.message),
      cockpit.spawn(["ip", "-br", "addr"], { err: "message" }).catch(e => "Indisponível: " + e.message),
      cockpit.spawn(["bash", "-lc", "for s in cockpit.socket target.service r510-daily-backup.timer; do printf '%s: ' \"$s\"; systemctl is-active \"$s\" 2>/dev/null || true; done"], { err: "message" }).catch(e => "Indisponível: " + e.message)
    ];
    const values = await Promise.all(tasks);
    ["system", "disks", "controllers", "network", "services"].forEach((id, i) => byId(id).textContent = values[i]);
    byId("refresh").disabled = false;
  }

  async function createBackup(uploadAfter = false) {
    const encrypt = byId("encryptBackup").checked;
    status("Gerando backup de configuração...");
    byId("createBackup").disabled = true;
    byId("uploadDrive").disabled = true;
    try {
      const passphrase = encrypt ? byId("backupPassphrase").value : "";
      if (encrypt && !passphrase) throw new Error("Informe a senha para criptografar o backup.");
      const output = await run(["env", "R510_ENCRYPT=" + (encrypt ? "1" : "0"), "/usr/local/sbin/r510-export-config", "/var/lib/r510-storage/backups"],
        encrypt ? { stdin: passphrase + "\n" } : {});
      const match = output.match(/Exportação concluída:\s*(.+)/);
      if (!match) throw new Error("O script não retornou o caminho do backup. " + output);
      latestBackup = match[1].trim();
      status("Backup criado: " + latestBackup + ". Preparando download...");
      const bytes = await run(["cat", latestBackup], { binary: true, superuser: "require" });
      const blob = new Blob([bytes], { type: "application/octet-stream" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = latestBackup.split("/").pop();
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
      status("Backup gerado e download iniciado: " + latestBackup);
      if (uploadAfter) await uploadBackup(latestBackup);
    } catch (e) {
      status("Falha no backup: " + e.message, true);
    } finally {
      byId("createBackup").disabled = false;
      byId("uploadDrive").disabled = false;
    }
  }

  async function uploadBackup(path) {
    if (!path) {
      const out = await run(["bash", "-lc", "ls -1t /var/lib/r510-storage/backups/r510-config-* 2>/dev/null | head -n1"]);
      path = out.trim();
    }
    if (!path) throw new Error("Nenhum backup encontrado. Gere um backup primeiro.");
    status("Enviando backup criptografado ao Google Drive...");
    const out = await run(["/usr/local/sbin/r510-upload-gdrive", path]);
    status(out.trim() || "Upload para Google Drive concluído.");
  }

  async function stageRestore() {
    const file = byId("restoreFile").files[0];
    if (!file) { status("Selecione um arquivo de backup primeiro.", true); return; }
    status("Enviando e validando arquivo...");
    byId("stageRestore").disabled = true;
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      await run(["bash", "-lc", "cat > /var/lib/r510-storage/restore-upload.tmp && chmod 600 /var/lib/r510-storage/restore-upload.tmp"], {
        superuser: "require", stdin: bytes
      });
      const restorePass = byId("restorePassphrase").value;
      const isEncrypted = file.name.endsWith(".gpg");
      if (isEncrypted && !restorePass) throw new Error("Informe a senha do backup criptografado.");
      const out = await run(["/usr/local/sbin/r510-stage-restore", "/var/lib/r510-storage/restore-upload.tmp"],
        isEncrypted ? { stdin: restorePass + "\n" } : {});
      status(out.trim() || "Backup validado e preparado para revisão.");
    } catch (e) {
      status("Falha ao validar restauração: " + e.message, true);
    } finally {
      byId("stageRestore").disabled = false;
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    byId("refresh").addEventListener("click", refresh);
    byId("createBackup").addEventListener("click", () => createBackup(false));
    byId("uploadDrive").addEventListener("click", async () => {
      try {
        if (!latestBackup) {
          await createBackup(true);
        } else {
          await uploadBackup(latestBackup);
        }
      } catch (e) {
        status("Falha no envio: " + e.message, true);
      }
    });
    byId("stageRestore").addEventListener("click", stageRestore);
    byId("saveMaster").addEventListener("click", async () => {
      const button = byId("saveMaster"); button.disabled = true;
      try {
        await storageCall({ action: "setup_master", password: byId("masterNew").value, confirm: byId("masterNewConfirm").value });
        byId("masterNew").value = ""; byId("masterNewConfirm").value = ""; await refreshStorage();
      } catch (e) { byId("masterState").textContent = e.message; }
      finally { button.disabled = false; }
    });
    byId("planVg").addEventListener("click", async () => {
      try { showPlan(await storageCall({ action: "prepare_vg", serial: byId("diskSelect").value }), "vg"); }
      catch (e) { byId("operationStatus").textContent = e.message; byId("operationReview").hidden = false; }
    });
    byId("planLun").addEventListener("click", async () => {
      try { showPlan(await storageCall({ action: "prepare_lun", vg: byId("vgSelect").value,
        size_gib: Number(byId("lunSize").value), iqn: byId("targetIqn").value.trim(), initiator: byId("initiatorIqn").value.trim(),
        portal: byId("portalSelect").value, chap_user: byId("chapUser").value.trim() }), "lun"); }
      catch (e) { byId("operationStatus").textContent = e.message; byId("operationReview").hidden = false; }
    });
    byId("executePlan").addEventListener("click", executePlan);
    byId("cancelPlan").addEventListener("click", clearPlan);
    refresh();
    refreshStorage();
  });
})();
