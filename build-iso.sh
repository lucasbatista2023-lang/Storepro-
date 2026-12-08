#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK="${ROOT}/.build"
DIST="${ROOT}/dist"
OUT="${DIST}/storcore-ubuntu-24.04-minimal-amd64.iso"
ISO_NAME="ubuntu-24.04.5-live-server-amd64.iso"
ISO_URL="https://releases.ubuntu.com/24.04.5/${ISO_NAME}"

for bin in xorriso curl python3 tar gzip file sha256sum awk grep; do
  command -v "$bin" >/dev/null 2>&1 || { echo "Dependência ausente: $bin" >&2; exit 1; }
done

mkdir -p "$WORK" "$DIST"
if [[ -n "${UBUNTU_ISO:-}" ]]; then
  ISO="$(realpath "$UBUNTU_ISO")"
  [[ -s "$ISO" ]] || { echo "ISO não encontrada ou vazia: $ISO" >&2; exit 1; }
else
  ISO="${WORK}/${ISO_NAME}"
  if [[ ! -s "$ISO" ]]; then
    echo "Baixando ISO oficial Ubuntu Server 24.04 LTS..."
    curl -fL --retry 3 --retry-delay 2 "$ISO_URL" -o "$ISO"
  fi
fi

file "$ISO" | grep -qiE 'ISO 9660|boot sector|data' || {
  echo "O arquivo informado não parece ser uma ISO válida: $ISO" >&2; exit 1;
}

# Validate the Minimal source against the exact ISO being remastered.
xorriso -osirrox on -indev "$ISO" -extract /casper/install-sources.yaml "$WORK/install-sources.yaml" >/dev/null 2>&1 || {
  echo "Não foi possível ler /casper/install-sources.yaml da ISO." >&2
  exit 1
}
grep -qE '^[[:space:]]*id:[[:space:]]*ubuntu-server-minimal([[:space:]]|$)' "$WORK/install-sources.yaml" || {
  echo "A ISO fornecida não declara ubuntu-server-minimal. Não vou gerar uma ISO com origem de instalação presumida." >&2
  exit 1
}

# Optional checksum verification. Set UBUNTU_SHA256 to the official SHA256
# published for the exact ISO file downloaded by the administrator.
if [[ -n "${UBUNTU_SHA256:-}" ]]; then
  ACTUAL="$(sha256sum "$ISO" | awk '{print $1}')"
  [[ "$ACTUAL" == "$UBUNTU_SHA256" ]] || {
    echo "SHA256 da ISO Ubuntu não confere. Esperado: ${UBUNTU_SHA256}; obtido: ${ACTUAL}" >&2
    exit 1
  }
fi

if [[ -e "$OUT" ]]; then
  read -r -p "A saída já existe. Sobrescrever? [s/N] " ans
  [[ "${ans,,}" == "s" ]] || exit 1
  rm -f "$OUT" "$OUT.sha256"
fi

rm -rf "${WORK}/extract"
mkdir -p "${WORK}/extract"
xorriso -osirrox on -indev "$ISO" -extract /boot/grub/grub.cfg "${WORK}/grub.cfg" >/dev/null 2>&1
chmod u+w "${WORK}/grub.cfg"

python3 - "${WORK}/grub.cfg" <<'PY'
import sys
p = sys.argv[1]
s = open(p, encoding="utf-8").read()
import re
pattern = r"(?m)^([ \t]*linux[ \t]+)/casper/vmlinuz(?=[ \t]|$)"
s, count = re.subn(pattern, r"\1/casper/vmlinuz autoinstall ds=nocloud\;s=/cdrom/nocloud/", s, count=1)
if count != 1:
    raise SystemExit("Não encontrei uma linha GRUB de kernel /casper/vmlinuz; ISO não modificada.")
open(p, "w", encoding="utf-8").write(s)
PY

# Keep the payload source tree in Git; generate the archive only during build.
tar -C "${ROOT}/payload" -czf "${WORK}/r510-payload.tar.gz" .

xorriso -indev "$ISO" -outdev "$OUT" \
  -boot_image any replay \
  -map "${ROOT}/nocloud/user-data" /nocloud/user-data \
  -map "${ROOT}/nocloud/meta-data" /nocloud/meta-data \
  -map "${WORK}/grub.cfg" /boot/grub/grub.cfg \
  -map "${WORK}/r510-payload.tar.gz" /r510/r510-payload.tar.gz \
  -commit >/dev/null

[[ -s "$OUT" ]] || { echo "Falha ao gerar ISO." >&2; exit 1; }
sha256sum "$OUT" | tee "${OUT}.sha256"
echo
echo "ISO criada: $OUT"
echo "ATENÇÃO: teste primeiro em VM com discos virtuais descartáveis e depois no R510 sem discos de dados conectados."
