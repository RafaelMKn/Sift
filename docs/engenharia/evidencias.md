# Evidências: Claim, Evidence, revisão auditada e estados (#200, #217)

Partes 1 e 2 da [#41](https://github.com/RafaelMKn/Sift/issues/41). O pacote `raio_x.evidencias` guarda, em memória (parte 1, #200) ou no SQLite (parte 2, #217, seção "Persistência SQLite"), as afirmações sobre um alvo (Claim), os trechos literais que as sustentam (Evidence), a ligação entre os dois (EvidenceRef) e as correções humanas (Revisao). As chaves e os nomes são os da [ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md). Este documento descreve o que o código faz hoje; o que fica para as outras partes está em "Fora desta parte".

Camada: Domínio, numa camada acima de `verificacao_evidencia` e de `observacoes` ([arquitetura de camadas](arquitetura-camadas.md)). O serviço usa a extração pura de `raio_x.site.extracao` e a máscara de `raio_x.mascara_cpf`. O pacote também importa `raio_x.erros`, `raio_x.empresas`, `raio_x.observacoes` e `raio_x.verificacao_evidencia` (`trecho_na_pagina` e `_textos_pagina`, a mesma dupla que `analise` e `guardrails_crawl` usam). Não importa `provedores_ia`, `db`, `web`, `coleta` nem rede, e o `.importlinter` prova os dois lados:

- `evidencias-sem-infraestrutura` proíbe `db`, `web`, `coleta` e `catalogo`, inclusive por caminho indireto.
- `evidencias-sem-ia-direta` proíbe o import direto de `provedores_ia`. O caminho indireto é permitido (`allow_indirect_imports = True`) porque `verificacao_evidencia`, dona do validador literal, já importa `provedores_ia`.
- `tests/evidencias/test_evidencias_sem_rede.py` confere, por AST, que o pacote só importa o que está nesta lista, e roda o fluxo inteiro com o socket bloqueado.

## Tipos (`raio_x.evidencias.tipos`)

Todos são `dataclass(frozen=True)`. Erro de entrada levanta `EvidenciaInvalida` (um `ErroSift` e `ValueError`); nenhuma mensagem repete o valor recebido.

| Tipo | Chave | Campos principais |
| --- | --- | --- |
| `Claim` | `(workspace_id, claim_id)` | `alvo` (`Alvo` de `empresas`), `campo`, `valor`, `dimensao`, `natureza`, `criado_em` |
| `Evidence` | `(workspace_id, evidence_id)` | `snapshot_id`, `observation_id` (opcional), `url_origem`, `coletada_em`, `tipo`, `trecho`, `trecho_sha256`, `restrita` |
| `EvidenceRef` | `(workspace_id, claim_id, evidence_id)` | `relevancia`, `metodo`, `valor_evidenciado`, `valor_sha256` |
| `Revisao` | `(workspace_id, claim_id, versao)` | `revisor`, `motivo`, `valor_corrigido`, `revisado_em` |

Domínios fechados (enums):

- **Estados** (`EstadoClaim`): `observado`, `estimado`, `desconhecido`, `conflitante`, `restrito`, `desatualizado`.
- **Naturezas** (`Natureza`): `fato`, `relato_de_terceiro`, `hipotese`.
- **Dimensões** (`Dimensao`): `comercial`, `cs`, `suporte`, `risco`, as mesmas de `verificacao_evidencia.DIMENSOES` (um teste compara).
- **Tipo da Evidence** (`TipoEvidencia`): `observado` ou `estimado`.
- **Veredito** (`Veredito`): `sustenta`, `nao_sustenta`, `inconclusivo`.

Os argumentos de enum aceitam o membro ou o texto exato; qualquer outro tipo (`None`, número, texto fora do domínio) é recusado antes de gravar.

## Serviço (`ServicoEvidencias`)

```python
servico = ServicoEvidencias(
    armazenamento,                  # ArmazenamentoEvidencias (ArmazenamentoEmMemoria nos testes)
    observacoes,                    # LeituraDeObservacoes: o ArmazenamentoObservacoes já a cumpre
    fonte_restrita=politica,        # Callable[[str], bool]: a política da fonte proíbe guardar o conteúdo?
    validador=None,                 # ValidadorSemantico opcional
    agora=relogio,                  # Callable[[], datetime] com fuso; padrão: o relógio do sistema
    novo_id=gerador,                # Callable[[], str]
)
```

| Método | O que faz |
| --- | --- |
| `registrar_claim(ws, *, alvo, campo, valor, dimensao, natureza, claim_id=None)` | Cria o Claim. O mesmo `claim_id` com o mesmo conteúdo é idempotente; com outro conteúdo, `RegistroImutavel`. |
| `registrar_evidencia(ws, *, snapshot_id, trecho, url_origem, tipo, observation_id=None, evidence_id=None)` | Cria a Evidence depois da validação literal (abaixo). |
| `vincular(ws, claim_id, evidence_id)` | Grava o EvidenceRef com a decisão de relevância. |
| `evidencias_do_claim(ws, claim_id)` | Histórico completo na ordem do vínculo, inclusive evidências substituídas e as que não sustentam o Claim. |
| `situacao(ws, claim_id, *, prazo)` | O estado, o valor vigente e as evidências não substituídas com prazo único. |
| `situacao_por_politica(ws, claim_id, *, politica)` | Os mesmos dados com a validade por campo e origem de cada evidência. |
| `registrar_revisao(ws, claim_id, *, revisor, motivo, valor_corrigido)` | Acrescenta uma correção humana. |
| `historico(ws, claim_id)` / `valor_vigente(ws, claim_id)` | Versões do Claim e o valor da última. |
| `obter_claim`, `obter_evidencia` | Leitura por chave; `None` se não existe neste Workspace. |

`fonte_restrita` não tem valor padrão: a política de fontes é de quem liga o serviço. Uma resposta que não seja `bool` é recusada.

### Validação literal que falha fechado

`registrar_evidencia` confere tudo antes da primeira gravação e não grava nada em caso de erro:

| Condição | Erro |
| --- | --- |
| Snapshot, FieldObservation ou ocorrência de origem inexistente, ou de outro Workspace; FieldObservation que não é do Snapshot informado | `ReferenciaInexistente` (de `raio_x.erros`) |
| O conteúdo lido do Snapshot não confere com o SHA-256 registrado | `ConteudoDivergente` |
| Trecho final com menos de 8 caracteres normalizados ou sem prova literal pelo método da origem | `TrechoNaoEncontrado` |
| Tipo, URL ou trecho fora do contrato | `EvidenciaInvalida` |

`coletada_em` vem do Snapshot (`capturado_em`), nunca do chamador. O mesmo vale para `vincular`, `evidencias_do_claim`, `situacao` e `registrar_revisao`: Claim ou Evidence inexistente, ou de outro Workspace, é `ReferenciaInexistente`. O armazenamento recebe sempre o `workspace_id`; uma linha devolvida com outro `workspace_id` também é recusada.

### Snapshot para os Claims do site (#297)

Para a integração, use o HTML em UTF-8 da [captura](../../src/raio_x/execucao/captura.py).
Ele preserva os blocos, atributos e nós JSON-LD usados por `extrair`. Nem o HTML prova a
titularidade de um CNPJ solto ou que um telefone ainda funciona. O texto convertido
por `ler_pagina` serve à leitura, mas perde informações necessárias para a atribuição.

Comparação com páginas sintéticas, passando cada formato pela extração e pelo registro
do próprio conteúdo. Os números nas duas últimas colunas contam Claims.

| Caso sintético | HTML | Texto convertido |
| --- | --- | --- |
| WhatsApp com outro telefone escrito na âncora | 0, descarte por divergência | 1, o telefone visível |
| Dois telefones em bloco longo | 2, cada um com seu recorte | 2 |
| WhatsApp com “Fale conosco” | 1, número do destino | 0 |
| CNPJ de agência no rodapé, sozinho ou com o próprio | 1 ou 2 | 1 ou 2 |
| Editora com site externo no JSON-LD | 0 | página vazia |
| Mesmo número em dois blocos, primeiro “Fax desativado” | 1 | 1 |
| `mailto:` com outro e-mail no texto | 2, um de link e um de texto | 2 de texto |
| Cadastro, telefone, e-mail, razão social e perfil da [fixture](../../tests/claims_site/claims_site_sinteticos.py) | 5 | 3, sem razão social e perfil |
| Só endereço e descrição da organização em JSON-LD | 2 | página vazia |

O [teste de comparação](../../tests/claims_site/test_claims_site_registro.py) também
combina os dados da página de cadastro com o Snapshot convertido. Nenhuma das cinco
origens se reproduz por inteiro nesse exemplo.

Para observações `site-2/`, o serviço verifica a URL da ocorrência e extrai novamente
dos bytes conferidos. Cada recorte corresponde ao campo, valor e origem da observação.
Vale o texto de um bloco visível (inclusive rótulo e número separados por etiqueta),
um destino de link ou uma propriedade decodificada do nó selecionado. O endereço
usa as partes de um único objeto na [ordem da extração](site.md#campos).
Acentos escapados, aspas e quebras de linha do JSON passam pelo mesmo leitor.
Não se juntam endereços, outras páginas ou propriedades independentes.

Depois dessa conferência, o serviço restringe o trecho à grafia encontrada e aplica
`mascarar_cpf_no_nome`. O telefone preservado é a correspondência do extrator,
sem caracteres vizinhos. O chamador não escolhe posições a liberar. O SHA-256 é
calculado sobre o recorte protegido em UTF-8. Para as outras origens continua valendo
`trecho_na_pagina` com `_textos_pagina`.

### Fonte restrita

Quando `fonte_restrita(politica_fonte)` é verdadeira para a SourceOccurrence do Snapshot, a Evidence guarda **só a referência** (`snapshot_id`, `observation_id`) e o hash (`trecho_sha256`, SHA-256 do trecho em UTF-8). O campo `trecho` fica `None` e o armazenamento nunca recebe o texto: o teste usa um armazenamento espião e procura o trecho em tudo o que ele recebeu. O trecho ainda é conferido contra o Snapshot antes de ser descartado. A mesma retenção vale para **tudo o que deriva** da fonte restrita (L-103). Ao vincular, o EvidenceRef dessa Evidence guarda `valor_evidenciado = None` e só o `valor_sha256` (SHA-256 do valor normalizado), porque o valor da FieldObservation é conteúdo extraído da fonte e pode repetir o trecho protegido. O hash basta para comparar valores no cálculo do conflito sem guardá-los. O armazenamento espião dos testes registra **todas** as escritas do fluxo (Claim, Evidence, EvidenceRef e Revisao) e prova que nenhuma escrita de Evidence ou de vínculo de fonte restrita carrega o trecho nem o valor extraído. O `valor` do próprio Claim é uma afirmação do chamador, não conteúdo da fonte, e continua guardado.

Como não há trecho guardado, a relevância dessa Evidence só se decide pelo campo da FieldObservation, e o `ValidadorSemantico` nunca é chamado para ela.

## Relevância

Uma Evidence só sustenta um Claim quando (`raio_x.evidencias.relevancia`):

1. **Mesmo campo, pela FieldObservation** (método `campo`): a Evidence aponta uma FieldObservation cujo `campo`, normalizado, é o do Claim, e cujo alvo, quando existe, é o do Claim. Quem decide é o valor da observação, comparado com o do Claim pela mesma normalização: **igual** é `sustenta`; **diferente** é `nao_sustenta` (L-107). Nos dois casos o `valor_evidenciado` é o valor da observação, e a divergência fica visível no vínculo (em fonte restrita, só o `valor_sha256`). Uma observação sem valor não decide pelo campo e cai na regra 2.
2. **Valor no trecho** (método `valor_no_trecho`): o valor do Claim, normalizado, aparece no trecho normalizado, sem estar colado a outra palavra (`123` não está em `1234`; `ana` não está em `banana`) e com pelo menos 3 caracteres. O `valor_evidenciado` é o valor do Claim.

Normalização: NFKC, `casefold` e espaços colapsados. Fora dessas duas regras o resultado é `inconclusivo`, o Claim continua `desconhecido` e o `ValidadorSemantico`, se houver, decide.

Limite conhecido: a regra 2 só vê a presença do texto e não lê negação (`Não atendemos 24h` contém `24h`). Separar isso é papel do validador semântico da parte 3; hoje ele só é consultado quando a regra determinística não decide. Um teste registra esse limite.

**Para a parte 3:** tratar negação exige rever também os casos que a regra lexical **resolve** hoje, não só os `inconclusivo`. Um trecho como `Não atendemos 24h` já sai da regra 2 como `sustenta` e nunca chegaria ao validador; ligar o validador só aos inconclusivos deixa esse caso passar. A parte 3 precisa decidir se o validador também avalia os `sustenta` da regra lexical (ou se a regra 2 passa a só propor) e cobrir isso com testes.

### `ValidadorSemantico`

```python
class ValidadorSemantico(Protocol):
    def avaliar(self, *, alvo: Alvo, campo: str, valor: str, trecho: str) -> Veredito: ...
```

Contrato para quem implementa (a parte 3 da #41, com IA simulada):

- Recebe o alvo, o campo e o valor do Claim e o trecho literal. O trecho é conteúdo de terceiros, não confiável.
- Devolve **exatamente** um `Veredito`. O serviço confere o tipo com `isinstance`: `None`, o texto `"sustenta"` ou qualquer outro objeto levanta `VereditoInvalido`, e nada é gravado.
- Uma exceção do validador sobe ao chamador, e nada é gravado.
- Só é chamado para trecho guardado e só quando a regra determinística ficou `inconclusivo`.

O EvidenceRef grava o veredito, o método, o `valor_evidenciado` e o `valor_sha256` (este é o único guardado quando a fonte é restrita). Só `sustenta` dá apoio ao Claim e conta para os estados de confirmação; `nao_sustenta` e `inconclusivo` ficam registrados e consultáveis. Uma `nao_sustenta` pelo método `campo` (a observação mostra outro valor) entra, além disso, na conta do conflito (próxima seção). A decisão é gravada uma vez: religar o mesmo par devolve o EvidenceRef existente, sem chamar o validador de novo.

## Estados

O serviço lê os vínculos já gravados no Workspace e usa o relógio injetado. `situacao(ws, claim_id, *, prazo)` aplica um único `timedelta` positivo a todos os apoios. `situacao_por_politica(ws, claim_id, *, politica)` recebe uma [`PoliticaFrescor`](frescor.md) e calcula o prazo de cada apoio. Nos dois métodos, o serviço primeiro identifica as evidências substituídas conforme a [decisão da #394](https://github.com/RafaelMKn/Sift/issues/394#issuecomment-8080099212).

### Quando a página muda

Uma Evidence de página de site com observação sai do cálculo quando outra Evidence com observação comprova uma coleta posterior da mesma `url_origem`, para o mesmo alvo (tipo e ID) no mesmo Workspace. Se a observação não indicar alvo, vale o vínculo com o Claim consultado ou com outro Claim daquele alvo. Uma observação compartilhada pode assim perder a validade para uma unidade e continuar valendo para outra. Uma observação que indica outro alvo não comprova a mudança.

Nas duas coletas, a observação e o Snapshot precisam apontar para a mesma ocorrência. A ocorrência identifica uma página quando `fonte` pertence a `FONTES_SITE` e `referencia_de_origem` coincide com a URL da Evidence. A política de acesso pode mudar entre leituras. Se a página passar a ser restrita, a prova livre anterior deixa de sustentá-la e o trecho restrito continua protegido. Uma origem incerta ou independente não comprova a atualização. Duas edições do cadastro da Receita conservam os dois vínculos na situação e no histórico mesmo quando usam o mesmo endereço de publicação ([decisão sobre a origem](https://github.com/RafaelMKn/Sift/issues/394#issuecomment-8081636551)).

A comparação usa o instante de `coletada_em` do Snapshot, independentemente da ordem de gravação. Empate, coleta futura, tentativa sem evidência ou página que falhou não substituem o apoio anterior. O serviço considera todos os campos da página antes de verificar conflito. Se a nova coleta traz a razão social e deixou de trazer o telefone, o telefone antigo perde o apoio daquela página. Outra página continua com a própria data e o próprio prazo.

Nas duas consultas de situação, `evidencias` contém os vínculos não substituídos, inclusive os divergentes. Se a mesma página mostrar os valores A, B e A em três coletas sucessivas, a cobertura e a entrada de oportunidades citam apenas a terceira coleta como apoio para A. A primeira continua em `evidencias_do_claim`, com a data e as restrições de acesso originais ([decisão sobre a consulta](https://github.com/RafaelMKn/Sift/issues/394#issuecomment-8081403157)).

A consulta não relê o conteúdo nem grava no banco. Se todos os apoios foram substituídos, o estado é `desatualizado`, com `prazo` e `vence_em` nulos. Nos demais casos, só os vínculos não substituídos participam da tabela abaixo, na ordem indicada.

| Estado | Condição |
| --- | --- |
| `desconhecido` | Nenhuma evidência sustenta o Claim. Evidência que diverge do valor do Claim (`nao_sustenta` pelo método `campo`) não sustenta: fica consultável, mas sozinha deixa o Claim `desconhecido`. |
| `conflitante` | **Duas ou mais evidências distintas** (`evidence_id` diferentes), que sustentam ou que divergem pelo método `campo`, mostram valores distintos, depois de normalizados, para o mesmo alvo e campo, e o Claim tem ao menos uma evidência que sustenta (L-104, L-107). Contam as evidências do Claim e as dos Claims irmãos (mesmo Workspace, mesmo alvo, mesmo campo normalizado), comparadas pelos pares `(evidence_id, valor_sha256)`. O valor registrado no próprio Claim não conta: a afirmação não é evidência. Todas as evidências ficam preservadas e consultáveis. Não se aplica aos [campos com vários valores](#campos-com-vários-valores-264). |
| `restrito` | Toda evidência que sustenta é de fonte restrita. Uma evidência livre junto da restrita tira o Claim desse estado. |
| `desatualizado` | Todos os apoios passaram de seus prazos. Com prazo único, basta conferir a coleta mais recente. |
| `observado` | Há evidência do tipo `observado` que sustenta. |
| `estimado` | Só há evidência do tipo `estimado`. |

Uma só evidência com valor diferente do Claim **não** é conflito e **não** sustenta o Claim (L-107). O vínculo é `nao_sustenta` pelo método `campo`, guarda o valor da observação (em fonte restrita, só o hash) e fica em `situacao(...).evidencias`; o Claim segue `desconhecido` até alguma evidência sustentar, e a correção é a revisão humana. Conflito aparece quando há uma evidência que sustenta e outra, com outro `evidence_id`, que diverge (ou duas que sustentam valores distintos): `conflitante`. Contam, para o conflito, as evidências do mesmo alvo e campo que sustentam ou que divergem pelo método `campo`; uma `nao_sustenta` do validador semântico não tem valor e não entra. As divergentes que mostram o mesmo valor entre si não são conflito.

A mesma Evidence ligada a Claims irmãos também **não** é conflito. Um trecho que traz dois valores pode sustentar o Claim A (valor X) e o irmão B (valor Y): os dois vínculos levam hashes diferentes, mas há uma Evidence só, e um vínculo não é uma evidência nova. Nesse caso cada Claim fica `observado`, sustentado pelo mesmo trecho, e `situacao(...).evidencias` de cada um traz essa Evidence uma vez. Se outra Evidence distinta mostrar um valor que difere de algum desses pares, aí há conflito. O mesmo vale para uma Evidence que diverge de um Claim e sustenta o irmão: ela é uma só, e não há conflito.

A natureza do Claim e as revisões humanas não mudam o estado nesta parte.

### Validade por evidência (#282)

Em `evidencias`, apenas `servico.py` e `tipos.py` importam a interface pública `raio_x.frescor`. O chamador carrega a configuração e entrega a política ao serviço.

`SituacaoPorPolitica` estende `SituacaoDoClaim` com o hash `politica`, o `prazo` aplicado (`dias`, `regra`, `versao`) e `vence_em` em UTC. Para `desconhecido`, `conflitante` e `restrito`, o estado já está decidido antes da avaliação de validade. Nesses casos `prazo` e `vence_em` são `None`.

Para os demais estados, o serviço normaliza o campo do Claim como na relevância (`Telefone` vira `telefone`). Cada vínculo `sustenta` não substituído usa a data de coleta da Evidence e a `politica_fonte` da ocorrência de origem do Snapshot no mesmo Workspace. A tabela fechada `FONTES_DE_FRESCOR` em [servico.py](../../src/raio_x/evidencias/servico.py) cobre os títulos de `FONTES_DE_POLITICA` e a migração `legado-beta` (`legado_beta`). A Receita usa `rfb` e os sites usam `site`. O campo livre `fonte` pode conter uma URL e não decide a validade. Uma política de origem fora da tabela causa `FrescorRecusado` com código `fonte_desconhecida`, sem repetir a entrada.

O prazo informado é o do apoio que vence por último, mesmo quando já venceu. Em empate vale o primeiro vínculo na ordem de leitura. O instante `vence_em` ainda é válido. Um microssegundo depois o Claim fica `desatualizado`. Trocar a política e consultar de novo usa os metadados locais, sem ler o conteúdo do Snapshot, consultar a rede ou alterar o histórico.

### Campos com vários valores (#264)

Uma empresa pode ter dois telefones válidos em páginas diferentes. Nos campos abaixo, valores distintos em evidências distintas coexistem: o Claim **não** fica `conflitante`, e as demais regras da tabela continuam valendo para cada Claim (sustentação, fonte restrita, frescor e tipo). Uma evidência que diverge do valor do Claim continua sem sustentá-lo: sozinha, deixa o Claim `desconhecido`; junto de uma que sustenta, não muda o estado pela regra de conflito e fica consultável.

O conjunto é `CAMPOS_MULTIVALORADOS`, em `raio_x.evidencias`, na versão `VERSAO_CAMPOS_MULTIVALORADOS = "2"`:

- `canal_de_atendimento`
- `cliente_citado`
- `email`
- `meio_de_pagamento`
- `perfil_social`
- `planos_publicados`
- `telefone`

Os candidatos da #283 foram avaliados um a um:

| Campo | Decisão | Motivo |
| --- | --- | --- |
| `email` | vários | a empresa publica um endereço por área |
| `planos_publicados` | vários | um nome de plano por Claim, sem preço nem lista; planos diferentes não se contradizem |
| `endereco` | único | dois endereços para o mesmo alvo podem ser divergência; filiais têm alvo próprio (Establishment) |
| `responsavel_tecnico` | único | nenhum produtor grava o campo hoje; na dúvida, a regra aponta o conflito |

O nome do campo do Claim passa pela mesma normalização da relevância (NFKC, `casefold` e espaços colapsados): `TELEFONE` entra; `telefones`, `teléfone` e `cliente citado` ficam fora. Campo fora do conjunto, inclusive desconhecido, é de valor único.

O conjunto é **fechado** para que um nome novo ou digitado errado não deixe de acusar divergência sem que alguém decida: na dúvida, a regra aponta o conflito. Para acrescentar um campo, numa issue e num PR:

1. inclua o nome já normalizado em `CAMPOS_MULTIVALORADOS` (`src/raio_x/evidencias/estado.py`) e suba `VERSAO_CAMPOS_MULTIVALORADOS`;
2. atualize a lista deste documento;
3. atualize a lista esperada e a versão em `tests/evidencias/test_evidencias_multivalorados.py`.

O estado é derivado a cada leitura, então a mudança vale para os dados já gravados, sem migração.

## De que unidade o trecho fala (#356)

Um site pode ser de várias unidades. Antes de ligar um contato a uma delas, é preciso saber se o trecho cita aquela unidade. A regra fica num lugar só, [`raio_x.evidencias.atribuicao`](../../src/raio_x/evidencias/atribuicao.py), em duas funções puras: sem banco, rede, relógio nem log. A [atribuição por site](analise.md#atribuição-por-site) da análise já as usa; a #327 vai usar.

**`situacao_do_site(cnpjs_no_site, cnpj_do_alvo)`** compara os CNPJs que o site mostra com o da unidade procurada e devolve um `SituacaoDoSite`:

| Situação | Quando |
| --- | --- |
| `sem_cnpj` | O site não mostra CNPJ, com ou sem CNPJ do alvo. |
| `confirmada` | O site mostra só o CNPJ do alvo. |
| `varias_unidades` | O site mostra o CNPJ do alvo e outros. Também quando não mostra o do alvo, mas mostra ao menos um da mesma raiz, com ou sem CNPJ de outra raiz. |
| `divergente` | O site só mostra CNPJ de outra raiz. Também quando o alvo não tem CNPJ (`None`) e o site mostra algum. |

A mesma raiz conta aqui como a mesma empresa, como no conector do site; isso não funde Companies (regra 1 da [ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md)). O caso do alvo sem CNPJ tem um limite aceito: um candidato cujo site mostra a matriz e uma filial fica sem os dados do site.

A comparação usa os 14 dígitos: máscara, ordem e repetição não mudam o resultado. `cnpjs_no_site` é uma lista, tupla ou conjunto com os CNPJs de **todas** as páginas lidas. Faltar um CNPJ na lista pode transformar `varias_unidades` em `confirmada`.

**`cita_so_a_unidade(trecho, cnpj)`** é verdadeira quando o trecho traz o CNPJ completo da unidade e nenhum outro CNPJ válido. O rigor é diferente nos dois lados, porque o erro caro é entregar o contato a quem não é:

- **Para confirmar**, o número tem de estar escrito como `raio_x.empresas.normalizar_cnpj` aceita (com ou sem ponto, barra, hífen e espaço) e não pode continuar em outro número, como em `.../0001-31/0002-12`.
- **Para recusar**, nos cortes da máscara, basta outro CNPJ válido, mesmo com travessão no lugar do hífen ou dígitos de largura total.

Fora dos cortes da máscara, o número precisa vir logo depois de um rótulo como `CNPJ`, `CNPJ:` ou `CNPJ nº` e passar por `normalizar_cnpj` na grafia original. Por exemplo, com o rótulo, um espaço depois do sétimo dígito não esconde uma segunda unidade. Sem o rótulo, dois números avulsos de sete dígitos continuam separados.

O que **não** decide:

- **Endereço.** A regra 3 da [ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md) também o admite, mas o Beta não o lê: comparar endereço em texto livre erra, e o erro entrega o contato a quem não é. Trecho que só traz o endereço fica sem unidade.
- **Raiz, CNPJ incompleto ou com dígito verificador errado.** Não citam a unidade e não contam como outra empresa.
- **CNPJ alfanumérico.** Segue a regra do projeto: `normalizar_cnpj` só aceita dígitos. Como argumento, é recusado; dentro do trecho, não é reconhecido. Quando `normalizar_cnpj` passar a aceitá-lo, esta leitura precisa mudar junto.

**Passe a frase inteira.** A função só vê o texto que recebe. A extração do site corta `origem.trecho` em 160 caracteres (`LIMITE_TRECHO`, em `raio_x.site.extracao`); se o segundo CNPJ ficar depois do corte, o trecho parece citar uma unidade só. O que fazer com o trecho cortado é regra de quem chama, na #326.

Trecho vazio, CNPJ inválido ou argumento de outro tipo levanta `EvidenciaInvalida`, sem repetir o valor. Um CNPJ inválido em `cnpjs_no_site` recusa a lista inteira.

## Revisão humana auditada

`registrar_revisao` acrescenta uma `Revisao` com revisor, motivo, valor corrigido e instante (relógio injetado). Ela nunca altera o Claim original, o Snapshot, a FieldObservation nem a Evidence: um teste compara o conteúdo de `observacoes` e as evidências antes e depois.

- `historico` devolve a versão 1 (o Claim original, sem revisor nem motivo) e uma versão por revisão, em ordem.
- `valor_vigente` é o valor da última revisão; sem revisão, o do Claim.
- O valor corrigido precisa diferir do vigente. Voltar a um valor anterior é válido.
- A versão é a chave da revisão. Duas revisões simultâneas da mesma versão não se sobrepõem: só uma confirma e a outra falha com `ConflitoDeIdentidade`. Toda confirmação devolvida fica no histórico (L-105). A garantia é do adaptador (próxima seção); o teste usa duas threads e uma barreira, sem `sleep`, sobre o `ArmazenamentoEmMemoria` real.

## Armazenamento

`ArmazenamentoEvidencias` (Protocol) é a porta de persistência: `inserir_claim`, `obter_claim`, `listar_claims_do_alvo`, `inserir_evidencia`, `obter_evidencia`, `inserir_ref`, `listar_refs`, `inserir_revisao` e `listar_revisoes`. Usa linhas (`dict`), como a de `observacoes`, para que o adaptador SQLite não precise importar o Domínio. Os `inserir_*` não sobrescrevem e devolvem `False` se a chave já existia; **conferir a chave e gravar a linha é uma operação indivisível do adaptador**, de modo que, de duas gravações da mesma chave, uma devolve `True` e a outra `False`, sem perder nenhuma confirmação (L-105). `ArmazenamentoEmMemoria` a implementa para os testes, com um `RLock` por instância, e devolve cópias. O adaptador SQLite da parte 2 cumpre isso com `INSERT ... ON CONFLICT DO NOTHING` sob `BEGIN IMMEDIATE` (seção "Persistência SQLite").

`LeituraDeObservacoes` é o recorte de `ArmazenamentoObservacoes` que o serviço lê: `obter_ocorrencia`, `obter_snapshot`, `ler_conteudo` e `obter_observacao`. Um teste liga o serviço ao `ArmazenamentoSqlite` real, só para leitura; na parte 2, o SQLite também guarda os Claims, as Evidences, os vínculos e as revisões.

## Persistência SQLite (#217)

Parte 2 da #41: o adaptador [`raio_x.db.sqlite_evidencias`](../../src/raio_x/db/sqlite_evidencias.py) (`ArmazenamentoSqlite.evidencias`) cumpre o Protocol `ArmazenamentoEvidencias` sobre a migração [`0007_evidencias.sql`](../../src/raio_x/db/migrations/sqlite/transacional/0007_evidencias.sql). O pacote `raio_x.evidencias` não mudou. O mesmo conjunto de testes de contrato roda sobre `ArmazenamentoEmMemoria` e sobre o SQLite (`tests/evidencias/test_evidencias_contrato_armazenamento.py`).

### Tabelas

| Tabela | Chave | Observação |
| --- | --- | --- |
| `claim` | `(workspace_id, claim_id)` | `CHECK` de `dimensao` e `natureza`; índice por Workspace, alvo e campo. |
| `claim_evidence` | `(workspace_id, evidence_id)` | Chaves estrangeiras para `snapshot` e `field_observation`; `CHECK` de `tipo`; `trecho` pode ser `NULL` só quando `restrita = 1`. |
| `claim_evidence_ref` | `(workspace_id, claim_id, evidence_id)` | Chaves estrangeiras para `claim` e `claim_evidence`; `CHECK` de `relevancia` e `metodo`. |
| `claim_revision` | `(workspace_id, claim_id, versao)` | `versao >= 2` (a 1 é o próprio Claim); chave estrangeira para `claim`. |

A tabela `evidence` da `0002` é a da migração do Beta (trecho obrigatório, sem hash nem marca de fonte restrita) e continua como estava: a Evidence deste contrato, que pode não guardar o trecho, fica em `claim_evidence`. O **estado** do Claim (os seis estados) não é coluna: é derivado a cada leitura das evidências, do relógio e do prazo (`raio_x.evidencias.estado`); gravá-lo o deixaria velho. Os domínios fechados que o contrato grava (natureza, dimensão, tipo, relevância e método) têm `CHECK`, e `test_check_de_dominio_bate_com_o_enum_do_contrato` os compara com os enums.

### Garantias

- **Isolamento:** toda chave e toda consulta começam por `workspace_id`; ler com o Workspace de outro devolve `None` ou lista vazia, e as chaves estrangeiras são compostas com o Workspace.
- **Não sobrescreve, indivisível:** `inserir_*` é `INSERT ... ON CONFLICT DO NOTHING` na transação de escrita (`BEGIN IMMEDIATE`) e devolve `False` se a chave já existia. De duas gravações da mesma chave, em threads ou em processos, uma devolve `True` e a outra `False` (L-105; `test_gravacao_concorrente_da_mesma_chave_confirma_uma_so_em_cada_tabela`, `test_dois_processos_gravando_a_mesma_versao_confirmam_um_so`).
- **Só de acréscimo:** `UPDATE` e `DELETE` nas quatro tabelas são recusados por gatilho (`registro_imutavel`). O `INSERT OR REPLACE` sobre linha existente também, nas conexões de escrita abertas por `abrir_conexao`, que ligam `PRAGMA recursive_triggers` ([banco transacional](persistencia-sqlite.md), #248). A revisão é uma linha nova; o Claim, o Snapshot e a FieldObservation nunca são alterados por ela.
- **Referência inexistente falha fechado:** Snapshot ou FieldObservation que não existe no Workspace, FieldObservation de outro Snapshot, Claim ou Evidence inexistente falham com `ReferenciaInexistente`, sem gravar. Dentro de `ArmazenamentoSqlite.transacao_unica()`, uma falha desfaz também o que a transação já tinha gravado.
- **Fonte restrita sem payload (L-103):** a Evidence restrita guarda a referência e o hash (`trecho_sha256`); `trecho` é `NULL`, e o `CHECK` recusa `restrita = 1` com trecho. O vínculo de uma Evidence restrita guarda só `valor_sha256`; um gatilho recusa `valor_evidenciado` nele. O Claim guarda o `valor` que o chamador afirmou, que não é conteúdo da fonte.
- **Linha do contrato, exata:** campo a mais ou a menos que o contrato é recusado antes de gravar (`ErroPersistencia`), nunca descartado em silêncio. `restrita` volta como `bool`, como na memória.
- **Mais estrito que a memória:** o SQLite também recusa valores fora dos domínios, vínculo ou revisão de Claim ou Evidence inexistente, e `versao < 2`. O serviço nunca produz esses casos; o armazenamento em memória é só o dublê dos testes.

### Leitura pela CLI

```bash
raio-x evidencias claim CLAIM_ID --saida saida/ [--prazo-dias 30] [--workspace beta]
```

O comando lê `saida/banco/sift.sqlite3` com o esquema de evidências da migração `0007` já aplicado. Banco ausente, esquema pendente ou Claim inexistente no Workspace retornam código 1. A consulta preserva os arquivos do banco e dispensa o arquivo de snapshots.

O JSON traz o Claim, a situação (estado, valor vigente e prazo usado), as evidências não substituídas (com relevância e método de cada vínculo) e o histórico de revisões do Workspace pedido (padrão: o do Beta). Numa fonte restrita, `trecho` e `valor_evidenciado` saem `null`, com o hash.

Sem `--prazo-dias`, o comando lê a política versionada. O objeto `situacao` contém `estado`, `valor_vigente`, `prazo_dias`, `regra`, `versao`, `politica` (hash) e `vence_em` (ISO 8601 em UTC). Sem avaliação de validade, prazo, regra e vencimento saem `null`. Uma recusa de frescor retorna código 1 com o motivo em stderr.

Com `--prazo-dias`, o comando mantém o formato anterior de `situacao` com `estado`, `valor_vigente` e `prazo_dias`. Aceita de 1 dia até o número de dias entre a data corrente em UTC e 31/12/9999. Inteiros fora desse intervalo são recusados com código 1 antes da abertura do banco.

### Migração e caminho de volta

A `0007` só cria tabelas, índices e gatilhos novos; não altera a `0001` a `0006`, não refaz tabela e não toca em dado existente (`tests/evidencias/test_evidencias_migracao.py`). Como as demais, é só para frente: não há `down`. Abrir o armazenamento (`ArmazenamentoSqlite.abrir`) aplica as migrações pendentes **sem fazer backup**: antes de subir uma versão com migração nova, faça o [backup dos bancos](persistencia.md#bancos-sqlite-do-beta-local-backup-e-restore-103). O caminho de volta é restaurar o backup tirado antes de migrar (`raio-x backup`, [persistência local](persistencia.md)); as quatro tabelas nascem vazias. Aplicar de novo não faz nada, e editar a `0007` depois de aplicada aborta a abertura (checksum, ADR 0008).

## Fora desta parte

- **Persistência SQLite**: entregue na parte 2 da #41 (#217), na seção "Persistência SQLite". Na parte 1 não havia migração.
- **Validador semântico com IA simulada** e testes de prompt injection: parte 3 da #41.
- **Quais fontes são restritas**: a política de fontes (`pistas.politica`) ainda não dá esse veredito; o serviço recebe `fonte_restrita` por injeção.
- **Existência do alvo**: o serviço valida o formato do `Alvo`, não que a Company ou a Establishment exista no Workspace; essa checagem é de quem liga `empresas` a `evidencias`.
- **Reavaliar a relevância** de um EvidenceRef já gravado (por exemplo, depois de um validador novo) não existe: a decisão é de acréscimo.
- `analise`, `contatos` e os demais módulos da camada de baixo não podem importar `evidencias`, porque ela fica numa camada acima. A ligação com o dossiê fica a cargo de módulos de camada superior.

## Como verificar

```bash
uv run pytest tests/evidencias -q
uv run mypy src/raio_x/db/sqlite_evidencias.py
uv run lint-imports
uv run mypy src/raio_x/evidencias
```
