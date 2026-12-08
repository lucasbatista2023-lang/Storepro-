# Instalar no Ubuntu Server 24.04 existente

O artefato `storcore-install-ubuntu-24.04.sh`, publicado pelo workflow de ISO, instala a aplicação em Ubuntu Server 24.04 já instalado. Ele busca o payload do branch `main` do repositório, instala dependências e publica a UI Cockpit e o helper protegido. Não executa Autoinstall, não reinstala o sistema e não altera partições, RAID, PV/VG, filesystem ou LUNs.

Baixe o artefato `storcore-installer-ubuntu-24.04` na execução concluída do workflow **Build StorCore OS — Ubuntu 24.04 Minimal ISO**. No servidor:

```bash
chmod 0750 storcore-install-ubuntu-24.04.sh
sudo ./storcore-install-ubuntu-24.04.sh
```

É necessário Ubuntu 24.04, root/sudo, internet para baixar o branch `main` e para o APT. Se a porta 443 estiver livre, o instalador tenta vincular o Cockpit ao endereço IPv4 da rota default. Um listener existente na 443 é preservado; valide que seja o Cockpit. Se não for possível identificar a interface de gerenciamento, o Cockpit mantém a porta padrão configurada pelo pacote.

Após instalar, acesse o Cockpit, configure a senha mestre em **StorCore** e revise os avisos antes de criar VG/LUN. O instalador não configura discos. Não use senha mestre igual à senha de login do servidor.

O bootstrap instala pacotes de sistema e atualiza os arquivos da aplicação. Ele preserva configuração iSCSI existente quando detecta targets, além de não executar comandos de escrita de storage. Faça a instalação em janela adequada e revise o log `/var/log/r510-storage-install.log`.
