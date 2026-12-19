"""Uma rodada = um perfil, um número de workers e um estado de cache, em processo próprio.

O processo próprio isola o pico de memória e o CPU de cada rodada.
"""

import json
import math
import multiprocessing
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .amostra import Candidato
from .cache import Cache
from .coleta import Coletor, Conector, Extrator, ResultadoSite
from .limite import LimitadorPorDominio
from .rede import instalar_guarda, remover_guarda

try:
    import resource
except ImportError:  # Windows: sem getrusage.
    resource = None  # type: ignore[assignment]


@dataclass
class ConfigRodada:
    perfil: str
    workers: int
    cache: str  # "frio" ou "quente"
    candidatos: list[Candidato]
    gabarito: dict[str, dict[str, list[str]]] | None
    porta: int | None
    pasta_cache: Path
    pasta_saida: Path
    limitador: dict[str, dict[str, float]]


def _extrator_padrao() -> Extrator:
    from .extracao import extrair

    return extrair


def percentil(valores: list[float], p: float) -> float | None:
    """Posto mais próximo (nearest-rank); `None` sem amostras."""
    if not valores:
        return None
    ordenados = sorted(valores)
    return ordenados[max(math.ceil(p * len(ordenados)) - 1, 0)]


def _cpu_e_rss() -> tuple[float | None, int | None]:
    if resource is None:
        return None, None
    uso = resource.getrusage(resource.RUSAGE_SELF)
    return uso.ru_utime + uso.ru_stime, uso.ru_maxrss


def _razao(numerador: int | None, denominador: int | None) -> float | None:
    if not denominador or numerador is None:
        return None
    return round(numerador / denominador, 4)


def resumir(sites: list[ResultadoSite], cfg: ConfigRodada) -> dict[str, Any]:
    com_gabarito = [s for s in sites if s.itens_gabarito is not None]
    acertos = sum(s.acertos or 0 for s in com_gabarito)
    extraidos = sum(s.extraidos_no_gabarito or 0 for s in com_gabarito)
    itens = sum(s.itens_gabarito or 0 for s in com_gabarito)
    status = Counter(s.status for s in sites)
    latencias = [s.latencia_s for s in sites]
    return {
        "perfil": cfg.perfil,
        "workers": cfg.workers,
        "cache": cfg.cache,
        "candidatos": len(sites),
        "coletados": status["coletado"],
        "nao_testaveis": status["nao_testavel"],
        "falhas": status["falha"],
        "motivos": dict(sorted(Counter(s.motivo for s in sites if s.motivo).items())),
        "requisicoes": sum(s.requisicoes for s in sites),
        "bytes_rede": sum(s.bytes_rede for s in sites),
        "bytes_cache": sum(s.bytes_cache for s in sites),
        "espera_limite_s": round(sum(s.espera_s for s in sites), 3),
        "p50_s": percentil(latencias, 0.50),
        "p95_s": percentil(latencias, 0.95),
        "avaliados_no_gabarito": len(com_gabarito),
        "precisao": _razao(acertos, extraidos) if com_gabarito else None,
        "cobertura": _razao(acertos, itens) if com_gabarito else None,
    }


def executar_rodada(
    cfg: ConfigRodada, extrator: Extrator | None = None, guarda: bool = True
) -> dict[str, Any]:
    """Roda a rodada neste processo. No modo loopback instala a guarda de rede."""
    extrator = extrator or _extrator_padrao()
    cfg.pasta_saida.mkdir(parents=True, exist_ok=True)
    instalada = cfg.porta is not None and guarda
    if instalada:
        instalar_guarda(cfg.pasta_saida / "conexoes.jsonl")
    try:
        cache = Cache(cfg.pasta_cache)
        limitador = LimitadorPorDominio(estado_inicial=cfg.limitador)
        gabarito = cfg.gabarito or {}
        cpu0, _ = _cpu_e_rss()
        inicio = time.perf_counter()
        with (
            Coletor(Conector(cfg.porta), cache, limitador, extrator) as coletor,
            ThreadPoolExecutor(max_workers=cfg.workers) as pool,
        ):
            sites = list(
                pool.map(
                    lambda c: coletor.coletar(
                        c, gabarito.get(c.url) if cfg.gabarito is not None else None
                    ),
                    cfg.candidatos,
                )
            )
        duracao = time.perf_counter() - inicio
        cpu1, rss = _cpu_e_rss()
        resumo = resumir(sites, cfg)
        resumo.update(
            cpu_s=None if cpu0 is None or cpu1 is None else round(cpu1 - cpu0, 3),
            rss_pico_kb=rss,
            disco_bytes=cache.bytes_em_disco(),
            duracao_s=round(duracao, 3),
        )
        return {
            "resumo": resumo,
            "sites": [asdict(s) for s in sites],
            "limitador": limitador.estado(),
        }
    finally:
        if instalada:
            remover_guarda()


def _alvo(cfg: ConfigRodada, conexao: Any) -> None:
    try:
        conexao.send(("ok", executar_rodada(cfg)))
    except Exception as erro:  # noqa: BLE001 — qualquer erro vai ao processo pai.
        conexao.send(("erro", f"{type(erro).__name__}: {erro}"))
    finally:
        conexao.close()


def rodada_isolada(cfg: ConfigRodada) -> dict[str, Any]:
    contexto = multiprocessing.get_context("spawn")
    receptor, emissor = contexto.Pipe(duplex=False)
    processo = contexto.Process(target=_alvo, args=(cfg, emissor))
    processo.start()
    emissor.close()
    try:
        while not receptor.poll(0.2):
            if not processo.is_alive() and not receptor.poll(0):
                raise RuntimeError(
                    f"rodada terminou sem resultado (exit {processo.exitcode})"
                )
        tipo, conteudo = receptor.recv()
    finally:
        processo.join(timeout=30)
        if processo.is_alive():
            processo.kill()
            processo.join()
        receptor.close()
    if tipo != "ok":
        raise RuntimeError(f"rodada falhou: {conteudo}")
    return conteudo


def gravar_por_site(
    caminho: Path, cfg: ConfigRodada, sites: list[dict[str, Any]]
) -> None:
    with caminho.open("a", encoding="utf-8") as arquivo:
        for site in sites:
            registro = {"workers": cfg.workers, "cache": cfg.cache, **site}
            arquivo.write(json.dumps(registro, ensure_ascii=False) + "\n")
