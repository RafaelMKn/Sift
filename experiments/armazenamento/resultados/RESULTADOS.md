# Resultados do spike de armazenamento (#10)

Gerado por `experiments/armazenamento/spike.py`. Tempos em milissegundos, `p50 / p95 (n=repetições)`, percentil nearest-rank. Nenhum número é estimado.

Comando: `experiments/armazenamento/spike.py --saida experiments/armazenamento/resultados`

## Ambiente e dados

- Máquina: x86_64, 2 CPUs lógicas, 7.8 GiB de RAM, sistema de arquivos `overlay`; Linux-6.8.0-147-generic-x86_64-with-glibc2.39.
- Versões: Python 3.12.3, SQLite 3.45.1, DuckDB 2.0.1 (threads=2).
- Dados sintéticos: 100.000 estabelecimentos de 67.587 empresas, semente 150; CSV de staging com 24.0 MiB; SHA-256 `c6dcf6486ef6b7391edf59a79c36d3847c23d07d85b8845b2d17ea765697397b`, idêntico em duas gerações.
- As três opções devolveram as mesmas linhas para todas as consultas e o mesmo checksum do conteúdo.
- Carga do host (load average 1/5/15 min) no início e no fim: 3.30 / 3.29 / 5.01 → 2.28 / 2.90 / 4.49. O load average inclui os processos do próprio spike (até 5 no ensaio de concorrência).
- CPU usada por outros processos durante as medições: 111.1 s em 217.2 s de parede, 25.6% da capacidade; por bloco: SQLite 39.5%, DuckDB 15.5%, Parquet 9.7%, snapshots 12.9%. É a CPU ocupada do host (`/proc/stat`, com `steal`) menos a do spike e de seus filhos.

## Catálogo e transacional

| Medida | SQLite (WAL) | DuckDB (arquivo) | Parquet por UF + DuckDB em memória |
| --- | --- | --- | --- |
| Escrita do catálogo (100.000 estabelecimentos), ms | 3 943.0 / 6 195.0 (n=5) — empresa + estabelecimento + 2 índices | 555.3 / 692.0 (n=5) — CSV → tabela | 696.1 / 779.8 (n=5) — CSV → Parquet zstd + validação + manifesto |
| Escrita transacional (+300.000 observações), ms | 6 095.5 / 7 435.6 (n=5) | não medido | não medido |
| Consulta UF + CNAE + ativas (até 200 linhas), ms | 1.1 / 1.8 (n=50) | 3.9 / 12.1 (n=50) | 5.9 / 7.4 (n=50) |
| Consulta município + CNAE (contagem), ms | 0.0 / 0.0 (n=50) | 3.3 / 13.7 (n=50) | 10.4 / 14.0 (n=50) |
| Consulta UF agrupada por CNAE, ms | 0.8 / 3.2 (n=50) | 3.3 / 24.5 (n=50) | 5.4 / 8.0 (n=50) |
| Consulta UF + CNAE + ativas sem `ANALYZE`, ms | 29.5 / 66.4 (n=50) — `ANALYZE` levou 157.6 ms | não se aplica | não se aplica |
| Reimportação da mesma entrada, ms | 3 327.3 / 3 738.6 (n=5) — upsert; linhas alteradas: 0 | 636.9 / 944.3 (n=5) — CREATE OR REPLACE; conteúdo igual | 19.5 / 22.3 (n=5) — hash da entrada; nenhum arquivo regravado |
| Disco | 43.0 MiB só catálogo; 80.5 MiB com observações | 5.0 MiB; após 5 reimportações: 9.8 MiB | 3.5 MiB em 27 arquivos (1 versão) |
| Backup, ms | 250.3 / 271.1 (n=5) — API online; `VACUUM INTO`: 351.4 / 466.1 (n=5) | 38.4 / 39.6 (n=5) — CHECKPOINT + cópia (sem escritor) | 13.3 / 14.1 (n=5) — cópia da versão imutável |
| Restore verificado (cópia + verificação), ms | 1 178.3 / 1 386.6 (n=5) — integrity_check + contagens + checksum | 324.8 / 330.4 (n=5) — contagem + checksum | 338.1 / 381.5 (n=5) — manifesto SHA-256 + contagem + checksum |
| Restore: só a cópia / só a verificação (p50), ms | 94.9 / 1 094.3 | 11.5 / 309.7 | 14.7 / 324.6 |
| Publicação inválida (CNPJ duplicado) | não medido (o CSV duplicado só foi entregue a C); o upsert da importação aceita a linha e sobrescreve o registro | não medido | recusada; `ATUAL` preservado; staging limpo: sim; rollback por ponteiro 1.32 ms |

