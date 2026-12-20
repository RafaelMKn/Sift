"""Adaptador SQLite da ProspectingRun (#154): gravar, ler a prévia por página e registrar a seleção."""

import json

import pytest
from execucao_sintetica import AGORA, DEPOIS, WS_A, WS_B
from prospeccao_sintetica import SHA, dados_do_candidato, gravar_prospeccao

from raio_x.erros import (
    ConflitoDeIdentidade,
    ErroPersistencia,
    ExecucaoInvalida,
    ReferenciaInexistente,
)


def _tabelas(arm):
    """Tudo o que o adaptador pode tocar, para provar que uma recusa não deixou rastro."""
    return {
        tabela: arm.tx.execute(f"SELECT * FROM {tabela} ORDER BY 1, 2, 3, 4").fetchall()  # noqa: S608
        for tabela in (
            "prospecting_run",
            "prospecting_candidate",
            "investigation_run",
            "run_event",
        )
    }


def _execucao(arm, ws, run_id, prospecting_run_id):
    arm.execucao.inserir_execucao(ws, run_id, "prospeccao", prospecting_run_id, AGORA)


def test_grava_e_le_o_plano_e_o_resultado_congelados(arm):
    gravar_prospeccao(arm)
    linha = arm.prospeccao.obter_prospeccao(WS_A, "p-1")
    assert linha["estado"] == "previa_pronta"
    assert linha["plano_sha256"] == SHA and linha["plano"]["meta"] == 5
    assert linha["versoes"] == [{"adaptador": "catalogo", "versao": "v1"}]
    assert linha["contagens"] == {"lidos": 7, "unicos": 4}
    assert linha["orcamento_esgotado"] is False
    assert (linha["total_candidatos"], linha["total_ambiguos"]) == (3, 1)
    assert linha["modo_selecao"] is None and linha["selecionada_em"] is None
    assert arm.prospeccao.obter_prospeccao(WS_A, "p-9") is None


def test_outro_workspace_nao_ve_a_prospeccao_nem_os_candidatos(arm):
    gravar_prospeccao(arm)
    assert arm.prospeccao.obter_prospeccao(WS_B, "p-1") is None
    assert arm.prospeccao.listar_candidatos(WS_B, "p-1", "candidato") == []
    assert arm.prospeccao.identidades(WS_B, "p-1", "candidato") == []
    assert arm.prospeccao.obter_por_identidade(WS_B, "p-1", ["osm:node:1"]) == {}
    assert arm.prospeccao.listar_selecionados(WS_B, "p-1") == []
    # O mesmo id em outro Workspace é outra prospecção, sem conflito.
    gravar_prospeccao(arm, WS_B, "p-1", n_candidatos=1, n_ambiguos=0)
    assert arm.prospeccao.obter_prospeccao(WS_B, "p-1")["total_candidatos"] == 1
    assert arm.prospeccao.obter_prospeccao(WS_A, "p-1")["total_candidatos"] == 3


def test_a_pagina_vem_na_ordem_da_descoberta_e_e_a_mesma_toda_vez(arm):
    gravar_prospeccao(arm, n_candidatos=5)
    ler = lambda inicio, limite: [  # noqa: E731
        (c["posicao"], c["identidade"])
        for c in arm.prospeccao.listar_candidatos(
            WS_A, "p-1", "candidato", inicio=inicio, limite=limite
        )
    ]
    assert ler(0, 2) == [(0, "osm:node:1"), (1, "osm:node:2")]
    assert ler(2, 2) == [(2, "osm:node:3"), (3, "osm:node:4")]
    assert ler(4, 2) == [(4, "osm:node:5")]
    assert ler(5, 2) == []
    assert ler(0, 2) == ler(0, 2)
    primeiro = arm.prospeccao.listar_candidatos(WS_A, "p-1", "candidato", limite=1)[0]
    assert primeiro["dados"] == dados_do_candidato(1)
    assert primeiro["selecionado"] is False and primeiro["investigation_run_id"] is None
    (ambiguo,) = arm.prospeccao.listar_candidatos(WS_A, "p-1", "ambiguo")
    assert ambiguo["identidade"] == "osm:node:5001"


@pytest.mark.parametrize(
    ("grupo", "inicio", "limite"),
    [
        ("outro", 0, 1),
        ("candidato", -1, 1),
        ("candidato", 0, 0),
        ("candidato", 0, 1001),
    ],
)
def test_listagem_invalida_e_recusada(arm, grupo, inicio, limite):
    gravar_prospeccao(arm)
    with pytest.raises(ExecucaoInvalida):
        arm.prospeccao.listar_candidatos(
            WS_A, "p-1", grupo, inicio=inicio, limite=limite
        )


