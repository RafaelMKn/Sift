"""Medição manual da #395. Apenas SQLite temporário com metadados sintéticos."""

import os
import sqlite3
from pathlib import Path
from platform import python_version
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_leituras import _ULTIMA, LeiturasSqlite
from raio_x.site.manifesto import FONTE_SITES, MANIFESTO


def medir(arm: ArmazenamentoSqlite) -> None:
    # Dez mil investigações, cada uma com cinco páginas. Cem delas no mesmo site.
    arm.tx.executescript("""
        BEGIN;
        CREATE TEMP TABLE amostra AS WITH RECURSIVE serie(n) AS (
            VALUES(1) UNION ALL SELECT n+1 FROM serie WHERE n<10000
        ) SELECT n, 'site' || (n%100) || '.test' AS dominio,
                 datetime('2026-01-01', '+' || n || ' seconds') AS data FROM serie;
        INSERT INTO resource_identity
            SELECT 'ws','dominio',dominio,min(data) FROM amostra GROUP BY dominio;
        INSERT INTO investigation_run
            (workspace_id,investigation_run_id,estado,tipo_origem,criada_em,terminada_em)
            SELECT 'ws',n,'concluida','avulsa',data,data FROM amostra;
        INSERT INTO work_item
            (workspace_id,work_item_id,investigation_run_id,acao,recurso,escopo,estado,
             tentativas,limite_tentativas,criado_em,atualizado_em,checkpoint)
            SELECT 'ws',n,n,'ler_site','dominio:' || dominio,'completo','concluido',
                   1,1,data,data,json_object('passo',1,'leitura_site',
                      json_object('tentativa',1,'snapshot_ids',
                        json_array(n||'-1',n||'-2',n||'-3',n||'-4',n||'-5')))
            FROM amostra;
    """)
    arm.tx.execute(
        """
        INSERT INTO source_occurrence
        SELECT 'ws', n || '-' || column1, 'dominio', dominio, ?,
               'https://' || dominio || '/' || column1, n, ?, data
        FROM amostra CROSS JOIN (VALUES(1),(2),(3),(4),(5))
    """,
        (FONTE_SITES, MANIFESTO.politica),
    )
    arm.tx.execute("""
        INSERT INTO snapshot
        SELECT workspace_id, occurrence_id, occurrence_id, lower(hex(zeroblob(32))),
               1, criado_em, criado_em FROM source_occurrence
    """)
    arm.tx.commit()
    assert arm.tx.execute("SELECT count(*) FROM source_occurrence").fetchone() == (
        50000,
    )
    leitor = LeiturasSqlite(arm)
    print(
        f"Python {python_version()}, SQLite {sqlite3.sqlite_version}, CPUs: {os.cpu_count()}"
    )
    if hasattr(os, "getloadavg"):
        print(
            "Carga antes das consultas (1, 5, 15 min):",
            *(f"{v:.2f}" for v in os.getloadavg()),
        )
    tempos = []
    cpu = []
    for n in range(20):
        inicio_cpu = process_time_ns()
        inicio = perf_counter_ns()
        paginas = leitor.ultima(
            "ws", f"site{n}.test", fonte=FONTE_SITES, politica=MANIFESTO.politica
        )
        tempos.append((perf_counter_ns() - inicio) / 1e6)
        cpu.append((process_time_ns() - inicio_cpu) / 1e6)
        ultima = 9900 + n if n else 10000
        assert [p["snapshot_id"] for p in paginas] == [
            f"{ultima}-{i}" for i in range(1, 6)
        ]
    for linha in arm.tx.execute(
        "EXPLAIN QUERY PLAN " + _ULTIMA,
        dict(
            ws="ws",
            dominio="site0.test",
            fonte=FONTE_SITES,
            politica=MANIFESTO.politica,
        ),
    ):
        print(linha[3])
    print("50000 ocorrências, 20/20 consultas com cinco páginas na ordem esperada")
    for medida, valores in (("Decorrido", tempos), ("CPU do processo", cpu)):
        print(f"{medida} (ms):", " ".join(f"{v:.3f}" for v in valores))
        print(f"Mediana {median(valores):.3f} ms, máximo {max(valores):.3f} ms")
    acima = sum(t > 50 for t in tempos)
    print(f"{acima}/20 acima de 50 ms de tempo decorrido")
    if acima:
        raise SystemExit(1)


if __name__ == "__main__":
    with TemporaryDirectory() as pasta, ArmazenamentoSqlite.abrir(Path(pasta)) as banco:
        medir(banco)
