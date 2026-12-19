# Benchmark de coleta (HTTPX + lxml + Extruct)

Laboratório da #27, parte 1 (#79): o harness que roda o benchmark de coleta e é testado só com fixtures sintéticas. A rodada com sites reais **não** faz parte deste código: ela espera a aprovação da lista de sites na #27, e nenhuma lista de sites reais vive neste repositório.

Segue a política de experimentos de [`docs/engenharia/testes.md`](../../docs/engenharia/testes.md) (fora da cobertura, dentro do gate de segurança) e as métricas de [`docs/engenharia/observabilidade.md`](../../docs/engenharia/observabilidade.md). A regra de coleta é a decisão 1 de [`docs/coleta/politicas-fontes.md`](../../docs/coleta/politicas-fontes.md); a stack é a decisão 9 (sem Crawl4AI).

## Instalar e rodar

As dependências ficam num extra opcional, fora de `dependencies` e de `dev`:

```bash
uv sync --frozen --python 3.12 --extra web --extra db --extra dev --extra experimentos
PYTHONPATH=experiments .venv/bin/python -m scrapers sintetico --saida /caminho/novo/fora/do/repositorio
```

O comando `sintetico` gera uma amostra e um gabarito sintéticos (só domínios reservados), sobe um servidor em `127.0.0.1` e roda todas as rodadas contra ele. Demora cerca de 1 minuto, porque cada domínio respeita 1 requisição por segundo.