Restore verificado: o mesmo escopo de cronômetro nas três opções, a cópia do backup para o destino mais a verificação completa (todas as linhas contadas e com checksum; integridade estrutural quando o formato oferece). O checksum é a mesma função nas três.

## Concorrência: 1 escritor e N leitores (processos separados)

Cada ensaio dura 10.0 s. Leitores repetem a consulta UF + CNAE + ativas.

| Opção | N | Leitura p50 / p95 ms | Consultas/s | Erros de leitura | Escritor |
| --- | --- | --- | --- | --- | --- |
| SQLite WAL | 1 | 1.0 / 2.3 (n=8599) | 859.9 | 0 | lotes de 100 observações: 1433 commits (143.3/s), commit p50/p95 4.7 / 20.0 (n=1433), ocupado/falhas 0 |
| SQLite WAL | 4 | 1.3 / 7.3 (n=15487) | 1548.7 | 0 | lotes de 100 observações: 601 commits (60.1/s), commit p50/p95 15.6 / 25.1 (n=601), ocupado/falhas 0 |
| DuckDB arquivo (somente leitura) | 1 | 2.1 / 3.0 (n=4481) | 448.1 | 0 | sem escritor: o arquivo trava entre processos |
| DuckDB arquivo (somente leitura) | 4 | 4.7 / 10.2 (n=7742) | 774.2 | 0 | sem escritor: o arquivo trava entre processos |
| Parquet versionado | 1 | 4.4 / 10.7 (n=1923) | 192.3 | 0 | cada publicação grava uma versão nova: 12 publicações (1.2/s), total p50/p95 827.2 / 943.2 (n=12); gravação nova 802.5 / 915.9 (n=12); troca de ponteiro 1.6 / 3.9 (n=12); falhas 0 |
| Parquet versionado | 4 | 13.8 / 43.6 (n=2100) | 210.0 | 0 | cada publicação grava uma versão nova: 4 publicações (0.4/s), total p50/p95 2 346.0 / 4 632.1 (n=4); gravação nova 2 246.8 / 4 539.8 (n=4); troca de ponteiro 7.0 / 15.4 (n=4); falhas 0 |

Parquet: 18 versões publicadas no bloco, todas novas, sem repetição e em sequência crescente (checagem interna); N=1: 12 versões distintas lidas, 0 leituras de versão incompleta, N=4: 4 versões distintas lidas, 0 leituras de versão incompleta.

DuckDB com um processo escritor aberto: leitor somente leitura em outro processo → `IOException` (IO Error: Could not set lock on file "/tmp/sift-spike-j26rtpge/trabalho/duckdb/catalogo-4.duckdb": Conflicting lock is held in /usr/bin/python3.12 (PID 298436).).

## Snapshots de páginas

10.000 documentos Markdown sintéticos, 8.360 conteúdos únicos, 32.5 MiB de texto.

| Medida | BLOB zlib no SQLite | Arquivos .md.gz por SHA-256 + referência no SQLite |
| --- | --- | --- |
| Escrita, ms | 821.9 / 843.9 (n=5) | 2 174.6 / 2 225.6 (n=5) |
| Reimportação (0 conteúdos novos), ms | 674.2 / 703.4 (n=5) | 277.9 / 306.8 (n=5) |
| Disco | 9.9 MiB | 8.4 MiB em 8360 arquivos |
| Backup, ms | 37.1 / 44.1 (n=5) | 1 426.4 / 1 488.2 (n=5) |
| Restore verificado (cópia + verificação), ms | 165.3 / 174.7 (n=5) | 2 451.1 / 2 768.8 (n=5) |
| Restore: só a cópia / só a verificação (p50), ms | 10.2 / 155.3 | 1 431.5 / 1 012.7 |

Verificação do restore de snapshots: contagem e conjunto de SHA-256 iguais aos do original, rehash de cada conteúdo, referências com a mesma contagem e checksum, nenhuma referência sem conteúdo e, nos arquivos, cada referência apontando para o conteúdo do próprio SHA-256.

Duração total do spike: 230.8 s.