def test_busca_por_identidade_passa_de_um_lote_e_acha_os_dos_dois_grupos(arm):
    gravar_prospeccao(arm, n_candidatos=1300, n_ambiguos=2)
    pedidas = [f"osm:node:{n}" for n in range(1, 1301)] + [
        "osm:node:5001",
        "osm:node:999999",
    ]
    achadas = arm.prospeccao.obter_por_identidade(WS_A, "p-1", pedidas)
    assert len(achadas) == 1301  # os 1.300 candidatos e o ambíguo; o 999999 não existe
    assert achadas["osm:node:1300"]["grupo"] == "candidato"
    assert achadas["osm:node:5001"]["grupo"] == "ambiguo"
    assert "osm:node:999999" not in achadas


def test_o_mesmo_id_nao_e_regravado_e_a_duplicada_de_precisa_existir(arm):
    gravar_prospeccao(arm)
    antes = _tabelas(arm)
    with pytest.raises(ConflitoDeIdentidade, match="já existe"):
        gravar_prospeccao(arm, plano_sha256="b" * 64)
    with pytest.raises(ReferenciaInexistente):
        gravar_prospeccao(arm, run_id="p-2", duplicada_de="p-9")
    with pytest.raises(ReferenciaInexistente):  # existe, mas em outro Workspace
        gravar_prospeccao(arm, WS_B, "p-3", duplicada_de="p-1")
    assert _tabelas(arm) == antes
    gravar_prospeccao(arm, run_id="p-2", duplicada_de="p-1")
    assert arm.prospeccao.obter_prospeccao(WS_A, "p-2")["duplicada_de"] == "p-1"


@pytest.mark.parametrize(
    "sobre",
    [
        {"plano_sha256": "xyz"},
        {"plano": {"x": float("nan")}},
        {"plano": [1]},
        {"candidatos": [("", {})]},
        {"candidatos": [("osm:node:1", {"campo": "x" * 20_000})]},
        {"candidatos": [("osm:node:1", {}), ("osm:node:1", {})]},  # identidade repetida
        {"ambiguos": [("osm:node:1", {})]},  # a mesma do candidato
        {
            "candidatos": [("osm:node:1", {"a": 1})],
            "ambiguos": [("osm:node:1", {"a": 1})],
        },
    ],
)
def test_gravacao_invalida_nao_deixa_nada(arm, sobre):
    antes = _tabelas(arm)
    with pytest.raises((ExecucaoInvalida, ErroPersistencia)):
        gravar_prospeccao(arm, **sobre)
    assert _tabelas(arm) == antes


def test_uma_falha_no_meio_desfaz_a_prospeccao_inteira(arm):
    antes = _tabelas(arm)
    with pytest.raises(ErroPersistencia):
        # O ambíguo colide com o 2º candidato, depois de a linha e os candidatos serem gravados.
        gravar_prospeccao(arm, ambiguos=[("osm:node:2", {})])
    assert _tabelas(arm) == antes


def test_registrar_selecao_marca_os_escolhidos_e_fecha_a_prospeccao(arm):
    gravar_prospeccao(arm)
    _execucao(arm, WS_A, "r-1", "p-1")
    _execucao(arm, WS_A, "r-3", "p-1")
    arm.prospeccao.registrar_selecao(
        WS_A,
        "p-1",
        modo="manual",
        escolhidos=[("osm:node:1", "r-1"), ("osm:node:3", "r-3")],
        em=DEPOIS,
    )
    linha = arm.prospeccao.obter_prospeccao(WS_A, "p-1")
    assert (linha["estado"], linha["modo_selecao"], linha["total_selecionados"]) == (
        "selecionada",
        "manual",
        2,
    )
    assert linha["selecionada_em"] == DEPOIS
    assert arm.prospeccao.listar_selecionados(WS_A, "p-1") == [
        {"identidade": "osm:node:1", "investigation_run_id": "r-1"},
        {"identidade": "osm:node:3", "investigation_run_id": "r-3"},
    ]
    pagina = arm.prospeccao.listar_candidatos(WS_A, "p-1", "candidato")
    assert [(c["selecionado"], c["investigation_run_id"]) for c in pagina] == [
        (True, "r-1"),
        (False, None),
        (True, "r-3"),
    ]
    # O plano congelado não mudou com a seleção.
    assert linha["plano_sha256"] == SHA and linha["total_candidatos"] == 3


