# UNMAP / VAAI Delete

## Objetivo

Permitir que blocos liberados no VMFS6 sejam devolvidos ao espaço livre do provisionamento thin no Ubuntu, sem anunciar ao ESXi uma capacidade que o backend não consegue cumprir.

## Caminho esperado

```text
Guest filesystem
   -> VMware ESXi / VMFS6
   -> SCSI UNMAP (VAAI Delete)
   -> Linux LIO target
   -> block backstore
   -> LVM thin LV / thin-pool
   -> PERC H700 Virtual Disk
```

## O que não assumir

- VMFS6 não garante sozinho recuperação de espaço no backend.
- O fato de um disco aparecer como thin no ESXi não prova que o UNMAP chegou ao LVM.
- A PERC H700 não precisa reduzir sua capacidade física; o objetivo é devolver extents ao thin-pool do Linux.
- Um RAID Virtual Disk tradicional tem capacidade fixa. UNMAP não aumenta a capacidade física do array.

## Itens a validar

1. A versão do kernel Ubuntu e do targetcli/LIO instalada.
2. Tipo de backstore LIO usado (preferir block/IBLOCK para o desenho inicial; validar comportamento real).
3. Se o dispositivo LVM thin expõe discard corretamente.
4. `emulate_tpu` e `emulate_tpws` do LIO, sem habilitar antes de teste.
5. Granularidade e limites de UNMAP anunciados pelo target.
6. Política de discard do LVM thin-pool (`ignore`, `nopassdown` ou `passdown`) e efeito medido. Não selecionar por palpite.
7. VAAI Delete reconhecido no ESXi.
8. Recuperação de extents no thin-pool após apagar dados em datastore de teste.

## Estratégia de laboratório

1. Criar um RAID Virtual Disk de teste ou usar storage virtual descartável.
2. Criar PV/VG/thin-pool e uma thin LUN de teste.
3. Publicar a LUN por LIO em uma rede isolada.
4. Conectar um ESXi de laboratório e criar VMFS6.
5. Registrar `Data%` e `Meta%` do thin-pool antes do teste.
6. Gravar dados não compressíveis em uma VM de teste.
7. Apagar arquivos e aguardar o ciclo de UNMAP do VMFS6.
8. Confirmar que o contador de dados do thin-pool diminuiu.
9. Repetir com reinicialização controlada do target e confirmar persistência.
10. Só então documentar parâmetros e liberar a opção na interface.

## Diagnóstico no ESXi

```bash
esxcli storage core device vaai status get -d naa.ID_DO_DISCO
```

Confirmar que Delete aparece como suportado. O identificador `naa.*` deve ser obtido do ambiente real; não copiar literalmente.

## Diagnóstico no Ubuntu

Comandos e caminhos dependem do backend final. Durante o desenvolvimento, coletar:

```bash
lsblk -D
lvs -a -o+discards,data_percent,metadata_percent,seg_monitor
dmsetup ls --tree
```

Consultar os atributos LIO no objeto de backstore/LUN correspondente e registrar o resultado. Não alterar atributos em produção via shell sem fluxo de aprovação.

## Segurança

Nunca executar `blkdiscard`, `wipefs`, `sg_unmap` ou comandos equivalentes em discos físicos, PVs ou LUNs com dados de produção para “testar” UNMAP. Testes devem usar LUNs descartáveis e ter aprovação explícita.
