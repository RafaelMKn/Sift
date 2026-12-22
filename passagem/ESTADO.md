# Estado do Sift em 22/12/2026

`main` em `7df6ae3`, com CI, E2E, segurança e auditoria verdes. Não há tag nem release. De M0 a M6, **81 de 114 issues estão fechadas** (os épicos entram na conta).

| Marco | Fechadas | Abertas | Situação |
|---|---|---|---|
| P0 Fundação de engenharia | 7 | 1 | Só o épico #58, com todas as sub-issues fechadas |
| M0 Decisões e laboratório | 15 | 0 | Concluído |
| M1 Catálogo e descoberta | 32 | 3 | Falta a carga real (#116), que fica com a equipe anterior |
| M2 Execução e coleta | 21 | 6 | Orquestrador durável e monitor |
| M3 Evidências e dossiê | 3 | 7 | Destrava com o PR #220 |
| M4 Qualificação e listas | 0 | 6 | Não iniciado; depende do M3 |
| M5 Fontes e calibração | 10 | 8 | Partes da #52 prontas, sem PR |
| M6 Release do Beta | 0 | 3 | Não iniciado |

## Comece por aqui: PR #220

O [PR #220](https://github.com/RafaelMKn/Sift/pull/220) (issue #217) grava evidências no SQLite e **destrava quase todo o resto**.

- **Por que foi bloqueado:** o comando `raio-x evidencias claim`, que deveria só ler, aplicava migrações e criava arquivo. O [laudo](https://github.com/RafaelMKn/Sift/pull/220#issuecomment-7888045403) está no PR. Um segundo revisor confirmou o problema.
- **A correção está pronta** na branch `passagem/217-correcao` (`3801bc2`), dois commits à frente do PR. Ela já resolve o conflito do `mypy.ini`.
- **O que foi testado:** no merge dela com a `main` atual, sem conflito, passaram 5.013 testes de evidências, SQLite, migrações, tipos, camadas e domínios reservados. A bateria completa e o CI ainda não rodaram.
- **Autoria da correção:** gpt-6.2-sol, da equipe anterior. Declare no corpo.
- **O que falta:**
  1. levar a correção ao PR: `git push origin origin/passagem/217-correcao:refs/heads/feat/217-evidencias-sqlite` (avanço simples, sem force);
  2. trazer a `main` por commit de merge;
  3. atualizar a evidência e o SHA no corpo e tirar o PR do rascunho;
  4. laudo, depois parecer sensível (há a migração `0007`), label e merge.

## Demais PRs abertos

| PR | Issue | Situação | O que falta |
|---|---|---|---|
| [#221](https://github.com/RafaelMKn/Sift/pull/221) `00d022e` | #215, orquestrador durável | Sem laudo. Em conflito no `mypy.ini` | Esperar o #220. Depois, trazer a `main`, **renumerar a migração de `0007` para `0008`** com os testes que contam migrações, atualizar o corpo e revisar. É caminho sensível |
| [#225](https://github.com/RafaelMKn/Sift/pull/225) `77b16ff` | #211, eventos, itens e duplicar | Rascunho, sem conflito. Os três achados do [laudo](https://github.com/RafaelMKn/Sift/pull/225#issuecomment-7889873224) foram corrigidos e uma prévia técnica confirmou | Ver abaixo |
| [#229](https://github.com/RafaelMKn/Sift/pull/229) | #116, catálogo do RJ | Rascunho | **Não mexer** |
| [#1](https://github.com/RafaelMKn/Sift/pull/1) | Dependabot, web | CI antigo e vermelho: o Biome novo formata `TipoNegocio` de outro jeito | Baixa prioridade. Incluir a formatação junto com a atualização |

**Para fechar o #225:**

- Atualize o corpo: ele ainda cita o SHA `39d39c9`.
- Declare os dois autores: a primeira rodada foi feita pelo Claude Sonnet 5.5 e a correção, pelo gpt-6.2-sol. O revisor precisa ser um terceiro modelo. A prévia não vale como laudo porque usou o modelo do autor da correção.
- Complete `Casos de borda:` (há quatro linhas para sete critérios).
- O mantenedor disse que validou o PR, mas não há registro dele no GitHub. Isso não substitui o laudo.

## Pronto, sem PR

| Branch | Issue | Conteúdo | Testado |
|---|---|---|---|
| `test/233-medicao-busca` (`db98f2c`) | #233 | Cálculo de precisão e custo da busca, com dados sintéticos | 152 testes na entrega. Sem conflito com a `main` |
| `feat/237-site-agregador` (`a87bddf`) | #237 | Leva ao roteador o link de agregador que o site publica | 1.148 testes de site e domínios no merge com a `main` atual. Sem conflito |

Nas duas, falta trazer a `main`, abrir o PR e revisar. Autoria das duas: papel Automações & IA da equipe anterior, sem registro do modelo; escreva `Autor: Automações & IA (modelo não registrado)`. Nenhuma ativa fonte real.

## Decisões do mantenedor que ainda não estão nas issues

Tomadas em 21/12/2026 e registradas aqui por agente. Antes de implementar, anote cada uma na issue correspondente.

- **#53, fontes condicionais:** seguir as recomendações de `docs/coleta/fontes-condicionais.md`.
  - BrasilAPI só para consulta avulsa, com limite, sem guardar nem exportar a resposta. **O valor do limite não foi decidido.**
  - Google Maps fora do Beta.
  - Instagram: só o link que o site da empresa publica.
  - LinkedIn desabilitado.
  - OpenStreetMap continua no Beta, pelo catálogo.
  - Com o registro feito, retire `needs-decision` e abra a parte 2: adaptadores desligados, com dados sintéticos.
- **ADR 0010, chaves do catálogo:** aceitas como propostas. CNPJ raiz para a empresa, CNPJ completo para o estabelecimento, tipo e identificador para o OpenStreetMap, sempre com fonte e versão. Falta um PR que passe só esse trecho de proposta a decisão. É caminho sensível.
- **#116, carga real:** ele autorizou, mas falta o comentário dele na issue. Fica com a equipe anterior.

Decisões anteriores que costumam gerar dúvida:

- O Beta coleta só por HTTP; navegador ficou para depois (#172).
- O Beta não lê termos de uso; isso é responsabilidade do operador (#189). `robots.txt`, ritmo e Policy Gate continuam valendo.
- A #43 usa os 5 grupos da especificação, não os "nove módulos".
- Leads do mesmo domínio não se fundem (#105).

## Ordem sugerida

Primeiro, em paralelo, porque não disputam os mesmos arquivos principais:

1. **#220** (#217), prioridade máxima.
2. **#225** (#211).
3. **#233** e **#237**, que são pequenas.

Depois do #220:

4. **#221** (#215), depois **#216** (proteção contra fonte instável). Com as duas, fecha a **#39**.
5. Conferir os critérios da **#41** e fechá-la. Isso libera a **#43**.
6. **#40**: ligar a tela ao que a #211 e a #39 passam a fornecer.
7. **#42** (frescor e cache), depois da #39 e da #41.

O caminho restante até o Beta:

```text
#41 -> #43 -> #44 -> #45 (dossiê; também espera a #42)
#44 + #42 + #39 -> #46 (oito gates) -> #47 (ranking) -> #48 (listas) -> #49 (exportação)
#46 + #42 + #39 -> #51 (calibração)
#44 + #46 + #47 -> #50 (ICP por IA)      #48 + #49 -> #55 (listas dinâmicas)
#40 + #45 + #49 + #51 -> #56 (jornada completa) -> #57 (preparo do release)
```

As issues #42 a #57 são grandes. Antes de programar, divida cada uma em partes com contrato, arquivos sob responsabilidade, critérios de aceite e a forma de verificar cada critério. As issues #215, #216 e #217 servem de modelo.

**Onde o conflito é certo:** `mypy.ini`, `qualidade/mypy-estritos.txt`, `.importlinter`, `src/raio_x/cli.py`, a numeração das migrações e os testes que as contam. Combine quem mexe em cada um antes de abrir frentes paralelas.
