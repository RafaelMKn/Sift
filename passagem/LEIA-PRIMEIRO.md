# Passagem do Sift: leia primeiro

Retrato de 22/12/2026, com a `main` em `7df6ae3`. Escrito por um agente de IA (Tech Lead da equipe anterior); não é texto do mantenedor.

Você assume o Sift por 2 ou 3 dias. A equipe anterior está parada e volta depois. Esta pasta existe só na branch `docs/passagem-2026-12-22`: não abra PR dela nem a leve para a `main`.

Se algo aqui divergir do repositório, vale o repositório. Se o GitHub mostrar um estado mais novo que o descrito aqui, vale o GitHub.

## O que é e aonde chegar

O Sift qualifica empresas para prospecção: descobre candidatas, coleta o site delas de forma controlada e só afirma o que consegue sustentar com um trecho literal da página. O objetivo é o **Beta, no fim do marco M6**. O M7 (SaaS) está fora do escopo.

## Ordem de leitura

1. Este arquivo.
2. [ESTADO.md](ESTADO.md): PRs abertos, trabalho pronto sem PR, decisões tomadas e a ordem das próximas issues.
3. [LICOES.md](LICOES.md): os erros que mais reprovaram entregas. Leia antes de programar e de novo antes de pedir revisão.
4. No repositório: `AGENTS.md`, `CONTRIBUTING.md`, `CONTEXT.md` (glossário), `docs/adr/README.md`, `docs/engenharia/governanca.md`, `docs/engenharia/pr.md` e `docs/engenharia/definition-of-done.md`.
5. A issue em que você vai trabalhar, **com os comentários**. Muitas decisões estão só neles.

## O que não fazer

1. **Não crie tag, release nem deploy.** Só com aprovação do mantenedor (`RafaelMKn`) registrada no GitHub.
2. **Não faça push na `main` nem contorne checks.** Todo merge sai por `./scripts/mesclar-pr.sh N`, um PR por vez.
3. **Não mude as regras de controle** (gates, workflows, `qualidade/checks-obrigatorios.txt`, `qualidade/caminhos-sensiveis.txt`, scripts de merge). Estão congeladas até o fim do Beta. As lacunas conhecidas são as issues #130 a #137, para depois.
4. **Não use IA real.** Nada de chave de API nem da sua própria assinatura dentro do produto. Testes `llm` e `rede` não rodam: viram pendência para a prova manual do mantenedor.
5. **Não use dado real** em teste, fixture, documento, commit ou PR: CNPJ, nome, e-mail, telefone, página coletada. O repositório é público.
6. **Não ative fonte externa.** Busca, agregadores, mapas e redes sociais existem só em simulação. O que cada fonte permite está em `docs/coleta/politicas-fontes.md`.
7. **Não edite migração já publicada** em `src/raio_x/db/migrations/`. Crie a próxima.
8. **Não invente comportamento de produto.** Se a issue não responde, comente com a pergunta, as opções e a sua recomendação, aplique `needs-decision` e siga em outra frente.
9. **Não reescreva branch de PR que já tem laudo** (sem rebase, sem force push). Traga a `main` por commit de merge.
10. **Não faça a carga real do catálogo (#116) nem mescle o #229.** Dependem de dados que não estão no repositório e ficam com a equipe anterior.

## Como um PR chega à `main`

1. Issue aberta, com marco. Antes de criar uma, procure duplicata nas issues e nos PRs fechados.
2. Branch `<tipo>/N-<slug>`, em que N é o número da issue, a partir da `main` atual e em worktree próprio.
3. PR em rascunho logo no primeiro commit, para usar o CI do GitHub, que é gratuito neste repositório.
4. Corpo pelo template: `Closes #N`, `Autor:` com o modelo, `Comando:` e `Resultado:` logo abaixo de `## Evidência`. Todo commit com `Signed-off-by` (`git commit -s`).
5. **Revisão por outro modelo.** Se todos os seus agentes usam o mesmo modelo, essa regra não é cumprida, mesmo com o check verde, porque o check só compara os nomes escritos. Separe os papéis: por exemplo, Opus 5.6 escreve e Sonnet 5.6 revisa, ou o contrário.
6. O revisor publica um laudo no PR com o SHA revisado e o veredito `APROVADO PARA MERGE` ou `BLOQUEADO`. Depois, quem faz o merge preenche a linha: `Revisão independente: <nome> (<modelo>) — APROVADO PARA MERGE (head <sha>)`, com o link.
7. **Caminho sensível** (lista em `qualidade/caminhos-sensiveis.txt`; inclui migrações e ADRs): depois do laudo, um segundo revisor, que não seja o autor, publica `REVISÃO SENSÍVEL: OK` no mesmo SHA. Só então quem faz o merge aplica o label `revisao-humana`.
8. Commit novo invalida laudo, parecer e label. Retire o label e recomece a revisão pelo que mudou.
9. Merge com os cinco checks obrigatórios verdes **contra a `main` do momento**.

### Critério de bloqueio do revisor

`BLOQUEADO` só para: achado crítico ou alto, segurança, critério de aceite não atendido, check vermelho por causa do PR, documento que afirma mais do que foi decidido, ou código fora do contrato ou da ADR. O resto vai como `Ressalvas (não bloqueiam)` num laudo aprovado. Da segunda rodada em diante, o revisor confere só os bloqueios anteriores e o que mudou.

### A armadilha do CI depois de cada merge

Quando a `main` avança, o GitHub pode continuar testando os outros PRs contra a `main` antiga, e o check fica verde sem valer. Depois de cada merge, em cada PR que você pretende mesclar:

1. Feche e reabra o PR. Isso força o GitHub a recalcular o merge de teste sem mudar o SHA do PR.
2. Confirme que o primeiro pai do merge de teste é a `main` atual: `gh api repos/RafaelMKn/Sift/pulls/N --jq .merge_commit_sha` e depois `gh api repos/RafaelMKn/Sift/commits/<sha> --jq '.parents[0].sha'`.
3. Se o CI começou antes desse recálculo, feche e reabra de novo.
4. No log de checkout, confira a linha `Merge <head> into <main>`.

`cancelled` em `python` ou `web`, com `resumo` vermelho, quase sempre é uma execução substituída por outra mais nova. Olhe a mais recente antes de mexer no código.

## Verificação local

```bash
uv sync --frozen --python 3.12 --extra web --extra db --extra dev
(cd web && npm ci --no-audit --no-fund)
.venv/bin/pytest -q <arquivo>     # durante o trabalho
./verificar.sh docs               # ao tocar Markdown
python3 scripts/checar-pr.py N    # diagnóstico do corpo do PR, só leitura
```

A bateria completa (`./verificar.sh tudo`) roda no CI do PR.

## Identificação

Se vários agentes publicam pela mesma conta, o GitHub não mostra quem escreveu. Comece todo laudo, parecer ou registro dizendo que é de um agente de IA, com o papel e o modelo. Nenhum texto de agente vale como aprovação do mantenedor. Quando ele decidir algo fora do GitHub, registre na issue como "decisão do mantenedor, registrada por agente".

## Ao devolver o projeto

Crie `passagem/DEVOLUCAO.md` nesta mesma branch com:

- SHA da `main` e PRs mesclados;
- PRs abertos, com o SHA, o último laudo e o que falta;
- trabalho que só existe na sua máquina (o ideal é nenhum: publique em branch);
- decisões do mantenedor no período, com o link do registro;
- issues criadas e perguntas em aberto;
- erros que se repetiram, para entrarem nas lições.
