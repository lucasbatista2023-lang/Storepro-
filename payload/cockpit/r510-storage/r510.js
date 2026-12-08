(function () {
  "use strict";
  const byId = (id) => document.getElementById(id);
  let latestBackup = null;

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
    refresh();
  });
})();
