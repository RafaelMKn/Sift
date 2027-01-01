"""Esquema da migração do Beta (#104): migração 0002, só aditiva, com `workspace_id` em tudo.

Só dados sintéticos: ids, nomes e domínios reservados (RFC 2606).
"""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from raio_x.db import migracoes
from raio_x.db import sqlite as banco
from raio_x.db.sqlite import ArmazenamentoSqlite
from sinteticos import WS_A, WS_B

AGORA = "2026-12-01T12:00:00+00:00"
TABELAS_NOVAS = {
    "lote_legado",
    "oferta",
    "migracao_lead",
    "investigation_run",
    "registro_legado",
    "evidence",
}
TABELAS_0003 = {"work_item", "run_event"}
TABELAS_0004 = {"prospecting_run", "prospecting_candidate"}
TABELAS_0005 = {"grafo_no", "grafo_aresta", "grafo_acao", "grafo_descarte"}
TABELAS_0006 = {"lote", "lote_ativo"}
TABELAS_0007 = {"claim", "claim_evidence", "claim_evidence_ref", "claim_revision"}
TABELAS_0008 = {
    "orcamento",
    "orcamento_reserva",
    "orcamento_gasto",
    "orcamento_violacao",
    "orcamento_vez",
}
TABELAS_0009 = {"disjuntor_fonte"}
TABELAS_0010 = {"posse_orquestrador"}
TABELAS_0012 = {
    "oportunidade",
    "oportunidade_fit",
    "oportunidade_fit_evidencia",
    "oportunidade_proposicao",
    "oportunidade_claim",
    "oportunidade_claim_evidencia",
    "oportunidade_contraindicacao",
    "oportunidade_contraindicacao_claim",
    "oportunidade_vigencia",
    "briefing_versao",
}
TABELAS_0013 = {
    "icp",
    "icp_ativacao",
    "qualification_policy",
    "qualification_policy_ativacao",
    "qualification",
    "gate_result",
    "gate_result_claim",
    "gate_result_evidencia",
    "qualification_vigencia",
    "qualification_execucao",
}
TABELAS_0014 = {
    "lead_list",
    "list_membership",
    "list_membership_evento",
    "delivery_history",
    "contact_block",
}
TABELAS_0017 = {"chave_de_marca"}
TABELAS_0018 = {"confirmacao_de_site", "confirmacao_de_site_desfeita"}
TABELAS_0020 = {"exclusao_de_contato", "exclusao_de_contato_pagina"}
TABELAS_0021 = {"icp_historico", "icp_historico_linha", "icp_historico_proposta"}
TABELAS_0022 = {"oportunidade_fit_criterio"}
TABELAS_0015 = {
    "ranking_policy",
    "ranking_policy_ativacao",
    "ranking_result",
    "ranking_item",
    "ranking_vigencia",
}
TABELAS_0016 = {"export_run", "export_member", "export_member_campo"}
PASTA = Path(banco.__file__).parent / "migrations" / "sqlite" / "transacional"


def _tabelas(conexao):
    return {
        r[0]
        for r in conexao.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    }


def test_a_migracao_0002_cria_so_as_tabelas_autorizadas_e_nao_toca_no_0001(tmp_path):
    pasta_0001 = tmp_path / "so-0001"
    pasta_0001.mkdir()
    (pasta_0001 / "0001_fundacao.sql").write_text(
        (PASTA / "0001_fundacao.sql").read_text(encoding="utf-8"), encoding="utf-8"
    )
    conexao = sqlite3.connect(tmp_path / "x.db", isolation_level=None)
    banco.aplicar_migracoes(conexao, pasta_0001)
    tabelas_0001 = _tabelas(conexao)
    conexao.close()
    assert not tabelas_0001 & TABELAS_NOVAS
    arm = ArmazenamentoSqlite.abrir(tmp_path / "d")
    try:
        assert (
            _tabelas(arm.tx)
            == tabelas_0001
            | TABELAS_NOVAS
            | TABELAS_0003
            | TABELAS_0004
            | TABELAS_0005
            | TABELAS_0006
            | TABELAS_0007
            | TABELAS_0008
            | TABELAS_0009
            | TABELAS_0010
            | TABELAS_0012
            | TABELAS_0013
            | TABELAS_0014
            | TABELAS_0015
            | TABELAS_0016
            | TABELAS_0017
            | TABELAS_0018
            | TABELAS_0020
            | TABELAS_0021
            | TABELAS_0022
        )
        versoes = [
            r[0]
            for r in arm.tx.execute(
                "SELECT versao FROM schema_migracao ORDER BY versao"
            )
        ]
        assert versoes == [
            "0001_fundacao",
            "0002_migracao_beta",
            "0003_execucao_duravel",
            "0004_prospecting_run",
            "0005_grafo_de_pistas",
            "0006_lotes",
            "0007_evidencias",
            "0008_orcamento_compartilhado",
            "0009_disjuntor_por_fonte",
            "0010_posse_do_orquestrador",
            "0011_gatilhos_do_orcamento",
            "0012_oportunidades",
            "0013_qualificacao",
            "0014_listas",
            "0015_ranking",
            "0016_exportacoes",
            "0017_chave_de_marca",
            "0018_confirmacao_de_site",
            "0019_preparacao_por_empresa",
            "0020_exclusao_de_contato",
            "0021_icp_historico",
            "0022_escala_e_criterios_do_fit",
        ]
        assert arm.tx.execute(
            "SELECT checksum FROM schema_migracao WHERE versao = '0002_migracao_beta'"
        ).fetchone()[0] == migracoes.checksum(PASTA / "0002_migracao_beta.sql")
    finally:
        arm.fechar()


