#!/usr/bin/env bash
# Daily configuration backup, encrypted locally and uploaded through rclone crypt.
set -Eeuo pipefail
umask 077

BACKUP_DIR=/var/lib/r510-storage/backups
PASSFILE=/etc/r510-storage/backup.passphrase
LOG=/var/log/r510-storage/daily-backup.log
mkdir -p "$BACKUP_DIR" /var/log/r510-storage
exec >>"$LOG" 2>&1

log() { printf '[%s] %s\n' "$(date -Is)" "$*"; }
if [[ "$EUID" -ne 0 ]]; then log 'ERRO: precisa executar como root.'; exit 1; fi
if [[ ! -s "$PASSFILE" ]]; then log "ERRO: arquivo de senha ausente: $PASSFILE. Backup automático não executado."; exit 10; fi
chmod 600 "$PASSFILE"

# Avoid overlapping scheduled/manual runs.
exec 9>/run/lock/r510-daily-backup.lock
if ! flock -n 9; then log 'Outro backup já está em execução; encerrando.'; exit 0; fi

log 'Iniciando exportação de configuração.'
PASSPHRASE="$(tr -d '\r\n' < "$PASSFILE")"
if [[ -z "$PASSPHRASE" ]]; then log "ERRO: senha GPG vazia."; exit 11; fi
if ! printf '%s\n' "$PASSPHRASE" | R510_ENCRYPT=1 /usr/local/sbin/r510-export-config "$BACKUP_DIR"; then
  log 'ERRO: geração do backup falhou.'
  exit 20
fi
LATEST="$(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'r510-config-*.tar.gz.gpg' -printf '%T@ %p\n' | sort -nr | head -n1 | cut -d' ' -f2-)"
if [[ -z "$LATEST" || ! -s "$LATEST" ]]; then log 'ERRO: arquivo criptografado não encontrado.'; exit 21; fi
log "Backup local criado: $(basename "$LATEST")"

# Upload only through the preconfigured rclone crypt remote.
UPLOAD_FAILED=0
if /usr/local/sbin/r510-upload-gdrive "$LATEST"; then
  log 'Upload criptografado ao Google Drive concluído.'
else
  rc=$?
  log "ALERTA: upload ao Google Drive falhou (código $rc). Backup local preservado."
  UPLOAD_FAILED=1
fi

# Keep ten days locally. This removes only this appliance's generated encrypted config archives.
find "$BACKUP_DIR" -maxdepth 1 -type f -name 'r510-config-*.tar.gz.gpg' -mmin +14400 -print -delete | while IFS= read -r f; do log "Retenção local: removido $(basename "$f")"; done
log 'Rotina diária finalizada.'
if [[ "$UPLOAD_FAILED" -eq 1 ]]; then exit 30; fi
