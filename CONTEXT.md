# Sift

Plataforma de inteligência comercial e qualificação de empresas a partir de URLs, com coleta controlada, verificação de evidências literais e cálculo de aderência (fit) ao portfólio do workspace.

## Language

**Lead**:
Empresa avaliada a partir de uma URL, de qualquer nicho com presença web (e-commerce, serviços B2B, clínicas, SaaS).
_Avoid_: Parceiro, loja, cliente

**Raio-X**:
Avaliação estruturada de um Lead pelas quatro dimensões (Comercial, CS, Suporte e Risco), sustentada por trechos literais da página coletada.
_Avoid_: Análise 360, score geral

**Dimensão**:
Eixo de avaliação do Raio-X (`comercial`, `cs`, `suporte` ou `risco`), com critérios de suficiência adaptados ao Tipo de negócio detectado.
_Avoid_: Lente, pilar

**Tipo de negócio**:
Classificação inferida do Lead (`ecommerce`, `b2b_servicos`, `clinica`, `saas` ou `outro`) que orienta os critérios de suficiência sem exigir preço ou frete fora de e-commerce.
_Avoid_: Vertical fixa, loja

**Evidência**:
Trecho literal extraído do conteúdo coletado, acompanhado da URL de origem e da data da coleta, classificado como `observado` ou `estimado`.
_Avoid_: Prova, citação solta

**Segmento e Porte**:
Classificação de mercado e maturidade operacional do Lead derivada de evidências da página, substituindo a divisão comercial legada.
_Avoid_: Squad, squad de CS

**Portfólio**:
Conjunto configurável de ofertas (produtos ou serviços) de um Workspace, onde cada oferta define descrição e critérios objetivos para os níveis de Fit 3 e 7.
_Avoid_: Kit, produtos Appmax

**Fit**:
Grau de compatibilidade entre um Lead e uma oferta do Portfólio (escala discreta 0, 1, 3, 7, 10 ou nulo), obrigatoriamente ancorado em Evidência literal.
_Avoid_: Aderência solta

**Workspace**:
Espaço isolado que reúne Portfólio, Lotes, consultas e configurações de provedor de IA; no Beta representa a operação da FluxMind e na Fase 2 passa a ser multi-tenant.
_Avoid_: Conta, perfil solto

**Lote**:
Conjunto de URLs submetidas via upload de CSV para processamento em fila, preservando identificador e histórico de execução.
_Avoid_: Planilha do kit

**Revisão humana (HIL)**:
Fila de exceções para casos com divergência de identidade/dados, conteúdo restrito ou hostil, falha de coleta ou falha de validação automática.
_Avoid_: Aprovação manual direta de dimensão

## Termos aposentados

Termos do protótipo de origem que não devem mais aparecer em novas especificações, código ou interface:

- **Appmax**: Marca e regras específicas do protótipo de origem.
- **Squad (`enterprise`, `growth`, `digital`, `long_tail`)**: Subtimes internos de CS da Appmax; substituídos por **Segmento e Porte**.
- **Card do kit / `portfolio-appmax.csv`**: Lista fixa de 10 cards / 12 produtos de pagamento; substituída por **Portfólio** configurável por Workspace.
- **Parceiro**: Sinônimo legado de lojista em processo de entrada na Appmax; substituído por **Lead**.
