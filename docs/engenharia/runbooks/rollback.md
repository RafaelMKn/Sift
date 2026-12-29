# Runbook: rollback da implantação local

Desfaz a **última** implantação feita por `scripts/implantar.sh` ([release](release.md)): volta o symlink `atual` para a versão anterior e restaura os dados do backup tirado imediatamente antes dela.

## Quando usar

A versão nova subiu (o smoke passou) mas se comporta mal, ou escreveu dados num formato que a anterior não lê. Para falha **durante** a implantação não é preciso reverter: o smoke com falha já não troca `atual`.

## Reverter

Feche a aplicação e rode:

```bash
scripts/reverter.sh        # usa SIFT_LOCAL_ROOT e a SAIDA registrada na implantação
```

Para saber se a reversão é possível **sem fechar a aplicação** e sem mudar nada, rode `scripts/reverter.sh --verificar`: ele faz só o passo 1 abaixo (mais a existência do backup e do interpretador) e sai com erro se algo faltar. Quem opera um serviço no ar usa isso antes de pará-lo.

Ordem do script, que aborta no primeiro erro:

1. confere o registro em `<raiz>/estado` (versão implantada, anterior, backup, `saida`) e que `atual` ainda aponta para a versão registrada;
2. restaura o backup com `sift restaurar <backup> <saida> --substituir`. O backup é validado contra o manifesto antes de qualquer troca; se for recusado, nada muda;
3. aponta `atual` para a versão anterior (`rename` atômico) e arquiva o registro como `estado.revertido-<UTC>`.

Restaurar vem **antes** de trocar o symlink de propósito: se a restauração falhar, a versão nova continua ativa com os dados intactos, e nada fica pela metade.

## O que fica no disco

Nada é apagado:

- `<raiz>/saida.anterior-<UTC>-<id>`: os dados como estavam antes do rollback (inclui o que a versão revertida escreveu). Confira e descarte à mão;
- `<raiz>/<tag-revertida>`: o código da versão revertida;
- `<raiz>/backups/antes-<tag-revertida>-<UTC>.tar.gz`: o backup usado.

Perde-se o que foi gravado em `saida/` **depois** do backup: o dado volta ao instante anterior à implantação. Se algo útil foi criado nesse intervalo, recupere-o em `saida.anterior-*`. As [exclusões de contato](operacao-beta.md#apagar-um-contato) pedidas depois da implantação também se perdem: repita-as depois da conferência abaixo e antes de abrir o app.

## Conferir

```bash
readlink ~/.local/share/sift-local/atual      # versão anterior
export SAIDA=~/.local/share/sift-local/saida
export BACKUP="$(cat "$(ls -d ~/.local/share/sift-local/estado.revertido-* | tail -n 1)/backup")"   # backup usado na última reversão
```

Na saída do `reverter.sh`, o resultado esperado é `Restaurado em:` e, no fim, `Revertido:`, e isso basta. A conferência integral do [restore](restore.md#restaurar-saida) é opcional, só no Linux, e só vale nas condições descritas lá; se for fazê-la, rode o bloco dele com as duas variáveis acima antes de abrir o app. Não rode testes neste terminal: com `SAIDA` definida, eles podem agir nos seus dados. Depois suba (`atual/subir.sh --rapido`, com `SAIDA`) e abra a fila e o histórico de lotes.

## Desfazer sem restaurar o backup

O `reverter.sh` restaura o banco de antes da implantação, por isso a versão anterior volta a abrir os dados. Para ficar com o que foi gravado depois, voltar só o código não funciona: o app recusa subir quando o banco registra uma migração que a pasta não tem (`MigracaoDivergente`). Apagar o arquivo de uma migração já aplicada cai no mesmo erro.

O caminho é uma versão nova, que mantém o arquivo e desfaz a mudança em outra migração. Na `0019`, que só cria um índice, essa migração traz `DROP INDEX work_item_preparacao_empresa;` ([decisão na #511](https://github.com/RafaelMKn/Sift/issues/511#issuecomment-8132790076)).

## Limites

- Reverte um nível. Sem versão anterior (primeira implantação) ou com o registro já usado, o script recusa e não altera nada. Para voltar mais, implante a tag desejada com `implantar.sh` (a pasta existente deve ser movida antes) ou restaure à mão conforme [restore](restore.md).
- Só trata `saida/`, que inclui `saida/banco/` quando os bancos SQLite existem (o `sift backup` os copia pela API online e o `sift restaurar` os confere; veja [restore](restore.md)). O banco Postgres tem o próprio `pg_dump` antes da migração e não tem migração `down`: veja a seção de banco em [restore](restore.md).
- Staging usa o mesmo script com a mesma `SIFT_LOCAL_ROOT` do staging: `SIFT_LOCAL_ROOT=~/.local/share/sift-staging scripts/reverter.sh`.
- Servidor remoto fica para a Fase 2.
