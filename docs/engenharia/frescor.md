# Política de frescor (#269)

Parte 1 da [#42](https://github.com/RafaelMKn/Sift/issues/42). O pacote [`raio_x.frescor`](../../src/raio_x/frescor/politica.py) diz qual prazo vale para um campo vindo de uma fonte e se um dado coletado ainda está dentro dele. A [base de empresas](base-de-empresas.md) (#322) a usa para dizer que um valor está desatualizado. O estado `desatualizado` das [evidências](evidencias.md) continua recebendo o prazo como parâmetro. Cache, revalidação e ligação com o serviço de evidências não fazem parte desta entrega.

## Configuração

[`frescor.json`](../../src/raio_x/frescor/frescor.json) acompanha o pacote. Prazos são dias inteiros.

| Chave | Conteúdo |
| --- | --- |
| `versao` | texto não vazio, sem espaço nas pontas |
| `campos` | objeto `campo: dias`, não vazio |
| `fontes` | objeto `fonte: dias`, o prazo máximo da fonte; opcional (ausente vale como `{}`) |
| `padrao` | dias de um campo sem regra; não pode ser maior que nenhum prazo de `campos` ou `fontes` |

`PoliticaFrescor.ler` (arquivo) e `carregar` (objeto já lido) levantam `ConfiguracaoDeFrescorInvalida`, sem repetir o valor recebido. Só `ler` alcança arquivo ilegível, JSON inválido ou truncado e chave repetida. Os dois recusam: chave obrigatória ausente, chave desconhecida, nome de campo ou fonte fora de `[a-z][a-z0-9_]*` e prazo que não seja inteiro positivo até `timedelta.max.days` (bool, fracionário e texto são recusados).

### Valores iniciais

São hipóteses sem medição, a calibrar, como registra a [ADR 0009](../adr/0009-escopo-de-produto-do-beta.md). A versão `f1` usa:

| Prazo | Campos |
| --- | --- |
| 30 dias (cadastral) | `cnpj`, `cnae_principal`, `municipio_codigo`, `municipio_nome`, `uf` |
| 14 dias (comercial e contato) | `email`, `telefone` |
| 7 dias (`padrao`) | os demais |

Nenhuma fonte tem prazo máximo na versão `f1`.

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

## Verificação

```bash
uv run pytest tests/frescor
uv run lint-imports
```
