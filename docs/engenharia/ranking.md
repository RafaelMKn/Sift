# Ranking explicável (#316)

Parte 1 da [#47](https://github.com/RafaelMKn/Sift/issues/47). O pacote [`raio_x.ranking`](../../src/raio_x/ranking/__init__.py) ordena os candidatos que já passaram nos oito gates e mostra de onde vem cada nota. O cálculo é feito de regras puras: sem IA, banco, rede nem relógio. A [gravação](#gravação-e-leitura-433) guarda pesos e rankings com histórico. No produto, quem usa o pacote é o [serviço de qualificação](gates-da-qualificacao.md#serviço-de-qualificação), chamado pela análise; a [tela de estratégia](#tela-de-estratégia-329) grava e ativa os pesos. Os códigos são os do contrato compartilhado da M4 ([#63](https://github.com/RafaelMKn/Sift/issues/63)).

## O que a nota diz

A nota ordena candidatos do mesmo ranking. Ela **não é chance de compra**, não mede probabilidade e não compensa um gate reprovado.

O Potencial de 0 a 100 é outra medida, calculada em [`raio_x.analise`](../../src/raio_x/analise.py), e fica separado: não entra na conta e não é alterado por ela.

## Política e pesos

`RankingPolicy` tem a chave `(workspace_id, policy_id, versao)` e os `Pesos`. É imutável: mudar um peso é criar outra versão. `versao` é um inteiro a partir de 1. Cada peso é um inteiro não negativo, e os quatro somam 100.

| Componente | Código | Peso inicial |
| --- | --- | --- |
| Fit | `fit` | 40 |
| ICP opcional | `icp_opcional` | 25 |
| Força da oportunidade | `forca_da_oportunidade` | 20 |
| Cobertura | `cobertura` | 15 |

**Os pesos iniciais são hipótese sem medição**, a calibrar, como registra a [ADR 0009](../adr/0009-escopo-de-produto-do-beta.md#pendências). Eles ficam em [`pesos.json`](../../src/raio_x/ranking/pesos.json), com `hipotese: true`, e não têm valor padrão no código: quem cria a política informa os pesos, por exemplo os de `ler_pesos_iniciais()`. A `versao` do arquivo identifica o arquivo; a da política é de quem a cria.

O arquivo é recusado se faltar ou sobrar uma chave, se uma chave se repetir, se `hipotese` não for `true` ou `false` ou se os pesos não seguirem a regra acima.

## Entrada

`ranquear(politica, candidatos)` recebe um `Candidato` por unidade:

| Campo | Conteúdo |
| --- | --- |
| `unidade` | `(workspace_id, alvo, oferta_id)`, a unidade única da M4 |
| `estado` | estado da qualificação: `actionable`, `pending`, `ineligible`, `blocked` ou `stale` |
| `icp` | id e versão do ICP e `tem_opcional`, que diz se ele tem algum critério opcional |
| `qualificacao` | id e versão da política de qualificação |
| `fit`, `icp_opcional`, `forca_da_oportunidade`, `cobertura` | `ValorDoComponente` ou `None`, quando falta |

`ValorDoComponente` leva um `Decimal` de 0 a 100, com até quatro casas, e as referências (ids de Claim ou de Evidence) que o sustentam. `int`, `float` e texto são recusados. Valor sem referência é aceito, porque uma cobertura zero não tem evidência para citar. O pacote não confere se a referência existe.

A conversão do dado de origem para a escala de 0 a 100 é de quem chama, inclusive o arredondamento de uma proporção como 2 de 3. No produto, o Fit entra como a nota de 0 a 10 vezes 10. Este pacote não define como medir a força da oportunidade.

## Conta

1. Contribuição: `pontos = peso × valor`.
2. Pontos do candidato: a soma das contribuições.
3. Nota: pontos divididos pela soma dos pesos aplicados, de 0 a 100, com duas casas e o meio arredondado para cima.

Contribuições e pontos são decimais exatos. Só a nota é arredondada, e ela serve para mostrar: a ordem usa os pontos. Por isso, dois candidatos podem mostrar a mesma nota sem estarem empatados.

**ICP sem critério opcional:** `icp_opcional` não se aplica a nenhum candidato. Ele sai da conta de todos, e a soma dos pesos aplicados passa a ser a dos outros três. O valor informado para um ICP sem opcional é recusado, até quando é zero.

## Resultado

`RankingResult` traz a política (com os pesos), o ICP, a política de qualificação, os componentes aplicados, a soma dos pesos e três listas:

| Lista | Quem entra | O que traz |
| --- | --- | --- |
| `ordem` | `actionable` com todos os componentes aplicados | posição, nota, pontos e a contribuição de cada componente com as referências |
| `incompletos` | `actionable` a que falta componente | o que falta e a contribuição do que há, sem nota nem posição |
| `fora_da_ordem` | os outros estados | o estado, como motivo, sem nota nem posição |

Componente ausente não vira zero, mesmo com peso zero na política. Componente zero conta como zero e o candidato segue na `ordem`.

**Desempate**, nesta ordem: maior Fit, maior cobertura e a chave `(alvo.tipo, alvo.id, oferta_id)`, em ordem crescente. A ordem de chegada dos candidatos não muda o resultado. `incompletos` e `fora_da_ordem` seguem a mesma chave.

Sem candidatos, o resultado é vazio: ICP e política de qualificação `None`, nenhum componente e soma dos pesos 0.

## Recusas

`RankingRecusado` (um `ErroSift`) leva um código fixo, e a mensagem não repete o valor recebido. A entrada é recusada inteira.

| Código | Quando |
| --- | --- |
| `entrada_invalida` | tipo, texto, versão ou estado fora do contrato |
| `valor_invalido` | valor que não é `Decimal` finito de 0 a 100 com até quatro casas |
| `pesos_invalidos` | peso não inteiro, negativo ou soma diferente de 100 |
| `pesos_sem_aplicacao` | todo o peso está em `icp_opcional` e o ICP não tem critério opcional |
| `configuracao_invalida` | arquivo de pesos ausente, ilegível ou fora do formato |
| `componente_nao_aplicavel` | valor de `icp_opcional` para um ICP sem critério opcional |
| `versao_divergente` | candidatos de ICP ou de política de qualificação diferentes, em id, versão ou `tem_opcional` |
| `workspace_divergente` | candidato ou política de outro Workspace |
| `candidato_divergente` | a mesma unidade com conteúdos diferentes; a repetição idêntica conta uma vez |
| `linha_adulterada` | o ranking lido não confere com o hash gravado |

A conferência de versão vale para todos os candidatos, inclusive os que ficariam em `fora_da_ordem`: quem chama separa por versão antes.

## Gravação e leitura (#433)

`HistoricoDeRankings(armazenamento.rankings, agora=...)` é o serviço. O relógio vem de quem chama e precisa ter fuso. Toda operação é de um Workspace.

| Método | O que faz |
| --- | --- |
| `gravar_pesos(politica) -> bool` | cria a versão; `False` se ela já existia igual; a mesma chave com outros pesos é `RegistroImutavel` |
| `obter_pesos(workspace_id, policy_id, versao)` | a versão, ou `None` |
| `ativar_pesos(workspace_id, policy_id, versao, *, autor) -> Ativacao` | ativa uma versão existente; ativar a já ativa não cria linha |
| `ativacoes_dos_pesos(workspace_id)` | todas as ativações, na ordem |
| `pesos_ativos(workspace_id)` | os pesos ativos, ou `None`; só lê |
| `garantir_pesos_iniciais(workspace_id) -> RankingPolicy` | os pesos ativos; na primeira vez, cria a versão 1 de `pesos` (40, 25, 20 e 15), com autor `sistema` |
| `gravar(workspace_id, oferta_id, candidatos, *, qualificacoes) -> RegistroDoRanking` | calcula com os pesos ativos e grava; `qualificacoes` diz o `qualification_id` de cada alvo `actionable` |
| `obter(workspace_id, ranking_id)` | um ranking, ou `None` |
| `historico(workspace_id, oferta_id)` | os rankings da oferta, do mais antigo ao vigente |
| `vigente(workspace_id, oferta_id)` | o vigente, ou `None` |

Ler nunca grava.

A migração `0015` cria cinco tabelas só de acréscimo: `ranking_policy`, `ranking_policy_ativacao`, `ranking_result`, `ranking_item` e `ranking_vigencia`. O banco repete as regras para quem escreve SQL direto: pesos inteiros que somam 100, item só de qualificação `actionable` do mesmo alvo e oferta, referências do mesmo Workspace, posição nula só em incompleto e nenhuma alteração ou exclusão. Nenhum valor de Claim, trecho ou contato é copiado.

**O que o banco não confere:** ranking sem nenhum item, nota acima de 100 e campos a mais em `contribuicoes`. Só o serviço garante isso.

Se outra versão dos pesos for ativada durante a gravação, o resultado com os pesos antigos não é gravado: `gravar` recalcula com a versão nova.

**Coorte.** `chave_da_coorte` é o SHA-256 da versão das regras, da oferta, dos pesos, do ICP, da política de qualificação e, por alvo, da qualificação, das contribuições e das referências. Gravar a mesma coorte de novo, mesmo ao mesmo tempo, devolve o mesmo resultado. Uma coorte que volta a valer (pesos antigos reativados, por exemplo) passa a ser a vigente sem criar outro resultado.

Só os candidatos `actionable` são gravados (`ordem` e `incompletos`); `fora_da_ordem` não é guardado, e por isso o ranking lido o traz vazio. Uma coorte vazia, sem nenhum `actionable`, é recusada.

## Exemplo calculado à mão

Dados sintéticos, com os pesos iniciais (40, 25, 20 e 15) e a mesma oferta.

| Alvo | Estado | Fit | ICP opcional | Força | Cobertura |
| --- | --- | --- | --- | --- | --- |
| `a` | `actionable` | 70 | 50 | 60 | 80 |
| `b` | `actionable` | 100 | 0 | 60 | 80 |
| `c` | `actionable` | 100 | falta | 60 | 80 |
| `d` | `ineligible` | 100 | 100 | 100 | 100 |
| `e` | `actionable` | 100 | 50 | 0 | 80 |

Para `a`: 40 × 70 = 2800, 25 × 50 = 1250, 20 × 60 = 1200 e 15 × 80 = 1200. A soma é 6450, e 6450 ÷ 100 = 64,50.

| Posição | Alvo | Contribuições | Pontos | Nota |
| --- | --- | --- | --- | --- |
| 1 | `e` | 4000 + 1250 + 0 + 1200 | 6450 | 64,50 |
| 2 | `a` | 2800 + 1250 + 1200 + 1200 | 6450 | 64,50 |
| 3 | `b` | 4000 + 0 + 1200 + 1200 | 6400 | 64,00 |

`e` e `a` empatam em pontos, e o Fit maior põe `e` na frente. `c` fica em `incompletos`, porque falta o ICP opcional. `d` fica em `fora_da_ordem` com o motivo `ineligible`, apesar dos valores máximos.

Com um ICP sem critério opcional, os pesos aplicados são 40, 20 e 15, que somam 75. Para `a`: 2800 + 1200 + 1200 = 5200, e 5200 ÷ 75 = 69,33. `c` passa a ser completo.

| Posição | Alvo | Contribuições | Pontos | Nota |
| --- | --- | --- | --- | --- |
| 1 | `b` | 4000 + 1200 + 1200 | 6400 | 85,33 |
| 2 | `c` | 4000 + 1200 + 1200 | 6400 | 85,33 |
| 3 | `e` | 4000 + 0 + 1200 | 5200 | 69,33 |
| 4 | `a` | 2800 + 1200 + 1200 | 5200 | 69,33 |

`b` e `c` empatam em pontos, Fit e cobertura, e a chave decide.

## Verificação

```bash
uv run pytest tests/ranking tests/qualificacao/test_ranking_gravacao.py tests/qualificacao/test_ranking_migracao.py
uv run lint-imports
```

## Tela de estratégia (#329)

A tela `/estrategia` e as rotas `/api/estrategia` entregam a issue #329 e os pesos da #440.

| Ação | Rota | Efeito |
|---|---|---|
| Ler a política, o ICP e os pesos em uso | `GET /api/estrategia` | Nenhum. |
| Criar rascunho de limiar | `POST /api/estrategia/politica/rascunho` | Grava uma versão que não está em uso. |
| Ativar o rascunho | `POST /api/estrategia/politica/ativacao` | Troca o limiar em uso e registra autor e data. |
| Criar rascunho do ICP | `POST /api/estrategia/icp/rascunho` | Confere os critérios com `criterios_icp.ler` e o formato dos valores, e grava uma versão que não está em uso. |
| Ativar o ICP | `POST /api/estrategia/icp/ativacao` | Confere de novo, troca o ICP em uso e registra autor e data. |
| Conferir pesos | `POST /api/estrategia/pesos/conferencia` | Valida a soma 100. Não grava. |
| Criar rascunho de pesos | `POST /api/estrategia/pesos/rascunho` | Grava uma versão que não está em uso. Soma diferente de 100 é recusada (`pesos_invalidos`). |
| Ativar os pesos | `POST /api/estrategia/pesos/ativacao` | Troca os pesos em uso e registra o autor fixo e a data. |

- A versão ativa não é editável: mudar o limiar, o ICP ou os pesos cria outra versão.
- O limiar é um inteiro de 1 a 10. Outro valor é recusado (`limiar_invalido`), e a lista aceita vem em `limiares`.
- Sem nenhuma ativação, valem os pesos iniciais. O primeiro rascunho grava antes os iniciais como versão 1, sem ativá-los; o rascunho fica na versão 2 em diante.
- Ativar não apaga rankings: os anteriores continuam gravados e legíveis.
- `tipo_negocio` obrigatório é recusado (`tipo_negocio_obrigatorio`): o gate `icp` ficaria sempre sem avaliação. A tela orienta usar `cnae_principal`.
- Valor fora do formato do campo é recusado ao salvar (`criterio_invalido`), sem repetir o valor. A resposta traz a lista em `detail.campo` e a tela mostra a mensagem junto dela. A conferência é da borda web (`web/formato_dos_criterios.py`); o que os gates aceitam não mudou.

| Campo | `um_de` | `comeca_com` |
|---|---|---|
| `uf` | duas letras maiúsculas (`SP`) | uma ou duas letras maiúsculas |
| `municipio_codigo` | letras e números, até 16, com até 7 dígitos | o mesmo |
| `cnae_principal` | 7 dígitos (`8630503`) | até 7 dígitos (`8630`) |
| `telefone` | não aceito | 1 a 4 dígitos, o país e o DDD (`5521`) |
| `email` | não aceito | só a parte antes do `@` (com ou sem ele no fim), em minúsculas, sem espaços, com até 7 dígitos |
| `perfil_social` | `rede/nome` em minúsculas (`instagram/loja`), com até 7 dígitos | começo nesse formato |
| `tipo_negocio` | `ecommerce`, `b2b_servicos`, `clinica`, `saas` ou `outro` | começo de um deles |

`presente` vale para todos os campos. Nenhum critério aceita um contato inteiro (#477): telefone e e-mail não têm `um_de`, e nenhum valor passa de 7 dígitos, contando os separados por ponto, traço, sublinhado ou barra. A conferência vale ao salvar e ao ativar, nas três listas.

- Um pedido de ICP aceita até 50 critérios por lista, com até 2000 caracteres cada.
- A ativação leva a versão que a tela mostrava como ativa. Se ela mudou, a API responde `409` (`estrategia_mudou`) e nada é ativado. A conferência e a ativação são um passo só dentro de um processo; dois processos sobre o mesmo banco não se travam.
- Quem confirma a partir de uma prévia manda também `versoes_da_previa` (`icp`, `politica` e `pesos`; nulo quer dizer nenhuma em uso). Se qualquer uma das três mudou, a API responde o mesmo `409` e nada é gravado. O campo é opcional, e repetir a confirmação de uma versão já em uso continua sem erro (#486).
- No limiar e no ICP, o autor é o nome digitado na confirmação. Não há login, então ele não é uma identidade verificada.
- Nos pesos, o autor não pode ser apagado, então é sempre `operador-local`. Um corpo com `autor` é recusado.


## Prévia antes de ativar

`GET /api/estrategia/{politica,icp,pesos}/previa?versao=N` mostra o efeito do rascunho sobre o que já está gravado. Não grava nada e usa as mesmas regras da qualificação e do ranking.

- **Limiar e ICP:** compara o estado de cada par de empresa e oferta, hoje e com o rascunho. A amostra tem até 200 pares, sempre os mesmos para os mesmos dados (`TETO_DA_PREVIA`), e a resposta traz o total. Ela é lida em lote numa foto do banco, sem segurar quem grava (#499).
- **Pesos:** compara posição e nota no ranking inteiro de cada oferta. Usa os valores guardados no ranking; uma mudança nas empresas só aparece depois de gerar o ranking de novo.
- Se o ranking gravado não for das versões em uso, a resposta diz `desatualizado` e não há prévia dele.
- Sem par qualificado, a tela diz que não há o que comparar.
- A prévia mostra o nome da empresa e o da oferta. O nome da empresa é o da lista de empresas, com a mesma regra para fonte restrita e CPF. Sem nome, ou com a oferta fora do Portfólio, aparece o identificador. A resposta não leva contato, CNPJ nem trecho de Evidence.
- Com pesos, quem foi bloqueado depois que a fila foi ordenada vem marcado, pela mesma regra da lista acionável.
- A prévia vale enquanto as três versões em uso (cliente ideal, limiar e pesos) forem as de quando foi gerada. A tela confere ao voltar para a janela, ao ativar algo nela e antes de confirmar; se mudou, pede para gerar de novo e não envia a ativação.
- O servidor recusa a ativação quando a versão em uso do mesmo tipo mudou. Quando o pedido leva `versoes_da_previa`, como o da tela, recusa também se qualquer uma das três mudou.
