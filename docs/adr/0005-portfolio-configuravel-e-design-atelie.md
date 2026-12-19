# 0005 · Portfólio configurável, análise multi-nicho, design TailAdmin e persistência local no Beta

Status: Aceita

O item 3 foi substituído em 09/12/2026 (design TailAdmin); os itens 1, 2 e 4 seguem vigentes.

O nome do arquivo mantém o trecho `design-atelie` por razões históricas, porque outros documentos apontam para ele. O design vigente é o TailAdmin, conforme a [Atualização 09/12/2026 · Design TailAdmin](#atualização-09122026--design-tailadmin) abaixo.

Data: 07/12/2026. Atualização: 09/12/2026.

## Contexto

O código legado acoplava todo o domínio aos 12 produtos de pagamento da Appmax (`data/produtos_appmax.csv`), aos 4 squads internos de CS (`enterprise`, `growth`, `digital`, `long_tail`) e a critérios de suficiência pensados apenas para lojas virtuais brasileiras (preço explícito e frete/devolução). Além disso, o ADR 0003 previa Postgres completo antes mesmo de o fluxo Beta estar validado com o novo escopo, e o front usava tokens extraídos de `appmax.com.br`.

## Decisão

1. **Portfólio configurável + Segmento/Porte**: Substituir a lista fixa de produtos Appmax por um catálogo configurável no workspace (CRUD + importação CSV na UI, iniciando com seed editável de 4 ofertas da FluxMind) e substituir `Squad de CS` por `Segmento e Porte`. A trava determinística de conferência literal das evidências (`G22`) permanece obrigatória.
2. **Critérios multi-nicho**: Adaptar os prompts e guardrails para detectar o `tipo_negocio` (`ecommerce`, `b2b_servicos`, `clinica`, `saas`, `outro`) e não reprovar leads B2B/SaaS/clínicas por ausência de preço explícito ou frete; rebaixar TLDs legítimos comuns fora de e-commerce (`.site`, `.online`, `.org`) de bloqueio/risco alto para aviso informativo.
3. ~~**Design System Ateliê**: Adotar a base visual do design system do projeto (`--ds-*`, temas `claro` e `preto`, rail lateral 68px, dock flutuante, Georgia/Inter/mono) com identidade Sift.~~ **(substituído em 09/12/2026 — ver "Atualização 09/12/2026 · Design TailAdmin")**
4. **Persistência local no Beta**: Adiar a obrigatoriedade do Postgres multi-tenant (ADR 0003) para o épico de SaaS (Fase 2), mantendo o Beta em armazenamento local simples (JSON/SQLite) para acelerar entrega e simplificar operação local.

## Consequências

- Reduz o acoplamento de infraestrutura no Beta sem jogar fora a modelagem do ADR 0003 (que volta na Fase 2 com isolamento por workspace).
- Exige atualização coordenada dos testes e remoção gradual de `data/produtos_appmax.csv` durante a execução das issues de limpeza e portfólio.

## Atualização 09/12/2026 · Design TailAdmin

Decisão tomada em 09/12/2026. Substitui o item 3 da Decisão (design Ateliê).

- **Referência visual vigente**: design system TailAdmin, com o layout "Painel clássico" (variante A): sidebar fixa com rótulos, cards de métrica, tabela com filtros e busca, painel lateral de detalhe e Raio-X. Aplica-se a todas as telas do app: Fila, Raio-X do lead, Consulta, Fit, Provedor de IA e Entrada.
- **Fonte**: Outfit. **Acento**: azul brand-500 `#465FFF`, reservado a ação e seleção. Neutros cinza frios do TailAdmin.
- **Temas**: claro e preto; **preto é o padrão**. O preto é um "cartão black" neutro: fundo `#050505`, superfícies `#0e0e0f`, bordas `#1f1f21`, texto `#fff`. Trata-se de desvio consciente dos tokens escuros do TailAdmin (gray-900 azulado).
- **Escala**: área de conteúdo em 130% no desktop; sidebar e layout mobile em 100%.
- **Tom**: ClickUp serve de referência apenas para densidade e agrupamento, não para cor.
- **Motivo**: o Ateliê ficou "muito roxo", e a tipografia decorativa não combina com uma ferramenta de qualificação de leads.
- **Consequências**:
  - Reescrita do shell e dos tokens em `web/`.
  - Atualização do contrato CSS em `web/src/styles/contrato-css.ts`.
  - A reforma com o design Ateliê passa a ser apenas histórico.
- **Não muda**: itens 1, 2 e 4 desta ADR (portfólio configurável, análise multi-nicho e persistência local no Beta).
