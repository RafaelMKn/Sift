# Rubricas de cobertura por eixo (#252)

O pacote [`raio_x.rubricas`](../../src/raio_x/rubricas/__init__.py) diz, para um alvo, o que está sustentado por evidência em cada eixo e o que falta. É a parte 1 da #43: contrato e motor determinístico, sem IA, banco, rede, relógio nem tela. Ainda não há quem o chame na CLI, na API ou na web. A ponte entre a página lida e os Claims está em [Claims a partir do site](#claims-a-partir-do-site-283).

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

As duas de mistura derivam de `EntradaInvalida`. Com mais de um defeito na entrada, o tipo do erro não depende da ordem dos itens. A precedência é:

1. Tipo de negócio desconhecido, depois rubrica que não é uma `Rubrica`, depois entrada que não é uma sequência;
2. item fora do contrato (`EntradaInvalida`), o que inclui evidência ligada a outro Claim ou Evidence e Claim `observado` ou `estimado` sem evidência que sustente;
3. mistura de Workspace;
4. mistura de alvo;
5. o mesmo `claim_id` com conteúdos diferentes.

Com dois itens fora do contrato, a mensagem é a do primeiro da entrada.

## Claims a partir do site (#283)

O pacote [`raio_x.claims_site`](../../src/raio_x/claims_site/__init__.py) liga a extração do [site](site.md) às evidências. Ainda não há quem o chame na CLI, na API ou na web, e a integração com a captura ainda está pendente.

`propor(dados, alvo)` é pura: recebe `DadosDoSite` e o `Alvo` e devolve uma `Proposta` por par (campo, valor), com `trecho`, `url` e `origem` e natureza `fato`.

| Campo | De onde sai | Valor | Dimensão |
| --- | --- | --- | --- |
| `cnpj` | `cnpjs` | 14 dígitos | `risco` |
| `razao_social` | só `legalName` do nó de organização no JSON-LD | texto declarado | `risco` |
| `endereco` | `address` do nó de organização ([extração](site.md#campos)) | partes presentes, separadas por vírgula | `risco` |
| `descricao_institucional` | `description` do nó de organização | texto declarado, até 300 caracteres | `comercial` |
| `telefone` | `telefones` e `whatsapps` | dígitos com o código do país (`0800` sem ele) | `comercial` |
| `email` | `emails` | minúsculas | `comercial` |
| `perfil_social` | `perfis_declarados` e `perfis_json` | `instagram/nome` | `comercial` |

As dimensões são uma escolha inicial, a calibrar. E-mail e telefone são os que [`raio_x.contatos`](../../src/raio_x/contatos.py) aceita.

**Tipos de organização.** Razão social, endereço e descrição usam a mesma lista, `TIPOS_DE_ORGANIZACAO` em [`extracao.py`](../../src/raio_x/site/extracao.py): `Organization` e os subtipos do schema.org (baixados em 23/12/2026), sem `Physician`, `IndividualPhysician` e `PhysiciansOffice`. `PhysiciansOffice` fica fora porque o consultório pode ser uma só pessoa; incluí-lo é acrescentar o nome à lista e inverter o teste que o fixa. Basta um dos `@type` do nó estar na lista. Valor declarado só por nó de outro tipo sai em `descartadas` com `tipo_desconhecido`; isso inclui, por exemplo, a `description` de um `WebSite`.

**Nome de pessoa.** Nó que também se declara `Person`, `Patient`, `Physician` ou `IndividualPhysician` (sem diferenciar maiúsculas, inclusive nas formas com URL e com `#`) não propõe nenhum dos três campos, e não gera descarte. O nome legal igual ao `name` ou `legalName` de um nó de pessoa da página também fica fora, e o de um nó cortado pelo limite de campos não é proposto.

**Razão social, endereço e descrição.** Só vale o nó do topo do bloco ou do `@graph`: o que vem aninhado em pessoa, evento, vaga, resenha ou outra organização não é lido, nem o de um `department` ou `publisher` escrito por dentro. Nada é montado do texto solto da página. A Evidence traz o endereço montado a partir das partes do mesmo objeto. Se exceder o limite de 160 caracteres, o registro é recusado. Endereço e descrição são de [valor único](evidencias.md): duas unidades com endereços diferentes, ou duas descrições diferentes, para o mesmo alvo deixam os Claims `conflitante`.

**Dados de terceiro.** O filtro de [outra organização](site.md#outra-organização-na-mesma-página) também vale para telefone, e-mail, perfil e CNPJ no JSON-LD. No texto solto, o CNPJ da agência no rodapé ainda pode virar Claim do alvo ou entrar em conflito com outro CNPJ.

**Proteção.** A [máscara de CPF](../coleta/politicas-fontes.md#sites-das-empresas-httpx--lxml-extruct) protege razão social, endereço e descrição. O contexto de `origem.trecho` fica em memória para atribuição à unidade. Ao atingir 160 caracteres, considere que pode ter havido corte. A Evidence guarda o [recorte conferido](evidencias.md#snapshot-para-os-claims-do-site-297).

`registrar(...)` lê o Snapshot e a ocorrência gravados no Workspace, confere o vínculo, a URL e o recurso, e usa a política persistida. Origem incoerente ou alvo inexistente gera `ReferenciaInexistente` antes da gravação. O Claim leva o alvo. A FieldObservation fica sem alvo (ADR 0010, regra 3). O vínculo usa o método `campo`.

`Registrada.origem` indica a procedência. A função pública `claims_site.ler_origem(versao_extracao)` devolve `organizacao`, `texto` ou `link` para `site-2/organizacao`, `site-2/texto` ou `site-2/link`, respectivamente. Para `site-1` e versões desconhecidas devolve `None`. Essas versões não comprovam origem na organização.

| `motivo` do descarte | Quando |
| --- | --- |
| `trecho_nao_literal` | o achado não se reproduz no Snapshot com um recorte protegido de até 160 caracteres |
| `valor_curto` | o recorte disponível não chega a 8 caracteres normalizados |
| `numero_divergente` | o rótulo do link diverge do telefone de destino ou indica CPF |
| `contato_de_terceiro` | contato ou identificador de pessoa ou de outro nó não selecionado |
| `tipo_desconhecido` | razão social, endereço ou descrição declarados só por nó de tipo fora da lista |
| `organizacao_citada` | dado de organização sem `url` que outro nó cita por `@id`: pode ser a empresa do site ou outra |
| `fonte_restrita` | a política da ocorrência proíbe guardar o conteúdo; nada é registrado |

O descarte traz só o campo e o código. O que o Snapshot guarda decide o que se perde: num Snapshot em texto, sem o JSON-LD, é descartado todo campo cujo trecho veio do JSON-LD e não aparece no texto, como `razao_social`.

O identificador da observação inclui a versão com a origem. O identificador do Claim inclui a dimensão. Reclassificar um campo cria outro Claim e preserva o anterior e suas evidências. Repetir o mesmo Snapshot não cria registro novo, e uma execução interrompida se completa na seguinte. O mesmo valor em outro Snapshot acrescenta Evidence ao mesmo Claim.

## Verificação

```bash
uv run pytest -q tests/claims_site
uv run pytest -q tests/rubricas
uv run lint-imports
```
