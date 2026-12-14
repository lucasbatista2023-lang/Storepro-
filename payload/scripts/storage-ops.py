#!/usr/bin/env python3
"""Guarded StorCore storage operations; JSON protocol over stdin, fixed allowlist."""
import fcntl
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import time
from pathlib import Path

ETC = Path("/etc/r510-storage")
STATE = Path("/var/lib/r510-storage/ops")
PENDING = STATE / "pending"
MASTER = ETC / "master-password.json"
AUDIT = Path("/var/log/r510-storage/operations.jsonl")
LOCK = STATE / "lock"
TARGETCLI_HOME = Path("/var/lib/r510-storage/targetcli")
CONFIRMATIONS = {"vg": "CONFIRMO INICIALIZACAO DO DISCO SELECIONADO", "format_disk": "", "lun": "CONFIRMO LUN NA REDE ISCSI ISOLADA", "extend_lun": "CONFIRMO AUMENTO DE LUN", "portal": "ADICIONAR PORTAL ISCSI EM INTERFACE DEDICADA", "network": "APLICAR REDE", "tuning": "APLICAR TUNING", "raid_action": "CONFIRMO ACAO NA PERC", "raid_create": "CONFIRMO CRIACAO RAID"}
MEGACLI = Path("/opt/MegaRAID/MegaCli/MegaCli64")
MEGACLI_LIB = "/opt/MegaRAID/MegaCli/compat:/opt/MegaRAID/MegaCli"
CURRENT_ACTION = "unknown"


class Refused(Exception):
    pass


def command(args, stdin=None, timeout=30):
    tool = Path(str(args[0])).name if args else "unknown"
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}
    if tool == "targetcli":
        TARGETCLI_HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(TARGETCLI_HOME, 0o700)
        env["TARGETCLI_HOME"] = str(TARGETCLI_HOME)
    try:
        p = subprocess.run(args, input=stdin, text=True, capture_output=True,
                           timeout=timeout, check=False, env=env)
    except subprocess.TimeoutExpired:
        try: audit("system_command_failed", action=CURRENT_ACTION, tool=tool, failure="timeout")
        except Exception: pass
        raise Refused("Uma validação do sistema excedeu o tempo limite. Consulte o log administrativo, sem segredos.")
    except Exception as exc:
        try: audit("system_command_failed", action=CURRENT_ACTION, tool=tool, failure=type(exc).__name__)
        except Exception: pass
        raise Refused("Falha ao executar uma ferramenta do sistema; nenhuma saída foi confiável.")
    if p.returncode:
        try: audit("system_command_failed", action=CURRENT_ACTION, tool=tool, returncode=p.returncode)
        except Exception: pass
        raise Refused("Operação recusada por uma validação do sistema. Consulte o log administrativo, sem segredos.")
    return p.stdout