def test_banco_da_fundacao_recebe_o_0002_sem_perder_o_que_ja_tinha(tmp_path):
    pasta_0001 = tmp_path / "so-0001"
    pasta_0001.mkdir()
    (pasta_0001 / "0001_fundacao.sql").write_text(
        (PASTA / "0001_fundacao.sql").read_text(encoding="utf-8"), encoding="utf-8"
    )
    dados = tmp_path / "dados"
    dados.mkdir()
    conexao = sqlite3.connect(dados / "sift.sqlite3", isolation_level=None)
    banco.aplicar_migracoes(conexao, pasta_0001)
    conexao.execute(
        "INSERT INTO company (workspace_id, company_id, nome, cnpj_raiz, criado_em)"
        " VALUES (?, 'c-antiga', 'Empresa Exemplo', NULL, ?)",
        (WS_A, AGORA),
    )
    conexao.close()
    arm = ArmazenamentoSqlite.abrir(dados)
    try:
        assert arm.empresas.obter_company(WS_A, "c-antiga")["nome"] == "Empresa Exemplo"
        assert _tabelas(arm.tx) >= TABELAS_NOVAS
    finally:
        arm.fechar()


def test_toda_chave_estrangeira_das_tabelas_novas_leva_workspace_id_primeiro(servicos):
    tx = servicos.armazenamento.tx
    for tabela in sorted(TABELAS_NOVAS):
        agrupadas: dict[int, list[tuple[str, str]]] = {}
        for id_, _seq, _alvo, de, para, *_ in tx.execute(
            f"PRAGMA foreign_key_list({tabela})"  # noqa: S608 — nome fixo desta lista.
        ):
            agrupadas.setdefault(id_, []).append((de, para))
        for colunas in agrupadas.values():
            assert colunas[0] == ("workspace_id", "workspace_id"), tabela


def _lote(tx, ws=WS_A, lote_id="L20261201120000abcd", ativo=0):
    tx.execute(
        "INSERT INTO lote_legado (workspace_id, lote_id, registro, ativo, migrado_em)"
        " VALUES (?, ?, ?, ?, ?)",
        (ws, lote_id, json.dumps({"lote_id": lote_id}), ativo, AGORA),
    )


def _lead(servicos, ws=WS_A, origem="raiz", id_legado="1", tipo="raiz", lote_id=None):
    company_id = f"c-{ws}-{origem}-{id_legado}"
    servicos.empresas.registrar_company(ws, "Empresa Exemplo", company_id=company_id)
    servicos.armazenamento.tx.execute(
        "INSERT INTO migracao_lead (workspace_id, origem, id_legado, tipo_origem, lote_id,"
        " company_id, dominio_legado, arquivo_markdown, migrado_em)"
        " VALUES (?, ?, ?, ?, ?, ?, 'example.com', NULL, ?)",
        (ws, origem, id_legado, tipo, lote_id, company_id, AGORA),
    )
    return company_id


def test_so_um_lote_ativo_por_workspace_e_outro_workspace_tem_o_seu(servicos):
    tx = servicos.armazenamento.tx
    _lote(tx, lote_id="L20261201120000aaaa", ativo=1)
    _lote(tx, lote_id="L20261201120000bbbb", ativo=0)
    with pytest.raises(sqlite3.IntegrityError):
        _lote(tx, lote_id="L20261201120000cccc", ativo=1)
    _lote(tx, ws=WS_B, lote_id="L20261201120000aaaa", ativo=1)


