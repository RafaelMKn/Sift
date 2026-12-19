# 0006 · Governança da main sem proteção de branch

Status: Substituída

Substituída pela [ADR 0012](0012-governanca-da-main-com-ruleset.md), que registra a `main` protegida por ruleset no repositório público. O texto abaixo é o registro histórico da decisão original.

Correções de leitura (issue #67), sem reescrever o registro: o repositório público tem [`.github/CODEOWNERS`](../../.github/CODEOWNERS), que atribui todos os caminhos ao mantenedor, então a frase "Não há CODEOWNERS" da Decisão não descreve o repositório atual. O arquivo não entra no gate: o ruleset não exige revisão de code owner ([ADR 0012](0012-governanca-da-main-com-ruleset.md), seção 1). A frase da Nota "tag, release e deploy continuam com o mantenedor" não tem regra pública própria; o que vale hoje para tags `v*` é o ruleset de tags lido na ADR 0012 e o [runbook de release](../engenharia/runbooks/release.md). A ordem e a [autorização de merge](../engenharia/governanca.md#autorização-de-merge) vigentes estão no runbook de governança.

## Contexto

O Sift é um repositório privado no GitHub Free. Conforme o [diagnóstico do marco P0](../roadmap/p0-engineering-foundation.md), não há proteção da `main`, rulesets ou checks obrigatórios no servidor. O CI reporta falhas, mas não impede o merge.

## Decisão

- Todas as mudanças entram por PR, inclusive documentação. O hook versionado recusa push direto para `main` sem exceções no hook, e `scripts/mesclar-pr.sh` é a via de merge.
- O script exige título Conventional Commits, checks verdes e `revisao-humana` para [caminhos sensíveis](../../qualidade/caminhos-sensiveis.txt). Não há CODEOWNERS nem aprovação obrigatória no servidor.
- Usar squash com o título do PR como assunto e apagar a branch de origem. A configuração remota está sujeita à autorização descrita no [runbook de governança](../engenharia/governanca.md).
- Em push na `main`, a auditoria confere origem, checks e label e abre uma issue `merge-sem-gate` quando encontra um desvio.

## Consequências

**Risco aceito:** o hook e o script bloqueiam apenas os caminhos locais que os executam. A UI, chamadas diretas e pushes de clones sem o hook ainda podem escrever na `main`. A auditoria detecta evidências de desvio depois da entrada do código; não impede o merge nem comprova que o script foi usado. Quem já pode escrever na `main` também pode alterar os próprios controles. Falhas de API ou ausência de evidência suficiente exigem triagem do resultado da auditoria.

**Merge Queue:** não aplicável ao repositório pessoal atual. Reavaliar se o Sift migrar para uma organização e tiver PRs simultâneos disputando a integração.

## Nota — revisão de caminhos sensíveis e autorização de merge

A revisão que antecede o label `revisao-humana` passa a ser feita por um revisor de IA, um agente distinto do autor, depois do laudo do QA. A ordem está no [runbook de governança](../engenharia/governanca.md#revisão-de-caminhos-sensíveis): laudo do QA, parecer, label e merge, todos no mesmo head SHA. PR sem caminho sensível é mesclado com o laudo do QA e os checks verdes, sem aprovação do mantenedor a cada PR ([autorização de merge](../engenharia/governanca.md#autorização-de-merge)).

O mesmo fluxo vale para os PRs que tocam as [regras de controle](../engenharia/governanca.md#regras-de-controle): laudo do QA, parecer do revisor de IA, label `revisao-humana` aplicado por quem faz o merge e merge com os checks verdes. Os checks obrigatórios não mudam, e tag, release e deploy continuam com o mantenedor. As regras de controle cobrem:

- as listas de caminhos sensíveis e de checks obrigatórios;
- os scripts de merge e de gate;
- os workflows de CI e de governança;
- `.githooks/`;
- o runbook de governança.

O controle técnico ainda confere só o label, não quem revisou nem em qual commit. Como agentes e pessoas podem publicar pela mesma conta, a autoria depende de disciplina até existirem contas separadas. Prender label e parecer ao head SHA ainda não está implementado; até lá, o gate não faz essa amarração.