def audit(event, **fields):
    row = {"time": int(time.time()), "event": event, **fields}
    with AUDIT.open("a", encoding="utf-8") as f:
        os.chmod(AUDIT, 0o600)
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(row, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def disk_inventory():
    data = json.loads(command(["lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,SIZE,MODEL,SERIAL,WWN,FSTYPE,MOUNTPOINTS,PARTTYPE,PKNAME,RO,TRAN"]))
    result = []
    def walk(nodes, parent=None):
        for d in nodes:
            d["parent"] = parent
            result.append(d)
            walk(d.get("children") or [], d.get("path"))
    walk(data.get("blockdevices", []))
    return result


def devices():
    rows = disk_inventory()
    return [{"path": d.get("path"), "model": d.get("model") or "", "serial": d.get("serial") or "",
             "wwn": d.get("wwn") or "", "size_bytes": int(d.get("size") or 0), "type": d.get("type"),
             "filesystem": d.get("fstype") or "", "mounted": bool(d.get("mountpoints") and any(d["mountpoints"])),
             "has_children": bool(d.get("children")), "read_only": bool(d.get("ro")),
             "parent": d.get("parent") or ""} for d in rows if d.get("type") == "disk"]


def check_empty_disk(serial):
    matches = [d for d in devices() if d["serial"] == serial and serial]
    if len(matches) != 1:
        raise Refused("Disco não identificado de forma única por serial; operação bloqueada.")
    d = matches[0]
    if d["has_children"]:
        raise Refused("O disco contém partições ou volumes filhos; foi preservado e não pode virar grupo StorCore.")
    if d["mounted"]:
        raise Refused("O disco está montado; operação bloqueada para preservar os dados.")
    if d["read_only"] or not d["size_bytes"]:
        raise Refused("O disco está somente leitura ou tem tamanho inválido; operação bloqueada.")
    if not re.fullmatch(r"/dev/[A-Za-z0-9._/-]+", d["path"] or "") or "/../" in d["path"]:
        raise Refused("Caminho de dispositivo inválido.")
    if command(["wipefs", "--noheadings", "--output", "TYPE", d["path"]]).strip():
        raise Refused("Foram detectadas assinaturas no disco; operação bloqueada.")
    return d


def vg_disk_inventory():
    result = []
    for disk in devices():
        item = {**disk, "vg_eligible": False, "vg_reason": "Serial indisponível; não é possível identificar o disco com segurança."}
        if disk["serial"]:
            try:
                check_empty_disk(disk["serial"])
                item["vg_eligible"] = True
                item["vg_reason"] = "Disco sem partições, montagem ou assinaturas detectadas."
            except Refused as exc:
                item["vg_reason"] = str(exc)
        result.append(item)
    return result


def rescan_megaraid_bus():
    hosts = sorted(Path("/sys/class/scsi_host").glob("host*"))
    matched = []
    for host in hosts:
        try:
            if (host / "proc_name").read_text(encoding="utf-8").strip() == "megaraid_sas":
                matched.append(host)
        except OSError:
            continue
    if not matched:
        raise Refused("RAID criado, mas nenhum barramento megaraid_sas foi encontrado para nova detecção do Linux.")
    for host in matched:
        (host / "scan").write_text("- - -\n", encoding="ascii")
    command(["udevadm", "settle", "--timeout=30"], timeout=40)


def check_format_disk(serial):
    matches = [d for d in devices() if d["serial"] == serial and serial]
    if len(matches) != 1:
        raise Refused("Disco não identificado de forma única por serial; formatação bloqueada.")
    disk = matches[0]
    if disk["read_only"] or not disk["size_bytes"]:
        raise Refused("Disco somente leitura ou com tamanho inválido; formatação bloqueada.")
    if not re.fullmatch(r"/dev/[A-Za-z0-9._/-]+", disk["path"] or "") or "/../" in disk["path"]:
        raise Refused("Caminho do dispositivo inválido; formatação bloqueada.")
    rows = disk_inventory()
    descendants = {disk["path"]}
    changed = True
    while changed:
        changed = False
        for row in rows:
            if row.get("parent") in descendants and row.get("path") not in descendants:
                descendants.add(row["path"])
                changed = True
    members = [row for row in rows if row.get("path") in descendants]
    if any(mp for row in members for mp in (row.get("mountpoints") or []) if mp):
        raise Refused("Disco ou partição está montado; formatação bloqueada para proteger o sistema e os dados.")
    swaps = command(["swapon", "--show", "--noheadings", "--raw", "--output", "NAME"]).splitlines()
    if any(Path(s.strip()).resolve() == Path(p).resolve() for s in swaps for p in descendants if s.strip()):
        raise Refused("Disco ou partição está em uso como swap; formatação bloqueada.")
    pv_report = json.loads(command(["pvs", "--reportformat", "json", "-o", "pv_name"]))
    pvs = [row["pv_name"].strip() for report in pv_report.get("report", []) for row in report.get("pv", [])]
    if any(Path(pv).resolve() == Path(p).resolve() for pv in pvs for p in descendants):
        raise Refused("Disco ou partição pertence a um volume LVM; formatação bloqueada.")
    for path in descendants:
        holders = Path("/sys/class/block") / Path(path).name / "holders"
        try:
            if any(holders.iterdir()):
                raise Refused("Disco ou partição tem dispositivo ativo dependente; formatação bloqueada.")
        except FileNotFoundError:
            continue
    device_numbers = {os.stat(path).st_rdev for path in descendants}
    for fd in Path("/proc").glob("[0-9]*/fd/*"):
        try:
            opened = os.stat(fd)
            if stat.S_ISBLK(opened.st_mode) and opened.st_rdev in device_numbers:
                raise Refused("Disco ou partição está aberto por um processo; formatação bloqueada.")
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
    signatures = []
    for path in sorted(descendants):
        found = command(["wipefs", "--noheadings", "--output", "TYPE,OFFSET", path]).strip()
        if found:
            signatures.append({"dispositivo": path, "assinaturas": found})
    return disk, sorted(descendants), signatures


def format_inventory():
    result = []
    for disk in devices():
        item = {**disk, "format_eligible": False, "format_reason": "Serial indisponível; identidade insuficiente para uma operação destrutiva.", "signatures": []}
        if disk["serial"]:
            try:
                checked, members, signatures = check_format_disk(disk["serial"])
                item.update(format_eligible=True, format_reason="Sem montagem, swap, LVM ou dependências ativas; requer confirmação para apagar." if signatures else "Sem uso ativo detectado; a confirmação ainda será exigida.", signatures=signatures,
                            partitions=[{"path": row["path"], "size_bytes": int(row.get("size") or 0), "filesystem": row.get("fstype") or ""} for row in disk_inventory() if row.get("path") in members and row.get("path") != checked["path"]])
            except Refused as exc:
                item["format_reason"] = str(exc)
            except OSError:
                item["format_reason"] = "O dispositivo mudou durante o inventário; atualize e tente novamente."
        result.append(item)
    return result


def cache_disk_inventory(raid):
    result = []
    ssd_vds = raid.get("ssd_virtual_disks", []) if raid.get("available") else []
    for disk in devices():
        item = {**disk, "cache_eligible": False,
                "cache_reason": "O disco não foi identificado como um disco virtual PERC composto somente por um SSD.",
                "perc_vd_id": None, "ssd_slot": None}
        matches = [vd for vd in ssd_vds if abs(disk["size_bytes"] - vd["size_bytes"]) <= max(1024**3, int(vd["size_bytes"] * 0.01))]
        if len(matches) == 1:
            vd = matches[0]
            item.update(perc_vd_id=vd["id"], ssd_slot=vd["slot"])
            try:
                checked = check_empty_disk(disk["serial"])
                item["cache_eligible"] = True
                item["cache_reason"] = "SSD PERC em volume dedicado, vazio e sem uso ativo detectado."
                item["serial"] = checked["serial"]
            except Refused as exc:
                item["cache_reason"] = str(exc)
        result.append(item)
    return result


def master_verify(password):
    if not MASTER.exists():
        raise Refused("Configure a senha mestre antes de operações de storage.")
    data = read_json(MASTER)
    salt = bytes.fromhex(data["salt"])
    actual = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    good = hmac.compare_digest(actual.hex(), data["hash"])
    now = int(time.time())
    rate = read_json(STATE / "rate.json") if (STATE / "rate.json").exists() else {"failures": 0, "next": 0}
    if now < rate.get("next", 0):
        raise Refused("Aguarde antes de tentar novamente.")
    if not good:
        rate["failures"] = min(10, rate.get("failures", 0) + 1)
        rate["next"] = now + min(3600, 2 ** rate["failures"] * 5)
        atomic_json(STATE / "rate.json", rate, 0o600)
        raise Refused("Senha mestre inválida.")
    atomic_json(STATE / "rate.json", {"failures": 0, "next": 0}, 0o600)


def atomic_json(path, obj, mode=0o600):
    tmp = path.with_name("." + path.name + "." + secrets.token_hex(8))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def create_master(password, confirm):
    if MASTER.exists():
        raise Refused("Senha mestre já configurada. Redefinição pela interface não está disponível.")
    classes = sum(bool(re.search(pattern, password)) for pattern in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]"))
    if len(password) < 14 or classes < 3 or password != confirm:
        raise Refused("Use senha mestre com ao menos 14 caracteres, três classes de caracteres e confirmação correta.")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    atomic_json(MASTER, {"scheme": "scrypt-16384-8-1", "salt": salt.hex(), "hash": digest.hex()}, 0o600)
    audit("master_configured")
    return {"configured": True}


def make_plan(action, details, data):
    plan = {"action": action, "details": details, "created": int(time.time()), "expires": int(time.time()) + 300}
    digest = hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    token = secrets.token_urlsafe(32)
    atomic_json(PENDING / (token + ".json"), {"plan": plan, "hash": digest, "data": data}, 0o600)
    audit("plan_created", action=action, plan_hash=digest)
    confirmation = CONFIRMATIONS[action]
    if action in {"raid_action", "raid_create", "format_disk"}: confirmation = data["confirmation"]
    if action == "lun":
        if not data.get("initiator") and not data.get("chap_enabled", True): confirmation = "CRIAR LUN ABERTO SEM CHAP"
        elif not data.get("initiator"): confirmation = "CRIAR LUN SEM ACL IQN"
        elif not data.get("chap_enabled", True): confirmation = "CRIAR LUN ISCSI SEM CHAP"
    return {"token": token, "plan_hash": digest, "expires_in_seconds": 300, "confirmation": confirmation, "details": details}


def iscsi_portals():
    addrs = json.loads(command(["ip", "-j", "-4", "addr", "show", "up"]))
    routes = json.loads(command(["ip", "-j", "route", "show", "default"]))
    mgmt = {a.get("dev") for a in routes}
    ips = []
    for link in addrs:
        if link.get("ifname") in mgmt or link.get("operstate") != "UP":
            continue
        for info in link.get("addr_info", []):
            if info.get("family") == "inet" and not info.get("local", "").startswith("127."):
                ips.append({"interface": link["ifname"], "address": info["local"]})
    return ips


def iscsi_targets():
    root = Path("/sys/kernel/config/target/iscsi")
    targets = []
    if not root.is_dir(): return targets
    for target in sorted(p for p in root.iterdir() if p.is_dir() and p.name.startswith("iqn.")):
        portals = set()
        for portal in target.glob("tpgt_*/np/*"):
            if portal.is_dir() and portal.name.endswith(":3260"):
                portals.add(portal.name[:-len(":3260")])
        targets.append({"iqn": target.name, "portals": sorted(portals)})
    return targets


def managed_lun_inventory():
    """Expose only live StorCore LUNs whose active IQN mapping is persisted."""
    config_path = next((p for p in (Path("/etc/target/saveconfig.json"),
                                    Path("/etc/rtslib-fb-target/saveconfig.json")) if p.is_file()), None)
    if not config_path:
        return []
    try:
        saved = read_json(config_path)
    except Exception:
        return []
    targets = {row["iqn"] for row in iscsi_targets()}
    mappings = {}
    for obj in saved.get("storage_objects", []):
        name = str(obj.get("name", ""))
        if obj.get("plugin") == "block" and re.fullmatch(r"lun_[a-f0-9]{10}", name):
            mappings["/backstores/block/" + name] = name
    lvs = json.loads(command(["lvs", "--reportformat", "json", "--units", "g", "--nosuffix", "-o", "vg_name,lv_name,lv_size,lv_path"]))
    rows = {(r["vg_name"].strip(), r["lv_name"].strip()): r for rep in lvs.get("report", []) for r in rep.get("lv", [])}
    result = []
    for target in saved.get("targets", []):
        iqn = str(target.get("wwn", ""))
        if iqn not in targets or not re.fullmatch(r"iqn\.[0-9]{4}-[0-9]{2}\.[A-Za-z0-9.-]+:[A-Za-z0-9._:-]+", iqn):
            continue
        for tpg in target.get("tpgs", []):
            for lun in tpg.get("luns", []):
                backstore = str(lun.get("storage_object", ""))
                lv_name = mappings.get(backstore)
                if not lv_name:
                    continue
                found = [(vg, name, row) for (vg, name), row in rows.items() if name == lv_name and re.fullmatch(r"storcore_[a-f0-9]{8,16}", vg)]
                if len(found) != 1:
                    continue
                vg, name, row = found[0]
                try:
                    size_gib = float(row["lv_size"].strip())
                    lv_path = row["lv_path"].strip()
                except (KeyError, ValueError):
                    continue
                if size_gib > 0 and lv_path == f"/dev/{vg}/{name}":
                    result.append({"iqn": iqn, "vg": vg, "lv": name, "lv_path": lv_path, "size_gib": size_gib})
    return result


def megacli(args, timeout=30):
    if not MEGACLI.is_file(): raise Refused("Ferramenta MegaCLI não está instalada.")
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "LD_LIBRARY_PATH": MEGACLI_LIB}
    try:
        result = subprocess.run([str(MEGACLI), *args], text=True, capture_output=True, timeout=timeout, check=False, env=env)
    except subprocess.TimeoutExpired:
        raise Refused("A consulta da PERC excedeu o tempo limite.")
    output = (result.stdout or "") + (result.stderr or "")
    if result.returncode != 0 or not re.search(r"Exit Code:\s*0x00\b", output, re.I):
        raise Refused("A PERC não confirmou a resposta. Confira o inventário antes de tentar novamente; o StorCore não reenviará o comando automaticamente.")
    return output


