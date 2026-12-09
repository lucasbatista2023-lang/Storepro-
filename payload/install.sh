#!/usr/bin/env bash
set -euo pipefail
LOG=/var/log/storcore-install.log
exec > >(tee -a "$LOG") 2>&1
PAYLOAD_ROOT="${STORCORE_PAYLOAD_ROOT:-/opt}"
[[ -s "$PAYLOAD_ROOT/profile.json" && -f "$PAYLOAD_ROOT/web/server.py" && -f "$PAYLOAD_ROOT/scripts/storage-ops.py" ]] || { echo "Payload StorCore inválido: $PAYLOAD_ROOT" >&2; exit 1; }
[[ $EUID -eq 0 ]] || { echo "Execute como root." >&2; exit 1; }

echo "=== Instalação StorCore independente $(date -Is) ==="
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install --no-install-recommends --no-upgrade -y python3 nginx openssl smartmontools lvm2 thin-provisioning-tools targetcli-fb sysstat nvme-cli pciutils lsscsi sg3-utils ethtool ufw curl ca-certificates jq gpg rclone fio ipmitool

# Não sobrescrever nem remover configurações do target existentes.
if systemctl is-active --quiet rtslib-fb-targetctl.service || targetcli ls 2>/dev/null | grep -Eq 'iqn\.[0-9]{4}-[0-9]{2}\.'; then
  echo "Configuração iSCSI existente ou serviço ativo detectado; preservando configuração e serviço."
else
  systemctl disable --now rtslib-fb-targetctl.service 2>/dev/null || true
fi

