# StorCore — atualização da aplicação sem reinstalar o Ubuntu

O mecanismo `storcore-update` (alias legado: `r510-update`) atualiza somente os arquivos da aplicação. Ele não executa `install.sh`, não instala pacotes do sistema e não realiza alterações em RAID, discos, LVM, LUNs, IQN, ACLs, rede, multipath, kernel ou dados das VMs. O serviço web reinicia para carregar a versão nova; sessões abertas serão encerradas. Conta StorCore, certificados, Netplan, tuning e serviços iSCSI são preservados.

## Modelo de publicação

- Repositório GitHub privado ou público.
- Releases versionadas com tags `vMAJOR.MINOR.PATCH`.
- Asset `storcore-VERSION.tar.gz` contendo `VERSION` e `payload/`.
- `SHA256SUMS` e `SHA256SUMS.asc` assinados por uma chave GPG de release.
- O storage recebe somente a chave pública. A chave privada nunca deve ser instalada no R510.

O updater recusa aplicar releases sem assinatura válida. SHA256 sozinho não autentica o publicador; por isso a assinatura GPG é obrigatória.

## Configuração no servidor

Criar `/etc/r510-storage/update.conf`:

```ini
GITHUB_REPOSITORY=SEU_USUARIO/storcore
```

Permissões:

```bash
sudo chown root:root /etc/r510-storage/update.conf
sudo chmod 0600 /etc/r510-storage/update.conf
```

Para repositório privado, crie um Fine-grained Personal Access Token com somente `Contents: read` no repositório e salve-o em arquivo root-only:

```bash
sudo install -o root -g root -m 0600 /dev/null /etc/r510-storage/github-token
sudoedit /etc/r510-storage/github-token
```

O cliente usa esse token apenas para consultar e baixar assets da release. O token não deve ter permissão de escrita. Para repositório público, esse arquivo não é necessário.

Instalar a chave pública de release em `/etc/r510-storage/update-keyring.gpg`. Exemplo, depois de receber e conferir a chave pública oficial do projeto:

```bash
gpg --no-default-keyring \
  --keyring /tmp/update-keyring.gpg \
  --import storcore-release-public.asc
sudo install -o root -g root -m 0644 \
  /tmp/update-keyring.gpg \
  /etc/r510-storage/update-keyring.gpg
```

Não usar uma chave pública baixada de uma fonte não autenticada. Conferir a impressão digital (fingerprint) por um canal independente.

## Comandos

```bash
sudo storcore-update version
sudo storcore-update check
sudo storcore-update apply
sudo storcore-update rollback
```

`apply` exige digitar `ATUALIZAR`; `rollback` exige `ROLLBACK`. O updater cria snapshot dos arquivos da aplicação antes da troca. A configuração em `/etc/r510-storage` e segredos não são sobrescritos, exceto `profile.json` e `version`.

## Publicar uma release

O workflow `.github/workflows/release.yml` cria o pacote e assina o manifesto. Configure os secrets do repositório:

- `STORCORE_RELEASE_GPG_PRIVATE_KEY`: chave privada ASCII-armored dedicada à assinatura de releases.
- `STORCORE_RELEASE_GPG_PASSPHRASE`: senha da chave privada.
- `STORCORE_RELEASE_GPG_FINGERPRINT`: fingerprint completo da chave usada para assinar.

A chave pública correspondente deve ser distribuída aos appliances e sua fingerprint publicada por canal independente.

## Limitações e segurança

- O mecanismo está em desenvolvimento e precisa de testes em VM antes de produção.
- O update não atualiza Ubuntu, kernel, firmware, pacotes apt nem configurações de storage.
- Atualizações de kernel/Ubuntu serão uma rotina separada, com janela de manutenção e análise de compatibilidade.
- O rollback cobre arquivos da aplicação, não desfaz migrações de banco de dados (não há banco gerenciado nesta versão), nem alterações externas.
- O fluxo de senha mestre para operações de storage permanece um requisito separado e ainda não está implementado. O updater só exige root e confirmação textual porque sua lista de arquivos é restrita à aplicação.
- Nunca usar o updater para alterar scripts de operação de storage sem revisão e testes específicos.
