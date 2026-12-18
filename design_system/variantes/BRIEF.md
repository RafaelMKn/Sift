# BRIEF — 3 versões do front do Sift (Fila + Raio-X)

Data: 08/12/2026. Status: **direção A escolhida** (ver "Decisão" abaixo). Nada aqui altera `web/`.

## Decisão (08/12/2026)

A direção **A — Painel clássico** foi escolhida para seguir, com variação de tema escuro (mesmos arquivos,
`data-tema="escuro"`, alternância no header).

Alternativas consideradas: Fila da B (lista agrupada aguenta centenas de leads) e Raio-X da C (formato
documento valoriza as citações); a A foi apontada como a mais genérica e mesmo assim foi a escolhida. Se a
fila crescer e a tabela da A ficar lenta de triar, o agrupamento por status da B é o primeiro empréstimo a
considerar.

Ajuste (08/12/2026): tema escuro passa a ser **preto neutro "cartão black"** (#050505 de fundo, superfícies
#0e0e0f, bordas #1f1f21, texto #fff puro). É desvio consciente dos tokens do design system base, que usam
gray-900 azulado. A área de conteúdo (tudo fora da sidebar) fica em **escala de 130% no desktop**; a sidebar e
o layout de celular ficam em 100%.

## Pedido

Reformular o front do Sift num estilo mais clean, com o design system próprio do projeto. Referência de
tom: minimalista e acolhedor.

Decisões (08/12):
- Telas: **Fila** (`/`) e **Raio-X do lead** (`/lojas/:id`).
- Papel do design system: **base comum**. As 3 versões usam os tokens e componentes do design system do
  projeto e variam **layout, densidade e hierarquia** — não paleta nem fonte.
- Entrega: protótipos HTML estáticos com dados de exemplo, lado a lado num `index.html`.

## Tese (o que toda versão precisa resolver)

O front atual (Ateliê) é "muito roxo" e a tipografia passa um ar decorativo, de marca de perfumaria,
que não combina com uma ferramenta de qualificação. A nova versão precisa ser **minimalista e
acolhedora**: neutros quase brancos e cinzas frios do design system, um único acento azul (brand-500
#465FFF) reservado a ação e seleção, fonte Outfit, muito ar e cantos arredondados. Cor de status só
onde o status importa.

## Verdade do produto (não negociável)

- Vocabulário canônico do `CONTEXT.md`: **Lead** (não "loja", "parceiro"), **Raio-X**, **Dimensão**
  (Comercial, Customer Success, Suporte, Risco), **Evidência** (observado | estimado), **Segmento e
  Porte**, **Fit** (escala 0 · 1 · 3 · 7 · 10 ou nulo), **Lote**, **Revisão humana**.
  Obs.: o app atual ainda diz "Fila das lojas"; os protótipos usam "Lead" conforme o glossário.
- Status do lead e rótulos exatos: Liberada · Liberada em parte · Aguardando verificação · Revisão
  humana · Falhou · Duplicada.
- Estados da dimensão: liberada · pendente · não avaliada. Gravidade de alerta: Info · Atenção · Bloqueio.
- Fit: Pontuado · Não indicado · Revisão · Sem dados.
- Toda afirmação de dimensão aponta para um trecho literal citado (número contínuo 1, 2, 3...),
  com fonte e data de coleta. O protótipo precisa mostrar isso — é o coração do produto.
- Fila: ordem provisória (critério em aberto) precisa aparecer como tal.
- Dados vêm de `dados.js` (fictícios, rotulados "dados de exemplo"). Nenhum domínio real, nenhum
  depoimento, logo de cliente ou número de mercado inventado.
- Marca: wordmark "Sift" em texto Outfit 600; não criar símbolo novo nesta rodada.

## Conteúdo mínimo das telas

Fila: cabeçalho (título, critério provisório, lote ativo, ações Enviar CSV / Reprocessar), indicadores
(Entradas, Raio-X liberado, Falharam, Revisão humana, Com alerta), filtros por status com contagem,
busca, Baixar CSV, tabela/lista (posição, lead + URL + id, status, 4 dimensões, potencial, segmento/
porte, alertas), lead selecionado com resumo e "Abrir Raio-X completo". Aviso de provedor de IA
indisponível como estado alternativo (pode ficar num `?estado=sem-ia`).

Raio-X: identificação (domínio, URL, id, status), veredito em frase, KPIs (Potencial /100 com
justificativa, Segmento e Porte, Dimensões liberadas x de 4, Posição na fila), ações (Abrir página
coletada, Ver conteúdo coletado, coletado em), Evidências por dimensão com citações numeradas,
Contatos, Alertas, Para revisão humana, Fit por produto, rodapé técnico (rodada, versão, modelo,
status da coleta, guardrail, URL final), painel "Conteúdo coletado" com os trechos marcados.

## As 3 direções

### A — Painel clássico (fiel ao design system)
- Layout: sidebar fixa de 290px com rótulos, header com busca ⌘K, conteúdo com
  breadcrumb. Cards `rounded-2xl` com borda gray-200, sem sombra pesada.
- Fila: linha de 5 cards de métrica no topo; tabela em card com filtros em pills; detalhe do lead
  selecionado em card lateral à direita (≈380px).
- Raio-X: hero em card com KPIs em 4 colunas; grid 2 colunas (dimensões à esquerda, Contatos/Alertas/
  Revisão/Fit empilhados à direita); conteúdo coletado em modal grande (padrão do modal do DS).
- Densidade: confortável (linha de tabela ≈ 64px).
- Risco honesto: é a mais "template"; pode parecer genérica.

### B — Lista densa de trabalho
- Layout: rail de ícones (72px) + barra secundária de "visões" (Todos os leads, Liberados, Revisão
  humana, Lotes) e header fino com breadcrumb. Fundo branco, divisórias finas em vez de cards.
- Fila: lista **agrupada por status** com cabeçalho de grupo recolhível e contagem; linhas de ≈ 44px; colunas alinhadas; o lead abre num **drawer** à direita sem sair da lista.
  Indicadores viram uma faixa compacta de números na barra de título.
- Raio-X: página de "tarefa": coluna principal com abas (Dimensões · Alertas · Fit · Conteúdo coletado)
  e coluna fixa de **propriedades** à direita (status, potencial, segmento, porte, posição, contatos,
  coleta) em pares chave-valor.
- Densidade: alta.
- Risco honesto: abas escondem parte do Raio-X; quem precisa ver tudo de uma vez rola menos e clica mais.

### C — Foco e leitura (acolhedora)
- Layout: sem sidebar; topbar única com wordmark, navegação em texto e avatar. Conteúdo centralizado
  (max ≈ 1120px), muito espaço em branco, fundo gray-50 e superfícies brancas `rounded-3xl`.
- Fila: resumo em linguagem natural no topo ("38 leads na fila, 21 com Raio-X liberado...");
  leads como **cartões em lista** (uma linha de título + veredito curto + chips de dimensão +
  potencial em barra), com o primeiro liberado em destaque. Filtros como abas segmentadas.
- Raio-X: formato de **documento**: veredito grande no topo, KPIs em faixa discreta, dimensões como
  seções longas com as citações numeradas em blocos de citação e margem lateral com Contatos/Alertas
  (sticky). Conteúdo coletado em painel lateral deslizante.
- Densidade: baixa.
- Risco honesto: com centenas de leads, a lista em cartões exige mais rolagem e compara pior lado a lado.

## Regras de construção (todas as versões)

- Fonte única de tokens: as custom properties do design system do projeto (cores, Outfit, raios, sombras,
  transição 150ms). Nada de cor fora do DS.
- Cada versão é um arquivo por tela: `<letra>-fila.html` e `<letra>-raiox.html`, ambos lendo `dados.js`.
  Links entre as duas telas funcionando (Abrir Raio-X → `<letra>-raiox.html?id=...`).
- Parâmetro `?frame=mobile` não é necessário: validar com viewport real 1440x900 e 390x844.
- Responsivo obrigatório em 390px sem estouro horizontal (tabelas viram lista no celular).
- Tema escuro: opcional; se fizer, usar os tokens dark observados no DS.
- Acessibilidade: foco visível (focus-ring do DS), contraste AA medido por script, navegação por
  teclado na lista (↑ ↓ Enter) como o app atual.
- Sem animação decorativa; transições de 150ms do DS; `prefers-reduced-motion` respeitado.
