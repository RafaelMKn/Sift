# Como contribuir com o Sift

O Sift é software livre sob a licença [AGPL-3.0](LICENSE). Ao participar, você concorda em seguir o [Código de Conduta](CODE_OF_CONDUCT.md). Esta página tem duas partes: a **contribuição por issue**, aberta a qualquer pessoa, e o **fluxo de PR**, restrito a quem é colaborador do repositório.

**O repositório só aceita pull requests de colaboradores.** Quem não é colaborador contribui abrindo uma issue; não abra fork nem PR.

Para relatar uma vulnerabilidade, **não abra issue**: siga a [política de segurança](SECURITY.md).

## Para quem contribui de fora

A contribuição externa é feita por **issue**, usando os formulários do repositório (abrir uma issue exige login no GitHub):

- [Relato de bug](https://github.com/RafaelMKn/Sift/issues/new?template=bug.yml): algo não funciona como esperado.
- [Proposta de funcionalidade](https://github.com/RafaelMKn/Sift/issues/new?template=feature.yml): uma melhoria ou uma funcionalidade nova.

Antes de abrir:

- Procure nas issues abertas e fechadas se o assunto já existe; se existir, comente nela em vez de abrir outra.
- Não cole segredos, tokens, `.env`, dados de clientes ou páginas coletadas de terceiros. Anonimize o que for necessário para reproduzir.
- Para mudanças grandes, descreva a proposta na issue. Use o [glossário](CONTEXT.md) e as [decisões de arquitetura](docs/adr/README.md) para alinhar termos e implementação.

A triagem usa os [labels do repositório](docs/agents/triage-labels.md); quem abre a issue não precisa aplicar labels. Quando uma proposta é aceita, a implementação e o PR ficam com um colaborador.

## Para colaboradores: do código ao PR

As etapas abaixo valem para quem tem acesso de colaborador ao repositório. O PR parte de uma branch do próprio repositório e referencia uma issue aberta (o gate de PR confere isso).

### 1. Branch e commits

1. Clone o repositório e crie a branch a partir da `main` atualizada, com o nome `<tipo>/N-<slug>`, em que `N` é o número da issue. Exemplo: `fix/53-corrige-origem`. O gate rejeita branch fora desse formato.
2. Faça commits pequenos, com mensagens em [Conventional Commits](https://www.conventionalcommits.org/pt-br/).
3. Assine cada commit com `Signed-off-by` (veja [DCO](#dco-signed-off-by)).
4. Não copie `.env` real, credenciais ou dados de clientes para o repositório.

### 2. Rode as verificações localmente

Requisitos: Python 3.12, [uv](https://docs.astral.sh/uv/) e o Node definido em [`.nvmrc`](.nvmrc). Na raiz do clone:

```bash
uv sync --frozen --python 3.12 --extra web --extra db --extra dev --extra crawl
(cd web && npm ci --no-audit --no-fund)
.venv/bin/pytest -q
./verificar.sh tudo
```

Use `./verificar.sh py`, `./verificar.sh web` ou `./verificar.sh docs` para iterar por grupo, e `./verificar.sh e2e` quando alterar jornadas críticas (veja [E2E](docs/engenharia/e2e.md)). Uma etapa que sai como `PULADO` (ferramenta ausente na sua máquina) não foi verificada: informe quais etapas foram puladas no PR. Para outros binários, consulte as instruções de [segurança](docs/engenharia/seguranca.md), [qualidade](docs/engenharia/qualidade.md) e [contratos](docs/engenharia/contratos.md). Antes de pedir revisão, confira a [Definition of Done](docs/engenharia/definition-of-done.md): para cada regra nova, entregue a documentação, o check e, quando aplicável, o caso conforme e o canário.

### 3. Abra o PR

Abra o PR da sua branch para a `main`, com o [template](.github/pull_request_template.md) preenchido:

- **Título** em Conventional Commits: `tipo(escopo): descrição`, por exemplo `fix(coleta): corrige origem`. O escopo é opcional.
- **`Closes #N`** em linha própria, com o número da issue. O número deve ser o mesmo da branch.
- **`Autor:`** com o seu nome ou login, em uma única linha.
- **`## Evidência`** com `Comando:` e `Resultado:` preenchidos: os comandos que você rodou e a saída observada.
- **`Revisão independente: <quem> — <veredito>`**, em uma única linha. O revisor precisa ser outra pessoa ou outro modelo, distinto do autor. Num PR recém-aberto, o check `Issue, evidência e revisão` fica vermelho até essa linha ser preenchida com a revisão feita; isso é esperado. Detalhes nas [regras do gate de PR](docs/engenharia/pr.md).

Resolva as falhas e os achados da revisão no mesmo PR. Só quem tem acesso de escrita aplica labels e faz o merge.

### DCO (`Signed-off-by`)

O Sift usa o [Developer Certificate of Origin 1.1](https://developercertificate.org/): ao assinar um commit, você declara que tem o direito de enviá-lo sob a licença do projeto. Adicione a linha de assinatura com `git commit -s`:

```text
Signed-off-by: Seu Nome <seu-email@example.com>
```

O e-mail deve ser o que está configurado no seu `git`; se não quiser expor o seu, use o endereço `noreply` do GitHub. Para assinar commits que já existem: `git rebase --signoff main` e depois `git push --force-with-lease` na sua branch. Ainda não há check automático de DCO no CI; a conferência é feita na revisão.

## Fluxo interno (mantenedores e agentes do time)

Estas regras valem para quem tem acesso de escrita e trabalha com o fluxo de worktrees, gates e agentes do projeto, além das etapas da seção anterior.

1. **Issue.** Use o [tracker no GitHub](docs/agents/issue-tracker.md). Confirme a issue designada, o escopo e os critérios de aceite antes de editar.
2. **Worktree.** Siga o [runbook de worktrees](docs/engenharia/runbooks/worktrees.md). Para publicar, use `doit/sift-issue-N` ou `<tipo>/N-<slug>`, com o número da issue. Em um run `/doit`, trabalhe na branch designada; a branch interna do run não é a de publicação. Confirme o hook `pre-push`. Não copie `.env` real, credenciais ou dados de clientes.
3. **Checks locais.** Rode os comandos da seção anterior na raiz do worktree. Use a [Definition of Done](docs/engenharia/definition-of-done.md) antes de pedir revisão.
4. **PR.** Quando autorizado a publicar, abra um PR para `main` usando o [template](.github/pull_request_template.md) e as [regras do gate](docs/engenharia/pr.md). Use título Conventional Commits, `Closes #N` (em linha própria) e evidência com os comandos e a saída real. Registre autor e revisão independente. Para [caminhos sensíveis](qualidade/caminhos-sensiveis.txt), inclusive as [regras de controle](docs/engenharia/governanca.md#regras-de-controle), siga a ordem da [governança](docs/engenharia/governanca.md#revisão-de-caminhos-sensíveis): laudo do QA, parecer do revisor de IA, label `revisao-humana` aplicado por quem faz o merge e merge com o CI verde.
5. **Checks remotos.** Confira os checks do SHA atual no PR e registre os links de CI e dos canários aplicáveis. Resolva falhas e achados da revisão antes do merge. Se um check não rodou, registre qual e por quê.
6. **Merge.** Só com autorização, execute `./scripts/mesclar-pr.sh N` (aqui `N` é o número do PR). O [fluxo de governança](docs/engenharia/governanca.md) explica o squash, o hook e a auditoria pós-merge. Não faça push direto na `main`, nem use a interface web para contornar o gate. Os checks obrigatórios estão em [`qualidade/checks-obrigatorios.txt`](qualidade/checks-obrigatorios.txt).

## Checks de documentação

```bash
.venv/bin/python scripts/checar-dod.py
.venv/bin/python scripts/checar-adr.py
bash verificar.d/docs-links.sh
```

Os três checks também rodam via pytest no grupo Python de `./verificar.sh tudo`; `./verificar.sh docs` roda só a verificação de links. O lychee roda com `--offline`: checa links locais e âncoras nos Markdown da raiz, no template de PR e em `docs/`, incluindo os índices de coleta. As páginas brutas coletadas de terceiros ficam fora da varredura. URLs externas não são consultadas.

Use [lychee 0.24.2](https://github.com/lycheeverse/lychee/releases/tag/lychee-v0.24.2). Verifique o SHA-256 do arquivo da sua plataforma antes de extrair e instalar `lychee` em `~/.local/bin` (no `PATH`, sem `sudo`). Para Linux x86_64 glibc, o arquivo é `lychee-x86_64-unknown-linux-gnu.tar.gz`, SHA-256 `1f4e0ef7f6554a6ed33dd7ac144fb2e1bbed98598e7af973042fc5cd43951c9a`. Sem lychee, a etapa local de links é pulada; não declare os links verificados nesse caso. No runner Linux x86_64 do GitHub Actions, o plugin provisiona o binário com versão e checksum fixos antes da primeira execução, se ele estiver ausente. Só o provisionamento usa a rede; a checagem em si permanece offline.

O [workflow CI](.github/workflows/ci.yml) roda em todo PR. O filtro de caminhos vale só para o `push` na `main`, que não dispara quando a mudança afeta somente `docs/`. Registre na evidência a saída dos checks locais de documentação, sem atribuí-la ao CI.

Consulte também o [mapa da arquitetura](docs/arquitetura.md) e o [índice de runbooks](docs/engenharia/runbooks/README.md).
