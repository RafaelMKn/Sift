# 0001 · Verificação de evidência por LLM

Status: Aceita no núcleo de verificação (travas e falha fechada), com critérios de suficiência e provedor de modelo atualizados pelos [ADR 0004](0004-provedor-ia-hibrido-e-compliance-claude.md) e [ADR 0005](0005-portfolio-configuravel-e-design-atelie.md).

Data: 05/12/2026 (nota de revisão em 07/12/2026).

## Contexto

O spec da coleta, que não é mais versionado, dizia duas coisas sobre a liberação:

> Somente dimensões aprovadas pelas regras determinísticas podem seguir para a IA.

> O sistema controla as regras de liberação de cada dimensão.

As guardrails determinísticas cobrem a URL (G1–G6) e o conteúdo coletado (G17–G22; o pipeline aplica G19–G21). Elas detectam página vazia, captcha, 404, trecho com instrução para IA e CNPJ divergente. Elas não respondem se a página mostra produtos com preço, se dá para identificar o segmento ou se há política de trocas. Esses são os critérios de suficiência por dimensão, e o spec ainda os tinha como pendentes.

Escrever esses critérios como regras fixas exigiria uma regra por formato de loja. As lojas de uma lista de entrada usam plataformas e layouts diferentes, e URLs inéditas chegam ao vivo.

## Decisão

Criamos uma segunda camada de guardrails, não determinística: a **verificação de evidência**. É um agente separado do agente de análise e do agente de fit.

- Roda depois das guardrails de crawl G19–G21. Página inválida em G19 não chega ao LLM. O LLM recebe o texto já sem os trechos removidos por G20.
- Só recebe linhas com status de coleta `ok` ou `recuperada_pela_raiz`. Linhas em `REVISAR` só entram depois que o HIL aprova e o coletor roda de novo.
- Modelo: Claude Haiku 5.5 (`claude-haiku-5-5`), com saída estruturada em JSON (`output_config.format` com o JSON schema do veredito) e `effort: "low"`. O Haiku 5.5 não aceita ajuste de temperatura; a variação fica contida pelo schema e pelas travas.
- Entrada: só o .md do Crawl4AI, sem truncar, delimitado como dado em `<conteudo_coletado>`.
- O código preenche `id`, `url_bruta` e `fonte`. O LLM não escreve esses campos.

O agente verifica quatro pontos:

1. Se a página serve como evidência da loja do lead. Ele não decide a validade da empresa.
2. Se a evidência é suficiente para cada dimensão.
3. Se há conteúdo hostil.
4. Se há divergência de CNPJ, nome, domínio ou marca. Cada divergência vira pendência para HIL.

Critérios de suficiência por dimensão (nota: atualizados para multi-nicho pelo ADR 0005 / Q7):

| Dimensão | Critério mínimo |
| --- | --- |
| Comercial | Produtos e preços visíveis, e categoria identificável. |
| CS | Segmento e algum sinal de porte. |
| Suporte | Ao menos um sinal operacional: frete ou prazo, trocas, atendimento ou pagamento. |
| Risco | Identificação da empresa (razão social, CNPJ ou endereço) ou categoria avaliável quanto a restrição. Sinais negativos são sempre registrados. |

Toda dimensão aprovada cita ao menos um trecho do .md.

**O LLM decide o campo `aprovada` de cada dimensão.** A função `decidir_liberacao` (`src/raio_x/liberacao.py`) lê esse campo e decide o que segue para a IA e o que vai para HIL.

### Por que isso contraria o spec

As duas frases citadas pedem que regras determinísticas, controladas pelo sistema, decidam a liberação. Nesta decisão, quem aprova a dimensão é um modelo. Reconsideramos porque:

- os critérios de suficiência dependem de leitura do conteúdo, e regras fixas falhariam em lojas fora do padrão;
- a verificação precisa funcionar nas URLs inéditas da banca;
- as travas abaixo mantêm no código as decisões de maior risco.

O time vai rediscutir esse ponto. Até lá, esta é a decisão em vigor.

## Travas aplicadas pelo código

O código aplica estas regras depois da resposta do LLM, qualquer que seja a resposta:

- Identidade falsa reprova as quatro dimensões.
- Conteúdo hostil manda a linha para HIL.
- Divergência de CNPJ, nome, domínio ou marca adiciona pendência para HIL na dimensão Risco, sem reprovar a dimensão.

## Falha fechada

A resposta passa por sanitização: o código extrai só o JSON e valida com pydantic. Se falhar, há no máximo uma nova tentativa. A nova tentativa vale só para JSON inválido. Erro ou timeout da API não ganha nova chamada nossa, porque o SDK já repete a requisição. Se a nova tentativa falhar, ou se a API der erro, a linha fica com as quatro dimensões não aprovadas, com a tag "não foi possível validar", e vai para HIL.

## Fronteira com o agente de validade

A verificação de evidência não avalia a identidade da empresa. Ela só diz se a página serve como evidência da loja e registra as divergências encontradas. A decisão de validade (sim ou não) continua com o agente de validade, que consome essas divergências.

## Consequências

- A liberação por dimensão passa a existir antes de os critérios determinísticos estarem definidos.
- O resultado depende do modelo. Duas execuções podem divergir em casos limítrofes.
- Cada linha liberada pela coleta custa uma chamada ao Haiku, e no máximo duas.
- Os testes ficam em duas camadas: `pytest` offline, com cliente falso (sanitização, schema, travas, falha fechada), e `pytest -m llm`, que chama a API real e só roda com `ANTHROPIC_API_KEY` no `.env`.

## Opções para a rediscussão

- **(a) Manter.** O LLM decide `aprovada` e o código aplica as travas. É a decisão atual.
- **(b) LLM propõe, código decide.** O LLM devolve os sinais encontrados por dimensão. Uma regra no código decide a aprovação a partir desses sinais.
- **(c) Conferência literal dos trechos.** O código confere se cada trecho citado existe no .md e reprova a dimensão quando não existe. O G22 já faz isso com a saída do agente de análise.

As opções (b) e (c) podem ser combinadas.
