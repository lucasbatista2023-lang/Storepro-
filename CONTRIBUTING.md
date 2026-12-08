# Contribuindo

Obrigado por contribuir. Este projeto controla uma camada de armazenamento que pode afetar dados e máquinas virtuais; mudanças precisam priorizar segurança e previsibilidade.

## Regras

- Não adicionar execução destrutiva sem fluxo de plano, análise de impacto, senha mestre e confirmação explícita.
- Não habilitar RAID write, LVM write, iSCSI write, cache write ou UNMAP por padrão.
- Não adicionar NFS nesta linha de desenvolvimento.
- Não presumir nomes `/dev/sdX`; identificar por serial/WWN e validar novamente antes de executar.
- Não registrar senhas, tokens OAuth, chaves ou dados de backup.
- Não alterar arrays ou LUNs existentes em testes automatizados.
- Manter comandos de inventário em modo read-only.

## Processo

1. Abra uma issue descrevendo objetivo, risco e como testar.
2. Crie uma branch curta.
3. Execute `./tests/validate.sh`.
4. Atualize documentação e changelog.
5. Inclua evidência de testes em VM/laboratório quando a mudança afetar storage, rede, target ou kernel.
6. Abra Pull Request; mudanças destrutivas exigem revisão técnica adicional.