def _cli_value(block, key):
    match = re.search(r"^\s*" + re.escape(key) + r"\s*:\s*(.*?)\s*$", block, re.M | re.I)
    return match.group(1) if match else ""


def raid_status():
    if not MEGACLI.is_file(): return {"available": False, "message": "MegaCLI não está instalada."}
    try:
        controller = megacli(["-AdpAllInfo", "-a0"])
        logical = megacli(["-LDInfo", "-Lall", "-a0"])
        physical = megacli(["-PDList", "-a0"])
        try: battery = megacli(["-AdpBbuCmd", "-GetBbuStatus", "-a0"])
        except Refused: battery = ""
        virtual_drives = []
        for block in re.split(r"(?=^Virtual Drive:\s*)", logical, flags=re.M):
            match = re.search(r"^Virtual Drive:\s*(\d+)", block, re.M)
            if not match: continue
            virtual_drives.append({"id": int(match.group(1)), "name": _cli_value(block, "Name"),
                "raid_level": _cli_value(block, "RAID Level"), "size": _cli_value(block, "Size"),
                "state": _cli_value(block, "State"), "drive_count": _cli_value(block, "Number Of Drives"),
                "cache": _cli_value(block, "Current Cache Policy")})
        physical_drives = []
        for block in re.split(r"(?=^Enclosure Device ID:\s*)", physical, flags=re.M):
            enclosure = _cli_value(block, "Enclosure Device ID")
            slot = _cli_value(block, "Slot Number")
            if not enclosure.isdigit() or not slot.isdigit(): continue
            inquiry = _cli_value(block, "Inquiry Data").split()
            physical_drives.append({"enclosure": int(enclosure), "slot": int(slot),
                "state": _cli_value(block, "Firmware state"),
                "model": " ".join(inquiry[:2]) if inquiry else "",
                "serial": inquiry[-1] if len(inquiry) > 2 else "",
                "wwn": _cli_value(block, "WWN"), "raw_size": _cli_value(block, "Raw Size"),
                "media_errors": _cli_value(block, "Media Error Count"),
                "other_errors": _cli_value(block, "Other Error Count"),
                "predictive_failures": _cli_value(block, "Predictive Failure Count"),
                "foreign_state": _cli_value(block, "Foreign State"),
                "temperature": _cli_value(block, "Drive Temperature"),
                "smart_alert": _cli_value(block, "Drive has flagged a S.M.A.R.T alert")})
        return {"available": True, "controller": {"model": _cli_value(controller, "Product Name"),
                "firmware": _cli_value(controller, "FW Package Build"), "battery": _cli_value(battery, "Battery State"),
                "cache": _cli_value(controller, "Current Cache Policy")},
                "virtual_drives": virtual_drives, "physical_drives": physical_drives,
                "message": "Inventário consultado. Novos arrays usam somente discos Unconfigured Good e exigem revisão; arrays existentes não são alterados por esta tela."}
    except Refused as exc:
        return {"available": False, "message": str(exc)}


def prepare_raid_action(req):
    action = str(req.get("raid_action", ""))
    if action not in {"locate_start", "locate_stop", "silence_alarm"}:
        raise Refused("Ação da PERC não permitida.")
    data = {"raid_action": action}
    if action != "silence_alarm":
        enclosure, slot = req.get("enclosure"), req.get("slot")
        if not isinstance(enclosure, int) or not isinstance(slot, int) or not 0 <= enclosure <= 255 or not 0 <= slot <= 255:
            raise Refused("Identificação do disco inválida.")
        state = raid_status()
        if not state.get("available") or not any(d["enclosure"] == enclosure and d["slot"] == slot for d in state["physical_drives"]):
            raise Refused("Disco não encontrado na PERC. Atualize o inventário; nada foi alterado.")
        data.update({"enclosure": enclosure, "slot": slot})
        phrase = ("LOCALIZAR DISCO " if action == "locate_start" else "PARAR LOCALIZADOR ") + f"{enclosure}:{slot}"
        label = "Iniciar LED localizador do disco" if action == "locate_start" else "Parar LED localizador do disco"
        impact = "Acende/apaga somente o LED de identificação do slot; não altera RAID, discos ou dados."
    else:
        phrase, label = "SILENCIAR ALARME DA PERC", "Silenciar alarme sonoro da controladora"
        impact = "Silencia o aviso sonoro atual. Não altera arrays, discos, cache, dados ou o estado do alerta."
    data["confirmation"] = phrase
    return make_plan("raid_action", {"Ação": label,
        "Disco": f"Enclosure {data['enclosure']} · slot {data['slot']}" if action != "silence_alarm" else "Não se aplica",
        "Impacto": impact, "Proteção": "Esta ação não cria, exclui ou reconfigura arrays nem altera dados."}, data)


def prepare_raid_create(req):
    level = str(req.get("raid_level", ""))
    minimum = {"0": 1, "1": 2, "5": 3, "6": 4, "10": 4}
    if level not in minimum: raise Refused("Selecione RAID 0, 1, 5, 6 ou 10.")
    selected = req.get("disks")
    if not isinstance(selected, list) or not selected or len(selected) > 32:
        raise Refused("Selecione de 1 a 32 discos Unconfigured Good.")
    if len(selected) < minimum[level] or (level == "10" and len(selected) % 2):
        raise Refused("Quantidade de discos incompatível com o nível RAID selecionado.")
    if any(not isinstance(item, dict) for item in selected): raise Refused("Identificação de disco inválida.")
    for item in selected:
        if type(item.get("enclosure")) is not int or type(item.get("slot")) is not int or not 0 <= item["enclosure"] <= 255 or not 0 <= item["slot"] <= 255:
            raise Refused("Identificação de disco inválida.")
    keys = [(item.get("enclosure"), item.get("slot")) for item in selected]
    if len(set(keys)) != len(selected): raise Refused("Há discos repetidos na seleção.")
    state = raid_status()
    if not state.get("available"): raise Refused("Inventário PERC indisponível; não é possível validar os discos.")
    live = {(d["enclosure"], d["slot"]): d for d in state["physical_drives"]}
    drives = []
    for item in selected:
        enclosure, slot = item.get("enclosure"), item.get("slot")
        if not isinstance(enclosure, int) or not isinstance(slot, int): raise Refused("Identificação de disco inválida.")
        drive = live.get((enclosure, slot))
        if not drive or not drive["state"].lower().startswith("unconfigured(good)"):
            raise Refused("Use somente discos atualmente marcados como Unconfigured Good.")
        if not re.fullmatch(r"[A-Fa-f0-9]{16,64}", drive.get("wwn", "")):
            raise Refused("A controladora não forneceu um WWN válido para o disco selecionado.")
        if item.get("wwn") != drive.get("wwn") or drive.get("foreign_state", "None").lower() not in ("", "none"):
            raise Refused("Identidade do disco mudou ou há metadados estrangeiros; operação bloqueada.")
        if any(drive.get(k) != "0" for k in ("media_errors", "other_errors", "predictive_failures")) or drive.get("smart_alert", "").lower() != "no":
            raise Refused("Disco com alerta ou contador de erro; operação bloqueada.")
        drives.append({k: drive.get(k, "") for k in ("enclosure", "slot", "wwn", "model", "serial", "raw_size", "state")})
    if len({d["wwn"] for d in drives}) != len(drives): raise Refused("WWN repetido entre discos; operação bloqueada.")
    phrase = f"CRIAR RAID {level} COM {len(drives)} {'DISCO' if len(drives) == 1 else 'DISCOS'}"
    spans = [drives[i:i + 2] for i in range(0, len(drives), 2)] if level == "10" else []
    details = {"Ação": "Criar novo disco virtual na PERC", "Controladora": state["controller"].get("model", "PERC"),
        "Nível RAID": level, "Discos selecionados": drives, "Discos virtuais atuais": len(state["virtual_drives"]),
        "Pares espelhados (RAID10)": [[f"{d['enclosure']}:{d['slot']}" for d in span] for span in spans] if spans else "Não se aplica",
        "Confirmação necessária": phrase,
        "Perda de dados": "A PERC vai consumir os discos selecionados. Qualquer conteúdo anterior neles poderá ser apagado; confira slot, modelo, serial/WWN e estado antes de continuar.",
        "Interrupção": "O novo disco virtual será apresentado pelo controlador. O Linux pode exigir nova leitura do barramento; arrays e sessões iSCSI atuais não serão reiniciados.",
        "Desempenho": "A PERC pode iniciar Background Initialization no novo volume; a atividade pode reduzir a taxa de I/O enquanto estiver em andamento.",
        "Após criar": "O StorCore não particionará, formatará, criará PV/VG, montará ou apresentará o novo disco automaticamente.",
        "Limite": "Somente discos Unconfigured Good. Sem adicionar ou remover discos de arrays existentes, excluir arrays ou limpar configuração estrangeira."}
    return make_plan("raid_create", details, {"raid_level": level, "drives": drives,
        "spans": [[{"enclosure": d["enclosure"], "slot": d["slot"]} for d in span] for span in spans],
        "virtual_drive_count": len(state["virtual_drives"]), "confirmation": phrase})


