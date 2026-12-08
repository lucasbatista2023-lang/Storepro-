# StorCore — identidade do projeto

- Produto: **StorCore**
- Descrição: Intelligent Storage Management
- Sistema: StorCore OS, baseado no Ubuntu Server 24.04 LTS Minimal
- Interface: StorCore Manager (Cockpit)
- Agente/serviços: StorCore Agent
- Primeira plataforma de referência: Dell PowerEdge R510 com PERC H700
- Escopo inicial: iSCSI para VMware; NFS fora do escopo

Os nomes internos `/etc/r510-storage`, `/var/lib/r510-storage`, `/usr/share/cockpit/r510-storage`, scripts `r510-*` e serviços `r510-*` são mantidos nesta fase para compatibilidade com os protótipos anteriores. O comando público de atualização é `storcore-update`; `r510-update` permanece como alias legado.
