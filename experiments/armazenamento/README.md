# Spike de armazenamento (#10)

Mede, com dados sintéticos, as opções de armazenamento do Beta para alimentar a [ADR 0011](../../docs/adr/0011-armazenamento-beta.md) (status `Aceita`). A pasta não decide nada nem é código de produto.

- **A — SQLite (WAL)** para o transacional: `empresa`, `estabelecimento`, `observacao_campo` e `execucao`, com `workspace_id` em toda chave.
- **B — DuckDB (arquivo)** para o catálogo RFB/OSM.
- **C — Parquet particionado por UF**, publicado em versões imutáveis (`versoes/<sequência>-<sha16 da entrada>/` + ponteiro `ATUAL` trocado com `os.replace`) e consultado por DuckDB em memória. Cada publicação recebe uma sequência nova e crescente sob trava de arquivo (`fcntl.flock`); nenhuma versão é reaproveitada. Republicar a entrada da versão vigente é no-op.
- **Snapshots de páginas:** BLOB zlib no SQLite comparado com arquivos `.md.gz` endereçados por SHA-256, com a referência no SQLite.

## Política de `experiments/` (EF.10)

- Fica fora da cobertura (`.coveragerc` mede só `src/raio_x`) e fora da coleta do pytest (`testpaths = ["tests"]`).
- Fica **dentro** do gate de segurança: o Semgrep varre `experiments/` e o gitleaks varre o histórico inteiro. O Ruff da raiz também lint e formata estes arquivos.
- O DuckDB é dependência só do spike, em [`requirements.txt`](requirements.txt) com versão e hashes fixos. Não entra no `pyproject.toml` nem no `uv.lock`, e nada em `src/` importa esta pasta.
- Os dados são sintéticos e determinísticos ([`dados.py`](dados.py)): os CNPJs têm dígitos verificadores propositalmente inválidos, os nomes e endereços vêm de listas fixas e os domínios ficam sob `example.test`. Não há dado pessoal nem de cliente.

## Como rodar

Na raiz do repositório, com `uv` e Python 3.12:

```bash
uv run --no-project --python 3.12 \
  --with-requirements experiments/armazenamento/requirements.txt \
  python experiments/armazenamento/spike.py > relatorio.md
```

O relatório sai no stdout, sempre em UTF-8, qualquer que seja o locale do terminal: Markdown por padrão e JSON com `--json`. Para guardar, redirecione a saída (`> relatorio.md`, ou `--json > resultados.json`). A CLI não grava arquivos de relatório.

O padrão usa 100 mil estabelecimentos, semente 150, 5 repetições de escrita, reimportação e backup, 50 execuções de cada consulta, ensaios de concorrência com N = 1 e 4 leitores (10 s cada) e 10 mil snapshots. Veja `--help`.

A pasta de trabalho é sempre uma pasta temporária, criada por esta execução (`tempfile.mkdtemp`, prefixo `sift-spike-`). No fim ela é removida uma vez, em melhor esforço. Se ainda existir depois disso, o spike emite um único aviso no stderr (`AVISO: não foi possível remover <pasta>; remova à mão.`). Com `--manter` ela não é removida e o aviso traz o caminho. A limpeza e a escrita dos avisos nunca mudam o código de saída nem geram traceback. O aviso é emitido em melhor esforço: se o próprio stderr não aceitar escrita, o código de saída é o que o Python devolver ao encerrar (por exemplo, 120).

Códigos de saída:

- `0`: sucesso, com o relatório inteiro no stdout.
- `1`: um invariante falhou (geração não determinística, respostas diferentes entre as três opções, reimportação que altera dado, restore incompleto ou divergente, publicação inválida que troca o catálogo vigente, versão Parquet repetida ou fora de sequência, ou leitor que encontra versão sem manifesto), houve erro de medição ou não foi possível escrever (ou codificar) o relatório no stdout. A causa vai para o stderr (`FALHA: ...`), sem traceback. Nas falhas de invariante e de medição nada é impresso no stdout.
- `2`: argumento inválido ou desconhecido, recusado pelo argparse antes de qualquer medição. As opções `--saida` e `--dir`, de versões anteriores, não existem mais.

## Como medimos o restore

