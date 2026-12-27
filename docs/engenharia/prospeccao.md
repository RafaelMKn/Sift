# ProspectingRun: plano congelado, prévia paginada e seleção (#154)

Parte 2 da [#35](https://github.com/RafaelMKn/Sift/issues/35). A parte 1 ([descoberta](discovery.md)) calcula a `Descoberta` de um `QueryPlan` sem gravar nada; esta parte a grava. Os nomes e as chaves vêm da [ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md): a ProspectingRun tem a chave `(workspace_id, prospecting_run_id)` e liga ao esquema de execução da [#145](execucao.md) por `investigation_run.prospecting_run_id` e pelo RunEvent.

O que entra: a migração `0004_prospecting_run.sql`, `raio_x.db.sqlite_prospeccao` (adaptador), `raio_x.execucao.prospeccao` (serviço), `raio_x.execucao.prospeccao_modelo` (tipos, erros e porta, o único módulo que a `web` importa) e `raio_x.web.prospeccoes` (rotas). O `raio-x web` liga a API quando recebe a raiz do catálogo (seção "Ligação ao app"). A tela que vem depois da seleção está em [tela da investigação](tela-da-investigacao.md).

## Estados

```text
previa_pronta ──seleção──▶ selecionada        (uma vez; não volta)
```

- **Criar exige o orçamento confirmado, antes da primeira leitura** ([ADR 0009](../adr/0009-escopo-de-produto-do-beta.md), seção 1): o pedido leva `confirmacao_orcamento` com a `meta` e o `orcamento` do plano. Sem ela (ou com outro número), a recusa é `orcamento_nao_confirmado`, o catálogo não é aberto, nada é gravado e nenhum evento é emitido. Só com a confirmação certa a descoberta roda.
- **Criar** é descobrir e gravar numa só chamada: a descoberta roda **antes** da transação de escrita, e o plano, o resultado e o evento `prospeccao_criada` entram juntos. Plano recusado ou fonte indisponível não grava nada (não há estado `falhou`: não existe execução a falhar). A ordem das recusas é: plano inválido, orçamento não confirmado, fonte indisponível.
- **O plano não muda depois de criado.** O JSON do plano, o hash (`QueryPlan.sha256`, da parte 1), a impressão, as versões das fontes, as contagens, as recusas, os avisos e os candidatos são imutáveis: o banco recusa o `UPDATE` (`registro_imutavel`), e a prospecção não se apaga. A única mudança de uma prospecção é `previa_pronta` → `selecionada`, junto com as marcas dos escolhidos.
- **Duplicar** cria **outra** prospecção do mesmo plano: relê o plano gravado, confere o hash gravado, **exige a confirmação do orçamento contra esse plano** (a duplicação lê a fonte de novo, então vale a mesma regra do criar), descobre de novo (o catálogo pode ter outra versão), e grava `duplicada_de`. A original não é tocada.
- **A prévia é idempotente.** Ler uma página nunca descobre de novo nem grava: a mesma página volta igual até a seleção, que só acrescenta as marcas `selecionado` e o `investigation_run_id` de cada escolhido.

## Candidatos e ambíguos

Cada candidato resolvido tem `identidade` (única na prospecção), `candidato`, `resolucao` e a marca de seleção. Os ambíguos (a raiz de CNPJ casa com mais de uma Company do Workspace) ficam gravados à parte e **não são selecionáveis**: o ambíguo precisa ser resolvido pelo operador antes. A prévia devolve os primeiros 200 e `total_ambiguos`.

A descoberta para na `meta` de candidatos promovíveis, então uma seleção nunca passa da `meta` do plano.

## Seleção

`POST /api/prospeccoes/{id}/selecao` com `{"modo", "identidades"}`. A seleção **não repete** a confirmação do orçamento de descoberta: a prospecção só existe depois de confirmada (criar e duplicar a exigem), e um campo `confirmacao_orcamento` neste corpo é `corpo_invalido`:

- `modo: "automatica"`: todos os candidatos da prévia (nenhum ambíguo); não leva `identidades`.
- `modo: "manual"`: de 1 a 10.000 identidades, sem repetição, todas candidatas desta prospecção (ambíguas ou desconhecidas são recusadas sem repetir o valor).

Tudo numa transação: a decisão (a prospecção ainda está em `previa_pronta`?) e os efeitos ficam juntos. Para cada escolhido, cria uma InvestigationRun `na_fila` com `tipo_origem = prospeccao` e `prospecting_run_id`, registra a criação (RunEvent) e grava a marca; no fim muda a prospecção para `selecionada` e registra `prospeccao_selecionada`. O banco confere que o número de marcados é o `total_selecionados` (`selecao_incoerente`). Nenhum WorkItem é criado: **iniciar** é do executor (parte 4 da #34).

A primeira seleção responde 201; repetir a mesma devolve a mesma resposta com `criada: false` (HTTP 200) e não grava nada; uma seleção diferente da feita é `selecao_ja_feita` (409), sem efeito. Duas seleções ao mesmo tempo: a trava de escrita do SQLite ordena, uma ganha e a outra vê `selecionada`.

### Da seleção à investigação

Quando a seleção manual ou automática devolve execuções, **Revisar sites e orçamento** abre a [investigação](tela-da-investigacao.md) do `prospecting_run_id` desse resultado. A seleção repetida dá o mesmo acesso, sem afirmar que as execuções ainda estão na fila. Sem execuções, a ação não aparece. Duplicar e iniciar uma nova prospecção continuam disponíveis.

O orçamento de descoberta limita os registros consultados para montar a prévia. O da investigação é separado e compartilhado pelas empresas escolhidas. Abrir o link só consulta o estado atual. A confirmação dos sites e dos limites só inicia leituras quando a [leitura de sites](investigacao.md) está ligada; ela vem desligada.

## Rotas

Só por acréscimo; as rotas existentes não mudam (o snapshot do OpenAPI só ganha caminhos). O Workspace é do servidor (quem monta a fábrica em `raio_x.cli.ligar_prospeccao`), nunca do pedido: nenhum cabeçalho ou campo o escolhe, e a prospecção de outro Workspace é `prospeccao_inexistente`.

| Rota | O que faz | Sucesso |
| --- | --- | --- |
| `POST /api/prospeccoes` | corpo: `{"plano": <QueryPlan>, "confirmacao_orcamento": {"meta", "orcamento"}}` (`versao_plano` pode faltar e vale 1); congela o plano e a prévia | 201, a prospecção (`prospecting_run_id`, `plano_sha256`, `plano`, `total`, `total_ambiguos`, `contagens`, `recusas`, `avisos`, `versoes`, `estado`...) |
| `GET /api/prospeccoes/{id}` | a prospecção | 200 |
| `GET /api/prospeccoes/{id}/previa?tamanho=&apos=` | uma página: `itens`, `proximo`, `total`, `ambiguos`, `total_ambiguos`, `contagens`, `recusas`, `avisos`, `orcamento_esgotado`, `versoes`. `tamanho` de 1 a 1.000 (padrão 50); `apos` é o `proximo` da página anterior | 200 |
| `POST /api/prospeccoes/{id}/selecao` | seleciona e cria as InvestigationRuns | 201, ou 200 se repetida (`criada: false`) |
| `POST /api/prospeccoes/{id}/duplicar` | corpo: `{"confirmacao_orcamento": {"meta", "orcamento"}}`, iguais aos do plano congelado; nova prospecção do mesmo plano | 201 |

O cursor `proximo` é opaco e amarrado à prospecção (Workspace, id e hash do plano): o de outra prospecção, ou adulterado, é `cursor_invalido`.

### Erros

`{"detail": {"codigo": "...", "mensagem": "..."}}`. A mensagem é fixa: nunca repete o plano, a identidade, o cursor nem o corpo recebido (o 422 padrão do FastAPI repetiria; nestas rotas ele vira `corpo_invalido`). O OpenAPI declara esse mesmo corpo (`ErroDeProspeccao`) em cada código de erro de cada rota, e só os códigos que a rota devolve (`GET /{id}` não declara 422); `tests/execucao/test_prospeccao_openapi.py` compara cada resposta real com o schema declarado.

| `codigo` | HTTP | Quando |
| --- | --- | --- |
| `plano_invalido` | 422 | o plano não é um `QueryPlan` válido, ou o catálogo recusou um filtro |
| `corpo_invalido` | 422 | JSON ilegível, tipo errado, campo desconhecido ou parâmetro de consulta mal formado |
| `cursor_invalido` | 422 | `apos` malformado ou de outra prospecção; `tamanho` fora de 1 a 1.000 |
| `selecao_invalida` | 422 | modo desconhecido, lista vazia/repetida/grande demais, identidade ambígua ou desconhecida |
| `orcamento_nao_confirmado` | 422 | criar ou duplicar sem a confirmação, ou com outra `meta` ou `orcamento` que não os do plano (congelado, na duplicação) |
| `prospeccao_inexistente` | 404 | não há prospecção com esse id neste Workspace |
| `selecao_ja_feita` | 409 | a prospecção já foi selecionada de outro modo ou com outros candidatos |
| `fonte_indisponivel` | 503 | a fonte de descoberta não abriu (por exemplo, nenhum catálogo publicado); nada é gravado |
| `prospeccao_indisponivel` | 503 | esta instância do app não tem a prospecção ligada (sem `--catalogo` nem `SIFT_CATALOGO_RAIZ`) |

### Divergências da proposta da tela (PR #183)

A tela propõe (`web/src/prospeccao/fonte.ts`, `tipos.ts`) `criarPlano`, `lerPrevia`, `selecionar`, `confirmarOrcamento` e `iniciar`, todas por `plano_sha256`. Os nomes dos campos da prévia foram mantidos (`itens`, `proximo`, `total`, `ambiguos`, `contagens`, `recusas`, `avisos`, `orcamento_esgotado`). O que diverge, e por quê:

- **Chave da rota:** `prospecting_run_id` (a chave da ADR 0010), não `plano_sha256`. O mesmo plano pode ter várias prospecções (duplicar), então o hash não identifica uma. O hash continua em toda resposta.
- **`criarPlano` também descobre e grava a prévia** (a proposta só congelava o plano), porque a prévia precisa ser estável e paginável sem refazer a descoberta.
- **Sem `confirmarOrcamento` nem `iniciar` separados:** a confirmação vai no corpo de criar e de duplicar (conferida contra o plano, antes de ler a fonte) e a seleção cria as InvestigationRuns `na_fila`; iniciar é do executor da parte 4 da #34.
- **`modo` `automatica`/`manual` na seleção:** o modo não está no `QueryPlan` (pendência da #183); fica na prospecção, fora do hash do plano. A seleção manual é um subconjunto dos candidatos; nunca passa da `meta`.
- **Códigos de erro:** os da proposta que existem aqui são `plano_invalido`, `cursor_invalido`, `selecao_invalida` e `orcamento_nao_confirmado`. `plano_desconhecido` virou `prospeccao_inexistente` (404, a chave mudou) e `indisponivel` virou `fonte_indisponivel`/`prospeccao_indisponivel` (503). Novos: `selecao_ja_feita` e `corpo_invalido`. Fonte fora do ar é erro (nada é criado), não aviso: não há código de aviso de "fonte indisponível" (outra pendência da #183).
- **Itens com mais campos:** `identidade`, `selecionado` e `investigation_run_id` em cada item. Ambíguos limitados a 200 mais `total_ambiguos`.
- **`versoes`** é `[{"adaptador", "versao"}]` (a tela não a mostra).
- **`plano`** na resposta não é o `plano` do corpo literal: traz os campos já normalizados e `versao_plano`.

## Eventos

`Eventos` (parte 3 da #34) com `tipo_execucao = prospecting_run`, na mesma transação do efeito; o log só sai depois do COMMIT. A `carga` tem só estado, contadores e hash, nunca identidade nem plano:

- `prospeccao_criada`: `estado_novo`, `plano_sha256`, `total`, `total_ambiguos`, `orcamento_esgotado`, `confirmacao` (`{meta, orcamento}` confirmados) e `duplicada_de` quando é duplicata.
- `prospeccao_selecionada`: `estado_anterior`, `estado_novo`, `modo`, `total_selecionados`, `plano_sha256`.

Cada InvestigationRun criada pela seleção registra a criação com `{prospecting_run_id}`.

## Migração `0004` e caminho de volta

`src/raio_x/db/migrations/sqlite/transacional/0004_prospecting_run.sql`. Forward-only (não há `down`); a `0001`, a `0002` e a `0003` ficam intactas. Cria `prospecting_run` e `prospecting_candidate` (chaves com `workspace_id` primeiro), os gatilhos de imutabilidade, de seleção e de não exclusão, o gatilho `investigation_run_prospeccao_existe`, a visão de auditoria `investigation_run_prospeccao_orfa` e troca o `run_event_execucao_existe`.

- **Sem chave estrangeira em `investigation_run.prospecting_run_id`.** O SQLite não acrescenta chave estrangeira a tabela existente, e refazer `investigation_run` (pai de `work_item`) dentro da transação da migração falha ao confirmar (`FOREIGN KEY constraint failed`, também com `defer_foreign_keys`). O vínculo é por gatilho: inserir uma InvestigationRun de origem `prospeccao` exige que a prospecção exista no mesmo Workspace (`alvo_inexistente`), e a prospecção não se apaga nem muda de identidade, que é o que a chave estrangeira garantiria.
- **Origens legadas da `0003` (L-027).** A `0003` aceitava `tipo_origem = 'prospeccao'` sem prospecção (a tabela não existia). A migração **não apaga nem inventa** nada: essas execuções ficam como estão, e a visão `investigation_run_prospeccao_orfa` (`workspace_id`, `investigation_run_id`, `prospecting_run_id`) as lista para o dono decidir (`SELECT * FROM investigation_run_prospeccao_orfa`; vazia num banco que nasceu na `0004`). O gatilho só vale para a linha que ainda não existe: repetir a inserção de uma execução já gravada segue a regra comum (igual: `False`, nada muda; diferente: `ConflitoDeIdentidade`), mesmo com origem legada, e uma execução nova de prospecção continua exigindo a prospecção no mesmo Workspace. `tests/execucao/test_prospeccao_migracao.py` migra um banco da `0003` com essas origens e confere as duas coisas. `PRAGMA foreign_key_check` não vê esse vínculo, por isso a visão.
- **Caminho de volta:** antes de abrir o banco com este código, faça `sift backup`; o retorno é `sift restaurar` desse backup e voltar o código anterior. Um banco já migrado pela `0004` não é aceito pelo código anterior (versão desconhecida, `MigracaoDivergente`), como na [ADR 0008](../adr/0008-persistencia-e-isolamento.md). A migração só cria objetos novos; não toca em dado existente.

## Ligação ao app

`raio_x.web.app.criar_app(..., prospeccao=fabrica)` recebe uma **fábrica** que abre uma porta por pedido (a conexão do SQLite é de uma thread só e o FastAPI roda cada rota numa thread do pool). `raio_x.cli.ligar_prospeccao(pasta_do_banco, raiz_do_catalogo, workspace_id)` monta essa fábrica; a `web` não importa `db` nem `catalogo` (contratos do `.importlinter`). Sem a fábrica, as rotas respondem 503 `prospeccao_indisponivel`.

### Ligação pelo comando `raio-x web`

`raio-x web --catalogo RAIZ` (ou a variável de ambiente `SIFT_CATALOGO_RAIZ`; a opção vence a variável) monta o app com `criar_app(saida, host=..., prospeccao=ligar_prospeccao(pasta_do_banco(saida), RAIZ))`, no Workspace `beta`, usando o banco em `saida/banco/`. O banco é criado e migrado ao primeiro pedido, como em qualquer uso do `ArmazenamentoSqlite`. Sem a opção nem a variável, o app sobe como antes e as rotas respondem 503 `prospeccao_indisponivel`, com uma mensagem que cita as duas formas de configurar. Com a raiz configurada mas sem versão publicada do catálogo, a resposta é 503 `fonte_indisponivel` (sem o caminho). A opção `--ler-sites` (ou `SIFT_LER_SITES=1`) liga a [leitura de sites da investigação](investigacao.md). `tests/execucao/test_prospeccao_cli.py` percorre criar, prévia e seleção pelo app que o próprio comando entrega ao servidor.

Um catálogo fica em `RAIZ`, publicado por `raio-x catalogo importar --raiz RAIZ ...` ([catálogo](catalogo.md)).
