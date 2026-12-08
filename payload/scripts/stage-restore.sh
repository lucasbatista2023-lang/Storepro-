#!/usr/bin/env bash
# Safe restore helper: verifies and stages a bundle; does NOT apply configs.
set -euo pipefail
umask 077

if [[ "${EUID}" -ne 0 ]]; then
  echo "Execute como root: sudo $0 arquivo.tar.gz[.gpg]" >&2
  exit 1
fi
if [[ $# -ne 1 || ! -f "$1" ]]; then
  echo "Uso: sudo $0 /caminho/r510-config-....tar.gz[.gpg]" >&2
  exit 1
fi

INPUT="$(realpath "$1")"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
ARCHIVE="$INPUT"

if [[ "$INPUT" == *.gpg ]]; then
  command -v gpg >/dev/null 2>&1 || { echo "Instale gnupg para descriptografar."; exit 1; }
  IFS= read -r GPG_PASSPHRASE || { echo "Senha de descriptografia não recebida."; exit 1; }
  [[ -n "$GPG_PASSPHRASE" ]] || { echo "Senha de descriptografia vazia."; exit 1; }
  printf "%s" "$GPG_PASSPHRASE" | gpg --batch --yes --pinentry-mode loopback --passphrase-fd 0 --output "${WORK}/bundle.tar.gz" --decrypt "$INPUT"
  ARCHIVE="${WORK}/bundle.tar.gz"
fi

tar -tzf "$ARCHIVE" >/dev/null
mkdir -p /var/lib/r510-storage/restore-staging
tar -xzf "$ARCHIVE" -C /var/lib/r510-storage/restore-staging
chmod -R go-rwx /var/lib/r510-storage/restore-staging

BUNDLE_DIR="$(find /var/lib/r510-storage/restore-staging -mindepth 1 -maxdepth 1 -type d -name 'r510-config-*' | sort | tail -n1)"
[[ -n "$BUNDLE_DIR" ]] || { echo "Bundle inválido: diretório esperado não encontrado."; exit 1; }

if [[ -f "${BUNDLE_DIR}/metadata/SHA256SUMS" ]]; then
  (cd "$BUNDLE_DIR" && sha256sum -c metadata/SHA256SUMS)
fi

echo
echo "Bundle verificado e colocado em:"
echo "$BUNDLE_DIR"
echo
echo "NENHUMA configuração foi aplicada."
echo "Revise antes de qualquer ação:"
echo "  - storage/lsblk.json, blkid.txt e inventário PERC"
echo "  - storage/lvm-metadata/ e UUIDs"
echo "  - storage/fstab"
echo "  - network/netplan/"
echo "  - iscsi/target-config e iscsi/targetcli-saveconfig.json"
echo
echo "A restauração automática será implementada no painel em versão futura,"
echo "com comparação de hardware, validação, aviso de impacto, senha mestre e confirmação."
