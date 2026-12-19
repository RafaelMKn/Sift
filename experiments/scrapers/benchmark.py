"""Orquestra as rodadas: perfil x workers x cache (frio e quente) e gera os relatórios."""

import json
from pathlib import Path
from typing import Any

from .amostra import PERFIS, Candidato
from .rodada import ConfigRodada, gravar_por_site, rodada_isolada
from .termos import PADROES_PADRAO, PadroesTermos

WORKERS_PADRAO = (1, 2, 4)
META_PADRAO = 25
ESQUEMA = 2


def executar_benchmark(
    candidatos: list[Candidato],
    gabarito: dict[str, dict[str, list[str]]] | None,
    porta: int | None,
    saida: Path,
    workers: tuple[int, ...] = WORKERS_PADRAO,
    meta: int = META_PADRAO,
    padroes_termos: PadroesTermos = PADROES_PADRAO,
    rodada=rodada_isolada,
    avisar=lambda _mensagem: None,
) -> dict[str, Any]:
    """Roda todas as rodadas em sequência e devolve o relatório agregado (só por perfil).

    A pasta `saida` já foi validada (nova ou vazia). Os resultados por site vão para
    `saida/por-site.jsonl`; o relatório devolvido não traz URL nem host.
    """
    saida.mkdir(parents=True, exist_ok=True)
    por_site = saida / "por-site.jsonl"
    linhas: list[dict[str, Any]] = []
    limitador: dict[str, dict[str, float]] = {}
    perfis = [p for p in PERFIS if any(c.perfil == p for c in candidatos)]
    for perfil in perfis:
        do_perfil = [c for c in candidatos if c.perfil == perfil]
        for numero in workers:
            for estado in ("frio", "quente"):
                cfg = ConfigRodada(
                    perfil,
                    numero,
                    estado,
                    do_perfil,
                    gabarito,
                    porta,
                    saida / "cache" / f"{perfil}-w{numero}",
                    saida / "rodadas" / f"{perfil}-w{numero}-{estado}",
                    limitador,
                    meta,
                    padroes_termos,
                )
                resultado = rodada(cfg)
                limitador = resultado["limitador"]
                gravar_por_site(
                    por_site, cfg, resultado["sites"], resultado["substituicoes"]
                )
                linhas.append(resultado["resumo"])
                avisar(
                    f"rodada {perfil} workers={numero} cache={estado}: {resultado['resumo']['candidatos']} candidatos"
                )
    relatorio = {
        "versao_esquema": ESQUEMA,
        "meta_por_perfil": meta,
        "workers": list(workers),
        "perfis_sem_candidatos": [p for p in PERFIS if p not in perfis],
        "linhas": linhas,
    }
    (saida / "relatorio.json").write_text(
        json.dumps(relatorio, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (saida / "relatorio.md").write_text(relatorio_markdown(relatorio), encoding="utf-8")
    return relatorio


def _formatar(valor: object) -> str:
    if valor is None:
        return "—"
    if isinstance(valor, float):
        return f"{valor:.4f}".rstrip("0").rstrip(".")
    return str(valor)


COLUNAS = (
    ("perfil", "Perfil"),
    ("workers", "Workers"),
    ("cache", "Cache"),
    ("meta", "Meta"),
    ("candidatos", "Cand."),
    ("medidos", "Medidos"),
    ("coletados", "Coletados"),
    ("nao_testaveis", "Não testáveis"),
    ("falhas", "Falhas"),
    ("substituidos", "Substituídos"),
    ("deficit", "Déficit"),
    ("termos_nao_localizados", "Termos não localizados"),
    ("requisicoes", "Req."),
    ("bytes_rede", "Bytes rede"),
    ("bytes_cache", "Bytes cache"),
    ("cpu_s", "CPU (s)"),
    ("rss_pico_kb", "RSS pico (KiB)"),
    ("disco_bytes", "Disco (B)"),
    ("duracao_s", "Duração (s)"),
    ("p50_s", "p50 (s)"),
    ("p95_s", "p95 (s)"),
    ("precisao", "Precisão"),
    ("cobertura", "Cobertura"),
)


def relatorio_markdown(relatorio: dict[str, Any]) -> str:
    cabecalho = "| " + " | ".join(titulo for _, titulo in COLUNAS) + " |"
    separador = "|" + "---|" * len(COLUNAS)
    corpo = [
        "| " + " | ".join(_formatar(linha.get(chave)) for chave, _ in COLUNAS) + " |"
        for linha in relatorio["linhas"]
    ]
    texto = [
        "# Benchmark de coleta — métricas agregadas por perfil",
        "",
        cabecalho,
        separador,
        *corpo,
        "",
        "Sites pulados pela regra de coleta, por perfil e motivo "
        "(cache frio, primeira contagem de workers):",
        "",
        *_pulados_por_perfil(relatorio),
    ]
    sem = relatorio["perfis_sem_candidatos"]
    texto += [
        "",
        "Perfis sem candidatos na amostra: " + (", ".join(sem) if sem else "nenhum"),
        "",
    ]
    return "\n".join(texto)


def _pulados_por_perfil(relatorio: dict[str, Any]) -> list[str]:
    """Contagens por motivo; nenhuma URL nem nome de site."""
    linhas: list[str] = []
    for linha in relatorio["linhas"]:
        if linha["cache"] != "frio" or linha["workers"] != relatorio["workers"][0]:
            continue
        pulados = ", ".join(f"`{m}`: {q}" for m, q in linha["pulados"].items())
        linhas.append(f"- {linha['perfil']}: {pulados or 'nenhum'}")
    return linhas
