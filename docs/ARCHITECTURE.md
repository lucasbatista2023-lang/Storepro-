# Arquitetura técnica

## Escopo

Appliance dedicado a iSCSI para VMware. NFS não faz parte do escopo atual.

## Camadas

1. Hardware: Dell R510, PERC H700, discos SAS e SSDs SATA onboard.
2. Sistema: Ubuntu Server 24.04 LTS Minimal.
3. Administração: aplicação StorCore independente em HTTPS/443, conta própria e backend local na interface de loopback.
4. RAID: Virtual Disks apresentados pela PERC H700.
5. Volumes: LVM; LVM Thin somente após validar discard, metadados, monitoramento e comportamento de falta de espaço.
6. Target: Linux LIO (`targetcli-fb`).
7. Rede: quatro interfaces físicas independentes de 1GbE para iSCSI; uma interface de 1GbE para administração.
8. Hypervisor: VMware ESXi com VMFS6 e MPIO.

## Rede iSCSI

- Não usar bonding/LACP nas quatro interfaces iSCSI.
- Planejar sub-redes distintas ou VLANs isoladas por caminho.
- MTU inicial 1500; jumbo frames somente após validação de toda a cadeia.
- Não compartilhar a interface de gerenciamento com tráfego iSCSI.
- Quatro portas de 1GbE não significam 4Gbps em uma única sessão; o resultado depende de multipath, filas, workload, switches e ESXi.

## Expansão

Criar um novo Virtual Disk na H700 e adicioná-lo como novo PV/VG ou pool deve ser o caminho preferencial quando isso evita mexer no RAID principal. Expansão/OCE de Virtual Disk existente depende de nível RAID, firmware, layout e suporte real da PERC; não assumir que RAID10 possa ser expandido online.

## Cache SSD

O SSD de 480 GB permanece reservado. Não ativar read-write cache antes de validar PLP, endurance, UPS, comportamento em falha, recuperação e compatibilidade do backend. Sem proteção contra perda de energia adequada, preferir não habilitar write-back.

## Estado

Criação de VG em disco vazio e LUN iSCSI novo agora usa autorização mestre por operação e plano de impacto. A integração requer validação em host de laboratório com initiator real antes de ser considerada pronta para produção. RAID/PERC, cache SSD, alterações de rede, exclusões e UNMAP permanecem bloqueados.
