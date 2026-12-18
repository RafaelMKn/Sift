# 0003 · Banco de dados Postgres alimentado pelo JSON do pipeline

Status: Adiada para a Fase 2 (SaaS multi-tenant) — no Beta o Sift usa persistência local simples (ver [ADR 0005](0005-portfolio-configuravel-e-design-atelie.md) e [`docs/decisoes.md`](../decisoes.md) Q10 e Q14).

Data: 05/12/2026 (status atualizado em 07/12/2026).

## Contexto

Hoje o estado do Raio-X 360 fica em arquivos: `saida/resultado.json`, `saida/md/NNN.md`, os CSVs de HIL em `data/` e o `pacote_agente` do `schema_lead.json`. O back e o front ainda não existem. Eles precisam ler a fila das 100 lojas, o raio-x de cada linha e os rankings de fit. A tela de HIL precisa registrar decisões.

O `main` acrescentou o portfólio Appmax (`dados/portfolio-appmax.csv`), o spec de fit por produto (`.scratch/fit-por-produto/spec.md`), as regras determinísticas de pontuação v1.0.0 (`docs/agents/guardrails/regras_pontuacao.py`) e a validade como decisão binária (`.scratch/validade-da-empresa/spec.md`). Essas peças definem boa parte do que o banco precisa guardar.

Este ADR registra as decisões de 05/12/2026. O detalhamento operacional (mapeamento, seeds e DDL) está em `src/raio_x/db/migrations/` e `src/raio_x/db/seed.py`.

## Decisão

### Papel do banco e ambiente

- O pipeline continua gravando JSON. Um importador (`src/raio_x/repositorio.py`) carrega o JSON no Postgres ao fim de cada etapa. Os testes offline e o comando `raio-x` com JSON continuam funcionando.
- O Postgres 16 roda em Docker local (`db/docker-compose.yml`).
- As migrações são SQL puro numerado em `src/raio_x/db/migrations/NNNN_*.sql`, dentro do pacote para que o back as receba com `pip install`, aplicado por `raio-x db migrar`. A versão aplicada fica numa tabela. O importador usa `psycopg`, sem ORM.
- O banco nasce no branch `tests/coleta-de-urls`, que foi compatibilizado com o `main` e integrado a ele. O seed lê o portfólio em `dados/portfolio-appmax.csv`. Levar esse arquivo para `data/` e `regras_pontuacao.py` para `src/raio_x/` (ADR 0002) fica para quando o código legado for movido.

### Quem escreve

- O importador é o único escritor das tabelas do pipeline.
- O back ou a tela de HIL escreve somente em `decisao_hil` e em `entrada` com `origem = hil` (URL corrigida ou fonte nova). O pipeline reprocessa essa entrada.
- Nenhuma execução importada recebe UPDATE. A decisão humana nunca escreve numa dimensão. Ela só gera entrada nova para reprocessar, conforme o spec da coleta: a intervenção humana, por si só, não libera a IA.

### Identidade

- `entrada` é a linha. Ela guarda `id_origem` (o `id` da planilha, como texto), `url_bruta` e `origem ∈ {planilha, consulta_ao_vivo, hil}`. A chave é `UNIQUE(lote_id, id_origem)`.
- `lote` agrupa entradas: `planilha_kit`, `consulta_ao_vivo`, `reprocessamento_hil`.
- `parceiro` agrupa entradas da mesma loja. A chave natural é `dominio_normalizado`. Em rede social ou marketplace, a chave é `plataforma + handle do vendedor`, a partir do vínculo registrado na coleta.
- A análise fica na entrada. O parceiro só agrupa, deduplica e evita repetição nos rankings.
- Tudo que nasce no pipeline tem PK `uuid`. Datas usam `timestamptz` em UTC, e o front exibe em America/Sao_Paulo.

### Histórico

- Cada processamento cria uma `execucao` append-only. A entrada aponta para a execução vigente.
- O pipeline carimba no JSON `rodada_id` (uuid), `iniciada_em`, a versão do código e o modelo. O importador faz upsert por (`rodada_id`, entrada), o que torna a reimportação segura.
- A execução tem várias `etapa`s: guardrails_url, coleta, guardrails_crawl, verificacao, liberacao, analise, validade, fit. Cada uma guarda status, payload JSONB cru, modelo, versão, início e fim.

### Granularidade

O modelo é híbrido. O que o front filtra, ordena ou referencia vira coluna. Os payloads crus (Crawl4AI, veredito do LLM, sinais G19–G21, saída do agente) ficam em JSONB na etapa.

