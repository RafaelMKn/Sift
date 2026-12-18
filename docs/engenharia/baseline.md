# Baseline de latência (#9)

[`scripts/medir-baseline.py`](../../scripts/medir-baseline.py) mede o p50 e o p95 de cada etapa do Sift sobre as [fixtures sintéticas](../../tests/fixtures/sinteticas/README.md). Roda o pipeline real (guardrails de URL, coleta, verificação, liberação e análise) e a API em processo, sem rede e sem IA real:

- O buscador devolve as páginas HTML locais do manifesto `sites.toml`. Uma URL fora do manifesto é erro, nunca um acesso à rede.
- O provedor de IA é falso: só a chamada `executar_estruturado` é substituída. A validação Pydantic, as travas de evidência literal, a liberação e as travas de Fit continuam reais.

A medição cobre o custo do próprio Sift. Ficam fora a latência de rede e do Crawl4AI/Chromium, a do provedor de IA real e a do navegador. A rede real e a IA real são execuções manuais (`rede` e `llm`, veja [testes](testes.md)).

## Como rodar

Na raiz, com as dependências do [CONTRIBUTING](../../CONTRIBUTING.md) instaladas:

```bash
.venv/bin/python scripts/medir-baseline.py --saida saida/qualidade/baseline
```

| Opção | Padrão | Efeito |
| --- | --- | --- |
| `--repeticoes N` | 100 | Repetições medidas. |
| `--aquecimento N` | 1 | Repetições iniciais descartadas (imports e caches). |
| `--saida PASTA` | — | Grava `latencia.json` (dados e ambiente) e `latencia.md` (tabela). |
| `--anexar-markdown ARQUIVO` | — | Anexa a tabela a um arquivo, por exemplo `$GITHUB_STEP_SUMMARY`. |

Cada repetição processa os três lotes sintéticos (11 leads) em pastas novas e depois lê a fila, um Raio-X e a exportação CSV do primeiro lote pela API. As etapas `guardrails_url`, `coleta`, `verificacao` e `analise` vêm de `metricas_rodada.json` ([observabilidade](observabilidade.md)): é a soma das execuções da etapa na repetição. As demais são cronometradas pelo script. O percentil usa o método *nearest-rank* (o menor valor que cobre p% das amostras). `rodada_completa` inclui a gravação atômica dos JSON, a importação do portfólio em cada lote e as métricas; por isso é maior que a soma das etapas.

O script não publica percentis sobre rodadas incompletas. Ele falha quando um lote não traz uma das quatro etapas do Sift em `metricas_rodada.json`, quando uma repetição (aquecimento incluído) tem execuções por etapa diferentes da primeira ou quando uma etapa não tem exatamente uma amostra por repetição.

O `tests/test_baseline_sintetica.py` roda o script com duas repetições na suíte padrão e confere o formato, a ordem p50 ≤ p95 ≤ máx. e o resultado funcional de cada lead. Os testes `test_issue_9_medidor_*` retiram ou reduzem métricas de um lote e exigem a falha.

## Números locais

Medição feita com este script sobre a `main` (`6deb4ed`) mais este PR, em Linux x86_64 com 2 CPUs e Python 3.12.3, 100 repetições e 1 de aquecimento, 3 lotes e 11 leads por repetição. Tempo total do comando: 16 s. Os números mudam de uma máquina para outra: rode o script para obter os da sua.

| Etapa | Execuções/repetição | p50 (ms) | p95 (ms) | máx. (ms) |
| --- | ---: | ---: | ---: | ---: |
| `guardrails_url` | 3 | 0,43 | 0,66 | 1,08 |
| `coleta` | 11 | 0,27 | 0,46 | 0,97 |
| `verificacao` | 11 | 5,52 | 6,59 | 7,25 |
| `analise` | 11 | 4,72 | 6,18 | 8,73 |
| `planilha_leitura` | 1 | 0,10 | 0,13 | 0,29 |
| `portfolio_importacao` | 1 | 6,89 | 12,36 | 16,69 |
| `rodada_completa` | 1 | 74,08 | 113,86 | 192,56 |
| `api_fila` | 1 | 7,45 | 11,66 | 21,83 |
| `api_raio_x` | 1 | 5,80 | 8,43 | 9,72 |
| `api_exportar_csv` | 1 | 5,70 | 8,85 | 11,00 |

Os números locais não equivalem aos do runner do GitHub Actions. A baseline de referência é a do CI.

## No CI

O script roda em qualquer job que já tenha o `uv sync` do job `python`; não precisa de rede, banco ou navegador. Para publicar a baseline em cada execução, o workflow [CI](../../.github/workflows/ci.yml) precisa de um passo novo no job `python`, depois do `./verificar.sh py`:

```yaml
- name: Baseline de latência (#9)
  if: ${{ !cancelled() }}
  run: .venv/bin/python scripts/medir-baseline.py --saida saida/qualidade/baseline --anexar-markdown "$GITHUB_STEP_SUMMARY"
```

E, se o JSON tiver de ficar disponível, um `actions/upload-artifact` fixado por SHA com `saida/qualidade/baseline/`. Essa mudança é de caminho sensível (`.github/`) e não faz parte deste PR; até lá, a medição de referência no CI está pendente.
