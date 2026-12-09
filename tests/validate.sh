#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

fail() { echo "FAIL: $*" >&2; exit 1; }

while IFS= read -r -d '' script; do
  bash -n "$script" || fail "sintaxe Bash: $script"
done < <(find . -type f -name '*.sh' -not -path './.git/*' -print0)

python3 -m json.tool payload/profile.json >/dev/null || fail "profile.json inválido"
if command -v node >/dev/null 2>&1; then
  node --check payload/web/app.js || fail "JavaScript do painel inválido"
fi
if python3 -c 'import yaml' >/dev/null 2>&1; then
  python3 -c 'import yaml; yaml.safe_load(open("nocloud/user-data", encoding="utf-8"))' || fail "Autoinstall YAML inválido"
fi

# Ensure this release remains iSCSI-only and installs the Ubuntu Server Minimal source.
grep -q 'id: ubuntu-server-minimal' nocloud/user-data || fail "origem Ubuntu Server Minimal ausente"
if grep -Eiq '^[[:space:]]*-[[:space:]]*(nfs-kernel-server|nfs-common)([[:space:]]|$)' nocloud/user-data; then
  fail "pacote NFS encontrado no Autoinstall"
fi
grep -q 'NFS está fora do escopo' README.md || fail "escopo NFS não documentado"
grep -q 'interactive-sections:' nocloud/user-data || fail "instalação não está interativa"
if grep -Eq 'cockpit-storaged' nocloud/user-data payload/install.sh; then
  fail 'Cockpit storage controls must remain disabled'
fi

grep -Fq 'systemctl disable --now rtslib-fb-targetctl.service' payload/install.sh || fail 'iSCSI target service must remain disabled'
bash -n scripts/storcore-update || fail "sintaxe do updater inválida"
grep -q 'gpgv --keyring' scripts/storcore-update || fail "updater não verifica assinatura GPG"
grep -q 'Build StorCore OS' .github/workflows/build-iso.yml || fail "workflow de build remoto ausente"
grep -q 'storcore-update' payload/install.sh || fail "updater StorCore não instalado no bootstrap"
grep -q 'storage' nocloud/user-data || fail "seleção de storage não está interativa"
grep -Fq 's=/cdrom/nocloud/' build-iso.sh || fail "seed NoCloud não aponta para /cdrom/nocloud/"
grep -Fq '/r510/r510-payload.tar.gz' build-iso.sh || fail "builder não inclui o payload no caminho esperado"
grep -Fq '/cdrom/r510/r510-payload.tar.gz' nocloud/user-data || fail "Autoinstall não lê o payload do caminho esperado"

# The initiator service must not be enabled on the target appliance bootstrap.
if grep -Eq 'systemctl enable --now iscsid' payload/install.sh; then
  fail "open-iscsi initiator não deve ser habilitado no target"
fi

python3 -m py_compile payload/web/server.py payload/scripts/storage-ops.py || fail "Python inválido"
grep -q 'storcore-web.service' payload/install.sh || fail "serviço independente ausente"
grep -q 'AF_NETLINK' payload/systemd/storcore-web.service || fail "acesso de leitura às interfaces Netlink ausente"
grep -q 'listen .*:443 ssl' payload/install.sh || fail "HTTPS na 443 ausente"
grep -q 'disable --now cockpit.socket' payload/install.sh || fail "Cockpit não foi desativado"
echo "OK: validações estáticas concluídas. Isso não substitui testes de instalação, iSCSI, MPIO ou UNMAP."