- **Status:** cada módulo guarda o valor cru como texto e uma coluna canônica `decisao ∈ {aprovada, hil, bloqueada, duplicada}`. `REVISAR` (`guardrails_url`) e `HITL` (`guardrails_lead`) viram ambos `hil`. O status da fila é derivado numa view: `bloqueada | duplicada | aguardando_hil_entrada | inconclusiva | parcial | completa | descartada_hil | aprovada_hil`. O banco não espera a unificação dos guardrails.
- **Markdown coletado:** coluna `text` na execução, com `markdown_sha256`. A conferência literal dos trechos (opção (c) do ADR 0001, já feita pelo G22) passa a ser uma query.
- **Evidência:** tabela própria (execução, URL da fonte, trecho literal, data da coleta, `observado | estimado`, base da estimativa), ligada a cada uso por tabelas de junção. Um trecho citado por várias etapas é uma linha só, com `UNIQUE(execucao_id, fonte_url, sha256(trecho))`.
- **Fato:** tabela `fato` (execução, campo, valor JSONB, `observado | estimado`) com junção para evidência. Os campos são os do motor de pontuação: `checkout_proprio`, `meios_pagamento`, `modelo_receita`, `numero_produtos_aprox`, `plataforma`, `segmento`, `ticket_medio_faixa`, `tipo_produto`, `vende_em_marketplaces`, `opera_internacional`, `categorias_risco`.
- **Avaliação de dimensão:** uma linha por execução × dimensão (comercial, cs, suporte, risco). Guarda status (`liberada | pendente | nao_validada`), nota, `escala`, `criterio_versao`, squad (só CS), justificativa e `origem ∈ {llm, regras}`. As views comparam só notas da mesma versão de critério.
- **Validade:** a validade da empresa é uma decisão binária, não uma nota (spec de validade no `main`). A tabela `validade` guarda, por execução, o canal avaliado, `estado ∈ {concluido, pendente}`, `decisao ∈ {sim, nao}` (só quando concluído), motivo, regra aplicada e a prova necessária quando pendente. As provas vão por `validade_evidencia`.
- **Achado:** uma tabela para alerta de risco, ponto de atenção, divergência, sinal de reputação e conteúdo hostil, com dimensão, texto e gravidade. Liga-se a evidência por junção. Uma divergência que gera pendência liga `achado` → `pendencia`.
- **Pendência e decisão HIL:** `pendencia` guarda dimensão, motivo e `origem ∈ {guardrail, verificacao, trava, pontuacao, fit}`. `decisao_hil` tem `escopo ∈ {pendencia, parceiro_guardrail}` e `valida_ate`. As decisões por parceiro × guardrail substituem `aprovacoes_hitl.csv` e `evidencias_hitl.csv`. O `guardrails_lead.py` passa a ler a view de aprovações vigentes, com fallback para o CSV.
- **Revisor:** tabela `revisor` com uma lista fixa do time, sem senha.

### Nota de potencial e squad vêm do LLM

A nota oficial de potencial é a `comercial.nota_potencial` do agente de análise, e o squad oficial é o do agente. Para o squad ser filtrável, o `schema_saida_agente.json` ganhou `cs.squad` como enum (`enterprise | growth | digital | long_tail`). `squad_justificado` continua sendo a justificativa.

Isso contraria o `regras_pontuacao.py` v1.0.0 do `main`, que diz que "a nota é calculada por código e o agente não muda a nota". Hoje essa pontuação determinística não entra no banco. A coluna `origem` de `avaliacao_dimensao` permite gravá-la depois, com `origem = regras`, sem migração. As views filtram `origem = llm`. A tabela `fato` continua existindo para essa comparação e para auditoria.

### Produto e fit

- `produto` tem os **12 itens avaliáveis** do spec de fit. Uma coluna `card_kit` agrupa Antecipação, Split e Compra Protegida no último dos 10 cards de `portfolio-appmax.csv`. Necessidades, sinais, restrições e critérios dos níveis 3 e 7 ficam em JSONB com `versao_matriz`.
- `fit` é execução × produto, com `estado ∈ {pontuado, proibido, revisao, sem_dados}`, nota `IN (0, 1, 3, 7, 10)` ou nula, critério alcançado, `versao_matriz`, `por_que`, `por_que_nao`, `o_que_falta` e lacunas. Liga-se a evidência por `fit_evidencia`.
- A nota de fit vem do modelo dos colegas (`decisoes-fit.md`, decisões 1 e 5). A frente de compatibilidade grava separadamente a validação **sim ou não** de cada critério da matriz, em `comprovado_3`, `comprovado_7` e `comprovado_10` (nulo quando não verificado).
- Uma pendência na dimensão Risco bloqueia o fit: estado `revisao`, nota nula, pendência com `origem = fit` (`decisoes-fit.md`, decisão 4).
- O squad não é copiado para o fit. Uma view junta o fit com a avaliação CS da mesma execução e mostra `squad_pendente` quando ela não existe.
- "Leads por produto" e "produtos por lead" são views com a ordenação do spec: nota decrescente, desempate por id crescente ou nome do produto.
- Os catálogos de regras (P01–P13, R01–R03, I01–I04, A01–A04, tags) ficam só no código. O banco guarda os códigos como `text`.

### Fila

A posição na fila é calculada por uma view no dia a dia. Toda entrega gera um `snapshot_fila` (data, critério e versão, posição por entrada) que congela o que foi entregue.

### Percepção dos usuários e reputação

Já entram como estrutura:

- `fonte_externa`: tipo, URL e o estado `sem_dados` que o spec exige.
- `review`: texto, nota, data e autenticidade. O nome evita confusão com `avaliacao_dimensao`.

Temas e tendências ficam em JSONB até o método ser definido.

## Consequências

- O `pipeline.py` precisa carimbar `rodada_id`, versão e modelo, e cada tentativa da coleta precisa gravar `coletado_em`. Isso atende à issue da data da coleta nas evidências.
- O G22 (`validar_saida_agente`) ainda não confere o enum `cs.squad`. O prompt já pede o campo.
- O contrato de integração passa a ter no banco um destino concreto para cada campo.
- O `guardrails_lead.py` muda de fonte para as decisões HIL. Isso precisa ser combinado com quem mantém o código legado.
- Rankings e status da fila são views. Uma mudança de critério não regrava dados.
- A decisão "nota do LLM" pode ser revista sem migração, trocando o filtro de `origem` nas views.