def prepare_vg(req):
    serial = str(req.get("serial", ""))
    disk = check_empty_disk(serial)
    existing = json.loads(command(["vgs", "--reportformat", "json", "-o", "vg_name"]))
    names = {row["vg_name"].strip() for report in existing.get("report", []) for row in report.get("vg", [])}
    name = ""
    for _ in range(32):
        candidate = "storcore_" + secrets.token_hex(4)
        if candidate not in names:
            name = candidate
            break
    if not name:
        raise Refused("Não foi possível reservar um nome único para o grupo; tente novamente.")
    details = {"Ação": "Inicializar disco vazio e criar grupo LVM", "Dispositivo": disk["path"],
        "Modelo": disk["model"] or "Desconhecido", "Serial": disk["serial"], "Capacidade": disk["size_bytes"],
        "Nome do grupo": name,
        "Impacto": "Será gravada metadata LVM no disco selecionado. A operação só é liberada se não houver partições, montagem, assinatura ou uso detectável.",
        "Proteção": "O disco será revalidado por serial e assinaturas imediatamente antes da gravação. Nenhuma formatação de filesystem ou montagem automática será feita."}
    return make_plan("vg", details, {"serial": serial, "name": name})


def prepare_format_disk(req):
    serial = str(req.get("serial", ""))
    disk, members, signatures = check_format_disk(serial)
    phrase = f"ZERAR DISCO {disk['path']} SERIAL {disk['serial'][-8:].upper()}"
    details = {"Ação": "Remover partições e assinaturas; deixar o disco sem inicialização", "Dispositivo": disk["path"],
        "Modelo": disk["model"] or "Desconhecido", "Serial completo": disk["serial"], "Capacidade (bytes)": disk["size_bytes"],
        "Partições atingidas": members[1:], "Sistemas de arquivos/assinaturas detectados": signatures or "Nenhuma assinatura detectada",
        "PERDA DE DADOS": "Esta ação remove assinaturas de filesystem e tabela de partições do disco selecionado e destrói o acesso normal aos dados existentes. A recuperação pode ser impossível. Faça backup antes de confirmar.",
        "Proteções": "O StorCore bloqueia discos montados, swap, PVs LVM e dispositivos com dependências ativas. Serial, partições e assinaturas serão revalidados antes da escrita.",
        "Disponibilidade": "Nenhum serviço será reiniciado; o disco escolhido ficará indisponível durante a inicialização.",
        "Resultado": "O disco ficará sem tabela de partições e sem assinaturas de filesystem. Nenhum PV/VG será criado e nenhum filesystem será montado. Depois, use separadamente Criar grupo em disco vazio."}
    return make_plan("format_disk", details, {"serial": serial, "members": members,
        "signatures": signatures, "confirmation": phrase})


def prepare_lun(req):
    vg = str(req.get("vg", "")); size = req.get("size_gib"); iqn = str(req.get("iqn", "")); initiator = str(req.get("initiator", "")); portal = str(req.get("portal", "")); chap_user = str(req.get("chap_user", "")); chap_enabled = req.get("chap_enabled", True)
    if not isinstance(chap_enabled, bool): raise Refused("Opção CHAP inválida.")
    if not re.fullmatch(r"storcore_[a-f0-9]{8,16}", vg): raise Refused("Selecione somente um VG gerenciado pelo StorCore.")
    vgs = json.loads(command(["vgs", "--reportformat", "json", "--units", "b", "--nosuffix", "-o", "vg_name,vg_free"]))
    found = [v for rep in vgs.get("report", []) for v in rep.get("vg", []) if v["vg_name"].strip() == vg]
    if len(found) != 1: raise Refused("VG StorCore não encontrado.")
    if not isinstance(size, int) or size < 1: raise Refused("Tamanho do LUN inválido.")
    free = int(float(found[0]["vg_free"].strip()))
    if size * 1024**3 > free - 1024**3: raise Refused("Tamanho excede espaço livre, preservando reserva mínima de 1 GiB.")
    if not re.fullmatch(r"iqn\.[0-9]{4}-[0-9]{2}\.[A-Za-z0-9.-]+:[A-Za-z0-9._:-]+", iqn): raise Refused("IQN do target inválido.")
    if initiator and not re.fullmatch(r"iqn\.[0-9]{4}-[0-9]{2}\.[A-Za-z0-9.-]+:[A-Za-z0-9._:-]+", initiator): raise Refused("IQN do iniciador inválido.")
    if chap_enabled and not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", chap_user): raise Refused("Usuário CHAP inválido.")
    existing = command(["targetcli", "ls"])
    if iqn in existing: raise Refused("IQN já existe. Alterações de targets existentes estão bloqueadas.")
    portals = iscsi_portals()
    if portal not in [p["address"] for p in portals]: raise Refused("Portal deve usar endereço IPv4 ativo em interface sem rota default (rede iSCSI dedicada).")
    return make_plan("lun", {"Ação": "Criar volume lógico e target iSCSI", "VG": vg,
                    "Tamanho (GiB)": size, "IQN target": iqn, "IQN iniciador autorizado": initiator or "Não informado; iniciadores da rede iSCSI poderão conectar",
                    "Portal dedicado:3260": portal, "Autenticação CHAP": "ativada" if chap_enabled else "desativada",
                    "Interrupção": "Nenhum target existente será alterado; o serviço iSCSI será habilitado após a configuração.",
                    "Impacto": ("Sem IQN, o target aceita qualquer iniciador alcançável pela interface/VLAN iSCSI. CHAP será a única autenticação." if chap_enabled else "Sem IQN e sem CHAP, qualquer host na rede/VLAN iSCSI isolada poderá acessar e gravar no LUN; não conecte essa rede a redes de usuários." ) if not initiator else ("O target ficará disponível pela interface iSCSI selecionada; confirme que pertence a uma VLAN/rede dedicada." if chap_enabled else "Sem CHAP, o tráfego não terá credenciais. O acesso exige correspondência com o IQN configurado; use somente VLAN iSCSI isolada.")},
                    {"vg": vg, "size_gib": size, "iqn": iqn, "initiator": initiator, "portal": portal, "chap_user": chap_user, "chap_enabled": chap_enabled})


