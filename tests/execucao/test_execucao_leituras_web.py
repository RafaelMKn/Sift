"""As três leituras que as tarefas da web usam do adaptador (#148): listar execuções e contar ou listar itens."""

import pytest
from execucao_sintetica import AGORA, WS_A, WS_B, levar_a

from raio_x.erros import ExecucaoInvalida


def _item(arm, ws, run, item, acao, recurso="r", escopo="e"):
    return arm.execucao.inserir_work_item(
        ws, item, run, acao, recurso, escopo, 3, AGORA
    )


def _criar(arm, ws, run, origem, em):
    arm.execucao.inserir_execucao(ws, run, origem, None, em)


def test_listar_execucoes_ordena_da_mais_nova_e_so_do_workspace(arm):
    _criar(arm, WS_A, "run-1", "avulsa", "2026-12-01T12:00:00+00:00")
    _criar(arm, WS_A, "run-2", "avulsa", "2026-12-01T12:05:00+00:00")
    _criar(arm, WS_A, "run-3", "avulsa", "2026-12-01T12:05:00+00:00")
    _criar(arm, WS_B, "run-b", "avulsa", "2026-12-01T12:09:00+00:00")
    ids = [e["investigation_run_id"] for e in arm.execucao.listar_execucoes(WS_A)]
    assert ids == ["run-3", "run-2", "run-1"]  # empate de instante desempata pelo id
    assert [e["investigation_run_id"] for e in arm.execucao.listar_execucoes(WS_B)] == [
        "run-b"
    ]
    assert arm.execucao.listar_execucoes("ws-vazio") == []


def test_listar_execucoes_filtra_origem_e_aplica_limite(arm):
    _criar(arm, WS_A, "avulsa-1", "avulsa", "2026-12-01T12:00:00+00:00")
    _criar(arm, WS_A, "avulsa-2", "avulsa", "2026-12-01T12:01:00+00:00")
    levar_a(arm, WS_A, "avulsa-3", "na_fila")
    avulsas = arm.execucao.listar_execucoes(WS_A, tipo_origem="avulsa", limite=2)
    assert len(avulsas) == 2
    assert arm.execucao.listar_execucoes(WS_A, tipo_origem="prospeccao") == []
    assert len(arm.execucao.listar_execucoes(WS_A, limite=1)) == 1


def test_listar_execucoes_pagina_pelo_cursor_sem_perder_nem_repetir(arm):
    for n in range(7):  # instantes repetidos: o desempate pelo id também tem de paginar
        _criar(arm, WS_A, f"run-{n}", "avulsa", f"2026-12-01T12:0{n // 3}:00+00:00")
    esperado = [e["investigation_run_id"] for e in arm.execucao.listar_execucoes(WS_A)]
    assert len(esperado) == 7
    vistos, cursor = [], None
    while True:
        pagina = arm.execucao.listar_execucoes(WS_A, limite=2, antes_de=cursor)
        vistos += [e["investigation_run_id"] for e in pagina]
        if len(pagina) < 2:
            break
        cursor = (pagina[-1]["criada_em"], pagina[-1]["investigation_run_id"])
    assert vistos == esperado


@pytest.mark.parametrize("cursor", [("so-um",), ("a", "b", "c"), (1, "x"), "texto"])
def test_listar_execucoes_recusa_cursor_invalido(arm, cursor):
    with pytest.raises(ExecucaoInvalida):
        arm.execucao.listar_execucoes(WS_A, antes_de=cursor)


@pytest.mark.parametrize("limite", [0, -1, 10_001, True, "5", 1.5])
def test_listar_execucoes_recusa_limite_invalido(arm, limite):
    with pytest.raises(ExecucaoInvalida):
        arm.execucao.listar_execucoes(WS_A, limite=limite)


@pytest.mark.parametrize("origem", ["", "web", "AVULSA"])
def test_listar_execucoes_recusa_origem_invalida(arm, origem):
    with pytest.raises(ExecucaoInvalida):
        arm.execucao.listar_execucoes(WS_A, tipo_origem=origem)


def test_listar_execucoes_recusa_workspace_vazio(arm):
    with pytest.raises(ExecucaoInvalida):
        arm.execucao.listar_execucoes("")


def test_contar_work_items_agrupa_por_acao_e_estado_sem_misturar_execucoes(arm):
    levar_a(arm, WS_A, "run-1", "na_fila")
    levar_a(arm, WS_A, "run-2", "na_fila")
    levar_a(arm, WS_B, "run-1", "na_fila")
    for n in range(3):
        _item(arm, WS_A, "run-1", f"c{n}", "coletar", escopo=f"{n}")
    _item(arm, WS_A, "run-1", "v0", "verificar")
    _item(arm, WS_A, "run-2", "x0", "coletar")
    _item(arm, WS_B, "run-1", "y0", "coletar")
    arm.tx.execute(
        "UPDATE work_item SET estado = 'concluido' WHERE workspace_id = ? AND work_item_id = ?",
        (WS_A, "c0"),
    )
    assert arm.execucao.contar_work_items(WS_A, "run-1") == [
        {"acao": "coletar", "estado": "concluido", "quantidade": 1},
        {"acao": "coletar", "estado": "pendente", "quantidade": 2},
        {"acao": "verificar", "estado": "pendente", "quantidade": 1},
    ]
    assert arm.execucao.contar_work_items(WS_A, "run-3") == []
    assert arm.execucao.contar_work_items(WS_B, "run-1") == [
        {"acao": "coletar", "estado": "pendente", "quantidade": 1}
    ]


def test_listar_work_items_por_acao_em_ordem_de_criacao_e_so_da_execucao(arm):
    levar_a(arm, WS_A, "run-1", "na_fila")
    levar_a(arm, WS_A, "run-2", "na_fila")
    for n in (3, 1, 2):
        _item(arm, WS_A, "run-1", f"c{n}", "coletar", recurso=f"u{n}", escopo=f"{n}")
    _item(arm, WS_A, "run-1", "v1", "verificar")
    _item(arm, WS_A, "run-2", "z1", "coletar")
    itens = arm.execucao.listar_work_items_por_acao(WS_A, "run-1", "coletar")
    assert [i["escopo"] for i in itens] == ["3", "1", "2"]
    assert [i["recurso"] for i in itens] == ["u3", "u1", "u2"]
    assert arm.execucao.listar_work_items_por_acao(WS_B, "run-1", "coletar") == []
    assert arm.execucao.listar_work_items_por_acao(WS_A, "run-1", "preparar") == []


def test_leituras_exigem_textos_nao_vazios(arm):
    for chamada in (
        lambda: arm.execucao.contar_work_items("", "run-1"),
        lambda: arm.execucao.contar_work_items(WS_A, ""),
        lambda: arm.execucao.listar_work_items_por_acao(WS_A, "run-1", ""),
        lambda: arm.execucao.listar_work_items_por_acao("", "run-1", "coletar"),
    ):
        with pytest.raises(ExecucaoInvalida):
            chamada()
