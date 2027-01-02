# Decisões de Produto e Arquitetura · Sift

Status: Confirmada em 07/12/2026 (implementação NÃO autorizada — backlog publicado em issues).

> **Nota de 19/12/2026:** o escopo de produto do Beta passou a ser a [ADR 0009](adr/0009-escopo-de-produto-do-beta.md). Este registro fica como histórico das decisões de 07/12/2026. Os passos e as linhas superados pela ADR 0009 trazem a marca *[Substituído em 19/12/2026 pela ADR 0009, seção N]*; o texto original foi mantido.

## Origem

Reestruturação do protótipo **Raio-X 360** (originalmente construído como protótipo de terceiros) para o produto **Sift** da FluxMind. As decisões abaixo (Q1–Q15) foram consolidadas em 07/12/2026, após revisão do repositório original, do design system do projeto e das políticas vigentes da Anthropic.

## Fluxo-alvo

### Beta (operação interna FluxMind)

1. Usuário acessa o Sift com identidade visual **Ateliê** (temas claro/preto, rail lateral 68px, dock flutuante), sem qualquer referência à Appmax. *[Substituído em 09/12/2026 pelo TailAdmin (ADR 0005 atualizada).]*
2. Usuário submete uma URL avulsa ou faz upload de um CSV qualquer (detecção automática da coluna de URL, ID gerado automaticamente quando ausente), ficando o lote registrado em histórico local. *[Substituído em 19/12/2026 pela ADR 0009, seção 1, quanto à entrada: cada execução de prospecção avulsa é disparada por uma pessoa, e a entrada por URL e por CSV continua valendo como complemento da prospecção.]*
3. Guardrails de URL filtram ameaças reais (phishing, Procon, IPs/TLDs reservados), tratando TLDs legítimos comuns em SaaS/B2B (`.site`, `.online`, `.org`) como sinal informativo leve.
4. Crawl4AI coleta o conteúdo em Markdown, guardrails de conteúdo (G19–G21) higienizam a entrada e o verificador de evidência avalia identidade, conteúdo hostil, divergências e suficiência das 4 dimensões conforme o **Tipo de negócio** detectado (`ecommerce`, `b2b_servicos`, `clinica`, `saas`, `outro`). *[O Crawl4AI saiu do código e das dependências em 20/12/2026 (parte 5 da #38); a coleta usa o conector HTTP, `raio_x.site.conector`.]* *[Substituído em 18/12/2026 quanto ao Crawl4AI: a extração de sites fica com HTTPX + lxml/Extruct ([decisão 9](coleta/politicas-fontes.md#decisões-registradas)).]* *[Substituído em 19/12/2026 pela ADR 0009, seção 2, quanto à coleta: investigação híbrida com roteador central e determinístico, HTTP primeiro e navegador só quando permitido.]*
5. Para leads com pelo menos uma dimensão liberada, o analisador calcula Potencial (0–100), **Segmento e Porte** e **Fit** contra o **Portfólio** configurável do workspace (seed inicial de 4 ofertas da FluxMind, editável por CRUD ou CSV na UI), mantendo a trava determinística de evidência literal. *[Substituído em 19/12/2026 pela ADR 0009, seções 3 e 5, quanto à qualificação: um lead só é acionável quando passa nos oito gates, entre eles "Fit elevado", e o ranking explicável ordena os elegíveis, com o Potencial de 0 a 100 separado do ranking.]*
6. O provedor de IA é selecionável via interface/config: API Key oficial (Anthropic, OpenAI, OpenRouter) como padrão do app, ou `claude` CLI oficial local apenas como modo local opcional na máquina do operador.
7. Resultados ficam disponíveis na fila, no detalhe do Raio-X, na matriz de Fit e para **download em CSV** (completo ou respeitando filtros ativos). *[Substituído em 19/12/2026 pela ADR 0009, seção 5, quanto às listas e à exportação: só leads com os oito gates entram na projeção acionável das listas, e a exportação revalida gates, atualidade, fonte e supressão no momento em que é gerada.]*

### Fase 2 (épico SaaS)

- Autenticação/login, múltiplos workspaces isolados, Postgres multi-tenant (evolução do ADR 0003) e API keys BYOK por workspace (sem expor OAuth de assinatura pessoal a terceiros).

## Tabela de decisões (Q1–Q15)

| Q | Tema | Decisão | Substitui / Impacto |
|---|---|---|---|
| Q1 | Posicionamento e público | Uso interno da FluxMind no Beta, já estruturando bases para futuro SaaS (perfis, login, workspaces na Fase 2). | Substitui o contexto exclusivo de operação comercial da Appmax. |
| Q2 | Marca e identidade visual | Nome **Sift** com o design system próprio do projeto (Ateliê). *[Substituído em 09/12/2026 pelo TailAdmin (ADR 0005 atualizada).]* | Substitui título "Raio-X 360 · Appmax" e tokens CSS roxos extraídos de `appmax.com.br`. |
| Q3 | Perfil dos leads | Qualquer empresa com site: e-commerce, serviços B2B, clínicas, SaaS e afins. | Substitui o foco exclusivo em lojas virtuais brasileiras. |
| Q4 | Legado do protótipo | Remover toda menção, regra e CSV da Appmax do código/UI; descartar os docs antigos; manter uma lista curta de URLs públicas (`data/urls_exemplo.csv`) como massa de teste genérica. | Substitui o tracker local e os demais artefatos legados; o backlog fica no [GitHub Issues](agents/issue-tracker.md). |
| Q5 | Escopo extra pedido | Incluir no backlog: (1) reforma do front no padrão Ateliê *[substituído em 09/12/2026 pelo TailAdmin (ADR 0005 atualizada)]*, (2) upload de CSV em vez de só URL única, (3) download de CSV dos leads, (4) opção de uso via assinatura Claude (sujeita às regras de Q8). | Define as frentes principais do backlog Beta. |
| Q6 | Substituição do Fit e Squads | **Portfólio configurável** por workspace (no Beta inicia com ofertas da FluxMind) e **Segmento e Porte** no lugar de Squad de CS. | Substitui os 12 produtos Appmax e os squads `enterprise`/`growth`/`digital`/`long_tail`. |
| Q7 | Critérios das 4 dimensões | Adaptar suficiência por **Tipo de negócio** detectado na página (aceitar serviços, planos e CTAs comerciais sem exigir preço explícito ou frete em B2B/clínicas/SaaS). | Atualiza os critérios rígidos de e-commerce de `verificacao_evidencia.md` e ADR 0001. |
| Q8 | Assinatura Claude vs API Key | Modo híbrido separado por uso: `claude` CLI oficial local apenas como modo local opcional da máquina do operador (sem expor a terceiros nem armazenar OAuth) e API Key (BYOK no SaaS) como caminho oficial do app. | Atualiza a dependência única de `ANTHROPIC_API_KEY`; formalizada no ADR 0004. |
| Q9 | Upload e download de CSV | Upload flexível de qualquer CSV (detecta coluna de URL, gera ID se faltar) com histórico de lotes + download de CSV completo ou filtrado (status, domínio, contatos, notas, segmento/porte, fit, pendências). *[Substituído em 19/12/2026 pela ADR 0009, seções 1 e 5, quanto ao papel do CSV e à exportação: a entrada por CSV continua valendo como complemento da prospecção, e a exportação revalida gates, atualidade, fonte e supressão no momento em que é gerada.]* | Substitui `POST /api/tarefas/lote` restrito ao arquivo fixo do repositório. |
| Q10 | Fronteira Beta vs SaaS | Beta agora: limpeza Appmax, front Ateliê *[substituído em 09/12/2026 pelo TailAdmin (ADR 0005 atualizada)]*, multi-nicho, portfólio configurável, CSV e provedor de IA flexível. Fase 2: login, múltiplos workspaces/perfis e Postgres multi-tenant. *[Substituído em 19/12/2026 pela ADR 0009, seções 1 a 6, quanto ao que entra no Beta: prospecção avulsa, investigação híbrida, oito gates, ICP proposto pela IA e ranking e listas; a seção 6 lista o que fica fora do Beta e mantém para a Fase 2 o login, os múltiplos workspaces e o Postgres multi-tenant desta linha.]* | Adia a execução do ADR 0003 para a Fase 2. |
| Q12 | Portfólio configurável no Beta | UI no front com CRUD + importação CSV (nome, descrição, critério 3, critério 7) e seed inicial editável de 4 ofertas da FluxMind (automação n8n, agentes de IA, integrações CRM/ERP, vídeo em motion). *[Substituição em parte proposta em 01/01/2027 pela [ADR 0013](adr/0013-criterios-da-oferta-e-fit-por-soma.md), à espera de confirmação ([#583](https://github.com/RafaelMKn/Sift/issues/583)), quanto aos critérios 3 e 7: cada oferta passaria a ter de 1 a 10 Critérios da oferta.]* | Substitui `data/produtos_appmax.csv` estático. |
| Q13 | Ajustes do front Ateliê | Adotar shell e tokens do Ateliê *[substituído em 09/12/2026 pelo TailAdmin (ADR 0005 atualizada)]* (rail 68px, dock flutuante, temas claro/preto, Georgia + Inter + mono), unir entrada de URL e upload CSV, e expor configuração de Portfólio e Provedor de IA na UI. | Substitui `web/src/styles/global.css` e `Shell.tsx` atuais. |
| Q14 | Persistência Beta e guardrails | Persistência simples local no Beta (JSON/SQLite); rebaixar TLDs comuns em SaaS/B2B (`.site`, `.online`, `.org`) para sinal informativo, mantendo bloqueio real para phishing, Procon e IPs/TLDs reservados. | Atualiza `guardrails_url.py`, `guardrails_lead.py` e status do ADR 0003. |

## Fatos verificados (07/12/2026)

- **Design system Ateliê (próprio do projeto)**: sistema com variáveis `--ds-*`, tema claro (`--ds-bg-canvas: #f7f5fa`, `--ds-accent: #673ac7`) e escuro (`[data-theme="preto"]`, `--ds-bg-canvas: #100e14`, `--ds-accent: #c5a9ff`), tipografia Georgia + Inter + Adwaita Mono, rail lateral (`68px`) e dock flutuante. *Substituído em 09/12/2026 pelo TailAdmin (ADR 0005 atualizada).*
- **Compliance de assinatura Claude**: Lido em `https://code.claude.com/docs/en/legal-and-compliance` e `https://docs.anthropic.com/en/docs/claude-code/legal-and-compliance`. Tokens OAuth de assinaturas Free/Pro/Max/Ultra destinam-se exclusivamente ao uso pessoal dentro do Claude Code oficial e apps nativos da Anthropic; desenvolvedores não podem oferecer login `claude.ai`, armazenar/intermediar tokens OAuth ou rotear requisições de usuários finais via assinatura em apps/SaaS de terceiros.
- **Estado do código-fonte antes da implementação**: `tests/test_db_seed.py`, `src/raio_x/analise.py` e `src/raio_x/web/dados.py` ainda referenciam `data/produtos_appmax.csv`; por isso `data/produtos_appmax.csv` e os scripts em `src/` permanecem intactos até a execução das issues correspondentes para não quebrar a suíte atual antes da implementação.

## Discordâncias e riscos registrados

- **Risco contratual em assinatura Claude no web app / SaaS (Q8)**:
  - **Recomendação**: Nunca coletar/armazenar tokens OAuth do `claude.ai` nem expor execução ligada à assinatura pessoal em ambiente multi-usuário ou SaaS.
  - **Mecanismo do risco**: Viola a Política de Uso e os Termos de Consumidor da Anthropic, sujeitando a conta a bloqueio/restrição e falhas de runtime em versões recentes do Claude Code (`v2.1.337+`) que bloqueiam tokens cross-boundary.
  - **Decisão aprovada**: Aceita a separação estrita: `claude` CLI oficial apenas como executor local opcional na máquina do operador; API Key (BYOK no SaaS) como caminho oficial da aplicação.
  - **Quando revisitar**: Antes de liberar o épico de Fase 2 (SaaS), garantindo que o modo `claude` CLI fique desabilitado ou bloqueado fora de `localhost` / modo local.

## Escopo do Beta vs Fora do Escopo

### Entra no Beta
- Remoção integral de Appmax (código, prompts, UI, CSVs legados) mantendo massa de URLs públicas para testes.
- Adaptação de guardrails de URL e critérios das 4 dimensões para empresas multi-nicho + Segmento e Porte.
- Portfólio configurável por workspace (CRUD + upload CSV na UI, seed inicial FluxMind com 4 ofertas).
- Upload flexível de CSV de leads com histórico de lotes e download de CSV completo/filtrado.
- Camada de provedor de IA multi-provedor (API Keys + modo local `claude` CLI restrito à máquina do operador).
- Reforma visual e de navegação do frontend no padrão Ateliê. *Substituído em 09/12/2026 pelo TailAdmin (ADR 0005 atualizada).*

### Fora do Escopo do Beta (Épico Fase 2 · SaaS)
- Autenticação, cadastro/login de usuários e gestão de perfis.
- Multi-tenancy real com Postgres (ADR 0003) e isolamento de workspaces entre clientes.
- Billing, planos, cotas por usuário e cofre criptografado de chaves BYOK.