def test_a_correspondencia_exige_company_do_mesmo_workspace_e_origem_coerente(servicos):
    tx = servicos.armazenamento.tx
    _lote(tx)
    servicos.empresas.registrar_company(WS_A, "Empresa Exemplo", company_id="c-1")
    insere = (
        "INSERT INTO migracao_lead (workspace_id, origem, id_legado, tipo_origem, lote_id,"
        " company_id, migrado_em) VALUES (?, ?, ?, ?, ?, ?, ?)"
    )
    # Company de outro Workspace não serve, mesmo com o mesmo company_id local.
    with pytest.raises(sqlite3.IntegrityError):
        tx.execute(insere, (WS_B, "raiz", "1", "raiz", None, "c-1", AGORA))
    # Lote exige lote_id; raiz e consulta não o têm.
    with pytest.raises(sqlite3.IntegrityError):
        tx.execute(
            insere, (WS_A, "L20261201120000abcd", "1", "lote", None, "c-1", AGORA)
        )
    with pytest.raises(sqlite3.IntegrityError):
        tx.execute(
            insere, (WS_A, "raiz", "1", "raiz", "L20261201120000abcd", "c-1", AGORA)
        )
    # lote_id inexistente no Workspace.
    with pytest.raises(sqlite3.IntegrityError):
        tx.execute(insere, (WS_A, "Lx", "1", "lote", "Lx", "c-1", AGORA))
    tx.execute(
        insere,
        (WS_A, "L20261201120000abcd", "1", "lote", "L20261201120000abcd", "c-1", AGORA),
    )


def test_mesmo_id_em_duas_origens_nao_colide_e_company_nao_se_repete(servicos):
    _lead(servicos, origem="raiz", id_legado="1")
    _lead(servicos, origem="Cconsulta0001", id_legado="1", tipo="consulta")
    _lead(servicos, ws=WS_B, origem="raiz", id_legado="1")
    with pytest.raises(sqlite3.IntegrityError):
        servicos.armazenamento.tx.execute(
            "INSERT INTO migracao_lead (workspace_id, origem, id_legado, tipo_origem,"
            " company_id, migrado_em) VALUES (?, 'raiz', '2', 'raiz', ?, ?)",
            (WS_A, f"c-{WS_A}-raiz-1", AGORA),
        )


def test_execucao_tem_chave_por_origem_id_e_rodada_com_rodada_nula_tratada_como_vazia(
    servicos,
):
    tx = servicos.armazenamento.tx
    _lead(servicos, id_legado="1")
    _lead(servicos, id_legado="2")
    insere = (
        "INSERT INTO investigation_run (workspace_id, investigation_run_id, estado,"
        " tipo_origem, origem, id_legado, rodada_id, migrado_em, criada_em)"
        " VALUES (?, ?, 'concluida', 'migrada', 'raiz', ?, ?, ?, ?)"
    )
    # Dois Leads da mesma rodada compartilham o rodada_id e se distinguem pelo id.
    tx.execute(insere, (WS_A, "r1", "1", "rodada-1", AGORA, AGORA))
    tx.execute(insere, (WS_A, "r2", "2", "rodada-1", AGORA, AGORA))
    # Uma rodada nova do mesmo Lead é outra execução.
    tx.execute(insere, (WS_A, "r3", "1", "rodada-2", AGORA, AGORA))
    # Mesma chave de novo: recusada.
    with pytest.raises(sqlite3.IntegrityError):
        tx.execute(insere, (WS_A, "r4", "1", "rodada-1", AGORA, AGORA))
    # Sem rodada: uma só por (origem, id), mesmo com NULL.
    tx.execute(insere, (WS_A, "r5", "2", None, AGORA, AGORA))
    with pytest.raises(sqlite3.IntegrityError):
        tx.execute(insere, (WS_A, "r6", "2", None, AGORA, AGORA))
    with pytest.raises(sqlite3.IntegrityError):
        tx.execute(insere, (WS_A, "r7", "1", "", AGORA, AGORA))  # rodada vazia não vale


def test_registro_legado_tem_uma_copia_por_rodada_e_a_rodada_nula_e_vazia(servicos):
    tx = servicos.armazenamento.tx
    _lead(servicos, id_legado="1")
    _lead(servicos, ws=WS_B, id_legado="1")
    insere = (
        "INSERT INTO registro_legado (workspace_id, origem, id_legado, rodada_id, registro,"
        " sha256, migrado_em) VALUES (?, 'raiz', '1', ?, ?, ?, ?)"
    )
    # Uma cópia por rodada do mesmo Lead, e a sem rodada (vazia) é mais uma.
    tx.execute(insere, (WS_A, "rodada-1", "{}", "a" * 64, AGORA))
    tx.execute(insere, (WS_A, "rodada-2", "[]", "b" * 64, AGORA))
    tx.execute(insere, (WS_A, "", "{}", "c" * 64, AGORA))
    # A mesma rodada de novo: recusada pela chave.
    with pytest.raises(sqlite3.IntegrityError):
        tx.execute(insere, (WS_A, "rodada-1", "{}", "a" * 64, AGORA))
    with pytest.raises(sqlite3.IntegrityError):
        tx.execute(insere, (WS_A, None, "{}", "d" * 64, AGORA))  # nulo não vale: é ''
    # Outro Workspace, mesma origem, id e rodada: outra linha.
    tx.execute(insere, (WS_B, "rodada-1", "{}", "a" * 64, AGORA))
    assert tx.execute("SELECT count(*) FROM registro_legado").fetchone()[0] == 4


