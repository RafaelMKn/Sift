"""Mede o orquestrador sobre a amostra sintética e escreve `resultado.json` e `tabelas.md` (#51).

```bash
PYTHONPATH=src:experiments python -m orquestrador.medir --saida /tmp/m51
```

Os valores em `contagens`, `politicas` e `repeticao` dependem só da semente e do código. Os de
`tempos` e os de `tetos` (quem leva a vez com vários processos) variam entre execuções.
Sai com 1 se um teto for ultrapassado ou se duas passadas iguais derem contagens diferentes,
e com 2, antes de qualquer efeito, se `--saida` já tiver arquivo.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

from orquestrador.bancada import (
    POLITICAS,
    Fase,
    cada_execucao_uma_vez,
    contar,
    disputar_tokens,
    preparar,
    rodar,
    teto_respeitado,
)
from orquestrador.sintetico import NICHOS, PERFIS

SAIDA_RECUSADA = 2
_MIB_10 = 10 * 1024 * 1024
_TOKENS = 1_000  # estimativa simulada por reserva; escolha do experimento
_VARIAM = ("pico_comprometido",)


@contextmanager
def _pasta() -> Iterator[str]:
    with tempfile.TemporaryDirectory(prefix="sift-m51-") as pasta:
        yield pasta


def _andamento(texto: str) -> None:
    sys.stderr.write(f"[{time.strftime('%H:%M:%S')}] {texto}\n")
    sys.stderr.flush()


def _carga() -> list[float]:
    """Média de processos prontos para rodar (1, 5 e 15 minutos), de toda a máquina."""
    try:
        return [round(v, 2) for v in os.getloadavg()]
    except OSError:
        return []


def _percentil(valores: Sequence[float], p: int) -> float | None:
    """Posto mais próximo, sem interpolar. `None` sem amostra."""
    if not valores:
        return None
    ordenados = sorted(valores)
    return ordenados[math.ceil(p / 100 * len(ordenados)) - 1]


def _ms(valor: float | None) -> float | None:
    return None if valor is None else round(valor * 1000, 2)


def _tempos(resultados: Sequence[dict[str, Any]]) -> dict[str, Any]:
    acoes = [a for r in resultados for a in r["acoes"]]
    execucoes = [e for r in resultados for e in r["execucoes"]]
    parede = max(r["fim"] for r in resultados) - min(r["inicio"] for r in resultados)
    return {
        "parede_s": round(parede, 3),
        "acoes_por_s": round(len(acoes) / parede, 1),
        "acao_p50_ms": _ms(_percentil([a[0] for a in acoes], 50)),
        "acao_p95_ms": _ms(_percentil([a[0] for a in acoes], 95)),
        "acao_cpu_p50_ms": _ms(_percentil([a[1] for a in acoes], 50)),
        "acao_cpu_p95_ms": _ms(_percentil([a[1] for a in acoes], 95)),
        "execucao_p50_ms": _ms(_percentil(execucoes, 50)),
        "execucao_p95_ms": _ms(_percentil(execucoes, 95)),
        "cpu_total_s": round(sum(r["cpu_s"] for r in resultados), 3),
        "pico_rss_por_processo_mib": round(
            max(r["pico_rss_kib"] for r in resultados) / 1024, 1
        ),
        "pico_rss_somado_mib": round(
            sum(r["pico_rss_kib"] for r in resultados) / 1024, 1
        ),
        "requisicoes": sum(r["requisicoes"] for r in resultados),
    }


_SOMADOS = ("disputas_perdidas", "leituras_repetidas")


def _mediana(repeticoes: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Mediana dos tempos; as ocorrências são somadas, e a carga fica com mínimo e máximo."""
    cargas = [r["carga_1min"] for r in repeticoes if r["carga_1min"] is not None]
    resumo = {
        chave: None
        if repeticoes[0][chave] is None
        else round(statistics.median(r[chave] for r in repeticoes), 3)
        for chave in repeticoes[0]
        if chave not in (*_SOMADOS, "carga_1min")
    }
    return {
        **resumo,
        **{chave: sum(r[chave] for r in repeticoes) for chave in _SOMADOS},
        "repeticoes": len(repeticoes),
        "carga_min": min(cargas, default=None),
        "carga_max": max(cargas, default=None),
    }


def _estaveis(contagens: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in contagens.items() if k not in _VARIAM}


def _passada(fase: Fase) -> tuple[dict[str, Any], dict[str, Any]]:
    _andamento(
        f"{fase.politica} workers={fase.workers} {fase.prospeccao} carga={_carga()}"
    )
    preparar(fase)
    resultados = [r for r in rodar(fase) if r]
    lidas = [chave for r in resultados for chave in r["lidas"]]
    medida = {
        **_tempos(resultados),
        "disputas_perdidas": sum(r["disputas_perdidas"] for r in resultados),
        "leituras_repetidas": len(lidas) - len(set(lidas)),
        "carga_1min": (_carga() or [None])[0],
    }
    return contar(fase), medida


