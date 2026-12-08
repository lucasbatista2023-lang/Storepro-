#!/usr/bin/env bash
set -euo pipefail
LOG=/var/log/r510-storage-install.log
exec > >(tee -a "$LOG") 2>&1

echo "=== StorCore bootstrap $(date -Is) ==="
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install --no-install-recommends -y cockpit smartmontools lvm2 thin-provisioning-tools targetcli-fb sysstat nvme-cli pciutils lsscsi sg3-utils ethtool ufw curl ca-certificates jq gpg rclone fio
systemctl disable --now rtslib-fb-targetctl.service 2>/dev/null || true

install -d -m 0750 /etc/r510-storage /var/lib/r510-storage /var/log/r510-storage
cat > /etc/r510-storage/version <<'EOF'
1.8.3-dev-buildfix
EOF
install -m 0640 /opt/profile.json /etc/r510-storage/profile.json
install -d -m 0750 /usr/local/sbin
install -m 0750 /opt/scripts/export-config.sh /usr/local/sbin/r510-export-config
install -m 0750 /opt/scripts/stage-restore.sh /usr/local/sbin/r510-stage-restore
install -m 0750 /opt/scripts/upload-gdrive.sh /usr/local/sbin/r510-upload-gdrive
install -m 0750 /opt/scripts/update.sh /usr/local/sbin/storcore-update
ln -sfn storcore-update /usr/local/sbin/r510-update
install -m 0750 /opt/scripts/daily-backup.sh /usr/local/sbin/r510-daily-backup
install -m 0644 /opt/systemd/r510-daily-backup.service /etc/systemd/system/r510-daily-backup.service
install -m 0644 /opt/systemd/r510-daily-backup.timer /etc/systemd/system/r510-daily-backup.timer
install -d -m 0700 /var/lib/r510-storage/backups
cat > /etc/r510-storage/update.conf <<'EOF'
# Configure with your GitHub owner/repository before using storcore-update.
# GITHUB_REPOSITORY=OWNER/storcore
EOF
chmod 0600 /etc/r510-storage/update.conf

cat > /etc/r510-storage/README <<'EOF'
StorCore v1.8.3-dev-buildfix — Dell R510 reference platform
Perfil: dois SSDs SATA diretamente na placa-mae (SO dedicado + cache 480GB); PERC H700 dedicada aos SAS; 4 portas iSCSI 1GbE independentes com MPIO planejado; 1 porta de gerenciamento 1GbE; exportacao e staging seguro de configuracoes.
Esta versão fornece inventário e prepara ferramentas; recursos de escrita permanecem bloqueados. Escrita/alterações ainda não estão habilitadas.
Não execute operações destrutivas em discos sem validar modelo, serial, RAID e destino.
EOF

# Página Cockpit: inventário somente leitura.
install -d -m 0755 /usr/share/cockpit/r510-storage
install -m 0644 /opt/cockpit/r510-storage/manifest.json /usr/share/cockpit/r510-storage/manifest.json
install -m 0644 /opt/cockpit/r510-storage/index.html /usr/share/cockpit/r510-storage/index.html
install -m 0644 /opt/cockpit/r510-storage/r510.js /usr/share/cockpit/r510-storage/r510.js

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

echo "Bootstrap concluído. Cockpit: https://<IP-do-servidor>:9090"