install -d -m 0750 /etc/r510-storage /var/lib/r510-storage /var/log/r510-storage /var/lib/storcore-web
install -d -m 0755 /etc/target /etc/rtslib-fb-target /etc/iscsi /etc/netplan /etc/sysctl.d
chmod 0700 /var/lib/storcore-web
printf '%s\n' '1.8.3-dev-buildfix' > /etc/r510-storage/version
install -m 0640 "$PAYLOAD_ROOT/profile.json" /etc/r510-storage/profile.json
install -d -m 0750 /usr/local/sbin
for pair in 'export-config.sh:r510-export-config' 'stage-restore.sh:r510-stage-restore' 'upload-gdrive.sh:r510-upload-gdrive' 'update.sh:storcore-update' 'daily-backup.sh:r510-daily-backup' 'install-perc-cli.sh:storcore-install-perc-cli'; do
  src=${pair%%:*}; dst=${pair#*:}; install -m 0750 "$PAYLOAD_ROOT/scripts/$src" "/usr/local/sbin/$dst"
done
ln -sfn storcore-update /usr/local/sbin/r510-update
install -m 0750 "$PAYLOAD_ROOT/scripts/storage-ops.py" /usr/local/sbin/storcore-storage-ops
install -m 0644 "$PAYLOAD_ROOT/systemd/r510-daily-backup.service" /etc/systemd/system/r510-daily-backup.service
install -m 0644 "$PAYLOAD_ROOT/systemd/r510-daily-backup.timer" /etc/systemd/system/r510-daily-backup.timer
install -d -m 0700 /var/lib/r510-storage/backups
if [[ ! -e /etc/r510-storage/update.conf ]]; then
  cat > /etc/r510-storage/update.conf <<'EOF'
# Configure a GitHub repository before using storcore-update.
# GITHUB_REPOSITORY=OWNER/REPOSITORY
EOF
  chmod 0600 /etc/r510-storage/update.conf
fi
cat > /etc/r510-storage/README <<'EOF'
StorCore v1.8.3-dev-buildfix — painel web independente do Cockpit.
O painel apresenta inventário, rede e serviços; oferece planos protegidos para volume, LUN, endereços de rede e parâmetros de kernel permitidos.
Operações em disco seguem indisponíveis por padrão. Não remover, formatar ou inicializar discos sem identificar modelo, serial e destino.
EOF

install -d -m 0755 /usr/share/storcore/web
install -m 0644 "$PAYLOAD_ROOT/web/server.py" /usr/share/storcore/web/server.py
install -m 0644 "$PAYLOAD_ROOT/web/index.html" /usr/share/storcore/web/index.html
install -m 0644 "$PAYLOAD_ROOT/web/app.js" /usr/share/storcore/web/app.js
install -m 0644 "$PAYLOAD_ROOT/web/app.css" /usr/share/storcore/web/app.css

install -m 0644 "$PAYLOAD_ROOT/systemd/storcore-web.service" /etc/systemd/system/storcore-web.service

MGMT_IP="$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([^ ]*\).*/\1/p' | head -n1)"
if [[ ! "$MGMT_IP" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
  MGMT_IP="$(hostname -I | awk '{print $1}')"
fi
[[ "$MGMT_IP" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || { echo "Não foi possível identificar IPv4 de gerenciamento. Nada foi alterado na porta 443." >&2; exit 1; }
if ss -H -ltn 'sport = :443' | grep -q . && ! systemctl is-active --quiet cockpit.socket; then
  echo "Porta 443 pertence a outro serviço; preservando-o e abortando a publicação web." >&2
  exit 1
fi

install -d -m 0700 /etc/storcore/tls
if [[ ! -s /etc/storcore/tls/server.crt || ! -s /etc/storcore/tls/server.key ]]; then
  openssl req -x509 -nodes -newkey rsa:3072 -sha256 -days 825 -keyout /etc/storcore/tls/server.key -out /etc/storcore/tls/server.crt -subj "/CN=$MGMT_IP" -addext "subjectAltName=IP:$MGMT_IP" -addext "keyUsage=digitalSignature,keyEncipherment" -addext "extendedKeyUsage=serverAuth"
  chmod 0600 /etc/storcore/tls/server.key
fi
cat > /etc/nginx/sites-available/storcore <<EOF
server {
    listen ${MGMT_IP}:443 ssl;
    server_name ${MGMT_IP};
    ssl_certificate /etc/storcore/tls/server.crt;
    ssl_certificate_key /etc/storcore/tls/server.key;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_session_cache shared:StorCoreTLS:10m;
    ssl_session_timeout 10m;
    client_max_body_size 1m;
    location / {
        proxy_pass http://127.0.0.1:9180;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_read_timeout 60s;
        proxy_buffering off;
    }
}
EOF
ln -sfn /etc/nginx/sites-available/storcore /etc/nginx/sites-enabled/storcore
# Remove only the stock default-site symlink so nginx does not expose port 80.
if [[ -L /etc/nginx/sites-enabled/default && "$(readlink -f /etc/nginx/sites-enabled/default)" == /etc/nginx/sites-available/default ]]; then
  rm /etc/nginx/sites-enabled/default
fi
nginx -t

systemctl daemon-reload
systemctl enable --now storcore-web.service
if systemctl is-active --quiet cockpit.socket; then
  systemctl disable --now cockpit.socket
fi
systemctl stop cockpit.service 2>/dev/null || true
if ! systemctl enable nginx || ! systemctl restart nginx; then
  systemctl stop nginx 2>/dev/null || true
  systemctl enable --now cockpit.socket 2>/dev/null || true
  echo "Falha ao ativar nginx; Cockpit foi reativado como rollback. Veja $LOG" >&2
  exit 1
fi

# Keep the target disabled until an administrator explicitly creates its first LUN.
systemctl daemon-reload
if [[ -s /etc/r510-storage/backup.passphrase ]] && rclone listremotes 2>/dev/null | grep -qx 'gdrive-crypt:'; then
  systemctl enable --now r510-daily-backup.timer
else
  echo "Timer diário instalado e desabilitado até configurar a senha local e o remote gdrive-crypt."
fi

echo "StorCore instalado. Abra https://${MGMT_IP}/ e crie a primeira conta StorCore."
echo "O certificado inicial é autoassinado; valide a identidade local antes de aceitar o aviso do navegador."
echo "Cockpit não está ativo; o inventário dos discos foi apenas consultado, sem modificações."
