# Modelo de autorização por senha mestre

## Regra

Toda ação que possa causar perda de dados, indisponibilidade do storage ou falha em VM exige senha mestre e confirmação final. A senha autoriza uma única operação e não desbloqueia o painel inteiro.

## Ações protegidas

- Criar, excluir, inicializar, migrar ou expandir RAID/Virtual Disk.
- `wipefs`, `mkfs`, `blkdiscard`, particionamento ou alteração de tabela de partições.
- Criar/remover PV, VG, LV, thin-pool ou alterar discard policy.
- Criar, remover, redimensionar ou alterar mapeamento de LUN.
- Alterar target, IQN, ACL, portal, backstore ou parâmetros SCSI.
- Alterar IP, VLAN, MTU, rota ou interface usada por iSCSI.
- Reiniciar/encerrar serviços que atendem LUNs ou sessões ativas.
- Alterar parâmetros críticos do kernel, scheduler ou filas de I/O.
- Ativar/desativar cache de escrita.
- Restaurar backup ou executar rollback.
- Reiniciar/desligar o host.

## Fluxo obrigatório

`prepare -> impact analysis -> review -> master authentication -> explicit confirmation -> execute -> verify -> audit`

## Requisitos de implementação

- Hash forte e salt individual; nunca armazenar senha em texto puro.
- Nunca passar senha em argumentos de processo, URL, logs ou histórico de shell.
- Sessão de autorização curta, vinculada ao hash do plano/ação e invalidada após uso.
- Reautenticar se parâmetros ou alvos mudarem.
- Limitar privilégios via helper root-owned com allowlist de operações.
- Não permitir execução de shell arbitrário vindo do browser.
- Rate limit e atraso progressivo em falhas de autenticação.
- Auditoria sem registrar senha ou segredo.
- Falha fechada: se análise de impacto, autenticação ou verificação não funcionar, não executar.

## Implementação nesta versão

O painel próprio chama somente `/usr/local/sbin/storcore-storage-ops`, helper root-owned com protocolo JSON por stdin e lista fechada de ações. O helper não executa shell arbitrário. A senha mestre usa scrypt com salt individual em arquivo root-only, exige 14 caracteres na configuração, aplica atraso progressivo após erro e é solicitada em cada execução. A autorização é vinculada ao hash do plano, expira em cinco minutos e é consumida antes de qualquer escrita. A auditoria registra ação/hash/resultado, nunca senhas.

Operações disponíveis:

- Criar PV/VG exige análise, senha mestre e confirmação exata. Só é permitido em disco sem partições, montagem ou assinaturas, validado novamente antes da gravação de metadata.
- Zerar disco remove assinaturas e tabela de partições, deixando-o sem inicialização; não sobrescreve todos os setores. Discos montados, swap, PVs LVM, abertos por processos ou com dependências ativas são bloqueados. A revisão mostra disco, serial, partições e assinaturas; a execução exige senha mestre e frase exata específica para aquele dispositivo. Criar PV/VG permanece uma ação separada.
- Criar um LV e um target iSCSI novo em VG StorCore, com portal IPv4 ligado somente a interface ativa sem rota default. O IQN do iniciador e CHAP são opcionais. Sem IQN, o target permite qualquer iniciador na VLAN isolada; sem IQN e sem CHAP, exige `CRIAR LUN ABERTO SEM CHAP`. Esse modo permite qualquer host nessa rede ler e gravar no LUN. A confirmação exige que a interface pertença a uma VLAN iSCSI isolada.

Senha mestre deve ser definida uma única vez na UI; não existe recuperação/reset web. Para recuperar acesso, um administrador no console deve seguir procedimento operacional revisado, sem apagar discos nem remover o hash silenciosamente.

Não disponíveis: RAID/PERC, exclusões, filesystem, alteração/redimensionamento de LUN, cache, UNMAP, ACL/portal/rede em targets existentes e restauração automática. Uma falha parcial é auditada e exige revisão manual; o helper não remove automaticamente dispositivos existentes nem tenta rollback destrutivo. Operações novas devem permanecer bloqueadas se inventário ou verificação não forem conclusivos.
