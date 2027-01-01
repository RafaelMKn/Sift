# Decisões de arquitetura (ADRs)

| ADR | Decisão | Status |
| --- | --- | --- |
| [0001](0001-verificacao-de-evidencia-por-llm.md) | Verificação de evidência por LLM | Aceita no núcleo; critérios e provedor atualizados pelos ADRs 0004 e 0005 |
| [0002](0002-pacote-raio-x.md) | Pacote `raio_x` em `src/` e dados em `data/` | Aceita |
| [0003](0003-banco-de-dados-postgres.md) | Postgres alimentado pelo JSON do pipeline | Adiada para a Fase 2 |
| [0004](0004-provedor-ia-hibrido-e-compliance-claude.md) | Provedor de IA híbrido e limites de compliance para assinatura Claude | Aceita |
| [0005](0005-portfolio-configuravel-e-design-atelie.md) | Portfólio configurável, análise multi-nicho, design TailAdmin e persistência local no Beta | Aceita; o item de design foi substituído pelo TailAdmin |
| [0006](0006-governanca-sem-protecao-de-branch.md) | Governança da main antes do ruleset (plano gratuito) | Substituída pela 0012 |
| [0007](0007-camadas-e-erros.md) | Camadas e erros | Aceita |
| [0008](0008-persistencia-e-isolamento.md) | Persistência local, migrações e isolamento por workspace | Aceita |
| [0009](0009-escopo-de-produto-do-beta.md) | Escopo de produto do Beta: prospecção avulsa, investigação híbrida, oito gates, ICP proposto pela IA, ranking e listas | Aceita; a seção Pendências segue como Proposta, calibrável no piloto |
| [0010](0010-glossario-e-fronteiras-de-dominio.md) | Glossário e fronteiras de domínio do Beta | Aceita |
| [0011](0011-armazenamento-beta.md) | Armazenamento do Beta: transacional, catálogo e snapshots | Aceita |
| [0012](0012-governanca-da-main-com-ruleset.md) | Governança da main com ruleset no repositório público | Aceita |
| [0013](0013-criterios-da-oferta-e-fit-por-soma.md) | Até 10 Critérios por oferta e Fit calculado por soma | Proposta |

Para uma decisão nova, copie o [template](template.md) para `NNNN-slug.md`, com o próximo número, e adicione uma linha ao índice. No cabeçalho (antes da primeira seção), use uma única linha `Status:` com exatamente `Proposta`, `Aceita`, `Substituída` ou `Adiada`. Ponha explicações e links para decisões sucessoras em parágrafos separados; o validador só preserva os qualificadores históricos dos ADRs 0001 a 0004. Não reescreva a decisão histórica para registrar sua substituição: indique o status e aponte para o registro novo.

Na raiz, rode `.venv/bin/python scripts/checar-adr.py`. Veja também o [mapa da arquitetura](../arquitetura.md).
