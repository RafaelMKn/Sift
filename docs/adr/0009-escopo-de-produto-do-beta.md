# 0009 · Escopo de produto do Beta

Status: Aceita

Data: 18/12/2026. Aceita em 19/12/2026.

Este registro consolida o escopo de produto do Beta. As seções 1 a 7 são **Aceita**, conforme a decisão registrada na [issue #11](https://github.com/RafaelMKn/Sift/issues/11#issuecomment-7858260117). Esse registro na issue foi escrito por um agente de IA do time e relata a decisão do mantenedor; não é texto do mantenedor. A seção [Pendências](#pendências) continua **Proposta**: são valores de partida, configuração versionada e calibrável no piloto, sem valor fixo no código. Eles serão fechados num ADR novo depois da calibração.

## Contexto

As decisões de produto do Beta estão espalhadas pelo [registro de decisões](../decisoes.md) e pelos ADRs anteriores. Este registro reúne tudo num lugar só e separa a regra aceita do que ainda será calibrado. O escopo é o decidido na [issue #11](https://github.com/RafaelMKn/Sift/issues/11#issuecomment-7858260117), pelo registro de agente descrito acima; os pontos que o registro de decisões e os ADRs já trazem estão citados com link ao longo do texto.

## Decisão

### 1. Prospecção avulsa

- Cada execução de prospecção é disparada por uma pessoa. Não há agendamento recorrente.
- Duplicar uma pesquisa cria uma execução nova. A duplicação não é um agendamento.
- A pessoa define objetivo, ICP e oferta, meta, escopo e orçamento. A aprovação dos candidatos pode ser automática ou manual, e os dois modos compartilham a mesma execução.
- O orçamento é confirmado antes de a execução começar. A meta não é prometida.
- A entrada por URL e por CSV continua valendo como complemento da prospecção.
- Atualizar o catálogo (RFB e OpenStreetMap) não dispara investigação comercial periódica.
- Listas dinâmicas recomputam associação e ranking somente dentro de execuções autorizadas e nunca iniciam acesso à rede.

### 2. Investigação híbrida automática e adaptativa

- Um roteador central e determinístico decide as ações. Os adaptadores não chamam outros adaptadores.
- A IA só propõe ações de uma lista enumerada, citando a pista, os campos e as evidências. A política valida cada proposta, e sempre há um caminho determinístico sem IA.
- Ações, tempo, bytes e tokens são reservados de forma atômica. O consumo é limitado mesmo quando a meta não é atingida, e os motivos de parada ficam registrados.
- Uma parada por falta de pistas não conta como reprovação do lead.
- A coleta de sites usa HTTP primeiro (HTTPX e parser). O navegador só renderiza quando isso é permitido e nunca serve para contornar bloqueio. Pela [decisão 9](../coleta/politicas-fontes.md#decisões-registradas), o Crawl4AI não será usado; em 19/12/2026, a `main` ainda tinha o extra `crawl` em `pyproject.toml` e referências em `src/raio_x/coleta.py`. O [registro de decisões](../decisoes.md) já marca o passo 4 do fluxo como substituído quanto ao Crawl4AI.
- A coleta respeita apenas páginas públicas sem login, o robots.txt e os termos do site, com no máximo 1 requisição por segundo por domínio, ou o Crawl-delay quando for maior.
- Pesos e limites do orçamento são calibráveis e não ficam fixos no código como verdade.

### 3. Os oito gates obrigatórios

- Um lead só é acionável quando passa nos oito gates, combinados por E lógico: identidade confirmada, cadastro ativo, ICP, Fit elevado, oportunidade fundamentada, contato elegível, abordagem da mesma oferta e ausência de bloqueios.
- Gate falho, desconhecido ou bloqueado impede a entrega. A revisão humana não contorna um gate.
- A pessoa pode confirmar que um site que não mostra CNPJ é da empresa. A confirmação tem nome, motivo e trecho do site, e é o dado do gate de identidade. Ela não vale quando o site mostra algum CNPJ, e os outros sete gates continuam iguais ([#372](https://github.com/RafaelMKn/Sift/issues/372)).
- O Fit de uma oferta não se combina com a hipótese de outra.
- Mudança de evidência, de ICP ou de contato invalida a qualificação.
- A meta conta unidades únicas.
- Os estados de qualificação são `actionable`, `pending`, `ineligible`, `blocked` e `stale`, separados do status operacional da execução.

### 4. ICP proposto pela IA a partir de clientes ganhos e perdidos

- No Beta, a IA pode propor um ICP a partir do histórico comercial (clientes ganhos e perdidos), importado por CSV, sem integração com CRM.
- Cada critério proposto cita os clientes que o sustentam e quantos ganhos e perdidos ele separa. Critério sem evidência suficiente aparece como "insuficiente" e nunca é inventado.
- O ICP proposto abre como rascunho e só vira versão ativa com aprovação humana explícita.
- Os ganhos e perdidos servem de conjunto de validação (backtest) do ranking. O resultado aparece junto da versão do ICP.
- O histórico comercial fica no workspace e nunca entra em exportação.
- A IA que propõe o ICP segue o [ADR 0004](0004-provedor-ia-hibrido-e-compliance-claude.md): provedor por API key e `claude` CLI só no modo local pessoal, nunca em ambiente multiusuário.

### 5. Ranking e listas

- O ranking é explicável e versionado: mostra a contribuição de cada critério e suas evidências, ordena de forma determinística entre os elegíveis e desempata de forma estável.
- Nenhuma nota compensa um gate. Valor desconhecido não vira zero, e versões não se misturam.
- A interface não chama o score de "chance de compra". O potencial de 0 a 100 fica separado do ranking.
- Só leads com os oito gates entram na projeção acionável das listas. Uma mudança de gate retira o lead da projeção, e a remoção preserva o histórico.
- A exportação revalida gates, atualidade, fonte e supressão no momento em que é gerada. Uma exportação antiga não vale como autorização permanente.

### 6. Fora do Beta

- Sem cron comercial nem campanha recorrente.
- Sem editor visual de scraping ou de fluxo.
- Sem CRM. O retorno de reuniões e contratos é manual.
- Sem disparos automáticos: o Sift não envia mensagens.
- Login, múltiplos workspaces e Postgres multi-tenant ficam para a Fase 2, de acordo com o [registro de decisões](../decisoes.md) (Q10) e o [ADR 0003](0003-banco-de-dados-postgres.md).
- A API do Google Maps não é contratada.

### 7. Reconciliação com o ADR 0005

O [ADR 0005](0005-portfolio-configuravel-e-design-atelie.md) já registra o TailAdmin, a fonte Outfit e o tema preto como padrão, e o índice reflete isso. A única divergência é o nome do arquivo, que mantém o trecho `design-atelie`. O nome não muda, porque o `AGENTS.md` e o índice apontam para ele. Foi acrescentada ao ADR 0005 uma nota de que o nome do arquivo é histórico, que remete à Atualização de 09/12/2026 do próprio ADR 0005.

## Pendências

Esta seção continua **Proposta**. Os valores abaixo são hipóteses de partida e nenhum foi calibrado. Nenhum deles tem fonte registrada (medição, estudo ou decisão): cada valor é uma hipótese de partida sem fonte, a calibrar. Ficam como configuração versionada e calibrável no piloto, sem valor fixo no código, e serão fechados num ADR novo depois da calibração.

| Item | Valor de partida | Como calibrar |
| --- | --- | --- |
| Limiar do gate "Fit elevado" | Fit 7 numa escala até 10, ou seja, Fit 7 ou 10. Hipótese de partida sem fonte, a calibrar. A frase é ambígua e não fixa o limiar: ele continua pendente e fica para o ADR novo de calibração. | Backtest com o histórico de ganhos e perdidos e um piloto |
| Pesos do ranking | 40% Fit, 25% ICP opcional, 20% força da oportunidade, 15% cobertura. Hipótese de partida sem fonte, a calibrar. | Editor de pesos, backtest e piloto |
| TTL e freshness | 14, 30 e 7 dias. Hipótese de partida sem fonte, a calibrar. Não está definido a que classe de dado cada valor se aplica. | Política de atualidade, cache e piloto |
| Orçamento por execução | Sem valor definido. A reserva cobre ações, tempo, bytes e tokens. A unidade mostrada na confirmação ainda não está definida. | Política de limites de investigação |
| Limites de investigação | 3 saltos, 5 páginas e 8 ações. Hipótese de partida sem fonte, a calibrar. | Política de limites de investigação |
| Tamanho mínimo da amostra para a IA propor um ICP | Sem valor definido. Abaixo dele, o Sift mostra um aviso explícito e não produz um ICP silencioso. | Backtest com o histórico de ganhos e perdidos |

O mapeamento dos prazos de validade (TTL) e a unidade do orçamento seguem a mesma regra: configuração versionada e calibrável no piloto, conforme o [registro na issue #11](https://github.com/RafaelMKn/Sift/issues/11#issuecomment-7858260117).

## Consequências

- As issues de implementação passam a ter uma referência única de escopo. Uma decisão nova ou alterada entra num ADR novo, que aponta para este, sem reescrevê-lo.
- Os valores das Pendências não podem aparecer no código como constantes fixas. Eles entram como configuração versionada e calibrável.
- Para verificar este registro: `scripts/checar-adr.py` valida o campo de status.
- Quando revisitar: ao calibrar os limites de investigação, o ranking e o ICP por backtest ou piloto, para fechar as Pendências num ADR novo.
