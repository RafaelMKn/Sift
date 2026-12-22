# Busca de domínio e agregadores de links

**Sem fonte autorizada ou sem confirmação, o domínio fica desconhecido.** A
[decisão P5](https://github.com/RafaelMKn/Sift/issues/52#issuecomment-7859113949)
já consta do [manifesto](politicas-fontes.md#busca-web). A busca indica
candidatos em memória. Só o site confirmado pode dar origem à URL registrada.
A decisão mantém os direitos vigentes e a busca real desativada.
A [matriz de fontes condicionais](fontes-condicionais.md) cobre as demais opções já avaliadas.

## Opções de descoberta

Consulta documental em **2026-12-20**. Sem cadastro, contratação, chave, consulta
a buscadores pelo Sift ou coleta de perfis. **VERIFICAR** indica uma lacuna
que impede presumir autorização ou calcular o custo efetivo.

| Opção e uso proposto | Acesso | Retenção e exportação | Custo e limites |
| --- | --- | --- | --- |
| [SearXNG](https://docs.searxng.org/) para consultar motores de busca autorizados (engines), 2026-12-20 | Instância controlada, com lista explícita de motores. A [configuração](https://docs.searxng.org/admin/settings/settings_engines.html) admite chave por motor. VERIFICAR canal, finalidade, automação e cota de cada um antes de incluí-lo. | A [AGPL-3.0 do software](https://github.com/searxng/searxng) não autoriza o acesso aos motores. VERIFICAR por motor a retenção de consultas, o repasse, a guarda e a exportação de resultados. No Sift, descartar os resultados após o uso transitório e excluir da exportação. | VERIFICAR tarifa e limite de cada motor, além de computação e tráfego da instância. Uma busca por categoria pode acionar vários motores. |
| Brave Search API, plano Search, para descobrir URLs conforme o manifesto, 2026-12-20 | Na modalidade com conta, exige plano e chave. Conferir contrato e obrigações com usuários finais nos [termos, §§ 3 e 4](https://api-dashboard.search.brave.com/documentation/resources/terms-of-service). | § 3 restringe a guarda ao trânsito necessário à operação e veda redistribuir, revender ou sublicenciar resultados. Sem exportação ao cliente, base de resultados, obras derivadas ou uso dos resultados para treinar ou avaliar IA. | [Tabela Search](https://api-dashboard.search.brave.com/documentation/pricing) pré-paga, US$ 5 por 1.000 requisições, capacidade publicada de 50 requisições/s. VERIFICAR condições do plano antes de estimar descontos. |
| [Common Crawl](https://index.commoncrawl.org/) como índice histórico de URLs, 2026-12-20 | Selecionar uma coleção e um padrão de URL já conhecido no índice CDXJ. Útil para localizar caminhos sob um domínio candidato. Não resolve busca geral por nome ou CNPJ nem comprova titularidade atual. | Os [termos, §§ 1 a 3](https://commoncrawl.org/terms-of-use) limitam a licença e preservam direitos de terceiros, inclusive sobre links e metadados. Vedam separar dados pessoais para uso à parte. VERIFICAR retenção de consultas, guarda e exportação de URLs para esta finalidade antes de usar. | O servidor do índice informa download gratuito dos arquivos e pede evitar sobrecarga. Para volume, indica o índice colunar. VERIFICAR limites e custo de processamento, armazenamento e tráfego. |

**SearXNG.** Desativar um motor por padrão permite reativação nas preferências.
A proposta é remover motores sem autorização e impedir seleção fora da lista.
Para cada motor, conferir também se o adaptador usa o canal autorizado. Uma
licença de API não dá acesso automatizado à página de resultados.
Nem uma instância própria libera a raspagem de Google ou Bing, vedada pelo manifesto.

**Brave.** O [aviso de privacidade](https://api-dashboard.search.brave.com/documentation/resources/privacy-notice)
informa que o provedor guarda registros de consultas da conta por até 90 dias,
ressalvadas obrigações legais. Retenção zero é opção Enterprise sujeita a essas
obrigações. A tabela informa US$ 5 de crédito mensal e a
[página comercial](https://brave.com/search/api/) anuncia até US$ 20.
Ambas foram consultadas em 2026-12-20. VERIFICAR o crédito aplicável e a
retenção contratada (P6). P5 define a conduta do Sift sem ampliar a licença.

## Da pista à confirmação

Exemplo sintético, sem acesso à rede. Uma empresa fictícia sem domínio conhecido
tem nome, CNPJ e município no Catálogo. Usar apenas dados com permissão de
repasse na consulta e conferir a identidade localmente.

| Situação | Decisão para o mesmo alvo |
| --- | --- |
| Sem busca autorizada | Parar antes da consulta. Domínio desconhecido. |
| Busca autorizada aponta `example.com` | Manter a pista em memória. Nome parecido, posição e trecho do resultado não confirmam a empresa. |
| Site inelegível, indisponível ou com identidade ausente, ambígua ou divergente | Descartar a pista. Domínio desconhecido, inclusive se a verificação falhar no meio. |
| Site elegível publica o CNPJ completo do alvo e confirma o vínculo sem ambiguidade | Registrar a URL observada no site, por exemplo `https://example.com/`, com origem no próprio site confirmado. Descartar a pista mesmo quando as duas URLs coincidem. |

P5 também admite confirmação pela razão social publicada ou por vínculo a partir
de fonte já elegível. A origem gravada continua sendo o site confirmado.
A resposta da busca e a URL candidata ficam fora do grafo persistido,
das filas duráveis, dos registros de diagnóstico, das amostras de teste e da
exportação, inclusive em caso de erro. Não encaminhar o resultado a outra
fonte de busca. A confirmação não resolve a [pendência P4](politicas-fontes.md)
sobre exportação de trechos e dados pessoais.

A [integração transitória](../../src/raio_x/site/busca_transitoria.py)
recebe uma pista de CNPJ e adaptadores injetados. O Policy Gate verifica a
origem do alvo e a permissão de busca. Sem direito de repasse da busca,
a consulta também para antes de começar. A integração aceita até cinco URLs
por consulta, incluindo repetições. Acima disso, recusa o conjunto para
evitar decidir com evidência parcial. Verifica cada URL com origem na busca
e só entrega ao leitor o domínio registrável aprovado, uma vez por domínio.

O leitor deve devolver uma página elegível completa ou indicar indisponibilidade.
Para cada candidato, a busca exige que o leitor ateste a extração completa
da identidade (`DadosDoSite.identidade_completa` igual a `True`). O valor
padrão é falso. O leitor deve mantê-lo falso se o corpo recebido for parcial.
O [extrator](../../src/raio_x/site/extracao.py) sinaliza perdas ao ler o HTML,
os CNPJs e o JSON-LD, inclusive blocos ilegíveis e cortes por limites de blocos,
campos, listas, nós ou profundidade. A quantidade de campos devolvidos não
prova completude. Sem essa prova, o conjunto inteiro fica com domínio
desconhecido e motivo `identidade_incompleta`.

No texto visível, a extração reconhece o CNPJ compacto e a máscara com
espaços comuns ou não separáveis junto à pontuação. Quando só há espaços
entre os grupos, exige o rótulo CNPJ e os grupos de 2, 3, 3, 4 e 2 dígitos.
Os dígitos verificadores são conferidos antes da deduplicação. Repetições
da mesma identidade contam uma vez. Uma sequência de 14 dígitos separados
que possa reunir números independentes deixa a leitura inconclusiva.

A integração confere a URL da página e usa `decidir_dominio_oficial` sobre o
conjunto. Exige um único domínio com o CNPJ completo do alvo e nenhum outro
CNPJ na página que o confirma. Devolve o domínio, a URL dessa página e a origem
no site. Em caso de recusa, ambiguidade ou falha, devolve somente o motivo
do domínio desconhecido. Não grava nem repete operações. Os demais meios de
confirmação e a integração de produção ficam na [#52](https://github.com/RafaelMKn/Sift/issues/52).

Para verificar o site, exigir página pública sem login, permissão do
`robots.txt` e ausência de proibição nos termos, sem contornar bloqueios.
Respeitar ao menos um segundo entre requisições por domínio ou o
`Crawl-delay` maior. O [conector de sites](../engenharia/site.md) usa HTTP.
No Beta, verificar os termos cabe ao operador.

## Onde parar no caminho entre site e agregador

Hoje, a [tabela do Policy Gate](../engenharia/pistas.md#direitos-por-fonte)
nega execução e repasse tanto para `Busca web` (sem contrato) quanto para
`Agregadores de links`. O [manifesto](politicas-fontes.md#agregadores-de-links)
classifica Linktree como proibido e os demais agregadores não avaliados como
não testáveis. Os [termos do Linktree](https://linktr.ee/s/terms), consultados
em 2026-12-20, vedam acesso e extração automatizados até para visitantes.

O [conector de site](../engenharia/site.md#pista-opcional-de-agregador)
emite CNPJs por padrão. Uma investigação pode também declarar o link que
o site publicou para a página de agregador já vinculada ao alvo. A pista
exige o domínio de origem, a página canônica exata e evidência permitida
para esse par. A lista extraída inclui mapas e diretórios. Encontrar outra
página nessa lista não amplia o vínculo nem confirma titularidade.

Declarar o link não consulta o agregador. Só o roteador propõe a ação
`ler_links`. O Policy Gate pode negar o repasse pelo site ou a leitura no
destino antes de chamar o leitor. A pista mantém sua origem e não volta
como semente. No [ciclo sintético](../../tests/site/test_site_agregador.py),
com limite de uma ação a execução para após o site.

Se uma fonte vier a ser autorizada, o conector de agregadores receberia do
[roteador](../engenharia/pistas.md) apenas uma ação aprovada para um recurso
vinculado ao alvo. Devolveria ao roteador apenas links institucionais declarados
com origem e evidência permitidas. Não seguiria links por conta própria. Um
perfil declarado não autoriza coletar publicações, contatos ou seguidores.
No [caso do Instagram](politicas-fontes.md#instagram), o Beta pode guardar o
link ou identificador publicado **no site da empresa** como dado desse site,
sem consultar o perfil.

Casos sintéticos para uma nova ação com adaptador disponível. O
[Policy Gate](../../src/raio_x/pistas/politica.py) confere o direito de repasse
da origem de uma pista descoberta, depois o de execução no destino e, para URL
ou domínio, a segurança de rede. Fonte sem política é recusada.

| Caminho | Ponto de parada |
| --- | --- |
| Site elegível → Linktree | Recusar o destino com `destino_sem_direito` antes de acessar o agregador. |
| Pista atribuída ao Linktree → site elegível | Recusar a origem com `origem_sem_direito` antes de consultar o site. Não reapresentar a pista como entrada inicial. |
| Origem com repasse permitido → perfil do LinkedIn | Recusar o destino com `destino_sem_direito`. O direito da origem não libera a plataforma. |
| Site → agregador → mesmo site | Hoje a ida já para. Com ambos elegíveis em teste sintético, normalizar o recurso e descartar a volta como `duplicada` se a tríade `(acao, recurso, escopo)` já foi aprovada. A aresta de retorno permanece no grafo e o site não é consultado outra vez. |

Segundo as [regras do roteador](../engenharia/pistas.md#regras), uma recusa
por origem não bloqueia outra origem para a mesma tríade. Outro escopo exige
avaliação própria. Os limites global e por adaptador contêm cadeias de ações distintas.

## Adaptador sintético de agregadores

O [Agregador](../../src/raio_x/site/agregadores.py) não tem transporte padrão.
Há uma instância por investigação, com uma página vinculada ao alvo. O
[roteador de pistas](../engenharia/pistas.md) confere o vínculo das descobertas
e submete cada ação ao Policy Gate. A política padrão nega a leitura.
Só os [testes](../../tests/site/test_agregadores.py) simulam a permissão.

A entrada de `ler_links` é a `url_canonica` exata da página no escopo padrão.
O manifesto limita a leitura a uma ação, com custo sintético de uma unidade.
O leitor injetado recebe esse nó e entrega os destinos declarados. Para cada
domínio ou perfil, um verificador independente precisa fornecer uma
`EvidenciaRef` permitida para aquela origem e aquele destino institucional.
Uma referência ausente, um item inválido ou uma interrupção invalida a leitura
inteira. Uma página sem links produz um `Result` vazio.

O adaptador devolve arestas `links_to` sem afirmar identidade. Ele não visita
os destinos nem grava a resposta. Um perfil é um nó `perfil_plataforma`,
distinto da página de entrada. Qualquer nova ação depende dos direitos de
repasse e de execução avaliados pelo roteador, inclusive na volta ao site.
A integração real e a medição de custos permanecem na #52.

## Como medir na etapa seguinte

Proposta para a #52. **Precisão e custo marginal não medidos.** Comparar cada
opção autorizada à execução sem busca na mesma amostra de alvos com referência
independente, no mesmo período e com os mesmos limites. Registrar contagens
agregadas por opção, sem guardar consultas ou resultados.

- **Precisão** = vínculos empresa–domínio corretos segundo a referência divididos
  por todos os vínculos declarados confirmados na amostra auditada. Contar cada
  par uma vez. Um domínio compartilhado exige verificação para cada empresa.
  Informar também a cobertura, alvos com confirmação sobre alvos avaliados.
- **Custo marginal** = gasto da rodada menos o da linha de base, na mesma moeda.
  Incluir chamadas faturadas, novas tentativas, verificação dos sites e recursos
  adicionais de infraestrutura. Separar estimativa por tarifa de gasto observado
  em fatura e consumo. Identificar créditos à parte.
- **Por consulta** = custo marginal dividido pelas consultas lógicas iniciadas,
  inclusive sem retorno. Contar à parte as requisições por motor e repetições.
  **Por domínio confirmado** = custo marginal dividido pelos domínios distintos
  confirmados na rodada que não constavam entre os confirmados da linha de base.
- **Denominador zero** torna a respectiva razão indefinida. Sem confirmações,
  publicar o gasto total, as contagens e o custo por consulta se houve consultas.
  Precisão e custo por domínio ficam sem valor. Se a opção só repetir confirmações
  da linha de base, também não há custo unitário por domínio novo a informar.
