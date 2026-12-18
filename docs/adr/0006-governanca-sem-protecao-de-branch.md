# 0006 · Governança da main sem proteção de branch

Status: Aceita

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
