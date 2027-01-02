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
Conjunto configurável de ofertas (produtos ou serviços) de um Workspace, onde cada oferta define descrição e de 1 a 10 Critérios da oferta.
_Avoid_: Kit, produtos Appmax

**Critério da oferta**:
Condição que a empresa precisa mostrar no próprio site para combinar com uma oferta do Portfólio, numa destas situações: atende, não atende ou sem informação. Não é o critério do ICP.
_Avoid_: Critério 3, critério 7, nível de Fit

**Fit**:
Grau de compatibilidade entre um Lead e uma oferta do Portfólio, de 0 a 10, dado pela parcela dos Critérios da oferta que o Lead atende com Evidência literal. Critério sem informação não soma, e o Fit é nulo quando nenhum critério tem resposta.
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

### Termos do domínio do Beta ([ADR 0010](docs/adr/0010-glossario-e-fronteiras-de-dominio.md), Aceita)

Os nomes técnicos em inglês são os das entidades da ADR 0010, Aceita desde 19/12/2026. Os nomes, as chaves de identidade e as regras de identidade estão aceitos, e mudá-los é uma nova decisão. As três chaves do **Catálogo público** e a indexação por CNPJ raiz e CNPJ completo foram aceitas pelo mantenedor em 21/12/2026, conforme [registro por agente na #249](https://github.com/RafaelMKn/Sift/issues/249). Seguem como proposta os demais detalhes de contrato do catálogo e os módulos que ainda não existem. O Catálogo público em si (compartilhado, somente leitura, versionado, sem `workspace_id`) é decisão. Neles, "alvo" quer dizer uma Empresa ou uma Unidade.

**Empresa (`Company`)**:
Empresa avaliada ou candidata dentro de um Workspace, com identificador próprio; o CNPJ raiz a relaciona a outras Empresas, mas não a identifica nem a funde.
_Avoid_: Parceiro, loja, cliente

**Unidade (`Establishment`)**:
Matriz ou filial de uma Empresa, com endereço e, quando existir, CNPJ completo, que a identifica de forma única no Workspace.
_Avoid_: Parceiro, loja

**Apelido (`Alias`)**:
Nome alternativo de um alvo (razão social, nome fantasia, nome numa fonte), com a origem do nome. Nome igual não funde alvos.
_Avoid_: Duplicata, nome canônico

**Identidade de recurso (`ResourceIdentity`)**:
Identificador canônico de um recurso externo (domínio registrável, URL canônica ou perfil de plataforma; em proposta, também uma entrada do Catálogo público). Um recurso pode aparecer em várias Unidades sem fundi-las.
_Avoid_: Dono do site

**Ocorrência de fonte (`SourceOccurrence`)**:
Aparição de um recurso, ou de uma entrada do Catálogo público, numa fonte e numa execução, com a política da fonte vigente.
_Avoid_: Resultado de busca solto

**Snapshot**:
Captura datada e imutável do conteúdo coletado numa fonte, com o hash do conteúdo. Não é o snapshot do Portfólio usado na reanálise nem o `snapshot_fila` do esquema legado.
_Avoid_: Cópia da página, cache

**Observação de campo (`FieldObservation`)**:
Valor de um campo lido de um Snapshot, com origem, política da fonte, versão e datas. Sempre preserva os vínculos de origem (Snapshot, Ocorrência de fonte e Identidade de recurso). O alvo é opcional (Empresa, Unidade ou nenhum) e só se atribui quando a evidência resolve exatamente uma Empresa ou uma Unidade do Workspace: cabe à Unidade quando o trecho cita o CNPJ completo ou o endereço de uma só, à Empresa quando o trecho identifica uma só sem identificar a unidade, e fica sem alvo nos demais casos, como um CNPJ raiz que tem duas Empresas (condições decididas na pergunta 3 da #105, opção A; regra de identidade 3 da ADR 0010). Uma nova leitura acrescenta; não sobrescreve.
_Avoid_: Dado atual, atributo

**Execução de prospecção (`ProspectingRun`)** e **Execução de investigação (`InvestigationRun`)**:
A primeira descobre candidatos a partir de um plano de consulta congelado; a segunda investiga um alvo. Cada uma emite **Eventos de execução (`RunEvent`)**, e a investigação se divide em **Itens de trabalho (`WorkItem`)**. O estado da execução é separado do estado de qualificação.
_Avoid_: Job, tarefa solta

**Afirmação (`Claim`)**:
Declaração sobre um alvo, sustentada por Evidência, num destes estados: observado, estimado, desconhecido, conflitante, restrito ou desatualizado.
_Avoid_: Fato, verdade

**ICP** e **Política de qualificação (`QualificationPolicy`)**:
O ICP reúne critérios obrigatórios, impeditivos e opcionais do cliente ideal; a Política reúne os gates e os limiares. Ambos são versionados.
_Avoid_: Perfil de cliente solto

**Qualificação (`Qualification`)** e **Resultado de gate (`GateResult`)**:
A Qualificação é o veredito de um alvo para uma oferta do Portfólio, sob uma Política, nos estados `actionable`, `pending`, `ineligible`, `blocked` e `stale`. Cada Resultado de gate registra um gate dentro dela.
_Avoid_: Score geral, aprovação manual direta

**Lista de Leads (`LeadList`)** e **Exportação (`ExportRun`)**:
A Lista reúne alvos por oferta, com histórico de entrada e saída. A Exportação é uma geração de arquivo, com o retrato da seleção, os direitos e a finalidade daquele momento.
_Avoid_: Planilha do kit

**Catálogo público**:
Conjunto de dados abertos da RFB e do OpenStreetMap, compartilhado entre Workspaces, somente leitura, versionado e sem `workspace_id`. Um Workspace extrai valores dele como Ocorrência de fonte e Observação de campo. Em proposta, ainda sem decisão: apontar para uma entrada pela tripla `(fonte, versão do catálogo, chave natural)` e nunca copiar o registro.
_Avoid_: Base de leads, cadastro do Workspace

**Oportunidade**:
Ligação entre um alvo e uma oferta do Portfólio: os sinais observados, a hipótese, as condições, as contraindicações e a pergunta de validação, com o Fit e um estado (`fundamentada`, `pendente` ou `contraindicada`).
_Avoid_: Score de venda, lead quente

**Briefing**:
Resumo comercial de uma só Oportunidade, com fatos, hipóteses e perguntas separados; o fato vem do Claim, e o texto escrito por uma pessoa fica marcado como dela.
_Avoid_: Script de vendas, mensagem pronta

## Termos aposentados

Termos do protótipo de origem que não devem mais aparecer em novas especificações, código ou interface:

- **Appmax**: Marca e regras específicas do protótipo de origem.
- **Squad (`enterprise`, `growth`, `digital`, `long_tail`)**: Subtimes internos de CS da Appmax; substituídos por **Segmento e Porte**.
- **Card do kit / `portfolio-appmax.csv`**: Lista fixa de 10 cards / 12 produtos de pagamento; substituída por **Portfólio** configurável por Workspace.
- **Parceiro**: Sinônimo legado de lojista em processo de entrada na Appmax; substituído por **Lead**.
