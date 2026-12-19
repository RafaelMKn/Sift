# Plano de migração do Beta: da `saida/` em JSON à persistência transacional

Este documento é o plano da issue #26. Ele diz, para cada arquivo e cada rota de hoje, para onde o dado vai, o que continua valendo para o cliente atual, como se volta atrás e qual teste prova isso. Ele não implementa nada e não escolhe armazenamento: a implementação é a issue #32 (marco M1) e as que ela decompuser.

Estado do que é decisão e do que é proposta:

- **Decidido e vigente:** a política da [ADR 0008](../adr/0008-persistencia-e-isolamento.md) (migração imutável e forward-only, backup antes de migrar, `workspace_id` em toda entidade nova) e o envelope `versao_esquema` (#5, atualização de 18/12/2026 da mesma ADR).
- **Proposta:** as entidades, as chaves e os módulos da [ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md), que está com status Proposta. Todo destino da seção 2 segue essa proposta. Se a ADR mudar um nome ou uma chave, este plano muda junto, antes de virar código.
- **Proposta deste plano:** os passos, as contagens, a tabela de correspondência de IDs e as deprecações. Cada ponto sem decisão do mantenedor está marcado como proposta ou listado na seção 8.
- **Armazenamento:** a decisão do mantenedor, registrada na [issue #10](https://github.com/RafaelMKn/Sift/issues/10#issuecomment-7858260118), é SQLite em modo WAL para o transacional, Parquet versionado com DuckDB para o catálogo e BLOB num SQLite separado para os snapshots. A ADR 0011 que a documenta está em revisão no [PR #69](https://github.com/RafaelMKn/Sift/pull/69) e ainda não consta da `main`. Os passos abaixo não dependem dessa escolha: dizem o que cada um exige do armazenamento, não como ele é feito.

Tudo o que o inventário afirma foi conferido no código e no OpenAPI da `main` na data deste documento (19/12/2026).

## 1. Inventário do estado atual

### 1.1 Arquivos de `saida/`

`saida/` é a raiz de dados do Beta (o argumento `--saida` da API e dos comandos). Cada lote e cada consulta avulsa tem uma pasta própria, com o mesmo formato da raiz.

| Arquivo | Quem grava | Formato e versão | Chave interna | Quem lê |
| --- | --- | --- | --- | --- |
| `resultado.json` (raiz, `lotes/<lote_id>/`, `consultas/<id>/`) | `pipeline._gravar`, que chama `gravar_json_resultado`; a coleta direta usa o mesmo helper | Envelope `{"versao_esquema": 2, "dados": [registros]}`; a lista na raiz é a versão 1 legada e continua legível | `id` do registro (o Lead) | `web.dados.ler_resultado`, `sift db importar` |
| `md/<id>.md` (ou `md/NNN.md` quando o `id` é numérico), na pasta de cada resultado | `pipeline.salvar_coleta` | Texto markdown coletado. O registro aponta para ele em `coleta.evidencia.arquivo` | nome do arquivo | `GET /api/lojas/{id_}/markdown`, `sift db importar` |
| `NNN.md` direto na pasta (sem `md/`) | a coleta direta, o módulo `raio_x.coleta` rodado como programa (`coleta._salvar`) | Mesmo conteúdo, outro caminho | número do `id` | as mesmas leituras |
| `metricas_rodada.json` (raiz, lote, consulta) | `observabilidade._gravar_metricas` | Objeto com `versao_esquema: 1` | `rodada_id` | `GET /api/status` (campo opcional `metricas_rodada`, lido da pasta do lote ativo ou da raiz) |
| `workspace/portfolio.json` | `Portfolio._gravar` | `{"versao_esquema": 1, "ofertas": [...]}`; lê também o nome legado `versao_schema` | `id` da oferta, um slug | `/api/portfolio*`, `/api/produtos`, `/api/fit`, o pipeline |
| `workspace/config_ia.json` | `ConfigIA._gravar` | Envelope versão 2 com `provedor_ativo` e `modelos` | arquivo único | `/api/config/ia`, `/api/status`, o pipeline |
| `lotes/historico.json` | `HistoricoLotes._gravar` | `{"versao_esquema": 1, "ativo": ..., "lotes": [...]}`; sem o campo é lido como 1 | `lote_id` | `/api/lotes*` e toda rota com `lote_id` |
| `lotes/<lote_id>/entrada.csv` | `Tarefas.processar_lote` | Bytes da planilha enviada, sem alteração | `lote_id` | nenhuma rota; é o registro do que foi enviado |

Fora de `saida/`, o esquema Postgres da migração `0001_schema.sql` e o importador `sift db importar` seguem a [ADR 0003](../adr/0003-banco-de-dados-postgres.md) (adiada). Este plano não os altera. A ADR 0010 também não os reaproveita.

Dois comportamentos de hoje que o plano precisa respeitar:

- O construtor de `Portfolio` grava o portfólio-semente se `workspace/portfolio.json` não existe. Qualquer ferramenta de leitura da migração, em especial o dry-run, lê o arquivo diretamente e nunca instancia `Portfolio`, para não criar o arquivo numa `saida/` vazia. `ConfigIA` e `HistoricoLotes` devolvem o padrão sem gravar quando o arquivo falta.
- O `id` de um registro pode ser inteiro (coleta direta, que numera de 1 em diante) ou texto (planilha). A API sempre o devolve como texto (`str(reg.get("id"))` em `web/dados.py`).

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
| `rodada_id` | UUID gerado por `pipeline.nova_rodada`, carimbado em `rodada` de cada registro | Global; a mesma rodada cobre todos os registros de uma coleta | `resultado.json`, `metricas_rodada.json` |
| `id` da oferta | Slug do nome (`portfolio._slug`), com sufixo numérico em colisão | Dentro do portfólio | `workspace/portfolio.json` |
| `id` da tarefa (`/api/tarefas/{id_}`) | 10 primeiros hexadecimais de um UUID (`Tarefas._nova`) | Só na memória do processo | não é persistido (também `tarefa_id` do lote, que é cópia dele) |

Como a rota resolve o Lead (`web/app.py::_achar`): sem `lote_id`, procura primeiro `consultas/<id_>/` e, se não existir, o `id` no lote ativo (ou na raiz, sem histórico); com `lote_id`, só nesse lote. O identificador estável de um Lead é, portanto, o par `(lote_id, id)`, ou o id de consulta avulsa.

## 2. Destino de cada dado, segundo a ADR 0010 (proposta)

Regras gerais, para todo o mapeamento:

- Toda entidade nova leva `workspace_id` no início de toda chave (ADR 0008). Hoje há um só Workspace, então o valor é constante.
- A migração não funde nada. A ADR 0010 não define regra de fusão (regras de identidade 1, 3 e 4): dois Leads com o mesmo domínio, ou com o mesmo nome, viram duas Companies que compartilham, no máximo, uma ResourceIdentity.
- O que a ADR 0010 não nomeia fica no **registro legado**: a cópia fiel do registro de `resultado.json`, guardada ao lado da entidade nova. As rotas legadas continuam respondendo a partir dele até a troca de fonte (passo 6) e depois dela, para os campos que ainda não têm entidade. Isto é proposta deste plano.

| Dado atual | Destino (ADR 0010, proposta) | Observação |
| --- | --- | --- |
| Lead (registro de `resultado.json`) | Uma Company por Lead, com `company_id` opaco novo | O registro legado não tem CNPJ, unidade nem endereço: a migração não cria Establishment nem CNPJ. `guardrails_crawl.cnpjs_invalidos` são sinais do registro legado, não identidade |
| `url_limpa`, `coleta.evidencia.fonte`, `dominio` | ResourceIdentity (`dominio`, ou plataforma e handle para perfil social) e SourceOccurrence | A canonização do valor (a ADR diz "domínio registrável"; o legado guarda o host sem `www.`) é da #32. A correspondência de IDs guarda o `dominio` legado intacto para a rota |
| Rodada (`rodada.rodada_id`, `iniciada_em`, `versao_codigo`) e as etapas do registro | InvestigationRun avulsa (a ADR 0010 diz que pode ser avulsa), uma por Lead e rodada, com `rodada_id` como chave de idempotência | O estado de execução fica separado do estado de qualificação (#34) |
| Lote (`lotes/historico.json`) | **Sem entidade na ADR 0010.** Fica como agrupamento legado (`lote_id`, metadados, estado, `ativo`), ligado às InvestigationRuns do lote | A ADR diz que Lead e Lote continuam termos do produto e remete o mapeamento a este plano. A #34 manda manter o histórico de lotes |
| Consulta avulsa (`consultas/<id>/`) | Company e InvestigationRun avulsa, sem Lote | Mantém o id `C...` |
| `coleta.evidencia` e o markdown de `md/` | Snapshot, com SHA-256 do conteúdo, ligado à SourceOccurrence | Registro sem arquivo markdown não gera Snapshot; o dry-run o conta e o registro legado o preserva |
| `verificacao.dimensoes[].evidencias[]` (`trecho`, `tipo`) | Evidence: trecho literal de um Snapshot, com a URL de origem (`coleta.evidencia.fonte`) e a data (`coletado_em`) do registro | O tipo `Evidencia` do código guarda só `trecho` e `tipo`; a URL e a data vêm da coleta (ADR 0010, contexto). Evidence sem Snapshot não existe na proposta: entra no registro legado |
| Dimensões liberadas, `liberacao`, `pendencias`, `hil`, `status` | **Sem entidade na ADR 0010.** Ficam no registro legado | O Claim da #41 tem outros estados (observado, estimado, desconhecido, conflitante, restrito, desatualizado) e a migração não cria Claim: nenhuma dimensão liberada equivale a um desses estados |
| `contatos` (telefones e e-mails) | FieldObservation, com Snapshot, SourceOccurrence e ResourceIdentity de origem | Pela condição de atribuição (A) da ADR, que é proposta, um contato sem CNPJ, endereço ou nome no trecho fica **sem alvo**. Ver pergunta 2 da seção 8 |
| `analise` (tipo de negócio, potencial, segmento, porte) e `fit` | **Sem entidade na ADR 0010.** Ficam no registro legado | A ADR remete o Fit versionado às issues #44 e #48 e cita a #46 para o ICP e a QualificationPolicy |
| `workspace/portfolio.json` | **Sem entidade nomeada na ADR 0010**, que só usa `oferta_id` como referência (Qualification, ListMembership, ExportMember) | Proposta: a oferta mantém o `id` atual como `oferta_id`, com `workspace_id`. Ver pergunta 3 da seção 8 |
| `workspace/config_ia.json` | Fica em arquivo, com o envelope | É configuração do Workspace, sem entidade na ADR |
| `metricas_rodada.json` | Fica em arquivo, ao lado do resultado, até a #34 definir os RunEvent | A rota `/api/status` o lê da pasta do lote ativo |
| `entrada.csv` do lote | Fica em arquivo | É o registro do que o usuário enviou; nenhuma rota o lê |
| ListMembership, LeadList, ExportRun, ExportMember, ICP, QualificationPolicy, Qualification, GateResult, ProspectingRun, WorkItem, RunEvent, Alias, Establishment, catálogo | Sem dado atual para migrar | A `saida/` de hoje não tem nada equivalente. A exportação CSV de hoje (`exportar.py`) não grava `saida/`: gera o arquivo na resposta |

## 3. Passos de migração

Os passos são aditivos até a troca de fonte: nenhum deles altera ou apaga um arquivo que já existe em `saida/`. Cada passo é forward-only (ADR 0008): não há `down`, e o caminho de volta é o backup. Os nomes de comando são propostas para a #32.

Convenções, valendo para todos os passos:

- **Dry-run.** Todo passo que escreve tem um modo que só lê e imprime o relatório de contagens. O dry-run não escreve em `saida/` nem no armazenamento novo.
- **Contagens.** O relatório traz o que foi lido e o que seria criado, por tipo. Os totais de referência vêm dos arquivos: número de lotes em `lotes/historico.json`; por lote, o número de registros de `resultado.json` (leitura com `ler_json_resultado`); número de pastas em `consultas/`; número de ofertas em `workspace/portfolio.json`; número de registros com arquivo markdown presente e ausente. O relatório nomeia o que não migra (por exemplo, registro sem markdown).
- **Idempotência.** Rodar o passo duas vezes sobre a mesma `saida/` deixa o armazenamento igual (0 linhas alteradas na segunda). A chave de reencontro do legado é `(lote_id, id)` mais `rodada_id`, a mesma ideia do importador Postgres (`(lote_id, id_origem)` e `(rodada_id, entrada)`); o Lead de consulta avulsa usa o id `C...`.
- **Recusa antes do efeito.** Um arquivo de versão mais nova, um histórico ou um portfólio corrompido interrompe o passo antes de qualquer escrita, com a mensagem e a exceção de hoje (`VersaoEsquemaNaoSuportada`, `HistoricoCorrompido`, `PortfolioCorrompido`), e nada é alterado.
- **Rollback.** Descrito por passo e verificado como na seção 7.

| Passo | O que faz | Escreve | Rollback |
| --- | --- | --- | --- |
| 0. Backup e ensaio de restore | Fecha a aplicação; `sift backup saida/ <destino>`; confere o manifesto e restaura numa pasta descartável | Só o arquivo de backup, fora de `saida/` | Nada a desfazer. Sem backup restaurável, os passos seguintes não começam |
| 1. Dry-run de leitura | Lê `saida/` em modo só leitura; imprime as contagens, os registros que não migram e as recusas | Nada | Nada a desfazer |
| 2. Armazenamento vazio | Cria o armazenamento transacional e a tabela de correspondência de IDs, por migração numerada, imutável e com checksum (ADR 0008), com `workspace_id` em toda tabela | Só o armazenamento novo | Descartar o armazenamento novo. O legado não foi tocado |
| 3. Workspace e portfólio | Carrega as ofertas (id preservado como `oferta_id`) | Armazenamento novo | Descartar o que o passo carregou; ou restaurar o backup do passo 0 |
| 4. Lotes, Leads e consultas | Carrega cada lote e cada consulta: Company, ResourceIdentity, SourceOccurrence, Snapshot, Evidence, FieldObservation, InvestigationRun, o registro legado e a correspondência de IDs | Armazenamento novo | Descartar o que o passo carregou; ou restaurar o backup do passo 0 |
| 5. Paridade (sombra) | Compara o que o armazenamento novo responderia com o que as rotas legadas respondem hoje, rota a rota, sobre a mesma `saida/`; as contagens do passo 1 têm de bater com as do armazenamento | Relatório | Nada a desfazer. Divergência impede o passo 6 |
| 6. Troca de fonte | A borda HTTP passa a ler do armazenamento novo, mantendo o contrato legado; os JSON ficam congelados, somente leitura | Armazenamento novo; marca de troca | Restaurar o backup do passo 0 e voltar o código anterior (`scripts/reverter.sh`), seção 7 |

Detalhes por passo:

- **Passo 0.** O backup é o definido em [`persistencia.md`](persistencia.md) e no [restore](runbooks/restore.md). A aplicação precisa estar fechada, porque o backup não é uma fotografia atômica do diretório.
- **Passo 1.** Vale a conferência de versão de hoje: arquivo de versão mais nova é recusado sem ser alterado. O dry-run lê `portfolio.json` e `config_ia.json` direto (seção 1.1).
- **Passo 2.** O mecanismo de migração numerada é o da ADR 0008, hoje implementado para Postgres; para outro armazenamento, a ADR manda manter a política e reimplementar o mecanismo. O local do arquivo do banco é decisão da #32 (pergunta 5 da seção 8).
- **Passo 4.** Cada Lead tem uma linha na tabela de correspondência: `(lote_id, id_legado)` ou id de consulta, mais o `company_id` novo, o `dominio` legado e o `id` como texto. Ela é permanente: é por ela que os IDs de hoje continuam resolvendo (seção 4).
- **Passo 6.** Depois da troca, o código novo grava no armazenamento novo. O que o legado gravou depois do backup do passo 0 e antes da troca precisa já estar no armazenamento (por isso o passo 5 compara). O que for gravado depois da troca e antes de um rollback não volta com a restauração (seção 7).

## 4. Contratos de compatibilidade

Regra do repositório, de [contratos.md](contratos.md#regra-para-rotas-legadas): mudança de armazenamento não altera o contrato que o cliente atual recebe; prefira campos opcionais e rotas novas; se um contrato incompatível for necessário, haverá rota versionada ou adaptador, nunca substituição silenciosa. Os três contratos abaixo seguem essa regra, e a tabela da seção 5 aplica o primeiro a cada rota.

### 4.1 Rotas legadas

- **Mantém:** as 22 operações do OpenAPI vigente: método, caminho, parâmetros e defaults, códigos de status, tipos de mídia, campos de resposta e seus significados, mensagens de erro do snapshot `tests/snapshots/erros-http.json` e `Content-Disposition` da exportação.
- **Pode acrescentar:** campo opcional na resposta e rota nova. Nenhum passo deste plano precisa do rótulo `breaking-aprovado`.
- **Depreca:** nenhuma rota no Beta (proposta). Quando existir rota nova equivalente (por exemplo, com os termos do glossário no lugar de "loja"), a antiga recebe a marca `deprecated` no OpenAPI e segue servida.
- **Até quando:** nenhuma rota legada é removida até o fim do marco M6 (Release do Beta e piloto). A remoção, depois disso, exige issue própria com a deprecação anunciada.

### 4.2 Identificadores

- **Mantém:** o `id` do Lead como texto, o par `(lote_id, id)`, o formato `L...` do `lote_id`, o formato `C...` do id de consulta, o `id` da oferta e a regra de resolução da rota (consulta avulsa antes do lote ativo). O `lote_id` e o `id` continuam nas pastas e nos nomes de arquivo que a rota de markdown e o `metricas_rodada.json` leem, até o passo 6.
- **Acrescenta:** `company_id` e os demais ids novos são opacos e vivem na tabela de correspondência; a API legada não os expõe.
- **Depreca:** nada no Beta. O `id` que depende de posição da linha (planilha sem coluna `id`) segue como é.
- **Até quando:** os IDs de hoje resolvem para sempre no armazenamento novo: a correspondência de IDs é permanente. A decisão de aposentar um deles é pós-Beta e pede issue própria.

### 4.3 Envelope `versao_esquema`

- **Mantém:** `resultado.json` e `config_ia.json` no envelope de versão 2; `portfolio.json` e `lotes/historico.json` com `versao_esquema: 1` no próprio objeto; a leitura do formato legado sem envelope; a recusa de versão mais nova sem sobrescrever; o nome legado `versao_schema` aceito no portfólio.
- **Regra para quem gravar JSON:** só pelos helpers de `raio_x.arquivos` (`gravar_json_versionado`, `gravar_json_resultado`, `gravar_json_atomico`), com teste de engenharia que reprova escrita direta de JSON (`tests/engenharia/test_ef_15_persistencia.py`).
- **Depreca:** a leitura do formato sem envelope e do nome `versao_schema` ficam como estão no Beta (proposta); `sift db importar` depende delas. Qualquer versão nova de envelope exige mudar o leitor (ADR 0008, consequência) e uma linha nesta seção.
- **Até quando:** sem prazo de remoção dentro do Beta.

### 4.4 Deprecações propostas

A deprecação só vale quando está nesta lista. Marcos são os milestones do repositório: M1 (Fundação operacional e discovery, #32), M2 (Execução, coleta e orquestração, #34), M4 (ICP, gates, ranking e listas, #48 e #49) e M6 (Release do Beta e piloto).

| O que | O que muda | A partir de | Mantido até | Remoção |
| --- | --- | --- | --- | --- |
| `resultado.json` dos lotes e das consultas, `lotes/historico.json`, `workspace/portfolio.json` como **fonte da verdade** | Deixam de ser a fonte depois do passo 6; ficam congelados, somente leitura, como cópia legada | M1 (passo 6 da #32) | Fim do M6 | Nenhuma no Beta; limpeza em issue própria depois do M6 |
| `md/*.md` como leitura da rota de markdown | A rota passa a ler o Snapshot, com o mesmo corte de 300.000 caracteres e o mesmo `404` sem conteúdo | M1 (passo 6) | Fim do M6, como cópia | Idem |
| Tarefas só em memória (`/api/tarefas*`) | Se a #34 persistir as execuções, as rotas continuam com o mesmo contrato | M2 (#34) | Fim do M6 | Nenhuma no Beta |
| Rotas e campos com o termo "loja" | Rota nova com o termo do glossário, se houver; a antiga marcada `deprecated` | Quando a rota nova existir | Fim do M6 | Nenhuma no Beta |
| Importador Postgres (`sift db importar`) | Sem mudança neste plano | — | ADR 0003 (adiada) | Sem decisão |

## 5. Rota por rota: destino, compatibilidade e teste

A coluna "Destino" diz de onde a rota passa a ler e para onde ela passa a gravar depois do passo 6. A coluna "Teste" lista o teste que já existe e cobre o comportamento legado da rota. Os casos de erro HTTP das rotas estão no snapshot `tests/snapshots/erros-http.json`, comparado por `tests/test_erros_snapshot.py::test_snapshot_de_erros_http`.

Dois testes valem para todas as linhas, em todo passo:

- **OpenAPI:** `tests/engenharia/test_ef_13_contratos.py::test_snapshot_confere_e_detecta_rota_nao_registrada` e, por comando, `.venv/bin/python scripts/gerar-openapi.py --check`; no PR, o check `Compatibilidade OpenAPI` do workflow [`contrato-api.yml`](../../.github/workflows/contrato-api.yml), que compara com `origin/main` por `oasdiff`.
- **Snapshot de resposta de erro:** `tests/test_erros_snapshot.py::test_snapshot_de_erros_http`.

Não existe hoje um snapshot das **respostas de sucesso** das rotas. Cada passo que muda de onde a rota lê precisa de um (seção 6); onde a tabela diz "snapshot de sucesso a criar", é esse teste.

| Rota | Lê / grava hoje | Destino depois da troca | Compatibilidade | Teste legado existente |
| --- | --- | --- | --- | --- |
| `GET /api/status` | Pasta do lote ativo, `config_ia.json`, `metricas_rodada.json` | Lote ativo e Lead pelo armazenamento novo; configuração e métricas seguem em arquivo | Mesmos campos; `metricas_rodada` continua opcional | `tests/test_web_config_ia.py::test_status_e_detalhe_expoem_disponibilidade_sem_segredos`, `tests/test_web_lotes.py::test_planilha_de_exemplo_cria_lote_ativo_e_alimenta_fila` |
| `GET /api/config/ia` | `workspace/config_ia.json` | Segue em arquivo | Inalterada | `tests/test_web_config_ia.py::test_status_e_detalhe_expoem_disponibilidade_sem_segredos` |
| `PUT /api/config/ia` | `workspace/config_ia.json` | Segue em arquivo | Inalterada; chaves de `dados` fechadas | `tests/test_web_config_ia.py::test_put_persiste_modelos_por_provedor_e_preserva_ao_alternar` |
| `GET /api/fila` | `resultado.json` do lote (ou da raiz) | Registros e Companies do lote pelo armazenamento novo, na mesma ordem e com o mesmo `resumo` | Mesmos campos, `criterio_fila` e `posicao` | `tests/test_web.py::test_fila_ordena_liberadas_e_marca_duplicata`, `tests/test_versao_esquema.py::test_http_fila_le_resultado_legado_e_envelopado` |
| `GET /api/fila/exportar.csv` | `resultado.json` do lote | Idem `/api/fila` | Mesmas colunas (`exportar.COLUNAS`), nome do arquivo e sanitização de célula | `tests/test_web_exportar.py::test_exporta_lote_ativo_ou_lote_especifico_sem_trocar_o_ativo` |
| `GET /api/fit` | `resultado.json` e portfólio ativo | Idem; o fit segue no registro legado | Mesma matriz `produtos` × `linhas` | `tests/test_web.py::test_fit_e_api_produtos_expoem_portfolio_padrao_com_categoria` |
| `GET /api/lojas/{id_}` | `consultas/<id_>/` e depois o `id` no lote | Tabela de correspondência de IDs, mesma ordem de resolução | `id`, `posicao` e todos os campos de `montar_loja` | `tests/test_web.py::test_loja_expoe_contatos_do_registro_e_do_markdown`, `tests/test_web_lotes.py::test_leituras_por_lote_nao_trocam_o_ativo_nem_usam_consulta_avulsa` |
| `GET /api/lojas/{id_}/markdown` | Arquivo do markdown, cortado em 300.000 caracteres | Snapshot do Lead | `text/plain`, mesmo corte, `404` sem conteúdo | `tests/test_web.py::test_fila_ordena_liberadas_e_marca_duplicata`, `tests/test_web_lotes.py::test_leituras_por_lote_nao_trocam_o_ativo_nem_usam_consulta_avulsa` |
| `GET /api/lotes` | `lotes/historico.json` | Agrupamento legado de lotes no armazenamento novo | `ativo` e `lotes`, ordem por `criado_em` decrescente | `tests/test_web_lotes.py::test_historico_persiste_dois_lotes_sem_sobrescrever_o_primeiro` |
| `POST /api/lotes/{lote_id}/ativar` | `lotes/historico.json` | Idem; grava o lote ativo no armazenamento novo | `409` se o lote não está concluído, `404` se não existe | `tests/test_web_lotes.py::test_ativar_lote_concluido_troca_a_fila_e_id_desconhecido_retorna_404` |
| `GET /api/portfolio` | `workspace/portfolio.json` | Ofertas pelo armazenamento novo | Mesmos campos; `incluir_arquivadas` | `tests/test_web.py::test_portfolio_lista_ofertas_completas_do_seed` |
| `POST /api/portfolio` | `workspace/portfolio.json` | Idem; grava a oferta nova | `201`, `id` por slug com sufixo em colisão | `tests/test_web.py::test_portfolio_cria_oferta_e_persiste_entre_apps` |
| `POST /api/portfolio/importar-csv` | `workspace/portfolio.json` | Idem; mescla pelo nome normalizado, tudo ou nada | Corpo `text/csv`; erros por linha | `tests/test_web.py::test_portfolio_importa_csv_cru_reconciliando_ofertas` |
| `PUT /api/portfolio/{id}` | `workspace/portfolio.json` | Idem; o `id` não muda | Edição parcial, reativação | `tests/test_web.py::test_portfolio_atualiza_parcialmente_e_preserva_id` |
| `DELETE /api/portfolio/{id}` | `workspace/portfolio.json` | Idem; arquiva sem excluir | O registro continua listável com `incluir_arquivadas` | `tests/test_web.py::test_portfolio_arquiva_sem_excluir_e_permite_reativar` |
| `GET /api/produtos` | `workspace/portfolio.json` | Ofertas ativas pelo armazenamento novo | Mesmos campos | `tests/test_web.py::test_fit_e_api_produtos_expoem_portfolio_padrao_com_categoria` |
| `GET /api/tarefas` | Memória do processo | Segue assim até a #34 | Inalterada | `tests/test_web.py::test_consulta_ao_vivo_grava_em_consultas_sem_tocar_a_fila` |
| `GET /api/tarefas/{id_}` | Memória do processo | Segue assim até a #34 | `404` com a mesma mensagem | `tests/test_web.py::test_consulta_ao_vivo_grava_em_consultas_sem_tocar_a_fila` |
| `POST /api/tarefas/consulta` | Memória e `consultas/<id>/` | Grava a consulta como Company e InvestigationRun avulsa; mantém o id `C...` e `resultado_id` | `202`, os mesmos campos da tarefa | `tests/test_web.py::test_consulta_ao_vivo_grava_em_consultas_sem_tocar_a_fila` |
| `POST /api/tarefas/lote` | Memória, `lotes/` e histórico | Grava o lote no armazenamento novo; mantém a pasta do lote enquanto o legado vive | `202`; `409` se já há lote em andamento | `tests/test_web_lotes.py::test_planilha_de_exemplo_cria_lote_ativo_e_alimenta_fila` |
| `POST /api/tarefas/lote/previa` | Nada (só valida) | Sem mudança | Sem efeito colateral | `tests/test_web_lotes.py::test_previa_utf8_sem_criar_tarefa_ou_lote` |
| `POST /api/tarefas/lote/upload` | Memória, `lotes/` e histórico | Idem `/api/tarefas/lote` | `202`; `entrada.csv` com os bytes originais | `tests/test_web_lotes.py::test_upload_latin1_usa_coluna_escolhida_e_preserva_bytes`, `tests/test_baseline_sintetica.py::test_smoke_web_csv_url_portfolio_e_config_ia` |

O contrato textual das rotas (corpo, parâmetros e erros) é o do próprio `docs/api/openapi.json`; o código em `src/raio_x/web/app.py` é a referência de comportamento onde o OpenAPI não descreve o corpo (várias respostas são dicionários sem modelo, como diz [contratos.md](contratos.md)).

## 6. Teste de contrato exigido por passo

Cada passo só fecha com os dois testes de contrato abaixo verdes no PR dele: o OpenAPI sem mudança e o snapshot de resposta igual. Testes marcados **a criar** não existem hoje e são criados na issue que implementar o passo; este PR não cria teste.

| Passo | OpenAPI | Snapshot de resposta | Outro teste exigido |
| --- | --- | --- | --- |
| 0. Backup | Não se aplica | Não se aplica | Existe: `tests/test_persistencia_backup.py::test_backup_apagar_restaurar_preserva_leituras_e_hashes` |
| 1. Dry-run | `scripts/gerar-openapi.py --check` e `oasdiff` sem diferença | Sem efeito, mas `test_snapshot_de_erros_http` segue verde | A criar: o dry-run deixa a `saida/` byte a byte igual (hash antes e depois) e não cria `workspace/portfolio.json` numa `saida/` vazia |
| 2. Armazenamento vazio | Idem | Idem | Existe: `tests/engenharia/test_ef_15_persistencia.py` (`workspace_id` em tabela nova); a criar: o equivalente de `tests/test_db_migracoes_checksum.py` para o armazenamento escolhido |
| 3. Portfólio | Idem | A criar: snapshot de sucesso de `GET /api/portfolio` e `GET /api/produtos` iguais antes e depois | Idempotência: segunda carga altera 0 linhas (a criar) |
| 4. Lotes, Leads, consultas | Idem | A criar: snapshot de sucesso de `GET /api/lotes`, `GET /api/fila`, `GET /api/lojas/{id_}`, `GET /api/lojas/{id_}/markdown` e `GET /api/fila/exportar.csv` sobre uma `saida/` sintética, igual antes e depois | Idempotência; homônimos e domínio compartilhado não se fundem (fixtures sintéticas, critério da #32); registro sem markdown contado |
| 5. Paridade | Idem | O mesmo snapshot de sucesso rodado contra as duas fontes | A criar: contagens do armazenamento iguais às do dry-run |
| 6. Troca de fonte | Idem, sem o rótulo `breaking-aprovado` | O snapshot de sucesso de **todas** as rotas da seção 5, mais `test_snapshot_de_erros_http` | Existentes que cobrem o legado: `tests/test_web.py`, `tests/test_web_lotes.py`, `tests/test_web_exportar.py`, `tests/test_web_config_ia.py`, `tests/test_versao_esquema.py`; para o rollback: `tests/engenharia/test_ef_17_release_rollback.py::test_implanta_n_depois_n_mais_1_e_reverter_volta_versao_e_dados` |

Antes da troca de fonte (passo 6), os testes de contrato rodam sobre uma `saida/` sintética. Nenhum dado real, de cliente ou de pessoa entra em fixture (regra de `tests/fixtures/sinteticas/README.md`).

## 7. Rollback verificável

O retorno é sempre o backup de `saida/`, como na ADR 0008: não existe migração `down`. Só são usados os comandos de [`persistencia.md`](persistencia.md) e do [restore](runbooks/restore.md) e [rollback](runbooks/rollback.md).

1. **Antes do passo 2** (passo 0): feche a aplicação e faça o backup.

   ```bash
   sift backup saida/ ~/backups-sift/hoje.tar.gz
   ```

2. **Ensaio de restore** (parte do passo 0), num destino inexistente ou vazio, que o comando aceita sem `--substituir`:

   ```bash
   sift restaurar ~/backups-sift/hoje.tar.gz /tmp/ensaio-saida
   ```

3. **Voltar atrás** (qualquer passo): feche a aplicação e restaure sobre a `saida/` atual. A pasta atual é preservada como `saida.anterior-<UTC>-<id>`; nada é apagado.

   ```bash
   sift restaurar ~/backups-sift/hoje.tar.gz saida/ --substituir
   ```

4. **Voltar o código** (depois da troca de fonte): `scripts/reverter.sh --verificar` diz, sem mudar nada, se a reversão é possível; `scripts/reverter.sh` restaura o backup tirado na implantação e volta o link `atual` para a versão anterior ([rollback](runbooks/rollback.md)).

5. **Conferência de que o dado voltou**, do restore:

   ```bash
   (cd saida && find . -type f ! -name '*.tmp' -print0 | sort -z | xargs -0 sha256sum) > /tmp/restaurado.sha
   # rode o mesmo comando antes do backup (ou em saida.anterior-*) e compare com diff
   ```

   Depois, abra o app e confira a fila e o histórico de lotes.

Limites, os mesmos do restore: o que foi gravado em `saida/` depois do backup não volta; fica em `saida.anterior-*`. O backup contém URLs e análises e não é criptografado.

Antes do passo 6, o rollback é descartar o armazenamento novo, que ainda não é a fonte. Depois dele, vale o item 3 e, se o código também mudou, o item 4. O armazenamento transacional escolhido (SQLite em WAL) não pode ser copiado como arquivo comum com o WAL aberto, e o `sift backup` de hoje copia arquivos; o caminho de backup do banco novo é pergunta 5 da seção 8, e o backup só vale como rollback do passo 6 depois de resolvida.

## 8. Perguntas abertas e propostas sem decisão

São perguntas para a #32 e para o mantenedor. Nenhuma foi respondida neste documento; onde ele precisou de um valor, usou a proposta marcada.

1. **Fusão de Leads do mesmo domínio.** A ADR 0010 não tem regra de fusão. Proposta deste plano: não fundir, e cada Lead vira uma Company. O importador Postgres de hoje, em contraste, reúne linhas do mesmo domínio num `parceiro`.
2. **Atribuição dos contatos migrados.** Pela condição (A) da ADR, um contato extraído do markdown sem CNPJ, endereço ou nome no trecho fica sem alvo. Se o Lead deve ser o alvo na migração, é regra nova.
3. **Entidade da oferta.** A ADR 0010 usa `oferta_id` sem definir a entidade. Proposta: o `id` atual do portfólio vira `oferta_id`.
4. **Registro sem markdown.** Evidence e FieldObservation exigem Snapshot na proposta. Proposta: o registro vai só para o registro legado, e o dry-run o conta.
5. **Local e backup do arquivo do banco.** Se ele ficar dentro de `saida/`, o `sift backup` o inclui, mas um SQLite aberto com WAL não deve ser copiado como arquivo comum (ADR 0011 no PR #69, em revisão). A #32 define o local e o comando de backup do banco.
6. **Limite das deprecações.** Os nomes e a ordem dos marcos são os dos milestones do repositório. Este plano propõe o fim do M6 como limite; mudá-lo é decisão do mantenedor.

## 9. Números do spike de armazenamento (#10)

Os números vêm do spike da #10, registrado na ADR 0011 do [PR #69](https://github.com/RafaelMKn/Sift/pull/69), ainda em revisão. Conferir o texto no PR antes de usá-los em outro lugar. São medidas sintéticas, de uma máquina Linux de 2 CPUs compartilhada, com 25,6% da CPU usada por outros processos durante a medição: compare as opções entre si, não em valores absolutos. A tabela abaixo usa só o que o plano precisa para dimensionar os passos, sem depender da escolha final. Tempos em ms, mediana / percentil 95.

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