O restore verificado tem o mesmo escopo de cronômetro em todas as opções: a cópia do backup para o destino mais a verificação completa, relatadas também em separado. A verificação conta todas as linhas e calcula o checksum de todas elas com a mesma função (`medir.hash_linhas`). Quando o formato oferece, inclui a integridade estrutural (`PRAGMA integrity_check` no SQLite e manifesto SHA-256 no Parquet). Nos snapshots, o restore só passa com a mesma contagem e o mesmo conjunto de SHA-256 do original, rehash de cada conteúdo, as mesmas referências (contagem e checksum), nenhuma referência sem conteúdo e, nos arquivos, cada referência apontando para o conteúdo do próprio SHA-256.

## Carga do host

O relatório registra o load average entre os blocos e a CPU usada por outros processos durante cada bloco: a CPU ocupada do host em `/proc/stat` (com `steal`) menos a do spike e de seus filhos. A meta é no máximo 10% da capacidade de CPU tomada por outros processos em cada bloco. Uma execução acima disso pode orientar a comparação entre as opções, mas não os valores absolutos nem limites de latência: quem a usa (por exemplo, uma ADR) deve declarar a carga observada e recomendar repetir a medição numa máquina ociosa. Para uso como base de limites, descarte a execução.

## Testes

Os testes usam `unittest` da biblioteca padrão e ficam fora do pytest do produto (EF.10):

```bash
uv run -q --no-project --python 3.12 \
  --with-requirements experiments/armazenamento/requirements.txt \
  python -m unittest discover -s experiments/armazenamento -p 'teste_*.py' -v
```

Os testes de CLI rodam o `spike.py` real em subprocesso, com `TMPDIR` próprio para enxergar a pasta de trabalho, e conferem mensagem, código de saída e stdout. Eles cobrem: o relatório em Markdown e em JSON válido no stdout, inclusive em UTF-8 com `PYTHONIOENCODING=ascii` e com falha de codificação (exit 1 com `FALHA:`, sem traceback); a pasta temporária removida no sucesso, na falha de invariante e no erro de medição; `--manter` (preserva a pasta e avisa o caminho); um `rmtree` que não remove ou que levanta `OSError` (um único aviso, código de saída inalterado, sem traceback); stderr que não aceita escrita (o código de saída não muda e nada levanta) e stdout cheio (`/dev/full`, que sai com 1 sem traceback); falha ao criar a pasta de trabalho; e a recusa com código 2 de `--saida`, `--dir` e de valores inválidos. As falhas de sistema são injetadas por um envoltório que roda a mesma CLI e troca só a operação alvo. Os demais testes cobrem a falha do restore de snapshots com item ausente ou referência trocada, a ausência de versões Parquet repetidas em dois ensaios concorrentes seguidos e a recusa do leitor a versão sem manifesto, incompleta ou com manifesto alterado.

O leitor Parquet dos ensaios de concorrência só lê os arquivos listados no manifesto da versão apontada por `ATUAL`: sem manifesto válido ou com arquivo faltando, ele resolve o ponteiro de novo e, esgotadas 5 tentativas, a consulta falha. A lista lida é a que passou pela validação completa (conjunto e SHA-256 dos arquivos), refeita quando o ponteiro ou o manifesto muda; esse custo entra na latência medida.

## Resultados

A execução registrada está em [`resultados/RESULTADOS.md`](resultados/RESULTADOS.md) e, completa, em [`resultados/resultados.json`](resultados/resultados.json). Ela foi gravada por uma versão anterior da CLI, que escrevia os dois arquivos com `--saida`; o `Comando:` registrado nela cita essa opção, que não existe mais. Os arquivos não foram regenerados. Os números dependem da máquina: compare as opções entre si, na mesma execução, e não com valores absolutos de outro ambiente.

## Limitações conhecidas

- O spike não é código de produção.
- A trava da publicação Parquet vale só no mesmo host, não em disco de rede.
- Uma execução morta à força deixa a pasta temporária `sift-spike-*` no diretório temporário; remova à mão.
- O leitor Parquet não recalcula o SHA-256 a cada consulta: supõe que os arquivos de uma versão publicada não mudam de conteúdo enquanto o manifesto for o mesmo.

- Volume único (100 mil). Não medimos o recorte real da RFB (dezenas de milhões de linhas) nem o extrato OSM.
- Máquina compartilhada de 2 CPUs: os ensaios de concorrência disputam CPU entre processos, e a latência de cauda (p95) é sensível a isso.
- O backup do DuckDB medido é offline (CHECKPOINT, fechar e copiar). `EXPORT DATABASE` e `COPY FROM DATABASE` não foram medidos.
- Não há medição de energia, de memória de pico nem de durabilidade sob queda de energia.
- A trava entre publicadores Parquet é `fcntl.flock` num arquivo local. Não há retenção: as versões se acumulam.
