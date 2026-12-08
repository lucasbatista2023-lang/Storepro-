# Backup e restauração

## Política

- Backup de configuração/inventário diário às 02:00.
- Retenção local de 10 dias.
- Criptografia GPG local AES-256.
- Upload para Google Drive via `rclone crypt`.
- Falha no upload não apaga a cópia local.

## Configuração do Google Drive

Configurar no próprio servidor os remotes `gdrive:` e `gdrive-crypt:`. O segundo deve ser do tipo `crypt`, apontando para `gdrive:r510-storage-backups`. Preservar a senha e o salt do crypt remote fora do servidor. Proteger o arquivo de configuração do rclone.

## Senha local

Criar `/etc/r510-storage/backup.passphrase` com dono root e permissão 0600. A senha deve ser guardada em local seguro independente do servidor. Perder essa senha pode tornar os backups GPG irrecuperáveis.

## Ativação

Depois de configurar e testar o remote e o arquivo de senha:

```bash
rclone lsd gdrive-crypt:
systemctl enable --now r510-daily-backup.timer
systemctl start r510-daily-backup.service
systemctl status r510-daily-backup.service --no-pager
journalctl -u r510-daily-backup.service -n 80 --no-pager
systemctl list-timers r510-daily-backup.timer
```

## Limites

O backup atual é de configuração e inventário selecionado. Não inclui conteúdo de VMFS, LUNs, VMDKs, arquivos de VMs ou dados de aplicações. Não é backup de dados e não substitui uma estratégia de backup das VMs.

A restauração atual apenas valida e prepara o arquivo em staging. Não recria RAID, não formata, não cria PV/VG/LV e não aplica automaticamente configurações. A futura restauração guiada exigirá comparação de serial/WWN, layout RAID, UUIDs, IQNs e backstore paths, além do fluxo de senha mestre.
