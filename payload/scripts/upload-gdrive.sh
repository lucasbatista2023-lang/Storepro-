#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ "${EUID}" -ne 0 ]]; then
  echo "Execute como root." >&2
  exit 1
fi
if [[ $# -ne 1 || ! -f "$1" ]]; then
  echo "Uso: r510-upload-gdrive /caminho/backup" >&2
  exit 1
fi

ARCHIVE="$(realpath "$1")"
command -v rclone >/dev/null 2>&1 || { echo "rclone não instalado."; exit 1; }

# Require a preconfigured crypt remote so backup contents are encrypted before leaving the server.
if ! rclone listremotes | grep -qx 'gdrive-crypt:'; then
  echo "Remote gdrive-crypt: não configurado. Configure Google Drive + crypt no rclone primeiro."
  exit 2
fi
TYPE="$(rclone config show gdrive-crypt 2>/dev/null | awk -F' *= *' '/^type[[:space:]]*=/ {print $2; exit}')"
if [[ "$TYPE" != "crypt" ]]; then
  echo "O remote gdrive-crypt precisa ser do tipo crypt para criptografia local antes do upload."
  exit 3
fi

rclone copy "$ARCHIVE" "gdrive-crypt:r510-storage-backups" \
  --checkers 4 --transfers 2 --retries 3 --low-level-retries 10
echo "Upload concluído para Google Drive (remote criptografado): $(basename "$ARCHIVE")"
