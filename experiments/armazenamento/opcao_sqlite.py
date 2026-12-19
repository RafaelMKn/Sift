"""Opção A: SQLite (WAL) para o transacional.

Modelo mínimo: empresa (raiz do CNPJ), estabelecimento (CNPJ completo),
observacao_campo (append-only, com origem, política, versão e data) e
execucao. Toda tabela leva `workspace_id` e toda chave começa por ele
(ADR 0008).
"""

from __future__ import annotations

import shutil
import sqlite3
import time
from dataclasses import astuple
from pathlib import Path
from typing import Any

from dados import WORKSPACE, Estabelecimento, linhas, observacoes
from medir import cronometrar, exigir, hash_linhas, restaurar_verificado, tamanho

ESQUEMA = """
CREATE TABLE empresa (
    workspace_id TEXT NOT NULL,
    cnpj_raiz TEXT NOT NULL,
    razao_social TEXT NOT NULL,
    PRIMARY KEY (workspace_id, cnpj_raiz)
) WITHOUT ROWID;
CREATE TABLE estabelecimento (
    workspace_id TEXT NOT NULL,
    cnpj TEXT NOT NULL,
    cnpj_raiz TEXT NOT NULL,
    razao_social TEXT NOT NULL,
    nome_fantasia TEXT NOT NULL,
    cnae_principal TEXT NOT NULL,
    uf TEXT NOT NULL,
    municipio_codigo TEXT NOT NULL,
    municipio_nome TEXT NOT NULL,
    bairro TEXT NOT NULL,
    logradouro TEXT NOT NULL,
    numero TEXT NOT NULL,
    cep TEXT NOT NULL,
    situacao TEXT NOT NULL,
    data_inicio TEXT NOT NULL,
    dominio TEXT NOT NULL,
    fonte TEXT NOT NULL,
    versao_fonte TEXT NOT NULL,
    PRIMARY KEY (workspace_id, cnpj),
    FOREIGN KEY (workspace_id, cnpj_raiz) REFERENCES empresa (workspace_id, cnpj_raiz)
) WITHOUT ROWID;
CREATE INDEX ix_estab_uf_cnae ON estabelecimento (workspace_id, uf, cnae_principal, situacao);
CREATE INDEX ix_estab_municipio ON estabelecimento (workspace_id, municipio_codigo, cnae_principal);
CREATE TABLE observacao_campo (
    workspace_id TEXT NOT NULL,
    cnpj TEXT NOT NULL,
    campo TEXT NOT NULL,
    origem TEXT NOT NULL,
    observado_em TEXT NOT NULL,
    valor TEXT NOT NULL,
    politica TEXT NOT NULL,
    versao TEXT NOT NULL,
    PRIMARY KEY (workspace_id, cnpj, campo, origem, observado_em)
) WITHOUT ROWID;
CREATE TABLE execucao (
    workspace_id TEXT NOT NULL,
    execucao_id TEXT NOT NULL,
    iniciada_em TEXT NOT NULL,
    versao TEXT NOT NULL,
    PRIMARY KEY (workspace_id, execucao_id)
) WITHOUT ROWID;
"""

INSERIR_EMPRESA = (
    "INSERT INTO empresa (workspace_id, cnpj_raiz, razao_social) VALUES (?, ?, ?) "
    "ON CONFLICT (workspace_id, cnpj_raiz) DO UPDATE SET razao_social = excluded.razao_social "
    "WHERE empresa.razao_social IS NOT excluded.razao_social"
)
INSERIR_ESTAB = (
    "INSERT INTO estabelecimento (workspace_id, cnpj, cnpj_raiz, razao_social, nome_fantasia, "
    "cnae_principal, uf, municipio_codigo, municipio_nome, bairro, logradouro, numero, cep, "
    "situacao, data_inicio, dominio, fonte, versao_fonte) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
    "ON CONFLICT (workspace_id, cnpj) DO UPDATE SET "
    "nome_fantasia = excluded.nome_fantasia, cnae_principal = excluded.cnae_principal, "
    "uf = excluded.uf, municipio_codigo = excluded.municipio_codigo, "
    "situacao = excluded.situacao, dominio = excluded.dominio, "
    "versao_fonte = excluded.versao_fonte "
    "WHERE (estabelecimento.nome_fantasia, estabelecimento.cnae_principal, estabelecimento.uf, "
    "estabelecimento.municipio_codigo, estabelecimento.situacao, estabelecimento.dominio, "
    "estabelecimento.versao_fonte) IS NOT (excluded.nome_fantasia, excluded.cnae_principal, "
    "excluded.uf, excluded.municipio_codigo, excluded.situacao, excluded.dominio, "
    "excluded.versao_fonte)"
)
INSERIR_OBS = (
    "INSERT INTO observacao_campo (workspace_id, cnpj, campo, valor, origem, politica, versao, "
    "observado_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING"
)

