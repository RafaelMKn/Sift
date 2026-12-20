# Conector de sites

Parte da [#38](https://github.com/RafaelMKn/Sift/issues/38): coleta e leitura dos sites das empresas, pela regra de coleta da [decisão 1](../coleta/politicas-fontes.md) (HTTPX e lxml/Extruct, sem Crawl4AI). O pacote é [`src/raio_x/site/`](../../src/raio_x/site/). Este documento descreve só o que existe no código. A seção abaixo é a da extração; o transporte (busca da página, robots.txt, limite de requisições) é a parte 1 da #38 e não está descrito aqui.

## Extração

Issue [#170](https://github.com/RafaelMKn/Sift/issues/170), parte 2 da #38. [`extracao.py`](../../src/raio_x/site/extracao.py) recebe a URL e o HTML de uma página já buscada e devolve os campos extraídos, cada um com a origem. Não usa IA, e o pacote não importa diretamente biblioteca de rede, de processo nem de banco: o teste [`test_extracao_sem_ia.py`](../../tests/site/test_extracao_sem_ia.py) confere os imports do pacote e roda a extração com `anthropic`, `openai` e `raio_x.provedores_ia` indisponíveis.

### Interface

```python
from raio_x.site.extracao import extrair

dados = extrair("https://www.empresa.example/", html)  # DadosDoSite
```

| Tipo | Campos |
| --- | --- |
| `DadosDoSite` | `url` e uma tupla de `Campo` por campo extraído (tabela abaixo). Campo não encontrado é a tupla vazia, sem valor inventado no lugar. |
| `Campo` | `valor`, `origem` e `rotulo` (só no JSON-LD: `Tipo.propriedade`; vazio nos demais). |
| `Origem` | `url` da página (sem fragmento), `seletor` do ponto de onde o valor saiu e `trecho` (até 160 caracteres do texto de origem, a partir do início da frase). |
| `ExtracaoInvalida` | `ErroSift` e `ValueError`. A mensagem é fixa e não repete a URL nem o HTML recebidos. |

`extrair` recusa com `ExtracaoInvalida` (sem tentar corrigir) a URL que não for `http` ou `https` com host, a que tiver usuário, senha ou porta inválida, a que passar de 2.048 caracteres ou tiver espaço ou caractere de controle, o HTML que não for texto, estiver vazio ou passar de 2.000.000 caracteres e o HTML que o lxml não consegue ler. Ela é determinística: a mesma entrada dá o mesmo resultado.

### Campos

| Campo | De onde sai | Regra |
| --- | --- | --- |
| `json_ld` | Blocos `script[type="application/ld+json"]`, lidos pelo Extruct um a um | Só `@type` e as propriedades `name`, `legalName`, `url`, `sameAs`, `telephone`, `email` e `taxID`, em objetos com `@type` (inclusive aninhados, até 8 níveis). Valor que não é texto, tem `<` ou `>` ou tem caractere de controle é descartado. `url` e `sameAs` só ficam se forem URL `http` ou `https`. Bloco ilegível é ignorado e os demais seguem. No máximo 60 campos. |
| `cnpjs` | Texto visível e `taxID` do JSON-LD | Candidato com 14 dígitos, com ou sem pontuação, que não faz parte de um número maior. Só fica o que passa por `raio_x.empresas.normalizar_cnpj` (dígitos verificadores conferidos); o valor sai com 14 dígitos. |
| `servicos` | Itens de lista (`li`) sob um título como "Serviços", "Nossos serviços", "O que fazemos", "Soluções", "Áreas de atuação" ou "Especialidades", itens de uma seção com `id` `servicos`, `services` ou `solucoes`, e o `name` de objetos JSON-LD do tipo `Service` | Texto de até 120 caracteres, sem marcação. No máximo 20. |
| `links_institucionais` | `a[href]` | Link absoluto `http(s)` do mesmo host da página (sem `www.`) cujo caminho ou texto seja uma página como sobre, quem somos, contato, fale conosco, serviços, equipe, privacidade ou termos. No máximo 20. |
| `links_agregadores` | `a[href]` | Link absoluto `http(s)` para um agregador ou diretório da lista fixa em `_AGREGADORES` (por exemplo `linktr.ee`, `guiamais.com.br`, `reclameaqui.com.br`) ou para o Google Maps. Redes sociais não entram. No máximo 20. |
| `emails` | Texto visível, `mailto:` e `email` do JSON-LD | Validação de `raio_x.contatos.extrair_contatos` (descarta, por exemplo, nome de imagem e domínio de exemplo). Valor em minúsculas. |
| `telefones` | Texto visível, `tel:` e `telephone` do JSON-LD | Validação de `extrair_contatos`. O valor sai em E.164 sem o `+` (`552133334444`); 0800 sai como veio. |
| `whatsapps` | Link com número escrito pelo site e texto que declara o número | Veja abaixo. |

Cada campo guarda, no máximo, `raio_x.contatos.LIMITE` valores (5) quando vem de contatos ou de CNPJ, sem repetição. Vale a primeira ocorrência, com o JSON-LD antes do corpo da página.

### WhatsApp declarado

Só entra o número que o próprio site escreveu:

- link `https://wa.me/<número>` (o caminho é só o número, com `+` opcional) ou `https://api.whatsapp.com/send?phone=<número>` (também em `web.whatsapp.com` e `whatsapp.com`), em que o número passa na validação de `extrair_contatos`;
- texto em que um número de telefone aparece logo depois da palavra "WhatsApp", "Zap" ou "WPP" (até 25 caracteres sem dígito entre elas). Vale o primeiro número depois da palavra; 0800 não conta.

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

- buscar a página, respeitar robots.txt e termos e limitar requisições (parte 1 da #38);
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
