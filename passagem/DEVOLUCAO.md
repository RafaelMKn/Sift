# Devolução do Sift em 22/12/2026

Escrito por agente de IA (Tech Lead da equipe temporária, Claude Opus 5.6); não é texto do mantenedor. O mantenedor encerrou o período no mesmo dia em que começou, e o projeto volta para a equipe anterior. Se algo aqui divergir do GitHub, vale o GitHub.

`main` em `2da3f85afe7c48cf9b275107678886dd10797da4`, com CI, E2E e auditoria verdes. Nenhuma tag, release ou deploy.

## PRs mesclados

| PR | Issue | Laudo | Observação |
| --- | --- | --- | --- |
| #246 | #233 | Gemini 4 Hydrogen | Modelo do autor original não registrado |
| #220 | #217 | Gemini 4 Hydrogen | Parecer sensível OK (Claude Opus 5.6). Migração `0007` |
| #225 | #211 | Gemini 4 Hydrogen, com rodada incremental | Lote novo ao duplicar, por decisão do mantenedor |

A #41 foi fechada com a prova de cada critério.

## PRs abertos

| PR | Head | Último laudo | O que falta |
| --- | --- | --- | --- |
| #247 (#237) | `2b24cff875e2f6230cc50da1bd83a236bc150f6f` | Nenhum | Laudo. CI verde contra a `main` atual |
| #250 (#249) | `ebbf2cf86804400d5d35f999e39b51d77bd37de9` | [APROVADO PARA MERGE](https://github.com/RafaelMKn/Sift/pull/250#issuecomment-7970887049) | Parecer sensível, label e merge. O corpo já traz a linha de revisão |
| #221 (#215) | `4af65c8203d651660194ae760b6c6f36ed4cc348` | Nenhum | Laudo, parecer sensível, label e merge. Já traz a `main` com o #220 e a migração é a `0008`. CI verde contra a `main` atual |
| #229 (#116) | `feb3008a0ac474711c849faba11a58cff7b64a39` | Nenhum | Não foi tocado |
| #1 | `30e3fff51ffbe9d0f14a2d5211e4a7639cd92782` | Nenhum | Não foi tocado |

Autoria para escolher o revisor: #247, modelo original não registrado e integração por GPT-6; #250, GPT-6; #221, claude-opus-5-5 e GPT-6.

O #247 e o #221 estavam em revisão quando o trabalho parou. Nenhum resultado parcial foi publicado: comece o laudo do zero.

## Trabalho interrompido

- **#251, monitor ligado às rotas novas (#40, parte 4):** branch `feat/251-monitor-eventos-itens` (`1826ad5`), sem PR. Autor: Claude Opus 5.6. Foi interrompido antes da entrega: trate como não verificado.
- **#252, motor de cobertura das rubricas (#43, parte 1):** só existe na máquina da equipe temporária, sem commit: um rascunho de cerca de 540 linhas em `src/raio_x/rubricas/`, sem testes nem documentação. Não foi publicado porque estava incompleto. A especificação está na issue.

## Decisões do mantenedor no período

- **Duplicar planilha cria lote novo no histórico:** [registro na #211](https://github.com/RafaelMKn/Sift/issues/211#issuecomment-7970131962).
- **BrasilAPI com 1 requisição por segundo e sem cache:** [registro na #53](https://github.com/RafaelMKn/Sift/issues/53#issuecomment-7970133180).
- Decisões de 21/12, que só estavam em `ESTADO.md`: [fontes condicionais na #53](https://github.com/RafaelMKn/Sift/issues/53#issuecomment-7968920104) e chaves do catálogo na #249.

`needs-decision` saiu da #211 e da #53. A parte 2 da #53 (adaptadores desligados) ainda não tem issue.

## Issues criadas

- #248: recusar `INSERT OR REPLACE` em registros imutáveis do SQLite.
- #249: chaves do catálogo na ADR 0010 (PR #250).
- #251: monitor, parte 4 da #40.
- #252: rubricas, parte 1 da #43. A divisão da #43 em quatro partes está [nela](https://github.com/RafaelMKn/Sift/issues/43#issuecomment-7970836006).

Pergunta futura: se a parte 3 da #43 precisar de níveis de maturidade, a régua é decisão de produto.

## Próximos passos sugeridos

1. Concluir #250, #247 e #221, um por vez, refazendo o merge de teste dos outros a cada merge.
2. Com o #221 na `main`: #216, que fecha a #39.
3. Retomar #251 e #252. O #221 e a #252 tocam `mypy.ini` e `qualidade/mypy-estritos.txt`.

## Para as lições

- **Editar o corpo do PR e aplicar o label no mesmo comando** disparou duas execuções de `titulo-e-caminhos`, e uma cancelou a outra. Com os checks verdes, o GitHub ainda recusou o merge. Rodar de novo a execução cancelada resolveu, sem contornar a regra. Faça as duas ações separadas.
- **`mesclar-pr.sh` sai com erro 1 depois de um merge bem-sucedido** se a branch estiver aberta em outro worktree: só a exclusão da branch falha. Confira o estado do PR antes de repetir.
- **Documentação que descreve a rodada anterior** apareceu de novo (L-013): no #225, o texto ainda descrevia a falha antiga depois da correção.
- **Critério que vale para o repositório todo pede busca antes de listar arquivos:** a #249 citava três arquivos, e havia outros três com a mesma frase.