CONSULTAS = {
    "uf_cnae_ativas": (
        "SELECT cnpj, nome_fantasia, municipio_nome FROM estabelecimento "
        "WHERE workspace_id = ? AND uf = ? AND cnae_principal = ? AND situacao = 'ATIVA' "
        "ORDER BY cnpj LIMIT 200"
    ),
    "municipio_cnae": (
        "SELECT count(*) FROM estabelecimento "
        "WHERE workspace_id = ? AND municipio_codigo = ? AND cnae_principal = ?"
    ),
    "uf_agrupado_cnae": (
        "SELECT cnae_principal, count(*) FROM estabelecimento "
        "WHERE workspace_id = ? AND uf = ? GROUP BY cnae_principal ORDER BY 2 DESC, 1"
    ),
}
CHECKSUM = (
    "SELECT cnpj, nome_fantasia, cnae_principal, uf, situacao, dominio FROM estabelecimento "
    "WHERE workspace_id = ? ORDER BY cnpj"
)
OBSERVADO_EM = "2026-12-01T00:00:00Z"


def conectar(caminho: Path, somente_leitura: bool = False) -> sqlite3.Connection:
    if somente_leitura:
        con = sqlite3.connect(f"file:{caminho}?mode=ro", uri=True, timeout=5)
    else:
        con = sqlite3.connect(caminho, timeout=5, isolation_level=None)
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("PRAGMA synchronous = NORMAL")
        con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 5000")
    return con


def criar(caminho: Path) -> None:
    con = conectar(caminho)
    con.executescript(ESQUEMA)
    con.close()


def importar(
    caminho: Path, registros: list[Estabelecimento], com_observacoes: bool = True
) -> int:
    """Importa empresas, estabelecimentos e (opcionalmente) observações numa transação.

    Devolve o número de linhas efetivamente alteradas (0 numa reimportação).
    """
    con = conectar(caminho)
    antes = con.total_changes
    empresas = {(r.workspace_id, r.cnpj_raiz, r.razao_social) for r in registros}
    obs = (
        [astuple(o) for r in registros for o in observacoes(r, OBSERVADO_EM)]
        if com_observacoes
        else []
    )
    con.execute("BEGIN IMMEDIATE")
    con.executemany(INSERIR_EMPRESA, sorted(empresas))
    con.executemany(INSERIR_ESTAB, linhas(registros))
    con.executemany(INSERIR_OBS, obs)
    con.execute("COMMIT")
    alteradas = con.total_changes - antes
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()
    return alteradas


def analisar(caminho: Path) -> None:
    """Atualiza as estatísticas do planejador (sem elas, o SQLite ignora o índice)."""
    con = conectar(caminho)
    con.execute("ANALYZE")
    con.close()


def contagens(caminho: Path) -> dict[str, int]:
    con = conectar(caminho, somente_leitura=True)
    resultado = {
        "empresa": con.execute("SELECT count(*) FROM empresa").fetchone()[0],
        "estabelecimento": con.execute(
            "SELECT count(*) FROM estabelecimento"
        ).fetchone()[0],
        "observacao_campo": con.execute(
            "SELECT count(*) FROM observacao_campo"
        ).fetchone()[0],
    }
    con.close()
    return resultado


def checksum(caminho: Path) -> str:
    con = conectar(caminho, somente_leitura=True)
    resultado = hash_linhas(con.execute(CHECKSUM, (WORKSPACE,)))
    con.close()
    return resultado


def executar_consulta(
    con: sqlite3.Connection, nome: str, params: tuple[str, ...]
) -> int:
    return len(con.execute(CONSULTAS[nome], (WORKSPACE, *params)).fetchall())


def backup_online(origem: Path, destino: Path) -> None:
    """API de backup online do SQLite (consistente com leitores e escritor ativos)."""
    fonte = conectar(origem, somente_leitura=True)
    alvo = sqlite3.connect(destino)
    fonte.backup(alvo)
    alvo.close()
    fonte.close()


def conferencia(caminho: Path) -> tuple[str, dict[str, int], str]:
    """integrity_check, contagens das três tabelas e checksum de todas as linhas."""
    con = sqlite3.connect(caminho)
    estado = str(con.execute("PRAGMA integrity_check").fetchone()[0])
    con.close()
    return estado, contagens(caminho), checksum(caminho)


def medir_escrita(
    dir_base: Path,
    registros: list[Estabelecimento],
    repeticoes: int,
    com_observacoes: bool = True,
) -> dict:
    tempos: list[float] = []
    for rodada in range(repeticoes):
        caminho = dir_base / f"escrita-{int(com_observacoes)}-{rodada}.sqlite"
        criar(caminho)
        ms, _ = cronometrar(lambda c=caminho: importar(c, registros, com_observacoes))
        tempos.append(ms)
        if rodada < repeticoes - 1:
            caminho.unlink()
    return {"tempos_ms": tempos, "banco": caminho}


