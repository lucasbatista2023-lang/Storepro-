# Roadmap

## Fase 0 — Repositório e instalação base

- [x] Estrutura inicial GitHub.
- [x] Ubuntu Server 24.04 Minimal no Autoinstall.
- [x] Escolha do disco de instalação interativa.
- [ ] Build ISO reproduzível e validado em VM.
- [ ] Boot/instalação validado no Dell R510.

## Fase 1 — Inventário read-only

- [ ] Inventário confiável PERC H700 / discos / baias / serial / WWN.
- [ ] Inventário de rede e identificação dos quatro caminhos iSCSI.
- [ ] Estado de LVM, targetcli, sessões e multipath.
- [x] Painel web independente com status, rede, discos e serviços.
- [x] Fluxos protegidos para endereços de interface e allowlist inicial de tuning de kernel.

## Fase 2 — Base iSCSI

- [ ] Definir backend LIO e modelo de LUN.
- [ ] Criar target/LUN apenas em ambiente de laboratório.
- [ ] ACL por IQN e isolamento por interfaces.
- [ ] Testar VMware ESXi e MPIO.

## Fase 3 — UNMAP

- [ ] Validar LVM thin + LIO + SCSI UNMAP.
- [ ] Confirmar VAAI Delete no ESXi.
- [ ] Medir recuperação efetiva de extents.
- [ ] Liberar configuração somente após testes.

## Fase 4 — Segurança de operações

- [ ] Implementar senha mestre por operação.
- [ ] Plano de execução e análise de impacto.
- [ ] Confirmação final por alvo (serial/WWN/IQN/LUN).
- [ ] Auditoria e bloqueio de operações com sessões/VMs afetadas.

## Fase 5 — Gerenciamento avançado

- [ ] Criar novo Virtual Disk na H700, após integração segura.
- [ ] Expansão/OCE somente quando suportada e testada.
- [ ] Gerenciar PV/VG/LV/thin-pool.
- [ ] Tuning de kernel com default, atual, recomendado e rollback.
- [ ] Auditoria de serviços desnecessários sem remoção automática.
- [ ] Cache SSD somente após avaliação de PLP e testes.

## Fase 6 — Backup e recuperação

- [ ] Validar backup diário e Google Drive crypt.
- [ ] Restore staging com comparação de hardware.
- [ ] Restauração guiada com senha mestre.
- [ ] Estratégia separada de backup de dados das VMs.


## Atualização sem reinstalação
- [x] Cliente inicial de atualização por GitHub Releases.
- [x] Verificação de assinatura GPG e SHA256 antes da aplicação.
- [x] Snapshot e rollback dos arquivos da aplicação.
- [x] Workflow de build remoto da ISO via GitHub Actions.
- [ ] Publicar e validar a chave pública oficial de release.
- [ ] Testar update/rollback em VM descartável e em instalação limpa do Ubuntu.
- [ ] Implementar assinatura e publicação de release de forma operacional com secrets protegidos.
