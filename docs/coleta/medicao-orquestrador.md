# Medição do orquestrador com 1, 2 e 4 processos (#51)

Medida do `ServicoInvestigacao` sobre uma amostra **sintética**: não há site real, rede externa, IA nem dado real. Os números servem para comparar configurações entre si nesta amostra. Não são previsão de desempenho nem meta, e os [limites sugeridos](../engenharia/investigacao.md#limites-sugeridos) continuam sendo hipótese. A calibração com empresas reais é da [#339](https://github.com/RafaelMKn/Sift/issues/339), depois do Beta.

## Resumo

- Nenhum teto foi ultrapassado com 1, 2 ou 4 processos, inclusive com queda e retomada no meio.
- Com espera de rede simulada de 100 ms, a vazão em cache frio foi de 2,7, 5,5 e 10,2 ações por segundo com 1, 2 e 4 processos. Sem espera, foi de 12,9, 27,4 e 22,9: em 2 núcleos, o quarto processo não ajudou.
- **Atenção com teto de bytes apertado:** com 2 ou 4 processos, a maior parte das execuções encerrou como `orcamento` tendo usado menos de 5% dos bytes ([detalhe](#teto-de-bytes-apertado-e-processos-simultâneos)).

## Como reproduzir

```bash
PYTHONPATH=src:experiments python -m orquestrador.medir --saida /tmp/m51
```

O [README do experimento](../../experiments/orquestrador/README.md) lista o que ele troca no processo de medição. Nada em `src/` muda.

- **Código medido:** a matriz é do commit `b7e1af9` do PR #425, sem alteração local, com o `src/` igual ao da `main` em `a9bf856` (inclui o descarte de páginas da #406). A fase de 2 processos foi repetida no commit `f0ffc62`, [depois da correção da #424](#depois-da-correção-da-424).
- **Semente:** 51. **Amostra:** 40 candidatos, dois de cada um dos 5 perfis em cada um dos 4 nichos (e-commerce, serviços B2B, clínica e SaaS), cada um com dois domínios reservados. Perfis: CNPJ no site principal, só no segundo, CNPJ de outra empresa no principal, ausente e principal indisponível.
- **Ambiente:** 2 núcleos, 7.940 MiB, Linux 6.8, Python 3.12.3, SQLite 3.45.1. Máquina compartilhada com outras cargas, com a medição na fila de CPU. Cada número de processos rodou em uma invocação própria (`--workers 1`, `2` e `4`), com 3 repetições.
- **Carga (média de 1 minuto, mínimo e máximo nas fases medidas):** 1 processo, 1,9 a 4,5; 2 processos, 2,0 a 4,4; 4 processos, 1,2 a 3,0. A primeira tentativa com 4 processos, com carga de 5 a 7, passou do limite de 10 minutos e foi descartada.
- **Repetibilidade:** as contagens e a tabela de políticas saíram iguais em 5 invocações completas (duas com 1 processo, duas com 2 e uma com 4). Os tempos variam e aparecem como medidos.

## Contagens

Orçamento sugerido (320 ações, 400 MiB), política adaptativa. Iguais com 1, 2 e 4 processos.

| Medida | Cache frio | Cache quente |
| --- | --- | --- |
| Ações confirmadas | 64 | 64 |
| Bytes confirmados | 2.336.558 | 0 |
| Leituras novas / reaproveitadas / com falha | 56 / 0 / 8 | 0 / 56 / 8 |
| Acerto de cache (reaproveitadas por leitura) | 0% | 87,5% |
| Páginas | 124 | 124 |
| Requisições ao transporte | 196 | 16 |
| Parada: `meta_atingida` / `sem_pistas` | 32 / 8 | 32 / 8 |
| CNPJ correto / de terceiro aceito / não achado | 24 / 8 / 8 | 24 / 8 / 8 |

Os quatro nichos tiveram o mesmo resultado (6 corretos, 2 de terceiro aceitos, 2 sem CNPJ): eles diferem só no tamanho das páginas, que é escolha do experimento.

**Ganho marginal por ação:** a primeira ação de cada candidato (40) achou 8 CNPJs corretos e aceitou 8 de terceiros. A segunda (24) achou mais 16 corretos.

**Bytes por ação:** média de 36,5 KB em cache frio e zero em cache quente.

**Tokens simulados:** a investigação não chama IA e gasta zero token. O teto de tokens é exercitado à parte, direto no livro de orçamento, com 1.000 tokens estimados por reserva.

## Tempo, CPU e memória

Mediana de 3 repetições. CPU é a do processo durante a ação. A memória é o pico residente (RSS) de cada processo; a soma conta duas vezes as páginas compartilhadas.

| Espera | Processos | Cache | Parede (s) | Ações/s | Ação p50 / p95 (ms) | CPU por ação p50 / p95 (ms) | CPU total (s) | RSS por processo / soma (MiB) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 ms | 1 | frio | 4,96 | 12,9 | 25,8 / 110,0 | 13,6 / 37,5 | 1,72 | 145 / 145 |
| 0 ms | 2 | frio | 2,33 | 27,4 | 37,7 / 108,9 | 13,7 / 38,2 | 1,59 | 145 / 290 |
| 0 ms | 4 | frio | 2,79 | 22,9 | 29,2 / 231,5 | 13,6 / 61,7 | 1,91 | 145 / 579 |
| 0 ms | 1 | quente | 2,75 | 23,3 | 12,2 / 44,8 | 8,7 / 32,8 | 1,36 | 147 / 147 |
| 0 ms | 2 | quente | 1,75 | 36,6 | 19,2 / 88,5 | 8,2 / 36,8 | 1,45 | 147 / 294 |
| 0 ms | 4 | quente | 1,71 | 37,5 | 16,4 / 103,1 | 7,9 / 52,9 | 1,47 | 147 / 588 |
| 100 ms | 1 | frio | 23,56 | 2,7 | 331,4 / 468,8 | 16,0 / 53,1 | 2,10 | 153 / 153 |
| 100 ms | 2 | frio | 11,55 | 5,5 | 332,0 / 458,1 | 15,7 / 40,8 | 1,72 | 153 / 306 |
| 100 ms | 4 | frio | 6,29 | 10,2 | 332,5 / 466,4 | 16,3 / 57,4 | 1,92 | 153 / 612 |
| 100 ms | 1 | quente | 3,29 | 19,4 | 11,0 / 204,7 | 7,6 / 29,4 | 1,23 | 153 / 153 |
| 100 ms | 2 | quente | 5,31 | 12,0 | 23,0 / 388,6 | 8,6 / 31,3 | 1,41 | 153 / 306 |
| 100 ms | 4 | quente | 2,54 | 25,2 | 23,7 / 207,6 | 10,3 / 54,7 | 1,72 | 153 / 612 |

As fases em cache quente são curtas, e as poucas leituras com falha pesam muito nelas: a diferença entre números de processos ali é ruído, e não sustenta conclusão.

## Políticas

Mesma amostra e mesmo orçamento, com 1 processo. `minima` informa só o domínio principal. `adaptativa` informa os dois e para quando a meta é atingida. `completa` informa os dois e lê os dois sempre.

| Orçamento | Política | Ações | Bytes | Correto | De terceiro aceito | Conflito | Sem CNPJ |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Sugerido | mínima | 40 | 1.222.835 | 8 | 8 | 0 | 24 |
| Sugerido | adaptativa | 64 | 2.336.558 | 24 | 8 | 0 | 8 |
| Sugerido | completa | 80 | 3.029.904 | 24 | 0 | 8 | 8 |
| 40 ações | mínima | 40 | 1.222.835 | 8 | 8 | 0 | 24 |
| 40 ações | adaptativa | 40 | 1.829.228 | 16 | 4 | 0 | 20 |
| 40 ações | completa | 40 | 2.223.100 | 11 | 0 | 4 | 25 |

- **Adaptativa contra mínima:** com folga, triplica os corretos com 24 ações a mais.
- **Completa contra adaptativa:** transforma os 8 CNPJs de terceiros aceitos em conflito visível, sem achar nenhum correto a mais, com 16 ações a mais. Com 40 ações, gasta duas em cada candidato que alcança, deixa os outros sem leitura e acha menos (11 contra 16).
- A parada da adaptativa no primeiro CNPJ único pode aceitar o CNPJ de quem fez o site. A amostra foi desenhada para mostrar esse caso; a frequência dele em sites reais não foi medida.

## Tetos com execuções simultâneas

Orçamentos apertados de propósito. O teto tem duas camadas: a conferência no código e o gatilho `orcamento_reserva_cabe` no banco. A coluna "comprometido" é o maior total de confirmado mais reservado já visto.

| Cenário | Processos | Limite | Confirmado | Pico comprometido | Violações |
| --- | --- | --- | --- | --- | --- |
| Ações | 1 / 2 / 4 | 5 | 5 / 5 / 5 | 5 / 5 / 5 | 0 |
| Bytes (MiB) | 1 / 2 / 4 | 20 | 2,23 / 0,17 / 0,24 | 12,2 / 20 / 20 | 0 |
| Tokens simulados | 1 / 2 / 4 | 10.000 | 9.877 / 9.378 / 9.547 | 9.953 / 9.606 / 9.869 | 0 |
| Queda e retomada (ações) | 1 / 2 / 4 | 5 | 5 / 5 / 5 | 5 / 5 / 5 | 0 |

Na queda e retomada, um processo morre no meio de uma leitura e outros retomam depois do prazo. A leitura interrompida não é cobrada e é refeita: o número de leituras pode passar o de ações cobradas, e o teto do livro se mantém.

O CI confere o teto em [`tests/orquestracao/test_medicao_orquestrador.py`](../../tests/orquestracao/test_medicao_orquestrador.py), com o par oposto (orçamento folgado conclui tudo) e o canário (sem a reserva, o teto de ações estoura).

## Teto de bytes apertado e processos simultâneos

Cada leitura reserva o teto de bytes do site (10 MiB) antes de ler. Com 20 MiB, só duas reservas cabem. Quando nenhuma ação cabe, a execução para (`orcamento`), mesmo que a reserva de outra execução vá ser devolvida logo depois.

| Processos | Ações feitas | Execuções paradas por `orcamento` (de 40) | CNPJ correto |
| --- | --- | --- | --- |
| 1 | 64 | 0 | 24 |
| 2 | 3 a 30 | 22 a 38 | 1 a 13 |
| 4 | 3 a 13 | 31 a 38 | 1 a 6 |

São os extremos vistos em passadas separadas do mesmo commit e semente: com mais de um processo, o resultado muda muito conforme quem reserva primeiro. No orçamento sugerido (10 MiB por candidato), nenhuma execução parou por orçamento. A medição registra o comportamento e não o altera.

```python
# salve em um arquivo e rode com PYTHONPATH=src:experiments
import tempfile
from dataclasses import replace

from orquestrador.bancada import Fase, contar, preparar, rodar

if __name__ == "__main__":
    for n in (1, 2, 4):
        with tempfile.TemporaryDirectory() as pasta:
            base = Fase(pasta, 51, 2)
            fase = replace(base, workers=n, bytes=20 * 1024 * 1024)
            preparar(fase)
            rodar(fase)
            c = contar(fase)
            print(n, c["confirmado"], c["paradas"], c["vereditos"])
```

## Disputa perdida entre processos

Um processo pode escolher uma execução que outro termina ou pausa antes de ele assumir. Na matriz (`b7e1af9`), a recusa que resultava disso ([#424](https://github.com/RafaelMKn/Sift/issues/424)) foi contada como disputa perdida, e qualquer outro erro reprovava a passada.

| Cenário (ocorrências) | 1 processo | 2 processos | 4 processos |
| --- | --- | --- | --- |
| Sem espera, frio | 0 | 1 | 0 |
| Sem espera, quente | 0 | 0 | 4 |
| 100 ms, frio | 0 | 0 | 0 |
| 100 ms, quente | 0 | 1 | 3 |
| Teto de ações | 0 | 0 | 0 |
| Teto de bytes | 0 | 0 | 2 |
| Queda e retomada | 0 | 1 | 2 |

As linhas de tempo somam 3 repetições. A contagem não esconde perda nem repetição de ação: em todas as fases, cada execução terminou uma única vez, nenhuma ação concluiu duas vezes e o teto foi respeitado.

### Depois da correção da #424

Com a [#424](https://github.com/RafaelMKn/Sift/issues/424) corrigida, quem chega depois volta sem erro. A bancada deixou de filtrar essa recusa: qualquer erro reprova a passada, e a ocorrência não é mais contada. A fase de 2 processos (`--workers 2`) foi repetida no commit `f0ffc62` e terminou sem erro, sem violação de teto e com cada execução encerrada uma vez. As contagens e a tabela de políticas saíram iguais às da matriz.

| Espera | Cache | Parede (s) | Ações/s | Ação p50 / p95 (ms) | Carga (1 min) |
| --- | --- | --- | --- | --- | --- |
| 0 ms | frio | 3,17 | 20,2 | 45,5 / 137,8 | 2,9 a 3,1 |
| 0 ms | quente | 2,05 | 31,3 | 22,1 / 94,6 | 2,9 a 3,1 |
| 100 ms | frio | 14,47 | 4,4 | 383,7 / 562,5 | 3,0 a 3,9 |
| 100 ms | quente | 6,48 | 9,9 | 76,8 / 273,6 | 3,3 a 4,1 |

Os tempos ficaram piores que os da matriz. Em máquina compartilhada, esta passada não separa o efeito da carga do efeito do código.

## Antes e depois da correção da #416

Na primeira medição, processos simultâneos caíam em `BancoOcupado` ([#416](https://github.com/RafaelMKn/Sift/issues/416)). Comparação com o mesmo experimento (`experiments/` do commit `b7e1af9`), 20 candidatos e 10 repetições, trocando só o `src/` (entre os dois commits, muda apenas `execucao/investigacao.py`):

| `src/` | Processos | Fases com `BancoOcupado` | Disputas perdidas | Carga (1 min) |
| --- | --- | --- | --- | --- |
| antes (`a4cb20e`) | 2 | 9 de 10 | 0 | 2,6 a 3,0 |
| antes (`a4cb20e`) | 4 | 10 de 10 | 0 | 4,4 a 7,7 |
| depois (`6c058ad`) | 2 | 0 de 10 | 3 | 3,7 a 6,4 |
| depois (`6c058ad`) | 4 | 0 de 10 | 8 | 4,3 a 4,7 |

```bash
git archive <commit> src | tar -x -C <pasta nova>
PYTHONPATH=<pasta>/src:experiments python -m orquestrador.antes_depois --repeticoes 10
```

## Dimensionamento

- **Nesta máquina e nesta amostra, 2 processos** é a recomendação: na matriz, dobrou a vazão nos dois cenários frios, com p95 por ação parecido ao de 1 processo. Na repetição depois da #424, ficou cerca de 1,6 vez acima do 1 processo da matriz, com p95 maior; são passadas diferentes.
- **4 processos** só ganharam quando o tempo era de espera de rede (100 ms), ao custo de cerca de 300 MiB de RSS somado a mais que 2. Sem espera, não ganharam e o p95 piorou.
- **Antes de usar mais de um processo**, o orçamento de bytes precisa de folga para uma reserva de 10 MiB por execução simultânea, ou as execuções param cedo.
- O produto roda hoje uma thread de consumo por processo. Esta medição não muda isso.

## Lacunas

- **Análise que gera oportunidade** (parte C da [#326](https://github.com/RafaelMKn/Sift/issues/326)): ainda não está ligada ao app e não foi medida. O comando acima repete a medição da investigação quando ela entrar.
- **Qualificação** ([#46](https://github.com/RafaelMKn/Sift/issues/46)), contexto enviado à IA, agrupamento de afirmações, tokens reais e custo de IA por Lead: não medidos.
- **Memória total** (cgroup), espera justa no rodízio e contrapressão: não medidos.
- **Sites reais**, JavaScript, limites por domínio e rede real: fora desta medição ([#339](https://github.com/RafaelMKn/Sift/issues/339)).