def prepare_extend_lun(req):
    lv_path = str(req.get("lv_path", "")); amount = req.get("size_gib")
    if not isinstance(amount, int) or isinstance(amount, bool) or amount < 1:
        raise Refused("Informe um aumento de pelo menos 1 GiB.")
    matches = [row for row in managed_lun_inventory() if row["lv_path"] == lv_path]
    if len(matches) != 1:
        raise Refused("LUN StorCore ativa não identificada de forma única; nenhuma alteração foi feita.")
    lun = matches[0]
    vgs = json.loads(command(["vgs", "--reportformat", "json", "--units", "b", "--nosuffix", "-o", "vg_name,vg_free"]))
    free_rows = [v for rep in vgs.get("report", []) for v in rep.get("vg", []) if v["vg_name"].strip() == lun["vg"]]
    if len(free_rows) != 1:
        raise Refused("Grupo StorCore não encontrado.")
    free = int(float(free_rows[0]["vg_free"].strip()))
    if amount * 1024**3 > free - 1024**3:
        raise Refused("O aumento excede o espaço livre, preservando reserva mínima de 1 GiB.")
    return make_plan("extend_lun", {
        "Ação": "Aumentar capacidade de uma LUN iSCSI existente", "Grupo": lun["vg"],
        "LUN": lun["lv_path"], "Target": lun["iqn"],
        "Tamanho atual (GiB)": round(lun["size_gib"], 2), "Aumento (GiB)": amount,
        "Novo tamanho aproximado (GiB)": round(lun["size_gib"] + amount, 2),
        "Espaço livre restante aproximado (GiB)": round(free / 1024**3 - amount, 2),
        "Interrupção": "A aplicação aumenta o dispositivo de bloco ativo sem reiniciar o serviço iSCSI. Pode ser necessário atualizar/rescanear o dispositivo no VMware.",
        "Impacto": "A capacidade apresentada ao host aumenta; filesystem/datastore não é expandido automaticamente. Revise o destino no VMware antes de continuar."
    }, {"vg": lun["vg"], "lv": lun["lv"], "lv_path": lun["lv_path"], "iqn": lun["iqn"], "size_gib": amount,
        "current_size_gib": lun["size_gib"]})


def prepare_portal(req):
    iqn = str(req.get("iqn", "")).strip(); portal = str(req.get("portal", "")).strip()
    if not re.fullmatch(r"iqn\.[0-9]{4}-[0-9]{2}\.[A-Za-z0-9.-]+:[A-Za-z0-9._:-]+", iqn): raise Refused("IQN do target inválido.")
    try: portal = str(ipaddress.IPv4Address(portal))
    except ValueError: raise Refused("Portal deve ser um endereço IPv4 ativo.")
    targets = iscsi_targets()
    target = next((t for t in targets if t["iqn"] == iqn), None)
    if not target: raise Refused("Target iSCSI não encontrado no kernel.")
    if not (Path("/sys/kernel/config/target/iscsi") / iqn / "tpgt_1").is_dir(): raise Refused("Target não possui o grupo de portais esperado; operação bloqueada.")
    if portal in target["portals"]: raise Refused("Esse target já possui portal nessa interface.")
    available = {p["address"]: p["interface"] for p in iscsi_portals()}
    if portal not in available: raise Refused("Selecione somente um endereço ativo em interface dedicada, sem rota padrão.")
    return make_plan("portal", {"Ação": "Adicionar caminho de rede ao target/LUN existente", "IQN target": iqn,
                    "Novo portal dedicado:3260": f"{portal} ({available[portal]})", "Portais atuais preservados": target["portals"],
                    "Interrupção": "O portal atual e as sessões existentes não serão reiniciados; o novo listener será adicionado ao mesmo target.",
                    "Compartilhamento": "O mesmo IP:3260 pode atender vários targets. Cada target continua separado pelo IQN e mantém sua própria política de ACL/CHAP.",
                    "Impacto de segurança": "Sem IQN iniciador e sem CHAP, qualquer host alcançável pela VLAN dessa interface poderá acessar e gravar no LUN deste target. Use somente rede iSCSI isolada.",
                    "VMware": "Configure também o adaptador VMkernel e o caminho/Multi-Path no VMware para usar esta segunda interface."},
                    {"iqn": iqn, "portal": portal})


def prepare_network(req):
    interface = str(req.get("interface", "")); mode = str(req.get("mode", ""))
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,15}", interface): raise Refused("Interface inválida.")
    if len(json.loads(command(["ip", "-j", "link", "show", interface]))) != 1: raise Refused("Interface não encontrada.")
    if mode not in ("dhcp", "static"): raise Refused("Selecione DHCP ou configuração estática.")
    addresses = req.get("addresses", []); gateway = str(req.get("gateway", "")).strip(); dns = req.get("dns", [])
    if mode == "static":
        if not isinstance(addresses, list) or not addresses or len(addresses)>4: raise Refused("Informe de 1 a 4 endereços com prefixo.")
        try: addresses = [str(ipaddress.ip_interface(x)) for x in addresses]
        except ValueError: raise Refused("Endereço ou prefixo inválido.")
    else: addresses = []
    if gateway:
        try: gateway = str(ipaddress.ip_address(gateway))
        except ValueError: raise Refused("Gateway inválido.")
    if not isinstance(dns, list) or len(dns)>4: raise Refused("Informe até quatro servidores DNS.")
    try: dns = [str(ipaddress.ip_address(x)) for x in dns if str(x).strip()]
    except ValueError: raise Refused("Endereço DNS inválido.")
    routes = json.loads(command(["ip", "-j", "-4", "route", "show", "default"]))
    default_ifaces = sorted({r.get("dev", "") for r in routes})
    if interface in default_ifaces:
        raise Refused("Essa interface mantém a rota de gerenciamento do StorCore. Para evitar perder o acesso HTTPS, altere-a somente pelo console local. O painel aceita configurar as demais interfaces.")
    detail = {"Ação":"Alterar endereços por Netplan", "Interface":interface, "Modo":"DHCP" if mode=="dhcp" else "Estático",
              "Endereços":addresses or ["DHCP"], "Gateway":gateway or "Sem alteração da rota padrão", "DNS":dns or "Sem alteração de DNS",
              "Interfaces com rota padrão atual":default_ifaces,
              "Impacto":"A alteração pode interromper sessões que usem esta interface, inclusive iSCSI. Rollback automático em 120 segundos; confirme o acesso antes de manter a alteração."}
    return make_plan("network", detail, {"interface":interface,"mode":mode,"addresses":addresses,"gateway":gateway,"dns":dns})


def prepare_tuning(req):
    allowed = {"vm.swappiness":(0,100),"vm.dirty_ratio":(5,40),"vm.dirty_background_ratio":(1,20),
               "net.core.rmem_max":(262144,134217728),"net.core.wmem_max":(262144,134217728),
               "net.ipv4.tcp_rmem":None,"net.ipv4.tcp_wmem":None,"net.ipv4.tcp_congestion_control":None}
    values=req.get("values",{})
    if not isinstance(values,dict) or not values or len(values)>8: raise Refused("Informe parâmetros permitidos de tuning.")
    clean={}
    for key,value in values.items():
        if key not in allowed: raise Refused("Parâmetro fora da lista permitida: "+str(key)[:64])
        if key.endswith(("tcp_rmem","tcp_wmem")):
            p=str(value).split()
            if len(p)!=3 or not all(x.isdigit() for x in p): raise Refused("Informe três valores numéricos para "+key)
            nums=list(map(int,p))
            if not 0<nums[0]<=nums[1]<=nums[2]<=134217728: raise Refused("Faixa inválida para "+key)
            clean[key]=" ".join(map(str,nums))
        elif key=="net.ipv4.tcp_congestion_control":
            if value not in ("cubic","reno","bbr"): raise Refused("Algoritmo TCP inválido.")
            clean[key]=value
        else:
            try: n=int(value)
            except Exception: raise Refused("Valor inválido para "+key)
            if not allowed[key][0]<=n<=allowed[key][1]: raise Refused("Valor fora da faixa para "+key)
            clean[key]=n
    return make_plan("tuning", {"Ação":"Aplicar valores permitidos de kernel via sysctl", "Valores":clean,
                                "Persistência":"/etc/sysctl.d/90-storcore-tuning.conf",
                                "Impacto":"Configuração persistente com rollback automático em caso de erro."}, {"values":clean})


