"""Isolamento por Workspace do grafo de pistas (#152): a mesma execução e o mesmo grafo em dois
Workspaces são independentes, e nenhuma ligação cruza de um para o outro (L-041, L-047, L-052, L-068).
"""

import sqlite3

import pytest
from execucao_sintetica import AGORA, WS_A, WS_B
from grafo_sintetico import Contagens, contar, criar_run, novo_servico, rotear

from raio_x.erros import ErroPersistencia, ReferenciaInexistente
from raio_x.execucao.fila import Fila

RUN = "run-1"


@pytest.fixture
def dois(arm):
    criar_run(arm, WS_A)
    criar_run(arm, WS_B)
    return (
        arm,
        novo_servico(arm, WS_A, prefixo="a"),
        novo_servico(arm, WS_B, prefixo="b"),
    )


def test_o_mesmo_grafo_em_dois_workspaces_sao_dois_grafos(dois):
    arm, servico_a, servico_b = dois
    roteamento = rotear()
    servico_a.gravar(RUN, roteamento)
    assert contar(arm, WS_B) == Contagens(0, 0, 0, 0, 0, 0)

    servico_b.gravar(RUN, roteamento)
    a, b = contar(arm, WS_A), contar(arm, WS_B)
    assert a == b
    assert a.nos == len(roteamento.nos) and a.itens == 3
    # Cada Workspace tem os seus próprios WorkItems: nenhum id é compartilhado.
    ids = {
        ws: {i["work_item_id"] for i in arm.execucao.listar_work_items(ws, RUN)}
        for ws in (WS_A, WS_B)
    }
    assert ids[WS_A].isdisjoint(ids[WS_B])
    assert (
        servico_a.ler(RUN).arestas == servico_b.ler(RUN).arestas == roteamento.arestas
    )


def test_reprocessar_num_workspace_nao_mexe_no_outro(dois):
    arm, servico_a, servico_b = dois
    roteamento = rotear()
    servico_a.gravar(RUN, roteamento)
    servico_b.gravar(RUN, roteamento)
    antes_b = contar(arm, WS_B)
    for _ in range(2):
        assert not servico_a.gravar(RUN, roteamento).alterou
    assert contar(arm, WS_B) == antes_b


def test_execucao_de_outro_workspace_e_inexistente_para_gravar_e_para_ler(arm):
    criar_run(arm, WS_A, "so-do-a")
    servico_b = novo_servico(arm, WS_B, prefixo="b")
    with pytest.raises(ReferenciaInexistente):
        servico_b.gravar("so-do-a", rotear())
    with pytest.raises(ReferenciaInexistente):
        servico_b.ler("so-do-a")
    for tabela in (
        "grafo_no",
        "grafo_aresta",
        "grafo_acao",
        "grafo_descarte",
        "run_event",
    ):
        assert arm.tx.execute(f"SELECT count(*) FROM {tabela}").fetchone()[0] == 0  # noqa: S608 — nomes fixos.
    assert arm.execucao.listar_work_items(WS_A, "so-do-a") == []


def test_ler_so_devolve_o_workspace_do_servico(dois):
    arm, servico_a, servico_b = dois
    servico_a.gravar(RUN, rotear())
    assert servico_b.ler(RUN).nos == ()
    assert servico_b.ler(RUN).acoes == ()


def test_o_banco_nao_deixa_gravar_no_ou_aresta_numa_execucao_de_outro_workspace(arm):
    criar_run(arm, WS_A, "so-do-a")
    with pytest.raises(ReferenciaInexistente):
        arm.grafo.gravar_nos(WS_B, "so-do-a", [("dominio", "example.com")], em=AGORA)
    with pytest.raises(ReferenciaInexistente):
        arm.grafo.registrar_descarte(
            WS_B,
            "so-do-a",
            decisao="negada",
            codigo="url_invalida",
            recurso_tipo="dominio",
            recurso_sha256="a" * 64,
            em=AGORA,
        )


def test_a_acao_nao_se_liga_a_workitem_de_outro_workspace_nem_de_outra_execucao(arm):
    criar_run(arm, WS_A, "run-a")
    criar_run(arm, WS_A, "run-outra")
    criar_run(arm, WS_B, "run-a")
    arm.grafo.gravar_nos(WS_A, "run-a", [("dominio", "example.com")], em=AGORA)
    arm.grafo.gravar_nos(WS_B, "run-a", [("dominio", "example.com")], em=AGORA)
    item_b, _ = Fila(arm.execucao, WS_B).enfileirar(
        "run-a", "ler_site", "dominio:example.com", "completo"
    )
    item_outra, _ = Fila(arm.execucao, WS_A).enfileirar(
        "run-outra", "ler_site", "dominio:example.com", "completo"
    )
    base = {
        "acao": "ler_site",
        "recurso_tipo": "dominio",
        "recurso_valor": "example.com",
        "escopo": "completo",
        "adaptador": "leitor_site",
        "em": AGORA,
    }
    # Item do Workspace B ligado à Action do Workspace A: o gatilho e a chave estrangeira recusam.
    with pytest.raises(ErroPersistencia):
        arm.grafo.vincular_acao(WS_A, "run-a", work_item_id=item_b.work_item_id, **base)
    # Item do mesmo Workspace, mas de outra execução: o gatilho recusa.
    with pytest.raises(ErroPersistencia):
        arm.grafo.vincular_acao(
            WS_A, "run-a", work_item_id=item_outra.work_item_id, **base
        )
    assert arm.grafo.listar_acoes(WS_A, "run-a") == []
    # Item com outro escopo na mesma execução: o gatilho recusa.
    outro_escopo, _ = Fila(arm.execucao, WS_A).enfileirar(
        "run-a", "ler_site", "dominio:example.com", "outro"
    )
    with pytest.raises(ErroPersistencia):
        arm.grafo.vincular_acao(
            WS_A, "run-a", work_item_id=outro_escopo.work_item_id, **base
        )
    assert arm.grafo.listar_acoes(WS_A, "run-a") == []


def test_toda_chave_das_tabelas_novas_comeca_por_workspace_e_execucao(arm):
    for tabela in ("grafo_no", "grafo_aresta", "grafo_acao", "grafo_descarte"):
        colunas = arm.tx.execute(f"PRAGMA table_info({tabela})").fetchall()  # noqa: S608 — nomes fixos.
        assert [c[1] for c in colunas[:2]] == ["workspace_id", "investigation_run_id"]
        pk = [c[1] for c in sorted((c for c in colunas if c[5]), key=lambda c: c[5])]
        assert pk[:2] == ["workspace_id", "investigation_run_id"], tabela
    # As chaves estrangeiras citam o Workspace como primeira coluna.
    for tabela in ("grafo_no", "grafo_aresta", "grafo_acao", "grafo_descarte"):
        por_id: dict[int, list[str]] = {}
        for linha in arm.tx.execute(f"PRAGMA foreign_key_list({tabela})").fetchall():  # noqa: S608
            por_id.setdefault(linha[0], []).append(linha[3])
        assert por_id
        assert all(colunas[0] == "workspace_id" for colunas in por_id.values()), tabela


def test_o_sqlite_nao_e_usado_com_chaves_desligadas(arm):
    assert isinstance(arm.tx, sqlite3.Connection)
    assert arm.tx.execute("PRAGMA foreign_keys").fetchone()[0] == 1