Com a amostra e o gabarito em arquivos, para a rodada real (**só depois** de o responsável pelo produto aprovar a lista de sites na #27):

```bash
PYTHONPATH=experiments .venv/bin/python -m scrapers rodar \
  --amostra /fora/do/repo/amostra.csv --gabarito /fora/do/repo/gabarito.json \
  --saida /fora/do/repo/saida-nova --permitir-rede-externa
```

`--loopback-porta N` no lugar de `--permitir-rede-externa` manda toda requisição para `127.0.0.1:N`, com o `Host` da URL da amostra (que precisa ser um domínio reservado); é o modo dos testes. Informe exatamente um dos dois.

## Entradas

- `--amostra`: CSV com cabeçalho `perfil,url`. Perfis: `ecommerce`, `b2b_servicos`, `clinica`, `saas`, `outro`. URL `http(s)` com nome de domínio (não aceita IP, nome sem ponto, credenciais nem URL repetida).
- `--gabarito` (opcional): JSON `{"<url>": {"<campo>": ["valor", ...]}}`, com uma entrada para cada URL da amostra (`{}` para quem não tem gabarito) e nenhuma a mais. Campos: `titulo`, `descricao`, `nome`, `email`, `telefone`, `tipo_schema`, `nome_og`. Sem gabarito, `precisao` e `cobertura` ficam `null`; o harness não estima.
- `--saida`: pasta nova ou vazia. `--amostra`, `--gabarito` e `--saida` precisam ficar fora do repositório (o harness compara o caminho resolvido com a pasta que contém `experiments/`).
- `--workers`: lista de inteiros distintos entre 1 e 16 (padrão `1,2,4`). Worker é uma thread do processo da rodada.

Toda entrada é validada antes de qualquer efeito de rede ou de disco. Entrada inválida sai com código 2 e a causa em stderr; falha de execução sai com 1.

## Regra de coleta aplicada pelo harness

- **robots.txt (RFC 9309):** um `robots.txt` por origem (esquema, host e porta) e por rodada. Vale o grupo do agente `SiftBenchmark` (senão `*`); a regra mais longa vence e o empate libera. Os redirecionamentos do `robots.txt` só são seguidos dentro do mesmo host.
  - `2xx`: interpreta o arquivo (lê até 500 KiB).
  - `4xx`, menos `401`, `403`, `407`, `429` e `451`: sem `robots.txt`, libera.
  - `401`, `403`, `407`, `429`, `451`: candidato `nao_testavel` (`robots_bloqueado`). Isto é mais conservador que a RFC, que libera todos os `4xx`, porque a decisão 1 manda não contornar bloqueio.
  - `5xx`, erro de rede, corpo acima de 2 MiB, redirecionamento sem destino ou em laço: `nao_testavel` (`robots_indisponivel`). Redirecionamento para outro host: `nao_testavel` (`robots_redirecionamento_externo`).
- **Taxa:** o início das requisições de um mesmo domínio (host sem o `www.` inicial, não o domínio registrável) fica a pelo menos 1 s uma da outra, ou o `Crawl-delay` do grupo aplicável, se for maior, entre todas as threads. O estado do limitador segue de uma rodada para a próxima. Resposta vinda do cache não conta. `Crawl-delay` inválido (não numérico, negativo, `nan`, `inf`) ou acima de 30 s deixa o candidato `nao_testavel`.
- **Bloqueio e captcha:** não há tentativa de contornar nem repetição. Status `401`, `403`, `407`, `429`, `451` na página é `nao_testavel` (`bloqueio_http_<status>`). Marcador de desafio no corpo (`captcha`, `cf-turnstile`, `cf-challenge`, `cf-chl`, `just a moment...`) é `nao_testavel` (`captcha`) quando o status não é 200 ou a página tem menos de 16 KiB; um formulário com reCAPTCHA numa página maior é coletado. É uma heurística: os marcadores acima são tudo o que o harness reconhece.
- **Redirecionamento:** até 3, só para o mesmo host (cada salto passa de novo pelo `robots.txt`); outro host, IP ou esquema que não seja `http(s)` é `nao_testavel` (`redirecionamento_externo`).
- **Falhas técnicas** (`falha`, fora da decisão de coleta): erro de rede, status `4xx`/`5xx` restante (`http_<status>`), conteúdo que não é HTML, corpo acima de 2 MiB, HTML ilegível, cache corrompido.
- O harness não usa JavaScript, login, proxy do ambiente (`trust_env=False`) nem verifica a resolução de DNS contra faixas privadas.

## Rodadas e métricas

Para cada perfil presente na amostra, cada número de workers e cada estado de cache (`frio`, depois `quente`), o harness roda **um processo novo** (assim CPU e memória são só daquela rodada). O cache é uma pasta por perfil e workers dentro de `--saida`; a rodada fria parte de pasta vazia e a quente reaproveita a fria. Não apaga nada. Só respostas completas entram no cache: uma requisição que falhou por erro de rede é repetida na rodada quente.

| Campo | Definição |
| --- | --- |
| `candidatos`, `coletados`, `nao_testaveis`, `falhas`, `motivos` | contagens por `status` e por código de motivo |
| `requisicoes`, `bytes_rede` | requisições feitas e bytes do corpo decodificado recebido (sem cabeçalhos); inclui os `robots.txt` |
| `bytes_cache` | bytes do corpo lidos do cache |
| `cpu_s` | CPU de usuário + sistema do processo da rodada (`getrusage`), do início ao fim da coleta; `null` onde não há `resource` |
| `rss_pico_kb` | pico de memória residente do processo da rodada, que inclui o interpretador e as bibliotecas |
| `disco_bytes` | tamanho da pasta de cache ao fim da rodada |
| `duracao_s` | tempo de relógio da rodada, incluindo as esperas do limite |
| `p50_s`, `p95_s` | latência por candidato (posto mais próximo), sem a espera do limitador por domínio |
| `precisao`, `cobertura` | contra o gabarito, só nos candidatos coletados com gabarito não vazio: acertos ÷ itens extraídos nos campos do gabarito, e acertos ÷ itens do gabarito (soma sobre os candidatos do perfil) |

Com poucos candidatos por perfil, o p95 é o maior valor.

## O que cada saída traz

| Saída | Conteúdo |
| --- | --- |
| stdout | o relatório agregado (`relatorio.md`) e o caminho de `por-site.jsonl` |
| stderr | uma linha por rodada (`rodada <perfil> workers=N cache=<estado>: N candidatos`) e, na recusa, `erro: <causa>` |
| `--saida/relatorio.json`, `relatorio.md` | métricas por perfil, workers e cache; sem URL nem host |
| `--saida/por-site.jsonl` | **resultado por site** (URL, status, motivo, bytes, latência, valores extraídos) |
| `--saida/cache/` | corpo e status das respostas, em arquivos nomeados pelo hash da URL |
| `--saida/rodadas/*/conexoes.jsonl` | no modo loopback, todo destino de conexão e se foi permitido (só nas rodadas que abrem conexão; a rodada quente não cria o arquivo) |
| `--saida/entrada/`, `servidor-requisicoes.jsonl` | só em `sintetico`: amostra, gabarito e o que o servidor recebeu |

Se uma rodada falhar, o comando sai com 1 e deixa em `--saida` o que as rodadas anteriores já gravaram (inclusive um `por-site.jsonl` parcial); o relatório agregado só é gravado ao fim de todas as rodadas.

Tudo isso fica em `--saida`, fora do repositório. O relatório agregado e as mensagens do comando em execução normal não trazem URL nem host; o que identifica site fica em `por-site.jsonl`, `cache/` e nos arquivos de `sintetico`.

## Modo loopback e rede

No modo loopback o harness conecta só a `127.0.0.1`: a URL da amostra define o `Host`, o caminho e a chave do robots.txt e do limite, mas a conexão vai à porta informada. Além disso, cada processo de rodada instala uma guarda que recusa `connect` e `getaddrinfo` para qualquer destino que não seja `127.0.0.0/8`, `::1` ou `localhost` (soquetes Unix passam) e grava cada tentativa em `conexoes.jsonl`. Os testes provam isso pelo comando real (`tests/test_experimento_coleta_benchmark.py`) e no processo de teste, com o pytest-socket liberando só `127.0.0.1`.

## Testes

```bash
.venv/bin/pytest -q tests/test_experimento_coleta_regras.py      # robots, limite, guarda, entrada (sem o extra)
.venv/bin/pytest -q tests/test_experimento_coleta_benchmark.py   # extração e comando ponta a ponta (com o extra)
```

Só fixtures sintéticas: domínios `example.com`/`.org`/`.net`, `.test` e `.invalid`, conteúdo inventado. O CI não instala o extra `experimentos`: os testes do segundo arquivo são pulados lá e rodam localmente.

## Reverter

O laboratório não é importado por `src/`. Para remover, apague `experiments/scrapers/`, os dois arquivos `tests/test_experimento_coleta_*.py`, o extra `experimentos` e o item `experiments` de `pythonpath` no `pyproject.toml`, e restaure o `uv.lock` (`git revert` do commit faz tudo isso).
