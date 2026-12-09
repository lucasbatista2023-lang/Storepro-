# StorCore — Changelog

## 1.8.3-dev-buildfix — 2026-12-08

- Alinhados os metadados da aplicação à versão do pacote.
- Build da ISO é iniciado também ao publicar na branch main.
- Workflow verifica checksum e estrutura de boot antes de enviar o artefato.

## Em desenvolvimento — 2026-12-09

- MegaCLI oficial para a PERC H700/MegaRAID SAS 2108, com dependências legadas isoladas em `/opt`.
- Nova tela RAID consulta controladora, bateria, discos virtuais e estado dos discos físicos.
- Novo disco virtual pode ser criado somente com discos `Unconfigured Good`, WWN validado, plano de revisão, senha mestre e confirmação de uso único.
- Localizador de LED e silêncio do alarme usam a mesma revisão protegida.
- Exclusão e alteração de arrays existentes, rebuild manual, foreign config e firmware continuam indisponíveis no painel.

## 1.8.0-dev — 2026-11-24

- Reorganização inicial para repositório GitHub.
- Escopo explicitamente focado em iSCSI para VMware; NFS removido do escopo.
- Builder atualizado para validar a origem `ubuntu-server-minimal` na ISO base.
- Autoinstall mantém seleção de rede, identidade e disco interativa.
- Incluída documentação inicial de arquitetura, segurança, senha mestre, backup/restore, UNMAP e plano de testes.
- Incluídas validações estáticas e workflow básico de CI.
- Nenhuma operação de escrita em RAID, LVM ou iSCSI foi liberada.


## 1.8.2-dev

- Renomeado o produto para StorCore.
- Dell PowerEdge R510 permanece como primeira plataforma de referência.
- Repositório, artefatos ISO e pacote de release passam a usar o nome StorCore.
- Novo comando `storcore-update`; alias `r510-update` mantido para compatibilidade.

- Adicionado mecanismo inicial de atualização da aplicação via GitHub Releases.
- Atualizações verificam assinatura GPG e SHA256 antes da aplicação.
- Criado snapshot dos arquivos da aplicação e comando de rollback.
- Interface migrada para aplicação web StorCore independente, com conta própria e HTTPS/443; Cockpit removido da instalação ISO.
- Painel passa a incluir inventário read-only, configuração IP com rollback temporizado e tuning de kernel em allowlist.
- Adicionado workflow remoto para construir a ISO em GitHub Actions.
- Adicionado workflow para publicar releases assinadas (requer secrets GPG).
