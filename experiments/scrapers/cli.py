"""Linha de comando do benchmark de coleta.

    python -m scrapers sintetico --saida PASTA            # fixtures em loopback
    python -m scrapers rodar --amostra A.csv --saida PASTA --loopback-porta N
    python -m scrapers rodar --amostra A.csv --saida PASTA --permitir-rede-externa
    (amostra: CSV perfil,url,termos_url,papel; papel = titular ou reserva; meta = 25 por perfil)

Toda entrada é validada antes de qualquer efeito (rede, disco): erro de uso ou de
entrada sai com código 2 e mensagem em stderr; falha de execução sai com 1.
"""

import argparse
import importlib.util
import sys
from pathlib import Path

from .amostra import EntradaInvalida, ler_amostra, ler_gabarito
from .benchmark import META_PADRAO, WORKERS_PADRAO, executar_benchmark
from .sintetico import (
    META_SINTETICA,
    ServidorSintetico,
    escrever_amostra,
    sites_sinteticos,
)
from .termos import PADROES_PADRAO, PadroesTermos, ler_padroes

RAIZ_REPOSITORIO = Path(__file__).resolve().parents[2]
MAX_WORKERS = 16
MAX_META = 1000


def _fora_do_repositorio(caminho: Path, rotulo: str) -> Path:
    resolvido = caminho.resolve()
    if resolvido == RAIZ_REPOSITORIO or resolvido.is_relative_to(RAIZ_REPOSITORIO):
        raise EntradaInvalida(f"{rotulo} precisa ficar fora do repositório")
    return resolvido


def _workers(texto: str) -> tuple[int, ...]:
    try:
        numeros = tuple(int(item) for item in texto.split(","))
    except ValueError as erro:
        raise EntradaInvalida(
            "--workers precisa ser uma lista de inteiros, como 1,2,4"
        ) from erro
    if (
        not numeros
        or len(set(numeros)) != len(numeros)
        or any(not 1 <= n <= MAX_WORKERS for n in numeros)
    ):
        raise EntradaInvalida(f"--workers: inteiros distintos entre 1 e {MAX_WORKERS}")
    return numeros


def _meta(texto: str) -> int:
    try:
        meta = int(texto)
    except ValueError as erro:
        raise EntradaInvalida("--meta precisa ser um inteiro") from erro
    if not 1 <= meta <= MAX_META:
        raise EntradaInvalida(f"--meta fora de 1..{MAX_META}")
    return meta


def _padroes(texto: str | None) -> PadroesTermos:
    if texto is None:
        return PADROES_PADRAO
    return ler_padroes(_fora_do_repositorio(Path(texto), "--padroes-termos"))


def _saida(texto: str) -> Path:
    saida = _fora_do_repositorio(Path(texto), "--saida")
    if saida.exists() and (not saida.is_dir() or any(saida.iterdir())):
        raise EntradaInvalida("--saida já existe e não está vazia; use uma pasta nova")
    return saida


def _conferir_extras() -> None:
    faltam = [m for m in ("extruct", "lxml") if importlib.util.find_spec(m) is None]
    if faltam:
        raise EntradaInvalida(
            f"dependências ausentes ({', '.join(faltam)}); rode: uv sync --frozen --extra experimentos"
        )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scrapers", description=__doc__.split("\n")[0]
    )
    sub = parser.add_subparsers(dest="comando", required=True)
    metas = {"sintetico": META_SINTETICA, "rodar": META_PADRAO}
    for nome in ("sintetico", "rodar"):
        p = sub.add_parser(nome)
        p.add_argument("--saida", required=True, help="pasta nova, fora do repositório")
        p.add_argument("--workers", default=",".join(map(str, WORKERS_PADRAO)))
        p.add_argument(
            "--meta",
            default=str(metas[nome]),
            help="sites medidos por perfil; reservas completam o que faltar",
        )
        p.add_argument(
            "--padroes-termos",
            help="arquivo (fora do repositório) com um padrão proibitivo por linha",
        )
    rodar = sub.choices["rodar"]
    rodar.add_argument(
        "--amostra",
        required=True,
        help="CSV perfil,url,termos_url,papel, fora do repositório",
    )
    rodar.add_argument("--gabarito", help="JSON url -> campos, fora do repositório")
    rodar.add_argument("--loopback-porta", type=int)
    rodar.add_argument("--permitir-rede-externa", action="store_true")
    return parser


def _modo_rede(args: argparse.Namespace) -> int | None:
    if bool(args.loopback_porta) == args.permitir_rede_externa:
        raise EntradaInvalida(
            "informe exatamente um entre --loopback-porta e --permitir-rede-externa"
        )
    if args.loopback_porta is not None and not 1 <= args.loopback_porta <= 65535:
        raise EntradaInvalida("--loopback-porta fora de 1..65535")
    return args.loopback_porta


def _avisar(mensagem: str) -> None:
    print(mensagem, file=sys.stderr)


def _rodar(
    args: argparse.Namespace, workers: tuple[int, ...], saida: Path, meta: int
) -> int:
    porta = _modo_rede(args)
    padroes = _padroes(args.padroes_termos)
    amostra = _fora_do_repositorio(Path(args.amostra), "--amostra")
    candidatos = ler_amostra(amostra, loopback=porta is not None)
    gabarito = None
    if args.gabarito:
        gabarito = ler_gabarito(
            _fora_do_repositorio(Path(args.gabarito), "--gabarito"), candidatos
        )
    _conferir_extras()
    relatorio = executar_benchmark(
        candidatos, gabarito, porta, saida, workers, meta, padroes, avisar=_avisar
    )
    _imprimir(saida, relatorio)
    return 0


def _sintetico(
    args: argparse.Namespace, workers: tuple[int, ...], saida: Path, meta: int
) -> int:
    padroes = _padroes(args.padroes_termos)
    _conferir_extras()
    sites = sites_sinteticos()
    amostra, gabarito = escrever_amostra(sites, saida / "entrada")
    candidatos = ler_amostra(amostra, loopback=True)
    esperado = ler_gabarito(gabarito, candidatos)
    with ServidorSintetico(sites) as servidor:
        relatorio = executar_benchmark(
            candidatos,
            esperado,
            servidor.porta,
            saida,
            workers,
            meta,
            padroes,
            avisar=_avisar,
        )
    servidor.gravar_requisicoes(saida / "servidor-requisicoes.jsonl")
    _imprimir(saida, relatorio)
    return 0


def _imprimir(saida: Path, relatorio: dict) -> None:
    print((saida / "relatorio.md").read_text(encoding="utf-8"))
    print(f"Resultados por site (fora do repositório): {saida / 'por-site.jsonl'}")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        workers = _workers(args.workers)
        saida = _saida(args.saida)
        meta = _meta(args.meta)
        if args.comando == "rodar":
            return _rodar(args, workers, saida, meta)
        return _sintetico(args, workers, saida, meta)
    except EntradaInvalida as erro:
        print(f"erro: {erro}", file=sys.stderr)
        return 2
    except (OSError, RuntimeError) as erro:
        print(f"erro: execução falhou: {type(erro).__name__}: {erro}", file=sys.stderr)
        return 1
