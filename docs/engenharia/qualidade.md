# Catracas de qualidade (EF.11)

Com as dependências do lock instaladas (`uv sync --frozen --python 3.12 --extra web --extra db --extra dev --extra crawl` e `npm ci --no-audit --no-fund` em `web/`), rode `./verificar.sh tudo`. Os canários Python também usam os binários do front instalados pelo npm. O workflow [CI](../../.github/workflows/ci.yml) usa os mesmos plugins; o job `resumo` mostra resultados e métricas, inclusive as já medidas antes de uma falha.

## Ferramentas do job Python

O job `python` usa checkout com histórico completo (`fetch-depth: 0`) para gitleaks e diff-cover. Antes de rodar `./verificar.sh py`, instala gitleaks 8.30.0, Semgrep 1.151.0 e OSV-Scanner 2.3.3 no PATH do próprio job. O provisionamento confere o SHA-256 dos mesmos artefatos Linux amd64 usados no [workflow Segurança](../../.github/workflows/seguranca.yml). Atualize versões e checksums nos dois workflows em conjunto: os runners não compartilham ferramentas instaladas. Para instalação local, veja [Verificações de segurança](seguranca.md).

`./verificar.sh tudo` roda `py`, `web` e `docs`; `e2e` tem execução dedicada. Ferramentas opcionais ausentes localmente retornam 77 do plugin: o runner exibe `PULADO` com o motivo e as contagens de OK e PULADO. No CI, ferramenta obrigatória ausente reprova.

## Linhas de base medidas

| Catraca | Medida inicial | Limite |
| --- | --- | --- |
| Coverage.py (instruções em `src/raio_x`, incluindo módulos sem testes; exclui `experiments/`) | 2.564 de 2.928 instruções cobertas | 87,56%, em [`qualidade/cobertura-piso.txt`](../../qualidade/cobertura-piso.txt) |
| diff-cover (Python contra `origin/main`, sem alterações só de espaços) | 518 de 605 linhas cobertas (85,62%) | 80% |
| Vitest v8 (TS/TSX em `web/src`, sem arquivos de teste e `web/src/test`) | 67,59% linhas; 66,07% instruções; 61,83% funções; 59,31% ramos | Mesmos valores, em [`qualidade/web-cobertura-piso.txt`](../../qualidade/web-cobertura-piso.txt) |
| Ruff C901 | 10 funções acima de 10 | Apenas as funções e os valores em [`qualidade/c901-linha-de-base.txt`](../../qualidade/c901-linha-de-base.txt) |
| Biome — `noExcessiveCognitiveComplexity` | 16 funções acima de 15 | Apenas as ocorrências em [`qualidade/biome-linha-de-base.txt`](../../qualidade/biome-linha-de-base.txt) |
| jscpd (TS/TSX de produção em `web/src`, ≥5 linhas e ≥50 tokens) | 29 de 6.045 linhas (0,47973531844499584%), 2 clones | Percentual exato medido, em [`.jscpd.json`](../../.jscpd.json) |

A cobertura Python e o diff foram medidos novamente depois de incorporar as mudanças mais recentes. As 10 exceções C901 são as da linha de base do EF.04, não uma contagem que se recalibra ao integrar código novo.

Os pisos de cobertura global usam duas casas decimais truncadas. Ao melhorar, suba o piso para o número impresso; abaixo do piso, o gate falha. Quando reduzir a duplicação, baixe o teto. A catraca compara limites com os da base Git e reprova pisos menores ou teto maior. `py-ruff` roda lint e formatação sem selecionar C90. `py-c901` executa a catraca nominal de C901 pelo `scripts/catraca-c901.py`, que ignora `noqa` na medição. O plugin `py-cobertura` roda o pytest uma única vez, com relatórios para coverage.py e diff-cover, e falha se um teste falhar. No Biome, a severidade `info` preserva o lint existente; o plugin `web-cobertura` aplica a catraca de complexidade. As listas nominais não podem ganhar entradas nem aumentar o escore de uma função existente. Remova a entrada quando ela atingir o limite, ou diminua o escore registrado se ela melhorar mas ainda continuar acima dele. No Biome as funções são identificadas por arquivo e pelo trecho da declaração, sem amarrar o resultado ao número de linha.

```bash
bash verificar.d/py-cobertura.sh
bash verificar.d/py-c901.sh
bash verificar.d/web-cobertura.sh
bash verificar.d/web-jscpd.sh
.venv/bin/pytest -q tests/engenharia/test_ef_11_*.py
```

**Paralelismo do pytest (pytest-xdist).** O plugin `py-cobertura` roda a suíte em duas fases, e o pytest-cov soma a cobertura das duas num único relatório; o piso e o diff-cover leem esse relatório.

- **Fase paralela:** `-n <processos> --dist=load` (`SIFT_PYTEST_FASE=paralela`), com todos os testes menos os marcados com `@pytest.mark.serie`. O `--dist=load` distribui os testes um a um, para que um módulo lento não prenda um único processo; por isso nenhum teste pode depender da ordem nem do estado de outro. Use `tmp_path` e porta efêmera, nunca arquivo ou porta fixos.
- **Fase em série:** só os testes `serie` (`SIFT_PYTEST_FASE=serie`), num único processo e depois da fase paralela. A marca é para teste que mede tempo de relógio (instantes das requisições do servidor sintético, `Crawl-delay`, limite de 1 req/s): com os processos disputando CPU, o servidor registra o instante com atraso e a folga de poucos centésimos de segundo não se sustenta. Não afrouxe o limite do teste; marque-o.
- **Quantos processos:** `SIFT_PYTEST_PROCESSOS` (inteiro maior ou igual a 1, ou `auto`; `1` roda tudo em série, sem fases; outro valor reprova com exit 2). Sem a variável, o CI (`CI` ou `GITHUB_ACTIONS` iguais a `true`) usa os núcleos do runner, e fora do CI o plugin usa no máximo 2 processos, para respeitar a fila de CPU da VPS de 2 núcleos.
- **Sem o plugin:** `pytest` puro, sem `SIFT_PYTEST_FASE`, roda tudo em série como antes. Nenhum teste é pulado ou removido.
- **Comparar com a série:** `SIFT_PYTEST_PROCESSOS=1 bash verificar.d/py-cobertura.sh`. O `--durations` da fase paralela lista os testes mais lentos quando o plugin falha.

`SIFT_DIFF_BASE` permite usar outro commit/ref local em vez de `origin/main`; por exemplo, `SIFT_DIFF_BASE=HEAD bash verificar.d/py-cobertura.sh` verifica as alterações ainda não commitadas. No CI o PR usa o SHA da sua base e o push na `main` usa a ponta anterior ao push. Quando a base antecede esta catraca, a comparação usa o primeiro registro commitado do limite, se existir. O histórico necessário precisa estar presente; a comparação não baixa refs. O diff-cover mede linhas executáveis com informação no XML do Coverage.py (sem mudanças só de espaço), não linhas de documentação ou do front. Em diffs sem linhas mensuráveis, ele informa que não há linhas a avaliar.

Os relatórios locais ficam em `saida/qualidade/{python,web,jscpd}`. Para investigar uma regressão, leia a saída do plugin reprovado e consulte `cobertura.xml`, `diff.json`, `coverage-summary.json` ou `jscpd-report.json`. Os canários usam fixtures sintéticas e o processo da catraca, sem alterar a aplicação.
