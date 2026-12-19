"""Spike de armazenamento (#10): SQLite x DuckDB x Parquet versionado x snapshots em arquivo.

Uso (da raiz do repositório; veja o README desta pasta):

    uv run --no-project --python 3.12 \
      --with-requirements experiments/armazenamento/requirements.txt \
      python experiments/armazenamento/spike.py > relatorio.md

O relatório sai no stdout: Markdown por padrão e JSON com `--json`. Quem quiser
arquivo redireciona a saída. A pasta de trabalho é sempre uma pasta temporária
criada por esta execução e removida no fim, em melhor esforço.

Códigos de saída: 0 sucesso; 1 invariante violado, erro de medição ou falha ao
escrever o relatório; 2 argumento inválido (argparse).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import platform
import shutil
import sqlite3
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import duckdb
import opcao_duckdb as ddb
import opcao_snapshots as snaps
import opcao_sqlite as sq
import relatorio
from concorrencia import CONTEXTO, rodar
from dados import Estabelecimento, estabelecimentos, gravar_csv, texto_snapshot
from medir import FalhaDeInvariante, cpu_do_host, cronometrar, exigir, resumo, tamanho

NOMES_CONSULTAS = ("uf_cnae_ativas", "municipio_cnae", "uf_agrupado_cnae")


def _positivo(valor: str) -> int:
    try:
        n = int(valor)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{valor!r} não é um inteiro") from None
    if n < 1:
        raise argparse.ArgumentTypeError(f"{valor} precisa ser maior que zero")
    return n


def _duracao(valor: str) -> float:
    try:
        n = float(valor)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{valor!r} não é um número") from None
    if not n > 0:
        raise argparse.ArgumentTypeError(f"{valor} precisa ser maior que zero")
    return n


def _lista_positivos(valor: str) -> str:
    """Valida `1,4` e devolve o texto; `_leitores` converte depois."""
    itens = [i for i in valor.split(",") if i.strip()]
    if not itens:
        raise argparse.ArgumentTypeError("informe ao menos um valor")
    for item in itens:
        _positivo(item)
    return valor


def argumentos() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--estabelecimentos", type=_positivo, default=100_000)
    p.add_argument("--semente", type=int, default=150)
    p.add_argument(
        "--repeticoes",
        type=_positivo,
        default=5,
        help="repetições de escrita, reimportação e backup",
    )
    p.add_argument(
        "--consultas",
        type=_positivo,
        default=50,
        help="execuções de cada consulta por opção",
    )
    p.add_argument(
        "--leitores",
        type=_lista_positivos,
        default="1,4",
        help="valores de N para 1 escritor e N leitores",
    )
    p.add_argument(
        "--duracao",
        type=_duracao,
        default=10.0,
        help="segundos de cada ensaio de concorrência",
    )
    p.add_argument("--snapshots", type=_positivo, default=10_000)
    p.add_argument(
        "--json", action="store_true", help="imprime o JSON em vez do Markdown"
    )
    p.add_argument(
        "--manter",
        action="store_true",
        help="não remove a pasta temporária de trabalho; avisa o caminho",
    )
    return p.parse_args()


def ambiente(dir_trabalho: Path) -> dict[str, Any]:
    # Só a arquitetura: o modelo do host não é registrado.
    cpu = platform.machine() or "desconhecida"
    mem = next(
        (
            linha.split(":", 1)[1].strip()
            for linha in _ler("/proc/meminfo")
            if linha.startswith("MemTotal")
        ),
        "?",
    )
    return {
        "sistema": platform.platform(),
        "cpu": cpu,
        "cpus_logicas": os.cpu_count(),
        "memoria_total": mem,
        "sistema_de_arquivos": _fs(dir_trabalho),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "duckdb": duckdb.__version__,
        "duckdb_threads": duckdb.connect()
        .execute("SELECT current_setting('threads')")
        .fetchone()[0],
    }


def _ler(caminho: str) -> list[str]:
    try:
        return Path(caminho).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def _fs(pasta: Path) -> str:
    melhor = ("", "?")
    for linha in _ler("/proc/mounts"):
        partes = linha.split()
        if (
            len(partes) > 2
            and str(pasta.resolve()).startswith(partes[1])
            and len(partes[1]) > len(melhor[0])
        ):
            melhor = (partes[1], partes[2])
    return melhor[1]


def gerar(args: argparse.Namespace, dir_trabalho: Path) -> dict[str, Any]:
    ms, registros = cronometrar(
        lambda: list(estabelecimentos(args.estabelecimentos, args.semente))
    )
    csv = dir_trabalho / "estabelecimentos.csv"
    sha = gravar_csv(registros, csv)
    sha_2 = gravar_csv(
        list(estabelecimentos(args.estabelecimentos, args.semente)),
        dir_trabalho / "conferencia.csv",
    )
    exigir(sha == sha_2, "Gerador não é determinístico")
    (dir_trabalho / "conferencia.csv").unlink()
    ruim = dir_trabalho / "estabelecimentos-duplicados.csv"
    gravar_csv([*registros, replace(registros[0], nome_fantasia="Duplicado")], ruim)
    return {
        "registros": registros,
        "csv": csv,
        "csv_ruim": ruim,
        "info": {
            "estabelecimentos": len(registros),
            "empresas": len({r.cnpj_raiz for r in registros}),
            "semente": args.semente,
            "sha256_csv": sha,
            "bytes_csv": tamanho(csv),
            "geracao_ms": round(ms, 1),
        },
    }


def parametros(
    registros: list[Estabelecimento], n: int
) -> dict[str, list[tuple[str, ...]]]:
    passo = max(1, len(registros) // n)
    amostra = registros[::passo][:n]
    return {
        "uf_cnae_ativas": [(r.uf, r.cnae_principal) for r in amostra],
        "municipio_cnae": [(r.municipio_codigo, r.cnae_principal) for r in amostra],
        "uf_agrupado_cnae": [(r.uf,) for r in amostra],
    }


def medir_consultas(
    executar: Any, params: dict[str, list[tuple[str, ...]]]
) -> tuple[dict, dict]:
    """Roda cada consulta com cada parâmetro; devolve latências e respostas."""
    latencias: dict[str, Any] = {}
    respostas: dict[str, list[Any]] = {}
    for nome in NOMES_CONSULTAS:
        tempos = []
        respostas[nome] = []
        for p in params[nome]:
            ms, linhas = cronometrar(lambda n=nome, p=p: executar(n, p))
            tempos.append(ms)
            respostas[nome].append([tuple(linha) for linha in linhas])
        latencias[nome] = {"primeira_ms": round(tempos[0], 3), **resumo(tempos)}
    return latencias, respostas


def bloco_sqlite(
    args: argparse.Namespace, g: dict, params: dict, pasta: Path
) -> tuple[dict, dict]:
    registros = g["registros"]
    catalogo = sq.medir_escrita(
        pasta, registros, args.repeticoes, com_observacoes=False
    )
    escrita = sq.medir_escrita(pasta, registros, args.repeticoes)
    banco = escrita["banco"]
    sem_analyze, _ = _consultas_sqlite(banco, params)
    analyze_ms, _ = cronometrar(lambda: sq.analisar(banco))
    consultas, respostas = _consultas_sqlite(banco, params)
    res = {
        "escrita_catalogo": resumo(catalogo["tempos_ms"]),
        "escrita_transacional": resumo(escrita["tempos_ms"]),
        "contagens": sq.contagens(banco),
        "disco_catalogo_bytes": tamanho(catalogo["banco"]),
        "disco_bytes": tamanho(banco),
        "consultas_sem_analyze": sem_analyze,
        "analyze_ms": round(analyze_ms, 1),
        "consultas": consultas,
        "reimportacao": _resumir(
            sq.medir_reimportacao(banco, registros, args.repeticoes)
        ),
        "backup_restore": _resumir(
            sq.medir_backup_restore(banco, pasta, args.repeticoes)
        ),
        "checksum": sq.checksum(banco),
        "concorrencia": {},
    }
    for n in _leitores(args):
        copia = pasta / f"conc-{n}.sqlite"
        sq.copiar_banco(banco, copia)
        res["concorrencia"][n] = rodar(
            sq.escritor,
            (str(copia),),
            sq.leitor,
            (str(copia), params["uf_cnae_ativas"]),
            n,
            args.duracao,
        )
        copia.unlink()
    return res, respostas


def _consultas_sqlite(banco: Path, params: dict) -> tuple[dict, dict]:
    con = sq.conectar(banco, somente_leitura=True)
    resultado = medir_consultas(
        lambda n, p: con.execute(sq.CONSULTAS[n], (sq.WORKSPACE, *p)).fetchall(), params
    )
    con.close()
    return resultado


def bloco_duckdb(
    args: argparse.Namespace, g: dict, params: dict, pasta: Path
) -> tuple[dict, dict]:
    escrita = ddb.medir_escrita_duckdb(g["csv"], pasta, args.repeticoes)
    banco = escrita["banco"]
    con = duckdb.connect(str(banco), read_only=True)
    consultas, respostas = medir_consultas(
        lambda n, p: con.execute(
            ddb.CONSULTAS_TABELA[n], [ddb.WORKSPACE, *p]
        ).fetchall(),
        params,
    )
    con.close()
    res = {
        "escrita_catalogo": resumo(escrita["tempos_ms"]),
        "disco_bytes": tamanho(banco),
        "consultas": consultas,
        "reimportacao": _resumir(
            ddb.medir_reimportacao_duckdb(g["csv"], banco, args.repeticoes)
        ),
        "backup_restore": _resumir(
            ddb.medir_backup_restore_duckdb(banco, pasta, args.repeticoes)
        ),
        "checksum": ddb.checksum_tabela(banco),
        "trava_entre_processos": _testar_trava(banco),
        "concorrencia": {},
    }
    for n in _leitores(args):
        res["concorrencia"][n] = rodar(
            None,
            (),
            ddb.leitor_duckdb,
            (str(banco), params["uf_cnae_ativas"]),
            n,
            args.duracao,
        )
    return res, respostas


def bloco_parquet(
    args: argparse.Namespace, g: dict, params: dict, pasta: Path
) -> tuple[dict, dict]:
    escrita = ddb.medir_escrita_parquet(g["csv"], pasta, args.repeticoes)
    raiz = escrita["raiz"]
    versao = ddb.versao_atual(raiz) or ""
    con = duckdb.connect()
    alvo = ddb.glob_versao(raiz, versao)
    consultas, respostas = medir_consultas(
        lambda n, p: con.execute(
            ddb.CONSULTAS_PARQUET[n], [alvo, ddb.WORKSPACE, *p]
        ).fetchall(),
        params,
    )
    con.close()
    res = {
        "escrita_catalogo": resumo(escrita["tempos_ms"]),
        "disco_bytes": tamanho(raiz / "versoes" / versao),
        "arquivos_parquet": sum(
            1 for _ in (raiz / "versoes" / versao).rglob("*.parquet")
        ),
        "consultas": consultas,
        "reimportacao": _resumir(
            ddb.medir_reimportacao_parquet(g["csv"], raiz, args.repeticoes)
        ),
        "checksum": ddb.checksum_parquet(raiz, versao),
        "backup_restore": _resumir(
            ddb.medir_backup_restore_parquet(raiz, pasta, args.repeticoes)
        ),
        "falha_e_rollback": ddb.medir_falha_e_rollback(g["csv_ruim"], g["csv"], raiz),
        "concorrencia": {},
    }
    publicadas = [versao, res["falha_e_rollback"]["versao_nova"]]
    for n in _leitores(args):
        c = rodar(
            ddb.escritor_parquet,
            (str(g["csv"]), str(raiz)),
            ddb.leitor_parquet,
            (str(raiz), params["uf_cnae_ativas"]),
            n,
            args.duracao,
        )
        exigir(
            c["leituras_de_versao_incompleta"] == 0,
            "Parquet: leitor encontrou versão sem manifesto",
        )
        publicadas += c["escritor"].pop("versoes")
        c["escritor"]["gravacoes_novas"] = c["escritor"]["commits"]
        res["concorrencia"][n] = c
    # Cada publicação gravou uma versão própria: sem repetição, em ordem, e o
    # disco tem exatamente essas versões.
    ddb.exigir_versoes_unicas(publicadas)
    exigir(ddb.versoes(raiz) == publicadas, "Parquet: versões no disco ≠ publicadas")
    res["versoes_publicadas"] = len(publicadas)
    return res, respostas


def _testar_trava(banco: Path) -> dict[str, str]:
    pronto = CONTEXTO.Event()
    fila = CONTEXTO.Queue()
    escritor = CONTEXTO.Process(
        target=ddb.segurar_escrita, args=(str(banco), pronto, 5.0)
    )
    leitor = CONTEXTO.Process(
        target=ddb.tentar_abrir_somente_leitura, args=(str(banco), pronto, fila)
    )
    escritor.start()
    leitor.start()
    resultado, mensagem = fila.get(timeout=60)
    leitor.join(timeout=30)
    escritor.join(timeout=30)
    return {"leitor_com_escritor_aberto": resultado, "mensagem": mensagem}


def _leitores(args: argparse.Namespace) -> list[int]:
    return [int(n) for n in args.leitores.split(",") if n.strip()]


def _resumir(bloco: dict[str, Any]) -> dict[str, Any]:
    """Troca listas de tempos por p50/p95, preservando os demais campos."""
    return {
        chave: resumo(valor)
        if chave.endswith("_ms") and isinstance(valor, list)
        else valor
        for chave, valor in bloco.items()
    }


def _stderr(texto: str) -> None:
    """Escreve no stderr. Se nem isso for possível, ignora: nunca levanta."""
    with contextlib.suppress(OSError):
        print(texto, file=sys.stderr)


def _limpar(pasta: Path, manter: bool) -> None:
    """Remove a pasta de trabalho uma vez, em melhor esforço.

    Nunca propaga erro nem muda o código de saída. Se a pasta ainda existir,
    emite um único aviso com o caminho.
    """
    if manter:
        _stderr(f"AVISO: pasta de trabalho mantida em {pasta}.")
        return
    with contextlib.suppress(OSError):
        shutil.rmtree(pasta, ignore_errors=True)
    if os.path.lexists(pasta):
        _stderr(f"AVISO: não foi possível remover {pasta}; remova à mão.")


def _descartar_stdout() -> None:
    """Aponta o stdout para /dev/null: o que sobrou no buffer não pode derrubar o
    encerramento do processo (o `flush` final falharia de novo)."""
    with contextlib.suppress(OSError, ValueError):
        fd = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(fd, sys.stdout.fileno())
        finally:
            os.close(fd)


def _emitir(args: argparse.Namespace, resultado: dict[str, Any]) -> int:
    """Imprime o relatório no stdout, em UTF-8 (Markdown, ou JSON com `--json`)."""
    if args.json:
        texto = json.dumps(resultado, indent=2, ensure_ascii=False, sort_keys=True)
    else:
        texto = relatorio.markdown(resultado)
    try:
        # Bytes UTF-8 no buffer: o relatório não depende do locale do terminal.
        sys.stdout.buffer.write((texto + "\n").encode("utf-8"))
        sys.stdout.buffer.flush()
    except (OSError, UnicodeError) as erro:
        _stderr(f"FALHA: não foi possível escrever o relatório no stdout: {erro}")
        _descartar_stdout()
        return 1
    return 0


def main() -> int:
    args = argumentos()
    try:
        pasta = Path(tempfile.mkdtemp(prefix="sift-spike-"))
    except OSError as erro:
        _stderr(f"FALHA: não foi possível criar a pasta de trabalho: {erro}")
        return 1
    inicio = time.monotonic()
    try:
        resultado = executar(args, pasta)
    except FalhaDeInvariante as erro:
        _stderr(f"FALHA: {erro}")
        return 1
    except Exception as erro:  # noqa: BLE001 - erro de medição: exit 1 sem traceback
        _stderr(f"FALHA: erro de medição ({type(erro).__name__}): {erro}")
        return 1
    finally:
        _limpar(pasta, args.manter)
    resultado["duracao_total_s"] = round(time.monotonic() - inicio, 1)
    return _emitir(args, resultado)


class Carga:
    """Marca load average e CPU externa (outros processos) entre etapas."""

    def __init__(self) -> None:
        self.load: dict[str, list[float]] = {}
        self.cpu_externa: dict[str, dict[str, float]] = {}
        self._inicio = self._ultima = (time.monotonic(), *cpu_do_host())
        self.load["inicio"] = [round(x, 2) for x in os.getloadavg()]

    def marcar(self, nome: str) -> None:
        agora = (time.monotonic(), *cpu_do_host())
        self.load[nome] = [round(x, 2) for x in os.getloadavg()]
        self.cpu_externa[nome] = self._segmento(self._ultima, agora)
        self._ultima = agora

    def total(self) -> None:
        self.cpu_externa["total"] = self._segmento(self._inicio, self._ultima)

    @staticmethod
    def _segmento(
        a: tuple[float, float, float], b: tuple[float, float, float]
    ) -> dict[str, float]:
        parede = b[0] - a[0]
        externa = max(0.0, (b[1] - a[1]) - (b[2] - a[2]))
        capacidade = parede * (os.cpu_count() or 1)
        return {
            "parede_s": round(parede, 1),
            "cpu_externa_s": round(externa, 1),
            "fracao_externa": round(externa / capacidade, 3) if capacidade else 0.0,
        }


def executar(args: argparse.Namespace, dir_trabalho: Path) -> dict[str, Any]:
    g = gerar(args, dir_trabalho)
    params = parametros(g["registros"], args.consultas)
    pastas = {
        nome: dir_trabalho / nome
        for nome in ("sqlite", "duckdb", "parquet", "snapshots")
    }
    for pasta in pastas.values():
        pasta.mkdir()
    carga = Carga()
    res_sq, resp_sq = bloco_sqlite(args, g, params, pastas["sqlite"])
    carga.marcar("apos_sqlite")
    res_dd, resp_dd = bloco_duckdb(args, g, params, pastas["duckdb"])
    carga.marcar("apos_duckdb")
    res_pq, resp_pq = bloco_parquet(args, g, params, pastas["parquet"])
    carga.marcar("apos_parquet")
    exigir(
        resp_sq == resp_dd == resp_pq, "As três opções devolveram respostas diferentes"
    )
    exigir(
        res_sq["checksum"] == res_dd["checksum"] == res_pq["checksum"],
        "Checksums divergentes entre opções",
    )
    textos = [
        texto_snapshot(args.semente, i, duplicatas=5) for i in range(args.snapshots)
    ]
    snapshots = _resumir_snapshots(
        snaps.medir(pastas["snapshots"], textos, args.repeticoes)
    )
    carga.marcar("fim")
    carga.total()
    return {
        "carga_do_host": carga.load,
        "cpu_externa": carga.cpu_externa,
        "comando": " ".join(sys.argv),
        "parametros": {k: str(v) for k, v in vars(args).items()},
        "ambiente": ambiente(dir_trabalho),
        "dados": g["info"],
        "respostas_identicas_entre_opcoes": True,
        "sqlite": res_sq,
        "duckdb": res_dd,
        "parquet": res_pq,
        "snapshots": snapshots,
    }


def _resumir_snapshots(bloco: dict[str, Any]) -> dict[str, Any]:
    for chave in ("blob_sqlite", "arquivos_versionados"):
        bloco[chave] = _resumir(bloco[chave])
    return bloco


if __name__ == "__main__":
    sys.exit(main())
