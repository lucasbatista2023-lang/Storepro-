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

## Estado atual

Este documento define o requisito. A autenticação mestre e o motor de operações ainda não estão implementados. Todas as ações de escrita devem permanecer indisponíveis até revisão de segurança e testes.
