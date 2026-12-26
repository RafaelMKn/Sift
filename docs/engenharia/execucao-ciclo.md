# Ciclo da execução, eventos e recuperação (#147, parte 3 da #34)

Usa o esquema e o contrato da [parte 1](execucao.md) sem mudá-los: a mesma migração `0003`, as mesmas 14 transições de `raio_x.execucao.modelo.TRANSICOES`, nenhuma rota, nenhum `tarefas.py` e nenhum `app.py`. Entrega `raio_x.execucao.ciclo` (as operações), `raio_x.execucao.eventos` (o RunEvent e a linha de log) e, no adaptador `sqlite_execucao.py`, duas leituras e duas garantias de transação (SAVEPOINT e ação depois do COMMIT). Fica de fora: a fila e os leases (#146), a ligação à `cli`, as rotas e as telas (parte 4), e o RunEvent órfão ao apagar uma `investigation_run` (nenhum código apaga execuções; o gatilho que isso pede é uma migração).

## Operações (`Ciclo`)

`Ciclo(armazenamento, agora=..., gerar_id=...)` recebe o adaptador pela porta `ArmazenamentoCiclo` (a da parte 1 mais as duas garantias de transação e as duas leituras novas); o relógio e o gerador de ids são injetados, e nenhuma operação dorme.

| Operação | Transição | Evento |
| --- | --- | --- |
| `criar_avulsa(ws, investigation_run_id=None)` | cria em `na_fila` | `execucao_criada` |
| `duplicar(ws, id)` | cria outra avulsa em `na_fila`, com id novo, sem itens | `execucao_criada`, com `duplicada_de` na carga |
| `iniciar` | `na_fila -> rodando` | `execucao_iniciada` |
| `pedir_pausa` | `rodando -> pausando`; na fila, direto `na_fila -> pausada` | `execucao_pausa_pedida` ou `execucao_pausada` |
| `pedir_cancelamento` | `rodando` ou `pausando -> cancelando`; `na_fila` ou `pausada -> cancelada` | `execucao_cancelamento_pedido` ou `execucao_cancelada` |
| `fechar_pedido` | `pausando -> pausada`, `cancelando -> cancelada`; em outro estado não faz nada | `execucao_pausada` ou `execucao_cancelada` |
| `retomar` | `pausada -> na_fila` | `execucao_retomada` |
| `concluir` | `rodando` ou `pausando -> concluida` | `execucao_concluida` |
| `falhar(ws, id, motivo)` | `rodando` ou `pausando -> falhou`, com motivo de 1 a 500 caracteres; só um código de `MOTIVOS_DE_FALHA` é gravado como veio (ver "Motivo da falha") | `execucao_falhou` |
| `pode_tomar_item(ws, id)` | só leitura: verdadeiro apenas em `rodando` | |
| `recuperar_apos_reinicio(workspace_ids=None)` | veja abaixo | um por transição, com `origem: recuperacao` |

- **Cooperativo.** O pedido só muda o estado. O executor chama `fechar_pedido` entre os itens e só toma outro item se o estado devolvido for `rodando`. A fila (#146) chama `pode_tomar_item` na mesma transação em que toma o item: uma execução `na_fila`, `pausando`, `pausada`, `cancelando` ou terminada não entrega item novo. Pausada retoma do ponto em que parou porque itens terminados não são tocados: ao voltar a `rodando` só os `pendente` são tomados.
- **Recusa sem efeito.** Cada operação lê o estado, decide e grava a transição e o evento na mesma transação de escrita (`BEGIN IMMEDIATE`). Uma transição fora do contrato (inclusive repetir um pedido: `pausando -> pausando`), uma execução inexistente ou de outro Workspace, um motivo inválido ou um relógio sem fuso é recusado com erro de domínio (`TransicaoInvalida`, `ReferenciaInexistente`, `ExecucaoInvalida`) sem gravar nada, nem evento, nem linha de log.
- **Duplicar** não altera a origem (estado, itens e eventos dela ficam iguais) e não copia itens: quem monta o trabalho da nova execução é o orquestrador. A cópia é sempre `avulsa`, mesmo quando a origem é de prospecção ou migrada.
- **Concluir** não confere os itens: quem executa decide quando acabou. Uma execução sem itens pode ser concluída.
- Cancelar não muda os itens `pendente`; passar a `cancelado` os itens que sobraram é da fila.

## Recuperação após reinício

Chamada na subida, antes de aceitar trabalho: `Ciclo.recuperar_apos_reinicio()` olha todos os Workspaces com execução em `rodando`, `pausando` ou `cancelando` (ou só os de `workspace_ids`). Não há agendamento recorrente.

**Premissa desta parte.** A execução não tem lease próprio; o lease é do WorkItem (`dono` e `lease_expira_em`). Uma execução tem lease válido se algum item seu está `em_execucao` com `lease_expira_em` no futuro, pelo relógio injetado; um lease ilegível ou sem fuso conta como vencido. Com lease válido a execução é mantida e não ganha evento; a que outro processo já tirou do estado entre a listagem e a transação também fica como está. As duas aparecem em `mantidas` do relatório. A fila (#146), já na `main`, grava o lease como instante UTC e conta o ilegível ou sem fuso como vencido, a mesma regra; `tests/execucao/test_ciclo_sobre_fila.py` roda o ciclo sobre ela (tomada na mesma transação de `pode_tomar_item`, término do item com o RunEvent, pausa, cancelamento e recuperação).

| Estado encontrado, sem lease válido | Resultado | Transições |
| --- | --- | --- |
| `rodando` | `na_fila` | `rodando -> pausando -> pausada -> na_fila` |
| `pausando` | `pausada` | `pausando -> pausada` |
| `cancelando` | `cancelada` | `cancelando -> cancelada` |

- O contrato da parte 1 não tem `rodando -> na_fila`, então `rodando` volta à fila pelo caminho que ele permite, em três transições e três eventos na mesma transação de uma só execução: ou tudo confirma, ou a execução fica como estava. Uma transição direta pediria migração nova (o gatilho `investigation_run_transicao` é parte do esquema) e não foi feita; fica como proposta ao Tech Lead.
- `iniciada_em` não é reescrita. A execução devolvida à fila volta a `rodando` por `iniciar`, e só toma itens `pendente`.
- Itens `em_execucao` com lease vencido são da fila liberar (#146); a recuperação não altera nenhum item, então um item terminado nunca é refeito. Um item que estava em andamento quando o processo caiu pode rodar de novo depois que a fila o liberar, como em qualquer retry.
- É idempotente: rodar de novo não acha mais nada. Cada execução é relida sob a trava de escrita; a que outro processo já mudou fica como está.

**Posse do orquestrador.** `Ciclo(..., posse_de=...)` recebe, por Workspace, a posse de quem conduz a execução. Quem ligar o orquestrador precisa passá-lo no `Ciclo` da subida: sem ele, só o lease do item conta, e a recuperação pode devolver à fila uma execução que um orquestrador vivo ainda conduz entre dois itens. Ver [orquestração, "Retomada"](orquestracao.md#retomada-257).

**Suspensão durante a investigação.** Se o lease vence após o vínculo e ninguém assumiu, o orquestrador usa `pedir_pausa` e `fechar_pedido` e registra `lease_expirado` em `orquestracao_parada`. Um pedido de pausa ou cancelamento em curso prevalece. Depois de `retomar`, o item pendente volta a rodar sem repetir cobranças dos concluídos. Se outro orquestrador assumiu, ele conduz a execução. Veja [a perda do lease após o vínculo](orquestracao.md#vínculo-recusado-309).

## RunEvent e log

`Eventos` grava um RunEvent por transição e por término de WorkItem, com a próxima sequência da execução (contínua, sem buraco, por execução e por Workspace) e o `ts` do relógio injetado, em UTC com milissegundos. A mudança e o evento confirmam juntos ou são desfeitos juntos: o chamador abre `with eventos.transacao():` e faz as duas coisas dentro dele. Quem termina o item (o executor, pela `Fila` da #146, que não emite RunEvent) chama `registrar_termino_item(ws, execucao_id, work_item_id)` na mesma transação em que o conclui, uma vez por término; ele lê o item do banco e recusa, sem gravar, o que não existe, é de outra execução ou ainda não terminou. O formato da carga e o da linha de log estão em [observabilidade](observabilidade.md#alinhamento-com-runevent-e-métricas-de-benchmark).

**Atomicidade com erro tratado.** Quando o chamador já abriu uma transação (por `eventos.transacao()` ou por `armazenamento.transacao()`), cada operação do ciclo roda num SAVEPOINT. Se ela falha depois de gravar a transição (por exemplo, ao gravar o evento) e o chamador trata o erro e confirma a transação de fora, a transição some junto com o evento que não existiu: nunca fica uma sem a outra, e o que veio antes na mesma transação continua. O estado e a sequência valem para quem os relê depois do commit.

**Log só depois do COMMIT real.** A linha de log de cada evento é agendada com `ao_confirmar` do adaptador e só sai quando a transação aberta por `transacao()` de fato confirma, seja ela do `Eventos` ou do chamador. Rollback, erro ou a volta de um bloco aninhado desfeito descartam a linha. Fora de qualquer transação, `registrar` grava o evento e loga em seguida. A linha sai com `request_id`, `lote_id` e `rodada_id` do contexto em que o evento foi registrado, não os de quem confirma a transação de fora: o contexto é capturado no registro e restaurado na emissão. Uma transação aberta fora de `transacao()` (como a `ArmazenamentoSqlite.transacao_unica`) é recusada com `ErroPersistencia` antes de gravar qualquer coisa, porque o adaptador não governa o COMMIT dela; as operações do ciclo, `Eventos.transacao()`, `Eventos.registrar` e a própria `armazenamento.execucao.transacao()` aberta como bloco de fora passam por essa recusa. Limite: SQL direto na conexão aberto com `BEGIN` por fora do adaptador também cai nessa recusa, mas só quando a transação ainda está aberta no momento da operação.

**Motivo da falha.** O motivo vai para `investigation_run.motivo` e para a `carga` do RunEvent, e o contrato proíbe segredo e conteúdo coletado nos dois (`execucao.md`). Texto livre não dá essa garantia (o redator de log só conhece alguns formatos de chave), então a fronteira da persistência (`motivo_seguro`, usado por `Ciclo` e por `Eventos.registrar_transicao`) grava só um destes códigos, o mesmo valor na execução, no evento e no log: `limite_de_tentativas`, `fonte_indisponivel`, `tempo_esgotado`, `recusado_pela_politica`, `erro_interno` e `falha_nao_classificada`. Qualquer outro texto de 1 a 500 caracteres vira `falha_nao_classificada`: a falha é registrada e o texto não. Motivo ausente, vazio ou maior que 500 caracteres continua recusado com `ExecucaoInvalida`, sem gravar nada. Código novo exige acrescentá-lo a `MOTIVOS_DE_FALHA`.

## O que o adaptador ganhou

No fim de `sqlite_execucao.py` (bloco `# ciclo e eventos (#147)`): as leituras `listar_execucoes_por_estado(workspace_id, estados)` e `listar_workspaces_com_execucao_em(estados)`, que só leem (a segunda devolve só ids de Workspace, para a recuperação saber onde procurar; as duas recusam estado fora dos 8 do contrato com `ExecucaoInvalida`), e as duas garantias de transação, `transacao_atomica()` (SAVEPOINT dentro de uma transação aberta) e `ao_confirmar(acao)` (ação depois do COMMIT real).

Fora do bloco final, este PR mexe em código da parte 1: `__init__` ganhou o contador de blocos e a lista de ações pós-commit, e `transacao()` passou a rodar essas ações depois do COMMIT do bloco de fora e a descartá-las em erro. O comportamento de confirmar e desfazer não mudou, e a fila (#146) não precisa mudar: ela chama `transacao()` como antes.

## Verificação

```bash
uv run pytest -q tests/execucao
bash verificar.d/py-importlinter.sh
uv run python scripts/checar-mypy-estritos.py
```
