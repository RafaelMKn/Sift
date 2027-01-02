# Plano de migração do Beta: da `saida/` em JSON à persistência transacional

Este documento é o plano da issue #26. Ele diz, para cada arquivo e cada rota de hoje, para onde o dado vai, o que continua valendo para o cliente atual, como se volta atrás e qual teste prova isso. Ele não implementa nada e não escolhe armazenamento: a implementação é a issue #32 (marco M1) e as que ela decompuser.

Estado do que é decisão e do que é proposta:

- **Decidido e vigente:** a política da [ADR 0008](../adr/0008-persistencia-e-isolamento.md) (migração imutável e forward-only, backup antes de migrar, `workspace_id` em toda entidade nova) e o envelope `versao_esquema` (#5, atualização de 18/12/2026 da mesma ADR).
- **Decidido e vigente (ADR 0010):** os nomes das entidades, as chaves de identidade (incluindo as três do catálogo, aceitas junto com a indexação por CNPJ raiz e completo na [#249](https://github.com/RafaelMKn/Sift/issues/249)) e as regras de identidade da [ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md), Aceita desde 19/12/2026 pela decisão do mantenedor na [#105](https://github.com/RafaelMKn/Sift/issues/105). Todo destino da seção 2 segue a ADR. Se a ADR mudar um nome ou uma chave, este plano muda junto, antes de virar código. Seguem como proposta da ADR os demais detalhes de contrato do catálogo e os módulos que ainda não existem.
- **Proposta deste plano:** os passos, as contagens, a tabela de correspondência de IDs e as deprecações. Cada ponto sem decisão do mantenedor está marcado como proposta ou listado na seção 8.
- **Armazenamento:** a decisão do mantenedor, registrada na [issue #10](https://github.com/RafaelMKn/Sift/issues/10#issuecomment-7858260118), é SQLite em modo WAL para o transacional, Parquet versionado com DuckDB para o catálogo e BLOB num SQLite separado para os snapshots. A [ADR 0011](../adr/0011-armazenamento-beta.md), Aceita, a documenta e consta da `main`. Os passos abaixo não dependem dessa escolha: dizem o que cada um exige do armazenamento, não como ele é feito.

Tudo o que o inventário afirma foi conferido no código e no OpenAPI da `main` na data deste documento (19/12/2026).

## 1. Inventário do estado atual

### 1.1 Arquivos de `saida/`

`saida/` é a raiz de dados do Beta (o argumento `--saida` da API e dos comandos). Cada lote e cada consulta avulsa tem uma pasta própria, com o mesmo formato da raiz.

| Arquivo | Quem grava | Formato e versão | Chave interna | Quem lê |
| --- | --- | --- | --- | --- |
| `resultado.json` (raiz, `lotes/<lote_id>/`, `consultas/<id>/`) | `pipeline._gravar`, que chama `gravar_json_resultado`; a coleta direta usa o mesmo helper | Envelope `{"versao_esquema": 2, "dados": [registros]}`; a lista na raiz é a versão 1 legada e continua legível | `id` do registro (o Lead) | `web.dados.ler_resultado`, `sift db importar` |
| `md/<id>.md` (ou `md/NNN.md` quando o `id` é numérico), na pasta de cada resultado | `pipeline.salvar_coleta` | Texto markdown coletado. O registro aponta para ele em `coleta.evidencia.arquivo` | nome do arquivo | `GET /api/lojas/{id_}/markdown`, `sift db importar` |
| `NNN.md` direto na pasta (sem `md/`) | a coleta direta, o módulo `raio_x.coleta` rodado como programa (`coleta._salvar`) | Mesmo conteúdo, outro caminho | número do `id` | as mesmas leituras |
| `md/pagina-<registro>-<endereço>.txt`, na pasta de cada resultado (#586) | `coleta.gravar_paginas_extras`, chamada pelos dois gravadores acima; `coleta.remover_paginas_antigas` apaga os de coletas anteriores do mesmo registro | Texto das páginas do site além da inicial, sem contatos ([site](site.md#texto-das-outras-páginas-na-coleta)). O registro aponta para cada um em `coleta.evidencia.paginas[].arquivo` | nome do arquivo (registro e endereço resumidos) | a entrada da análise (`pipeline.analisar_registro`) |
| `metricas_rodada.json` (raiz, lote, consulta) | `observabilidade._gravar_metricas` | Objeto com `versao_esquema: 1` | `rodada_id` | `GET /api/status` (campo opcional `metricas_rodada`, lido da pasta do lote ativo ou da raiz) |
| `workspace/portfolio.json` | `Portfolio._gravar` | `{"versao_esquema": 2, "ofertas": [...]}`, cada oferta com a lista `criterios` (#585); lê também a versão 1 (par `criterio_3` e `criterio_7`), sem regravar, e o nome legado `versao_schema` | `id` da oferta, um slug | `/api/portfolio*`, `/api/produtos`, `/api/fit`, o pipeline |
| `workspace/config_ia.json` | `ConfigIA._gravar` | Envelope versão 2 com `provedor_ativo` e `modelos` | arquivo único | `/api/config/ia`, `/api/status`, o pipeline |
| `lotes/historico.json` | `HistoricoLotes._gravar` | `{"versao_esquema": 1, "ativo": ..., "lotes": [...]}`; sem o campo é lido como 1 | `lote_id` | `/api/lotes*` e toda rota com `lote_id` |
| `lotes/<lote_id>/entrada.csv` | `Tarefas.processar_lote` | Bytes da planilha enviada, sem alteração | `lote_id` | nenhuma rota; é o registro do que foi enviado |

Fora de `saida/`, o esquema Postgres da migração `0001_schema.sql` e o importador `sift db importar` seguem a [ADR 0003](../adr/0003-banco-de-dados-postgres.md) (adiada). Este plano não os altera. A ADR 0010 também não os reaproveita.

Dois comportamentos de hoje que o plano precisa respeitar:

- O construtor de `Portfolio` grava o portfólio-semente se `workspace/portfolio.json` não existe. Qualquer ferramenta de leitura da migração, em especial o dry-run, lê o arquivo diretamente e nunca instancia `Portfolio`, para não criar o arquivo numa `saida/` vazia. `ConfigIA` e `HistoricoLotes` devolvem o padrão sem gravar quando o arquivo falta.
- O `id` de um registro pode ser inteiro (coleta direta, que numera de 1 em diante) ou texto (planilha). A API sempre o devolve como texto (`str(reg.get("id"))` em `web/dados.py`).

**Origens do registro de Lead.** O `resultado.json` e o markdown aparecem em quatro origens. Cada uma tem destino, chave, contagem e teste neste plano (passos 1, 4 e 5 e seção 6):

| Origem | Pasta | Layout do markdown | `rodada` no registro | Quando a API a serve |
| --- | --- | --- | --- | --- |
| Lote | `lotes/<lote_id>/` | `md/<id>.md` | Sim | Lote ativo, ou `?lote_id=` |
| Consulta avulsa | `consultas/<id>/` | `md/<id>.md` | Sim | `GET /api/lojas/{id_}` sem `lote_id` |
| Raiz, coleta do pipeline (`sift coletar`, `sift rodar`: `pipeline.coletar_csv`) | `saida/` | `md/<id>.md` | Sim | Sem lote ativo (`web.app._resolver_lote`) |
| Raiz, coleta direta (`raio_x.coleta` como programa) | A pasta de saída informada; aqui, `saida/` | `NNN.md` direto na pasta | **Não**: `coleta.py` não carimba rodada | Sem lote ativo |

A raiz convive com os lotes: com lote ativo a API não a serve, mas o dado está lá e migra do mesmo jeito. O `id` do Lead da raiz pode ser inteiro, e a migração o guarda como texto. O importador Postgres de hoje recusa registro sem carimbo de rodada (`db/importar.py::importar_registro`); a migração não pode seguir esse comportamento, porque a raiz da coleta direta nunca teve o carimbo (seção 3, "Idempotência").

### 1.2 Rotas HTTP

O OpenAPI vigente (`docs/api/openapi.json`) tem 22 operações. A tabela da seção 5 tem uma linha para cada uma. Para refazer a contagem e a conferência:

```bash
python3 - <<'PY'
import json
d = json.load(open("docs/api/openapi.json", encoding="utf-8"))
rotas = sorted((m.upper(), p) for p, v in d["paths"].items() for m in v if m in {"get", "post", "put", "patch", "delete"})
print(len(rotas))
for r in rotas:
    print(*r)
PY
```

```bash
python3 - <<'PY'
import json, pathlib
doc = pathlib.Path("docs/engenharia/migracao-beta.md").read_text(encoding="utf-8")
d = json.load(open("docs/api/openapi.json", encoding="utf-8"))
faltam = [f"{m.upper()} {p}" for p, v in d["paths"].items() for m in v if m in {"get", "post", "put", "patch", "delete"} and f"`{m.upper()} {p}`" not in doc]
print("rotas sem linha neste documento:", faltam)
raise SystemExit(1 if faltam else 0)
PY
```

A segunda conferência sai com código 1 se alguma rota do OpenAPI não tiver linha em `docs/engenharia/migracao-beta.md`.

### 1.3 Identificadores

| Identificador | Formato e origem (código) | Escopo de unicidade | Persistido em |
| --- | --- | --- | --- |
| Id do Lead (`id` do registro; "id da loja" nas rotas) | De uma coluna `id` da planilha, validado por `[A-Za-z0-9_-]{1,64}` (`lotes._ler_csv`), ou a posição da linha (`"1"`, `"2"`, ...) quando não há coluna `id` | Só dentro do Lote: dois lotes podem ter o mesmo `id` | `resultado.json` do lote |
| Id de consulta avulsa | `C` + data e hora locais `AAAAMMDDHHMMSS` + 4 primeiros caracteres do id da tarefa (`Tarefas._consulta`) | Pela pasta `consultas/<id>/` | pasta e `resultado.json` da consulta |
| `lote_id` | `L` + data e hora UTC `AAAAMMDDHHMMSS` + 4 hexadecimais; validado por `L[0-9]{14}[0-9a-f]{4}` (`lotes._validar_historico`); a pasta é sempre `lotes/<lote_id>` | Global na `saida/` | `lotes/historico.json` |
| `rodada_id` | UUID gerado por `pipeline.nova_rodada`, uma vez por coleta, carimbado em `rodada` de cada registro. A coleta direta (`raio_x.coleta`) não o gera | Global, mas **não identifica um Lead**: todos os Leads de uma coleta o compartilham | `resultado.json`, `metricas_rodada.json` |
| `id` da oferta | Slug do nome (`portfolio._slug`), com sufixo numérico em colisão | Dentro do portfólio | `workspace/portfolio.json` |
| `id` da tarefa (`/api/tarefas/{id_}`) | 10 primeiros hexadecimais de um UUID (`Tarefas._nova`) | Só na memória do processo: a rota deixa de resolvê-lo quando o processo reinicia | A tarefa não é persistida. O `tarefa_id` do lote **é**: `Tarefas.processar_lote` o grava em `lotes/historico.json` (`HistoricoLotes.atualizar(lote_id, tarefa_id=...)`). Ele fica como metadado do lote e pode apontar para uma tarefa que já não existe |

Como a rota resolve o Lead (`web/app.py::_achar`): sem `lote_id`, procura primeiro `consultas/<id_>/` e, se não existir, o `id` no lote ativo (ou na raiz, sem histórico); com `lote_id`, só nesse lote. O identificador estável de um Lead é, portanto, o par `(origem, id)`, em que a origem é o `lote_id`, o id de consulta avulsa `C...` ou a raiz `saida/` (seção 3, "Idempotência"). Dentro de uma origem de lote o `id` é único: a planilha com `id` repetido é recusada (`ID duplicado`). Na raiz, `ler_planilha` não faz essa checagem.

## 2. Destino de cada dado, segundo a ADR 0010

Regras gerais, para todo o mapeamento:

- Toda entidade nova leva `workspace_id` no início de toda chave (ADR 0008). Hoje há um só Workspace, então o valor é constante.
- A migração não funde nada. A ADR 0010 não define regra de fusão (regras de identidade 1, 3 e 4): dois Leads com o mesmo domínio, ou com o mesmo nome, viram duas Companies que compartilham, no máximo, uma ResourceIdentity.
- O que a ADR 0010 não nomeia fica no **registro legado**: a cópia fiel do registro de `resultado.json`, guardada ao lado da entidade nova. As rotas legadas continuam respondendo a partir dele até a troca de fonte (passo 6) e depois dela, para os campos que ainda não têm entidade. Isto é proposta deste plano.

| Dado atual | Destino (ADR 0010) | Observação |
| --- | --- | --- |
| Lead (registro de `resultado.json` de lote, de consulta avulsa ou da raiz `saida/`) | Uma Company por Lead e por origem, com `company_id` opaco novo | O registro legado não tem CNPJ, unidade nem endereço: a migração não cria Establishment nem CNPJ. `guardrails_crawl.cnpjs_invalidos` são sinais do registro legado, não identidade |
| `url_limpa`, `coleta.evidencia.fonte`, `dominio` | ResourceIdentity do tipo `dominio` e SourceOccurrence | A leitura normaliza a fonte como domínio, com `normalizar_recurso("dominio", host)` (`src/raio_x/migracao_beta/leitura.py:422-434`), e a carga grava só o tipo `dominio` (`src/raio_x/migracao_beta/carga.py:280-294`). Os tipos `url_canonica` e `perfil_plataforma` (plataforma e handle) existem como possibilidade do modelo de domínio (`TIPOS_DE_RECURSO`, `src/raio_x/empresas.py:36`), mas a migração não os grava. O valor canônico é o domínio registrável (eTLD+1; `src/raio_x/empresas.py:178-209`, como na ADR 0010). O `dominio` legado do registro é o host em minúsculas sem `www.`, com o subdomínio mantido (`src/raio_x/pipeline.py:215-221`, `src/raio_x/web/dados.py:77-82`, `src/raio_x/migracao_beta/leitura.py:310-320`); ele não é a chave. A correspondência de IDs guarda o `dominio` legado intacto para a rota (`src/raio_x/migracao_beta/carga.py:255`) |
| Rodada (`rodada.rodada_id`, `iniciada_em`, `versao_codigo`) e as etapas do registro | InvestigationRun avulsa (a ADR 0010 diz que pode ser avulsa), uma por Lead e rodada. A chave é `(origem, id, rodada_id)`: `rodada_id` sozinho não serve, porque todos os Leads da mesma rodada o compartilham. Registro sem carimbo de rodada (raiz da coleta direta) gera a InvestigationRun com `rodada_id` nulo, e a chave é `(origem, id)` | O estado de execução fica separado do estado de qualificação (#34). A chave está em "Idempotência", seção 3 |
| Lote (`lotes/historico.json`) | **Sem entidade na ADR 0010.** Fica como agrupamento legado (`lote_id`, metadados, estado, `tarefa_id`, `ativo`), ligado às InvestigationRuns do lote. A raiz e a consulta avulsa não têm lote | A ADR diz que Lead e Lote continuam termos do produto e remete o mapeamento a este plano. A #34 manda manter o histórico de lotes |
| Consulta avulsa (`consultas/<id>/`) | Company e InvestigationRun avulsa, sem Lote | Mantém o id `C...` |
| Raiz (`saida/resultado.json`, com `md/<id>.md` ou `NNN.md` direto) | Como o Lead de lote: Company e InvestigationRun avulsa, sem Lote, com origem `raiz` | A API serve a raiz quando não há lote ativo (seção 5). Sem `rodada` no registro (coleta direta), a InvestigationRun nasce sem `rodada_id` (proposta deste plano) |
| `coleta.evidencia` e o markdown, nos dois layouts (`md/<id>.md` e `NNN.md` direto) | Snapshot, com SHA-256 do conteúdo, ligado à SourceOccurrence | O caminho vem de `coleta.evidencia.arquivo`, relativo à pasta do resultado, como a rota de markdown o lê; os dois layouts terminam no mesmo Snapshot. Registro sem arquivo markdown não gera Snapshot; o dry-run o conta e o registro legado o preserva |
| `coleta.evidencia.paginas` e os `md/pagina-*.txt` (páginas além da inicial, #586) | **Sem entidade nesta migração.** `fonte` e `arquivo` ficam no registro legado; o texto fica no arquivo | Não viram Snapshot, Evidence nem FieldObservation: trecho que só existe numa página extra é recusado, como qualquer trecho fora do markdown. O relatório e os identificadores são os do mesmo registro sem elas |
| `verificacao.dimensoes[].evidencias[]` (`trecho`, `tipo`) | Evidence: trecho literal de um Snapshot, com a URL de origem (`coleta.evidencia.fonte`) e a data (`coletado_em`) do registro | O tipo `Evidencia` do código guarda só `trecho` e `tipo`; a URL e a data vêm da coleta (ADR 0010, contexto). Evidence sem Snapshot não existe na proposta: entra no registro legado |
| Dimensões liberadas, `liberacao`, `pendencias`, `hil`, `status` | **Sem entidade na ADR 0010.** Ficam no registro legado | O Claim da #41 tem outros estados (observado, estimado, desconhecido, conflitante, restrito, desatualizado) e a migração não cria Claim: nenhuma dimensão liberada equivale a um desses estados |
| `contatos` (telefones e e-mails) | FieldObservation, com Snapshot, SourceOccurrence e ResourceIdentity de origem | Pela condição de atribuição (A) da ADR, decidida na pergunta 3 da #105, um contato sem CNPJ, endereço ou nome no trecho fica **sem alvo**. Ver pergunta 2 da seção 8 |
| `analise` (tipo de negócio, potencial, segmento, porte) e `fit` | **Sem entidade na ADR 0010.** Ficam no registro legado | A ADR remete o Fit versionado às issues #44 e #48 e cita a #46 para o ICP e a QualificationPolicy |
| `workspace/portfolio.json` | **Sem entidade nomeada na ADR 0010**, que só usa `oferta_id` como referência (Qualification, ListMembership, ExportMember) | Proposta: a oferta mantém o `id` atual como `oferta_id`, com `workspace_id`. Ver pergunta 3 da seção 8 |
| `workspace/config_ia.json` | Fica em arquivo, com o envelope | É configuração do Workspace, sem entidade na ADR |
| `metricas_rodada.json` | Fica em arquivo, ao lado do resultado: a migração não o lê nem o grava como RunEvent (`git grep -n "metricas_rodada\|RunEvent\|run_event" -- src/raio_x/migracao_beta` vazio), embora o tipo `RunEvent` já exista (`src/raio_x/execucao/modelo.py:146`) | A rota `/api/status` o lê da pasta do lote ativo |
| `entrada.csv` do lote | Fica em arquivo | É o registro do que o usuário enviou; nenhuma rota o lê |
| ListMembership, LeadList, ExportRun, ExportMember, ICP, QualificationPolicy, Qualification, GateResult, ProspectingRun, WorkItem, RunEvent, Alias, Establishment, catálogo | Sem dado atual para migrar | A `saida/` de hoje não tem nada equivalente. A exportação CSV de hoje (`exportar.py`) não grava `saida/`: gera o arquivo na resposta |

## 3. Passos de migração

Os passos são aditivos até a troca de fonte: nenhum deles altera ou apaga um arquivo que já existe em `saida/`. Cada passo é forward-only (ADR 0008): não há `down`, e o caminho de volta é o backup. Os nomes de comando são propostas para a #32.

Convenções, valendo para todos os passos:

- **Dry-run.** Todo passo que escreve tem um modo que só lê e imprime o relatório de contagens. O dry-run não escreve em `saida/` nem no armazenamento novo.
- **Contagens.** O relatório traz o que foi lido e o que seria criado, por tipo e por origem (seção 1.1). Os totais de referência vêm dos arquivos: número de lotes em `lotes/historico.json`; por lote, o número de registros de `resultado.json` (leitura com `ler_json_resultado`); número de pastas em `consultas/` e de registros de cada uma; **número de registros de `saida/resultado.json` (a raiz), mesmo quando há lote ativo**; número de ofertas em `workspace/portfolio.json`; número de registros com arquivo markdown presente e ausente, separados por layout (`md/<id>.md` e `NNN.md` direto); número de registros sem carimbo de `rodada`. O relatório nomeia o que não migra (por exemplo, registro sem markdown) e interrompe o passo, antes de qualquer escrita, quando encontra `(origem, id)` repetido (proposta: a raiz da coleta pelo pipeline pode repetir `id`, porque `ler_planilha` não checa).
- **Idempotência.** Rodar o passo duas vezes sobre a mesma `saida/` deixa o armazenamento igual (0 linhas alteradas na segunda). A chave é por Lead e tem dois níveis:
  - **Lead (Company):** `(origem, id)`, com `id` em texto. A origem é o `lote_id`, o id de consulta `C...` ou o literal `raiz`. Dois lotes podem ter o mesmo `id` sem colidir, porque a origem difere. A consulta avulsa tem um só registro, e o `id` dele é o próprio `C...`.
  - **InvestigationRun:** `(origem, id, rodada_id)`. Os Leads de uma mesma rodada compartilham o `rodada_id` e se distinguem pelo `id` (e pela origem). Sem carimbo de rodada (raiz da coleta direta), `rodada_id` é nulo e a chave é `(origem, id)`. Uma rodada nova do mesmo Lead cria outra InvestigationRun e não altera a anterior.

  É a mesma ideia do importador Postgres (`(lote_id, id_origem)` para a entrada e `(rodada_id, entrada)` para a execução), com a origem no lugar do `lote_id` para cobrir consulta e raiz.
- **Recusa antes do efeito.** Um arquivo de versão mais nova, um histórico ou um portfólio corrompido interrompe o passo antes de qualquer escrita, com a mensagem e a exceção de hoje (`VersaoEsquemaNaoSuportada`, `HistoricoCorrompido`, `PortfolioCorrompido`), e nada é alterado.
- **Rollback.** Descrito por passo e verificado como na seção 7.

| Passo | O que faz | Escreve | Rollback |
| --- | --- | --- | --- |
| 0. Backup e ensaio de restore | Fecha a aplicação; coleta os hashes de `saida/`; `sift backup saida/ <destino>` (o `B0`, seção 7); confere o manifesto e restaura numa pasta descartável | Só o arquivo de backup, fora de `saida/` | Nada a desfazer. Sem backup restaurável, os passos seguintes não começam |
| 1. Dry-run de leitura | Lê `saida/` em modo só leitura, nas quatro origens (lotes, consultas e a raiz nos dois layouts de markdown); imprime as contagens por origem, os registros que não migram e as recusas | Nada | Nada a desfazer |
| 2. Armazenamento vazio | Cria o armazenamento transacional e a tabela de correspondência de IDs, por migração numerada, imutável e com checksum (ADR 0008), com `workspace_id` em toda tabela | Só o armazenamento novo | Descartar o armazenamento novo. O legado não foi tocado |
| 3. Workspace e portfólio | Carrega as ofertas (id preservado como `oferta_id`) | Armazenamento novo | Descartar o que o passo carregou. O restore manual de `saida/` (seção 7, caminho A) também serve, mas não é necessário: o passo não tocou `saida/` |
| 4. Lotes, Leads, consultas e raiz | Carrega cada lote, cada consulta e a raiz `saida/resultado.json`, com o markdown nos dois layouts: Company, ResourceIdentity, SourceOccurrence, Snapshot, Evidence, FieldObservation, InvestigationRun, o registro legado e a correspondência de IDs | Armazenamento novo | Descartar o que o passo carregou. O restore manual (seção 7, caminho A) também serve, mas não é necessário: o passo não tocou `saida/` |
| 5. Paridade (sombra) | Compara o que o armazenamento novo responderia com o que as rotas legadas respondem hoje, rota a rota, sobre a mesma `saida/`; as contagens do passo 1 têm de bater com as do armazenamento, origem por origem, inclusive a raiz e cada layout de markdown. A raiz é conferida sem lote ativo (as rotas só a servem assim) e, com lote ativo, por contagem e por registro contra `ler_resultado(saida)` | Relatório | Nada a desfazer. Divergência impede o passo 6 |
| 6. Troca de fonte | A borda HTTP passa a ler do armazenamento novo, mantendo o contrato legado (inclusive a raiz sem lote ativo); os JSON ficam congelados, somente leitura | Armazenamento novo; marca de troca | Um só caminho, pelo que mudou (seção 7): só dados, restore manual de `B0` (caminho A); código trocado pela implantação, `scripts/reverter.sh`, que restaura o backup `BI` da implantação (caminho B). Nunca os dois em sequência |

Detalhes por passo:

- **Passo 0.** O backup é o definido em [`persistencia.md`](persistencia.md) e no [restore](runbooks/restore.md). A aplicação precisa estar fechada, porque o backup não é uma fotografia atômica do diretório. O passo produz **um** backup, o `B0`, com nome e caminho registrados, e coleta os hashes de `saida/` imediatamente antes de gerá-lo (seção 7).
- **Passo 1.** Vale a conferência de versão de hoje: arquivo de versão mais nova é recusado sem ser alterado. O dry-run lê `portfolio.json` direto (seção 1.1). Ele não lê `config_ia.json`: o arquivo fica em arquivo, sem entidade na ADR 0010 (seção 2), e não entra nas contagens nem na conferência de versão desta parte.
- **Passo 2.** O mecanismo de migração numerada é o da ADR 0008, hoje implementado para Postgres; para outro armazenamento, a ADR manda manter a política e reimplementar o mecanismo. O local do arquivo do banco é `saida/banco/` (pergunta 5 da seção 8). As tabelas deste passo na #104 estão na seção 3.1.
- **Passo 4.** Cada Lead tem uma linha na tabela de correspondência: `(origem, id_legado)`, com a origem sendo o `lote_id`, o id de consulta `C...` ou `raiz`, mais o `company_id` novo, o `dominio` legado, o caminho do markdown (`coleta.evidencia.arquivo`, em qualquer dos dois layouts) e o `id` como texto. Ela é permanente: é por ela que os IDs de hoje continuam resolvendo (seção 4). A rota sem `lote_id` resolve primeiro a consulta avulsa e, sem lote ativo, a origem `raiz`, como `_achar` faz hoje com a `saida/`. A raiz é carregada mesmo quando há lote ativo, para não perder dado que a API só mostra quando o lote deixar de estar ativo.
- **Passo 6.** Depois da troca, o código novo grava no armazenamento novo. O que o legado gravou depois do `B0` e antes da troca precisa já estar no armazenamento (por isso o passo 5 compara). O que for gravado depois da troca e antes de um rollback não volta com a restauração (seção 7).

### 3.1 O que a #104 implementa (passos 1 a 4)

A #104 é a parte 3 da #32. Implementa os passos 1 a 4 e a carga do passo 3 num módulo, `raio_x.migracao_beta`, com três funções: `dry_run(saida)`, `migrar(saida, backup=...)` e `reverter(saida, backup)`. A entrada de linha de comando não faz parte desta parte: `src/raio_x/cli.py` não foi alterado. Os passos 5 e 6 não estão implementados: as rotas continuam lendo os JSON de `saida/`, e o teste de rotas compara as respostas de antes e de depois da carga.

- **Dry-run (passo 1).** `dry_run` lê os JSON e o markdown, não cria arquivo nem pasta (nem o portfólio-semente, nem `banco/`) e devolve o relatório. O relatório traz as contagens previstas por tipo (`lotes`, `ofertas`, `leads`, `execucoes`, `registros_legado`, `recursos`, `ocorrencias`, `snapshots`, `evidencias`, `observacoes`), os Leads por origem e por lote, os markdown presentes e os ausentes por layout (`md/<id>.md` e `NNN.md` direto), os Leads sem `rodada`, as pastas de `lotes/` fora do histórico e o que não vira entidade, por motivo (por exemplo, `sem_snapshot_markdown_ausente`, `evidencia_tipo_invalido`, `contato_sem_snapshot`). A contagem de markdown é do arquivo no disco, vire ou não Snapshot: o arquivo regular dentro da pasta de origem (mesmo vazio) conta como presente, e o caminho que o registro informa mas que não existe, ou que aponta para fora da pasta, conta como ausente. O que não vira Snapshot tem o motivo contado à parte (`sem_ocorrencia_sem_fonte`, `sem_ocorrencia_dominio_invalido`, `sem_snapshot_sem_data_de_captura`, `sem_snapshot_markdown_vazio`, `sem_snapshot_markdown_ausente`, `sem_snapshot_markdown_fora_da_pasta`, `sem_snapshot_sem_markdown`). A consulta avulsa com mais de um registro conta os extras em `registro_extra_de_consulta`, porque a rota serve o primeiro.
- **Recusa antes do efeito.** Pasta inexistente, versão de esquema desconhecida, histórico ou portfólio corrompido, registro sem `id` ou que não é objeto e `(origem, id)` repetido interrompem o `dry_run` e o `migrar` com `MigracaoRecusada`, antes de qualquer escrita e antes do backup. A mensagem não traz caminho absoluto nem a versão declarada no arquivo. Backup sem o sufixo `.tar.gz`, já existente ou dentro de `saida/` é recusado do mesmo modo. Link simbólico ou arquivo especial em qualquer ponto de `saida/`, inclusive num diretório intermediário (a mesma política do backup), também interrompe o `dry_run` e o `migrar`, antes de ler qualquer JSON ou markdown; a mensagem traz só o caminho relativo. A pasta `saida/` informada é resolvida antes, então um link no caminho até ela não é recusado. A divergência de um item já migrado (registro, lote ou oferta que mudou na origem, ver Conferência) também é recusada antes do efeito: `migrar` a confere antes do backup, sem abrir o armazenamento, sem aplicar migração e sem alterar nada em `banco/`. Sem commits no `-wal`, a leitura é `mode=ro` com `immutable=1` (sem trava, sem criar `-wal` nem `-shm`). Com commits ainda no WAL (outra conexão aberta, ou um desligamento sem o checkpoint), a leitura é feita numa cópia temporária do `sift.sqlite3` e do `-wal`, fora de `saida/`, e vê esses commits; os originais só são lidos (hash e instante de modificação dos arquivos do banco não mudam). Um checkpoint do SQLite entre a cópia do arquivo e a do `-wal` produziria uma imagem que o SQLite aceita, mas desatualizada; por isso o tamanho, o instante de modificação e o inode do `sift.sqlite3` e do `-wal` são medidos antes e depois da cópia. Se algum mudou, a cópia é descartada e refeita uma vez; se mudar de novo, `migrar` recusa (`MigracaoRecusada`, banco em uso), sem backup e sem alterar nada. A comparação não pega uma escrita que deixe os três valores iguais (o instante de modificação tem a resolução do sistema de arquivos) nem uma escrita durante a leitura sem `-wal` com conteúdo; por isso a conferência dentro da transação de escrita continua, e é ela a definitiva. O identificador de lote do histórico também é validado antes de virar caminho: fora do formato `L<14 dígitos><4 hexadecimais minúsculos>` (o do `HistoricoLotes`), o `dry_run` e o `migrar` recusam antes de ler a pasta do lote, e a mensagem não repete o valor.
- **Armazenamento (passo 2).** A migração `0002_migracao_beta.sql` (forward-only, sem `down`; a `0001` não foi alterada) cria as tabelas abaixo. Todas têm `workspace_id` como primeira coluna de chave primária, única e estrangeira. Cada tabela vem de uma linha deste plano:

  | Tabela | Linha do plano de onde vem |
  | --- | --- |
  | `lote_legado` | Seção 2, linha "Lote": o agrupamento de `lotes/historico.json`, que a ADR 0010 não tem como entidade |
  | `oferta` | Seção 2, linha de `workspace/portfolio.json`, e proposta 3 da seção 8: o `id` do portfólio vira `oferta_id` |
  | `migracao_lead` | Passos 2 e 4: a tabela de correspondência `(origem, id_legado)` para `company_id`, com o domínio legado e o caminho do markdown |
  | `investigation_run` | Seção 2, linha "Rodada", e a chave de idempotência `(origem, id, rodada_id)` da seção 3; a migração `0003` (#145) a refaz com o estado de execução, mantendo estas linhas como `migrada` e `concluida` ([execuções duráveis](execucao.md)) |
  | `registro_legado` | Seção 2: a cópia fiel do registro de `resultado.json`, uma por `(origem, id, rodada_id)` |
  | `evidence` | Seção 2, linha de `verificacao.dimensoes[].evidencias[]`, e proposta 4 da seção 8: Evidence só com Snapshot |

  `migracao_lead`, `registro_legado` e `evidence` só se acrescentam: `UPDATE` e `DELETE` são recusados por gatilho do banco.
- **Carga (passos 3 e 4).** `migrar` grava, em `saida/banco/` e no Workspace `beta`: um lote por entrada do histórico (com o lote ativo marcado), uma oferta por oferta do portfólio e, para cada registro de origem, uma Company, uma linha de correspondência, uma InvestigationRun e o registro legado. Regras da #105:
  - **Sem fusão.** Cada registro de origem vira a sua Company, mesmo com domínio repetido. O nome da Company é o domínio legado (o da rota) ou, sem domínio, `origem/id`. Nenhuma Establishment e nenhum CNPJ são criados.
  - **SourceOccurrence e ResourceIdentity.** Só com `coleta.evidencia.fonte` válida. O recurso é o domínio registrável do host da fonte (`loja.example.com` e `www.example.com` dão `example.com`, salvo sufixo privado da lista pública): Leads de hosts do mesmo domínio registrável compartilham uma ResourceIdentity e continuam Companies separadas. Host com sufixo fora da lista pública não vira recurso e conta como `sem_ocorrencia_dominio_invalido`. A ocorrência tem a política de fonte `legado-beta` e a referência `origem/id`. Sem fonte, o registro fica só no registro legado.
  - **Snapshot.** Só com ocorrência, markdown legível dentro da pasta de origem, não vazio, e `coletado_em` com fuso. Guarda os bytes do markdown como estão.
  - **Evidence.** Só com Snapshot, tipo `observado` ou `estimado` e trecho literal encontrado no markdown pela mesma regra do G22 (`verificacao_evidencia`). Outro tipo, Evidence sem Snapshot ou trecho que não está no markdown ficam só no registro legado e entram na contagem do dry-run. Não há Claim nem EvidenceRef (#41).
  - **Contatos.** Viram FieldObservation, só com Snapshot, SourceOccurrence e ResourceIdentity de origem. Vêm de `contatos` do registro ou, se ele não tem, são extraídos do markdown. Contato de registro sem Snapshot fica só no registro legado e entra na contagem. O Lead de origem não é o alvo por padrão. O alvo é uma Company do Workspace quando as Evidence do mesmo Snapshot citam o Alias de exatamente uma Company: o nome normalizado do Alias (sem acento nem caixa) aparece como palavra inteira no trecho literal (ADR 0010, regra de identidade 3). Com nenhuma Company, ou com mais de uma (no mesmo trecho, em trechos diferentes, ou o mesmo Alias em duas Companies), o contato fica sem alvo, com os três vínculos de origem. Só Alias de Company é consultado, não o de Establishment. O alvo é decidido na primeira gravação: reexecutar a migração depois de cadastrar um Alias não altera nem duplica a observação já gravada (a atribuição posterior é outra FieldObservation, fora desta migração).
- **Idempotência.** Os ids gravados são determinísticos (derivados da origem, do `id` e do conteúdo) e toda gravação é "cria se não existe". Reexecutar sobre a mesma `saida/` cria 0 linhas. Se um registro, lote ou oferta já migrado mudou na origem, `migrar` recusa com `MigracaoRecusada` e não sobrescreve: o remédio é restaurar o backup de antes da migração. A cópia fiel não é reescrita. A oferta copiada com o par `criterio_3` e `criterio_7` (antes da #585) e lida hoje com a lista `criterios` é a mesma oferta: a comparação converte a cópia como a leitura da versão 1 do arquivo, sem regravá-la. A comparação é por rodada: `registro_legado` tem uma cópia por `(origem, id, rodada_id)` (o registro sem carimbo de rodada guarda `rodada_id` vazio, a mesma normalização do índice da InvestigationRun), então mudar o conteúdo de uma rodada já migrada é divergência, seja a última ou uma anterior. Uma rodada nova do mesmo Lead (outro `rodada_id` no registro) não é mudança: `migrar` cria outra InvestigationRun, a cópia fiel da rodada e as demais linhas dela (SourceOccurrence, Snapshot, Evidence, FieldObservation), mantém a Company, a correspondência, a InvestigationRun e a cópia anteriores, e repetir a última rodada cria 0 linhas.
- **Conferência.** Tudo o que decide o sucesso roda dentro da transação, antes da confirmação: `migrar` confere que criados mais existentes batem com o plano do dry-run (se não baterem, nada é confirmado) e lê as contagens do banco (`no_banco`), filtradas pela política de fonte `legado-beta`; a leitura vê as próprias linhas da transação, que são as que serão confirmadas. Se uma dessas leituras falha, a carga é desfeita. Depois da confirmação só resta fechar o armazenamento.
- **Rollback.** `migrar` gera o backup (`B0`, o `.tar.gz` informado) antes de abrir o banco. `reverter` chama `restaurar_backup(..., substituir=True)`, a função do `sift restaurar --substituir`: devolve `saida/` ao estado do backup, e o estado migrado fica em `saida.anterior-*`. A carga é uma transação só sobre os dois arquivos do banco (`ArmazenamentoSqlite.transacao_unica`): a trava de escrita fica com a carga até o fim, e outro leitor não vê linha nenhuma dela antes da confirmação. Se a carga para depois do backup e antes da confirmação, `migrar` levanta `MigracaoFalhou` com `carga_confirmada` falso e nenhuma linha dela fica no banco, nem conteúdo de Snapshot; a mensagem aponta o `reverter` e o caminho do backup, que segue sendo a recuperação da pasta inteira. Se algo falhar depois da confirmação (fechar o armazenamento), `MigracaoFalhou` traz `carga_confirmada` verdadeiro e uma mensagem que diz que as linhas ficaram gravadas, sem afirmar reversão; repetir `migrar` não duplica nada. Os dois arquivos SQLite confirmam em separado: o conteúdo dos Snapshots é confirmado primeiro e as referências por último; se a última confirmação falhar, o conteúdo que a carga criou é apagado e a transação das referências é desfeita. Uma queda do processo entre as duas confirmações pode deixar conteúdo de Snapshot que nenhuma referência aponta, e rodar `migrar` de novo não duplica nada. A migração não altera nenhum arquivo de `saida/` fora de `banco/` (que ela cria ou amplia): o teste compara a pasta, sem `banco/`, antes e depois do `migrar`, e a pasta inteira antes e depois do `reverter`.
- **Execuções ao mesmo tempo.** O módulo não cria arquivo de trava em `saida/`. O que serializa a carga é a trava de escrita do SQLite: a transação única abre `BEGIN IMMEDIATE` nos dois arquivos, e a conferência de divergência roda já com a trava. Duas `migrar` ao mesmo tempo fazem cada uma o seu backup; a que chega com o banco travado espera o `busy_timeout` (5 s) e termina em `MigracaoFalhou` (causa `BancoOcupado`), sem linha nova e com o backup dela guardado; a que entra depois de a outra confirmar encontra as linhas e as conta como existentes. Limite conhecido: `reverter` não é coordenada com uma `migrar` em andamento (o módulo não tem trava para isso); não rode as duas ao mesmo tempo.
- **Testes da seção 6 criados nesta parte** (`tests/persistencia_sqlite/test_migracao_beta.py`, `test_migracao_beta_correcoes.py` e `test_sqlite_transacao_unica.py`, sobre a `saida/` sintética de `saida_sintetica.py`): passo 1, o dry-run deixa a pasta byte a byte igual e não cria o portfólio numa `saida/` vazia, e as contagens por origem, por layout e por motivo e a recusa de `(origem, id)` repetido; passo 3 e passo 4, as respostas de `/api/portfolio`, `/api/produtos`, `/api/lotes`, `/api/fila`, `/api/fit`, `/api/fila/exportar.csv`, `/api/lojas/{id_}` e `/api/lojas/{id_}/markdown` são iguais antes e depois da carga, numa `saida/` com lote, consulta e raiz e noutra sem histórico de lotes (a raiz, com `NNN.md` direto); segunda carga com 0 linhas novas; mesmo `id` em origens diferentes sem colisão; domínio compartilhado sem fusão (a `saida/` sintética fixa a lista de sufixos dos testes, com `example.com` como sufixo privado, para que cada loja seja um domínio registrável próprio). Os testes de `test_migracao_beta_correcoes.py` cobrem a falha no meio da carga sem linha visível (e a falha na última confirmação), a rodada nova do mesmo Lead, com a cópia fiel de cada rodada, a repetição da última e a recusa de mudar uma rodada já migrada (a última ou uma anterior), o alvo do contato com zero, uma e mais de uma Company, o inventário de markdown por layout, a recusa de link simbólico antes de qualquer leitura, a recusa por divergência sem backup nem alteração do banco, inclusive com os commits da carga ainda no WAL e com um checkpoint entre a cópia do banco e a do `-wal` (a cópia é refeita, e recusada como banco em uso se mudar de novo), o `dry_run` e o `migrar` que ignoram `config_ia.json`, a segunda execução com o banco travado, a falha na leitura das contagens (carga desfeita) e a falha depois da confirmação (carga gravada, mensagem verdadeira) e o identificador de lote fora do formato. A paridade (passo 5) e a troca de fonte (passo 6) não têm teste nesta parte, porque não foram implementadas.

## 4. Contratos de compatibilidade

Regra do repositório, de [contratos.md](contratos.md#regra-para-rotas-legadas): mudança de armazenamento não altera o contrato que o cliente atual recebe; prefira campos opcionais e rotas novas; se um contrato incompatível for necessário, haverá rota versionada ou adaptador, nunca substituição silenciosa. Os três contratos abaixo seguem essa regra, e a tabela da seção 5 aplica o primeiro a cada rota.

### 4.1 Rotas legadas

- **Mantém:** as 22 operações do OpenAPI vigente: método, caminho, parâmetros e defaults, códigos de status, tipos de mídia, campos de resposta e seus significados, mensagens de erro do snapshot `tests/snapshots/erros-http.json` e `Content-Disposition` da exportação.
- **Pode acrescentar:** campo opcional na resposta e rota nova. Nenhum passo deste plano precisa do rótulo `breaking-aprovado`.
- **Depreca:** nenhuma rota no Beta (proposta). Quando existir rota nova equivalente (por exemplo, com os termos do glossário no lugar de "loja"), a antiga recebe a marca `deprecated` no OpenAPI e segue servida.
- **Até quando:** nenhuma rota legada é removida até o fim do marco M6 (Release do Beta e piloto). A remoção, depois disso, exige issue própria com a deprecação anunciada.

### 4.2 Identificadores

- **Mantém:** o `id` do Lead como texto, o par `(origem, id)` (`(lote_id, id)` nos lotes, `("raiz", id)` na raiz), o formato `L...` do `lote_id`, o formato `C...` do id de consulta, o `id` da oferta e a regra de resolução da rota (consulta avulsa antes do lote ativo). O `lote_id` e o `id` continuam nas pastas e nos nomes de arquivo que a rota de markdown e o `metricas_rodada.json` leem, até o passo 6.
- **Acrescenta:** `company_id` e os demais ids novos são opacos e vivem na tabela de correspondência; a API legada não os expõe.
- **Depreca:** nada no Beta. O `id` que depende de posição da linha (planilha sem coluna `id`) segue como é.
- **Até quando:** os IDs de hoje resolvem para sempre no armazenamento novo: a correspondência de IDs é permanente. A decisão de aposentar um deles é pós-Beta e pede issue própria.

### 4.3 Envelope `versao_esquema`

- **Mantém:** `resultado.json` e `config_ia.json` no envelope de versão 2; `portfolio.json` (versão 2 desde a #585) e `lotes/historico.json` (versão 1) com `versao_esquema` no próprio objeto; a leitura do formato legado sem envelope e do `portfolio.json` na versão 1; a recusa de versão mais nova sem sobrescrever; o nome legado `versao_schema` aceito no portfólio.
- **Regra para quem gravar JSON:** só pelos helpers de `raio_x.arquivos` (`gravar_json_versionado`, `gravar_json_resultado`, `gravar_json_atomico`), com teste de engenharia que reprova escrita direta de JSON (`tests/engenharia/test_ef_15_persistencia.py`).
- **Depreca:** a leitura do formato sem envelope e do nome `versao_schema` ficam como estão no Beta (proposta); `sift db importar` depende delas. Qualquer versão nova de envelope exige mudar o leitor (ADR 0008, consequência) e uma linha nesta seção.
- **Até quando:** sem prazo de remoção dentro do Beta.

### 4.4 Deprecações propostas

Para os formatos antigos (JSON e Lotes), o limite "Fim do M6" é decisão do mantenedor (#105, pergunta 4; ADR 0010, decisão 4); o resto da tabela segue como proposta deste plano. A deprecação só vale quando está nesta lista. Marcos são os milestones do repositório: M1 (Fundação operacional e discovery, #32), M2 (Execução, coleta e orquestração, #34), M4 (ICP, gates, ranking e listas, #48 e #49) e M6 (Release do Beta e piloto).

| O que | O que muda | A partir de | Mantido até | Remoção |
| --- | --- | --- | --- | --- |
| `resultado.json` dos lotes e das consultas, `lotes/historico.json`, `workspace/portfolio.json` como **fonte da verdade** | Deixam de ser a fonte depois do passo 6; ficam congelados, somente leitura, como cópia legada | M1 (passo 6 da #32) | Fim do M6 | Nenhuma no Beta; limpeza em issue própria depois do M6 |
| `md/*.md` como leitura da rota de markdown | A rota passa a ler o Snapshot, com o mesmo corte de 300.000 caracteres e o mesmo `404` sem conteúdo | M1 (passo 6) | Fim do M6, como cópia | Idem |
| Tarefas só em memória (`/api/tarefas*`) | Se a #34 persistir as execuções, as rotas continuam com o mesmo contrato | M2 (#34) | Fim do M6 | Nenhuma no Beta |
| Rotas e campos com o termo "loja" | Rota nova com o termo do glossário, se houver; a antiga marcada `deprecated` | Quando a rota nova existir | Fim do M6 | Nenhuma no Beta |
| Importador Postgres (`sift db importar`) | Sem mudança neste plano | — | ADR 0003 (adiada) | Sem decisão |

## 5. Rota por rota: destino, compatibilidade e teste

A coluna "Destino" diz de onde a rota passa a ler e para onde ela passa a gravar depois do passo 6. A coluna "Teste" lista o teste que já existe e cobre o comportamento legado da rota. "Lote ativo ou raiz" quer dizer: o lote ativo e, sem lote ativo, a origem `raiz` (seção 1.1), como `_resolver_lote` decide hoje. Os casos de erro HTTP das rotas estão no snapshot `tests/snapshots/erros-http.json`, comparado por `tests/test_erros_snapshot.py::test_snapshot_de_erros_http`.

Dois testes valem para todas as linhas, em todo passo:

- **OpenAPI:** `tests/engenharia/test_ef_13_contratos.py::test_snapshot_confere_e_detecta_rota_nao_registrada` e, por comando, `.venv/bin/python scripts/gerar-openapi.py --check`; no PR, o check `Compatibilidade OpenAPI` do workflow [`contrato-api.yml`](../../.github/workflows/contrato-api.yml), que compara com `origin/main` por `oasdiff`.
- **Snapshot de resposta de erro:** `tests/test_erros_snapshot.py::test_snapshot_de_erros_http`.

Não existe hoje um snapshot das **respostas de sucesso** das rotas. Cada passo que muda de onde a rota lê precisa de um (seção 6); onde a tabela diz "snapshot de sucesso a criar", é esse teste.

| Rota | Lê / grava hoje | Destino depois da troca | Compatibilidade | Teste legado existente |
| --- | --- | --- | --- | --- |
| `GET /api/status` | Pasta do lote ativo (ou a raiz), `config_ia.json`, `metricas_rodada.json` | Lote ativo ou raiz, e Lead, pelo armazenamento novo; configuração e métricas seguem em arquivo | Mesmos campos, `tem_dados` verdadeiro também para a raiz; `metricas_rodada` continua opcional | `tests/test_web_config_ia.py::test_status_e_detalhe_expoem_disponibilidade_sem_segredos`, `tests/test_web_lotes.py::test_planilha_de_exemplo_cria_lote_ativo_e_alimenta_fila` (lote), `tests/test_web_lotes.py::test_sem_historico_api_le_resultado_da_raiz` (raiz) |
| `GET /api/config/ia` | `workspace/config_ia.json` | Segue em arquivo | Inalterada | `tests/test_web_config_ia.py::test_status_e_detalhe_expoem_disponibilidade_sem_segredos` |
| `PUT /api/config/ia` | `workspace/config_ia.json` | Segue em arquivo | Inalterada; chaves de `dados` fechadas | `tests/test_web_config_ia.py::test_put_persiste_modelos_por_provedor_e_preserva_ao_alternar` |
| `GET /api/fila` | `resultado.json` do lote (ou da raiz) | Registros e Companies do lote ativo ou da raiz pelo armazenamento novo, na mesma ordem e com o mesmo `resumo` | Mesmos campos, `criterio_fila` e `posicao` | `tests/test_web.py::test_fila_ordena_liberadas_e_marca_duplicata` (raiz com `md/`), `tests/test_web_lotes.py::test_sem_historico_api_le_resultado_da_raiz` (raiz sem histórico de lotes), `tests/test_versao_esquema.py::test_http_fila_le_resultado_legado_e_envelopado` (raiz, formato legado e envelope) |
| `GET /api/fila/exportar.csv` | `resultado.json` do lote (ou da raiz) | Idem `/api/fila` | Mesmas colunas (`exportar.COLUNAS`), nome do arquivo e sanitização de célula | `tests/test_web_exportar.py::test_exporta_lote_ativo_ou_lote_especifico_sem_trocar_o_ativo` (lote), `tests/test_web_exportar.py::test_exporta_fila_da_raiz_com_formato_de_download` (raiz) |
| `GET /api/fit` | `resultado.json` (lote ativo ou raiz) e portfólio ativo | Idem; o fit segue no registro legado | Mesma matriz `produtos` × `linhas` | `tests/test_web.py::test_fit_e_api_produtos_expoem_portfolio_padrao_com_categoria`, `tests/test_web_lotes.py::test_sem_historico_api_le_resultado_da_raiz` (linhas da raiz) |
| `GET /api/lojas/{id_}` | `consultas/<id_>/` e depois o `id` no lote ativo (ou na raiz) | Tabela de correspondência de IDs `(origem, id)`, mesma ordem de resolução: consulta avulsa, depois lote ativo ou raiz | `id`, `posicao` e todos os campos de `montar_loja` | `tests/test_web.py::test_loja_expoe_contatos_do_registro_e_do_markdown`, `tests/test_web_lotes.py::test_leituras_por_lote_nao_trocam_o_ativo_nem_usam_consulta_avulsa`, `tests/test_web_lotes.py::test_sem_historico_api_le_resultado_da_raiz` (raiz) |
| `GET /api/lojas/{id_}/markdown` | Arquivo do markdown (`md/<id>.md` ou `NNN.md` direto, pelo `coleta.evidencia.arquivo`), cortado em 300.000 caracteres | Snapshot do Lead, qualquer que fosse o layout | `text/plain`, mesmo corte, `404` sem conteúdo | `tests/test_web.py::test_fila_ordena_liberadas_e_marca_duplicata` e `tests/test_web_lotes.py::test_sem_historico_api_le_resultado_da_raiz` (raiz com `md/`), `tests/test_web_lotes.py::test_leituras_por_lote_nao_trocam_o_ativo_nem_usam_consulta_avulsa` (lote). Layout `NNN.md` direto pela rota: nenhum teste hoje, a criar |
| `GET /api/lotes` | `lotes/historico.json` | Agrupamento legado de lotes no armazenamento novo | `ativo` e `lotes`, ordem por `criado_em` decrescente | `tests/test_web_lotes.py::test_historico_persiste_dois_lotes_sem_sobrescrever_o_primeiro` |
| `POST /api/lotes/{lote_id}/ativar` | `lotes/historico.json` | Idem; grava o lote ativo no armazenamento novo | `409` se o lote não está concluído, `404` se não existe | `tests/test_web_lotes.py::test_ativar_lote_concluido_troca_a_fila_e_id_desconhecido_retorna_404` |
| `GET /api/portfolio` | `workspace/portfolio.json` | Ofertas pelo armazenamento novo | Mesmos campos; `incluir_arquivadas` | `tests/test_web.py::test_portfolio_lista_ofertas_completas_do_seed` |
| `POST /api/portfolio` | `workspace/portfolio.json` | Idem; grava a oferta nova | `201`, `id` por slug com sufixo em colisão | `tests/test_web.py::test_portfolio_cria_oferta_e_persiste_entre_apps` |
| `POST /api/portfolio/importar-csv` | `workspace/portfolio.json` | Idem; mescla pelo nome normalizado, tudo ou nada | Corpo `text/csv`; erros por linha | `tests/test_web.py::test_portfolio_importa_csv_cru_reconciliando_ofertas` |
| `PUT /api/portfolio/{id}` | `workspace/portfolio.json` | Idem; o `id` não muda | Edição parcial, reativação | `tests/test_web.py::test_portfolio_atualiza_parcialmente_e_preserva_id` |
| `DELETE /api/portfolio/{id}` | `workspace/portfolio.json` | Idem; arquiva sem excluir | O registro continua listável com `incluir_arquivadas` | `tests/test_web.py::test_portfolio_arquiva_sem_excluir_e_permite_reativar` |
| `GET /api/produtos` | `workspace/portfolio.json` | Ofertas ativas pelo armazenamento novo | Mesmos campos | `tests/test_web.py::test_fit_e_api_produtos_expoem_portfolio_padrao_com_categoria` |
| `GET /api/tarefas` | Memória do processo | Segue assim até a #34 | Inalterada | **Listagem vazia:** `tests/test_web_lotes.py::test_previa_utf8_sem_criar_tarefa_ou_lote` e `tests/test_web_lotes.py::test_multipart_invalido_retorna_422_sem_criar_lote` chamam a rota e afirmam `[]`. **Listagem populada:** nenhum teste a chama hoje; o snapshot de sucesso a criar no passo 6 a cobre |
| `GET /api/tarefas/{id_}` | Memória do processo | Segue assim até a #34 | `404` com a mesma mensagem | `tests/test_web.py::test_consulta_ao_vivo_grava_em_consultas_sem_tocar_a_fila` (o helper `_esperar` consulta o detalhe até a tarefa terminar); `404`: `tests/test_erros_snapshot.py::test_snapshot_de_erros_http` (caso `tarefa-ausente`) |
| `POST /api/tarefas/consulta` | Memória e `consultas/<id>/` | Grava a consulta como Company e InvestigationRun avulsa; mantém o id `C...` e `resultado_id` | `202`, os mesmos campos da tarefa | `tests/test_web.py::test_consulta_ao_vivo_grava_em_consultas_sem_tocar_a_fila` (faz o `POST` e lê `GET /api/lojas/{resultado_id}`) |
| `POST /api/tarefas/lote` | Memória, `lotes/` e histórico | Grava o lote no armazenamento novo; mantém a pasta do lote enquanto o legado vive | `202`; `409` se já há lote em andamento | `tests/test_web_lotes.py::test_planilha_de_exemplo_cria_lote_ativo_e_alimenta_fila` |
| `POST /api/tarefas/lote/previa` | Nada (só valida) | Sem mudança | Sem efeito colateral | `tests/test_web_lotes.py::test_previa_utf8_sem_criar_tarefa_ou_lote` |
| `POST /api/tarefas/lote/upload` | Memória, `lotes/` e histórico | Idem `/api/tarefas/lote` | `202`; `entrada.csv` com os bytes originais | `tests/test_web_lotes.py::test_upload_latin1_usa_coluna_escolhida_e_preserva_bytes`, `tests/test_baseline_sintetica.py::test_smoke_web_csv_url_portfolio_e_config_ia` |

### 5.1 Testes legados por arquivo e por variante

A tabela acima é por rota. Esta é por arquivo e por variante de `saida/`, para a carga (passo 4) e a paridade (passo 5). "A criar" quer dizer que nenhum teste existente afirma a variante; o teste entra na issue que implementar o passo.

| Arquivo ou variante | Teste existente | Lacuna |
| --- | --- | --- |
| Raiz com `md/<id>.md` e `rodada`, sem histórico de lotes | `tests/test_web_lotes.py::test_sem_historico_api_le_resultado_da_raiz` (fila, detalhe, markdown, fit, `tem_dados`), `tests/test_web.py::test_fila_ordena_liberadas_e_marca_duplicata` | Nenhuma para a leitura. Falta a carga: a criar |
| Raiz no formato legado (lista) e no envelope v2 | `tests/test_versao_esquema.py::test_http_fila_le_resultado_legado_e_envelopado` | Só a fila: a criar para o detalhe e o markdown |
| Raiz da coleta direta (`NNN.md` direto, `id` inteiro, sem `rodada`) | Gravação e releitura: `tests/test_coleta_envelope_versao.py::test_issue_28_coleta_direta_grava_envelope_v2_e_volta_pela_leitura` | Nenhum teste serve esse layout pela API: a criar, com a carga e a paridade |
| `resultado.json` de lote | `tests/test_web_lotes.py::test_planilha_de_exemplo_cria_lote_ativo_e_alimenta_fila` | — |
| `resultado.json` de consulta avulsa | `tests/test_web.py::test_consulta_ao_vivo_grava_em_consultas_sem_tocar_a_fila` | — |
| Markdown em `md/<id>.md` | Gravação: `tests/test_pipeline.py::test_coletar_csv_grava_markdown_em_md_e_referencia_no_resultado` | Leitura: coberta pelos testes da raiz e do lote acima |
| Markdown `NNN.md` direto | Gravação: o teste da coleta direta acima | Leitura pela rota de markdown: a criar |
| `metricas_rodada.json` | `tests/test_pipeline_observabilidade.py::test_status_expoe_as_metricas_da_ultima_rodada` (pasta raiz da `saida/` do teste) | Métricas da pasta do lote ativo pela rota: a criar |
| `workspace/portfolio.json` | `tests/test_web.py::test_portfolio_cria_oferta_e_persiste_entre_apps`; nome legado `versao_schema`: `tests/test_versao_esquema.py::test_portfolio_legado_com_versao_schema_e_lido_e_regravado`; leitura da versão 1: `tests/test_portfolio_criterios.py::test_versao_1_abre_sem_mudar_um_byte_e_a_proxima_gravacao_sai_na_2` | — |
| `workspace/config_ia.json` | `tests/test_web_config_ia.py::test_put_persiste_modelos_por_provedor_e_preserva_ao_alternar` | — |
| `lotes/historico.json` | `tests/test_lotes.py::test_registra_lote_e_reabre_historico`, `tests/test_web_lotes.py::test_historico_persiste_dois_lotes_sem_sobrescrever_o_primeiro` | — |
| `tarefa_id` do lote, persistido em `lotes/historico.json` | `tests/test_web_lotes.py::test_planilha_de_exemplo_cria_lote_ativo_e_alimenta_fila` (`lote["tarefa_id"] == tarefa["id"]`), `tests/test_lotes.py::test_ciclo_de_vida_e_troca_do_lote_ativo` | — |
| `lotes/<lote_id>/entrada.csv` | `tests/test_web_lotes.py::test_upload_latin1_usa_coluna_escolhida_e_preserva_bytes` (bytes iguais) | — |
| `id` repetido na planilha de um lote | `tests/test_web_lotes.py::test_multipart_invalido_retorna_422_sem_criar_lote` (variante `id`) | Na raiz, `ler_planilha` não recusa: a criar o relatório do dry-run |

O contrato textual das rotas (corpo, parâmetros e erros) é o do próprio `docs/api/openapi.json`; o código em `src/raio_x/web/app.py` é a referência de comportamento onde o OpenAPI não descreve o corpo (várias respostas são dicionários sem modelo, como diz [contratos.md](contratos.md)).

## 6. Teste de contrato exigido por passo

Cada passo só fecha com os dois testes de contrato abaixo verdes no PR dele: o OpenAPI sem mudança e o snapshot de resposta igual. Testes marcados **a criar** não existem hoje e são criados na issue que implementar o passo; este PR não cria teste.

| Passo | OpenAPI | Snapshot de resposta | Outro teste exigido |
| --- | --- | --- | --- |
| 0. Backup | Não se aplica | Não se aplica | Existe: `tests/test_persistencia_backup.py::test_backup_apagar_restaurar_preserva_leituras_e_hashes` |
| 1. Dry-run | `scripts/gerar-openapi.py --check` e `oasdiff` sem diferença | Sem efeito, mas `test_snapshot_de_erros_http` segue verde | A criar: o dry-run deixa a `saida/` byte a byte igual (hash antes e depois) e não cria `workspace/portfolio.json` numa `saida/` vazia. A criar: as contagens por origem, com a raiz de cada layout de markdown e o registro sem `rodada`, e a recusa de `(origem, id)` repetido |
| 2. Armazenamento vazio | Idem | Idem | Existe: `tests/engenharia/test_ef_15_persistencia.py` (`workspace_id` em tabela nova); a criar: o equivalente de `tests/test_db_migracoes_checksum.py` para o armazenamento escolhido |
| 3. Portfólio | Idem | A criar: snapshot de sucesso de `GET /api/portfolio` e `GET /api/produtos` iguais antes e depois | Idempotência: segunda carga altera 0 linhas (a criar) |
| 4. Lotes, Leads, consultas, raiz | Idem | A criar: snapshot de sucesso de `GET /api/lotes`, `GET /api/fila`, `GET /api/lojas/{id_}`, `GET /api/lojas/{id_}/markdown` e `GET /api/fila/exportar.csv` sobre uma `saida/` sintética, igual antes e depois. Duas `saida/` sintéticas: uma **sem histórico de lotes**, só com a raiz (a mesma do teste `test_sem_historico_api_le_resultado_da_raiz`), e outra com lote, consulta e raiz ao mesmo tempo | A criar, todos na issue do passo 4: (a) **raiz sem histórico de lotes**: a carga leva a raiz às mesmas respostas, e o teste nomeado da troca roda sobre ela; (b) a raiz nos dois layouts de markdown, `md/<id>.md` e `NNN.md` direto, e a raiz da coleta direta sem `rodada` (InvestigationRun com `rodada_id` nulo); (c) **dois Leads da mesma rodada** (a fixture `preparar_saida` de `tests/test_web.py` já gera três registros de uma rodada, dois com a mesma URL): dois `company_id` e duas InvestigationRuns, com a chave `(origem, id, rodada_id)`; (d) **segunda carga sem alteração**: 0 linhas alteradas sobre a mesma `saida/`; (e) o mesmo `id` em dois lotes, ou no lote e na raiz, não colide; homônimos e domínio compartilhado não se fundem (fixtures sintéticas, critério da #32); registro sem markdown contado |
| 5. Paridade | Idem | O mesmo snapshot de sucesso rodado contra as duas fontes, inclusive sobre a `saida/` sem histórico de lotes | A criar: contagens do armazenamento iguais às do dry-run, origem por origem (lote, consulta, raiz e cada layout de markdown) |
| 6. Troca de fonte | Idem, sem o rótulo `breaking-aprovado` | O snapshot de sucesso de **todas** as rotas da seção 5, sobre a `saida/` sem histórico de lotes (raiz) e sobre a com lote ativo, e a listagem populada de `GET /api/tarefas` (seção 5), mais `test_snapshot_de_erros_http` | Existentes que cobrem o legado: `tests/test_web.py`, `tests/test_web_lotes.py`, `tests/test_web_exportar.py`, `tests/test_web_config_ia.py`, `tests/test_versao_esquema.py`; para o rollback: `tests/engenharia/test_ef_17_release_rollback.py::test_implanta_n_depois_n_mais_1_e_reverter_volta_versao_e_dados` |

Antes da troca de fonte (passo 6), os testes de contrato rodam sobre uma `saida/` sintética. Nenhum dado real, de cliente ou de pessoa entra em fixture (regra de `tests/fixtures/sinteticas/README.md`).

## 7. Rollback verificável

O retorno é sempre o backup de `saida/`, como na ADR 0008: não existe migração `down`. Só são usados os comandos de [`persistencia.md`](persistencia.md) e do [restore](runbooks/restore.md) e [rollback](runbooks/rollback.md).

Há dois backups e dois caminhos de volta. Eles não se combinam:

| Nome | O que é | Quem o faz | Como se identifica |
| --- | --- | --- | --- |
| `B0` | Backup do passo 0 | `sift backup`, à mão | O caminho do arquivo e o `criado_em` do `MANIFESTO.json` dentro dele, registrados no relatório do passo 0 |
| `BI` | Backup da implantação do código do passo 6 | `scripts/implantar.sh`, antes de trocar o link `atual` | O caminho em `<raiz>/estado/backup` (`<raiz>/backups/antes-<tag>-<UTC>.tar.gz`), que `scripts/reverter.sh --verificar` imprime |

- **Caminho A, restore manual de `B0`:** volta os dados de `saida/`, sem mexer no código. Serve nos passos 2 a 5, que não trocam o código, e depois do passo 6 quando não há `BI` (o código não foi trocado por `scripts/implantar.sh`).
- **Caminho B, rollback de implantação:** só `scripts/reverter.sh`. Ele restaura o backup **registrado pela implantação (`BI`)** com `sift restaurar <BI> <saida> --substituir` e só então volta o link `atual` ([rollback](runbooks/rollback.md)). Quando o código foi trocado, este é o único caminho: o script já restaura os dados.
- **Nunca os dois em sequência.** Restaurar `B0` e depois rodar `reverter.sh` (ou o contrário) faria o segundo restore repor o estado de outro backup sobre o primeiro, e o estado final deixaria de ser o que se validou. O estado que cada caminho devolve é o do seu backup: `B0` para o A, `BI` para o B. Eles só coincidem se nada foi gravado em `saida/` entre os dois. O `BI` só existe depois da implantação; quando existir, restaure o `BI` num destino vazio, como no item 2, e rode o bloco do manifesto do item 5 (só no Linux, como a implantação) com `BACKUP` igual ao `B0` e `SAIDA` igual a essa pasta. O que o bloco acusar é a diferença entre `B0` e `BI` e, se a restauração do `BI` tiver descartado página de site vencida, também esse descarte: registre o que aparecer antes de escolher o caminho.

1. **Passo 0: hashes e `B0`.** Feche a aplicação, colete os hashes de `saida/` e só então faça o backup. Guarde os dois fora de `saida/`. O `find` usa o mesmo critério do backup (todo arquivo regular, menos os temporários de escrita atômica; detalhe no item 5), para que `b0.sha` e o manifesto de `B0` tenham os mesmos arquivos. Só os dois bancos e os auxiliares deles (`sift.sqlite3` e `snapshots.sqlite3`, com `-wal`, `-shm` e `-journal`) ficam de fora de `b0.sha`: o backup grava uma cópia online deles, que não tem os mesmos bytes do arquivo aberto, e a conferência do banco é a do `sift restaurar`. Qualquer outro arquivo de `saida/banco/` é arquivo comum, entra no backup e em `b0.sha` e volta à comparação. O bloco para no primeiro erro: se a coleta dos hashes falhar, não deixa `b0.sha` e não faz o backup.

   ```bash
   (
     set -euo pipefail
     mkdir -p ~/backups-sift
     (cd saida && find . -regextype posix-extended -type f ! -regex '\./banco/(sift|snapshots)\.sqlite3(-wal|-shm|-journal)?' ! -regex '.*/\.[^/]+\.[0-9a-f]{32}\.tmp' -print0 | LC_ALL=C sort -z | xargs -r0 sha256sum -z) > ~/backups-sift/b0.sha.parcial
     mv ~/backups-sift/b0.sha.parcial ~/backups-sift/b0.sha
     sift backup saida/ ~/backups-sift/b0.tar.gz
   )
   ```

2. **Ensaio de restore** (parte do passo 0), num destino inexistente ou vazio, que o comando aceita sem `--substituir`. Confira o resultado como no item 5:

   ```bash
   sift restaurar ~/backups-sift/b0.tar.gz /tmp/ensaio-saida
   ```

3. **Caminho A, voltar os dados:** feche a aplicação e restaure `B0` sobre a `saida/` atual. A pasta atual é preservada como `saida.anterior-<UTC>-<id>`; nada é apagado.

   ```bash
   sift restaurar ~/backups-sift/b0.tar.gz saida/ --substituir
   ```

4. **Caminho B, voltar o código** (depois da troca de fonte com implantação): `scripts/reverter.sh --verificar` diz, sem mudar nada, se a reversão é possível e qual é o `BI`; `scripts/reverter.sh` restaura o `BI` e volta o link `atual` para a versão anterior. Não rode o item 3.

5. **Conferência de que o dado voltou.** O resultado esperado é `Restaurado em:`, e ele basta: o `sift restaurar` só mostra essa linha depois de conferir cada arquivo com o manifesto ([restore](runbooks/restore.md#restaurar-saida)). No caminho B, a linha aparece na saída do `scripts/reverter.sh`, que termina em `Revertido:`. Para conferir de novo há dois meios, os dois opcionais e só no Linux: o manifesto dentro do backup, só para cópia sem página de site vencida, ou os hashes coletados antes dele (`b0.sha`, só para o `B0`). A referência é o **backup escolhido** (`B0` no caminho A, `BI` no B). Nunca `saida.anterior-*`: ela guarda o que foi gravado depois do backup e diverge de uma restauração correta.

   O conjunto comparado é o do backup, não um filtro próprio. O `sift backup` grava no manifesto todo arquivo regular de `saida/`, inclusive os ocultos e os arquivos comuns terminados em `.tmp`, e deixa de fora só os temporários de escrita atômica, de nome `.<nome>.<32 hex>.tmp` (`_TEMPORARIO_ATOMICO` e `_inventariar`, em `src/raio_x/db/__init__.py`). Os dois bancos de `saida/banco/` entram no manifesto como cópias online, sem o `-wal`, o `-shm` nem o `-journal`; ao restaurar uma cópia sem página de site vencida, os arquivos de `saida/banco/` são exatamente essas cópias, então o bloco abaixo, rodado antes de abrir o app, também os confere. Com página vencida, a restauração a descarta depois de conferir o manifesto, e `snapshots.sqlite3` deixa de ter os mesmos bytes. Um filtro `! -name '*.tmp'` diverge nos dois sentidos: acusa como ausente um arquivo comum `.tmp` que voltou intacto e o omite dos dois lados da alternativa, que então não vê bytes alterados nele.

   Pelo manifesto (`B0` ou `BI`; opcional, só no Linux e só para cópia sem página de site vencida): os hashes esperados saem do manifesto, e os restaurados são calculados sobre os mesmos caminhos. O bloco sai com 1 e **não imprime `igual`** quando qualquer etapa falha: backup ausente ou ilegível, manifesto inválido, pasta restaurada ausente, arquivo do manifesto ausente ou com bytes diferentes, ou número de arquivos da pasta diferente do número do manifesto. Só imprime `igual` depois de ler o manifesto e de as duas listas serem idênticas. Um manifesto válido sem arquivos, conferido com uma pasta restaurada sem arquivos, também é `igual`; lista vazia por falha de leitura é recusada. Ele também sai com 1, sem `igual`, quando a restauração descartou página de site vencida. Isso não é falha: a diferença é o descarte, e a conferência é `sift retencao-paginas --saida <pasta restaurada> --workspace beta --simular`, como no [restore](runbooks/restore.md#restaurar-saida). Se for rodar o bloco, faça isso antes de abrir o app: arquivo gravado depois da restauração faz a contagem falhar. As listas usam registros separados por NUL (`sha256sum -z`), então nomes com quebra de linha são comparados sem erro. O bloco usa GNU coreutils, sed e findutils.

   ```bash
   (
     set -euo pipefail
     BACKUP=${BACKUP:-$HOME/backups-sift/b0.tar.gz}   # no caminho B: o BI que o `reverter.sh --verificar` imprimiu
     SAIDA=${SAIDA:-saida}                            # no ensaio do item 2: /tmp/ensaio-saida
     falha() { echo "ERRO: $1" >&2; exit 1; }
     [ -f "$BACKUP" ] || falha "backup de referência ausente: $BACKUP"
     [ -d "$SAIDA" ] || falha "pasta restaurada ausente: $SAIDA"
     python3 -c 'import gzip, json, re, sys, tarfile
   with open(sys.argv[1], "rb") as f:  # uma só abertura, como o `sift restaurar`
       with gzip.GzipFile(fileobj=f) as gz:  # valida até o rodapé (CRC e tamanho)
           while gz.read(1 << 20):
               pass
       f.seek(0)
       with tarfile.open(fileobj=f, mode="r:gz") as tar:  # lê o manifesto do mesmo descritor
           manifesto = json.load(tar.extractfile("MANIFESTO.json"))
   if manifesto["versao_backup"] != 1 or not isinstance(manifesto["arquivos"], dict):
       sys.exit("manifesto inválido")
   for rel, info in sorted(manifesto["arquivos"].items()):
       if not re.fullmatch("[0-9a-f]{64}", info["sha256"]):
           sys.exit("hash inválido no manifesto: " + rel)
       sys.stdout.write(info["sha256"] + "  ./" + rel + "\x00")' "$BACKUP" > /tmp/esperado.sha || falha "não foi possível ler o manifesto de $BACKUP"
     sed -z 's/^[0-9a-f]\{64\}  //' /tmp/esperado.sha | (cd "$SAIDA" && xargs -r0 sha256sum -z) > /tmp/restaurado.sha || falha "arquivo do manifesto ausente ou ilegível em $SAIDA"
     n_ref=$(tr -cd '\0' < /tmp/esperado.sha | wc -c)
     n_dir=$(cd "$SAIDA" && find . -regextype posix-extended -type f ! -regex '.*/\.[^/]+\.[0-9a-f]{32}\.tmp' -print0 | tr -cd '\0' | wc -c)
     [ "$n_ref" -eq "$n_dir" ] || falha "$SAIDA tem $n_dir arquivos e o manifesto, $n_ref"
     cmp -s /tmp/esperado.sha /tmp/restaurado.sha || { diff <(tr '\0' '\n' < /tmp/esperado.sha) <(tr '\0' '\n' < /tmp/restaurado.sha) >&2 || true; falha "$SAIDA difere do manifesto"; }
     echo igual
   )
   ```

   Pelos hashes do passo 0 (caminho A, alternativa; opcional e só no Linux): repita a coleta do passo 0, com o mesmo `find`, sobre a pasta restaurada e compare com `b0.sha`. Essa alternativa não cobre os dois bancos de `saida/banco/`: o banco aberto muda a todo instante e o backup guarda uma cópia online dele, não os bytes que o `find` do passo 0 leria. Os outros arquivos dessa pasta são conferidos como quaisquer outros. O banco é conferido pelo `sift restaurar` e, sem página de site vencida, pelo bloco do manifesto acima. Como os bancos ficam de fora, o descarte de página vencida não faz esta alternativa acusar diferença. O bloco também sai com 1, sem `igual`, se `b0.sha` estiver ausente ou ilegível, se a pasta restaurada não existir, se a coleta falhar ou se as listas diferirem. `b0.sha` vazio só confere com uma pasta restaurada vazia, isto é, com uma `saida/` que estava vazia no passo 0.

   ```bash
   (
     set -euo pipefail
     B0SHA=${B0SHA:-$HOME/backups-sift/b0.sha}
     SAIDA=${SAIDA:-saida}                            # no ensaio do item 2: /tmp/ensaio-saida
     falha() { echo "ERRO: $1" >&2; exit 1; }
     { [ -f "$B0SHA" ] && [ -r "$B0SHA" ]; } || falha "hashes do passo 0 ausentes ou ilegíveis: $B0SHA"
     [ -d "$SAIDA" ] || falha "pasta restaurada ausente: $SAIDA"
     (cd "$SAIDA" && find . -regextype posix-extended -type f ! -regex '\./banco/(sift|snapshots)\.sqlite3(-wal|-shm|-journal)?' ! -regex '.*/\.[^/]+\.[0-9a-f]{32}\.tmp' -print0 | LC_ALL=C sort -z | xargs -r0 sha256sum -z) > /tmp/restaurado-b0.sha || falha "não foi possível calcular os hashes de $SAIDA"
     cmp -s "$B0SHA" /tmp/restaurado-b0.sha || { diff <(tr '\0' '\n' < "$B0SHA") <(tr '\0' '\n' < /tmp/restaurado-b0.sha) >&2 || true; falha "$SAIDA difere de $B0SHA"; }
     echo igual
   )
   ```

   Depois, abra o app e confira a fila e o histórico de lotes.

Limites, os mesmos do restore: o que foi gravado em `saida/` depois do backup escolhido não volta; fica em `saida.anterior-*`. O backup contém URLs e análises e não é criptografado.

Antes do passo 6, o rollback é descartar o armazenamento novo, que ainda não é a fonte. Depois dele, vale o caminho A (só dados) ou o B (código trocado), nunca os dois. O armazenamento transacional escolhido (SQLite em WAL) não pode ser copiado como arquivo comum com o WAL aberto. Desde a #103, o `sift backup` inclui os dois arquivos de `saida/banco/` pela API de backup online e o `sift restaurar` os confere (`integrity_check`, contagens e checksum) antes de aceitar, então `B0` e `BI` cobrem `saida/` e o banco novo, e o passo 0 e o ensaio do item 2 provam a restauração dele. O estado devolvido continua sendo o do backup escolhido: o que foi gravado no banco depois dele não volta (fica em `saida.anterior-*`). Detalhes e limites, entre eles o do `scripts/reverter.sh` com uma versão anterior à #103: [`persistencia.md`](persistencia.md#bancos-sqlite-do-beta-local-backup-e-restore-103).

## 8. Perguntas abertas e propostas sem decisão

Eram perguntas para a #32 e para o mantenedor. Este documento não respondeu nenhuma; onde precisou de um valor, usou a proposta marcada. Depois dele, a #105 respondeu as perguntas 1, 2 e 6 (ADR 0010, decisões 1, 2 e 4) e a #103 respondeu a 5. Seguem abertas a 3 e a 4, com a proposta indicada.

1. **Fusão de Leads do mesmo domínio.** Respondida pela [#105](https://github.com/RafaelMKn/Sift/issues/105) (ADR 0010, decisão 1): os Leads do mesmo domínio não se fundem, e cada Lead vira uma Company. A ADR 0010 não tem regra de fusão. O importador Postgres de hoje, em contraste, reúne linhas do mesmo domínio num `parceiro`.
2. **Atribuição dos contatos migrados.** Respondida pela #105 (ADR 0010, decisões 2 e 3): contato migrado sem empresa definida fica sem empresa, e a atribuição só vale quando a evidência aponta exatamente uma empresa (condição A). O Lead de origem não é o alvo por padrão (seção 3.1, "Contatos").
3. **Entidade da oferta.** A ADR 0010 usa `oferta_id` sem definir a entidade. Proposta: o `id` atual do portfólio vira `oferta_id`.
4. **Registro sem markdown.** Evidence e FieldObservation exigem Snapshot na proposta. Proposta: o registro vai só para o registro legado, e o dry-run o conta.
5. **Local e backup do arquivo do banco.** Respondida na implementação da #103, que a #32 designou para isso: os dois arquivos ficam em `saida/banco/` e o `sift backup` os inclui pela API de backup online do SQLite, sem copiar o arquivo aberto; o `sift restaurar` os confere. O comando não mudou. Ver [`persistencia.md`](persistencia.md#bancos-sqlite-do-beta-local-backup-e-restore-103).
6. **Limite das deprecações.** Os nomes e a ordem dos marcos são os dos milestones do repositório. Respondida pela #105 (ADR 0010, decisão 4): os formatos antigos (JSON e Lotes) valem até o fim da M6. Como eles convivem até lá é assunto deste plano (seção 4.4), que a ADR não especifica.

## 9. Números do spike de armazenamento (#10)

Os números vêm do spike da #10, registrado na [ADR 0011](../adr/0011-armazenamento-beta.md), Aceita; confira o texto da ADR antes de usá-los em outro lugar. São medidas sintéticas, de uma máquina Linux de 2 CPUs compartilhada, com 25,6% da CPU usada por outros processos durante a medição: compare as opções entre si, não em valores absolutos. A tabela abaixo usa só o que o plano precisa para dimensionar os passos, sem depender da escolha final. Tempos em ms, mediana / percentil 95.

| Para o passo | Medida do spike | Valor |
| --- | --- | --- |
| 4 (carga transacional) | Escrita de 300 mil observações no SQLite | 6.095,5 / 7.435,6 |
| 4 (idempotência) | Reimportação da mesma entrada no SQLite | 3.327,3 / 3.738,6, com 0 linhas alteradas |
| 0 e 6 (backup) | Backup online do SQLite com 80,5 MiB | 250,3 / 271,1 |
| 0 e 6 (restore) | Restore verificado do SQLite (contagem, checksum e `integrity_check`) | 1.178,3 / 1.386,6 |
| 4 (snapshots) | Escrita de 10 mil documentos (32,5 MiB) em BLOB num SQLite separado | 821,9 / 843,9 |
| 4 (snapshots, idempotência) | Reimportação com 0 conteúdos novos | 674,2 / 703,4 |
| 0 e 6 (snapshots) | Backup e restore verificado dos mesmos 10 mil documentos | 37,1 / 44,1 e 165,3 / 174,7 |

Limites do que se pode concluir: o spike mediu 100 mil estabelecimentos sintéticos e 10 mil snapshots, não o volume real de uma `saida/` do Beta. O volume real é o que o passo 1 mede. O spike não mediu a migração em dry-run com contagens e rollback, a não fusão de homônimos e filiais, nem a preservação do histórico: esses critérios são os da #32 e os testes da seção 6.
