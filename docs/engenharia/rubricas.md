# Rubricas de cobertura por eixo (#252)

O pacote [`raio_x.rubricas`](../../src/raio_x/rubricas/__init__.py) diz, para um alvo, o que está sustentado por evidência em cada eixo e o que falta. É a parte 1 da #43: contrato e motor determinístico, sem IA, banco, rede, relógio nem tela. Ainda não há quem o chame na CLI, na API ou na web.

As quatro Dimensões e o Potencial 0–100 não mudam.

## Uso

```python
from raio_x.rubricas import avaliar_cobertura

resultado = avaliar_cobertura("clinica", situacoes)
```

`situacoes` são [`SituacaoDoClaim`](evidencias.md) de um só Workspace e um só alvo. O estado e o frescor chegam prontos: quem chama escolhe o instante e o prazo ao pedir a situação. `tipo_negocio` é `ecommerce`, `b2b_servicos`, `clinica`, `saas` ou `outro`. Uma terceira entrada opcional troca a rubrica padrão por outra, lida com `carregar_rubrica(texto_json)`.

## Rubrica em dados

A rubrica padrão é [`rubricas.json`](../../src/raio_x/rubricas/rubricas.json), com `versao` e cinco grupos: `cadastro_canais`, `presenca_institucional`, `maturidade_atendimento`, `porte` e `maturidade_digital`. Cada eixo tem `nome`, `campos` (os `campo` de Claim que o cobrem) e `tipos_negocio`.

**Os campos de cada eixo são configuração inicial, a calibrar.** Não foram medidos contra dados. Um Claim cobre um campo quando o `campo` normalizado dele é igual ao nome do campo na rubrica; Claims de outros campos são conferidos como entrada e ficam fora do resultado.

A carga recusa (`RubricaInvalida`): JSON inválido, chave repetida, campo ausente ou extra, versão ausente ou fora do formato, grupo desconhecido, repetido ou ausente, grupo sem eixo, eixo repetido, lista vazia ou com item repetido, Tipo de negócio desconhecido e, no grupo `porte`, um campo em mais de um eixo. A mensagem nomeia a posição e não repete o valor recebido.

## Regras de cobertura

| Claim do campo | Cobre? | Como aparece |
| --- | --- | --- |
| estado `observado` | sim | |
| estado `estimado` | sim | o campo sai em `campos_estimados` se só Claims estimados o cobrem |
| estado `desconhecido`, `conflitante`, `restrito` ou `desatualizado` | não | `motivo` igual ao estado |
| natureza `hipotese`, com estado `observado` ou `estimado` | não | `motivo` `hipotese` |
| natureza `relato_de_terceiro`, com estado `observado` ou `estimado` | sim | o campo sai em `campos_de_terceiro` se só relatos de terceiro o cobrem |

Se algum Claim de um campo está `conflitante`, nenhum outro Claim cobre esse campo; eles saem com `motivo` `conflitante`.

Situação do eixo: `coberto` (todos os campos), `parcial` (parte), `desconhecido` (nenhum) ou `nao_aplicavel` (o eixo não vale para o Tipo de negócio).

`cobertura` é um par:

- no eixo, `(campos cobertos, campos do eixo)`; `None` no eixo não aplicável;
- no grupo, `(eixos cobertos, eixos aplicáveis)`; eixo `parcial` não entra no numerador e eixo não aplicável fica fora dos dois. Sem eixo aplicável, `None`.

O resultado não tem nota, nível nem percentual, e os grupos não se somam. `desconhecido` quer dizer que falta Claim utilizável; não é prova de que a empresa não tem o item.

`porte_cadastral` e `porte_estimado` não dividem campos, então um não preenche o outro. A rubrica padrão não tem campo de faturamento, e o motor não infere nada a partir do site: só lê os Claims recebidos. O catálogo atual não guarda o porte da RFB, então `porte_cadastral` fica `desconhecido` enquanto ninguém registrar um Claim `porte_rfb`.

Os campos `faixa_de_funcionarios_declarada` (eixo `porte_estimado`) e `prazo_de_resposta_declarado` (eixo `prazo_de_resposta`) só podem receber valor declarado pela própria empresa. O motor não confere isso: a cobertura segue a tabela acima, sem olhar o valor nem quem o declarou, e um Claim `estimado` ou de `relato_de_terceiro` nesses campos cobre e sai marcado como tal. A garantia cabe a quem gera o Claim.

## Saída

`ResultadoDeCobertura` traz `versao_rubrica`, `tipo_negocio`, `grupos` e `evidencias`. Cada eixo lista os Claims dos seus campos (`claim_id`, `campo`, `estado`, `natureza`, `motivo` e os ids das evidências que sustentam cada um) e, em `evidencias`, só os ids das evidências dos Claims que cobrem. Uma Evidence usada em vários eixos aparece uma vez na lista do resultado. O resultado não carrega trecho nem valor.

Grupos e eixos seguem a ordem da rubrica; Claims e evidências, a ordem dos ids. Trocar a ordem das entradas, repetir um Claim idêntico ou repetir um mesmo vínculo de evidência dentro dele não muda a saída.

## Recusas da entrada

A entrada é conferida inteira antes da avaliação; não há resultado parcial, e a mensagem não repete o valor recebido.

| Erro | Quando |
| --- | --- |
| `MisturaDeWorkspace` | Claims, EvidenceRefs ou Evidence de Workspaces diferentes |
| `MisturaDeAlvo` | Claims de mais de um alvo |
| `EntradaInvalida` | Tipo de negócio desconhecido; item fora do contrato, inclusive alvo com tipo desconhecido ou id que não seja um texto preenchido; evidência ligada a outro Claim ou Evidence; o mesmo `claim_id` com conteúdos diferentes; Claim `observado` ou `estimado` sem evidência que sustente |

As duas de mistura derivam de `EntradaInvalida`. Com mais de um defeito na entrada, o erro não depende da ordem dos itens: primeiro os itens fora do contrato (`EntradaInvalida`), depois a mistura de Workspace, a de alvo e, por último, o `claim_id` com conteúdos diferentes.

## Verificação

```bash
uv run pytest -q tests/rubricas
uv run lint-imports
```
