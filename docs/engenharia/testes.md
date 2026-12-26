# Estratégia de testes (EF.10)

## Pirâmide e marcadores

| Camada | O que testar | Marcador pytest |
| --- | --- | --- |
| Unitário (base da pirâmide) | Uma regra ou transformação, com entradas determinísticas e sem serviços reais. Use falsos para IA, HTTP e crawl. | Sem marcador de camada |
| Integração | Componentes reais em conjunto, com dependências externas substituídas. Exemplos: API em processo com `TestClient` e persistência em Postgres descartável. | `integracao`; acrescente `db` se usar banco |
| Contrato | Compatibilidade da interface pública, como OpenAPI ou schemas de entrada e saída. | `contrato` |
| Ponta a ponta (topo) | Poucos fluxos críticos com a aplicação em execução, do navegador até a API. | `e2e` (suíte dedicada: `./verificar.sh e2e`, entregue pelo EF.14) |

Use a camada mais baixa capaz de demonstrar o comportamento. `llm` (API real de IA) e `rede` (serviços externos reais) são execuções manuais, não substituem testes determinísticos. Registre marcas novas no `pyproject.toml`: `--strict-markers` reprova marcas desconhecidas na coleta.

```bash
.venv/bin/pytest -q
.venv/bin/pytest -q -m 'db and not llm and not rede and not e2e'
./verificar.sh tudo
```

A seleção padrão é `not llm and not rede and not e2e`. Um `-m` explícito substitui essa expressão e não libera rede por si só. Para ensaios manuais autorizados, selecione apenas a marca e os arquivos necessários; quando for indispensável usar a rede externa, a liberação também precisa ser explícita. Por exemplo, para a verificação com API real da Anthropic (requer `ANTHROPIC_API_KEY`):

```bash
.venv/bin/pytest -q -m llm --force-enable-socket tests/test_verificacao_evidencia_llm.py
```

Não use `--force-enable-socket` no gate padrão. Para `rede`, prefira permitir somente os hosts necessários com `--allow-hosts`. Nunca use credenciais ou dados de clientes em fixtures.

## Isolamento de rede e banco

- O `pytest-socket` bloqueia sockets IP e resolução de nomes por padrão (`--disable-socket`). Sockets Unix continuam liberados (`--allow-unix-socket`): o `pgserver` os usa no Linux, e o loop de eventos usado pelo `TestClient` pode precisar deles. O `TestClient` roda em processo, sem abrir servidor HTTP.
- Se um teste precisar de TCP local, limite a exceção ao item com `@pytest.mark.allow_hosts(["127.0.0.1", "localhost"])`; suba o servidor em `127.0.0.1` com porta efêmera. Para uma execução E2E dedicada, use `--allow-hosts=127.0.0.1,localhost`. Não use `enable_socket` para testes locais.
- `conn` cria um schema descartável por teste. Sem `DATABASE_URL_TESTE`, o banco é embutido e local; se precisar sobrescrever a URL, aponte exclusivamente para um Postgres de teste descartável e local. O plugin intercepta APIs de socket do Python, não é um sandbox para libpq, subprocessos ou navegadores.
- `SIFT_CI_DB_OBRIGATORIO=1` transforma skips dos testes de banco em falha no CI; veja a [documentação de CI](ci.md).

## Fixtures e regressões

- Padrão compartilhado com a issue de inventário: gere fixtures mínimas e sintéticas. Use nomes fictícios, URLs e e-mails sob domínios reservados como `example.test`, IDs artificiais e datas fixas. Não copie planilhas de clientes, HTML coletado, dumps, tokens, chaves ou dados pessoais, nem mesmo com parte dos campos mascarada. Para entradas novas, use `tmp_path` ou fixtures versionadas na suíte; canários de engenharia ficam em `tests/engenharia/fixtures/ef_NN/`.
- Lead que precisa passar pela coleta usa `example.com`, `example.org` ou `example.net`: os guardrails G1–G6 bloqueiam `.test` e tratam como duplicata o mesmo domínio registrável, então cada lote comporta no máximo três leads coletáveis. A massa compartilhada fica em [`tests/fixtures/sinteticas/`](../../tests/fixtures/sinteticas/README.md), validada por `tests/test_baseline_sintetica.py`, e alimenta a [baseline de latência](baseline.md).
- Bug corrigido = teste de regressão no mesmo conjunto de mudanças, nomeado `test_issue_<N>_<comportamento>`. O teste deve falhar antes da correção e passar depois, pela interface que apresentou o bug.
- O laboratório de benchmark de coleta fica em [`experiments/scrapers/`](../../experiments/scrapers/README.md). As dependências dele estão no extra opcional `experimentos` (`uv sync --frozen --extra experimentos`), que o CI não instala: os testes que precisam dele são pulados lá. Os testes das regras de coleta não precisam do extra e rodam no CI.
- A primeira rodada real do benchmark (#27) tem o relatório agregado em [`docs/coleta/benchmark-rodada-1.md`](../coleta/benchmark-rodada-1.md): só métricas por perfil e por número de workers, sem URL, domínio nem nome de empresa. A lista de sites, o cache e o resultado por site ficam fora do repositório, e a rodada real roda por comando manual com `--permitir-rede-externa`, fora do CI (o CI não instala o extra `experimentos`). Precisão e cobertura em sites reais ficaram `null` (sem gabarito); o ETL do catálogo é medido na #33.
- A medição do orquestrador com 1, 2 e 4 processos (#51) usa só amostra sintética: o relatório está em [`docs/coleta/medicao-orquestrador.md`](../coleta/medicao-orquestrador.md) e o experimento em [`experiments/orquestrador/`](../../experiments/orquestrador/README.md).
- `experiments/` fica fora da medição de cobertura, mas **dentro do gate de segurança**. Ao configurar cobertura (EF.11), não inclua esse diretório; ao rodar os checks de segurança, não o exclua por ser experimental.

Os canários deste ticket rodam com `.venv/bin/pytest -q tests/engenharia/test_ef_10_estrategia_testes.py`: `pytester` executa um subprocesso com a configuração real do projeto para comparar o caso permitido com o caso que deve falhar.

## Bateria adversarial e de recuperação

O [mapa da bateria](bateria-adversarial.md) liga cada caso hostil do Beta (SSRF, DNS, CSV, 429, reinício e outros) ao teste que o prova e lista as lacunas. Migração que cria tabela precisa de uma linha sintética em [`linhas_por_migracao.py`](../../tests/persistencia_sqlite/linhas_por_migracao.py): o teste de backup reprova a tabela sem linha.
