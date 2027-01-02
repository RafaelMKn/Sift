"""pipeline.py — Orquestra coleta -> guardrails de crawl -> verificação de evidência -> liberação.

Etapas:
    coletar_csv     planilha (id, url_bruta) -> G1-G6 (guardrails_url) -> buscador do conector de site e 404 (coleta)
                    -> saida/resultado.json + saida/md/NNN.md            (sem LLM)
                       + saida/md/pagina-*.txt: páginas do site além da inicial, sem contatos
    verificar_pasta saida/ -> G19-G21 (guardrails_crawl.analisar_conteudo) sobre o .md
                    -> verificação de evidência (LLM, ADR 0001) -> decidir_liberacao
                    -> análise (LLM: tipo_negocio, potencial 0-100, segmento/porte e fit por produto,
                       só com dimensão liberada; raio_x.analise)
                    -> regrava saida/resultado.json com as seções do contrato
    analisar_pasta  só a etapa de análise sobre um resultado.json já verificado

Só linhas com status de coleta `ok` ou `recuperada_pela_raiz` e sem sinal de erro (G19)
chegam ao LLM. As demais vão para HIL com o motivo da coleta.
"""

import csv
import uuid
from datetime import datetime, UTC
from functools import partial
from pathlib import Path

import raio_x

from raio_x.coleta import (
    coletar_isolada,
    gravar_paginas_extras,
    remover_paginas_antigas,
)
from raio_x.contatos import extrair_contatos
from raio_x.guardrails_crawl import analisar_conteudo
from raio_x.guardrails_url import avaliar_lote
from raio_x.liberacao import DIMENSOES, decidir_liberacao
from raio_x.portfolio import Portfolio
from raio_x.provedores_ia import ConfigIA
from raio_x.arquivos import (
    conferir_resultado_gravavel,
    gravar_json_resultado,
    ler_json_resultado,
)
from raio_x.observabilidade import etapa, etapa_medida, rodada_medida

STATUS_VERIFICAVEIS = {"ok", "recuperada_pela_raiz"}


# ------------------------------------------------------------------ coleta
def ler_planilha(caminho) -> list[dict]:
    with open(caminho, encoding="utf-8-sig") as f:
        return [
            {
                "id": (row.get("id") or "").strip(),
                "url_bruta": row.get("url_bruta") or "",
            }
            for row in csv.DictReader(f)
        ]


def _nome_md(id_) -> str:
    # Só dígitos ASCII viram número (#206): `²` quebraria `int()` e um dígito de outro sistema
    # colidiria com o id ASCII de mesmo valor; esses ids seguem o caminho do id não numérico.
    texto = str(id_)
    return (
        f"{int(texto):03d}.md" if texto.isascii() and texto.isdigit() else f"{id_}.md"
    )


def coletar_csv(caminho_csv, pasta, buscar) -> list[dict]:
    """Coleta todas as linhas da planilha preservando `id` e `url_bruta` originais."""
    # Recusa antes da rede: a coleta não sobrescreve resultado de versão futura (#5).
    conferir_resultado_gravavel(Path(pasta) / "resultado.json")
    rodada = nova_rodada()
    with rodada_medida(pasta, rodada["rodada_id"]):
        linhas = ler_planilha(caminho_csv)
        with etapa("guardrails_url"):
            itens = avaliar_lote([linha["url_bruta"] for linha in linhas])
        for i, (item, linha) in enumerate(zip(itens, linhas, strict=False), 1):
            item["id"] = linha["id"] or str(i)
            item["url_bruta"] = linha["url_bruta"]
        registros = [
            {**coletar_isolada(item, buscar), "rodada": rodada} for item in itens
        ]
        salvar_coleta(registros, Path(pasta))
    return registros


def nova_rodada() -> dict:
    """Carimbo da rodada (ADR 0003): o importador faz upsert por (rodada_id, entrada)."""
    return {
        "rodada_id": str(uuid.uuid4()),
        "iniciada_em": datetime.now(UTC).isoformat(timespec="seconds"),
        "versao_codigo": raio_x.__version__,
    }


def _rodada_id(registros: list[dict]) -> str | None:
    """`rodada_id` carimbado na coleta (primeiro registro que o tiver); `None` em saída legada."""
    for reg in registros:
        rodada = reg.get("rodada") or reg.get("coleta", {}).get("rodada") or {}
        if rodada.get("rodada_id"):
            return rodada["rodada_id"]
    return None


