"""importar.py — Carrega o resultado.json do pipeline no Postgres (ADR 0003).

O importador é o único escritor das tabelas do pipeline. Cada registro vira uma execução
identificada por (rodada_id, entrada). Reimportar a mesma rodada substitui o retrato daquela
execução, sem duplicar. Uma rodada nova cria uma execução nova, e a entrada passa a apontar para ela.
"""

import hashlib
from pathlib import Path
from urllib.parse import urlsplit

from psycopg.types.json import Jsonb

from raio_x.arquivos import ler_json_resultado
from raio_x.guardrails_url import DOMINIOS_SOCIAIS
from raio_x.liberacao import TAG_PENDENTE

# Vocabulários crus dos módulos -> decisão canônica (ADR 0003).
DECISAO_CANONICA = {
    "APROVADA": "aprovada",
    "REVISAR": "hil",
    "HITL": "hil",
    "BLOQUEADA": "bloqueada",
    "DUPLICADA": "duplicada",
}


def _sha(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _lote(conn, tipo, descricao):
    return conn.execute(
        "INSERT INTO lote (tipo, descricao) VALUES (%s, %s) "
        "ON CONFLICT (tipo, descricao) DO UPDATE SET tipo = EXCLUDED.tipo RETURNING id",
        (tipo, descricao),
    ).fetchone()[0]


def _entrada(conn, lote_id, reg, origem):
    return conn.execute(
        "INSERT INTO entrada (lote_id, id_origem, url_bruta, origem) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (lote_id, id_origem) DO UPDATE SET url_bruta = entrada.url_bruta RETURNING id",
        (lote_id, str(reg["id"]), reg["url_bruta"], origem),
    ).fetchone()[0]


def chave_parceiro(url: str | None):
    """(dominio, plataforma, handle). Perfil social: plataforma + handle; loja: domínio sem www."""
    if not url:
        return None
    try:
        partes = urlsplit(url if "://" in url else f"https://{url}")
        _ = partes.port  # porta inválida também é URL que não se interpreta
    except ValueError:
        return None
    host = (partes.hostname or "").lower().removeprefix("www.")
    if not host:
        return None
    if host in DOMINIOS_SOCIAIS:
        handle = next((p for p in partes.path.split("/") if p), "").lstrip("@").lower()
        return (None, host, handle) if handle else None
    return (host, None, None)


def _parceiro(conn, chave):
    dominio, plataforma, handle = chave
    if dominio:
        sql = (
            "INSERT INTO parceiro (dominio_normalizado) VALUES (%s) ON CONFLICT (dominio_normalizado) "
            "WHERE dominio_normalizado IS NOT NULL DO UPDATE SET nome = parceiro.nome RETURNING id"
        )
        return conn.execute(sql, (dominio,)).fetchone()[0]
    sql = (
        "INSERT INTO parceiro (plataforma, handle_vendedor) VALUES (%s, %s) ON CONFLICT (plataforma, handle_vendedor) "
        "WHERE handle_vendedor IS NOT NULL DO UPDATE SET nome = parceiro.nome RETURNING id"
    )
    return conn.execute(sql, (plataforma, handle)).fetchone()[0]


def _markdown(pasta: Path, coleta: dict):
    arquivo = (coleta.get("evidencia") or {}).get("arquivo")
    if not arquivo or not (pasta / arquivo).exists():
        return None
    return (pasta / arquivo).read_text(encoding="utf-8")


def _execucao(conn, entrada_id, rodada, markdown):
    return conn.execute(
        "INSERT INTO execucao (entrada_id, rodada_id, iniciada_em, versao_codigo, markdown, markdown_sha256) "
        "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (rodada_id, entrada_id) DO UPDATE SET "
        "markdown = EXCLUDED.markdown, markdown_sha256 = EXCLUDED.markdown_sha256, importada_em = now() "
        "RETURNING id",
        (
            entrada_id,
            rodada["rodada_id"],
            rodada["iniciada_em"],
            rodada.get("versao_codigo"),
            markdown,
            _sha(markdown) if markdown is not None else None,
        ),
    ).fetchone()[0]


def _limpar(conn, execucao_id):
    """Apaga o retrato anterior da mesma execução (reimportação da mesma rodada)."""
    conn.execute(
        "DELETE FROM avaliacao_dimensao_evidencia WHERE avaliacao_id IN "
        "(SELECT id FROM avaliacao_dimensao WHERE execucao_id = %s)",
        (execucao_id,),
    )
    conn.execute(
        "DELETE FROM achado_evidencia WHERE achado_id IN "
        "(SELECT id FROM achado WHERE execucao_id = %s)",
        (execucao_id,),
    )
    for tabela in (
        "pendencia",
        "achado",
        "avaliacao_dimensao",
        "evidencia",
        "etapa",
        "liberacao",
    ):
        conn.execute(
            f"DELETE FROM {tabela} WHERE execucao_id = %s",  # noqa: S608 — tabela da lista literal acima; ID parametrizado.
            (execucao_id,),
        )


def _etapa(conn, execucao_id, tipo, payload, status_cru=None, modelo=None):
    conn.execute(
        "INSERT INTO etapa (execucao_id, tipo, status_cru, decisao, modelo, payload) VALUES (%s, %s, %s, %s, %s, %s)",
        (
            execucao_id,
            tipo,
            status_cru,
            DECISAO_CANONICA.get(status_cru),
            modelo,
            Jsonb(payload),
        ),
    )


def _evidencia(conn, execucao_id, fonte_url, trecho, coletado_em, natureza="observado"):
    """Upsert por (execução, fonte, sha256 do trecho): a mesma prova é uma linha só."""
    return conn.execute(
        "INSERT INTO evidencia (execucao_id, fonte_url, trecho, trecho_sha256, coletado_em, natureza) "
        "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (execucao_id, fonte_url, trecho_sha256) "
        "DO UPDATE SET trecho = EXCLUDED.trecho RETURNING id",
        (execucao_id, fonte_url, trecho, _sha(trecho), coletado_em, natureza),
    ).fetchone()[0]


def _status_dimensao(av: dict) -> str:
    if av.get("aprovada") is True:
        return "liberada"
    return "nao_validada" if av.get("motivo") == TAG_PENDENTE else "pendente"


def _avaliacoes(conn, execucao_id, dimensoes: dict, fonte_url, coletado_em):
    for dim, av in dimensoes.items():
        av = av or {}
        avaliacao_id = conn.execute(
            "INSERT INTO avaliacao_dimensao (execucao_id, dimensao, origem, status, motivo) "
            "VALUES (%s, %s, 'llm', %s, %s) RETURNING id",
            (execucao_id, dim, _status_dimensao(av), av.get("motivo") or None),
        ).fetchone()[0]
        for ev in av.get("evidencias") or []:
            evidencia_id = _evidencia(
                conn,
                execucao_id,
                fonte_url,
                ev["trecho"],
                coletado_em,
                ev.get("tipo") or "observado",
            )
            conn.execute(
                "INSERT INTO avaliacao_dimensao_evidencia VALUES (%s, %s) ON CONFLICT DO NOTHING",
                (avaliacao_id, evidencia_id),
            )


def _achado(
    conn,
    execucao_id,
    tipo,
    texto,
    trechos,
    fonte_url,
    coletado_em,
    origem,
    dimensao="risco",
):
    achado_id = conn.execute(
        "INSERT INTO achado (execucao_id, tipo, dimensao, texto, origem) VALUES (%s, %s, %s, %s, %s) RETURNING id",
        (execucao_id, tipo, dimensao, texto, origem),
    ).fetchone()[0]
    for trecho in trechos or []:
        evidencia_id = _evidencia(conn, execucao_id, fonte_url, trecho, coletado_em)
        conn.execute(
            "INSERT INTO achado_evidencia VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (achado_id, evidencia_id),
        )


def _achados(conn, execucao_id, veredito: dict, fonte_url, coletado_em):
    for div in (veredito.get("consistencia") or {}).get("divergencias") or []:
        _achado(
            conn,
            execucao_id,
            "divergencia",
            f"{div['campo']}: {div['descricao']}",
            div.get("trechos"),
            fonte_url,
            coletado_em,
            "verificacao",
        )
    hostil = veredito.get("conteudo_hostil") or {}
    if hostil.get("detectado"):
        _achado(
            conn,
            execucao_id,
            "conteudo_hostil",
            "Conteúdo hostil detectado pela verificação",
            hostil.get("trechos"),
            fonte_url,
            coletado_em,
            "verificacao",
        )


def _pendencias(conn, execucao_id, reg: dict):
    """Origem: guardrail (linha não chegou à verificação), verificacao (dimensão reprovada) ou trava."""
    da_liberacao = (reg.get("liberacao") or {}).get("pendencias") or []
    origem_liberacao = "verificacao" if reg.get("verificacao") else "guardrail"
    for p in reg.get("pendencias") or []:
        conn.execute(
            "INSERT INTO pendencia (execucao_id, dimensao, motivo, origem) VALUES (%s, %s, %s, %s)",
            (
                execucao_id,
                p.get("dimensao"),
                p.get("motivo") or "sem motivo",
                origem_liberacao if p in da_liberacao else "trava",
            ),
        )


def importar_registro(conn, reg: dict, pasta: Path, lote_id, origem="planilha"):
    coleta = reg.get("coleta") or reg
    rodada = reg.get("rodada") or coleta.get("rodada")
    if not rodada:
        raise ValueError(
            f"Registro {reg.get('id')} sem carimbo de rodada: rode o pipeline atual"
        )

    entrada_id = _entrada(conn, lote_id, reg, origem)
    chave = chave_parceiro(coleta.get("url_limpa") or reg.get("url_bruta"))
    if chave:
        conn.execute(
            "UPDATE entrada SET parceiro_id = %s WHERE id = %s",
            (_parceiro(conn, chave), entrada_id),
        )
    execucao_id = _execucao(conn, entrada_id, rodada, _markdown(pasta, coleta))
    _limpar(conn, execucao_id)

    _etapa(
        conn,
        execucao_id,
        "guardrails_url",
        {
            "motivos": coleta.get("guardrail_motivos"),
            "url_limpa": coleta.get("url_limpa"),
        },
        status_cru=coleta.get("decisao_guardrail"),
    )
    _etapa(conn, execucao_id, "coleta", coleta, status_cru=coleta.get("status_coleta"))
    if reg.get("guardrails_crawl") is not None:
        _etapa(conn, execucao_id, "guardrails_crawl", reg["guardrails_crawl"])
    if reg.get("verificacao") is not None:
        _etapa(
            conn,
            execucao_id,
            "verificacao",
            reg["verificacao"],
            modelo=rodada.get("modelo_verificacao"),
        )
    lib = reg.get("liberacao")
    veredito = reg.get("verificacao") or {}
    fonte_url = (
        veredito.get("fonte")
        or (coleta.get("evidencia") or {}).get("fonte")
        or coleta.get("url_limpa")
    )
    coletado_em = coleta.get("coletado_em") or rodada["iniciada_em"]
    if lib is not None:
        _avaliacoes(
            conn,
            execucao_id,
            veredito.get("dimensoes") or lib.get("dimensoes") or {},
            fonte_url,
            coletado_em,
        )
        _etapa(conn, execucao_id, "liberacao", lib)
        conn.execute(
            "INSERT INTO liberacao (execucao_id, liberadas, chamar_ia) VALUES (%s, %s, %s)",
            (execucao_id, lib.get("liberadas") or [], bool(lib.get("chamar_ia"))),
        )

    _achados(conn, execucao_id, veredito, fonte_url, coletado_em)
    _pendencias(conn, execucao_id, reg)
    conn.execute(
        "UPDATE entrada SET execucao_vigente_id = %s WHERE id = %s",
        (execucao_id, entrada_id),
    )
    return execucao_id


def importar_pasta(
    conn, pasta, lote=("planilha_kit", "urls_exemplo.csv"), origem="planilha"
) -> int:
    """Importa `pasta/resultado.json`. `lote` = (tipo, descrição). Devolve o número de registros."""
    pasta = Path(pasta)
    registros = ler_json_resultado(pasta / "resultado.json")
    with conn.transaction():
        lote_id = _lote(conn, *lote)
        for reg in registros:
            importar_registro(conn, reg, pasta, lote_id, origem)
    return len(registros)
