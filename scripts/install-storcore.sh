#!/usr/bin/env bash
# Installs StorCore on an existing Ubuntu Server 24.04 host; does not reinstall OS or alter disks.
set -Eeuo pipefail
umask 077

REPO='lucasbatista2023-lang/Storepro-'
BRANCH='main'
URL="https://codeload.github.com/${REPO}/tar.gz/refs/heads/${BRANCH}"
WORK=''
cleanup() { [[ -z "$WORK" || ! -d "$WORK" ]] || rm -rf -- "$WORK"; }
trap cleanup EXIT

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Execute como root: sudo $0" >&2
  exit 1
fi
if [[ ! -r /etc/os-release ]]; then
  echo 'Não foi possível identificar o sistema operacional.' >&2
  exit 1
fi
# shellcheck disable=SC1091
. /etc/os-release
if [[ "${ID:-}" != ubuntu || "${VERSION_ID:-}" != 24.04 ]]; then
  echo "Requer Ubuntu Server 24.04; detectado: ${PRETTY_NAME:-desconhecido}. Nenhuma alteração foi feita." >&2
  exit 1
fi
for tool in curl tar; do
  command -v "$tool" >/dev/null || { echo "Comando obrigatório ausente: $tool" >&2; exit 1; }
done

WORK="$(mktemp -d /var/tmp/storcore-installer.XXXXXX)"
mkdir "$WORK/source" "$WORK/payload"
curl --fail --silent --show-error --location --retry 3 "$URL" -o "$WORK/source.tar.gz"
tar -xzf "$WORK/source.tar.gz" --no-same-owner --no-same-permissions --strip-components=1 -C "$WORK/source"
[[ -s "$WORK/source/payload/install.sh" && -s "$WORK/source/payload/profile.json" && -s "$WORK/source/payload/web/server.py" ]] || {
  echo 'O pacote baixado não contém o bootstrap StorCore esperado.' >&2
  exit 1
}
cp -a "$WORK/source/payload/." "$WORK/payload/"
chmod 0750 "$WORK/payload/install.sh" "$WORK/payload/scripts/storage-ops.py"
chmod 0750 "$WORK/payload/scripts/"*.sh
export STORCORE_PAYLOAD_ROOT="$WORK/payload"
echo 'Instalando StorCore no Ubuntu existente. Nenhuma partição ou disco será configurado por este instalador.'
bash "$WORK/payload/install.sh"
echo 'StorCore instalado. Acesse a interface independente HTTPS, crie sua conta StorCore e configure a senha mestre. Discos não foram alterados.'