def salvar_coleta(registros: list[dict], pasta: Path) -> None:
    conferir_resultado_gravavel(pasta / "resultado.json")  # antes de tocar em md/
    (pasta / "md").mkdir(parents=True, exist_ok=True)
    for r in registros:
        ev = r.get("evidencia")
        if ev and "markdown" in ev:
            nome = f"md/{_nome_md(r['id'])}"
            (pasta / nome).write_text(ev.pop("markdown") or "", encoding="utf-8")
            ev["arquivo"] = nome
        gravar_paginas_extras(pasta, r)
    _gravar(pasta / "resultado.json", registros)
    remover_paginas_antigas(pasta, registros)


# ------------------------------------------------------------ verificação
def _pendentes(motivo: str) -> dict:
    return {d: {"aprovada": False, "motivo": motivo} for d in DIMENSOES}


@etapa_medida("verificacao")
def verificar_registro(
    reg: dict, pasta: Path, verificar_fn, modelo: str | None = None
) -> dict:
    coleta = reg.get(
        "coleta", reg
    )  # aceita resultado.json já verificado (reprocessamento)
    base = {"id": coleta["id"], "url_bruta": coleta["url_bruta"]}
    sinais, veredito, contatos = None, None, None
    ev = coleta.get("evidencia") or {}

    if coleta.get("status_coleta") not in STATUS_VERIFICAVEIS or not ev.get("arquivo"):
        motivo = (
            coleta.get("pendencia")
            or f"Coleta sem evidência ({coleta.get('status_coleta')})"
        )
        dimensoes = _pendentes(motivo)
    else:
        texto = (pasta / ev["arquivo"]).read_text(encoding="utf-8")
        contatos = extrair_contatos(texto)
        sinais, limpo = analisar_conteudo(texto)
        if sinais["sinais_erro"]:
            dimensoes = _pendentes(
                f"G19: página inválida ({', '.join(sinais['sinais_erro'])})"
            )
        else:
            veredito = verificar_fn(
                {
                    **base,
                    "fonte": ev.get("fonte"),
                    "url_limpa": coleta.get("url_limpa"),
                    "url_final": ev.get("fonte"),
                    "tentativas": coleta.get("tentativas", []),
                    "markdown": limpo,
                    "guardrails_crawl": sinais,
                }
            )
            dimensoes = veredito["dimensoes"]

    liberacao = decidir_liberacao({**base, "dimensoes": dimensoes})
    rodada = {
        **(reg.get("rodada") or coleta.get("rodada") or {}),
        "modelo_verificacao": modelo,
    }
    extras = [
        p
        for p in (veredito or {}).get("pendencias", [])
        if p not in liberacao["pendencias"]
    ]
    return {
        **base,
        "rodada": rodada,
        "coleta": coleta,
        "guardrails_crawl": sinais,
        "contatos": contatos,
        "verificacao": veredito,
        "liberacao": liberacao,
        "pendencias": liberacao["pendencias"] + extras,
        "hil": liberacao["hil"] or bool((veredito or {}).get("hil")) or bool(extras),
    }


def verificar_pasta(pasta, verificar_fn=None, analisar_fn=None) -> list[dict]:
    """Verifica (e analisa) todas as linhas de `pasta/resultado.json` e regrava o arquivo.

    Sem funções injetadas, roda a verificação e a análise reais (LLM). Com `verificar_fn`
    injetada e sem `analisar_fn`, a análise é pulada (testes e execuções parciais não chamam a API).
    Quando há análise, ela usa o portfólio ativo da saída lido no início da execução.
    """
    pasta = Path(pasta)
    cfg = ConfigIA(pasta).ler()
    provedor = cfg["provedor_ativo"]
    modelo_verificacao = cfg["modelos"][provedor]["verificacao"]
    modelo_analise = cfg["modelos"][provedor]["analise"]
    if verificar_fn is None:
        from raio_x.verificacao_evidencia import verificar

        verificar_fn = partial(
            verificar, provedor=provedor, modelo=modelo_verificacao, host=None
        )
        if analisar_fn is None:
            from raio_x.analise import analisar

            analisar_fn = partial(
                analisar, provedor=provedor, modelo=modelo_analise, host=None
            )
    registros = ler_json_resultado(pasta / "resultado.json")
    produtos = Portfolio(pasta).produtos_ativos() if analisar_fn is not None else None
    with rodada_medida(pasta, _rodada_id(registros)):
        resultados = [
            verificar_registro(r, pasta, verificar_fn, modelo_verificacao)
            for r in registros
        ]
        if analisar_fn is not None:
            resultados = [
                analisar_registro(r, pasta, analisar_fn, produtos=produtos)
                for r in resultados
            ]
        _gravar(pasta / "resultado.json", resultados)
    return resultados


