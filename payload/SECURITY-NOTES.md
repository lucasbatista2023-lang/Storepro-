# Segurança e limites técnicos

- A página StorCore é somente leitura na v1.
- Não há endpoint web privilegiado nem execução arbitrária de comandos.
- O acesso ao Cockpit usa a autenticação do próprio sistema.
- Mantenha o Cockpit restrito à LAN por firewall e segmentação de rede.
- Não exponha TCP/9090 diretamente à internet.
- A senha do usuário administrador é definida no instalador do Ubuntu; não há senha padrão.
- Antes de habilitar operações de escrita, serão implementados validação de dispositivo por WWN/serial, confirmação explícita, auditoria, bloqueio de concorrência e rollback quando aplicável.


## Escopo iSCSI e estado de segurança

- O appliance é planejado como **iSCSI target** para VMware; não habilitar o serviço open-iscsi initiator como se fosse o target.
- NFS está fora do escopo desta linha de desenvolvimento.
- LIO/targetcli, LVM thin provisioning e UNMAP ainda exigem integração e validação ponta a ponta antes de uso em produção.
- Nenhum comando destrutivo de RAID, disco, PV/VG/LV, filesystem ou LUN pode ser exposto como ação ativa sem revisão de impacto, senha mestre por operação e confirmação explícita.
- O mecanismo de senha mestre ainda não está implementado nesta versão. Por isso, operações de escrita permanecem desabilitadas.