def medir_workers(
    base: Fase, workers: Sequence[int], latencias_ms: Sequence[int], repeticoes: int
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    """Orçamento sugerido, cache frio e, no mesmo banco, a mesma seleção de novo (quente)."""
    contagens: dict[str, Any] = {}
    tempos: list[dict[str, Any]] = []
    iguais = True
    for latencia in latencias_ms:
        for n in workers:
            medidas: dict[str, list[dict[str, Any]]] = {"frio": [], "quente": []}
            for _ in range(repeticoes):
                with _pasta() as pasta:
                    fase = replace(
                        base, pasta=pasta, workers=n, latencia_s=latencia / 1000
                    )
                    for cache, p in (("frio", "p-1"), ("quente", "p-2")):
                        lidas, medida = _passada(replace(fase, prospeccao=p))
                        medidas[cache].append(medida)
                        anterior = contagens.setdefault(cache, _estaveis(lidas))
                        iguais = iguais and anterior == _estaveis(lidas)
            for cache, lista in medidas.items():
                tempos.append(
                    {
                        "latencia_ms": latencia,
                        "workers": n,
                        "cache": cache,
                        **_mediana(lista),
                    }
                )
    return contagens, tempos, iguais


def medir_politicas(base: Fase) -> list[dict[str, Any]]:
    """As três políticas com o mesmo orçamento: o sugerido e um de uma ação por candidato."""
    linhas = []
    candidatos = len(NICHOS) * len(PERFIS) * base.por_perfil
    for orcamento, acoes in (
        ("sugerido", None),
        ("uma_acao_por_candidato", candidatos),
    ):
        for politica in POLITICAS:
            with _pasta() as pasta:
                fase = replace(base, pasta=pasta, politica=politica, acoes=acoes)
                contagens, medida = _passada(fase)
            linhas.append(
                {
                    "carga_1min": medida["carga_1min"],
                    "orcamento": orcamento,
                    "politica": politica,
                    **_estaveis(contagens),
                }
            )
    return linhas


def _linha_de_teto(
    cenario: str, workers: int, saldo: dict[str, Any], medida: dict[str, Any]
) -> dict[str, Any]:
    execucoes = "paradas_por_execucao" in saldo
    return {
        "cenario": cenario,
        "workers": workers,
        **{k: saldo[k] for k in ("limite", "confirmado", "pico_comprometido")},
        "violacoes": saldo["violacoes"],
        "respeitado": teto_respeitado(saldo),
        "disputas_perdidas": medida.get("disputas_perdidas"),
        "leituras_repetidas": medida.get("leituras_repetidas"),
        "paradas_por_execucao": saldo.get("paradas_por_execucao"),
        "cada_execucao_uma_vez": cada_execucao_uma_vez(saldo) if execucoes else None,
        "carga_1min": medida.get("carga_1min", (_carga() or [None])[0]),
    }


def medir_tetos(base: Fase, workers: Sequence[int]) -> list[dict[str, Any]]:
    """Orçamentos apertados em disputa, tokens simulados e queda com retomada."""
    linhas = []
    for n in workers:
        _andamento(f"tetos workers={n}")
        for cenario, limites in (
            ("acoes", {"acoes": 5}),
            ("bytes", {"bytes": 2 * _MIB_10}),
        ):
            with _pasta() as pasta:
                fase = replace(base, pasta=pasta, workers=n, **limites)
                contagens, medida = _passada(fase)
            linhas.append(_linha_de_teto(cenario, n, contagens, medida))
        with _pasta() as pasta:
            fase = replace(
                base,
                pasta=pasta,
                workers=n,
                tokens_por_reserva=_TOKENS,
                limite_de_tokens=10 * _TOKENS,
            )
            saldo = disputar_tokens(fase)
            linhas.append(_linha_de_teto("tokens_simulados", n, saldo, {}))
        with _pasta() as pasta:
            fase = replace(base, pasta=pasta, acoes=5, morrer_na_leitura=2)
            preparar(fase)
            rodar(fase)
            retomada = replace(fase, workers=n, morrer_na_leitura=None, adiantar_s=421)
            resultados = [r for r in rodar(retomada) if r]
            medida = {
                "disputas_perdidas": sum(r["disputas_perdidas"] for r in resultados)
            }
            linha = _linha_de_teto("queda_e_retomada", n, contar(retomada), medida)
            # Uma leitura feita antes da queda não é cobrada; a retomada a refaz.
            linha["leituras_apos_a_queda"] = sum(len(r["acoes"]) for r in resultados)
            linhas.append(linha)
    return linhas


def _git(*args: str) -> str:
    raiz = Path(__file__).resolve().parents[2]
    try:
        return subprocess.run(  # noqa: S603 — argumentos fixos.
            ["git", "-C", str(raiz), *args],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def _memoria_mib() -> int | None:
    try:
        texto = Path("/proc/meminfo").read_text(encoding="ascii")
    except OSError:
        return None
    return int(texto.split()[1]) // 1024


def _ambiente() -> dict[str, Any]:
    alterado = _git("status", "--porcelain", "--", "src", "experiments")
    return {
        "commit": _git("rev-parse", "HEAD") or None,
        "arvore_alterada": bool(alterado),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "sistema": f"{platform.system()} {platform.release()}",
        "cpus": os.cpu_count(),
        "memoria_mib": _memoria_mib(),
    }


def _tabela(titulo: str, linhas: Sequence[dict[str, Any]]) -> str:
    colunas = list(dict.fromkeys(c for linha in linhas for c in linha))
    corpo = [
        "| " + " | ".join(_celula(linha.get(c)) for c in colunas) + " |"
        for linha in linhas
    ]
    cabecalho = ["| " + " | ".join(colunas) + " |", "|" + "---|" * len(colunas)]
    return "\n".join([f"## {titulo}", "", *cabecalho, *corpo, ""])


def _celula(valor: object) -> str:
    if valor is None:
        return "não medido"
    if isinstance(valor, dict):
        return ", ".join(f"{k} {_celula(v)}" for k, v in valor.items() if k != "ms")
    if isinstance(valor, list):
        return "; ".join(_celula(v) for v in valor)
    if isinstance(valor, bool):
        return "sim" if valor else "não"
    return str(valor)


def _inteiros(minimo: int):
    def ler(texto: str) -> list[int]:
        valores = [int(v) for v in texto.split(",")]
        if any(v < minimo for v in valores):
            raise argparse.ArgumentTypeError(f"o mínimo é {minimo}")
        return valores

    return ler


def _argumentos(argv: Sequence[str] | None) -> argparse.Namespace:
    analisador = argparse.ArgumentParser(description=__doc__)
    analisador.add_argument("--saida", required=True, help="pasta nova ou vazia")
    analisador.add_argument("--semente", type=int, default=51)
    analisador.add_argument("--por-perfil", type=int, default=2)
    analisador.add_argument("--workers", type=_inteiros(1), default=[1, 2, 4])
    analisador.add_argument("--latencia-ms", type=_inteiros(0), default=[0, 100])
    analisador.add_argument("--repeticoes", type=int, default=3)
    args = analisador.parse_args(argv)
    if args.por_perfil < 1 or args.repeticoes < 1:
        analisador.error("--por-perfil e --repeticoes começam em 1")
    return args


def principal(argv: Sequence[str] | None = None) -> int:
    args = _argumentos(argv)
    saida = Path(args.saida)
    if saida.exists() and (not saida.is_dir() or any(saida.iterdir())):
        sys.stderr.write(f"recusado: {saida} já tem conteúdo\n")
        return SAIDA_RECUSADA
    saida.mkdir(parents=True, exist_ok=True)
    base = Fase("", args.semente, args.por_perfil)
    ambiente = {**_ambiente(), "carga_no_inicio": _carga()}
    contagens, tempos, iguais = medir_workers(
        base, args.workers, args.latencia_ms, args.repeticoes
    )
    politicas = medir_politicas(base)
    tetos = medir_tetos(base, args.workers)
    ambiente["carga_no_fim"] = _carga()
    resultado = {
        "parametros": {
            "semente": args.semente,
            "por_perfil": args.por_perfil,
            "candidatos": len(NICHOS) * len(PERFIS) * args.por_perfil,
            "workers": args.workers,
            "latencia_ms": args.latencia_ms,
            "repeticoes": args.repeticoes,
        },
        "ambiente": ambiente,
        "contagens": contagens,
        "repeticao": {"contagens_iguais": iguais},
        "tempos": tempos,
        "politicas": politicas,
        "tetos": tetos,
    }
    (saida / "resultado.json").write_text(
        json.dumps(resultado, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    tabelas = [
        _tabela("Contagens", [{"cache": k, **v} for k, v in contagens.items()]),
        _tabela("Tempos (mediana das repetições)", tempos),
        _tabela("Políticas", politicas),
        _tabela("Tetos", tetos),
    ]
    (saida / "tabelas.md").write_text("\n".join(tabelas), encoding="utf-8")
    ok = iguais and all(
        t["respeitado"] and t["cada_execucao_uma_vez"] is not False for t in tetos
    )
    print(f"{saida}: contagens iguais={iguais}, tetos respeitados={ok}")  # noqa: T201
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(principal())