def test_registro_legado_e_correspondencia_e_evidence_so_se_acrescentam(servicos):
    tx = servicos.armazenamento.tx
    _lead(servicos)
    tx.execute(
        "INSERT INTO registro_legado (workspace_id, origem, id_legado, rodada_id, registro, sha256,"
        " migrado_em) VALUES (?, 'raiz', '1', '', '{}', ?, ?)",
        (WS_A, "a" * 64, AGORA),
    )
    ocorrencia = _snapshot(servicos)
    tx.execute(
        "INSERT INTO evidence (workspace_id, evidence_id, snapshot_id, trecho, tipo,"
        " url_origem, coletado_em, registrado_em) VALUES (?, 'e1', ?, 'R$ 59,90', 'observado',"
        " 'https://example.com/', ?, ?)",
        (WS_A, ocorrencia, AGORA, AGORA),
    )
    alteracoes = (
        "UPDATE migracao_lead SET dominio_legado = 'outro.example' WHERE id_legado = '1'",
        "DELETE FROM migracao_lead WHERE id_legado = '1'",
        "UPDATE registro_legado SET registro = '[]' WHERE id_legado = '1'",
        "DELETE FROM registro_legado WHERE id_legado = '1'",
        "UPDATE evidence SET trecho = 'outro' WHERE evidence_id = 'e1'",
        "DELETE FROM evidence WHERE evidence_id = 'e1'",
    )
    for comando in alteracoes:
        with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
            tx.execute(comando)


def _snapshot(servicos) -> str:
    recurso = servicos.empresas.registrar_recurso(
        WS_A, "dominio", "example.com"
    ).entidade
    ocorrencia = servicos.observacoes.registrar_ocorrencia(
        WS_A,
        recurso,
        fonte="https://example.com/",
        referencia_de_origem="raiz/1",
        execucao="sem-rodada",
        politica_fonte="legado-beta",
    ).entidade
    return servicos.observacoes.registrar_snapshot(
        WS_A,
        ocorrencia,
        b"# Pagina de exemplo\nR$ 59,90\n",
        capturado_em=datetime(2026, 12, 1, tzinfo=UTC),
    ).entidade.snapshot_id


def test_evidence_so_aceita_observado_ou_estimado_e_snapshot_do_mesmo_workspace(
    servicos,
):
    tx = servicos.armazenamento.tx
    snapshot_id = _snapshot(servicos)
    insere = (
        "INSERT INTO evidence (workspace_id, evidence_id, snapshot_id, trecho, tipo,"
        " url_origem, coletado_em, registrado_em) VALUES (?, ?, ?, ?, ?, 'https://example.com/', ?, ?)"
    )
    for tipo in ("inferido", "", "OBSERVADO"):
        with pytest.raises(sqlite3.IntegrityError):
            tx.execute(insere, (WS_A, "e-x", snapshot_id, "trecho", tipo, AGORA, AGORA))
    with pytest.raises(sqlite3.IntegrityError):  # snapshot de outro Workspace
        tx.execute(
            insere, (WS_B, "e-y", snapshot_id, "trecho", "observado", AGORA, AGORA)
        )
    tx.execute(insere, (WS_A, "e1", snapshot_id, "trecho", "observado", AGORA, AGORA))
    tx.execute(insere, (WS_A, "e2", snapshot_id, "trecho", "estimado", AGORA, AGORA))
    with pytest.raises(sqlite3.IntegrityError):  # mesmo trecho e tipo no mesmo Snapshot
        tx.execute(
            insere, (WS_A, "e3", snapshot_id, "trecho", "observado", AGORA, AGORA)
        )


def test_oferta_e_lote_nao_repetem_chave_no_workspace(servicos):
    tx = servicos.armazenamento.tx
    insere = "INSERT INTO oferta (workspace_id, oferta_id, registro, migrado_em) VALUES (?, ?, '{}', ?)"
    tx.execute(insere, (WS_A, "agentes-de-ia", AGORA))
    tx.execute(insere, (WS_B, "agentes-de-ia", AGORA))
    with pytest.raises(sqlite3.IntegrityError):
        tx.execute(insere, (WS_A, "agentes-de-ia", AGORA))
