"""seed.py — Carga idempotente dos dados de referência (ADR 0003, .scratch/banco-de-dados/spec.md)."""

import csv
from pathlib import Path


def _lote(conn, tipo: str, descricao: str):
    return conn.execute(
        "INSERT INTO lote (tipo, descricao) VALUES (%s, %s) "
        "ON CONFLICT (tipo, descricao) DO UPDATE SET tipo = EXCLUDED.tipo RETURNING id",
        (tipo, descricao),
    ).fetchone()[0]


def seed_kit(conn, caminho_csv) -> int:
    """Cria o lote `planilha_kit` e uma entrada por linha, preservando `id` e `url_bruta`."""
    caminho_csv = Path(caminho_csv)
    with open(caminho_csv, encoding="utf-8-sig") as f:
        linhas = list(csv.DictReader(f))
    with conn.transaction():
        lote_id = _lote(conn, "planilha_kit", caminho_csv.name)
        for i, row in enumerate(linhas, 1):
            conn.execute(
                "INSERT INTO entrada (lote_id, id_origem, url_bruta, origem) VALUES (%s, %s, %s, 'planilha') "
                "ON CONFLICT (lote_id, id_origem) DO NOTHING",
                (
                    lote_id,
                    (row.get("id") or "").strip() or str(i),
                    row.get("url_bruta") or "",
                ),
            )
    return len(linhas)


def seed_produtos(conn, caminho_csv) -> int:
    """Carrega os produtos avaliáveis do fit (upsert por nome). Os critérios vão para `matriz`."""
    from psycopg.types.json import Jsonb

    with open(caminho_csv, encoding="utf-8-sig") as f:
        linhas = list(csv.DictReader(f))
    with conn.transaction():
        for row in linhas:
            celulas = ((row.get(f"criterio_{n}") or "").strip() for n in range(1, 11))
            criterios = [texto for texto in celulas if texto]
            if not criterios:
                raise ValueError(f"{row['produto']!r}: sem critério (criterio_1 a 10).")
            conn.execute(
                "INSERT INTO produto (nome, card_kit, descricao, matriz, versao_matriz) VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (nome) DO UPDATE SET card_kit = EXCLUDED.card_kit, descricao = EXCLUDED.descricao, "
                "matriz = EXCLUDED.matriz, versao_matriz = EXCLUDED.versao_matriz",
                (
                    row["produto"],
                    row.get("categoria", row.get("card_kit")),
                    row.get("descricao", row.get("descricao_card")),
                    Jsonb({"criterios": criterios}),
                    row["versao_matriz"],
                ),
            )
    return len(linhas)


def seed_revisores(conn, caminho_csv) -> int:
    """Lista fixa de revisores do HIL (coluna `nome`)."""
    with open(caminho_csv, encoding="utf-8-sig") as f:
        nomes = [
            r["nome"].strip() for r in csv.DictReader(f) if r.get("nome", "").strip()
        ]
    with conn.transaction():
        for nome in nomes:
            conn.execute(
                "INSERT INTO revisor (nome) VALUES (%s) ON CONFLICT (nome) DO NOTHING",
                (nome,),
            )
    return len(nomes)


def parceiro_por_dominio(conn, dominio: str):
    from raio_x.db.importar import _parceiro, chave_parceiro

    chave = chave_parceiro(dominio)
    if not chave:
        raise ValueError(f"Domínio inválido no CSV de HIL: {dominio!r}")
    return _parceiro(conn, chave)


def _ler(caminho):
    if not caminho or not Path(caminho).exists():
        return []
    with open(caminho, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


# Data dd/mm/aaaa à meia-noite de Brasília. Offset fixo (sem horário de verão desde 2019): não depende
# da base de fusos do servidor, que falta no Postgres embutido do Windows.
_DATA_BR = "to_timestamp(%s, 'DD/MM/YYYY')::timestamp AT TIME ZONE INTERVAL '-03:00'"


def seed_hil(conn, aprovacoes, evidencias) -> int:
    """Carrega os CSVs de HIL como decisões por parceiro × guardrail.

    aprovacoes_hitl.csv -> decisão `aprovar`, válida por `validade_dias` (padrão 90), revisor da lista fixa.
    evidencias_hitl.csv -> decisão `sinalizar`: falha observada por pessoa, sempre força HIL.
    """
    revisores = {n: i for i, n in conn.execute("SELECT id, nome FROM revisor")}
    total = 0
    with conn.transaction():
        for row in _ler(aprovacoes):
            analista = row["analista"].strip()
            if analista not in revisores:
                raise ValueError(
                    f"Analista '{analista}' não está na lista de revisores"
                )
            conn.execute(
                "INSERT INTO decisao_hil (escopo, parceiro_id, guardrail, decisao, evidencia_texto, revisor_id, "  # noqa: S608 — só interpola a expressão SQL fixa _DATA_BR; dados parametrizados.
                f"decidido_em, valida_ate) VALUES ('parceiro_guardrail', %s, %s, 'aprovar', %s, %s, {_DATA_BR}, "
                f"{_DATA_BR} + make_interval(days => %s)) ON CONFLICT DO NOTHING",
                (
                    parceiro_por_dominio(conn, row["dominio"]),
                    row["guardrail"],
                    row.get("evidencia"),
                    revisores[analista],
                    row["data"],
                    row["data"],
                    int(row.get("validade_dias") or 90),
                ),
            )
            total += 1
        for row in _ler(evidencias):
            conn.execute(
                "INSERT INTO decisao_hil (escopo, parceiro_id, guardrail, decisao, evidencia_texto, fonte, decidido_em) "  # noqa: S608 — só interpola a expressão SQL fixa _DATA_BR; dados parametrizados.
                f"VALUES ('parceiro_guardrail', %s, %s, 'sinalizar', %s, %s, {_DATA_BR}) ON CONFLICT DO NOTHING",
                (
                    parceiro_por_dominio(conn, row["dominio"]),
                    row["guardrail"],
                    row.get("evidencia"),
                    row.get("fonte"),
                    row["data"],
                ),
            )
            total += 1
    return total
