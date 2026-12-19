"""Opções B e C para o catálogo RFB/OSM.

B: arquivo DuckDB com a tabela `estabelecimento`.
C: Parquet particionado por UF, publicado em versões imutáveis
   (`versoes/<sequência>-<sha16 da entrada>/`) com um ponteiro `ATUAL` trocado
   atomicamente; as consultas usam DuckDB em memória sobre os arquivos.
   Cada publicação recebe uma sequência nova e monotônica, sob trava de arquivo
   (`fcntl.flock`), e nenhuma versão é reaproveitada ou alterada depois de
   publicada.
"""

from __future__ import annotations

import contextlib
import fcntl
import itertools
import json
import os
import shutil
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

import duckdb
from dados import WORKSPACE
from medir import (
    cronometrar,
    exigir,
    hash_linhas,
    manifesto,
    restaurar_verificado,
    sha256_arquivo,
    tamanho,
    trocar_atomico,
)

CARREGAR = (
    "CREATE OR REPLACE TABLE estabelecimento AS "
    "SELECT * FROM read_csv(?, header = true, all_varchar = true)"
)
CHECKSUM_TABELA = (
    "SELECT cnpj, nome_fantasia, cnae_principal, uf, situacao, dominio FROM estabelecimento "
    "WHERE workspace_id = ? ORDER BY cnpj"
)
CHECKSUM_PARQUET = (
    "SELECT cnpj, nome_fantasia, cnae_principal, uf, situacao, dominio "
    "FROM read_parquet(?, hive_partitioning = true) WHERE workspace_id = ? ORDER BY cnpj"
)
CONSULTAS_TABELA = {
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
# Mesmas consultas sobre Parquet; o 1º parâmetro é o glob da versão publicada.
CONSULTAS_PARQUET = {
    "uf_cnae_ativas": (
        "SELECT cnpj, nome_fantasia, municipio_nome "
        "FROM read_parquet(?, hive_partitioning = true) "
        "WHERE workspace_id = ? AND uf = ? AND cnae_principal = ? AND situacao = 'ATIVA' "
        "ORDER BY cnpj LIMIT 200"
    ),
    "municipio_cnae": (
        "SELECT count(*) FROM read_parquet(?, hive_partitioning = true) "
        "WHERE workspace_id = ? AND municipio_codigo = ? AND cnae_principal = ?"
    ),
    "uf_agrupado_cnae": (
        "SELECT cnae_principal, count(*) FROM read_parquet(?, hive_partitioning = true) "
        "WHERE workspace_id = ? AND uf = ? GROUP BY cnae_principal ORDER BY 2 DESC, 1"
    ),
}
CONTAR_TABELA = "SELECT count(*) FROM estabelecimento WHERE workspace_id = ?"
CONTAR_CSV = "SELECT count(*), count(DISTINCT cnpj) FROM read_csv(?, header = true, all_varchar = true)"
CONTAR_PARQUET = "SELECT count(*), count(DISTINCT cnpj) FROM read_parquet(?, hive_partitioning = true)"
TENTATIVAS_LEITURA = 5


class PublicacaoRecusada(RuntimeError):
    """A versão em staging não passou na validação; `ATUAL` não muda."""


class VersaoIncompleta(RuntimeError):
    """O leitor não encontrou uma versão completa para ler."""


class Validada(NamedTuple):
    """Versão conferida: nome, manifesto (com os hashes) e arquivos a ler."""

    versao: str
    manifesto: dict[str, Any]
    arquivos: tuple[str, ...]


# ---- B: arquivo DuckDB ----


def carregar(csv: Path, banco: Path) -> None:
    con = duckdb.connect(str(banco))
    con.execute(CARREGAR, [str(csv)])
    con.execute("CHECKPOINT")
    con.close()


def checksum_tabela(banco: Path) -> str:
    con = duckdb.connect(str(banco), read_only=True)
    resultado = hash_linhas(con.execute(CHECKSUM_TABELA, [WORKSPACE]).fetchall())
    con.close()
    return resultado


def medir_escrita_duckdb(csv: Path, dir_base: Path, repeticoes: int) -> dict[str, Any]:
    tempos: list[float] = []
    for rodada in range(repeticoes):
        banco = dir_base / f"catalogo-{rodada}.duckdb"
        tempos.append(cronometrar(lambda b=banco: carregar(csv, b))[0])
        if rodada < repeticoes - 1:
            banco.unlink()
    return {"tempos_ms": tempos, "banco": banco}


def medir_reimportacao_duckdb(
    csv: Path, banco: Path, repeticoes: int
) -> dict[str, Any]:
    """Reimportação por substituição integral da tabela (CREATE OR REPLACE)."""
    antes = checksum_tabela(banco)
    tamanho_antes = tamanho(banco)
    tempos = [cronometrar(lambda: carregar(csv, banco))[0] for _ in range(repeticoes)]
    exigir(checksum_tabela(banco) == antes, "DuckDB: reimportação mudou o conteúdo")
    return {
        "tempos_ms": tempos,
        "tamanho_antes_bytes": tamanho_antes,
        "tamanho_depois_bytes": tamanho(banco),
    }


def conferencia_tabela(banco: Path) -> tuple[int, str]:
    """Contagem e checksum de todas as linhas do workspace."""
    con = duckdb.connect(str(banco), read_only=True)
    linhas = con.execute(CONTAR_TABELA, [WORKSPACE]).fetchone()[0]
    soma = hash_linhas(con.execute(CHECKSUM_TABELA, [WORKSPACE]).fetchall())
    con.close()
    return int(linhas), soma


def medir_backup_restore_duckdb(
    banco: Path, dir_base: Path, repeticoes: int
) -> dict[str, Any]:
    """Backup offline: CHECKPOINT, fechar e copiar o arquivo único.

    Restore verificado = cópia do arquivo + contagem e checksum de todas as linhas.
    """
    referencia = conferencia_tabela(banco)
    backup_ms: list[float] = []
    copia_ms: list[float] = []
    verificacao_ms: list[float] = []
    for rodada in range(repeticoes):
        copia = dir_base / f"backup-{rodada}.duckdb"
        backup_ms.append(cronometrar(lambda c=copia: _backup_duckdb(banco, c))[0])
        restaurado = dir_base / f"restaurado-{rodada}.duckdb"
        ms_copia, ms_verif, obtido = restaurar_verificado(
            lambda c=copia, r=restaurado: shutil.copyfile(c, r),
            lambda r=restaurado: conferencia_tabela(r),
        )
        copia_ms.append(ms_copia)
        verificacao_ms.append(ms_verif)
        exigir(obtido == referencia, "DuckDB: restore difere do original")
        tamanho_backup = tamanho(copia)
        copia.unlink()
        restaurado.unlink()
    return {
        "backup_ms": backup_ms,
        "restore_verificado_ms": [
            a + b for a, b in zip(copia_ms, verificacao_ms, strict=True)
        ],
        "restore_copia_ms": copia_ms,
        "restore_verificacao_ms": verificacao_ms,
        "tamanho_backup_bytes": tamanho_backup,
    }


def _backup_duckdb(banco: Path, copia: Path) -> None:
    con = duckdb.connect(str(banco))
    con.execute("CHECKPOINT")
    con.close()
    shutil.copyfile(banco, copia)


# ---- C: Parquet versionado ----


def glob_versao(raiz: Path, versao: str) -> str:
    return str(raiz / "versoes" / versao / "**" / "*.parquet")


def versao_atual(raiz: Path) -> str | None:
    ponteiro = raiz / "ATUAL"
    return ponteiro.read_text(encoding="utf-8").strip() if ponteiro.exists() else None


@contextlib.contextmanager
def _trava(raiz: Path) -> Iterator[None]:
    """Serializa publicadores e rollbacks da mesma raiz (trava de arquivo)."""
    raiz.mkdir(parents=True, exist_ok=True)
    with (raiz / ".publicacao.lock").open("a") as arquivo:
        fcntl.flock(arquivo, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(arquivo, fcntl.LOCK_UN)


def _sequencia(versao: str) -> int:
    return int(versao.split("-", 1)[0])


def versoes(raiz: Path) -> list[str]:
    """Versões publicadas, em ordem de sequência."""
    pasta = raiz / "versoes"
    if not pasta.is_dir():
        return []
    return sorted((p.name for p in pasta.iterdir()), key=_sequencia)


def exigir_versoes_unicas(publicadas: list[str]) -> None:
    """Falha se alguma versão se repete ou se a sequência não cresce sempre."""
    exigir(
        len(set(publicadas)) == len(publicadas),
        f"Parquet: versão repetida entre as publicadas: {publicadas}",
    )
    sequencias = [_sequencia(v) for v in publicadas]
    exigir(
        all(a < b for a, b in itertools.pairwise(sequencias)),
        f"Parquet: sequência de versões não é monotônica: {sequencias}",
    )


def manifesto_da_versao(raiz: Path, versao: str) -> dict[str, Any]:
    caminho = raiz / "versoes" / versao / "MANIFESTO.json"
    resultado: dict[str, Any] = json.loads(caminho.read_text(encoding="utf-8"))
    return resultado


def publicar(csv: Path, raiz: Path, forcar: bool = False) -> dict[str, Any]:
    """Publica o CSV como versão nova; a mesma entrada da versão vigente é no-op.

    Sob a trava: staging → validação (contagem e unicidade do CNPJ) → manifesto
    → `os.rename` para `versoes/<sequência>-<sha16>` → troca atômica de `ATUAL`.
    `forcar` publica versão nova mesmo com a entrada igual (ensaio de concorrência).
    """
    entrada = sha256_arquivo(csv)
    with _trava(raiz):
        atual = versao_atual(raiz)
        if (
            not forcar
            and atual
            and manifesto_da_versao(raiz, atual)["entrada_sha256"] == entrada
        ):
            return {"versao": atual, "gravou": False, "ponteiro_trocado": False}
        anteriores = versoes(raiz)
        sequencia = _sequencia(anteriores[-1]) + 1 if anteriores else 1
        versao = f"{sequencia:06d}-{entrada[:16]}"
        destino = raiz / "versoes" / versao
        staging = raiz / "staging" / f"{versao}-{os.getpid()}"
        inicio = time.perf_counter()
        try:
            _gravar_staging(
                csv,
                staging,
                {"versao": versao, "sequencia": sequencia, "entrada_sha256": entrada},
            )
            destino.parent.mkdir(parents=True, exist_ok=True)
            exigir(not destino.exists(), f"Parquet: a versão {versao} já existe")
            os.rename(staging, destino)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        gravacao_ms = (time.perf_counter() - inicio) * 1000
        ponteiro_ms, _ = cronometrar(lambda: trocar_atomico(raiz / "ATUAL", versao))
    return {
        "versao": versao,
        "gravou": True,
        "ponteiro_trocado": True,
        "gravacao_ms": gravacao_ms,
        "ponteiro_ms": ponteiro_ms,
    }


def reverter(raiz: Path, versao: str) -> None:
    """Rollback: aponta `ATUAL` para uma versão já publicada (sob a trava)."""
    with _trava(raiz):
        exigir(
            (raiz / "versoes" / versao / "MANIFESTO.json").exists(),
            f"Parquet: versão {versao} inexistente ou incompleta",
        )
        trocar_atomico(raiz / "ATUAL", versao)


def _gravar_staging(csv: Path, staging: Path, cabecalho: dict[str, Any]) -> None:
    staging.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    relacao = con.read_csv(str(csv), header=True, all_varchar=True)
    relacao.write_parquet(str(staging), partition_by=["uf"], compression="zstd")
    linhas_csv, unicos_csv = con.execute(CONTAR_CSV, [str(csv)]).fetchone()
    linhas_pq, unicos_pq = con.execute(
        CONTAR_PARQUET, [str(staging / "**" / "*.parquet")]
    ).fetchone()
    con.close()
    if not (linhas_csv == linhas_pq == unicos_pq == unicos_csv):
        raise PublicacaoRecusada(
            f"contagem/unicidade divergente: csv={linhas_csv}/{unicos_csv} parquet={linhas_pq}/{unicos_pq}"
        )
    corpo = {**cabecalho, "linhas": linhas_pq, "arquivos": manifesto(staging)}
    (staging / "MANIFESTO.json").write_text(
        json.dumps(corpo, indent=2, sort_keys=True), encoding="utf-8"
    )


def checksum_parquet(raiz: Path, versao: str) -> str:
    con = duckdb.connect()
    resultado = hash_linhas(
        con.execute(CHECKSUM_PARQUET, [glob_versao(raiz, versao), WORKSPACE]).fetchall()
    )
    con.close()
    return resultado


def validar_versao(
    raiz: Path, versao: str, anterior: Validada | None
) -> Validada | None:
    """Versão validada, pronta para leitura; `None` se ela não confere.

    `anterior` só é reaproveitada se a versão e o manifesto relido forem idênticos
    aos validados e os arquivos existirem. Caso contrário, a validação é completa:
    o conjunto e o SHA-256 dos arquivos têm de ser os do manifesto lido agora, e
    é dessa mesma leitura que sai a lista devolvida.
    """
    pasta = raiz / "versoes" / versao
    try:
        relido = manifesto_da_versao(raiz, versao)
        if anterior and (anterior.versao, anterior.manifesto) == (versao, relido):
            existem = all(Path(nome).is_file() for nome in anterior.arquivos)
            return anterior if existem else None
        hashes = relido["arquivos"]
        atual = {k: v for k, v in manifesto(pasta).items() if k != "MANIFESTO.json"}
        if not hashes or hashes != atual:
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return Validada(versao, relido, tuple(str(pasta / nome) for nome in hashes))


def verificar_manifesto(diretorio: Path) -> bool:
    registrado = json.loads((diretorio / "MANIFESTO.json").read_text(encoding="utf-8"))[
        "arquivos"
    ]
    atual = {k: v for k, v in manifesto(diretorio).items() if k != "MANIFESTO.json"}
    return bool(registrado == atual)


def medir_escrita_parquet(csv: Path, dir_base: Path, repeticoes: int) -> dict[str, Any]:
    tempos: list[float] = []
    for rodada in range(repeticoes):
        raiz = dir_base / f"parquet-{rodada}"
        tempos.append(cronometrar(lambda r=raiz: publicar(csv, r))[0])
        if rodada < repeticoes - 1:
            shutil.rmtree(raiz)
    return {"tempos_ms": tempos, "raiz": raiz}


def medir_reimportacao_parquet(
    csv: Path, raiz: Path, repeticoes: int
) -> dict[str, Any]:
    versao = versao_atual(raiz)
    antes = manifesto(raiz / "versoes")
    tempos: list[float] = []
    for _ in range(repeticoes):
        ms, resultado = cronometrar(lambda: publicar(csv, raiz))
        tempos.append(ms)
        exigir(
            not resultado["gravou"],
            "Parquet: reimportação da mesma entrada gravou nova versão",
        )
    exigir(
        manifesto(raiz / "versoes") == antes, "Parquet: reimportação alterou arquivos"
    )
    exigir(versao_atual(raiz) == versao, "Parquet: reimportação trocou o ponteiro")
    return {"tempos_ms": tempos, "versoes": len(versoes(raiz))}


def medir_falha_e_rollback(csv_ruim: Path, csv: Path, raiz: Path) -> dict[str, Any]:
    """Publicação inválida preserva `ATUAL`; rollback é só trocar o ponteiro."""
    anterior = versao_atual(raiz)
    recusada = False
    try:
        publicar(csv_ruim, raiz)
    except PublicacaoRecusada:
        recusada = True
    exigir(recusada, "Parquet: CSV com CNPJ duplicado foi aceito")
    exigir(versao_atual(raiz) == anterior, "Parquet: falha alterou o ponteiro ATUAL")
    exigir(
        checksum_parquet(raiz, anterior or "") != "",
        "Parquet: versão anterior ilegível",
    )
    nova = publicar(csv, raiz, forcar=True)
    exigir(versao_atual(raiz) == nova["versao"], "Parquet: publicação não trocou ATUAL")
    ms, _ = cronometrar(lambda: reverter(raiz, anterior or ""))
    exigir(versao_atual(raiz) == anterior, "Parquet: rollback não restaurou o ponteiro")
    return {
        "falha_preservou_atual": True,
        "staging_limpo": not any((raiz / "staging").iterdir()),
        "versao_anterior": anterior,
        "versao_nova": nova["versao"],
        "rollback_ponteiro_ms": ms,
    }


def conferencia_parquet(raiz: Path, versao: str) -> tuple[bool, int, str]:
    """Manifesto SHA-256 da versão, contagem e checksum de todas as linhas."""
    con = duckdb.connect()
    alvo = glob_versao(raiz, versao)
    linhas = con.execute(
        "SELECT count(*) FROM read_parquet(?, hive_partitioning = true) WHERE workspace_id = ?",
        [alvo, WORKSPACE],
    ).fetchone()[0]
    soma = hash_linhas(con.execute(CHECKSUM_PARQUET, [alvo, WORKSPACE]).fetchall())
    con.close()
    return verificar_manifesto(raiz / "versoes" / versao), int(linhas), soma


def medir_backup_restore_parquet(
    raiz: Path, dir_base: Path, repeticoes: int
) -> dict[str, Any]:
    """Backup = cópia da versão imutável vigente.

    Restore verificado = cópia + `ATUAL` + manifesto SHA-256 + contagem e checksum.
    """
    versao = versao_atual(raiz) or ""
    origem = raiz / "versoes" / versao
    referencia = conferencia_parquet(raiz, versao)
    exigir(referencia[0], "Parquet: manifesto da versão vigente não confere")
    backup_ms: list[float] = []
    copia_ms: list[float] = []
    verificacao_ms: list[float] = []
    for rodada in range(repeticoes):
        copia = dir_base / f"backup-parquet-{rodada}"
        backup_ms.append(
            cronometrar(
                lambda c=copia: shutil.copytree(origem, c / "versoes" / versao)
            )[0]
        )
        destino = dir_base / f"restaurado-parquet-{rodada}"
        ms_copia, ms_verif, obtido = restaurar_verificado(
            lambda c=copia, d=destino: _copiar_parquet(c, d, versao),
            lambda d=destino: conferencia_parquet(d, versao),
        )
        copia_ms.append(ms_copia)
        verificacao_ms.append(ms_verif)
        exigir(
            obtido == referencia,
            "Parquet: restore com manifesto ou conteúdo divergente",
        )
        tamanho_backup = tamanho(copia)
        shutil.rmtree(copia)
        shutil.rmtree(destino)
    return {
        "backup_ms": backup_ms,
        "restore_verificado_ms": [
            a + b for a, b in zip(copia_ms, verificacao_ms, strict=True)
        ],
        "restore_copia_ms": copia_ms,
        "restore_verificacao_ms": verificacao_ms,
        "tamanho_backup_bytes": tamanho_backup,
    }


def _copiar_parquet(copia: Path, destino: Path, versao: str) -> None:
    shutil.copytree(copia, destino)
    trocar_atomico(destino / "ATUAL", versao)


# ---- Concorrência ----


def tentar_abrir_somente_leitura(banco: str, pronto: Any, fila: Any) -> None:
    """Processo leitor: tenta abrir o arquivo enquanto outro processo escreve."""
    pronto.wait()
    try:
        con = duckdb.connect(banco, read_only=True)
        con.close()
        fila.put(("ok", ""))
    except duckdb.Error as erro:
        fila.put(
            (type(erro).__name__, str(erro).splitlines()[0].split(" See ")[0][:200])
        )


def segurar_escrita(banco: str, pronto: Any, segundos: float) -> None:
    """Processo escritor: mantém uma conexão de escrita aberta."""
    con = duckdb.connect(banco)
    con.execute("CREATE TABLE IF NOT EXISTS trava (x INTEGER)")
    pronto.set()
    time.sleep(segundos)
    con.close()


def leitor_duckdb(
    banco: str, params: list[tuple[str, str]], inicio: Any, duracao: float, fila: Any
) -> None:
    con = duckdb.connect(banco, read_only=True)
    inicio.wait()
    tempos, erros = _laco_leitura(
        lambda p: con.execute(
            CONSULTAS_TABELA["uf_cnae_ativas"], [WORKSPACE, *p]
        ).fetchall(),
        params,
        duracao,
    )
    con.close()
    fila.put(
        ("leitor", {"consultas": len(tempos), "erros": erros, "tempos_ms": tempos})
    )


def leitor_parquet(
    raiz: str, params: list[tuple[str, str]], inicio: Any, duracao: float, fila: Any
) -> None:
    """Lê só a lista validada da versão de `ATUAL` (ver `validar_versao`).

    Versão sem manifesto ou incompleta: resolve o ponteiro de novo; esgotadas as
    tentativas, a consulta falha. O diretório nunca é lido por glob.
    """
    con = duckdb.connect()
    base = Path(raiz)
    sql = CONSULTAS_PARQUET["uf_cnae_ativas"]
    vistas: set[str] = set()
    validada: Validada | None = None
    incompletas = 0
    inicio.wait()

    def consultar(p: tuple[str, str]) -> Any:
        nonlocal incompletas, validada
        for _ in range(TENTATIVAS_LEITURA):
            validada = validar_versao(base, versao_atual(base) or "", validada)
            if validada:
                vistas.add(validada.versao)
                arquivos = list(validada.arquivos)
                return con.execute(sql, [arquivos, WORKSPACE, *p]).fetchall()
            incompletas += 1
            time.sleep(0.01)
        raise VersaoIncompleta("Parquet: nenhuma versão completa em `ATUAL`")

    tempos, erros = _laco_leitura(consultar, params, duracao)
    con.close()
    fila.put(
        (
            "leitor",
            {
                "consultas": len(tempos),
                "erros": erros,
                "tempos_ms": tempos,
                "versoes_incompletas": incompletas,
                "versoes_lidas": sorted(vistas),
            },
        )
    )


def escritor_parquet(
    csv: str, raiz: str, inicio: Any, duracao: float, fila: Any
) -> None:
    """Publica versões novas em sequência enquanto os leitores consultam."""
    inicio.wait()
    fim = time.monotonic() + duracao
    total: list[float] = []
    gravacao: list[float] = []
    ponteiro: list[float] = []
    publicadas: list[str] = []
    falhas = 0
    while time.monotonic() < fim:
        try:
            ms, r = cronometrar(lambda: publicar(Path(csv), Path(raiz), forcar=True))
        except (OSError, duckdb.Error):
            falhas += 1
            continue
        total.append(ms)
        gravacao.append(r["gravacao_ms"])
        ponteiro.append(r["ponteiro_ms"])
        publicadas.append(r["versao"])
    fila.put(
        (
            "escritor",
            {
                "commits": len(total),
                "linhas": 0,
                "ocupado": falhas,
                "lote_ms": total,
                "gravacao_ms": gravacao,
                "ponteiro_ms": ponteiro,
                "versoes": publicadas,
            },
        )
    )


def _laco_leitura(
    consultar: Any, params: list[tuple[str, str]], duracao: float
) -> tuple[list[float], int]:
    fim = time.monotonic() + duracao
    tempos: list[float] = []
    erros = 0
    i = 0
    while time.monotonic() < fim:
        try:
            atual = params[i % len(params)]
            tempos.append(cronometrar(lambda p=atual: consultar(p))[0])
        except (OSError, duckdb.Error, VersaoIncompleta):
            erros += 1
        i += 1
    return tempos, erros
