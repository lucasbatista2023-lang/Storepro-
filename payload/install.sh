#!/usr/bin/env bash
set -euo pipefail
LOG=/var/log/r510-storage-install.log
exec > >(tee -a "$LOG") 2>&1
PAYLOAD_ROOT="${STORCORE_PAYLOAD_ROOT:-/opt}"
[[ -s "$PAYLOAD_ROOT/profile.json" && -x "$PAYLOAD_ROOT/scripts/export-config.sh" ]] || { echo "Payload inválido: $PAYLOAD_ROOT" >&2; exit 1; }

echo "=== StorCore bootstrap $(date -Is) ==="
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install --no-install-recommends --no-upgrade -y python3 cockpit smartmontools lvm2 thin-provisioning-tools targetcli-fb sysstat nvme-cli pciutils lsscsi sg3-utils ethtool ufw curl ca-certificates jq gpg rclone fio
if ! targetcli ls 2>/dev/null | grep -Eq 'iqn\.[0-9]{4}-[0-9]{2}\.'; then
  systemctl disable --now rtslib-fb-targetctl.service 2>/dev/null || true
else
  echo "Targets iSCSI existentes detectados; preservando configuração e serviço."
fi

install -d -m 0750 /etc/r510-storage /var/lib/r510-storage /var/log/r510-storage
cat > /etc/r510-storage/version <<'EOF'
1.8.3-dev-buildfix
EOF
install -m 0640 "$PAYLOAD_ROOT/profile.json" /etc/r510-storage/profile.json
install -d -m 0750 /usr/local/sbin
install -m 0750 "$PAYLOAD_ROOT/scripts/export-config.sh" /usr/local/sbin/r510-export-config
install -m 0750 "$PAYLOAD_ROOT/scripts/stage-restore.sh" /usr/local/sbin/r510-stage-restore
install -m 0750 "$PAYLOAD_ROOT/scripts/upload-gdrive.sh" /usr/local/sbin/r510-upload-gdrive
install -m 0750 "$PAYLOAD_ROOT/scripts/update.sh" /usr/local/sbin/storcore-update
ln -sfn storcore-update /usr/local/sbin/r510-update
install -m 0750 "$PAYLOAD_ROOT/scripts/daily-backup.sh" /usr/local/sbin/r510-daily-backup
install -m 0750 "$PAYLOAD_ROOT/scripts/storage-ops.py" /usr/local/sbin/storcore-storage-ops
install -m 0644 "$PAYLOAD_ROOT/systemd/r510-daily-backup.service" /etc/systemd/system/r510-daily-backup.service
install -m 0644 "$PAYLOAD_ROOT/systemd/r510-daily-backup.timer" /etc/systemd/system/r510-daily-backup.timer
install -d -m 0700 /var/lib/r510-storage/backups
if [[ ! -e /etc/r510-storage/update.conf ]]; then
cat > /etc/r510-storage/update.conf <<'EOF'
# Configure with your GitHub owner/repository before using storcore-update.
# GITHUB_REPOSITORY=OWNER/storcore
EOF
chmod 0600 /etc/r510-storage/update.conf
fi

cat > /etc/r510-storage/README <<'EOF'
StorCore v1.8.3-dev-buildfix — Dell R510 reference platform
Perfil: dois SSDs SATA diretamente na placa-mae (SO dedicado + cache 480GB); PERC H700 dedicada aos SAS; 4 portas iSCSI 1GbE independentes com MPIO planejado; 1 porta de gerenciamento 1GbE; exportacao e staging seguro de configuracoes.
Esta versão oferece criação protegida de VG em disco vazio e novo LUN iSCSI com CHAP/ACL/portal dedicado. RAID/PERC, cache, exclusões, filesystem e rede seguem indisponíveis.
Não execute operações destrutivas em discos sem validar modelo, serial, RAID e destino.
EOF

# Página Cockpit: inventário somente leitura.
install -d -m 0755 /usr/share/cockpit/r510-storage
install -m 0644 "$PAYLOAD_ROOT/cockpit/r510-storage/manifest.json" /usr/share/cockpit/r510-storage/manifest.json
install -m 0644 "$PAYLOAD_ROOT/cockpit/r510-storage/index.html" /usr/share/cockpit/r510-storage/index.html
install -m 0644 "$PAYLOAD_ROOT/cockpit/r510-storage/r510.js" /usr/share/cockpit/r510-storage/r510.js
install -m 0644 "$PAYLOAD_ROOT/cockpit/r510-storage/r510.css" /usr/share/cockpit/r510-storage/r510.css

# Prefer HTTPS on 443 bound to the active management route. Preserve an existing listener.
if ! ss -H -ltn 'sport = :443' | grep -q .; then
  MGMT_IP="$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([^ ]*\).*/\1/p' | head -n1)"
  if [[ "$MGMT_IP" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
    install -d -m 0755 /etc/systemd/system/cockpit.socket.d
    cat > /etc/systemd/system/cockpit.socket.d/port.conf <<EOF
[Socket]
ListenStream=
ListenStream=${MGMT_IP}:443
EOF
    systemctl daemon-reload
    systemctl restart cockpit.socket
  else
    echo "AVISO: rota de gerenciamento não identificada; Cockpit permanece na porta padrão 9090."
  fi
else
  echo "Listener existente em 443 preservado. Verifique se pertence ao Cockpit."
fi

systemctl enable --now cockpit.socket
# This appliance is an iSCSI TARGET. Do not enable the open-iscsi initiator here.

# Não alterar o firewall automaticamente: a sub-rede de gerenciamento e os
# caminhos iSCSI precisam ser definidos pelo administrador antes de aplicar regras.

# Automatic backup is deliberately not enabled until the administrator provisions
# the local encryption passphrase and configures the rclone crypt remote.
systemctl daemon-reload
if [[ -s /etc/r510-storage/backup.passphrase ]] && rclone listremotes 2>/dev/null | grep -qx 'gdrive-crypt:'; then
  systemctl enable --now r510-daily-backup.timer
else
  echo "ATENÇÃO: timer diário instalado, mas desabilitado até configurar /etc/r510-storage/backup.passphrase e o remote rclone gdrive-crypt:."
fi

echo "Bootstrap concluído. Acesse a porta HTTPS exibida em: systemctl show cockpit.socket -p Listen"
