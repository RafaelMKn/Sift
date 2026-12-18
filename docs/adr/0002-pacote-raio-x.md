# 0002 · Pacote `raio_x` em `src/` e dados em `data/`

Status: Aceita.

Data: 05/12/2026.

## Contexto

O código da coleta e das guardrails estava em `docs/agents/`, misturado com documentação, planilhas e CSVs. Os scripts eram executados direto pelo caminho do arquivo e importavam uns aos outros por nome solto.

O back e o front do Raio-X 360 vão importar esse código. Para isso, ele precisa ser um pacote Python instalável.

## Decisão

Movemos o código para o pacote `src/raio_x/` e os dados para `data/` (commit 5b842f8). As renomeações foram feitas com `git mv`, para preservar o histórico. O `pyproject.toml` na raiz instala o pacote e define o comando `raio-x`.

| Antes | Depois |
| --- | --- |
| `docs/agents/guardrile.py` | `src/raio_x/guardrails_url.py` |
| `docs/agents/coleta_urls.py` | `src/raio_x/coleta.py` |
| `docs/agents/pipeline_guardrails.py` | `src/raio_x/guardrails_lead.py` |
| `docs/agents/crawl_guardrails.py` | `src/raio_x/guardrails_crawl.py` |
| `docs/agents/zona_abertura.py` | `src/raio_x/zona_abertura.py` |
| `docs/agents/INSTRUCOES_AGENTE.md` | `src/raio_x/prompts/analise.md` |
| `docs/agents/schema_lead.json` | `src/raio_x/schemas/schema_lead.json` |
| `docs/agents/schema_saida_agente.json` | `src/raio_x/schemas/schema_saida_agente.json` |
| `docs/agents/aprovacoes_hitl.csv` | `data/aprovacoes_hitl.csv` |
| `docs/agents/evidencias_hitl.csv` | `data/evidencias_hitl.csv` |
| `docs/agents/validacao_crawl.json` | `data/validacao_crawl.json` |
| `docs/agents/URLS validadas`, `docs/agents/URLS Validado e limpo` | `data/` (mesmos nomes) |

Módulos novos entram no mesmo pacote: `verificacao_evidencia.py`, `liberacao.py`, `pipeline.py` e `cli.py`.

Os imports passam a ser absolutos, como `from raio_x import guardrails_lead`. Os scripts rodam com `python -m raio_x.<modulo>` ou pelo comando `raio-x`. O comparativo de coletas continua em `docs/agents/`.

## Consequências

- O back e o front instalam o pacote com `pip install -e .` e importam `raio_x`.
- Quem mantém o código legado precisa ser avisado dos caminhos novos. Comandos antigos, como `python pipeline_guardrails.py`, deixam de funcionar.
- Quem tiver alterações locais nos arquivos antigos pode fazer merge normalmente. O git detecta a renomeação e aplica a mudança no arquivo novo.
- `guardrails_lead.py` procura `aprovacoes_hitl.csv` e `evidencias_hitl.csv` em `data/`, relativo ao código. As variáveis `APROVACOES` e `EVIDENCIAS` continuam sobrescrevendo esses caminhos.
- O README antigo de `docs/agents/` citava uma pasta `dados/` que não existia. A pasta certa é `data/`.
