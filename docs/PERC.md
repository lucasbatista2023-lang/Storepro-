# Administração da PERC

O StorCore suporta a PERC H700/MegaRAID SAS 2108 pelo MegaCLI oficial da Broadcom. O binário não é incluído no repositório; `payload/scripts/install-perc-cli.sh` baixa a versão 8.07.14 da Broadcom, confere SHA-256 e mantém a dependência antiga do ncurses isolada em `/opt/MegaRAID`.

Em uma instalação StorCore existente, execute como root:

```sh
storcore-install-perc-cli
```

O painel **Controladora RAID** consulta controladora, bateria, discos virtuais e discos físicos. As ações críticas usam plano de revisão, senha mestre e frase de confirmação de uso único.

É possível criar um novo disco virtual somente com discos que a controladora reporte como `Unconfigured Good`, sem erro, alerta SMART ou configuração estrangeira. A operação pode apagar o conteúdo dos discos selecionados e iniciar Background Initialization. O operador deve conferir slot e WWN antes de confirmar. O StorCore não cria partições ou PV/VG, não formata filesystem e não monta o novo volume automaticamente.

Localizar/parar o LED de um disco e silenciar o alarme são as demais ações disponíveis. A interface não oferece exclusão de arrays, inicialização separada, importação/limpeza de foreign config, adição/remoção de discos em arrays existentes, rebuild manual ou atualização de firmware.
