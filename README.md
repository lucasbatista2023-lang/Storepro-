# StorCore — Intelligent Storage Management

**StorCore OS — appliance de storage iSCSI para VMware, baseado no Ubuntu Server 24.04.5 LTS Minimal.**

Primeira plataforma de referência: **Dell PowerEdge R510 com PERC H700**.

> Estado: desenvolvimento inicial / laboratório. Não usar em produção nem conectar discos com dados até concluir os testes de hardware, RAID, iSCSI, MPIO, UNMAP, backup e recuperação.

O StorCore é um projeto de appliance de armazenamento centralizado, gerenciado por uma aplicação web independente na porta HTTPS 443. A interface usa uma navegação escura própria, inspirada em appliances de storage. O Cockpit não é necessário. A primeira plataforma de referência e validação é o Dell PowerEdge R510. O foco atual é exclusivamente **iSCSI para VMware**. NFS está fora do escopo.

## Objetivos

- Instalação enxuta baseada na origem oficial `ubuntu-server-minimal` do Ubuntu Server 24.04 LTS.
- Gerenciamento web próprio, com conta StorCore independente do Ubuntu.
- Inventário de hardware, discos, controladora, rede e volumes.
- PERC H700 para RAID de hardware dos discos SAS.
- LVM e LVM Thin para provisionamento de LUNs, após validação.
- iSCSI target Linux LIO para apresentar LUNs ao VMware.
- Quatro caminhos Ethernet independentes para iSCSI e MPIO no ESXi.
- Diagnóstico e validação ponta a ponta de SCSI UNMAP / VAAI Delete.
- Backup diário das configurações, retenção local de 10 dias e cópia criptografada no Google Drive.
- Fluxo de aprovação com senha mestre para qualquer operação que possa causar perda de dados ou indisponibilidade.

## Hardware de referência

| Componente | Configuração planejada |
|---|---|
| Servidor | Dell PowerEdge R510, 12 baias |
| Memória | 64 GB RAM |
| RAID | PERC H700, cache 512 MB |
| Discos principais | 6 SAS de 1,8 TB, RAID10 planejado |
| Discos adicionais | 3 SAS, layout futuro sujeito a validação |
| SSD do sistema | SSD SATA dedicado, ligado à placa-mãe |
| SSD de cache | SSD SATA 480 GB, ligado à placa-mãe; não ativar sem avaliação de PLP/endurance |
| Rede iSCSI | 4 × 1GbE independentes, sem bonding/LACP |
| Gerenciamento | 1 × 1GbE dedicado |

A identificação de portas SATA, boot, modo AHCI, cabos e enumeração dos dispositivos precisa ser validada fisicamente no servidor. Nunca identificar discos apenas por `/dev/sdX`: usar modelo, serial, WWN, tamanho e estado da controladora.

## Arquitetura lógica pretendida

```text
VMs / VMware ESXi
       |
   VMFS6 Datastore
       |
   SCSI / iSCSI
       |
Linux LIO Target (targetcli-fb)
       |
LUNs em block backstores
       |
LVM Thin Pool (a validar)
       |
Virtual Disk apresentado pela PERC H700
       |
Discos SAS físicos
```

O diagrama representa o desenho pretendido, não uma implementação já validada. A decisão entre LVM thick e thin, o backend LIO e os parâmetros UNMAP será fechada após testes de laboratório.

## Ubuntu 24.04 Minimal

A ISO é construída a partir da ISO oficial Ubuntu Server 24.04.5 LTS. O Autoinstall seleciona `ubuntu-server-minimal`, mas mantém interativas as etapas de rede, identidade e armazenamento. A seleção do disco de instalação deve ser feita manualmente após confirmar o SSD do sistema.

A documentação oficial do instalador descreve `ubuntu-server-minimal` como a origem minimal do Ubuntu Server. O builder utiliza a ISO 24.04.5 e verifica o identificador no arquivo `casper/install-sources.yaml` da ISO fornecida antes de continuar.

## Construir a ISO

### Requisitos no computador de build

Ubuntu/Debian x86_64 recomendado:

```bash
sudo apt update
sudo apt install -y xorriso curl python3 tar gzip file
```

### Opção A — baixar a ISO oficial automaticamente

```bash
chmod +x build-iso.sh
./build-iso.sh
```

### Opção B — fornecer uma ISO já baixada

```bash
UBUNTU_ISO=/caminho/ubuntu-24.04.5-live-server-amd64.iso ./build-iso.sh
```

Para validar o hash da ISO original, informe também o SHA256 oficial correspondente ao arquivo exato:

