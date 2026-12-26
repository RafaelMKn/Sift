# Política de frescor (#269 e #282)

A [base de empresas](base-de-empresas.md) e o [serviço de evidências](evidencias.md#estados) usam [`raio_x.frescor`](../../src/raio_x/frescor/politica.py) para calcular a validade de um dado por campo e por fonte. Reavaliar os registros com outra política dispensa nova coleta.

## Configuração

[`frescor.json`](../../src/raio_x/frescor/frescor.json) acompanha o pacote. Prazos são dias inteiros.

| Chave | Conteúdo |
| --- | --- |
| `versao` | texto não vazio, sem espaço nas pontas |
| `campos` | objeto `campo: dias`, não vazio |
| `fontes` | objeto `fonte: dias`, o prazo máximo da fonte; opcional (ausente vale como `{}`) |
| `padrao` | dias de um campo sem regra; não pode ser maior que nenhum prazo de `campos` ou `fontes` |

`PoliticaFrescor.ler` (arquivo) e `carregar` (objeto já lido) levantam `ConfiguracaoDeFrescorInvalida`, sem repetir o valor recebido. Só `ler` alcança arquivo ilegível, JSON inválido ou truncado e chave repetida. Os dois recusam: chave obrigatória ausente, chave desconhecida, nome de campo ou fonte fora de `[a-z][a-z0-9_]*` e prazo que não seja inteiro positivo até `timedelta.max.days` (bool, fracionário e texto são recusados).

### Prazos de f2

A [ADR 0009](../adr/0009-escopo-de-produto-do-beta.md#pendências) deixa a classificação em aberto. A divisão por campo e o prazo de 45 dias são propostas do time na [decisão da #282](https://github.com/RafaelMKn/Sift/issues/282#issuecomment-7995961510). Todos os prazos são hipóteses sem medição, a calibrar no piloto.

| Prazo | Campos |
| --- | --- |
| 45 dias (cadastro) | `cnpj`, `razao_social`, `situacao_cadastral`, `porte_rfb`, `cnae_principal`, `municipio_codigo`, `municipio_nome`, `uf`, `endereco` |
| 14 dias (comercial e contato) | `email`, `telefone`, `perfil_social`, `canal_de_atendimento`, `evidencia_de_fit`, `descricao_institucional` |
| 7 dias (`padrao`) | os demais |

A fonte `site` limita o prazo a 30 dias. Assim, a mesma razão social vale por 45 dias no cadastro mensal da Receita e por 30 no site. O endereço do site também vale por 30 dias. Para telefone continuam valendo os 14 dias do campo.

Ao mudar nomes ou prazos, suba a versão. O teste [da configuração](../../tests/frescor/test_frescor_padrao.py) confere a composição de f2 com os nomes das rubricas, do Candidato e do cadastro. A regra de `evidencia_de_fit` vem diretamente da decisão da #282.

## Contrato

`PoliticaFrescor.prazo(campo, fonte)` devolve `PrazoAplicado(dias, regra, versao)`:

- campo com regra: vale o menor entre o prazo do campo e o da fonte. `regra` é `fonte` só quando o prazo da fonte é menor; no empate é `campo`;
- campo sem regra: `dias` é o `padrao` e `regra` é `padrao`, com ou sem prazo para a fonte.

`PoliticaFrescor.avaliar(campo, fonte, coletado_em=..., agora=...)` devolve `Avaliacao(situacao, vence_em, prazo, politica)`. `vence_em` é a coleta mais o prazo, em UTC. A situação é `valido` até `vence_em`, inclusive, e `vencido` depois. A conta é em UTC, então o fuso de entrada não muda o resultado.

Nomes e instantes são recusados com `FrescorRecusado`, cujo `codigo` é um destes:

| `codigo` | Quando |
| --- | --- |
| `campo_fora_do_formato`, `fonte_fora_do_formato` | o nome não casa com `[a-z][a-z0-9_]*`; normalizar é de quem chama |
| `instante_invalido` | a coleta ou o `agora` não é `datetime` |
| `instante_sem_fuso` | a coleta ou o `agora` não tem fuso |
| `instante_fora_do_intervalo` | a conversão para UTC ou o vencimento sai do intervalo do `datetime` |
| `coleta_no_futuro` | a coleta é posterior ao `agora` |

## Identidade da política

`PoliticaFrescor.hash` é o SHA-256 do JSON canônico de `versao`, `campos`, `fontes` e `padrao` (chaves ordenadas, sem espaços). A ordem das chaves no arquivo não muda o hash; mudar a versão, um prazo ou o conjunto de nomes muda. `Avaliacao.politica` leva esse hash, para quem guardar o resultado saber com qual política ele foi avaliado.

Os mapas são de leitura. Para identificar a configuração, use `politica.hash`. A instância não serve como chave de dicionário e não admite `copy.deepcopy` nem serialização com `pickle`. Para reconstruí-la, use `ler` ou `carregar` com os dados da configuração.

## Verificação

```bash
uv run pytest tests/frescor
uv run lint-imports
```
