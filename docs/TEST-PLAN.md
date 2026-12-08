# Plano de testes antes de produção

## Fase 1 — Build

- [ ] Builder executa em Ubuntu 24.04/26.04 x86_64.
- [ ] ISO original é oficial e checksum foi validado.
- [ ] `casper/install-sources.yaml` contém `ubuntu-server-minimal`.
- [ ] ISO customizada inicializa em BIOS e UEFI conforme firmware disponível.
- [ ] GRUB carrega o seed NoCloud e inicia Autoinstall.

## Fase 2 — Instalação segura

- [ ] Testar primeiro em VM com discos virtuais descartáveis.
- [ ] Confirmar que network, identity e storage continuam interativos.
- [ ] Confirmar que não existe particionamento automático de discos de dados.
- [ ] Testar no R510 com discos de dados isolados/desconectados.
- [ ] Confirmar boot pelo SSD SATA dedicado.
- [ ] Confirmar identificação de todos os discos e portas SATA/SAS.

## Fase 3 — Hardware e RAID

- [ ] Identificar PERC H700, firmware e cache policy.
- [ ] Identificar cada disco por enclosure/slot, serial, WWN e estado.
- [ ] Confirmar arrays/Virtual Disks existentes sem modificá-los.
- [ ] Testar ferramentas de inventário compatíveis com a H700.
- [ ] Não executar OCE/RAID reshape em discos com dados.

## Fase 4 — iSCSI e MPIO

- [ ] Criar target e LUN somente em discos de teste.
- [ ] Validar ACL/IQN e isolamento de rede.
- [ ] Conectar ESXi de laboratório.
- [ ] Validar quatro caminhos independentes e política MPIO.
- [ ] Simular perda de um caminho e confirmar I/O contínuo.
- [ ] Testar retorno do caminho e estabilidade.

## Fase 5 — UNMAP

- [ ] Seguir `docs/UNMAP.md` integralmente.
- [ ] Verificar VAAI Delete no ESXi.
- [ ] Demonstrar queda real de Data% do thin-pool após UNMAP.
- [ ] Confirmar comportamento após reboot controlado.
- [ ] Documentar valores e limites observados.

## Fase 6 — Segurança e backup

- [ ] Senha mestre por operação implementada e revisada.
- [ ] Operações perigosas permanecem bloqueadas sem autorização.
- [ ] Auditoria registra plano, operador, horário e resultado sem segredos.
- [ ] Backup local e upload criptografado testados.
- [ ] Download e descriptografia testados fora do servidor.
- [ ] Restore testado em ambiente isolado.

**Critério de aprovação:** nenhum teste destrutivo em discos de produção. Não liberar recursos de escrita até que todos os testes da respectiva funcionalidade sejam aprovados.