```bash
UBUNTU_ISO=/caminho/ubuntu-24.04.5-live-server-amd64.iso \
UBUNTU_SHA256=HASH_SHA256_OFICIAL \
./build-iso.sh
```

Saída esperada:

```text
dist/storcore-ubuntu-24.04-minimal-amd64.iso
dist/storcore-ubuntu-24.04-minimal-amd64.iso.sha256
```

O repositório contém o construtor e os arquivos de configuração. A ISO final não é versionada no Git.

## Instalação no R510 — cuidados

1. Desconectar ou desabilitar temporariamente os discos que contenham dados que não podem ser perdidos, se isso for operacionalmente possível.
2. Confirmar fisicamente o SSD destinado ao Ubuntu por modelo e serial.
3. Inicializar pela ISO em modo compatível com a configuração de boot escolhida (BIOS/UEFI conforme firmware do R510).
4. Selecionar manualmente o SSD do sistema no instalador.
5. Não selecionar nenhum Virtual Disk da H700 que contenha dados.
6. Concluir instalação e validar inventário antes de configurar RAID, LVM ou iSCSI.

**A ISO ainda não está certificada no R510.** Primeiro testar em VM e depois no servidor com os discos de dados preservados/desconectados. O instalador não deve ser considerado seguro até a validação prática.

## Estado atual do código

| Área | Estado |
|---|---|
| Builder de ISO | Protótipo; precisa de teste com ISO oficial 24.04 atual |
| Ubuntu Server Minimal | Configurado no Autoinstall |
| Painel StorCore | Conta local própria, inventário, rede e status; configuração protegida de LUN, endereços e tuning permitido. Inicialização PV/VG permanece bloqueada |
| Inventário read-only | Parcial |
| Backup de configuração | Scripts existentes; validar em instalação limpa |
| Backup diário / 10 dias | Timer e script presentes; configuração de senha/Drive é manual |
| Google Drive | Integração via `rclone crypt`, requer OAuth e remote configurados pelo administrador |
| PERC H700 | Inventário somente se ferramenta compatível estiver instalada; integração completa pendente |
| RAID write / OCE | Não implementado |
| LVM Thin | Pacotes preparados; criação/gestão de pools não implementada |
| iSCSI target | Criação protegida com IQN de iniciador opcional, portal em interface sem rota default e CHAP opcional. Sem IQN, qualquer iniciador na VLAN isolada pode conectar; a confirmação diferencia esse modo e o caso sem CHAP |
| MPIO VMware | Planejado; requer configuração e teste com ESXi e switches |
| UNMAP / VAAI Delete | Não habilitado; requer validação ponta a ponta |
| Tuning de kernel | Planejado |
| Serviços opcionais | Auditoria planejada; nenhuma remoção automática |
| Senha mestre por operação | Implementada com scrypt, atraso progressivo e plano single-use; setup não tem reset web |
| NFS | Fora do escopo |

## Política de segurança obrigatória

Qualquer ação que possa perder dados, interromper iSCSI, afetar datastores ou causar falhas em VMs deverá seguir este fluxo:

1. Preparar a operação sem executá-la.
2. Mostrar dispositivos, volumes, LUNs, sessões e VMs potencialmente afetados.
3. Exibir impacto, pré-requisitos, plano de retorno e necessidade de janela de manutenção.
4. Exigir senha mestre para aquela operação específica.
5. Exigir confirmação final explícita, com identificação do dispositivo/volume quando destrutivo.
6. Executar somente após todas as verificações passarem.
7. Verificar o resultado e registrar auditoria.

A senha mestre não é armazenada em texto puro, reutilizada como autorização global ou passada em argumentos de processo. O helper root-owned aceita apenas ações predefinidas. RAID/PERC, exclusão, filesystem, alteração de rede, cache, UNMAP e restauração de configuração continuam desabilitados. O fluxo e seus limites estão em [docs/MASTER-PASSWORD.md](docs/MASTER-PASSWORD.md).

## UNMAP — política do projeto

VMFS6 pode emitir UNMAP de forma automática e assíncrona, mas isso não garante que o espaço seja recuperado no backend. É necessário validar cada camada:

- ESXi reconhece VAAI Delete no dispositivo.
- O target LIO anuncia e processa os comandos SCSI UNMAP / WRITE SAME com UNMAP conforme aplicável.
- O backstore e o dispositivo de bloco aceitam discard.
- Se LVM Thin for usado, a política de discard do thin-pool precisa liberar extents sem encaminhar descarte indevido à controladora.
- Os contadores do thin-pool devem demonstrar a recuperação de espaço em um teste controlado.

