# Pistas: grafo, manifesto de adaptador e roteador (#150)

Parte 1 da [#37](https://github.com/RafaelMKn/Sift/issues/37). O pacote `raio_x.pistas` define os tipos do grafo de pistas, o manifesto de adaptador e o roteador determinístico, tudo em memória. Este documento é o contrato que a persistência do grafo (#152) usa e que os adaptadores devem seguir; o Policy Gate (#151) está na seção "Policy Gate". Ele descreve o que o código faz hoje; o que fica para as outras partes está em "Fora desta parte".

Camada: Domínio, ao lado de `observacoes` e acima de `empresas` ([arquitetura de camadas](arquitetura-camadas.md)). O pacote importa só `raio_x.erros` e `raio_x.empresas` (`normalizar_recurso`, `TIPOS_DE_RECURSO`). Não importa rede, banco, `coleta`, `pipeline`, `tarefas` nem `guardrails_*`; um teste confere os imports. A única biblioteca padrão de URL permitida é `urllib.parse`, que só lê texto (o Policy Gate a usa).

## Tipos (`raio_x.pistas.tipos`)

Todos são `dataclass(frozen=True)`, validados na criação. Valor inválido levanta `PistaInvalida` (um `ErroSift` e `ValueError`), com mensagem que não repete o valor recebido.

| Tipo | Campos | Regra |
| --- | --- | --- |
| `Node` | `tipo`, `valor` | `tipo` é `dominio`, `url_canonica`, `perfil_plataforma` ou `cnpj`. O valor dos três primeiros passa por `empresas.normalizar_recurso`; um valor que ela recusa levanta `IdentidadeInvalida`. O `cnpj` guarda os 14 dígitos, sem pontuação; a criação confere o formato (14 dígitos) e o roteador confere os dígitos verificadores (regra 1). |
| `Origem` | `adaptador`, `fonte`, `recurso` | Adaptador, nome da fonte na política e recurso de onde a aresta saiu. |
| `EvidenciaRef` | `evidence_id` | Referência opaca à Evidência. A entidade vem na parte 3. |
| `Edge` | `relacao`, `de`, `para`, `origem`, `evidencia`, `identidades`, `escopo` | `origem` e `evidencia` são obrigatórias; aresta de um nó para ele mesmo é recusada. `identidades` são os alvos que o nó `para` resolve (vazio: não afirma nenhum). `escopo` é o recorte pedido sobre `para` (padrão `completo`). |
| `Clue` | `recurso`, `escopo`, `aresta` | Pista: um recurso a investigar. `aresta` é `None` quando a pista é uma semente. |
| `Action` | `acao`, `recurso`, `escopo`, `adaptador` | Ação aprovada. `Action.chave` é a tríade de deduplicação `(acao, recurso, escopo)`, a mesma da idempotência do WorkItem na [ADR 0010](../adr/0010-glossario-e-fronteiras-de-dominio.md). |
| `Result` | `acao`, `arestas`, `falha` | O que um adaptador devolve por uma Action: arestas ou, se a fonte não respondeu, a `falha` (ver abaixo). Com as duas, é recusado. |

Relações (`Relacao`): `declara`, `links_to`, `corroborates` e `conflicts`. Só `declara` e `links_to` ampliam a investigação (geram pistas). `corroborates` e `conflicts` entram no grafo e não geram Action.

`acao`, `escopo` e o nome do adaptador seguem `[a-z][a-z0-9_]{0,63}`.

`Node.dominio` é o domínio registrável do servidor do recurso, para `dominio` e `url_canonica`; um host sem domínio registrável (IP, sufixo fora da lista) vale por si. Para `perfil_plataforma` e `cnpj`, que não são servidores, é `None`.

### Falha da fonte (#275)

`Result.falha` separa "a fonte não respondeu" de "a fonte respondeu e não achou nada". É opcional (`None`) e de lista fechada, `FalhaDaFonte`; o código não leva endereço nem conteúdo.

| `FalhaDaFonte` | Quando |
| --- | --- |
| `tempo_esgotado` | A resposta não chegou no prazo. |
| `conexao_recusada` | A conexão não abriu ou caiu. |
| `nome_nao_resolvido` | O nome não resolveu no DNS. |
| `erro_do_servidor` | HTTP 5xx. |
| `limite_de_requisicoes` | HTTP 429. |

- **Só quando nada foi lido.** Se ao menos uma página respondeu, o resultado é normal, com as arestas dela.
- **Resultado sem `falha` conta como resposta da fonte**, com ou sem aresta. Recusa por política, robots.txt que proíbe e "não encontrado" entram aqui.
- **O roteador não decide nada com ela.** Guarda o código em `Roteamento.resultados` e segue como num resultado vazio. Quem a usa é o [disjuntor](orquestracao.md#o-que-conta-como-falha-275) do orquestrador.

O que o conector de site informa em cada caso está em [site](site.md#falha-da-fonte-275).

## Manifesto (`raio_x.pistas.manifesto`)

| Campo | Significado |
| --- | --- |
| `nome` | Nome do adaptador (único no roteador). |
| `accepts` | Tipos de nó que ele recebe como entrada. |
| `emits` | Tipos de nó que ele pode pôr no `para` de uma aresta. |
| `capabilities` | Ações que ele executa; cada uma vira o campo `acao` de uma Action. |
| `custo` | Inteiro maior ou igual a 0, somado em `Roteamento.custo_total` a cada Action emitida. |
| `limite` | Inteiro maior ou igual a 1: máximo de Actions por investigação para esse adaptador. |
| `politica` | Nome da fonte em [`docs/coleta/politicas-fontes.md`](../coleta/politicas-fontes.md), igual ao título da seção. A lista está em `FONTES_DE_POLITICA`; um teste compara a lista com o documento. |
| `servidor_por_recurso` | Opcional, `false` por padrão. `true` diz que cada recurso é um servidor diferente (sites), e não consultas ao mesmo serviço; aí o disjuntor conta a falha por domínio ([chave](orquestracao.md#chave-do-disjuntor-275)). Exige `accepts` só com `dominio` e `url_canonica`. Não entra na comparação entre manifestos. |

`Manifesto.carregar(dados)` aceita um dicionário (por exemplo, lido de JSON). Campo ausente, campo desconhecido, lista vazia ou repetida, tipo de nó desconhecido, número fora da faixa e fonte fora da lista levantam `ManifestoInvalido`, com o nome do campo na mensagem. `servidor_por_recurso` é o único que pode faltar. Exemplo (sintético):

```json
{
  "nome": "leitor_site",
  "accepts": ["dominio"],
  "emits": ["cnpj", "perfil_plataforma"],
  "capabilities": ["ler_site"],
  "custo": 2,
  "limite": 10,
  "politica": "Sites das empresas (HTTPX + lxml, Extruct)"
}
```

O manifesto declara o nome da fonte; ele não diz se a ação é permitida. Isso é decisão do avaliador de política.

## Roteador (`raio_x.pistas.roteador`)

```python
roteador = Roteador(
    alvo="alvo_exemplo",          # id opaco do alvo da investigação
    adaptadores=[...],            # objetos com `manifesto` e `executar(acao) -> Result`
    avaliador=avaliador,          # AvaliadorPolitica
    limite_de_acoes=50,           # máximo de Actions emitidas; sem valor padrão
)
roteamento = roteador.executar([Node("dominio", "example.com")])
```

`executar` roda a fila até acabar. Quem precisa de outro laço (fila persistida, retomada) usa os passos: `iniciar(sementes)` e `receber(result)` devolvem as novas Actions aprovadas, e `instantaneo()` devolve o retrato (`Roteamento`: `acoes`, `resultados`, `nos`, `arestas`, `descartes`, `custo_total`, `completo`).

### Regras

1. **Vínculo com o alvo.** As sementes são os nós já ligados ao alvo. Uma aresta entra no grafo quando o `para` dela, se for `cnpj`, tem os dígitos verificadores corretos, o `de` dela já está no grafo e as `identidades` dela não contradizem o alvo. Fora disso, é descartada:
   - `para` do tipo `cnpj` com 14 dígitos cujos verificadores não conferem: `cnpj_invalido`. A conferência reaproveita `empresas.normalizar_cnpj`, sem outro validador;
   - mais de uma identidade: `identidade_ambigua`;
   - uma identidade diferente do alvo, ou `de` fora do grafo: `sem_vinculo_com_alvo`.
   Aresta descartada não entra no grafo e não gera Action.
   Uma semente `cnpj` com dígitos verificadores errados é entrada do chamador: `iniciar` levanta `PistaInvalida` antes de registrar qualquer nó.
2. **Pista e ação.** Cada aresta aceita com `declara` ou `links_to` gera uma pista sobre o `para`. A pista vira uma Action por capacidade que algum adaptador aceita para aquele tipo de nó. Se mais de um adaptador tem a mesma capacidade, vale o de menor `custo` e, no empate, o de menor `nome`. Sem adaptador para o tipo: `sem_adaptador`.
3. **Deduplicação.** Uma Action com a mesma tríade `(acao, recurso, escopo)` de uma Action já aprovada é descartada como `duplicada` (a regra 5 trata a pista negada). A aresta que levou a ela continua no grafo; é assim que `site → agregador → site` termina. Outro escopo sobre o mesmo recurso é outra Action.
4. **Limites.** `limite_de_acoes` (global) e `Manifesto.limite` (por adaptador) cortam as Actions seguintes com `limite_de_passos` e `limite_do_adaptador`; `Roteamento.completo` passa a ser `False`.
5. **Política.** O roteador chama `avaliador.avaliar(acao, manifesto, pista)` e só emite a Action cuja `Decisao.aprovada` é `True`. A `pista` é o `Clue` que originou a Action: `pista.semente` é `True` para o recurso informado com o alvo (e `pista.origem` é `None`); numa pista descoberta, `pista.origem` é a `Origem` (adaptador, fonte e recurso) da aresta que a trouxe, e `pista.aresta` é a própria aresta. Uma negada vira `politica_negada`, com o motivo do avaliador em `detalhe`, e as outras pistas seguem. A tríade só conta como vista quando há Action aprovada. Uma negação vale para a combinação tríade e origem: a mesma origem não é reavaliada (`duplicada`), mas outra origem para a mesma tríade é avaliada. Depois que uma origem é aprovada, as pistas seguintes da mesma tríade, de qualquer origem, caem em `duplicada` sem nova avaliação, então sai uma única Action por tríade. Um avaliador que não devolve `Decisao` faz o roteador levantar `PistaInvalida` antes de emitir a Action.
6. **Adaptadores não chamam adaptadores.** O adaptador recebe só a Action e devolve um `Result` com arestas. Quem escolhe a próxima Action é o roteador. Um `Result` de uma Action que o roteador não emitiu, ou que já foi respondida, levanta `ResultadoInvalido`.
7. **Contrato do Result.** Toda aresta precisa ter `origem` igual a `(adaptador da Action, politica do manifesto, recurso da Action)` e `para.tipo` dentro de `emits`; senão, `ResultadoInvalido`. Nesse caso nada do `Result` é absorvido e a Action continua pendente.

### Troca de adaptador (#216)

`substituir(acao, *, indisponiveis) -> Action | None` troca o adaptador de uma Action pendente, para o [disjuntor por fonte](orquestracao.md#disjuntor-por-fonte-e-failover-216). `indisponiveis` é uma coleção de nomes de adaptadores; um texto solto ou outro valor levanta `PistaInvalida`. Action que não está pendente (não emitida, já respondida ou já trocada) levanta `ResultadoInvalido`. Nos dois casos nada muda.

- **Candidatos:** adaptadores fora de `indisponiveis`, que aceitam o tipo do recurso, declaram a capacidade e estão abaixo do próprio `limite`, em ordem de custo e nome. O atual nunca é candidato. O que está no limite é pulado sem descarte, para não marcar o roteamento como incompleto.
- **Política:** cada candidato passa pelo mesmo `AvaliadorPolitica`, com a `Clue` original. A negação vira um `politica_negada` por candidato; uma nova chamada para a mesma Action não o reavalia. Ela não conta para a deduplicação da regra 5.
- **Efeito:** o primeiro aprovado ocupa o lugar da Action em `acoes` e nas pendentes; a contagem por adaptador e o `custo_total` passam do antigo para o novo, e `limite_de_acoes` não é consumido de novo. Sem aprovado, devolve `None` e a Action fica como estava.
- **Quando pode:** só antes de a Action ser reservada no orçamento e gravada no grafo. O roteador não enxerga nenhum dos dois; quem chama garante.

Quem não chama `substituir` não vê diferença no roteamento.

### Determinismo

Mesma entrada, mesma saída e mesma ordem. As sementes e as arestas de cada `Result` são ordenadas antes do uso (ordem natural dos tipos), então a ordem em que o adaptador devolve as arestas não muda o `Roteamento` inteiro. Isso vale também para `resultados`: cada `Result` guardado traz as arestas em ordem natural, com todas as que o adaptador devolveu (repetidas e as descartadas depois, sem filtro). Dentro de uma pista, as Actions saem em ordem alfabética da capacidade. As Actions seguem a ordem de emissão; `nos` e `arestas` saem ordenados. O roteador não usa relógio, sorteio nem rede.

### Motivos de descarte

| `Motivo` | Quando |
| --- | --- |
| `sem_vinculo_com_alvo` | A aresta resolve outro alvo, ou o `de` dela não está no grafo. |
| `identidade_ambigua` | A aresta resolve mais de um alvo. |
| `cnpj_invalido` | O `para` da aresta é um `cnpj` cujos dígitos verificadores não conferem. |
| `duplicada` | Já existe Action aprovada para a tríade, ou a mesma origem já teve a tríade negada. |
| `sem_adaptador` | Nenhum adaptador aceita o tipo do nó. |
| `politica_negada` | O avaliador negou a Action para aquela origem. |
| `limite_do_adaptador` | O adaptador atingiu o `limite` do manifesto. |
| `limite_de_passos` | A investigação atingiu `limite_de_acoes`. |

## Policy Gate

Parte 2 da [#37](https://github.com/RafaelMKn/Sift/issues/37) (#151), em `src/raio_x/pistas/politica.py`. `PolicyGate` implementa o `AvaliadorPolitica` da parte 1 sem mudar o Protocol: `avaliar(acao, manifesto, pista) -> Decisao`. A `Decisao` aprovada não tem motivo; a negada traz em `motivo` o código de um `MotivoNegacao`, que o roteador grava em `Descarte.detalhe` (`politica_negada`).

```python
gate = PolicyGate(resolvedor=resolver_nomes, guardrail_url=avaliar_url)
roteador = Roteador(alvo="alvo_exemplo", adaptadores=adaptadores, avaliador=gate, limite_de_acoes=50)
```

`avaliar_url` é `raio_x.guardrails_url.avaliar_url`, que o Gate usa sem alterar. `resolver_nomes(host) -> iterável de endereços IP em texto` é do chamador (por exemplo, um `socket.getaddrinfo` na camada de coleta); ele pode devolver uma lista ou um gerador. Os dois entram por injeção e são obrigatórios: o pacote `pistas` fica abaixo de `guardrails_*` na [arquitetura de camadas](arquitetura-camadas.md) e não importa `socket`, então não há resolvedor nem guardrail "padrão" que passe sem o chamador ligar um. `guardrails_crawl` não entra: seus guardrails G17 a G22 olham o conteúdo já coletado (página de erro, injeção de prompt, CNPJ), não a rede.

### Ordem da decisão

O Gate para na primeira negação, nesta ordem:

1. **Origem.** Se a pista foi descoberta (não é semente), a fonte da origem (`pista.origem.fonte`) precisa estar na tabela de direitos (`origem_desconhecida`) e permitir repassar o dado (`origem_sem_direito`). A semente vem com o alvo e não tem origem a conferir.
2. **Destino.** A fonte do manifesto (`manifesto.politica`) precisa estar na tabela (`destino_desconhecido`) e permitir a ação (`destino_sem_direito`). Fonte com condição de uso que o Gate não verifica é negada (`fonte_condicional_sem_contexto`), na origem e no destino; ver "Direitos por fonte".
3. **Rede.** Só para recurso `dominio` ou `url_canonica`; `perfil_plataforma` e `cnpj` não são endereços de rede. Esquema `http` ou `https` (`esquema_nao_permitido`); URL legível, com host, sem credencial e com porta válida (`url_invalida`); host que não é da internet pública (`host_privado_ou_reservado`); guardrail de URL (`url_bloqueada_pelo_guardrail`, `url_exige_revisao`); e o DNS (`dns_nao_resolveu`, `dns_resposta_invalida`, `dns_resolve_para_interno`). O DNS é o último passo e só roda se tudo o que vem antes passou. Uma falha de DNS é negação, não exceção: vale tanto a que o resolvedor levanta na chamada quanto a que vem enquanto o Gate lê a resposta (`OSError` em qualquer ponto até o fim da leitura é `dns_nao_resolveu`), e uma pista negada assim não impede o roteador de seguir com as outras.

Entrada fora do contrato (não é Action, Manifesto ou Clue, ou a Action não é a da pista nem a do manifesto, ou o resolvedor injetado não é chamável) levanta `PistaInvalida` em vez de virar negação. O que o resolvedor devolve, em contrapartida, nunca levanta: um retorno que não é um iterável de textos vira `dns_resposta_invalida`.

### Direitos por fonte

A tabela `DIREITOS_PADRAO` tem uma entrada por fonte de `FONTES_DE_POLITICA`, com o status e a condição do [manifesto de política](../coleta/politicas-fontes.md). `Executa` é o direito do destino (a fonte pode ser a de uma Action) e `Repassa`, o da origem (o dado dela pode gerar uma pista para outra fonte); são direitos separados, e poder consultar uma fonte não dá o de repassar o que ela devolveu. Só uma fonte `permitido` executa ou repassa; a BrasilAPI de CNPJ executa sob condição e não repassa (ver abaixo). `só com API/contrato` não vale enquanto nenhum contrato existir, e fonte fora da tabela é negada. `Condição` é o que a linha de status da fonte exige e o Gate não consegue verificar (`nenhuma` quando a linha não exige nada que o Gate decida). Um teste compara a linha `Status` inteira de cada seção do documento com o texto esperado, e a tabela abaixo com o código.

| Fonte | Status | Executa | Repassa | Condição |
| --- | --- | --- | --- | --- |
| Dados abertos RFB/CNPJ | `permitido` | sim | sim | nenhuma |
| OpenStreetMap (Geofabrik + Pyosmium) | `permitido` | sim | sim | nenhuma |
| Sites das empresas (HTTPX + lxml, Extruct) | `permitido` | sim | sim | nenhuma |
| Busca web | `só com API/contrato` | não | não | nenhuma |
| Agregadores de links | `proibido` | não | não | nenhuma |
| Google Maps | `só com API/contrato` | não | não | nenhuma |
| Instagram | `proibido` | não | não | nenhuma |
| LinkedIn | `proibido` | não | não | nenhuma |
| Reclame Aqui | `proibido` | não | não | nenhuma |
| BrasilAPI: CNPJ | `permitido` | sim | não | `consulta_avulsa` |
| BrasilAPI: CEP e geocodificação | `desligada` | não | não | nenhuma |

**BrasilAPI: CNPJ.** O documento de política só a permite para consulta avulsa de um CNPJ por vez, por demanda; o volume vem do dump da RFB, e varredura e lote vão contra o serviço. A resposta não é guardada nem exportada ([P8](../coleta/politicas-fontes.md#respostas-sobre-as-fontes-condicionais)). Por isso a tabela dá a ela `executar` sob a condição `consulta_avulsa` e nega `repassar`. A Action, a pista e o manifesto da parte 1 não trazem um contexto inequívoco de consulta avulsa (`escopo` e `capabilities` são rótulos livres), e o Protocol não muda nesta parte. Então o Gate **sempre nega** a BrasilAPI de CNPJ como destino, com `fonte_condicional_sem_contexto`, e como origem com `origem_sem_direito` (não repassa). A liberação condicional entra quando a execução avulsa trouxer esse contexto no contrato; a origem provável é a [#34](https://github.com/RafaelMKn/Sift/issues/34). O dado da fonte continua vindo do dump da RFB (`Dados abertos RFB/CNPJ`, permitida).

Outras linhas de status também trazem ressalvas, mas elas não são decisão do Gate: a atribuição e a licença acompanham a exportação (RFB e OSM) e a regra de coleta de sites é conferida por site, no momento da coleta, pelo conector (ver "O que o Gate não verifica").

Quem tiver um contrato ou uma decisão nova passa a própria tabela em `direitos=`, com `Direitos(status, executar, repassar, condicao)`; a injeção serve para restringir e para os testes. A condição da tabela padrão vale também para a tabela injetada: se a injetada não trouxer condição, vale a do padrão. A liberação da BrasilAPI de CNPJ só entra quando o contrato trouxer o contexto de consulta avulsa ([#34](https://github.com/RafaelMKn/Sift/issues/34)). A mudança de status do documento continua exigindo o PR do documento. A tabela padrão não muda por configuração.

### Motivos de negação

O código é texto fixo e estável: nenhum traz URL, host ou endereço. Um teste compara esta tabela, na mesma ordem, com `MotivoNegacao` e exige um caso que produza cada motivo.

| Código | Quando |
| --- | --- |
| `origem_desconhecida` | A fonte da origem da pista não está na tabela de direitos. |
| `origem_sem_direito` | A fonte da origem não permite repassar o dado. |
| `destino_desconhecido` | A fonte do manifesto não está na tabela de direitos. |
| `destino_sem_direito` | A fonte do manifesto não permite a ação. |
| `esquema_nao_permitido` | O esquema não é `http` nem `https` (`ftp`, `file`, `data`, `javascript`, sem esquema). |
| `url_invalida` | URL ilegível, sem host, com usuário ou senha ou com porta inválida; em redirect e sub-recurso, também o domínio sem sufixo público conhecido. |
| `host_privado_ou_reservado` | Endereço IP fora da internet pública (loopback, rede privada, link-local, CGNAT, reservado, documentação, IPv4 embutido em IPv6); nome que só existe numa rede (sem ponto, `localhost`, `.local`, `.internal`, `.lan`, `.intranet`, `.corp`, `.home`, `.private`, `.localdomain`, `.home.arpa`); IP escrito como número inteiro, hexadecimal ou octal. |
| `url_bloqueada_pelo_guardrail` | O guardrail de URL deu `BLOQUEADA` (IP, porta fora de 443, domínio reservado, rede social, lista negra) ou devolveu algo que não é uma decisão conhecida. |
| `url_exige_revisao` | O guardrail deu `REVISAR`: a URL só segue depois de uma pessoa conferir. |
| `dns_nao_resolveu` | O resolvedor levantou `OSError`, na chamada ou enquanto a resposta era lida, ou não devolveu endereço. |
| `dns_resolve_para_interno` | Ao menos um endereço do nome não é da internet pública, ou não é um endereço IP. Um endereço interno recusa o nome inteiro. |
| `esquema_rebaixado` | Redirect ou sub-recurso de `https` para `http`. |
| `redirect_para_fora` | Redirect para outro domínio registrável. |
| `subrecurso_fora_do_dominio` | Sub-recurso de outro domínio registrável. |
| `fonte_condicional_sem_contexto` | A fonte tem uma condição de uso que o Gate não verifica (`Direitos.condicao`) e o contrato não traz o contexto: hoje, a BrasilAPI de CNPJ (só consulta avulsa). Vale para a origem e para o destino. |
| `dns_resposta_invalida` | O resolvedor devolveu algo que não é um iterável de textos (um texto único, `None`, número ou itens que não são texto). |

### Redirect e sub-recurso

O roteador só vê a URL que um adaptador devolve numa aresta; ele não vê os redirects que o conector seguiu. Por isso `PolicyGate` tem dois métodos para o conector chamar **a cada salto**, antes de conectar:

- `avaliar_redirect(de, para)`: `para` passa por esquema, host, guardrail e DNS como qualquer URL; não pode rebaixar `https` para `http`; e precisa ficar no mesmo domínio registrável de `de` (`empresas.normalizar_recurso`, com a lista de sufixos públicos), pois outro domínio entra como pista nova e passa pelo `avaliar` com os direitos dele. É a mesma regra do guardrail G11 de `guardrails_lead` ("redireciona para outro domínio").
- `avaliar_subrecurso(pagina, subrecurso)`: as mesmas regras, com `subrecurso_fora_do_dominio` no lugar de `redirect_para_fora`. Imagem, script ou quadro de outro domínio é negado.

Uma URL final que o adaptador reporte sem ter pedido o aval do salto ainda passa pelo `avaliar` como pista nova: um destino interno é negado pela rede (segunda barreira), mas um destino público de outro domínio seria aprovado, se a fonte permitir. Só o aval a cada salto o impede de seguir um redirect para outro domínio como se fosse a página pedida.

### O que o Gate não verifica

- **DNS rebinding.** O Gate resolve o nome para decidir, mas não conecta. O conector precisa conectar no endereço que ele conferiu, sem segunda resolução entre conferir e conectar.
- **robots.txt, `Crawl-delay`, termos do site e a taxa de 1 requisição por segundo por domínio** (decisão 1 do documento de política): são verificados por site, no momento da coleta, pelo conector. O Gate só diz se a fonte `Sites das empresas` pode ser consultada.
- **"Consulta avulsa" da BrasilAPI de CNPJ.** O contrato não traz esse contexto, então o Gate nega a fonte (`fonte_condicional_sem_contexto`) em vez de liberá-la pela fonte. Ele não distingue consulta avulsa de varredura e não tenta: a liberação entra quando a execução avulsa trouxer o contexto (origem provável: [#34](https://github.com/RafaelMKn/Sift/issues/34)).
- **Domínio registrável.** Vem da lista de sufixos públicos de `empresas.normalizar_recurso` (inclui hospedagens compartilhadas); em redirect e sub-recurso, nome sem sufixo conhecido é `url_invalida`.
- **Conteúdo.** Página de erro, injeção de prompt e identidade do CNPJ são dos guardrails de conteúdo, depois da coleta.

## Para a persistência do grafo (#152)

A #152 (entregue, [grafo de pistas persistido](grafo-de-pistas.md)) grava o grafo e liga as Actions aprovadas a WorkItems e as pistas aceitas, descartadas e negadas a RunEvents. O roteador não grava nada e não mudou. As saídas que ela consome, todas em `Roteamento`:

- `arestas` e `nos`: o grafo aceito, em ordem natural. Cada `Edge` traz `origem` e `evidencia`.
- `acoes`: as Actions aprovadas, na ordem de emissão; `Action.chave` é a tríade `(acao, recurso, escopo)` da idempotência.
- `descartes`: um `Descarte` por pista ou aresta recusada, com `motivo` (ver a tabela), `recurso` e `detalhe`. O `Descarte` não carrega a origem da pista nem o id da Action.
- `resultados`: o histórico, um `Result` por Action respondida, com todas as arestas que o adaptador devolveu (inclusive as que o roteador descartou depois), em ordem natural, e a `falha`, se houve.

## Para quem escrever adaptadores

Implemente `manifesto` (um `Manifesto`) e `executar(acao) -> Result`. Devolva só arestas, com `Origem` e `EvidenciaRef` preenchidas. Se a fonte não respondeu e nada foi lido, devolva `Result(acao, falha=...)` em vez de um resultado vazio ou de uma exceção; a exceção fica para o erro inesperado, que encerra a execução. Se cada recurso é um servidor diferente, declare `servidor_por_recurso`. Os adaptadores desta parte são falsos e ficam em `tests/pistas/`.

## Fora desta parte

- **Persistência e WorkItem:** o roteador não grava nada; o grafo, a ligação das Actions a WorkItems e os RunEvents das pistas estão em [grafo de pistas persistido](grafo-de-pistas.md) (#152, parte 3), que só lê o `Roteamento`.
- **Política real:** está em `politica.py` (#151; seção "Policy Gate"). O roteador só exige uma `Decisao`.
- **Adaptadores reais, orçamento de custo e tentativa de um adaptador alternativo quando o escolhido é negado:** não existem aqui. `custo_total` só soma o custo declarado.

## Como verificar

```bash
uv run pytest tests/pistas
bash verificar.d/py-importlinter.sh
bash verificar.d/py-mypy.sh
```

O Policy Gate roda sem rede: o DNS é falso e o `pytest-socket` bloqueia qualquer socket. `uv run pytest tests/pistas/test_politica_rede.py tests/pistas/test_politica_redirect.py tests/pistas/test_politica_sem_rede.py tests/pistas/test_politica_roteador.py` cobre os critérios de rede e de roteamento; `tests/pistas/test_politica_direitos.py` e `tests/pistas/test_politica_motivos.py`, os direitos (com as condições de cada linha do documento de política) e os motivos.
