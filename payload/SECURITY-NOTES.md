# Segurança e limites técnicos

- Inventário de hardware é somente leitura. Escritas usam helper root-owned com allowlist; não há execução arbitrária de comandos via API.
- A conta própria StorCore é criada no primeiro acesso e separada das contas Ubuntu; não existe senha padrão.
- Mantenha HTTPS/443 e SSH restritos à rede de gerenciamento. O serviço web escuta apenas em loopback atrás do Nginx.
- A senha mestre é exigida para cada mudança protegida. Planos expiram em cinco minutos, são de uso único e auditados sem segredos.
- Alterações IP armam rollback automático em 120 segundos. Tuning usa apenas uma lista fixa de parâmetros/intervalos.


## Escopo iSCSI e estado de segurança

- O appliance é planejado como **iSCSI target** para VMware; não habilitar o serviço open-iscsi initiator como se fosse o target.
- NFS está fora do escopo desta linha de desenvolvimento.
- LIO/targetcli, LVM thin provisioning e UNMAP ainda exigem integração e validação ponta a ponta antes de uso em produção.
- Criação PV/VG é permitida somente em disco integralmente vazio, revalidado por serial, sem partições, montagem ou assinaturas. Exige revisão de impacto, senha mestre por operação e confirmação explícita. Criação de LUN novo mantém as mesmas proteções. Exclusão e alteração de objetos existentes continuam indisponíveis.
- Zerar disco remove assinaturas e partições para deixá-lo sem inicialização; não sobrescreve todos os setores. A análise bloqueia discos montados, em swap, associados a LVM, abertos por processos ou com dependências ativas; a execução revalida identidade e assinaturas e exige frase específica, revisão e senha mestre. Criar PV/VG é uma ação separada.
- Operações de RAID/PERC, exclusão de grupos/LUNs, criação de filesystem, cache, alterações de targets existentes e UNMAP continuam indisponíveis.
