# Precisão e custo marginal da busca

Simulação da [proposta de medição](../../docs/coleta/busca-e-agregadores.md#como-medir-na-etapa-seguinte).
Os números são inventados para conferir as contas. A precisão e o custo reais
continuam **não medidos** na #52. Nenhuma fonte foi ativada.

## Reproduzir

Na raiz, com Python 3.12, execute duas vezes e compare a saída. O exemplo
usa a biblioteca padrão e trabalha em memória, sem rede, banco ou arquivo de dados.

```bash
python -B -m experiments.busca.exemplo
python -B -m experiments.busca.exemplo
```

A chave `simulação` contém as duas rodadas e as diferenças. Na opção,
dois de três alvos compartilham um domínio. Um par está correto e se
repete. O terceiro alvo só tem candidato. A precisão é 1/2 e a cobertura
é 2/3. O total passa de 10 para 16, com 6 de acréscimo, 2 por consulta
e 6 por domínio novo. O JSON preserva decimais e frações como texto.

## Entradas e limites

[comparar(base, opcao)](medicao.py) recebe duas instâncias de `Rodada`.
O [exemplo](exemplo.py) constrói as tuplas de entrada. Todos os campos são
obrigatórios. Use inteiros positivos como chaves sintéticas opacas para
alvos, domínios já normalizados e motores. Não forneça nomes, consultas,
URLs, respostas ou credenciais.

- Use a mesma amostra não vazia de alvos distintos e o mesmo gabarito
  independente nas duas rodadas. Neste ensaio cada alvo tem exatamente
  um domínio esperado. Vários alvos podem compartilhar o mesmo domínio.
  Fixe o gabarito antes de gerar os vínculos. A função confere a igualdade
  e a completude, mas não consegue provar a independência do gabarito.
- Repita a janela inclusiva de dias sintéticos (início e fim positivos),
  o limite de consultas, a moeda (três letras maiúsculas) e a natureza
  do gasto. Compare `observado` com `observado` ou `estimativa` com
  `estimativa`, sem conversão. Ambos os cenários de teste são simulados.
- Cada vínculo traz alvo, domínio e um booleano de confirmação. Um candidato
  marcado como falso não acrescenta um par. A base pode ter confirmações
  prévias, mas inicia zero consultas de busca.
- Conte cada consulta lógica uma vez, inclusive as sem retorno. Informe por
  motor ativo uma tupla com chave, requisições iniciais e repetições.
  Cada consulta aciona pelo menos um motor e no máximo uma inicial por
  motor. Os totais não permitem reconstruir o percurso individual.
  A saída `por_motor` ordena os pares (requisições incluindo repetições,
  repetições) sem expor chaves.
- Use parcelas `Decimal` finitas e não negativas com até 18 casas inteiras
  e 8 fracionárias. Créditos não podem superar o bruto. Informe montantes
  disjuntos da rodada inteira. A função não multiplica os valores pelas
  contagens nem infere tarifas.

Uma entrada inválida impede o retorno da comparação inteira. A função
não grava estado nem inclui valores recebidos nos diagnósticos.

## Contas

- Precisão = pares confirmados distintos presentes no gabarito / pares
  confirmados distintos. Cobertura = alvos distintos com confirmação /
  alvos avaliados, mesmo quando o domínio confirmado está errado.
- Total = chamadas iniciais + repetições + verificação + infraestrutura
  − créditos. Marginal = total da opção − total da base. Valor negativo
  indica economia.
- Por consulta = marginal / consultas lógicas da opção. Por domínio novo =
  marginal / tamanho da diferença entre os conjuntos de domínios confirmados
  da opção e da base. Um novo alvo para um domínio já conhecido não aumenta
  esse divisor.
- Razões usam frações exatas. Divisor zero produz `None` (`null` no JSON).
  As contagens e os gastos continuam disponíveis.

## Verificar

Com o ambiente de desenvolvimento do projeto ativo, na raiz:

```bash
pytest -q tests/test_medicao_busca.py
mypy --strict experiments/busca tests/test_medicao_busca.py
ruff check --extend-select C901 experiments/busca tests/test_medicao_busca.py
ruff format --check experiments/busca tests/test_medicao_busca.py
./verificar.sh docs
```
