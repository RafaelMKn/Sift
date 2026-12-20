# Benchmark de coleta (HTTPX + lxml + Extruct)

Laboratório da #27, parte 1 (#79): o harness que roda o benchmark de coleta e é testado só com fixtures sintéticas. A rodada com sites reais **não** faz parte deste código, e nenhuma lista de sites reais vive neste repositório. O relatório agregado da primeira rodada real (#27, só métricas por perfil e por número de workers) está em [`docs/coleta/benchmark-rodada-1.md`](../../docs/coleta/benchmark-rodada-1.md).

Segue a política de experimentos de [`docs/engenharia/testes.md`](../../docs/engenharia/testes.md) (fora da cobertura, dentro do gate de segurança) e as métricas de [`docs/engenharia/observabilidade.md`](../../docs/engenharia/observabilidade.md). A regra de coleta é a decisão 1 de [`docs/coleta/politicas-fontes.md`](../../docs/coleta/politicas-fontes.md); a stack é a decisão 9 (sem Crawl4AI).

## Instalar e rodar

As dependências ficam num extra opcional, fora de `dependencies` e de `dev`:

```bash
uv sync --frozen --python 3.12 --extra web --extra db --extra dev --extra experimentos
PYTHONPATH=experiments .venv/bin/python -m scrapers sintetico --saida /caminho/novo/fora/do/repositorio
```

O comando `sintetico` gera uma amostra e um gabarito sintéticos (só domínios reservados), sobe um servidor em `127.0.0.1` e roda todas as rodadas contra ele, com meta de 2 sites por perfil (`--meta`). Demora cerca de 2 minutos, porque cada domínio respeita 1 requisição por segundo e cada rodada reconfere robots.txt e termos.

