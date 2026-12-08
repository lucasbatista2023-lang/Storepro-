#!/usr/bin/env python3
"""Guarded StorCore storage operations; JSON protocol over stdin, fixed allowlist."""
import fcntl
import hashlib
import hmac
import json
import os
import re
import secrets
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
CONFIRMATIONS = {"vg": "CONFIRMO INICIALIZACAO DO DISCO SELECIONADO", "lun": "CONFIRMO LUN NA REDE ISCSI ISOLADA"}


class Refused(Exception):
    pass


def command(args, stdin=None, timeout=30):
    try:
        p = subprocess.run(args, input=stdin, text=True, capture_output=True,
                           timeout=timeout, check=False, env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"})
    except Exception:
        raise Refused("Falha ao executar uma ferramenta do sistema; nenhuma saída foi confiável.")
    if p.returncode:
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
    if d["read_only"] or d["mounted"] or d["has_children"] or not d["size_bytes"]:
        raise Refused("O disco não está vazio e livre de uso conforme inventário; operação bloqueada.")
    if not re.fullmatch(r"/dev/[A-Za-z0-9._/-]+", d["path"] or "") or "/../" in d["path"]:
        raise Refused("Caminho de dispositivo inválido.")
    if command(["wipefs", "--noheadings", "--output", "TYPE", d["path"]]).strip():
        raise Refused("Foram detectadas assinaturas no disco; operação bloqueada.")
    return d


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
    return {"token": token, "plan_hash": digest, "expires_in_seconds": 300, "confirmation": CONFIRMATIONS[action], "details": details}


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


def prepare_vg(req):
    d = check_empty_disk(str(req.get("serial", "")))
    name = "storcore_" + hashlib.sha256(d["serial"].encode()).hexdigest()[:10]
    if re.search(r"\b" + re.escape(name) + r"\b", command(["vgs", "--noheadings", "-o", "vg_name"])):
        raise Refused("Já existe um grupo StorCore com esse identificador.")
    return make_plan("vg", {"Ação": "Inicializar disco vazio e criar grupo LVM", "Dispositivo": d["path"],
                    "Modelo": d["model"], "Serial": d["serial"], "Capacidade (bytes)": d["size_bytes"], "Novo grupo": name,
                    "Impacto": "Assinaturas de storage no disco serão substituídas. Confirme apenas o disco selecionado."},
                    {"serial": d["serial"], "name": name})


def prepare_lun(req):
    vg = str(req.get("vg", "")); size = req.get("size_gib"); iqn = str(req.get("iqn", "")); initiator = str(req.get("initiator", "")); portal = str(req.get("portal", "")); chap_user = str(req.get("chap_user", ""))
    if not re.fullmatch(r"storcore_[a-f0-9]{10}", vg): raise Refused("Selecione somente um VG gerenciado pelo StorCore.")
    vgs = json.loads(command(["vgs", "--reportformat", "json", "--units", "b", "--nosuffix", "-o", "vg_name,vg_free"]))
    found = [v for rep in vgs.get("report", []) for v in rep.get("vg", []) if v["vg_name"].strip() == vg]
    if len(found) != 1: raise Refused("VG StorCore não encontrado.")
    if not isinstance(size, int) or size < 1: raise Refused("Tamanho do LUN inválido.")
    free = int(float(found[0]["vg_free"].strip()))
    if size * 1024**3 > free - 1024**3: raise Refused("Tamanho excede espaço livre, preservando reserva mínima de 1 GiB.")
    if not re.fullmatch(r"iqn\.[0-9]{4}-[0-9]{2}\.[A-Za-z0-9.-]+:[A-Za-z0-9._:-]+", iqn): raise Refused("IQN do target inválido.")
    if not re.fullmatch(r"iqn\.[0-9]{4}-[0-9]{2}\.[A-Za-z0-9.-]+:[A-Za-z0-9._:-]+", initiator): raise Refused("IQN do iniciador inválido.")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", chap_user): raise Refused("Usuário CHAP inválido.")
    existing = command(["targetcli", "ls"])
    if iqn in existing: raise Refused("IQN já existe. Alterações de targets existentes estão bloqueadas.")
    portals = iscsi_portals()
    if portal not in [p["address"] for p in portals]: raise Refused("Portal deve usar endereço IPv4 ativo em interface sem rota default (rede iSCSI dedicada).")
    return make_plan("lun", {"Ação": "Criar volume lógico, target iSCSI e ACL restrita", "VG": vg,
                    "Tamanho (GiB)": size, "IQN target": iqn, "IQN iniciador autorizado": initiator,
                    "Portal dedicado:3260": portal, "CHAP": "obrigatório",
                    "Interrupção": "Nenhum target existente será alterado; o serviço iSCSI será habilitado após a configuração.",
                    "Impacto": "O novo LUN ficará disponível pela interface iSCSI selecionada; confirme VLAN/rede isolada."},
                    {"vg": vg, "size_gib": size, "iqn": iqn, "initiator": initiator, "portal": portal, "chap_user": chap_user})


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
    if req.get("confirmation") != CONFIRMATIONS[plan["action"]]: raise Refused("Confirmação explícita não corresponde ao plano.")
    password = req.get("master_password", "")
    master_verify(password)
    # Consume before any mutation; authorization can never be replayed.
    path.unlink()
    audit("operation_authorized", action=plan["action"], plan_hash=digest)
    data = saved["data"]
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
        if len(chap_password) < 16 or len(chap_password) > 64 or not re.fullmatch(r"[A-Za-z0-9_.:-]+", chap_password): raise Refused("Senha CHAP deve ter 16–64 caracteres alfanuméricos seguros.")
        if not any(x["vg_name"].strip() == data["vg"] for rep in json.loads(command(["vgs", "--reportformat", "json", "-o", "vg_name"])).get("report", []) for x in rep.get("vg", [])): raise Refused("VG não existe mais.")
        lv = "lun_" + hashlib.sha256((data["iqn"] + data["initiator"]).encode()).hexdigest()[:10]
        command(["lvcreate", "--yes", "--size", str(data["size_gib"]) + "G", "--name", lv, data["vg"]], timeout=300)
        # targetcli receives only non-secret configuration. CHAP is set through rtslib properties below,
        # avoiding command history, arguments, and shell traces for the secret.
        script = ("/backstores/block create " + lv + " /dev/" + data["vg"] + "/" + lv + "\n"
                  "/iscsi create " + data["iqn"] + "\n"
                  "/iscsi/" + data["iqn"] + "/tpg1 set attribute authentication=1 generate_node_acls=0 demo_mode_write_protect=1\n"
                  "/iscsi/" + data["iqn"] + "/tpg1/portals delete 0.0.0.0 3260\n"
                  "/iscsi/" + data["iqn"] + "/tpg1/portals delete ::0 3260\n"
                  "/iscsi/" + data["iqn"] + "/tpg1/portals delete :: 3260\n"
                  "/iscsi/" + data["iqn"] + "/tpg1/portals create " + data["portal"] + " 3260\n"
                  "/iscsi/" + data["iqn"] + "/tpg1/luns create /backstores/block/" + lv + "\n"
                  "/iscsi/" + data["iqn"] + "/tpg1/acls create " + data["initiator"] + "\n"
                  "exit\n")
        try:
            os.umask(0o077)
            command(["targetcli"], stdin=script, timeout=120)
            from rtslib_fb import FabricModule, NodeACL, RTSRoot, Target, TPG
            iscsi = FabricModule("iscsi")
            target = Target(iscsi, wwn=data["iqn"])
            tpg = TPG(target, tag=1)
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
            if (data["iqn"] not in tree or data["initiator"] not in tree or data["portal"] + ":3260" not in tree
                    or "mapped_lun0" not in tree or "0.0.0.0:3260" in tree or "[::0]:3260" in tree or "[::]:3260" in tree):
                raise Refused("Verificação de target, portal ou mapeamento incompleta.")
            if command(["systemctl", "is-active", "rtslib-fb-targetctl.service"]).strip() != "active":
                raise Refused("Serviço iSCSI não está ativo após a configuração.")
        except Exception:
            audit("operation_partial", action="lun", plan_hash=digest, iqn=data["iqn"], lv=lv)
            raise
        audit("operation_verified", action="lun", plan_hash=digest, iqn=data["iqn"], lv=lv)
        return {"ok": True, "message": "Target e LUN criados; portal, ACL e serviço verificados."}
    raise Refused("Ação não permitida.")


def main():
    if os.geteuid() != 0: raise Refused("Helper exige execução privilegiada do Cockpit.")
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True); PENDING.mkdir(mode=0o700, exist_ok=True)
    os.chmod(STATE, 0o700); os.chmod(PENDING, 0o700)
    lock_fd = os.open(LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(lock_fd, fcntl.LOCK_EX)
    try: request = json.load(sys.stdin)
    except Exception: raise Refused("Pedido JSON inválido.")
    action = request.get("action")
    if action == "status":
        print(json.dumps({"master_configured": MASTER.exists(), "disks": devices(), "portals": iscsi_portals(),
                          "vgs": json.loads(command(["vgs", "--reportformat", "json", "--units", "g", "-o", "vg_name,vg_size,vg_free"]))}))
    elif action == "setup_master":
        result = create_master(str(request.get("password", "")), str(request.get("confirm", "")))
        print(json.dumps(result))
    elif action == "prepare_vg": print(json.dumps(prepare_vg(request)))
    elif action == "prepare_lun": print(json.dumps(prepare_lun(request)))
    elif action == "execute": print(json.dumps(execute(request)))
    else: raise Refused("Ação não reconhecida.")


if __name__ == "__main__":
    try:
        main()
    except Refused as e:
        try:
            audit("operation_refused", reason=str(e)[:180])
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
