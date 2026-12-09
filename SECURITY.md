# Segurança

## Reportar vulnerabilidades

Não publique detalhes exploráveis de uma vulnerabilidade antes de coordenar uma correção. Abra uma comunicação privada com os mantenedores do repositório. Não envie senhas, backups reais, tokens OAuth ou dados de clientes.

## Princípios

- Painel StorCore HTTPS/443 e SSH somente na rede de gerenciamento; nunca expor serviços administrativos diretamente à Internet.
- iSCSI isolado em redes/VLANs próprias.
- Sem credenciais padrão.
- Segredos fora do Git e com permissões mínimas.
- Operações de escrita desabilitadas até implementação do mecanismo de senha mestre.
- Falha fechada: em caso de dúvida, não executar.
- Backups de configuração não substituem backup dos dados das VMs.

## Dados que nunca devem entrar no repositório

- `/etc/rclone/rclone.conf` e tokens OAuth.
- Senhas GPG, senha/salt do rclone crypt e senha mestre.
- Arquivos de backup reais.
- IQNs, IPs públicos, topologia sensível ou inventário identificável de produção sem sanitização.
- Chaves privadas, certificados privados ou dumps de configuração com segredos.