# ---------------------------------------------------------------- análise
def _paginas_extras_gravadas(ev: dict, pasta: Path) -> list[dict]:
    """Texto das páginas extras do registro, na ordem gravada; a que não dá para ler fica fora."""
    raiz = Path(pasta).resolve()
    paginas = []
    for pagina in ev.get("paginas") or []:
        arquivo = pagina.get("arquivo")
        if not isinstance(arquivo, str) or not arquivo:
            continue
        try:
            caminho = (raiz / arquivo).resolve()
            if not caminho.is_relative_to(raiz):
                continue
            texto = caminho.read_text(encoding="utf-8")
        except (OSError, ValueError, RuntimeError):  # RuntimeError: atalho em círculo
            continue
        _, limpo = analisar_conteudo(texto)
        if limpo.strip():
            paginas.append({"fonte": pagina.get("fonte"), "markdown": limpo})
    return paginas


def _dominio(url: str | None) -> str | None:
    if not url:
        return None
    from urllib.parse import urlparse

    host = (urlparse(url if "://" in url else f"https://{url}").hostname or "").lower()
    return host.removeprefix("www.") or None


@etapa_medida("analise")
def analisar_registro(
    reg: dict, pasta: Path, analisar_fn, produtos: list[dict] | None = None
) -> dict:
    """Tipo de negócio, potencial, segmento/porte e fit por produto (raio_x.analise) para um registro já verificado.

    Só roda com pelo menos uma dimensão liberada; senão grava `analise` e `fit` nulos.
    Sem um snapshot fornecido em `produtos`, lê o portfólio ativo de `pasta`.
    """
    lib = reg.get("liberacao") or {}
    coleta = reg.get("coleta", reg)
    ev = coleta.get("evidencia") or {}
    if not lib.get("liberadas") or not ev.get("arquivo"):
        return {**reg, "analise": None, "fit": None}
    _, limpo = analisar_conteudo(
        (Path(pasta) / ev["arquivo"]).read_text(encoding="utf-8")
    )
    if produtos is None:
        produtos = Portfolio(pasta).produtos_ativos()
    liberadas = {
        d: [
            e.get("trecho", "")
            for e in (lib["dimensoes"].get(d) or {}).get("evidencias", [])
        ]
        for d in lib["liberadas"]
    }
    fonte = ev.get("fonte") or coleta.get("url_limpa")
    verificacao = reg.get("verificacao") or {}
    entrada = {
        "id": reg.get("id"),
        "url_bruta": reg.get("url_bruta"),
        "fonte": fonte,
        "dominio": _dominio(fonte or coleta.get("url_bruta")),
        "tipo_negocio": verificacao.get("tipo_negocio"),
        "markdown": limpo,
        "dimensoes_liberadas": liberadas,
        "produtos": produtos,
    }
    extras = _paginas_extras_gravadas(ev, pasta)
    if extras:
        # A inicial vem primeiro; sem extras, a entrada é a de sempre.
        entrada["paginas"] = [{"fonte": fonte, "markdown": limpo}, *extras]
    saida = analisar_fn(entrada)
    return {**reg, "analise": saida.get("analise"), "fit": saida.get("fit")}


def analisar_pasta(pasta, analisar_fn=None) -> list[dict]:
    """Reanalisa `pasta/resultado.json` com um único snapshot do portfólio ativo da saída."""
    pasta = Path(pasta)
    if analisar_fn is None:
        from raio_x.analise import analisar

        cfg = ConfigIA(pasta).ler()
        provedor = cfg["provedor_ativo"]
        modelo_analise = cfg["modelos"][provedor]["analise"]
        analisar_fn = partial(
            analisar, provedor=provedor, modelo=modelo_analise, host=None
        )
    registros = ler_json_resultado(pasta / "resultado.json")
    produtos = Portfolio(pasta).produtos_ativos()
    with rodada_medida(pasta, _rodada_id(registros)):
        resultados = [
            analisar_registro(r, pasta, analisar_fn, produtos=produtos)
            for r in registros
        ]
        _gravar(pasta / "resultado.json", resultados)
    return resultados


def _gravar(caminho: Path, dados) -> None:
    """Grava `resultado.json` no envelope de esquema vigente (#5), de forma atômica."""
    gravar_json_resultado(caminho, dados)