def medir_reimportacao(
    caminho: Path, registros: list[Estabelecimento], repeticoes: int
) -> dict:
    antes = (contagens(caminho), checksum(caminho))
    tempos: list[float] = []
    alteradas: list[int] = []
    for _ in range(repeticoes):
        ms, n = cronometrar(lambda: importar(caminho, registros))
        tempos.append(ms)
        alteradas.append(n)
    depois = (contagens(caminho), checksum(caminho))
    exigir(antes == depois, "SQLite: reimportação alterou contagens ou conteúdo")
    exigir(set(alteradas) == {0}, f"SQLite: reimportação alterou linhas: {alteradas}")
    return {"tempos_ms": tempos, "linhas_alteradas": alteradas, "contagens": depois[0]}


def medir_backup_restore(caminho: Path, dir_base: Path, repeticoes: int) -> dict:
    """Restore verificado = cópia do backup + integrity_check + contagens + checksum."""
    referencia = ("ok", contagens(caminho), checksum(caminho))
    backup_ms: list[float] = []
    vacuum_ms: list[float] = []
    copia_ms: list[float] = []
    verificacao_ms: list[float] = []
    for rodada in range(repeticoes):
        destino = dir_base / f"backup-{rodada}.sqlite"
        backup_ms.append(cronometrar(lambda d=destino: backup_online(caminho, d))[0])
        compacto = dir_base / f"vacuum-{rodada}.sqlite"
        con = conectar(caminho, somente_leitura=True)
        vacuum_ms.append(
            cronometrar(
                lambda c=con, d=compacto: c.execute("VACUUM INTO ?", (str(d),))
            )[0]
        )
        con.close()
        restaurado = dir_base / f"restaurado-{rodada}.sqlite"
        ms_copia, ms_verif, obtido = restaurar_verificado(
            lambda b=destino, r=restaurado: shutil.copyfile(b, r),
            lambda r=restaurado: conferencia(r),
        )
        copia_ms.append(ms_copia)
        verificacao_ms.append(ms_verif)
        exigir(obtido == referencia, f"SQLite: restore difere: {obtido[:2]}")
        tamanho_backup = tamanho(destino)
        for arquivo in (destino, compacto, restaurado):
            arquivo.unlink()
    return {
        "backup_online_ms": backup_ms,
        "vacuum_into_ms": vacuum_ms,
        "restore_verificado_ms": [
            a + b for a, b in zip(copia_ms, verificacao_ms, strict=True)
        ],
        "restore_copia_ms": copia_ms,
        "restore_verificacao_ms": verificacao_ms,
        "tamanho_backup_bytes": tamanho_backup,
    }


# ---- Concorrência: 1 escritor, N leitores em processos separados ----


def escritor(caminho: str, inicio: Any, duracao: float, fila: Any) -> None:
    con = conectar(Path(caminho))
    cnpjs = [c for (c,) in con.execute("SELECT cnpj FROM estabelecimento LIMIT 5000")]
    inicio.wait()
    fim = time.monotonic() + duracao
    commits = linhas_escritas = ocupado = 0
    lotes: list[float] = []
    while time.monotonic() < fim:
        carimbo = f"2026-12-02T00:00:{commits:09d}Z"
        lote = [
            (WORKSPACE, cnpj, "site", "", "coleta-sintetica", "coletado", "v1", carimbo)
            for cnpj in cnpjs[(commits * 100) % 4900 : (commits * 100) % 4900 + 100]
        ]
        try:
            t0 = time.perf_counter()
            con.execute("BEGIN IMMEDIATE")
            con.executemany(INSERIR_OBS, lote)
            con.execute("COMMIT")
            lotes.append((time.perf_counter() - t0) * 1000)
            commits += 1
            linhas_escritas += len(lote)
        except sqlite3.OperationalError:
            ocupado += 1
    con.close()
    fila.put(
        (
            "escritor",
            {
                "commits": commits,
                "linhas": linhas_escritas,
                "ocupado": ocupado,
                "lote_ms": lotes,
            },
        )
    )


def leitor(
    caminho: str, params: list[tuple[str, str]], inicio: Any, duracao: float, fila: Any
) -> None:
    con = conectar(Path(caminho), somente_leitura=True)
    inicio.wait()
    fim = time.monotonic() + duracao
    tempos: list[float] = []
    erros = 0
    i = 0
    while time.monotonic() < fim:
        try:
            atual = params[i % len(params)]
            ms, _ = cronometrar(
                lambda p=atual: executar_consulta(con, "uf_cnae_ativas", p)
            )
            tempos.append(ms)
        except sqlite3.OperationalError:
            erros += 1
        i += 1
    con.close()
    fila.put(
        ("leitor", {"consultas": len(tempos), "erros": erros, "tempos_ms": tempos})
    )


def copiar_banco(origem: Path, destino: Path) -> None:
    con = conectar(origem)
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()
    shutil.copyfile(origem, destino)
