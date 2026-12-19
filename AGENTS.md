# Sift

Plataforma de prospecção e qualificação de leads com evidência.

## Antes de implementar

- **Implemente somente a partir de uma issue designada.** Consulte o [tracker](docs/agents/issue-tracker.md) para escopo e critérios de aceite.
- [Como contribuir](CONTRIBUTING.md) e [regras do gate de PR](docs/engenharia/pr.md).
- Trabalhe em [worktree isolado](docs/engenharia/runbooks/worktrees.md). Não edite o checkout principal nem copie `.env` real para o worktree. Nunca adicione credenciais ao Git ou use dados de clientes em fixtures.
- Não faça push direto na `main` nem contorne os checks. Quando autorizado, use `./scripts/mesclar-pr.sh N`, conforme a [governança](docs/engenharia/governanca.md).

## Comandos e entrega

- `./subir.sh`: inicia a aplicação localmente.
- `./verificar.sh tudo`: roda os checks de Python e web. Use `./verificar.sh py` ou `./verificar.sh web` para iterações por grupo.
- Siga a [Definition of Done do P0](docs/engenharia/definition-of-done.md) e preencha o [template de PR](.github/pull_request_template.md).

## Referências vigentes

- Produto: [glossário](CONTEXT.md), [escopo de produto do Beta (ADR 0009)](docs/adr/0009-escopo-de-produto-do-beta.md), que é a referência de escopo, [ADRs](docs/adr/README.md), [compliance dos provedores de IA](docs/adr/0004-provedor-ia-hibrido-e-compliance-claude.md) e o [registro de decisões de 07/12/2026](docs/decisoes.md), mantido como histórico.
- Design: **TailAdmin**, layout “Painel clássico” (variante A), com tema preto padrão ([ADR 0005](docs/adr/0005-portfolio-configuravel-e-design-atelie.md)).
- Engenharia: [testes](docs/engenharia/testes.md), [CI](docs/engenharia/ci.md), [lint](docs/engenharia/lint.md), [tipos](docs/engenharia/tipos.md) e [contratos](docs/engenharia/contratos.md).
- [Mapa da arquitetura](docs/arquitetura.md) e [índice de runbooks](docs/engenharia/runbooks/README.md).
