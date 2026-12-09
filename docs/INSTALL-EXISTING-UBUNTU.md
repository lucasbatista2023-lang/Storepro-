# Instalar no Ubuntu Server 24.04 existente

O artefato `storcore-install-ubuntu-24.04.sh`, publicado pelo workflow de ISO, instala o painel StorCore independente em Ubuntu Server 24.04 já instalado. Ele busca o payload do branch `main`, instala dependências e publica HTTPS na porta 443. Não executa Autoinstall, não reinstala o sistema e não altera discos, partições, RAID, PV/VG, filesystem ou LUNs.

Baixe o artefato `storcore-installer-ubuntu-24.04` na execução concluída do workflow **Build StorCore OS — Ubuntu 24.04 Minimal ISO**. No servidor:

```bash
chmod 0750 storcore-install-ubuntu-24.04.sh
sudo ./storcore-install-ubuntu-24.04.sh
```

É necessário Ubuntu 24.04, root/sudo e internet para o GitHub e APT. O instalador identifica o IPv4 da rota de gerenciamento e publica o painel StorCore na 443. Se outro serviço usar essa porta, a instalação aborta sem substituí-lo. Se o Cockpit ocupar a 443, o instalador desativa o socket apenas na troca pelo Nginx e o reativa se o Nginx não iniciar.

Após instalar, abra `https://IP-DE-GERENCIAMENTO/`, crie a primeira conta administrativa própria do StorCore e configure a senha mestre no painel. O certificado inicial é autoassinado. Não use senha mestre igual à senha da conta StorCore ou do Ubuntu.

O bootstrap instala pacotes de sistema, desativa o Cockpit e publica o painel independente. Preserva configuração iSCSI existente quando detecta targets e não executa comandos de escrita em storage. Revise `/var/log/storcore-install.log`.