Não habilitar `emulate_tpu`/`emulate_tpws` em produção sem teste. Não executar `blkdiscard`, `wipefs` ou `sg_unmap` em discos físicos ou LUNs de produção como tentativa de “ativar” UNMAP.

Consulte [`docs/UNMAP.md`](docs/UNMAP.md).

## Backup

A política definida para backup de configuração é:

- Diário às 02:00, horário local do servidor.
- Retenção local de 10 dias.
- Criptografia GPG local.
- Upload para Google Drive por `rclone crypt` (criptografia no cliente).
- Se o upload falhar, manter o backup local e registrar a falha.

O backup atual cobre inventário/configurações/metadados selecionados. **Não é backup dos dados das VMs, dos arquivos dentro das VMs nem do conteúdo das LUNs.** A restauração automática não está implementada.

Consulte [`docs/BACKUP-RESTORE.md`](docs/BACKUP-RESTORE.md).

## Atualizar a aplicação sem reinstalar

O Ubuntu instalado permanece no lugar. O comando `storcore-update` (com alias legado `r510-update`) consulta GitHub Releases, valida assinatura GPG e SHA256, cria backup dos arquivos da aplicação e atualiza o painel web independente, helper, scripts, perfil e unidades systemd do projeto. Não executa o instalador inicial nem realiza alterações de storage, rede ou kernel durante a atualização.

Consulte [`docs/UPDATE.md`](docs/UPDATE.md) para configurar o repositório, distribuir a chave pública e publicar releases. A atualização exige confirmação explícita e oferece rollback dos arquivos da aplicação. O fluxo ainda está em desenvolvimento e precisa de testes em VM antes de produção.

### Construção remota da ISO

O workflow [Build Ubuntu 24.04 Minimal ISO](.github/workflows/build-iso.yml) constrói a ISO em um runner Ubuntu hospedado pelo GitHub Actions. Depois de enviar o repositório ao GitHub, abra **Actions → Build Ubuntu 24.04 Minimal ISO → Run workflow**. O resultado ficará disponível como artifact por 14 dias. Tags `v*` também disparam a construção.

O builder baixa a ISO oficial do Ubuntu no runner remoto; não é necessário baixar os cerca de 2,7 GB no computador local. A ISO gerada ainda precisa passar pelos testes de instalação e hardware documentados neste projeto.

## Testes

Executar validações estáticas:

```bash
./tests/validate.sh
```

Antes de qualquer uso real, seguir [`docs/TEST-PLAN.md`](docs/TEST-PLAN.md). Não usar discos com dados importantes durante testes.

## Instalar no Ubuntu já instalado

O artefato `storcore-install-ubuntu-24.04.sh` também é publicado no GitHub Actions. Em um Ubuntu Server 24.04 com acesso à internet, baixe o arquivo e execute `sudo bash storcore-install-ubuntu-24.04.sh`. O instalador adiciona dependências e arquivos da aplicação, não reinstala o sistema nem particiona/formata discos. Após instalar, configure a senha mestre no painel antes de qualquer operação de storage. Consulte [`docs/INSTALL-EXISTING-UBUNTU.md`](docs/INSTALL-EXISTING-UBUNTU.md).

## Estrutura do repositório

```text
.
├── .github/workflows/       # CI básica
├── docs/                    # arquitetura, segurança, UNMAP e testes
├── nocloud/                 # Autoinstall Ubuntu 24.04 Minimal
├── payload/
│   ├── web/                 # interface independente e API local StorCore
│   ├── scripts/             # backup e staging
│   ├── systemd/             # timer/serviço de backup
│   └── install.sh           # bootstrap no sistema instalado
├── tests/                   # validações estáticas
├── build-iso.sh             # construtor da ISO
└── README.md
```

## Subir para o GitHub

Recomendação: criar primeiro um repositório **privado** até concluir a revisão de segurança e escolher a licença.

No computador em que o projeto foi extraído:

```bash
cd storcore
git init
git add .
git status
git commit -m "Initial StorCore project"
git branch -M main
git remote add origin https://github.com/SEU_USUARIO/storcore.git
git push -u origin main
```

Troque `SEU_USUARIO` pelo usuário/organização e crie antes o repositório vazio no GitHub. Não marque a opção de gerar README automaticamente, pois este projeto já contém o README principal.

## Contribuição e licença

Antes de publicar o repositório como público, definir uma licença (MIT, Apache-2.0, GPL-3.0 ou outra) e revisar dados sensíveis, endereços, credenciais, IQNs e configurações locais. Não incluir arquivos de backup, tokens OAuth, senhas, chaves privadas ou imagens ISO no Git.

Veja [`CONTRIBUTING.md`](CONTRIBUTING.md) e [`SECURITY.md`](SECURITY.md).