def rollback_network():
    backup=STATE/"network-backup.json"
    if not backup.exists(): return {"ok":True,"message":"Sem rollback de rede pendente."}
    snap=read_json(backup); directory=Path("/etc/netplan")
    for name in snap.get("files",[]): (directory/name).unlink(missing_ok=True)
    for name,content in snap.get("content",{}).items(): (directory/name).write_text(content,encoding="utf-8")
    command(["netplan","generate"],timeout=30); command(["netplan","apply"],timeout=60)
    backup.unlink(missing_ok=True); audit("network_rollback_complete")
    return {"ok":True,"message":"Configuração anterior de rede restaurada."}


def execute(req):
    token = str(req.get("token", ""))
    if not re.fullmatch(r"[A-Za-z0-9_-]{40,60}", token): raise Refused("Plano inválido ou expirado.")
    path = PENDING / (token + ".json")
    if not path.exists(): raise Refused("Plano já usado, inválido ou expirado.")
    saved = read_json(path)
    plan = saved["plan"]
    if int(time.time()) > plan["expires"]: path.unlink(missing_ok=True); raise Refused("Plano expirado; gere novo plano.")
    digest = hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if not hmac.compare_digest(digest, saved["hash"]) or req.get("plan_hash") != digest: raise Refused("Plano alterado; gere novamente.")
    confirmation = CONFIRMATIONS[plan["action"]]
    if plan["action"] == "format_disk": confirmation = saved["data"].get("confirmation", "")
    if plan["action"] in {"raid_action", "raid_create"}: confirmation = saved["data"].get("confirmation", "")
    if plan["action"] == "lun":
        if not saved["data"].get("initiator") and not saved["data"].get("chap_enabled", True): confirmation = "CRIAR LUN ABERTO SEM CHAP"
        elif not saved["data"].get("initiator"): confirmation = "CRIAR LUN SEM ACL IQN"
        elif not saved["data"].get("chap_enabled", True): confirmation = "CRIAR LUN ISCSI SEM CHAP"
    if req.get("confirmation") != confirmation: raise Refused("Confirmação explícita não corresponde ao plano.")
    password = req.get("master_password", "")
    master_verify(password)
    # Consume before any mutation; authorization can never be replayed.
    path.unlink()
    audit("operation_authorized", action=plan["action"], plan_hash=digest)
    data = saved["data"]
    if plan["action"] == "format_disk":
        disk, members, signatures = check_format_disk(data["serial"])
        if (members != data["members"] or signatures != data["signatures"]
                or disk["path"] != plan["details"]["Dispositivo"]
                or disk["serial"] != plan["details"]["Serial completo"]):
            raise Refused("O disco, as partições ou as assinaturas mudaram desde a revisão. Nada foi formatado; gere novo plano.")
        try:
            for path_to_clear in [p for p in sorted(members, key=len, reverse=True) if p != disk["path"]] + [disk["path"]]:
                command(["wipefs", "--all", "--force", path_to_clear], timeout=60)
            if any(p != disk["path"] for p in members):
                command(["partx", "--delete", disk["path"]], timeout=30)
            command(["udevadm", "settle", "--timeout=30"], timeout=40)
            remaining = disk_inventory()
            if any(row.get("parent") == disk["path"] for row in remaining):
                raise Refused("As partições antigas ainda aparecem no kernel; o disco não foi liberado para novo uso.")
            remaining_signatures = command(["wipefs", "--noheadings", "--output", "TYPE,OFFSET", disk["path"]]).strip()
            if remaining_signatures:
                raise Refused("Ainda há assinaturas no disco; o disco não foi liberado para novo uso.")
        except Exception as exc:
            audit("operation_partial", action="format_disk", plan_hash=digest, device=disk["path"], serial=disk["serial"])
            raise Refused("A formatação falhou após iniciar. O disco pode estar parcialmente alterado; confira o estado antes de qualquer nova tentativa.") from exc
        audit("operation_verified", action="format_disk", plan_hash=digest, device=disk["path"], serial=disk["serial"])
        return {"ok": True, "message": "Disco zerado: sem tabela de partições e sem assinaturas detectadas. Nenhum PV/VG ou filesystem foi criado. Atualize o inventário e use separadamente Criar grupo em disco vazio."}
    if plan["action"] == "extend_lun":
        current = [row for row in managed_lun_inventory() if row["lv_path"] == data["lv_path"] and row["iqn"] == data["iqn"]]
        if len(current) != 1 or abs(current[0]["size_gib"] - data["current_size_gib"]) > 0.1:
            raise Refused("A LUN ou sua capacidade mudou desde a revisão. Gere novo plano; nenhum comando foi executado.")
        vgs = json.loads(command(["vgs", "--reportformat", "json", "--units", "b", "--nosuffix", "-o", "vg_name,vg_free"]))
        free_rows = [v for rep in vgs.get("report", []) for v in rep.get("vg", []) if v["vg_name"].strip() == data["vg"]]
        if len(free_rows) != 1 or data["size_gib"] * 1024**3 > int(float(free_rows[0]["vg_free"].strip())) - 1024**3:
            raise Refused("O espaço livre mudou desde a revisão; gere novo plano. Nenhum comando foi executado.")
        try:
            command(["lvextend", "--yes", "--size", "+" + str(data["size_gib"]) + "G", data["lv_path"]], timeout=300)
            lvs = json.loads(command(["lvs", "--reportformat", "json", "--units", "g", "--nosuffix", "-o", "vg_name,lv_name,lv_size"]))
            actual = [row for rep in lvs.get("report", []) for row in rep.get("lv", [])
                      if row["vg_name"].strip() == data["vg"] and row["lv_name"].strip() == data["lv"]]
            if len(actual) != 1 or float(actual[0]["lv_size"].strip()) < data["current_size_gib"] + data["size_gib"] * 0.99:
                raise Refused("O aumento foi solicitado, mas a nova capacidade não foi confirmada. Confira o estado do LUN antes de repetir.")
        except Exception:
            audit("operation_partial", action="extend_lun", plan_hash=digest, vg=data["vg"], lv=data["lv"])
            raise
        audit("operation_verified", action="extend_lun", plan_hash=digest, vg=data["vg"], lv=data["lv"], increase_gib=data["size_gib"])
        return {"ok": True, "message": "Capacidade da LUN aumentada e verificada. O serviço iSCSI não foi reiniciado; atualize/rescan o dispositivo no VMware. Expanda o datastore/partição separadamente no host, depois de validar o tamanho apresentado."}
    if plan["action"] == "raid_create":
        current = raid_status()
        if not current.get("available") or len(current["virtual_drives"]) != data["virtual_drive_count"]:
            raise Refused("O inventário RAID mudou desde a revisão. Gere um novo plano; nenhum comando foi executado.")
        live = {(d["enclosure"], d["slot"]): d for d in current["physical_drives"]}
        for expected in data["drives"]:
            actual = live.get((expected["enclosure"], expected["slot"]))
            if (not actual or not actual["state"].lower().startswith("unconfigured(good)")
                    or actual.get("wwn") != expected.get("wwn")
                    or actual.get("foreign_state", "None").lower() not in ("", "none")
                    or any(actual.get(k) != "0" for k in ("media_errors", "other_errors", "predictive_failures"))
                    or actual.get("smart_alert", "").lower() != "no"):
                raise Refused("Um dos discos selecionados mudou de identidade ou estado. Nenhum comando foi executado.")
        if data["raid_level"] == "10":
            spans = data.get("spans", [])
            if len(spans) < 2 or any(len(span) != 2 for span in spans) or sum(len(span) for span in spans) != len(data["drives"]):
                raise Refused("Plano RAID10 sem pares de espelho válidos. Gere uma nova análise; nenhum comando foi executado.")
            raid_command = ["-CfgSpanAdd", "-r10"] + [
                f"-Array{index}[" + ",".join(f"{drive['enclosure']}:{drive['slot']}" for drive in span) + "]"
                for index, span in enumerate(spans)] + ["-a0"]
        else:
            identifiers = "[" + ",".join(f"{d['enclosure']}:{d['slot']}" for d in data["drives"]) + "]"
            raid_command = ["-CfgLdAdd", "-r" + data["raid_level"], identifiers, "-a0"]
        try:
            megacli(raid_command, timeout=180)
            verified = raid_status()
            if not verified.get("available") or len(verified["virtual_drives"]) != data["virtual_drive_count"] + 1:
                raise Refused("A PERC aceitou o comando, mas a verificação do novo disco virtual falhou. Verifique a tela da PERC antes de repetir.")
            rescan_megaraid_bus()
        except Exception:
            audit("operation_partial", action="raid_create", plan_hash=digest,
                  raid_level=data["raid_level"], disks=[(d["enclosure"], d["slot"]) for d in data["drives"]])
            raise
        audit("operation_verified", action="raid_create", plan_hash=digest,
              raid_level=data["raid_level"], disks=[(d["enclosure"], d["slot"]) for d in data["drives"]])
        return {"ok": True, "message": "Novo disco virtual RAID criado e verificado. O barramento PERC megaraid_sas foi reexaminado e o udev aguardou a detecção do Linux. O StorCore não criou filesystem/PV/VG nem montou o volume; atualize o inventário de discos para conferir o dispositivo."}
    if plan["action"] == "raid_action":
        action = data["raid_action"]
        if action in {"locate_start", "locate_stop"}:
            current = raid_status()
            if not current.get("available") or not any(d["enclosure"] == data["enclosure"] and d["slot"] == data["slot"] for d in current["physical_drives"]):
                raise Refused("Disco não está mais presente na PERC; nenhuma ação foi executada.")
            verb = "-start" if action == "locate_start" else "-stop"
            megacli(["-PdLocate", verb, "-PhysDrv", f"[{data['enclosure']}:{data['slot']}]", "-a0"])
        elif action == "silence_alarm":
            megacli(["-AdpSetProp", "AlarmSilence", "-a0"])
        else:
            raise Refused("Ação da PERC não permitida.")
        audit("operation_verified", action="raid_" + action, plan_hash=digest,
              enclosure=data.get("enclosure"), slot=data.get("slot"))
        return {"ok": True, "message": "Ação da PERC executada e confirmada. Nenhuma configuração RAID ou dado foi alterado."}
    if plan["action"] == "vg":
        d = check_empty_disk(data["serial"])
        if d["path"] != plan["details"]["Dispositivo"]: raise Refused("Identidade do disco mudou desde a revisão.")
        command(["pvcreate", "--yes", d["path"]], timeout=120)
        try:
            command(["vgcreate", data["name"], d["path"]], timeout=120)
        except Exception:
            audit("operation_partial", action="vg", plan_hash=digest, device=d["path"])
            raise
        command(["pvs", "--noheadings", "-o", "pv_name", d["path"]])
        audit("operation_verified", action="vg", plan_hash=digest, vg=data["name"])
        return {"ok": True, "message": "Grupo LVM criado e verificado: " + data["name"]}
    if plan["action"] == "lun":
        chap_password = req.get("chap_password", "")
        if data.get("chap_enabled", True) and (len(chap_password) < 16 or len(chap_password) > 64 or not re.fullmatch(r"[A-Za-z0-9_.:-]+", chap_password)):
            raise Refused("Senha CHAP deve ter 16–64 caracteres seguros.")
        if not any(x["vg_name"].strip() == data["vg"] for rep in json.loads(command(["vgs", "--reportformat", "json", "-o", "vg_name"])).get("report", []) for x in rep.get("vg", [])): raise Refused("VG não existe mais.")
        lv = "lun_" + hashlib.sha256((data["iqn"] + data["initiator"]).encode()).hexdigest()[:10]
        command(["lvcreate", "--yes", "--size", str(data["size_gib"]) + "G", "--name", lv, data["vg"]], timeout=300)
        # targetcli receives only non-secret configuration. CHAP is set through rtslib properties below,
        # avoiding command history, arguments, and shell traces for the secret.
        dynamic_acl = not bool(data.get("initiator"))
        script = ("/backstores/block create " + lv + " /dev/" + data["vg"] + "/" + lv + "\n"
                  "/iscsi create " + data["iqn"] + "\n"
                  "/iscsi/" + data["iqn"] + "/tpg1 set attribute authentication=" + ("1" if data.get("chap_enabled", True) else "0") + " generate_node_acls=" + ("1" if dynamic_acl else "0") + " demo_mode_write_protect=" + ("0" if dynamic_acl else "1") + "\n"
                  "/iscsi/" + data["iqn"] + "/tpg1/portals delete 0.0.0.0 3260\n"
                  "/iscsi/" + data["iqn"] + "/tpg1/portals delete ::0 3260\n"
                  "/iscsi/" + data["iqn"] + "/tpg1/portals delete :: 3260\n"
                  "/iscsi/" + data["iqn"] + "/tpg1/portals create " + data["portal"] + " 3260\n"
                  "/iscsi/" + data["iqn"] + "/tpg1/luns create /backstores/block/" + lv + "\n"
                  + (("/iscsi/" + data["iqn"] + "/tpg1/acls create " + data["initiator"] + "\n") if data.get("initiator") else "")
                  + "exit\n")
        try:
            os.umask(0o077)
            command(["targetcli"], stdin=script, timeout=120)
            from rtslib_fb import FabricModule, NodeACL, RTSRoot, Target, TPG
            iscsi = FabricModule("iscsi")
            target = Target(iscsi, wwn=data["iqn"])
            tpg = TPG(target, tag=1)
            if dynamic_acl and data.get("chap_enabled", True):
                tpg.chap_userid = data["chap_user"]
                tpg.chap_password = chap_password
            elif not dynamic_acl and data.get("chap_enabled", True):
                acl = NodeACL(tpg, data["initiator"])
                acl.chap_userid = data["chap_user"]
                acl.chap_password = chap_password
            RTSRoot().save_to_file()
            if not any(os.path.isfile(p) for p in ("/etc/target/saveconfig.json", "/etc/rtslib-fb-target/saveconfig.json")):
                raise Refused("Configuração persistente iSCSI não foi gravada.")
            for config in ("/etc/target/saveconfig.json", "/etc/rtslib-fb-target/saveconfig.json"):
                if os.path.isfile(config): os.chmod(config, 0o600)
            command(["systemctl", "enable", "--now", "rtslib-fb-targetctl.service"], timeout=120)
            tree = command(["targetcli", "ls"])
            attributes = command(["targetcli", "/iscsi/" + data["iqn"] + "/tpg1", "get", "attribute"])
            if (data["iqn"] not in tree or (data.get("initiator") and data["initiator"] not in tree) or data["portal"] + ":3260" not in tree
                    or "lun0" not in tree or "0.0.0.0:3260" in tree or "[::0]:3260" in tree or "[::]:3260" in tree):
                raise Refused("Verificação de target, portal ou mapeamento incompleta.")
            if ("generate_node_acls=1" in attributes) != dynamic_acl: raise Refused("Política de acesso por IQN não corresponde ao plano.")
            if command(["systemctl", "is-active", "rtslib-fb-targetctl.service"]).strip() != "active":
                raise Refused("Serviço iSCSI não está ativo após a configuração.")
        except Exception:
            audit("operation_partial", action="lun", plan_hash=digest, iqn=data["iqn"], lv=lv)
            raise
        audit("operation_verified", action="lun", plan_hash=digest, iqn=data["iqn"], lv=lv)
        return {"ok": True, "message": "Target e LUN criados; portal, autenticação e serviço verificados." if data.get("chap_enabled", True) else ("Target sem ACL por IQN e sem CHAP. Qualquer host na VLAN iSCSI isolada pode acessar o LUN." if dynamic_acl else "Target e LUN criados com ACL de IQN. CHAP desativado; mantenha a rede iSCSI isolada.")}
    if plan["action"] == "portal":
        iqn = data["iqn"]; portal = data["portal"]
        targets = iscsi_targets()
        target = next((t for t in targets if t["iqn"] == iqn), None)
        available = {p["address"] for p in iscsi_portals()}
        if not target: raise Refused("Target iSCSI não está mais carregado.")
        if not (Path("/sys/kernel/config/target/iscsi") / iqn / "tpgt_1").is_dir(): raise Refused("Grupo de portais do target mudou; nenhuma alteração foi feita.")
        if portal in target["portals"]: raise Refused("O portal já foi adicionado; nenhuma alteração foi feita.")
        if portal not in available: raise Refused("A interface dedicada mudou ou ficou indisponível; nenhuma alteração foi feita.")
        configfs_np = Path("/sys/kernel/config/target/iscsi") / iqn / "tpgt_1" / "np" / (portal + ":3260")
        script = f"/iscsi/{iqn}/tpg1/portals create {portal} 3260\nexit\n"
        try:
            command(["targetcli"], stdin=script, timeout=30)
            from rtslib_fb import RTSRoot
            RTSRoot().save_to_file()
            if not configfs_np.is_dir(): raise Refused("Novo portal não apareceu no target ativo.")
            if not any(p["address"] == portal for p in iscsi_portals()): raise Refused("A interface deixou de estar ativa durante a configuração.")
            if portal + ":3260" not in command(["ss", "-H", "-ltn"]): raise Refused("A porta 3260 não ficou em escuta no novo endereço.")
            saved_configs = [Path(p) for p in ("/etc/rtslib-fb-target/saveconfig.json", "/etc/target/saveconfig.json") if Path(p).is_file()]
            persisted = False
            for cfg in saved_configs:
                try:
                    tree = read_json(cfg)
                    persisted = persisted or any(
                        t.get("wwn") == iqn and any(
                            p.get("ip_address") == portal and int(p.get("port", 0)) == 3260
                            for g in t.get("tpgs", []) for p in g.get("portals", []))
                        for t in tree.get("targets", []))
                except (OSError, ValueError, TypeError):
                    continue
            if not persisted:
                raise Refused("Portal ativo, mas a configuração persistente não foi confirmada.")
            for cfg in saved_configs: os.chmod(cfg, 0o600)
        except Exception:
            audit("operation_partial", action="portal", plan_hash=digest, iqn=iqn, portal=portal)
            raise
        audit("operation_verified", action="portal", plan_hash=digest, iqn=iqn, portal=portal)
        return {"ok": True, "message": f"Segundo portal adicionado e salvo: {portal}:3260. O portal e as sessões existentes foram mantidos."}
    if plan["action"] == "tuning":
        path=Path("/etc/sysctl.d/90-storcore-tuning.conf"); backup=STATE/"tuning-backup.json"
        atomic_json(backup,{"exists":path.exists(),"content":path.read_text() if path.exists() else ""})
        path.write_text("# Gerenciado pelo StorCore; alteração autorizada e auditada.\n"+"".join(f"{k} = {v}\n" for k,v in data["values"].items()),encoding="utf-8")
        try:
            command(["sysctl","--system"],timeout=60)
            for key,value in data["values"].items():
                if command(["sysctl","-n",key]).strip()!=str(value): raise Refused("Valor não aplicado: "+key)
        except Exception:
            old=read_json(backup)
            if old["exists"]: path.write_text(old["content"],encoding="utf-8")
            else: path.unlink(missing_ok=True)
            command(["sysctl","--system"],timeout=60); raise
        backup.unlink(missing_ok=True); audit("operation_verified",action="tuning",plan_hash=digest,keys=sorted(data["values"]))
        return {"ok":True,"message":"Tuning do kernel aplicado e verificado."}
    if plan["action"] == "network":
        directory=Path("/etc/netplan"); directory.mkdir(mode=0o755,parents=True,exist_ok=True)
        files=sorted(p.name for p in directory.glob("*.yaml") if p.is_file())
        snap={"files":files,"content":{n:(directory/n).read_text(encoding="utf-8") for n in files}}
        atomic_json(STATE/"network-backup.json",snap)
        cfg=["network:","  version: 2","  ethernets:",f"    {data['interface']}:"]
        cfg += ["      dhcp4: true","      dhcp6: true"] if data["mode"]=="dhcp" else ["      dhcp4: false","      dhcp6: false","      addresses:"]+["        - "+a for a in data["addresses"]]
        if data["gateway"]: cfg += ["      routes:","        - to: default","          via: "+data["gateway"]]
        if data["dns"]: cfg += ["      nameservers:","        addresses:"]+["          - "+a for a in data["dns"]]
        config=directory/("99-storcore-"+data["interface"].replace(":","_")+".yaml")
        config.write_text("\n".join(cfg)+"\n",encoding="utf-8"); os.chmod(config,0o600)
        try:
            command(["systemd-run","--quiet","--unit=storcore-net-rollback","--on-active=120s","/usr/local/sbin/storcore-storage-ops","--rollback-network"],timeout=20)
            command(["netplan","generate"],timeout=30)
            command(["netplan","apply"],timeout=60)
        except Exception:
            rollback_network(); command(["systemctl","stop","storcore-net-rollback.timer"],timeout=20); raise
        audit("network_change_applied",plan_hash=digest,interface=data["interface"])
        return {"ok":True,"message":"Rede aplicada. Rollback automático armado por 120 segundos. Reconecte e confirme para mantê-la.","network_confirmation_required":True}
    raise Refused("Ação não permitida.")