Com a amostra e o gabarito em arquivos, para a rodada real (**só depois** de o responsável pelo produto aprovar a lista de sites na #27):

```bash
PYTHONPATH=experiments .venv/bin/python -m scrapers rodar \
  --amostra /fora/do/repo/amostra.csv --gabarito /fora/do/repo/gabarito.json \
  --saida /fora/do/repo/saida-nova --permitir-rede-externa
```

`--loopback-porta N` no lugar de `--permitir-rede-externa` manda toda requisição para `127.0.0.1:N`, com o `Host` da URL da amostra (que precisa ser um domínio reservado); é o modo dos testes. Informe exatamente um dos dois.

## Entradas

- `--amostra`: CSV com o cabeçalho exato `perfil,url,termos_url,papel` e quatro colunas em toda linha.
  - `perfil`: `ecommerce`, `b2b_servicos`, `clinica`, `saas` ou `outro`.
  - `url`: `http(s)` com nome de domínio (não aceita IP, nome sem ponto, credenciais, autoridade malformada como `http://[::1` nem URL repetida).
  - `termos_url`: a página de termos de uso do site, no mesmo formato de URL. Pode ficar vazia (a coluna precisa existir): o site segue, marcado `termos_nao_localizados`.
  - `papel`: `titular` ou `reserva`. Todo perfil que aparece precisa de ao menos um titular.
  - Linha com coluna a mais ou a menos, perfil ou papel desconhecido, URL inválida (inclusive malformada, recusada como `linha N: URL malformada`, sem repetir o valor) ou repetida e o cabeçalho antigo `perfil,url` recusam a amostra inteira (exit 2), antes de qualquer requisição.
- `--meta` (inteiro de 1 a 1000; padrão 25 em `rodar` e 2 em `sintetico`): sites medidos por perfil. Veja "Reservas".
- `--padroes-termos` (opcional, fora do repositório): arquivo UTF-8 com um padrão por linha (`#` comenta; de 3 a 80 caracteres; até 100 padrões por seção; até 64 KiB) que **acrescenta** padrões aos da análise de termos: o arquivo só soma, e os padrões do contrato (todos os sinais de menção a raspagem, coleta automatizada, robôs e crawlers e as frases de proibição) valem sempre e não saem por arquivo nenhum. Tem duas seções: `[proibicao]` (frases de proibição explícita, `termos_proibem`) e `[mencao]` (termos que tornam o texto ambíguo, `termos_ambiguo`). Linhas antes de qualquer seção valem como `[proibicao]`. Um padrão repetido do contrato (sem diferença de caixa ou acento) não duplica. Arquivo vazio, seção desconhecida, repetida ou vazia, ou padrão fora do tamanho recusam a rodada (exit 2).
- `--gabarito` (opcional): JSON `{"<url>": {"<campo>": ["valor", ...]}}`, com uma entrada para cada URL da amostra (`{}` para quem não tem gabarito) e nenhuma a mais. Campos: `titulo`, `descricao`, `nome`, `email`, `telefone`, `tipo_schema`, `nome_og`. Sem gabarito, `precisao` e `cobertura` ficam `null`; o harness não estima.
- `--saida`: pasta nova ou vazia. `--amostra`, `--gabarito` e `--saida` precisam ficar fora do repositório (o harness compara o caminho resolvido com a pasta que contém `experiments/`).
- `--workers`: lista de inteiros distintos entre 1 e 16 (padrão `1,2,4`). Worker é uma thread do processo da rodada.

Toda entrada é validada antes de qualquer efeito de rede ou de disco. Entrada inválida sai com código 2 e a causa em stderr; falha de execução sai com 1.

## Regra de coleta aplicada pelo harness

- **Reconferência por site, antes de baixar qualquer conteúdo:** em toda rodada, frio ou quente, o harness busca de novo o `robots.txt` do site e, quando a amostra traz a URL, a página de termos. Nenhuma das duas lê nem grava o cache em disco; só a página de conteúdo é cacheada. Sem passar pela reconferência, o conteúdo do site não é pedido. A ordem é `robots.txt`, termos, conteúdo. As três buscas usam o mesmo limite por domínio (veja "Taxa").
- **robots.txt (RFC 9309):** um `robots.txt` por origem (esquema, host e porta) e por rodada. Vale o grupo do agente `SiftBenchmark` (senão `*`); a regra mais longa vence e o empate libera. Os redirecionamentos do `robots.txt` só são seguidos dentro do mesmo host. Regra e caminho são comparados na forma da RFC 9309 §2.2.2: caractere fora do ASCII vira os octetos UTF-8 em `%XX` maiúsculo (`/café` e `/caf%C3%A9`, `%c3%a9` e `%C3%A9` são o mesmo caminho) e `%XX` de caractere não reservado é decodificado (`%62%61%7A` é `baz`). Caractere reservado literal (RFC 3986: `: / ? # [ ] @ ! $ & ' ( ) * + , ; =`) casa com a sua forma `%XX`: `/foo/bar?baz=https://foo.bar` e `/foo/bar?baz=https%3A%2F%2Ffoo.bar` são o mesmo caminho, e `%3a` é `%3A`. Um reservado já codificado nunca é decodificado (`%2F` não vira `/`, `%25` não vira `%`). Para não fundir segmentos, ficam literais o `/` do caminho, o primeiro `?` e, na consulta, o `&` e o `=`; na consulta o `/` vira `%2F`. Na regra, o `*` (curinga) e o `$` do fim (âncora) são metacaracteres; no caminho do pedido são caracteres comuns (`%2A`, `%24`).
  - `2xx`: interpreta o arquivo (lê até 500 KiB). Caminho proibido: `nao_testavel` (`robots_proibe`).
  - `4xx`, menos `401`, `403`, `407`, `429` e `451`: sem `robots.txt`, libera.
  - `401`: `nao_testavel` (`exige_login`). `403`, `407`, `429`, `451`: `nao_testavel` (`bloqueio`). Isto é mais conservador que a RFC, que libera todos os `4xx`, porque a decisão 1 manda não contornar bloqueio.
  - `5xx`, erro de rede, corpo acima de 2 MiB, redirecionamento sem destino, em laço ou para outro host: o `robots.txt` está inacessível e a RFC manda tratar o site como proibido: `nao_testavel` (`robots_proibe`).
- **Termos de uso** (só quando a amostra traz `termos_url`; a página também respeita o `robots.txt` da origem dela e segue até 3 redirecionamentos dentro do mesmo domínio): o texto visível (sem marcação, script nem estilo), sem acento nem diferença de caixa, passa por duas listas, nesta **precedência**: proibição explícita (`termos_proibem`) > menção (`termos_ambiguo`) > segue. O site **só segue quando o texto não faz menção nenhuma** a raspagem, coleta automatizada, robôs ou crawlers (limite da aprovação da lista pelo Rafael: pular na dúvida).
  - **`termos_proibem`:** uma frase de proibição explícita, que junta uma forma de proibir (`proibida`, `proibido`, `proibimos`, `vedada`, `vedado`, `vedamos`, `não é permitida`, `não é permitido`, `não permitimos`) e o ato de coletar (`a coleta`, `a extração`, `a raspagem`, `o scraping`, `a captura`, `coletar`, `extrair`, `raspar`): por exemplo "é proibida a coleta por robôs". A frase não vale quando um `não`, `não é`, `sem` ou `nunca` vem logo antes dela ("não é proibida a coleta"): aí o texto cai na menção, ou segue se não citar nada.
  - **`termos_ambiguo`:** qualquer menção, **com ou sem negação**: `raspagem`, `scraping`, `scraper`, `scrape`, `raspador`, `coleta automatizada`/`automática`, `extração automatizada`/`automática`, `mineração de dados`, `data mining`, `meios automatizados`, `automated means`/`access`, `robô`, `robot`, `bot`, `crawl`, `crawler`, `crawling`, `crawled` e `spider`. "É proibido o uso de robôs", "não proibimos crawlers" e "permitimos raspagem" pulam do mesmo jeito, porque a heurística não decide se a frase permite ou proíbe. O site é reposto por uma reserva e o `termos_ambiguo` entra na contagem por perfil do relatório agregado.
  - **Falsos positivos:** os termos casam como palavra inteira (o plural `s`/`es` vale), sem acento nem caixa. `botão`, `botas`, `arrobot`, `robótica` e `robozinho` **não** casam com `bot`/`robô`; `robots.txt` casa (`robot`). `crawl` não acha mais `crawlspace`: a lista padrão traz as formas que valem. Isso é uma escolha: perde menções em palavras compostas sem separador, e é a favor de não pular site por acaso.
  - **Limites:** é uma heurística de palavras, não um parecer jurídico; a negação só anula uma frase de proibição quando vem logo antes dela (o erro vai para `termos_ambiguo`, que também pula o site). Quem rodar a rodada real confere os pulados por `termos_ambiguo` à mão se quiser aproveitar algum.
  - `404` ou `410`, ou sem URL de termos: o site segue e fica marcado `termos_nao_localizados` (a contagem vai ao relatório).
  - Termos que não puderam ser lidos sem contornar nada: `nao_testavel` (`termos_bloqueados`). Isso vale para `401`, `403`, `429`, qualquer outro status que não seja `2xx`, `404` ou `410` (inclusive `5xx`), desafio ou captcha, erro de rede, conteúdo que não é HTML nem texto, redirecionamento para login ou para outro domínio e página de termos proibida pelo `robots.txt`.
  - Resposta de sucesso **sem texto legível** (corpo vazio, `204`, só espaços ou só marcação e script): `nao_testavel` (`termos_bloqueados`, detalhe `termos_sem_texto`); a coleta do site para. `verificados` exige texto lido.
  - Os termos lidos sem proibição ficam marcados `verificados`.
- **Taxa:** o início das requisições de um mesmo domínio (host sem o `www.` inicial, não o domínio registrável) fica a pelo menos 1 s uma da outra, ou o `Crawl-delay` do grupo aplicável, se for maior, entre todas as threads. Contam o `robots.txt`, os termos e as páginas. O estado do limitador segue de uma rodada para a próxima. Resposta vinda do cache não conta. `Crawl-delay` inválido (não numérico, negativo, `nan`, `inf`) deixa o candidato `nao_testavel` (`crawl_delay_invalido`); acima de 30 s, `crawl_delay_acima_do_limite`.
- **Só páginas públicas, sem contornar:** não há nova tentativa, outro caminho nem outro agente depois de um bloqueio. **O status decide antes do corpo:** `401`, `403`, `407`, `429` e `451` encerram o site mesmo que a leitura do corpo falhe ou passe de 2 MiB (o corpo vira vazio e a resposta, com o status, vai para o cache; a rodada quente não pede a página de novo). Um `401` com marcador de desafio no corpo continua `exige_login`.
  - Status `401` na página, redirecionamento para uma tela de login, ou tela de login que responde `200`: `nao_testavel` (`exige_login`), sem nova tentativa; o site vai para a reserva.
  - **Caminho de login:** o caminho (sem query nem fragmento, sem diferença de caixa, com `%` decodificado) tem uma palavra inteira entre `login`, `logon`, `signin`, `sign-in`, `sign_in`, `entrar`, `acessar`, `autenticar`, `auth` e `sso`, ou o par `conta/acesso` (`/login`, `/Entrar?next=/x`, `/conta/acesso`, `/area/login.html`; não `/catalogo/author`, `/blog/loginfo`, `/signup`, `/contato?next=/login`).
  - **Login com `200`:** depois dos redirecionamentos, a página que respondeu `2xx` vira `exige_login` quando a URL final tem caminho de login (detalhe `url_final_login`), **seja qual for o tipo declarado, inclusive sem `Content-Type`** (JSON ou texto puro num caminho de login não é falha técnica), ou quando o HTML tem um `<input type=password>` (detalhe `formulario_senha`), dentro de formulário ou solto, em qualquer caixa, com aspas simples, duplas ou sem aspas e com os atributos em qualquer ordem. Formulário sem campo de senha, página que só cita "login" ou tem um link "Entrar" e `type=password` dentro de script ou comentário não contam. Um formulário de cadastro com campo de senha também pula o site, no lado seguro. **O motivo de login vale antes do de desafio:** uma tela de login com marcador de captcha é `exige_login`, não `bloqueio`; só a página de desafio sem sinal de login é `bloqueio` (`desafio`). **O tipo HTML é só o tipo de mídia** (a parte antes do `;`, em qualquer caixa): `text/html` ou `application/xhtml+xml`. Um parâmetro que cita HTML, como `text/plain; name="manual.html"`, não faz a resposta ser HTML: não habilita o sinal de senha e, fora de login, a resposta é `falha` (`conteudo_nao_html`).
  - Status `403`, `407`, `429`, `451`, ou marcador de desafio no corpo (`captcha`, `cf-turnstile`, `cf-challenge`, `cf-chl`, `just a moment...`) numa página com status diferente de 200 ou com menos de 16 KiB: `nao_testavel` (`bloqueio`). Um formulário com reCAPTCHA numa página maior é coletado. É uma heurística: os marcadores acima são tudo o que o harness reconhece.
- **Redirecionamento:** até 3, só para o mesmo host (cada salto passa de novo pelo `robots.txt`); outro host, IP ou esquema que não seja `http(s)` é `nao_testavel` (`redirecionamento_externo`), a não ser que o destino pareça login (`exige_login`).
- **Falhas técnicas** (`falha`, fora da decisão de coleta): erro de rede, status `4xx`/`5xx` restante (`http_<status>`), conteúdo que não é HTML, corpo acima de 2 MiB, HTML ilegível, cache corrompido.
- Cada resultado por site traz também um `detalhe` (por exemplo, `robots_http_503`, `termos_http_403`, `padrao:crawl`, `desafio`) para quem for investigar; o relatório agregado só usa os códigos `motivo`.
- **Destino público (modo `--permitir-rede-externa`):** o transporte só abre conexão com endereço público, conferido na própria conexão. O nome é resolvido uma vez, todos os endereços devolvidos são conferidos e a conexão vai para um deles, sem segunda resolução entre conferir e conectar (nada de DNS rebinding); o `Host` e o SNI/certificado seguem o nome da URL. Se **qualquer** endereço do nome for de loopback, rede privada (10/8, 172.16/12, 192.168/16, `fc00::/7`), link-local (169.254/16, `fe80::/10`), compartilhado (100.64/10), multicast, reservado, `0.0.0.0`, de documentação, IPv4 mapeado em IPv6 (`::ffff:a.b.c.d`) ou 6to4/Teredo/NAT64 com um desses, o site é `nao_testavel` (`destino_nao_publico`) e nenhuma conexão é aberta. A regra vale para `robots.txt`, termos, página e cada redirecionamento (nos termos, o motivo é `termos_bloqueados`; no `robots.txt`, o detalhe começa por `robots_`). Não há exceção no modo externo; o modo `--loopback-porta` tem a guarda própria de só falar com `127.0.0.1`.
- O harness não usa JavaScript, login nem proxy do ambiente (`trust_env=False`). Um `Location` malformado vira falha técnica (`redirecionamento_invalido`), não encerra a rodada.

## Reservas

Cada perfil tem seus titulares e suas reservas, na ordem do arquivo. A meta (`--meta`) é o número de sites **medidos** por perfil. Em cada rodada:

1. Todos os titulares são coletados (mesmo que passem da meta).
2. Cada titular pulado, isto é, `nao_testavel` por qualquer motivo da regra de coleta, é reposto pela próxima reserva do **mesmo perfil**, na ordem do arquivo. A reserva passa pela mesma reconferência. Se ela também for pulada, entra a seguinte, até a meta ou até acabarem as reservas.
3. Os sites que faltam para a meta formam o déficit, que o relatório mostra.

Reserva que não é necessária nunca é requisitada. Se a meta for maior que o número de titulares, as reservas entram para completá-la, sem substituir ninguém. Falha técnica (`falha`: erro de rede, `404` na página, HTML ilegível) não é pulo: o site conta como medido e a reserva não entra. As rodadas decidem sozinhas: se um `robots.txt` mudar entre duas rodadas, a substituição da rodada seguinte pode ser diferente.

A substituição (quem saiu, o motivo, quem entrou) é gravada em `por-site.jsonl`, fora do repositório, em linhas `registro: substituicao`. O relatório agregado só traz as contagens.

## Rodadas e métricas

Para cada perfil presente na amostra, cada número de workers e cada estado de cache (`frio`, depois `quente`), o harness roda **um processo novo** (assim CPU e memória são só daquela rodada). O cache é uma pasta por perfil e workers dentro de `--saida`; a rodada fria parte de pasta vazia e a quente reaproveita a fria. Não apaga nada. Só respostas completas de páginas de conteúdo entram no cache: uma requisição que falhou por erro de rede é repetida na rodada quente. O `robots.txt` e os termos nunca entram, e por isso a rodada quente também faz requisições.

| Campo | Definição |
| --- | --- |
| `meta`, `medidos`, `deficit` | meta do perfil; sites medidos (`coletados` + `falhas`); o que falta para a meta |
| `candidatos`, `coletados`, `nao_testaveis`, `falhas`, `motivos` | sites tentados (titulares e reservas usadas) e contagens por `status` e por código de motivo |
| `pulados`, `substituidos`, `reservas_usadas` | `nao_testaveis` por motivo; reservas que tomaram o lugar de um site pulado; reservas tentadas |
| `termos_nao_localizados` | sites medidos que seguiram sem termos (sem URL, `404` ou `410`) |
| `requisicoes`, `bytes_rede` | requisições feitas e bytes do corpo decodificado recebido (sem cabeçalhos); inclui os `robots.txt` e os termos, que a rodada quente também busca |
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
| `--saida/relatorio.json`, `relatorio.md` | métricas por perfil, workers e cache, e os sites pulados por motivo em cada perfil; sem URL nem host |
| `--saida/por-site.jsonl` | **resultado por site** (URL, papel, status, motivo, detalhe, termos, bytes, latência, valores extraídos) e **substituições** (quem saiu, motivo, quem entrou) |
| `--saida/cache/` | corpo e status das respostas, em arquivos nomeados pelo hash da URL |
| `--saida/rodadas/*/conexoes.jsonl` | no modo loopback, todo destino de conexão e se foi permitido (só nas rodadas que abrem conexão) |
| `--saida/entrada/`, `servidor-requisicoes.jsonl` | só em `sintetico`: amostra, gabarito e o que o servidor recebeu |

Se uma rodada falhar, o comando sai com 1 e deixa em `--saida` o que as rodadas anteriores já gravaram (inclusive um `por-site.jsonl` parcial); o relatório agregado só é gravado ao fim de todas as rodadas.

Tudo isso fica em `--saida`, fora do repositório. O relatório agregado e as mensagens do comando em execução normal não trazem URL nem host; o que identifica site fica em `por-site.jsonl`, `cache/` e nos arquivos de `sintetico`.

## Modo loopback e rede

No modo loopback o harness conecta só a `127.0.0.1`: a URL da amostra define o `Host`, o caminho e a chave do robots.txt e do limite, mas a conexão vai à porta informada. Além disso, cada processo de rodada instala uma guarda que recusa `connect` e `getaddrinfo` para qualquer destino que não seja `127.0.0.0/8`, `::1` ou `localhost` (soquetes Unix passam) e grava cada tentativa em `conexoes.jsonl`. Os testes provam isso pelo comando real (`tests/test_experimento_coleta_benchmark.py`) e no processo de teste, com o pytest-socket liberando só `127.0.0.1`. A prova vale para o `robots.txt` e para os termos, inclusive quando eles redirecionam para um destino externo.

## Testes

```bash
.venv/bin/pytest -q tests/test_experimento_coleta_regras.py          # robots, limite, guarda, entrada (sem o extra)
.venv/bin/pytest -q tests/test_experimento_coleta_reconferencia.py   # robots/termos, reservas, relatório (sem o extra)
.venv/bin/pytest -q tests/test_experimento_coleta_destino_publico.py # destino público no modo externo, DNS e socket falsos (sem o extra)
.venv/bin/pytest -q tests/test_experimento_coleta_recusa_http.py     # status antes do corpo, termos sem texto, login em 200 (sem o extra)
.venv/bin/pytest -q tests/test_experimento_coleta_robots_rfc.py      # equivalência de caminhos da RFC 9309 (sem o extra)
.venv/bin/pytest -q tests/test_experimento_coleta_benchmark.py       # extração e comando ponta a ponta (com o extra)
```

Só fixtures sintéticas: domínios `example.com`/`.org`/`.net`, `.test` e `.invalid`, conteúdo inventado. **Por que o terceiro arquivo fica PULADO no CI:** `tests/test_experimento_coleta_benchmark.py` começa pulando o módulo quando a variável `CI` está definida (o GitHub Actions a define), porque o comando de benchmark respeita 1 requisição por segundo por domínio e leva minutos. Antes da #170 o motivo era a falta do `extruct`, que só existia no extra opcional `experimentos`; agora o `extruct` é dependência do projeto e o CI o instala, então o pulo vem da variável `CI`. Localmente o arquivo roda pelo comando acima. Todos os outros arquivos não precisam do extra (o extrator deles é um substituto simples) e rodam no CI: eles cobrem a reconferência de robots e termos (inclusive `termos_ambiguo`), a recusa de login, as reservas, o relatório agregado, a guarda de loopback, a recusa de destino não público (sem abrir nenhuma conexão), a decisão por status antes do corpo e a equivalência de caminhos do robots; o terceiro cobre a extração e o comando ponta a ponta.

## Reverter

O laboratório não é importado por `src/`. Para remover, apague `experiments/scrapers/`, os arquivos `tests/test_experimento_coleta_*.py`, o extra `experimentos` e o item `experiments` de `pythonpath` no `pyproject.toml`, e restaure o `uv.lock` (`git revert` do commit faz tudo isso).