@pytest.mark.parametrize(
    "escolhidos",
    [
        [("osm:node:1", "r-1"), ("osm:node:9", "r-3")],  # a 2ª identidade não existe
        [("osm:node:1", "r-1"), ("osm:node:5001", "r-3")],  # a 2ª é ambígua
        [("osm:node:1", "r-1"), ("osm:node:2", "r-1")],  # a mesma execução para dois
        [("osm:node:1", "r-9")],  # execução que não existe
        [("osm:node:1", "r-de-p2")],  # execução de outra prospecção
    ],
)
def test_selecao_recusada_nao_marca_nenhum_candidato_nem_fecha_a_prospeccao(
    arm, escolhidos
):
    gravar_prospeccao(arm)
    gravar_prospeccao(arm, run_id="p-2", n_candidatos=1, n_ambiguos=0)
    for run in ("r-1", "r-3"):
        _execucao(arm, WS_A, run, "p-1")
    _execucao(arm, WS_A, "r-de-p2", "p-2")
    antes = _tabelas(arm)
    with pytest.raises(ErroPersistencia):
        arm.prospeccao.registrar_selecao(
            WS_A, "p-1", modo="manual", escolhidos=escolhidos, em=DEPOIS
        )
    assert _tabelas(arm) == antes


def test_selecao_de_outro_workspace_nao_toca_na_prospeccao(arm):
    gravar_prospeccao(arm)
    _execucao(arm, WS_A, "r-1", "p-1")
    antes = _tabelas(arm)
    with pytest.raises(ErroPersistencia):
        arm.prospeccao.registrar_selecao(
            WS_B, "p-1", modo="manual", escolhidos=[("osm:node:1", "r-1")], em=DEPOIS
        )
    assert _tabelas(arm) == antes


@pytest.mark.parametrize(
    ("modo", "escolhidos", "em"),
    [
        ("outro", [("osm:node:1", "r-1")], DEPOIS),
        ("manual", [], DEPOIS),
        ("manual", [("osm:node:1", "r-1")], ""),
    ],
)
def test_pedido_de_selecao_invalido_e_recusado_antes_de_gravar(
    arm, modo, escolhidos, em
):
    gravar_prospeccao(arm)
    _execucao(arm, WS_A, "r-1", "p-1")
    antes = _tabelas(arm)
    with pytest.raises(ExecucaoInvalida):
        arm.prospeccao.registrar_selecao(
            WS_A, "p-1", modo=modo, escolhidos=escolhidos, em=em
        )
    assert _tabelas(arm) == antes


def test_a_selecao_so_se_faz_uma_vez(arm):
    gravar_prospeccao(arm)
    for run in ("r-1", "r-2"):
        _execucao(arm, WS_A, run, "p-1")
    arm.prospeccao.registrar_selecao(
        WS_A, "p-1", modo="manual", escolhidos=[("osm:node:1", "r-1")], em=DEPOIS
    )
    antes = _tabelas(arm)
    with pytest.raises(ErroPersistencia):
        arm.prospeccao.registrar_selecao(
            WS_A, "p-1", modo="manual", escolhidos=[("osm:node:2", "r-2")], em=DEPOIS
        )
    assert _tabelas(arm) == antes


def test_dentro_da_transacao_do_chamador_a_selecao_e_a_execucao_confirmam_ou_desfazem_juntas(
    arm,
):
    gravar_prospeccao(arm)
    antes = _tabelas(arm)
    with pytest.raises(RuntimeError), arm.execucao.transacao():
        _execucao(arm, WS_A, "r-1", "p-1")
        arm.prospeccao.registrar_selecao(
            WS_A, "p-1", modo="manual", escolhidos=[("osm:node:1", "r-1")], em=DEPOIS
        )
        raise RuntimeError("falha depois da seleção")
    assert _tabelas(arm) == antes
    with arm.execucao.transacao():
        _execucao(arm, WS_A, "r-1", "p-1")
        arm.prospeccao.registrar_selecao(
            WS_A, "p-1", modo="manual", escolhidos=[("osm:node:1", "r-1")], em=DEPOIS
        )
    assert arm.prospeccao.obter_prospeccao(WS_A, "p-1")["estado"] == "selecionada"
    assert json.dumps(arm.prospeccao.listar_selecionados(WS_A, "p-1"))