def main():
    global CURRENT_ACTION
    if os.geteuid() != 0: raise Refused("Helper exige privilégios administrativos do StorCore.")
    if sys.argv[1:] == ["--rollback-network"]:
        CURRENT_ACTION = "rollback_network"
        rollback_network(); return
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True); PENDING.mkdir(mode=0o700, exist_ok=True)
    os.chmod(STATE, 0o700); os.chmod(PENDING, 0o700)
    lock_fd = os.open(LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(lock_fd, fcntl.LOCK_EX)
    try: request = json.load(sys.stdin)
    except Exception: raise Refused("Pedido JSON inválido.")
    action = request.get("action")
    CURRENT_ACTION = action if isinstance(action, str) and action in {"status", "setup_master", "prepare_vg", "prepare_format_disk", "prepare_lun", "prepare_extend_lun", "prepare_portal", "prepare_network", "prepare_tuning", "prepare_raid_action", "prepare_raid_create", "confirm_network", "execute"} else "unknown"
    if action == "status":
        print(json.dumps({"master_configured": MASTER.exists(), "disks": devices(), "vg_disks": vg_disk_inventory(), "format_disks": format_inventory(), "portals": iscsi_portals(),
                          "vgs": json.loads(command(["vgs", "--reportformat", "json", "--units", "g", "-o", "vg_name,vg_size,vg_free"])), "targets": iscsi_targets(),
                          "network_pending": (STATE / "network-backup.json").exists(), "raid": raid_status(), "luns": managed_lun_inventory()}))
    elif action == "setup_master":
        result = create_master(str(request.get("password", "")), str(request.get("confirm", "")))
        print(json.dumps(result))
    elif action == "prepare_vg": print(json.dumps(prepare_vg(request)))
    elif action == "prepare_format_disk": print(json.dumps(prepare_format_disk(request)))
    elif action == "prepare_lun": print(json.dumps(prepare_lun(request)))
    elif action == "prepare_extend_lun": print(json.dumps(prepare_extend_lun(request)))
    elif action == "prepare_portal": print(json.dumps(prepare_portal(request)))
    elif action == "prepare_network": print(json.dumps(prepare_network(request)))
    elif action == "prepare_tuning": print(json.dumps(prepare_tuning(request)))
    elif action == "prepare_raid_action": print(json.dumps(prepare_raid_action(request)))
    elif action == "prepare_raid_create": print(json.dumps(prepare_raid_create(request)))
    elif action == "confirm_network":
        if not (STATE/"network-backup.json").exists(): raise Refused("Não há alteração de rede aguardando confirmação.")
        command(["systemctl","stop","storcore-net-rollback.timer"],timeout=20); (STATE/"network-backup.json").unlink(missing_ok=True)
        audit("network_change_confirmed"); print(json.dumps({"ok":True,"message":"Rede confirmada; rollback cancelado."}))
    elif action == "execute": print(json.dumps(execute(request)))
    else: raise Refused("Ação não reconhecida.")


if __name__ == "__main__":
    try:
        main()
    except Refused as e:
        try:
            audit("operation_refused", action=CURRENT_ACTION, reason=str(e)[:180])
        except Exception:
            pass
        print(json.dumps({"error": str(e)}))
        sys.exit(2)
    except Exception:
        try:
            audit("operation_internal_error")
        except Exception:
            pass
        print(json.dumps({"error": "Falha interna. Nenhuma saída sensível foi registrada."}))
        sys.exit(3)
