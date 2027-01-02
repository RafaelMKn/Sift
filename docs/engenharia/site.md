# Conector de sites

Parte da [#38](https://github.com/RafaelMKn/Sift/issues/38): coleta e leitura dos sites das empresas, pela regra de coleta da [decisão 1](../coleta/politicas-fontes.md#decisões-registradas) (HTTPX e lxml/Extruct, sem Crawl4AI). O pacote é [`src/raio_x/site/`](../../src/raio_x/site/). Este documento descreve só o que existe no código. A seção Transporte é a parte 1 da #38 ([#169](https://github.com/RafaelMKn/Sift/issues/169)): busca da página, robots.txt, ritmo, limites e Policy Gate. A seção [Consulta avulsa de CNPJ](#consulta-avulsa-de-cnpj-brasilapi) ([#253](https://github.com/RafaelMKn/Sift/issues/253)) está no mesmo pacote e não faz parte da coleta de sites. A seção Extração é a parte 2 ([#170](https://github.com/RafaelMKn/Sift/issues/170)): os campos da página já buscada. A seção Conector é a parte 3 ([#171](https://github.com/RafaelMKn/Sift/issues/171)): junta as duas no contrato de pistas e no caminho padrão da coleta.

## Guardrails de entrada

Antes da coleta, [`avaliar_url`](../../src/raio_x/guardrails_url.py) e a [etapa offline do Lead](../../src/raio_x/guardrails_lead.py) verificam se o texto inteiro pode ser gravado em UTF-8. Um substituto Unicode isolado, mesmo em um parâmetro de rastreio ou fragmento que seria descartado, bloqueia a linha. Para esse caso, `url_bruta` recebe o marcador fixo `[URL omitida]` e os campos `url_limpa` e `dominio` ficam vazios. O marcador também é recusado se entrar de novo. Acentos e emojis válidos seguem a limpeza habitual.

Quando a codificação em UTF-8 falha ou o endereço tem formato ou porta ilegível, a decisão é `BLOQUEADA` com o motivo `URL malformada: não foi possível interpretar`. A etapa offline identifica esse motivo com `[G2]` e continua o lote. Uma URL legível em UTF-8 com porta inválida mantém o texto bruto. A migração do Beta deixa o domínio ausente nesse caso, como a web.

Na consulta avulsa, `POST /api/tarefas/consulta` remove espaços nas pontas e responde 422 se a entrada ficar vazia ou ultrapassar 2.000 caracteres. Dentro desse limite, a rota substitui o texto impossível de gravar pelo marcador antes de criar a tarefa em memória ou no SQLite. O POST responde 202 e, ao concluir, o detalhe em `GET /api/lojas/{id}` mostra a decisão `BLOQUEADA` sem acesso ao site.

## Transporte

[`transporte.py`](../../src/raio_x/site/transporte.py) busca páginas públicas de um site por HTTPX, sem login e sem navegador. Ele não extrai nada: devolve o corpo da resposta e o motivo, quando parou. Os módulos de apoio são [`robots.py`](../../src/raio_x/site/robots.py) (robots.txt, RFC 9309), [`ritmo.py`](../../src/raio_x/site/ritmo.py) (intervalo por domínio) e [`rede.py`](../../src/raio_x/site/rede.py) (conexão só com endereço público e prazo por etapa de rede) e [`corpo.py`](../../src/raio_x/site/corpo.py) (leitura do corpo com a descompressão limitada). `robots.py` e `rede.py` são cópias adaptadas de `experiments/scrapers/`: `src` não importa de `experiments`.

### Interface

```python
from raio_x.site.transporte import Limites, Transporte

with Transporte(gate, manifesto, limites=Limites()) as transporte:
    pagina = transporte.buscar("https://www.empresa.example/contato")
    imagem = transporte.buscar_subrecurso(pagina_url, "https://www.empresa.example/logo.png")
    resumo = transporte.resumo()
```

- `gate`: o `PolicyGate` de [`raio_x.pistas.politica`](../../src/raio_x/pistas/politica.py) ([contrato](pistas.md)) ou qualquer objeto com `avaliar`, `avaliar_redirect` e `avaliar_subrecurso`. O resolvedor de DNS e o guardrail de URL entram no Gate por injeção, como já descrito em [pistas](pistas.md).
- `manifesto`: o `Manifesto` do adaptador que busca; a `politica` dele é a fonte que o Gate confere (`Sites das empresas (HTTPX + lxml, Extruct)` é a que o Gate libera por padrão).
- `cliente`, `relogio`, `dormir` e `agora_utc` são injetáveis para os testes: um `httpx.Client` com `httpx.MockTransport`, um relógio monotônico falso, uma espera que só avança o relógio e a hora UTC. Sem `cliente`, o transporte cria o dele (ver "Rede"). Um cliente injetado que segue redirect sozinho é recusado, porque o redirect passaria por cima do Gate.
- `estado`, opcional: um `EstadoPorDominio` com o ritmo, os robots.txt já lidos e os domínios encerrados. Sem ele, cada transporte começa do zero. Um coletor que abre um transporte por site passa o mesmo estado a todos (com o mesmo `relogio` e `dormir`) para que voltar a um domínio não zere o intervalo nem reabra o que foi encerrado (veja a seção Conector).
- Uma instância serve a uma execução num só fluxo; ela não é segura entre threads.

`buscar` e `buscar_subrecurso` não levantam exceção por causa do site: devolvem uma `Pagina` com o `Motivo`. Levantam `TransporteInvalido` (um `ValueError`) quando o argumento não é um texto não vazio, quando a dependência passada à construção não serve e quando um `Limites` tem valor inválido. A mensagem não repete o valor recebido. URL que não vira URL válida (esquema que não é `http` ou `https`, sem host, com usuário ou senha, porta inválida, espaço ou caractere de controle, host fora do formato de nome DNS ou IPv4, inclusive IPv6 literal) volta como `Motivo.URL_INVALIDA`, sem chamar o Gate nem a rede.

### Resultado

| Campo de `Pagina` | Conteúdo |
| --- | --- |
| `url_final` | URL canônica em que a busca terminou (depois dos redirects aprovados). Fora do `repr`. |
| `status` | Status HTTP da resposta final; `None` quando nenhuma resposta chegou. |
| `status_do_encerramento` | Em `dominio_encerrado`, status HTTP que encerrou o domínio, se houve. Nos demais casos, `None`. |
| `tipo_conteudo`, `tipo_midia` | Cabeçalho `Content-Type` (até 200 caracteres) e só o tipo de mídia, em minúsculas. |
| `bytes_lidos` | Bytes do corpo da resposta final lidos até o fim ou até o limite. |
| `motivo` | `None` quando uma resposta foi entregue (qualquer status que não encerra o domínio); senão o `Motivo` de parada. |
| `detalhe` | Código estável: o motivo do Gate em `negado_pelo_gate`, o motivo que encerrou o domínio em `dominio_encerrado`. Nunca texto do site. |
| `papel` | `pagina` ou `subrecurso`. |
| `corpo` | Bytes da resposta, só em resposta 2xx. Fora do `repr`. |

`Transporte.resumo()` devolve o total de páginas, de pedidos (o robots.txt conta) e de bytes lidos, a `parada` da execução (quando algum limite da execução foi atingido), a contagem de páginas devolvidas por `Motivo` e, fora do `repr`, os domínios encerrados e a lista de resultados sem o corpo. O transporte não escreve em `logging`; nenhum campo com URL ou corpo aparece no `repr` do resultado nem na mensagem de uma exceção.

| `Motivo` | Quando |
| --- | --- |
| `url_invalida`, `redirect_invalido` | URL pedida, ou destino de redirect, que não é utilizável. |
| `negado_pelo_gate` | O Policy Gate negou (`avaliar`, `avaliar_redirect` ou `avaliar_subrecurso`) ou respondeu algo que não é uma aprovação explícita. |
| `robots_proibe` | O robots.txt proíbe o caminho para o agente `sift`. |
| `robots_inacessivel` | robots.txt com status 5xx (ou 3xx sem destino utilizável, ou redirect em laço): proibido, e o domínio é encerrado. |
| `crawl_delay_invalido`, `crawl_delay_acima_do_teto` | `Crawl-delay` que não é um número finito e não negativo, ou acima de `crawl_delay_max_s`: o domínio é encerrado. |
| `exige_login` | Status 401 (encerra o domínio, sem ler o corpo) ou redirect para um caminho de login (só a busca). |
| `bloqueio` | Status 403, 407 ou 451: encerra o domínio, mesmo que o corpo estoure o limite, falhe na leitura ou traga marcador de desafio. |
| `desafio` | Captcha ou página de desafio numa resposta que não é de recusa: encerra o domínio. |
| `retry_after_invalido`, `retry_after_acima_do_teto`, `limite_429` | 429 sem `Retry-After` legível, com espera acima do teto, ou um segundo 429 depois de esperar: encerram o domínio. |
| `dominio_encerrado` | Pedido a um domínio já encerrado; nada é enviado. |
| `redirects_demais` | Mais de `max_redirects` saltos. |
| `destino_nao_publico` | O nome resolveu para endereço fora da internet pública: encerra o domínio. |
| `erro_de_rede` | Falha de conexão ou de leitura que não é tempo esgotado. |
| `corpo_ilegivel` | Corpo com `Content-Encoding` que não é `gzip` nem `deflate` (ou uma lista deles), ou fluxo comprimido corrompido ou incompleto. Não encerra o domínio. |
| `limite_paginas_host`, `limite_subrecursos_host`, `limite_bytes_pagina`, `limite_tempo_pagina` | Limite por host ou por página (a execução segue). |
| `limite_paginas_execucao`, `limite_bytes_execucao`, `limite_tempo_execucao` | Limite da execução: o transporte para e não faz mais nenhum pedido. |

"Encerrar o domínio" quer dizer que todo pedido seguinte ao mesmo domínio registrável (`www.empresa.example` e `loja.empresa.example` contam como `empresa.example`) volta com `dominio_encerrado`, sem nenhum pedido.

### Ordem de cada busca

1. Limites da execução (parada anterior, bytes, tempo). Parado, devolve o motivo sem pedir nada.
2. URL canônica (`url_canonica` de `raio_x.empresas`: esquema e host em minúsculas, sem fragmento).
3. Domínio encerrado e limite de páginas (ou de sub-recursos) do host.
4. Policy Gate: `avaliar` para a página, com uma `Action` (`buscar_pagina`) e uma `Clue` semente sobre a URL; `avaliar_subrecurso(pagina, url)` para o sub-recurso. Negado não busca, nem o robots.txt.
5. robots.txt da origem (esquema, host e porta), lido uma vez por origem; o pedido dele também passa por `avaliar_subrecurso` e pelo ritmo.
6. Ritmo do domínio, pedido `GET` e leitura do corpo com os limites de bytes e tempo.
7. Em redirect (301, 302, 303, 307, 308 com `Location`): destino canônico, `avaliar_redirect(atual, destino)` a cada salto e, aprovado, os passos 5 e 6 de novo para o destino. O destino negado não é buscado. `Location` que não se interpreta também não é pedido: a busca volta como `redirect_invalido` ou, quando o próprio `httpx` recusa a resposta, `erro_de_rede`.
8. Depois de um 429, o pedido espera o `Retry-After` (ritmo do domínio), consulta o Gate de novo e só então é reenviado (`avaliar`, `avaliar_redirect` ou `avaliar_subrecurso`, o que valeu para ele; também no robots.txt). A decisão vale para o instante do envio, não para o da primeira tentativa, e o intervalo do pedido seguinte do domínio conta desse envio, não do fim da espera (o Gate pode demorar). Negado, não é reenviado.
9. Em toda consulta ao Gate (passos 4, 5, 7 e 8), o prazo da execução é conferido assim que ela responde e antes de a decisão ser lida: se venceu enquanto o Gate trabalhava, o motivo é `limite_tempo_execucao`, aprovada ou negada a decisão, e nada é enviado.

### robots.txt

RFC 9309: grupos por `User-agent`, regra mais longa vence, empate libera, `*` e `$`, comparação por octetos UTF-8 normalizados. O casamento de `*` e `$` é feito sem motor de regex, por busca dos trechos literais, com custo proporcional ao tamanho do padrão e do caminho (as regras vêm do site). O `Crawl-delay` e outras chaves que não são do protocolo não mudam o agrupamento: uma linha dessas entre dois `User-agent` não separa os grupos, e o atraso vale para o grupo inteiro. Um robots.txt com mais de 500 KiB não é lido: a busca volta com `limite_bytes_pagina` e não pede a página. Resposta 2xx é lida; qualquer outro 4xx (404, 410...) vale como "sem robots.txt" e libera tudo; 5xx e redirect sem saída proíbem e encerram o domínio; 401, 403, 407 e 451 encerram o domínio, como em qualquer pedido. Erro de rede ao buscar o robots.txt não busca a página (`erro_de_rede`) e a próxima busca tenta de novo. O agente é `sift` (`User-Agent: Sift/0.1`).

### Ritmo e Crawl-delay

No máximo 1 pedido por segundo por domínio registrável, ou o `Crawl-delay` do robots.txt, se maior: o intervalo é medido entre os **inícios** de dois pedidos (robots.txt, páginas, redirects e sub-recursos contam). Tempo que o chamador já gastou conta para o intervalo. O `Crawl-delay` é lido do robots.txt de cada origem e vale para o domínio todo dali em diante. Um `Crawl-delay` acima de `crawl_delay_max_s` encerra o domínio em vez de ser encurtado.

### Limites

`Limites` é validado na criação (inteiros e segundos positivos; `max_redirects` aceita 0).

| Campo | Padrão | Efeito |
| --- | --- | --- |
| `max_paginas_por_host` | 10 | Páginas com ao menos um pedido por domínio. Robots.txt, página negada e página proibida não contam. |
| `max_subrecursos_por_host` | 20 | O mesmo, para sub-recursos. |
| `max_paginas_por_execucao` | 100 | Páginas da execução. |
| `max_bytes_por_pagina` | 2 MiB | Vale para os bytes transferidos e para os bytes depois de descomprimir (a expansão é feita em passos de 64 KiB, então uma bomba de compressão não é alocada de uma vez). Passou, a leitura para e a página volta sem corpo (`limite_bytes_pagina`). Um `Content-Length` acima do limite nem lê o corpo. |
| `max_bytes_por_execucao` | 50 MiB | Soma dos corpos lidos, robots.txt incluído. Cada resposta debita o maior entre os bytes transferidos e os expandidos, também quando a leitura é interrompida. |
| `tempo_por_pagina_s` | 10 | Tempo de cada resposta (resolução de DNS, conexão, cabeçalhos e corpo), sem contar a espera do ritmo. Também é o tempo limite do socket do cliente próprio. |
| `tempo_por_execucao_s` | 300 | Tempo desde a criação do transporte, com as esperas do ritmo e do 429. Um pedido cuja espera já passaria do limite não sai. Cada pedido leva o menor entre o que resta à página e o que resta à execução (ver "Rede"). |
| `max_redirects` | 5 | Saltos por busca; o mesmo vale para o robots.txt. |
| `crawl_delay_max_s` | 30 | Teto do `Crawl-delay` aceito. |
| `retry_after_max_s` | 30 | Teto do `Retry-After` aceito. |

### Bloqueios

- **403, 407 e 451** (`bloqueio`) e **401** (`exige_login`) encerram o domínio só pelo status: o corpo nem é lido, então um corpo grande, que falha na leitura ou que traz marcador de captcha não muda o motivo nem deixa o domínio aberto (vale também para o robots.txt). **Captcha ou página de desafio** (`desafio`), numa resposta que não é de recusa, também encerra o domínio. Desafio é um marcador (`captcha`, `cf-turnstile`, `cf-challenge`, `cf-chl`, `just a moment...`) no corpo de uma resposta HTML (ou sem tipo) que não é 200 ou que tem menos de 16 KiB; é uma heurística, e uma página pequena que só cita captcha também encerra o domínio. O transporte não tenta resolver nem contornar o desafio.
- **429**: o `Retry-After` (segundos inteiros ou data HTTP) é respeitado. Ausente ou ilegível, encerra o domínio; acima de `retry_after_max_s`, encerra sem esperar; dentro do teto, o ritmo do domínio só libera o pedido depois dessa espera e a busca tenta **uma** vez mais, depois da espera e de consultar o Policy Gate de novo. Um segundo 429 encerra o domínio (`limite_429`).
- **Redirect para tela de login** (caminho com `login`, `signin`, `entrar`, `auth`, `sso` e parecidos) volta como `exige_login` e não é buscado; o domínio segue aberto. O transporte não detecta formulário de senha numa página 200.

### Rede

Sem `cliente`, o transporte usa um `httpx.Client` de [`rede.py`](../../src/raio_x/site/rede.py): sem redirect automático, sem proxy nem variável de ambiente, sem HTTP/2, e o jar de cookies é limpo depois de cada pedido (não há sessão). A conexão só abre para endereço público: o nome é resolvido **uma** vez na hora de conectar, todos os endereços devolvidos são conferidos com `endereco_publico` do Policy Gate, um endereço interno recusa o nome inteiro (`destino_nao_publico`) e a conexão vai para o endereço conferido, com o nome da URL no `Host` e no SNI. É a defesa contra DNS rebinding que o Gate delega ao conector ([pistas](pistas.md)). Num `cliente` injetado, essa conferência não existe: ela é do transporte do cliente.

O prazo vale em cada etapa que espera a rede. Cada pedido recebe o menor entre o tempo que resta à página e o que resta à execução: o httpx o recebe como `timeout` do pedido e, no cliente próprio, um `Prazo` o aplica também à resolução de DNS, à conexão (cada endereço do fallback gasta do mesmo saldo e, sem saldo, o próximo nem é tentado), ao TLS, à leitura e à escrita. Prazo esgotado na rede volta com o motivo do prazo que acabou (`limite_tempo_execucao`, se a execução passou do limite; senão `limite_tempo_pagina`). A resolução do sistema não se interrompe: ela roda num fio `daemon` à parte e, passado o prazo, a busca segue sem esperar por ela. O fio continua contando no limite compartilhado de `MAX_RESOLUCOES_PENDENTES` (4) resoluções em andamento no processo, até o sistema responder: com o limite esgotado, a conexão é recusada na hora, sem criar fio novo (volta como tempo esgotado), e um nome que trava não segura o encerramento do processo. O DNS que o próprio Policy Gate faz para decidir não passa por aqui: quem monta o Gate com um resolvedor sob o prazo da execução é o conector (seção Conector), com `restante_da_execucao()` e `rede.resolver_no_prazo`. Num `cliente` injetado só vale o `timeout` do pedido.

O pedido anuncia `Accept-Encoding: gzip, deflate`, e o corpo é lido dos bytes transferidos e expandido por [`corpo.py`](../../src/raio_x/site/corpo.py) em passos pequenos. Um `gzip` de vários membros é lido até o fim e o corpo é a concatenação deles. Outra codificação, uma lista delas, um fluxo corrompido ou incompleto, ou dados que sobram depois do fim do fluxo (e não são outro membro `gzip` válido) voltam como `corpo_ilegivel`, na página e no robots.txt.

### O que o transporte não faz

- Não lê os termos de uso do site: o Beta não os lê, e respeitá-los é responsabilidade do operador ([#189](https://github.com/RafaelMKn/Sift/issues/189)).
- Não renderiza JavaScript (a coleta do Beta é só HTTP, [#172](https://github.com/RafaelMKn/Sift/issues/172)), não extrai campos, não guarda cache e não segue links.
- Não aceita IPv6 literal na URL (`url_invalida`).
- Não decodifica `br`, `zstd` nem várias codificações empilhadas (`corpo_ilegivel`).
- Não configura o logger `httpx`: se alguém ligar o nível INFO dele, o próprio `httpx` registra a URL de cada pedido.
- O tempo da execução e o do ritmo usam o relógio monotônico injetado; só o `Retry-After` em data HTTP usa a hora UTC injetada.

### Verificação do transporte

```bash
uv run pytest tests/site/test_transporte_robots.py tests/site/test_transporte_robots_rfc.py \
  tests/site/test_transporte_ritmo.py tests/site/test_transporte_gate.py \
  tests/site/test_transporte_bloqueios.py tests/site/test_transporte_limites.py \
  tests/site/test_transporte_entrada.py tests/site/test_transporte_rede.py \
  tests/site/test_transporte_prazo.py
```

Os testes rodam sem rede (`pytest-socket` bloqueia o socket e o DNS): o servidor é um `httpx.MockTransport`, o relógio e a espera são falsos e os domínios são `example.com`, `example.org` e `example.net`. Cada critério da #169 tem o seu arquivo: robots.txt e `Crawl-delay` (`test_transporte_robots*.py`), ritmo (`test_transporte_ritmo.py`), Gate em redirect e sub-recurso (`test_transporte_gate.py`), 403, captcha e 429 (`test_transporte_bloqueios.py`), limites, bomba de compressão e prazo restante (`test_transporte_limites.py`, `test_transporte_prazo.py`) e ausência de rede (`test_transporte_rede.py`).

## Extração

Issue [#170](https://github.com/RafaelMKn/Sift/issues/170), parte 2 da #38. [`extracao.py`](../../src/raio_x/site/extracao.py) recebe a URL e o HTML de uma página já buscada e devolve os campos extraídos, cada um com a origem. Não usa IA, e `extracao.py` não importa diretamente biblioteca de rede, de processo nem de banco (os módulos do transporte, acima, falam com a rede por definição): o teste [`test_extracao_sem_ia.py`](../../tests/site/test_extracao_sem_ia.py) confere os imports do pacote e roda a extração com `anthropic`, `openai` e `raio_x.provedores_ia` indisponíveis.

### Interface

```python
from raio_x.site.extracao import extrair

dados = extrair("https://www.empresa.example/", html)  # DadosDoSite
```

| Tipo | Campos |
| --- | --- |
| `DadosDoSite` | `url` e uma tupla de `Campo` por campo extraído (tabela abaixo). Campo não encontrado é a tupla vazia, sem valor inventado no lugar. |
| `Campo` | `valor`, `origem` e `rotulo` (só no JSON-LD: `Tipo.propriedade`; vazio nos demais). |
| `Origem` | `url` da página (sem fragmento), `seletor` do ponto de onde o valor saiu e `trecho` (contexto em memória de até 160 caracteres, centrado no contato ou CNPJ quando a frase é longa). |
| `ExtracaoInvalida` | `ErroSift` e `ValueError`. A mensagem é fixa e não repete a URL nem o HTML recebidos. |

`extrair` recusa com `ExtracaoInvalida` (sem tentar corrigir) a URL que não for `http` ou `https` com host, a que tiver usuário, senha ou porta inválida, a que passar de 2.048 caracteres ou tiver espaço ou caractere de controle, o HTML que não for texto, estiver vazio ou passar de 2.000.000 caracteres e o HTML que o lxml não consegue ler. Ela é determinística: a mesma entrada dá o mesmo resultado.

### Campos

| Campo | De onde sai | Regra |
| --- | --- | --- |
| `json_ld` | Blocos `script[type="application/ld+json"]`, lidos pelo Extruct um a um | Só `@type` e as propriedades `name`, `legalName`, `url`, `sameAs`, `telephone`, `email` e `taxID`, em objetos com `@type` (inclusive aninhados, até 8 níveis). Valor que não é texto, tem `<` ou `>` ou tem caractere de controle é descartado. `url` e `sameAs` só ficam se forem URL `http` ou `https`. Bloco ilegível é ignorado e os demais seguem. No máximo 60 campos. |
| `declarados` | `legalName`, `address` e `description` de objetos JSON-LD | Cada item traz a `propriedade`, o `Campo` e todos os `@type` do objeto. Os três vêm só do objeto do topo do bloco ou membro do `@graph` dele, que não seja de pessoa (`Person`, `Patient`, `Physician`, `IndividualPhysician`, sem diferenciar maiúsculas) e que passe no filtro de [outra organização](#outra-organização-na-mesma-página). `legalName` de objeto que o limite de 60 campos de `json_ld` cortou não sai. Em razão social, endereço e descrição, CPF sai mascarado. O endereço sai de um objeto `PostalAddress` (ou sem `@type`), com as partes presentes em `streetAddress`, `addressLocality`, `addressRegion`, `postalCode` e `addressCountry`, nessa ordem, separadas por vírgula; o contexto usa a parte mais longa e o recorte da Evidence inclui o endereço completo. Texto, endereço montado e descrição com mais de 300 caracteres ou com marcação ficam fora. No máximo 20 endereços e 20 descrições. |
| `citados` | Os mesmos três, da organização sem `url` que outro objeto cita por `@id` | Pode ser a empresa do site ou outra. Não entra em `declarados`; quem propõe o valor usa para registrar o descarte. |
| `nomes_de_pessoa` | `name` e `legalName` de objetos JSON-LD de pessoa | Em `casefold`, para quem propõe razão social descartar o nome igual. |
| `cnpjs` | Texto visível e `taxID` do JSON-LD | Candidato com 14 dígitos, com ou sem pontuação, que não faz parte de um número maior. Só fica o que passa por `raio_x.empresas.normalizar_cnpj` (dígitos verificadores conferidos); o valor sai com 14 dígitos. |
| `servicos` | Itens de lista (`li`) sob um título como "Serviços", "Nossos serviços", "O que fazemos", "Soluções", "Áreas de atuação" ou "Especialidades", itens de uma seção com `id` `servicos`, `services` ou `solucoes`, e o `name` de objetos JSON-LD do tipo `Service` | Texto de até 120 caracteres, sem marcação. No máximo 20. |
| `links_institucionais` | `a[href]` | Link absoluto `http(s)` do mesmo host da página (sem `www.`) cujo caminho ou texto seja uma página como sobre, quem somos, contato, fale conosco, serviços, equipe, privacidade ou termos. No máximo 20. |
| `links_agregadores` | `a[href]` | Link absoluto `http(s)` para um agregador ou diretório da lista fixa em `_AGREGADORES` (por exemplo `linktr.ee`, `guiamais.com.br`, `reclameaqui.com.br`) ou para o Google Maps. Redes sociais não entram. No máximo 20. |
| `emails` | Texto visível, `mailto:` e `email` do JSON-LD | Validação de `raio_x.contatos.extrair_contatos` (descarta, por exemplo, nome de imagem e domínio de exemplo). Valor em minúsculas. |
| `telefones` | Texto visível, `tel:` e `telephone` do JSON-LD | Validação de `extrair_contatos`. O valor sai em E.164 sem o `+` (`552133334444`); 0800 sai como veio. |
| `whatsapps` | Link com número escrito pelo site e texto que declara o número | Veja abaixo. |

### Outra organização na mesma página

Vale para razão social, endereço, descrição e os contatos e identificadores propostos pelo JSON-LD. O domínio comparado é o registrável (lista de sufixos públicos), então `www` e outros subdomínios do site valem. Endereço IP é comparado inteiro.

1. Se algum nó de organização do topo (e não de pessoa) declara `url` deste domínio, só ele é lido, junto com os nós de mesmo `@id`. `url` relativa conta como deste site.
2. Senão, fica fora o nó de outro site e o nó cujo `@id` outro nó cita por dentro (`organizer`, `hiringOrganization`, `itemReviewed`, `parentOrganization` e qualquer outra propriedade).

Nó de outro site é o que declara `url` só de outros domínios, inclusive escrita sem `https://`, ou que, sem `url`, tem `@id` absoluto de outro domínio.

`url` em forma incomum não prova de quem é o nó, então não conta como deste site, e o nó que só tem `url` assim fica fora:

- esquema que não é `http` nem `https` (`ftp:`, `mailto:`, `javascript:`);
- barra invertida em qualquer ponto;
- `http:` ou `https:` sem as duas barras, ou sem host depois delas;
- endereço sem esquema seguido direto de consulta ou âncora (`empresa.example?x`, `empresa.example#x`);
- começo com ponto que não é host nem arquivo, porta vazia, não numérica ou acima de 65535 e URL ilegível ou acima de 2.048 caracteres;
- valor que não é texto, como um objeto com `@id`.

`url` nula, vazia ou só com espaços vale como ausente. Continuam deste site `https://`, `//host`, host sem esquema (com caminho ou não), subdomínio e caminho relativo (`/`, `sobre`, `sobre.html`, `?x`, `#org`).

Uma organização sem `url` que outro nó cita por `@id` (por exemplo, `WebSite.publisher`) pode ser a própria empresa. Se ficou de fora e o identificador não aponta para outro site, os dados dela saem em `citados` e o descarte usa `organizacao_citada`, mesmo quando outra organização declara a URL do site.

**Limite aceito:** um nó de outra organização no topo, sem `url` nem `@id` e sem que a empresa declare a `url` do site, não se distingue da própria empresa e é lido. Duas organizações assim deixam os Claims `conflitante`.

Cada campo guarda, no máximo, `raio_x.contatos.LIMITE` valores (5) quando vem de contatos ou de CNPJ, sem repetição. Vale a primeira ocorrência, com o JSON-LD antes do corpo da página.

Para propor Claims, `campos_da_empresa` exclui `cnpjs_alheios` e usa os contatos e
`perfis_json` dos nós selecionados. A decisão de domínio continua vendo os demais
CNPJs. A proposta prefere a organização e, entre dois achados de telefone, o link ao
texto. O campo `descartes_contato` traz pares de campo e código, sem valor.
Rótulo de CPF e grafia de CPF são motivos para não tratar o número como telefone.
No texto solto, onze dígitos contíguos exigem indicação de telefone, salvo 0800.

Na extração de contatos, onze dígitos seguidos com verificadores de CPF válidos e
rótulo de CPF associado não geram telefone nem link de WhatsApp. A conferência
ocorre antes de retirar o zero inicial de um possível fixo. Sem o rótulo, a
coincidência dos verificadores não elimina um celular. Um CPF pontuado entre o
rótulo e outro número separa os dois. Uma menção ao CPF em outra frase
ou antes de um novo rótulo de telefone não descarta o contato comercial.

### WhatsApp declarado

Só entra o número que o próprio site escreveu:

- link `https://wa.me/<número>` (o caminho é só o número, com `+` opcional) ou `https://api.whatsapp.com/send?phone=<número>` (também em `web.whatsapp.com` e `whatsapp.com`), em que o número passa na validação de `extrair_contatos`;
- texto em que um número de telefone aparece logo depois da palavra "WhatsApp", "Zap" ou "WPP" (até 25 caracteres sem dígito entre elas). Vale o primeiro número depois da palavra; 0800 não conta.

Em links de WhatsApp e `tel:`, um número diferente no texto da âncora impede usar tanto o rótulo quanto o destino como prova desse link. Uma declaração independente em outro bloco continua válida.

Link `wa.me` sem número (botão de compartilhar, `wa.me/?text=`, `wa.me/message/…`, `wa.me/qr/…`), link da API sem `phone` e número inválido não viram WhatsApp. Esta extração também não deduz WhatsApp de um telefone comum: o campo `whatsapp` que `extrair_contatos` monta para todo telefone brasileiro não é usado aqui. Um telefone escrito sem a palavra WhatsApp fica só em `telefones`.

### Sanitização e HTML hostil

O JSON-LD é lido primeiro, do HTML como veio, e o `id` das seções de serviços (`servicos`, `services`, `solucoes`) é anotado nessa mesma etapa, porque a limpeza descarta o atributo. Depois a árvore passa por `lxml.html.clean.Cleaner`, que remove `script`, `style`, comentários, instruções de processamento, `iframe`, `object`, `embed`, formulários, `svg`, `math`, `template`, `noscript`, `meta` e `link`, todo atributo que não seja `href` (inclusive `on*`, `title`, `alt` e `data-*`) e o `href` com `javascript:`. O texto, os `mailto:`, os `tel:` e os links saem só da árvore limpa. A fixture [`pagina_hostil.html`](../../tests/site/fixtures/pagina_hostil.html) esconde e-mail, telefone, CNPJ e link do WhatsApp nesses lugares, e [`test_extracao_hostil.py`](../../tests/site/test_extracao_hostil.py) prova que nada disso chega aos campos.

`raio_x.sanitizacao` extrai o objeto JSON de uma resposta de modelo e não trata HTML, por isso não é usado nesta extração.

O texto que o próprio HTML mostra continua sendo texto do site: se a página exibir um e-mail como texto de código, ele é lido como texto visível.

### Camada e dependências

`site` está na mesma camada de Domínio de `contatos` no [`.importlinter`](../../.importlinter) (veja [arquitetura das camadas](arquitetura-camadas.md)): importa `raio_x.contatos`, `raio_x.empresas` e `raio_x.erros`. É uma entrada nova na linha de camada, sem exceção. Os módulos novos estão em [`qualidade/mypy-estritos.txt`](../../qualidade/mypy-estritos.txt) e `extruct` e `lxml` entram em `mypy.ini` com `ignore_missing_imports`, porque não distribuem tipos.

`extruct`, `lxml`, `lxml-html-clean` e `pyparsing` passaram do extra opcional `experimentos` para as dependências do projeto, com as versões já fixadas no extra, exceto `lxml-html-clean`, que subiu de 0.4.7 para 0.4.8 por causa de avisos de segurança do mantenedor da biblioteca corrigidos nessa versão (o extra continua declarado e usa a mesma versão). Com isso o CI os instala, e o benchmark de coleta de `experiments/scrapers`, que leva minutos, passou a se pular quando a variável `CI` está definida (veja o [README do laboratório](../../experiments/scrapers/README.md)).

### Fora desta parte

Não feito no código:

- buscar a página, respeitar robots.txt e limitar requisições: é o transporte (seção Transporte acima, parte 1 da #38), que não lê os termos de uso do site;
- links de redes sociais e perfis de plataforma;
- gravar os campos, ligá-los ao pipeline ou ao grafo de pistas e transformá-los em Evidência;
- decidir se um site pode ser lido (Policy Gate, [`pistas`](../../src/raio_x/pistas/politica.py)).

### Verificação

```bash
.venv/bin/pytest -q tests/site
bash verificar.d/py-mypy.sh
bash verificar.d/py-importlinter.sh
```

As fixtures e os testes usam domínios reservados (`.example`). Os hosts que o código reconhece pelo nome (`wa.me`, `api.whatsapp.com`, `web.whatsapp.com`, `linktr.ee`, `guiamais.com.br` e `instagram.com`) aparecem nos testes que provam essa classificação; os de agregadores e do `web.whatsapp.com` ficam em [`test_extracao_hosts_reais.py`](../../tests/site/test_extracao_hosts_reais.py), e as exceções à checagem de domínios estão em [`dominios_excecoes.txt`](../../tests/engenharia/dominios_excecoes.txt). Como essa lista vale para todo `tests/`, [`test_hosts_reais_so_no_modulo_proprio.py`](../../tests/site/test_hosts_reais_so_no_modulo_proprio.py) falha se `linktr.ee`, `guiamais.com.br` ou `web.whatsapp.com` aparecer em outro arquivo de `tests/`. Os CNPJs são sintéticos gerados por `cnpj_sintetico` de [`tests/catalogo_sintetico.py`](../../tests/catalogo_sintetico.py); o teste de cada campo confere que o CNPJ escrito na fixture é o gerado.

## Conector

[`conector.py`](../../src/raio_x/site/conector.py) liga o transporte e a extração ao contrato de [pistas](pistas.md) e ao caminho padrão da coleta (`python -m raio_x.coleta`, o comando `coletar` e a web), que substituiu o Crawl4AI. O manifesto está em [`manifesto.py`](../../src/raio_x/site/manifesto.py) e o texto da página em markdown, em [`texto.py`](../../src/raio_x/site/texto.py). Sem IA, sem navegador e sem rede própria: tudo passa pelo transporte.

### Interface

- `abrir_transporte(limites=None, *, cliente, relogio, dormir, resolvedor_dns, guardrail_url, rede, estado)` monta o Policy Gate e o transporte de uma execução. `estado` é um `EstadoPorDominio` (ritmo, robots.txt lidos e domínios encerrados) que o coletor passa a vários transportes; sem ele, cada transporte começa do zero. `guardrail_url` é o `avaliar_url` real por padrão.
- `ConectorSite(transporte)` é o adaptador de pistas: `manifesto` (`leitor_site`, aceita `dominio`, emite `cnpj`, capacidade `ler_site`, custo 2, limite 10, política "Sites das empresas (HTTPX + lxml, Extruct)") e `executar(acao) -> Result`. Uma ação de outro adaptador, outra capacidade ou outro tipo de nó levanta `PistaInvalida`. O resultado traz uma aresta `DECLARA` de domínio para cada CNPJ válido encontrado na página, com a origem e a Evidência (`site:` mais 24 caracteres do SHA-256 do texto), sem repetir o nó. Se o site não respondeu, volta sem arestas e com `falha` (seção "Falha da fonte"). O manifesto declara `servidor_por_recurso`: cada domínio é um servidor.
- `ConectorSite.resolver_dominio_oficial(candidatos, *, cnpj, dominios_do_catalogo)` lê os candidatos (no máximo 5, `ValueError` acima) e devolve a decisão abaixo.
- `BuscadorSite` é o buscador do caminho padrão: contexto síncrono e chamável `buscar(url) -> dict`, no formato de hoje da coleta.
- `ler_site(transporte, url) -> LeituraDoSite` busca as páginas; `pagina_do_site(pagina) -> PaginaDoSite` só transforma uma `Pagina` já recebida em texto e campos, sem buscar; `falha_da_leitura(leitura)` diz se o site respondeu. Quem lê com `ler_site` e monta o próprio `Result` passa a ele essa falha.
- **Charset.** A página é lida no `charset` do cabeçalho, com byte inválido trocado por `�`. Sem charset, com um desconhecido ou com um que não é de texto (`hex`, `zlib`, `undefined`, `punycode`), vale UTF-8: um valor errado nele não derruba a leitura nem conta como falha.

### Falha da fonte (#275)

`falha_da_leitura` devolve um código de [`FalhaDaFonte`](pistas.md#falha-da-fonte-275) quando nenhuma página respondeu. As prioritárias só são buscadas depois de a inicial ser lida, então na prática quem decide é a inicial. A primeira linha que vale decide:

| O que o transporte devolveu | `falha` |
| --- | --- |
| `desafio`, mesmo com status 5xx | nenhuma: o site respondeu e recusou o robô |
| Status 500 a 599, na página ou no robots.txt | `erro_do_servidor` |
| `negado_pelo_gate` com `dns_nao_resolveu` | `nome_nao_resolvido` |
| `dominio_encerrado` | `limite_de_requisicoes` para 429, `erro_do_servidor` para `robots_inacessivel` com status anterior de 500 a 599, nenhuma para os outros |
| `limite_tempo_pagina` | `tempo_esgotado` |
| `erro_de_rede` | `conexao_recusada` |
| `limite_429`, `retry_after_invalido`, `retry_after_acima_do_teto` | `limite_de_requisicoes` |
| Qualquer outro: página entregue com outro status (200 sem pista, 404), `robots_proibe`, outra recusa do Gate, `bloqueio`, `exige_login`, redirect inválido, corpo ilegível, limites de páginas, de bytes ou de tempo da execução | nenhuma |

- **`conexao_recusada` é o código de toda queda de conexão**: recusada, cortada no meio, TLS inválido e nome que resolveu no Gate e deixou de resolver na conexão. O transporte junta tudo em `erro_de_rede`.
- **`nome_nao_resolvido` cobre também o destino de um redirect**, porque o transporte não diz qual dos nomes falhou.
- **`limite_tempo_execucao` não conta** porque o prazo é da execução inteira, e outros sites podem tê-lo gasto.
- **Duas ações no mesmo domínio.** Se o robots.txt redireciona em laço ou sem destino, nenhuma das ações conta como falha. Se devolve 503, as duas contam. A segunda ação usa o estado guardado por domínio e não faz novo pedido. Por isso, `status` fica vazio e o código anterior vem em `status_do_encerramento`.
- `BuscadorSite` e `resolver_dominio_oficial` não usam a falha e não mudaram.

### Pista opcional de agregador

Para uma investigação, crie `VinculoAgregador(dominio, pagina, evidencia_permitida)`
e passe-o a `ConectorSite(transporte, agregador=vinculo)`. Os dois nós são o
`dominio` de origem e a `url_canonica` da página já delimitada para o alvo.
Só o manifesto dessa instância acrescenta `url_canonica` a `emits`. A política,
o custo, os limites e as arestas de CNPJ continuam os mesmos.

No escopo padrão, o domínio da ação precisa coincidir com o do vínculo.
O conector procura a página em `DadosDoSite.links_agregadores` da inicial
e das prioritárias. Considera HTML lido com HTTP 200, sem necessidade de
renderização e com o mesmo host após redirecionamentos (ignorando `www.`).
Compara o destino como `Node`, sem fragmento e com o host normalizado.
Caminho e consulta fazem parte da comparação.
Um link cujo endereço não pode ser normalizado (por exemplo, host com rótulo
vazio ou com mais de 63 caracteres) é tratado como diferente do destino, e a
comparação segue para o próximo.

Mesmo com repetições, o conector chama `evidencia_permitida(origem, destino)`
uma vez por execução que encontrou o par. A origem identifica o leitor, a
fonte e o domínio consultado. Com uma `EvidenciaRef` permitida, acrescenta
uma aresta `LINKS_TO` sem afirmar identidade. Com `None`, mantém apenas os
CNPJs. Uma referência inválida ou exceção na leitura ou verificação gera
`ResultadoInvalido` sem resposta bruta nem resultado parcial.

O [teste do ciclo](../../tests/site/test_site_agregador.py) usa nomes
reservados na lista do extrator e HTML em memória. A [política de acesso](../coleta/busca-e-agregadores.md#onde-parar-no-caminho-entre-site-e-agregador)
continua a cargo do Policy Gate.

### Páginas lidas

A página inicial (a URL pedida) e, a partir dos links dela, uma página de cada categoria: sobre, serviços, contato e agendamento, nessa ordem. A categoria vem do texto do link ou de um segmento do caminho (sem acento, sem maiúsculas); só vale o mesmo site (mesmo host, ignorando `www`). Cada página passa pelo transporte, com robots.txt, ritmo e os limites da seção Transporte. Uma página que falha não derruba as outras. Página inicial dependente de JavaScript não segue para as demais. Um link que não se interpreta (por exemplo, colchete sem fechamento) é ignorado como link: o texto da âncora fica na página e o resto é lido normalmente ([#274](https://github.com/RafaelMKn/Sift/issues/274)).

### Domínio oficial

`decidir_dominio_oficial` não escolhe entre iguais. Os indícios de cada domínio candidato são: veio do catálogo (`catalogo`), o JSON-LD da página o declara como `url` (`json_ld`), o CNPJ da empresa aparece na página, no texto ou no `taxID` do JSON-LD (`cnpj_na_pagina`), ou a página mostra o CNPJ de outra empresa (`cnpj_divergente`, que descarta o candidato). Só `cnpj_na_pagina` é prova de identidade. O resultado é `OFICIAL`, `REVISAO_HUMANA` ou `SEM_EVIDENCIA`, com o motivo:

| Situação | Motivo | Quando |
| --- | --- | --- |
| `OFICIAL` | `cnpj_na_pagina` | só um domínio mostra o CNPJ e o catálogo não aponta outro |
| `OFICIAL` | `unico_candidato_declarado` | sem CNPJ na página, um só candidato válido, declarado pelo catálogo ou pelo JSON-LD |
| `REVISAO_HUMANA` | `mais_de_um_dominio_com_o_cnpj` | mais de um domínio mostra o CNPJ |
| `REVISAO_HUMANA` | `evidencias_apontam_dominios_diferentes` | um domínio mostra o CNPJ e o catálogo aponta outro |
| `REVISAO_HUMANA` | `candidatos_ambiguos`, `candidatos_sem_evidencia` | dois ou mais candidatos válidos, sem CNPJ que desempate |
| `REVISAO_HUMANA` | `cnpj_divergente` | todos os candidatos mostram o CNPJ de outra empresa |
| `SEM_EVIDENCIA` | `sem_candidato`, `sem_evidencia` | nenhum candidato, ou um só, sem nenhum indício |

Domínio ambíguo vai para revisão humana: a decisão não escolhe um deles.

### Policy Gate sob o prazo da execução

O Gate é montado com `ResolvedorNoPrazo`: a resolução de DNS da autorização usa o saldo que resta à execução (`Transporte.restante_da_execucao()`), o mesmo fio `daemon` e o mesmo limite compartilhado de `MAX_RESOLUCOES_PENDENTES` do transporte (`rede.resolver_no_prazo`). Prazo esgotado ou limite cheio viram `OSError` (o Gate nega com `dns_nao_resolveu`). Se o prazo da execução já acabou, o transporte termina a busca com `limite_tempo_execucao`, sem esperar a resolução; com o limite de resoluções cheio e prazo ainda sobrando, a página volta com `negado_pelo_gate: dns_nao_resolveu`.

### Formato da coleta

`BuscadorSite` devolve as chaves de hoje (`status`, `url_final`, `evidencia_loja`, `markdown`, `erro`) mais `renderizacao_necessaria` e `paginas`. `markdown` é o texto da página inicial, a mesma que `url_final` e a `fonte` da evidência indicam: o texto de uma página prioritária não entra nele, para a análise não atribuir à URL da inicial um trecho que só aparece em outra (as marcas `Fonte:` do desenho anterior saíram). `paginas` traz a inicial e cada prioritária lida, na ordem, cada uma com `url`, `status`, `erro`, `renderizacao_necessaria` e o próprio `markdown` (vazio se a página não foi lida ou depende de JavaScript); é o vínculo entre trecho e URL de origem para quem precisa das prioritárias, como a #172. `evidencia_loja` segue a regra de hoje (status 200, texto de pelo menos `MIN_CARACTERES_EVIDENCIA` e sem marca de bloqueio). A coleta (`coletar_linha`) guarda o texto das prioritárias à parte ([abaixo](#texto-das-outras-páginas-na-coleta)). Em `python -m raio_x.coleta`, no comando `coletar` (`pipeline.coletar_csv`) e na tarefa da web em memória, um erro inesperado num site vira `inconclusiva` com a pendência `erro_inesperado_no_site` e os outros sites seguem; os três usam `coleta.coletar_isolada`, e o log leva o código, o item e o tipo do erro, sem a mensagem. Cancelamento, interrupção, falha ao gravar, planilha ilegível e falha ao abrir o buscador continuam parando a execução; o `BuscadorSite` cria o cliente HTTP do primeiro site na entrada do contexto, então essa falha também para antes do primeiro site, sem gravar o lote. O cliente de um site seguinte é criado quando ele chega, dentro do isolamento. O comando `coletar`, o `rodar`, `python -m raio_x.coleta` e a tarefa da web em memória dizem quantos sites acessados falharam por erro inesperado (linhas bloqueadas, duplicadas e em revisão não contam, e site fora do ar não é erro inesperado). Quando todos os sites acessados de um lote falharam assim, os arquivos ficam gravados, o comando sai com código 1 (o `rodar` não segue para a verificação) e a tarefa termina `falhou`, com o lote anterior ainda ativo; com pelo menos um site sem esse erro, o lote conclui e a tarefa leva a contagem em `aviso`. A consulta de uma URL conclui, com o motivo na linha. A tela troca o código `erro_inesperado_no_site` por texto; o `resultado.json` e o CSV exportado mantêm o código. A tarefa durável da web chama `coletar_linha` direto: a falha é do item e a fila decide a nova tentativa; esgotadas as tentativas, a linha sai com a mesma pendência e a execução segue ([execução das tarefas](execucao-tarefas.md#o-que-uma-falha-derruba)). Um transporte é aberto por site (domínio registrável; o primeiro, na entrada do contexto) e fechado quando outro site chega, então prazo e limite de páginas valem por site. O ritmo (com o Crawl-delay), o robots.txt já lido e os domínios encerrados ficam num `EstadoPorDominio` que dura tanto quanto o `BuscadorSite`: voltar a um site, ou recuperar um 404 pela raiz, não zera o intervalo nem reabre o domínio que o transporte encerrou.

### Texto das outras páginas na coleta

Além da inicial, a coleta guarda o texto das prioritárias que a leitura já traz, sem contatos, para a análise ([#586](https://github.com/RafaelMKn/Sift/issues/586)). Não há leitura nova do site. Vale para `python -m raio_x.coleta`, o comando `coletar` e as tarefas da web.

- **Quais páginas:** até 4, na ordem de leitura. Entra a página com `status` 200, sem `erro` e com texto, no mesmo domínio registrável da inicial e em endereço diferente do dela e do das já guardadas (âncora e barra final não contam; vale a primeira).
- **Endereço:** fica fora a página cujo endereço a limpeza de contatos mudaria (caminho, parâmetros e âncora; o subdomínio, sem `www.`, quando é diferente do da inicial) ou que traz usuário ou senha antes do domínio. Cada parte é conferida como está e a cada decodificação, até parar de mudar, em no máximo 5 voltas; se ainda mudar depois delas, a página fica fora. Protocolo, `www.` e domínio não entram nessa conferência.
- **Texto, nesta ordem:** corte em 30.000 bytes de UTF-8, no fim da última linha que cabe (se nem a primeira couber, a página fica fora); conferência de conteúdo, a mesma da verificação (página de erro fica fora; o que ela remove sai do texto); limpeza de contatos. Página sem letra nem número além das marcas dessas duas etapas fica fora.
- **Onde fica:** cada texto vai para `md/pagina-<registro>-<endereço>.txt` (os dois resumidos), e a evidência do registro ganha `paginas`, com `fonte` e `arquivo` de cada uma. Sem página guardada, a chave não existe. Nenhum texto de página vai para o `resultado.json` nem para o resultado guardado na fila. Uma coleta nova do mesmo registro, mesmo que falhe, apaga os arquivos da anterior que ela não cita.
- **Quem lê:** com páginas guardadas, a entrada da análise leva `paginas` (a inicial primeiro), cada uma com `fonte` e `markdown`; sem elas, a entrada é a de sempre. Um arquivo que não dá para ler fica fora. A análise de hoje continua usando só a inicial, assim como a verificação, os contatos, o `sift db importar` e a rota do markdown.

### Dependência de JavaScript

Página com pouco texto visível (menos de 200 caracteres) e script ativo, aviso de `noscript` sobre JavaScript ou raiz de aplicativo vazia (`root`, `app`, `__next`, `__nuxt`, `___gatsby`, `svelte`) é marcada, sem navegador: a entrada dela em `paginas` leva `renderizacao_necessaria: true`, `erro` começando por `renderizacao_necessaria` e `markdown` vazio. Na página inicial, a marca sobe para a resposta (`renderizacao_necessaria: true`, `evidencia_loja: false`, `erro` com a marca) e a coleta registra `inconclusiva` com essa pendência; as prioritárias não são buscadas. Uma prioritária marcada não muda a resposta da inicial, só a entrada dela. A página não é renderizada nem contornada: a coleta do Beta é só HTTP, e a página marcada com `renderizacao_necessaria` não é renderizada no Beta ([#172](https://github.com/RafaelMKn/Sift/issues/172)).

### Histórico: diferenças em relação ao Crawl4AI (retirado)

O Crawl4AI saiu do código e das dependências na parte 5 da #38. A lista abaixo registra o que mudou na troca.

- Redirect para outro domínio é negado pelo Gate: o registro fica `inconclusiva` com a pendência `negado_pelo_gate: redirect_para_fora`, e não mais `redirecionada_outro_dominio`.
- O texto vem do HTML recebido, sem renderizar; menus e blocos montados por script não aparecem.
- O `markdown` da evidência é só o da página inicial; as prioritárias ficam em `paginas`, cada uma com a própria URL. Desde a #586 a coleta também guarda o texto delas ([acima](#texto-das-outras-páginas-na-coleta)).
- robots.txt, ritmo e limites do transporte passam a valer: página que o robots.txt proíbe fica `inconclusiva` com a pendência `robots_proibe`.

### O que o conector não faz

- Não há outro buscador: `python -m raio_x.coleta`, o comando `coletar` e a web usam o `BuscadorSite`. `coleta` fica abaixo de `site` nas camadas; por isso `coleta.main` importa o conector dentro da função e o `.importlinter` lista essa importação em `ignore_imports`, e `MARCAS_DE_BLOQUEIO` e `MIN_CARACTERES_EVIDENCIA` moram em `conector.py`, para o conector não importar `coleta`.
- Não lê os termos de uso do site: o Beta não os lê, e respeitá-los é responsabilidade do operador ([#189](https://github.com/RafaelMKn/Sift/issues/189)).
- Não renderiza JavaScript (a coleta do Beta é só HTTP, [#172](https://github.com/RafaelMKn/Sift/issues/172)) e não grava o grafo de pistas: quem chama `executar` e decide o que guardar é o orquestrador.

### Verificação do conector

```bash
.venv/bin/pytest -q tests/site/test_conector_falha.py tests/site/test_conector_pistas.py tests/site/test_conector_dominio.py tests/site/test_conector_compat.py tests/site/test_conector_js.py tests/site/test_conector_prazo.py tests/site/test_conector_caminho_padrao.py tests/site/test_conector_texto.py tests/site/test_conector_estado.py tests/site/test_conector_paginas.py
.venv/bin/pytest -q tests/site/test_extracao_sem_ia.py
bash verificar.d/py-mypy.sh
bash verificar.d/py-importlinter.sh
```

Os testes usam domínios reservados e CNPJs de `cnpj_sintetico`; o Policy Gate real é o mesmo, com um guardrail de URL sintético que aprova os domínios reservados. [`test_conector_caminho_padrao.py`](../../tests/site/test_conector_caminho_padrao.py) falha se o caminho padrão importar o Crawl4AI ou o Playwright, e [`test_coleta_envelope_versao.py`](../../tests/test_coleta_envelope_versao.py) roda `python -m raio_x.coleta` contra um servidor falso em memória e falha se um dos dois for importado, e [`test_extracao_sem_ia.py`](../../tests/site/test_extracao_sem_ia.py) mantém a extração estrita: ela não importa o transporte nem o conector.

## Consulta avulsa de CNPJ (BrasilAPI)

[`consulta_brasilapi.py`](../../src/raio_x/site/consulta_brasilapi.py) consulta um CNPJ por ação do usuário e devolve o resultado em memória ([#253](https://github.com/RafaelMKn/Sift/issues/253), decisões P7 e P8 no [manifesto](../coleta/politicas-fontes.md#respostas-sobre-as-fontes-condicionais)). `consultar_cnpj` está desligada: não há transporte padrão, rota, comando de CLI nem ligação a tela.

```python
from raio_x.site.consulta_brasilapi import consultar_cnpj

resultado = consultar_cnpj(
    cnpj, transporte=transporte, relogio=relogio, dormir=dormir, ativada=True
)
```

- **Ativação.** Só `ativada=True` consulta. Com o padrão ou qualquer outro valor, o `motivo` é `desligada`, sem chamada ao transporte, ao relógio ou à espera, e o CNPJ nem é validado.
- **Um CNPJ.** `raio_x.empresas.normalizar_cnpj` confere os dígitos antes de qualquer efeito. Lista, lote e CNPJ inválido levantam `IdentidadeInvalida`, sem eco do valor.
- **Transporte injetado.** Recebe a URL e o prazo em segundos (`PRAZO_S`, 10) e devolve o status e o corpo em partes de `bytes`. Ele responde por aplicar o prazo às esperas de rede, levantar `TimeoutError` quando o prazo acaba, não seguir redirect, não repetir o pedido e não guardar cache.
- **Ritmo.** No máximo 1 pedido por segundo no processo, entre os inícios, com `raio_x.site.ritmo.Ritmo`. O limite **não** coordena processos diferentes. Uma falha não gera outro pedido.
- **Campos.** Saem só razão social, nome fantasia, situação cadastral, CNAE principal (7 dígitos), município e UF, lidos das chaves `razao_social`, `nome_fantasia`, `descricao_situacao_cadastral`, `cnae_fiscal`, `municipio` e `uf` do [dicionário do Minha Receita](https://docs.minhareceita.org/dicionario/) (`descricao_situacao_cadastral` e `municipio` são campos que o provedor enriquece). As outras chaves são descartadas na leitura do JSON. Razão social e nome fantasia passam pela [mesma máscara de CPF do catálogo](mascara-cpf.md). Campo ausente, nulo ou em branco é `None`.
- **Sem destino.** O resultado não é gravado, não entra em cache, log ou exportação e não é Evidência nem pista. O `repr` não mostra os dados.

Sem dados, `motivo` é `indisponivel` e `codigo` diz por quê. A ausência não é nota: não reprova o Lead nem interrompe outra fonte.

| `codigo` | Quando |
| --- | --- |
| `falha_no_transporte` | O transporte levantou outra exceção. |
| `tempo_esgotado` | `TimeoutError`, ou resposta que passou de `PRAZO_S` pelo relógio injetado. |
| `nao_encontrado`, `limite_excedido`, `servico_indisponivel` | Status 404, 429 e 503. |
| `status_inesperado` | Qualquer outro status que não é 200. |
| `corpo_invalido` | JSON ilegível, `cnpj` ausente ou inválido, ou campo usado com tipo errado. |
| `corpo_acima_do_limite` | Corpo acima de 1 MiB (`MAX_BYTES_DO_CORPO`). |
| `cnpj_divergente` | A resposta é de outro CNPJ. |

**G13 da zona de abertura** ([#271](https://github.com/RafaelMKn/Sift/issues/271)). `guardrails_lead.etapa2_reputacao` chama `consultar_situacao`, no mesmo módulo, quando recebe um CNPJ (`raio_x.zona_abertura` com `--cnpj`); sem CNPJ não há consulta. Valem as regras acima de um CNPJ, host fixo, ritmo, prazo e limite de corpo, com o transporte `guardrails_lead.transporte_brasilapi`, que não segue redirect. A resposta não é guardada nem exportada ([P8](../coleta/politicas-fontes.md#respostas-sobre-as-fontes-condicionais)): arquivos, achados e motivos levam só o resultado da checagem, `ativo`, `não ativo` ou `não verificado`, mais o código da falha quando não há dados. Situação, data de início de atividade e CNAE principal aparecem só na tela do comando com `--cnpj`, durante a consulta, pelo argumento `exibir` de `etapa2_reputacao`. Razão social e nome fantasia não aparecem. CNPJ não ativo ou de situação não reconhecida bloqueia. CNPJ inválido, consulta sem dados e resposta sem situação (campo ausente, nulo ou em branco) ficam `não verificado` e exigem revisão humana, sem o corpo nem o CNPJ no motivo; situação de tipo errado é `corpo_invalido`.

**Apague os resultados antigos.** Versões anteriores à #271 gravavam em `zona_abertura_resultado.json`, na pasta de onde o comando com `--cnpj` rodou, a razão social (que em MEI pode trazer o nome e o CPF do titular), a situação, a data de abertura e o CNAE. O Sift não apaga esses arquivos. Para achar o arquivo e as cópias dele sob a sua pasta pessoal, mesmo renomeadas, desde que terminem em `.json`:

```bash
# Linux e macOS
find "$HOME" -type f -name '*.json' -exec grep -lE '"cnpj": ".*aberto em ' {} + 2>/dev/null
```

```powershell
# Windows (PowerShell)
Get-ChildItem $HOME -Recurse -File -Filter *.json -ErrorAction SilentlyContinue |
  Select-String -Pattern '"cnpj": ".*aberto em ' -List | Select-Object -ExpandProperty Path
```

Confira a lista e apague cada arquivo (`rm` ou `Remove-Item`); não há volta. A busca não olha fora da pasta pessoal: repita-a nas outras pastas ou unidades onde o comando rodou e confira também lixeira, backups, anexos e outros destinos para onde o arquivo tenha sido copiado.

O [Policy Gate](pistas.md#direitos-por-fonte) não mudou: a investigação continua sem acesso à BrasilAPI (`fonte_condicional_sem_contexto`). Verificação: `uv run pytest tests/site/test_consulta_brasilapi.py`.
