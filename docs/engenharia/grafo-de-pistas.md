# Grafo de pistas persistido e ligado aos WorkItems (#152)

Parte 3 da [#37](https://github.com/RafaelMKn/Sift/issues/37). A [parte 1](pistas.md) (roteador, em memória) e a parte 2 (Policy Gate) decidem quais pistas viram Action. Esta parte grava o resultado: o grafo (nós e arestas, com evidência e origem por aresta), a ligação de cada Action aprovada ao WorkItem dela e um RunEvent para cada pista aceita, descartada e negada. A lógica do roteador não muda: o serviço só lê o `Roteamento` que ele devolve.

O que entra: a migração `0005_grafo_de_pistas.sql`, `raio_x.db.sqlite_grafo` (adaptador, `ArmazenamentoSqlite.grafo`) e `raio_x.execucao.grafo` (serviço e porta, na camada de Aplicação ao lado de `fila` e `ciclo`). Não entra: adaptador de fonte, executor que toma os itens da fila (parte 4 da [#34](https://github.com/RafaelMKn/Sift/issues/34)), rota HTTP e tela, e a gravação da Evidence (ver "Evidência").

## Uso

```python
servico = ServicoGrafo(
    workspace_id="ws-a",
    execucao=armazenamento.execucao,   # ExecucaoSqlite: fila, ciclo e eventos
    grafo=armazenamento.grafo,         # GrafoSqlite
)
resultado = servico.gravar("run-1", roteador.instantaneo())   # ou o que `executar` devolve
grafo = servico.ler("run-1")
```

`gravar(investigation_run_id, roteamento, *, limite_tentativas=3)` grava o retrato inteiro numa só transação (`BEGIN IMMEDIATE`) e devolve um `ResultadoGravacao` com o que foi criado de novo (`nos_novos`, `arestas_novas`, `acoes_novas`, `itens_novos`, `descartadas_novas`, `negadas_novas`) e os WorkItems das Actions. `alterou` é falso quando o retrato já estava gravado. `ler(investigation_run_id)` devolve o `GrafoGravado` (`nos`, `arestas`, `acoes`, `descartes`), com `Node` e `Edge` de `raio_x.pistas` na mesma ordem natural do `Roteamento`. A leitura não trunca: uma tabela com mais de 100.000 linhas da execução (`LIMITE_DA_LEITURA`) é `ErroPersistencia`.

O serviço é de um Workspace (`workspace_id` validado por `empresas.validar_workspace`). O relógio, o gerador de ids dos eventos e o dos WorkItems (`gerar_id_item`) são injetados; nada aqui dorme.

## Tabelas (migração `0005`)

Em todas, `workspace_id` é a primeira coluna e `investigation_run_id` a segunda, de toda chave primária, única e estrangeira. Nenhuma coluna guarda conteúdo de página nem estado de qualificação. O grafo só se acrescenta: um gatilho recusa `UPDATE` e `DELETE` (`registro_imutavel`).

| Tabela | Chave | O que guarda |
| --- | --- | --- |
| `grafo_no` | `(workspace_id, investigation_run_id, tipo, valor)` | Um recurso ligado ao alvo: `tipo` é um de `TIPOS_DE_NO` e `valor` é o valor canônico de `Node` (o CNPJ, só os 14 dígitos). |
| `grafo_aresta` | A aresta inteira: `(workspace_id, investigation_run_id, relacao, de, para, origem_adaptador, origem_fonte, origem_recurso, evidence_id, escopo, identidades)` | Uma `Edge`. Origem (`origem_adaptador`, `origem_fonte`, `origem_recurso_tipo` e `_valor`) e `evidence_id` são obrigatórios no banco, **por aresta**. As pontas e o recurso da origem são chaves estrangeiras de `grafo_no`. |
| `grafo_acao` | `(workspace_id, investigation_run_id, acao, recurso_tipo, recurso_valor, escopo)` | Uma Action aprovada, o `adaptador` escolhido pelo roteador e o `work_item_id` ligado. Única também por `(workspace_id, work_item_id)`. |
| `grafo_descarte` | `(workspace_id, investigation_run_id, decisao, codigo, recurso_tipo, recurso_sha256)` | Uma decisão distinta de descarte (`descartada`) ou de negação (`negada`): só código e hash. |

Duas fontes que afirmam a mesma relação entre os mesmos nós são duas arestas, cada uma com a sua origem e a sua evidência; repetir a mesma aresta (mesma origem, evidência e escopo) não grava nada. O valor de `relacao` e de `tipo` no banco repete `Relacao` e `TIPOS_DE_NO`; `tests/execucao/test_grafo_migracao.py` confere os dois contra o código.

## Regras

1. **Reprocessar não duplica.** Cada gravação é `INSERT ... ON CONFLICT DO NOTHING` e só quem criou a linha registra o evento dela. Gravar o mesmo retrato outra vez, ou um retrato maior da mesma investigação (o que `Roteador.instantaneo` devolve depois de cada `receber`), não cria nó, aresta, WorkItem nem evento. Vale também para dois processos sobre o mesmo arquivo SQLite: a trava de escrita serializa as transações, e `tests/execucao/test_grafo_concorrencia.py` prova com processos de verdade que a soma do que cada um criou é o total.
2. **Action aprovada vira WorkItem pela fila.** Para cada `Action` do `Roteamento`, o serviço chama `Fila.enfileirar(run, acao, recurso, escopo)` (#146), com `recurso` igual a `tipo:valor` do nó (`recurso_do_item`). É a chave de idempotência da [ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md): um item já existente para a mesma tríade, criado por quem for, é reaproveitado e ligado; nenhum outro é criado. A ligação em `grafo_acao` guarda o adaptador, que o WorkItem não guarda. Um gatilho confere que o item ligado é o da mesma execução, ação, recurso e escopo.
3. **Decisão e efeito na mesma transação.** Nós, arestas, WorkItems, ligações, descartes e RunEvents confirmam juntos ou nenhum confirma, e a linha de log de cada evento só sai depois do COMMIT (o mesmo mecanismo do #147). Uma recusa não grava nada, nem evento:
   - execução que não existe neste Workspace: `ReferenciaInexistente`;
   - retrato incoerente (uma aresta ou Action cita um nó que não está em `nos`), objeto que não é um `Roteamento`, valor acima do limite do banco ou `limite_tentativas` inválido: `ExecucaoInvalida`;
   - a mesma tríade já ligada a outro adaptador: `ConflitoDeIdentidade`;
   - execução `cancelando`, `cancelada`, `concluida` ou `falhou` e algo novo para gravar: `ExecucaoInvalida`. Repetir o que já está gravado nesses estados é permitido e não faz nada.
4. **Posse ligada ao Workspace.** A execução de outro Workspace é `ReferenciaInexistente` na gravação e na leitura. O banco recusa, por chave estrangeira e gatilho, um nó, uma aresta, uma Action ou um item que cruze Workspace ou execução.
5. **Nada de conteúdo coletado.** O RunEvent e `grafo_descarte` levam só ids, nomes de ação e de adaptador, códigos de vocabulário fechado, contadores e o SHA-256 de `tipo:valor` do recurso (`sha256_do_recurso`). Nem o recurso, nem a URL, nem o texto livre de um avaliador de política. Nenhuma mensagem de erro repete um valor recebido.

## RunEvent

Todos com `tipo_execucao = investigation_run` e `execucao_id` igual à execução, na sequência dela (a mesma de `execucao.md`). A `carga` também leva `request_id` e `rodada_id` do contexto de log, quando existem. Um evento sai uma única vez por decisão distinta; no reprocessamento não sai de novo.

| Evento | Quando | Campos da `carga` |
| --- | --- | --- |
| `pista_aceita` | Uma Action aprovada foi ligada ao WorkItem pela primeira vez. | `work_item_id`, `acao`, `adaptador`, `escopo`, `recurso_tipo`, `recurso_sha256`, `item_criado` |
| `pista_descartada` | Primeira vez que o roteador descarta aquele recurso por aquele motivo. | `codigo`, `recurso_tipo`, `recurso_sha256`, `ocorrencias` |
| `pista_negada` | Primeira vez que a política nega aquele recurso por aquele motivo. | `codigo`, `recurso_tipo`, `recurso_sha256`, `ocorrencias` |
| `grafo_atualizado` | Resumo, só quando a gravação criou algo. | `nos_novos`, `arestas_novas`, `acoes_novas`, `itens_novos`, `descartadas_novas`, `negadas_novas`, `total_nos`, `total_arestas` |

- `codigo` da `pista_descartada` é o `Motivo` do descarte (`sem_vinculo_com_alvo`, `identidade_ambigua`, `cnpj_invalido`, `duplicada`, `sem_adaptador`, `limite_do_adaptador`, `limite_de_passos`). `politica_negada` não sai como descarte: vira `pista_negada`.
- `codigo` da `pista_negada` é o código do `MotivoNegacao` do Policy Gate que o roteador guardou em `Descarte.detalhe`. Um motivo que não está no vocabulário (um avaliador que devolve texto livre) é gravado como `negacao_nao_classificada`; o texto nunca é gravado. O banco só aceita `codigo` em `[a-z0-9_]`.
- `ocorrencias` é quantas vezes o roteador registrou aquela decisão para aquele recurso no retrato em que ela apareceu pela primeira vez.
- `item_criado` é falso quando o WorkItem já existia e só foi ligado.

O alinhamento com o log está em [observabilidade](observabilidade.md).

## Evidência

`grafo_aresta.evidence_id` é a referência opaca de `EvidenciaRef` a `evidence (workspace_id, evidence_id)` da ADR 0010, **sem chave estrangeira**: quem coleta a página (o conector, `raio_x.site.conector`) só monta a `EvidenciaRef` e não grava a Evidence antes do grafo. Em `src/`, a tabela `evidence` (`0002`) só é gravada pela carga da migração do Beta (`raio_x.db.sqlite_migracao`). O tipo de Domínio `raio_x.evidencias.Evidence` (#200) existe, mas é persistido em outra tabela, `claim_evidence` (`0007`, ver [evidências](evidencias.md#persistência-sqlite-217)). Uma chave estrangeira recusaria todo grafo até lá. Cada aresta tem uma evidência obrigatória e não vazia (o banco recusa uma vazia), mas a gravação não prova que a Evidência existe. A consulta que uma chave estrangeira faria lista o que ficou sem Evidência gravada:

```sql
SELECT DISTINCT a.workspace_id, a.investigation_run_id, a.evidence_id
FROM grafo_aresta AS a
WHERE NOT EXISTS (
    SELECT 1 FROM evidence AS e
    WHERE e.workspace_id = a.workspace_id AND e.evidence_id = a.evidence_id
);
```

Quando a Evidence for gravada pela coleta, uma migração nova pode acrescentar a chave estrangeira (a `0005` não muda).

## Migração `0005` e caminho de volta

`src/raio_x/db/migrations/sqlite/transacional/0005_grafo_de_pistas.sql`. Forward-only: não há `down`. Só **acrescenta**: cria quatro tabelas, um índice e os gatilhos delas, sem `ALTER`, `DROP` nem `UPDATE` e sem tocar na `0001` a `0004` (arquivos intactos; `verificar.d/py-migracoes-imutaveis.sh` confere contra a base do PR e `tests/execucao/test_grafo_migracao.py`, os checksums). Aplicada sobre um banco da `0004`, nenhuma linha nem objeto existente muda, byte a byte. Uma `0005` que falha é desfeita inteira e não é registrada.

- **Caminho de volta:** antes de abrir o banco com este código, faça `sift backup`; o retorno é `sift restaurar` desse backup e voltar o código anterior. Um banco já migrado pela `0005` não é aceito pelo código anterior (versão desconhecida, `MigracaoDivergente`), como na [ADR 0008](../adr/0008-persistencia-e-isolamento.md). Como a migração só cria objetos novos e vazios, o backup tirado antes dela é também o estado exato dos dados anteriores.
- **Sem dado migrado:** nenhuma linha é criada na migração; o grafo só nasce quando `ServicoGrafo.gravar` roda.

## Fora desta parte

- **Quem chama `gravar`** (o orquestrador e o executor que toma os itens) é a parte 4 da #34 e a #196. O serviço não chama o roteador nem um adaptador: recebe o `Roteamento` pronto.
- **Retomar um roteador a partir do banco** (reconstruir o estado em memória do roteador com `ler`) não existe; `ler` devolve o que o roteador precisaria, e `grafo_acao.adaptador` guarda o que o WorkItem não guarda.
- **Resultado de cada Action** (`Roteamento.resultados`) não é gravado: o que fica é o grafo aceito. Quem precisa do `Result` por Action guarda no `resultado_parcial` do WorkItem, pela fila.

## Como verificar

```bash
uv run pytest tests/execucao/test_grafo.py tests/execucao/test_grafo_isolamento.py \
  tests/execucao/test_grafo_concorrencia.py tests/execucao/test_grafo_migracao.py
bash verificar.d/py-importlinter.sh
bash verificar.d/py-mypy.sh
```
