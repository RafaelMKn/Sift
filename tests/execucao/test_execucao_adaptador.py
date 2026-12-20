"""Adaptador SQLite das execuções (#145): criar, ler, transicionar, WorkItem idempotente e RunEvent."""

import inspect
import sqlite3

import pytest
from execucao_sintetica import AGORA, DEPOIS, WS_A, WS_B, levar_a
from prospeccao_sintetica import gravar_prospeccao

from raio_x.db import sqlite_execucao
from raio_x.erros import (
    ConflitoDeIdentidade,
    EstadoAnteriorDivergente,
    ExecucaoInvalida,
    ReferenciaInexistente,
)
from raio_x.execucao import modelo


def _item(
    arm,
    ws=WS_A,
    run="run-1",
    item="i-1",
    acao="coletar",
    recurso="dominio:example.com",
    escopo="home",
    limite=3,
):
    return arm.execucao.inserir_work_item(
        ws, item, run, acao, recurso, escopo, limite, AGORA
    )


# ---------------------------------------------------------------- a porta e o adaptador dizem o mesmo
def test_o_adaptador_cumpre_a_porta_e_repete_as_constantes_do_modelo(arm):
    for nome, funcao in inspect.getmembers(
        modelo.ArmazenamentoExecucao, inspect.isfunction
    ):
        if nome.startswith("_"):
            continue
        # A função da porta traz `self`; o método ligado do adaptador não.
        assert list(inspect.signature(funcao).parameters)[1:] == list(
            inspect.signature(getattr(arm.execucao, nome)).parameters
        ), nome
        assert hasattr(arm.execucao, nome)
    assert set(sqlite_execucao._TERMINAIS) == modelo.ESTADOS_TERMINAIS
    assert sqlite_execucao._ORIGENS_NOVAS == modelo.ORIGENS_NOVAS
    assert sqlite_execucao._TIPOS_DE_EXECUCAO == modelo.TIPOS_DE_EXECUCAO


def test_os_estados_do_item_e_as_origens_do_modelo_sao_os_do_banco(arm):
    levar_a(arm, WS_A, "run-1", "na_fila")
    for n, estado in enumerate(modelo.ESTADOS_DO_ITEM):
        dono = (
            ("w1", "2026-12-01T13:00:00+00:00")
            if estado == "em_execucao"
            else (None, None)
        )
        arm.tx.execute(
            "INSERT INTO work_item (workspace_id, work_item_id, investigation_run_id, acao, recurso,"
            " escopo, estado, tentativas, limite_tentativas, dono, lease_expira_em, criado_em,"
            " atualizado_em) VALUES (?, ?, 'run-1', 'a', ?, 'e', ?, 0, 1, ?, ?, ?, ?)",
            (WS_A, f"i{n}", f"r{n}", estado, *dono, AGORA, AGORA),
        )
    with pytest.raises(sqlite3.IntegrityError):
        arm.tx.execute(
            "INSERT INTO work_item (workspace_id, work_item_id, investigation_run_id, acao, recurso,"
            " escopo, estado, tentativas, limite_tentativas, criado_em, atualizado_em)"
            " VALUES (?, 'ix', 'run-1', 'a', 'rx', 'e', 'pronto', 0, 1, ?, ?)",
            (WS_A, AGORA, AGORA),
        )
    for tipo in modelo.TIPOS_DE_EXECUCAO:
        assert tipo in ("prospecting_run", "investigation_run")
    assert modelo.ORIGENS == ("avulsa", "prospeccao", "migrada")


# ---------------------------------------------------------------- criar e ler a execução
def test_criar_e_ler_a_execucao_nasce_na_fila(arm):
    assert arm.execucao.inserir_execucao(WS_A, "run-1", "avulsa", None, AGORA) is True
    linha = arm.execucao.obter_execucao(WS_A, "run-1")
    execucao = modelo.Execucao.de_linha(linha)
    assert (execucao.estado, execucao.tipo_origem, execucao.criada_em) == (
        "na_fila",
        "avulsa",
        AGORA,
    )
    assert (
        execucao.iniciada_em is None
        and execucao.terminada_em is None
        and execucao.motivo is None
    )
    assert (
        execucao.origem is None
        and execucao.migrado_em is None
        and not execucao.terminada
    )
    assert arm.execucao.obter_execucao(WS_A, "nao-existe") is None


def test_criar_de_novo_com_os_mesmos_dados_nao_duplica_e_com_outros_dados_recusa(arm):
    assert arm.execucao.inserir_execucao(WS_A, "run-1", "avulsa", None, AGORA) is True
    assert arm.execucao.inserir_execucao(WS_A, "run-1", "avulsa", None, AGORA) is False
    assert arm.execucao.obter_execucao(WS_A, "run-1")["criada_em"] == AGORA
    gravar_prospeccao(
        arm, run_id="p-1"
    )  # a origem existe: a recusa é por dado diferente
    with pytest.raises(ConflitoDeIdentidade, match="outros dados"):
        arm.execucao.inserir_execucao(WS_A, "run-1", "prospeccao", "p-1", AGORA)
    assert arm.tx.execute("SELECT count(*) FROM investigation_run").fetchone()[0] == 1


@pytest.mark.parametrize(
    ("tipo", "prospeccao", "criada_em"),
    [
        ("avulsa", None, DEPOIS),  # só a data diverge (achado 1 do QA)
        ("prospeccao", "p-1", AGORA),  # só a origem diverge
    ],
)
def test_repetir_o_id_com_dado_divergente_e_recusado_sem_gravar(
    arm, tipo, prospeccao, criada_em
):
    arm.execucao.inserir_execucao(WS_A, "run-1", "avulsa", None, AGORA)
    gravar_prospeccao(arm, run_id="p-1")
    antes = arm.execucao.obter_execucao(WS_A, "run-1")
    with pytest.raises(ConflitoDeIdentidade, match="outros dados"):
        arm.execucao.inserir_execucao(WS_A, "run-1", tipo, prospeccao, criada_em)
    assert arm.execucao.obter_execucao(WS_A, "run-1") == antes
    assert arm.tx.execute("SELECT count(*) FROM investigation_run").fetchone()[0] == 1
    assert not arm.tx.in_transaction


def test_repetir_o_id_de_uma_execucao_de_prospeccao_confere_o_vinculo(arm):
    gravar_prospeccao(arm, run_id="p-1")
    gravar_prospeccao(arm, run_id="p-2")
    assert arm.execucao.inserir_execucao(WS_A, "run-p", "prospeccao", "p-1", AGORA)
    assert not arm.execucao.inserir_execucao(WS_A, "run-p", "prospeccao", "p-1", AGORA)
    with pytest.raises(ConflitoDeIdentidade, match="outros dados"):
        arm.execucao.inserir_execucao(WS_A, "run-p", "prospeccao", "p-2", AGORA)
    assert arm.execucao.obter_execucao(WS_A, "run-p")["prospecting_run_id"] == "p-1"


@pytest.mark.parametrize(
    ("tipo", "prospeccao", "motivo"),
    [
        ("migrada", None, "inválido"),
        ("qualquer", None, "inválido"),
        ("", None, "inválido"),
        ("avulsa", "p-1", "prospecção"),
        ("prospeccao", None, "prospecção"),
    ],
)
def test_criar_recusa_origem_invalida_com_o_motivo_e_sem_gravar(
    arm, tipo, prospeccao, motivo
):
    with pytest.raises(ExecucaoInvalida, match=motivo):
        arm.execucao.inserir_execucao(WS_A, "run-1", tipo, prospeccao, AGORA)
    assert arm.tx.execute("SELECT count(*) FROM investigation_run").fetchone()[0] == 0


def test_criar_recusa_id_vazio_e_criada_em_vazia(arm):
    with pytest.raises(ExecucaoInvalida, match="investigation_run_id"):
        arm.execucao.inserir_execucao(WS_A, "", "avulsa", None, AGORA)
    with pytest.raises(Exception, match="restrição"):
        arm.execucao.inserir_execucao(WS_A, "run-1", "avulsa", None, "")


def test_execucao_de_prospeccao_guarda_o_id_da_prospeccao(arm):
    gravar_prospeccao(arm, run_id="p-1")
    assert arm.execucao.inserir_execucao(WS_A, "run-p", "prospeccao", "p-1", AGORA)
    linha = arm.execucao.obter_execucao(WS_A, "run-p")
    assert (linha["tipo_origem"], linha["prospecting_run_id"]) == ("prospeccao", "p-1")


def test_execucao_de_prospeccao_exige_a_prospeccao_do_mesmo_workspace(arm):
    gravar_prospeccao(arm, run_id="p-1")
    antes = arm.tx.execute("SELECT count(*) FROM investigation_run").fetchone()[0]
    with pytest.raises(ReferenciaInexistente):
        arm.execucao.inserir_execucao(WS_A, "run-1", "prospeccao", "p-9", AGORA)
    with pytest.raises(ReferenciaInexistente):  # existe, mas é do outro Workspace
        arm.execucao.inserir_execucao(WS_B, "run-1", "prospeccao", "p-1", AGORA)
    assert (
        arm.tx.execute("SELECT count(*) FROM investigation_run").fetchone()[0] == antes
    )


def test_a_mesma_execucao_em_dois_workspaces_sao_duas_e_uma_nao_enxerga_a_outra(arm):
    arm.execucao.inserir_execucao(WS_A, "run-1", "avulsa", None, AGORA)
    assert arm.execucao.obter_execucao(WS_B, "run-1") is None
    arm.execucao.inserir_execucao(WS_B, "run-1", "avulsa", None, DEPOIS)
    arm.execucao.transicionar_execucao(
        WS_A, "run-1", estado_anterior="na_fila", estado_novo="rodando", em=DEPOIS
    )
    assert arm.execucao.obter_execucao(WS_B, "run-1")["estado"] == "na_fila"
    with pytest.raises(ReferenciaInexistente):
        arm.execucao.transicionar_execucao(
            "ws-c", "run-1", estado_anterior="na_fila", estado_novo="rodando", em=DEPOIS
        )


# ---------------------------------------------------------------- transição
def test_transicao_grava_inicio_na_primeira_vez_termino_e_motivo(arm):
    arm.execucao.inserir_execucao(WS_A, "run-1", "avulsa", None, AGORA)
    t = arm.execucao.transicionar_execucao
    primeira = t(
        WS_A,
        "run-1",
        estado_anterior="na_fila",
        estado_novo="rodando",
        em="2026-12-01T12:01:00+00:00",
    )
    assert (
        primeira["iniciada_em"] == "2026-12-01T12:01:00+00:00"
        and primeira["terminada_em"] is None
    )
    t(
        WS_A,
        "run-1",
        estado_anterior="rodando",
        estado_novo="pausando",
        em="2026-12-01T12:02:00+00:00",
    )
    t(
        WS_A,
        "run-1",
        estado_anterior="pausando",
        estado_novo="pausada",
        em="2026-12-01T12:03:00+00:00",
    )
    t(
        WS_A,
        "run-1",
        estado_anterior="pausada",
        estado_novo="na_fila",
        em="2026-12-01T12:04:00+00:00",
    )
    retomada = t(
        WS_A,
        "run-1",
        estado_anterior="na_fila",
        estado_novo="rodando",
        em="2026-12-01T12:05:00+00:00",
    )
    assert (
        retomada["iniciada_em"] == "2026-12-01T12:01:00+00:00"
    )  # o início não se reescreve
    final = t(
        WS_A,
        "run-1",
        estado_anterior="rodando",
        estado_novo="falhou",
        em="2026-12-01T12:06:00+00:00",
        motivo="falha sintetica",
    )
    execucao = modelo.Execucao.de_linha(final)
    assert execucao.terminada and execucao.terminada_em == "2026-12-01T12:06:00+00:00"
    assert execucao.motivo == "falha sintetica" and execucao.criada_em == AGORA


@pytest.mark.parametrize(
    ("anterior", "novo", "motivo", "trecho"),
    [
        ("na_fila", "rodando", "porque sim", "só vale ao terminar"),
        ("rodando", "falhou", None, "precisa de um motivo"),
        ("rodando", "falhou", "", "de 1 a 500"),
        ("rodando", "falhou", "x" * 501, "de 1 a 500"),
    ],
)
def test_motivo_so_nos_terminais_obrigatorio_em_falhou_e_com_teto(
    arm, anterior, novo, motivo, trecho
):
    levar_a(arm, WS_A, "run-1", anterior)
    antes = arm.execucao.obter_execucao(WS_A, "run-1")
    with pytest.raises(ExecucaoInvalida, match=trecho):
        arm.execucao.transicionar_execucao(
            WS_A,
            "run-1",
            estado_anterior=anterior,
            estado_novo=novo,
            em=DEPOIS,
            motivo=motivo,
        )
    assert arm.execucao.obter_execucao(WS_A, "run-1") == antes


def test_motivo_de_500_caracteres_e_aceito_e_o_motivo_pode_faltar_em_concluida(arm):
    levar_a(arm, WS_A, "run-1", "rodando")
    ok = arm.execucao.transicionar_execucao(
        WS_A, "run-1", estado_anterior="rodando", estado_novo="concluida", em=DEPOIS
    )
    assert ok["motivo"] is None
    levar_a(arm, WS_A, "run-2", "rodando")
    longo = arm.execucao.transicionar_execucao(
        WS_A, "run-2", estado_anterior="rodando", estado_novo="cancelando", em=DEPOIS
    )
    assert longo["estado"] == "cancelando"
    fim = arm.execucao.transicionar_execucao(
        WS_A,
        "run-2",
        estado_anterior="cancelando",
        estado_novo="cancelada",
        em=DEPOIS,
        motivo="y" * 500,
    )
    assert len(fim["motivo"]) == 500


def test_transicao_de_execucao_inexistente_e_recusada(arm):
    with pytest.raises(ReferenciaInexistente, match="não existe"):
        arm.execucao.transicionar_execucao(
            WS_A,
            "fantasma",
            estado_anterior="na_fila",
            estado_novo="rodando",
            em=DEPOIS,
        )


def test_estado_anterior_errado_e_recusado_sem_gravar_nem_com_par_invalido(arm):
    levar_a(arm, WS_A, "run-1", "rodando")
    antes = arm.execucao.obter_execucao(WS_A, "run-1")
    with pytest.raises(EstadoAnteriorDivergente, match="já não é o esperado"):
        arm.execucao.transicionar_execucao(
            WS_A, "run-1", estado_anterior="na_fila", estado_novo="rodando", em=DEPOIS
        )
    with pytest.raises(EstadoAnteriorDivergente):
        arm.execucao.transicionar_execucao(
            WS_A, "run-1", estado_anterior="na_fila", estado_novo="concluida", em=DEPOIS
        )
    assert arm.execucao.obter_execucao(WS_A, "run-1") == antes


def test_a_identidade_da_execucao_nao_muda(arm):
    levar_a(arm, WS_A, "run-1", "na_fila")
    for coluna, valor in (
        ("tipo_origem", "prospeccao"),
        ("criada_em", DEPOIS),
        ("investigation_run_id", "outro"),
        ("workspace_id", WS_B),
    ):
        with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
            arm.tx.execute(f"UPDATE investigation_run SET {coluna} = ?", (valor,))  # noqa: S608
    assert arm.execucao.obter_execucao(WS_A, "run-1")["tipo_origem"] == "avulsa"


# ---------------------------------------------------------------- WorkItem idempotente
def test_o_mesmo_work_item_duas_vezes_nao_duplica(arm):
    levar_a(arm, WS_A, "run-1", "na_fila")
    primeiro, criou = _item(arm, item="i-1", limite=3)
    assert criou is True
    item = modelo.WorkItem.de_linha(primeiro)
    assert (item.estado, item.tentativas, item.limite_tentativas) == ("pendente", 0, 3)
    assert item.dono is None and item.lease_expira_em is None
    assert item.checkpoint is None and item.resultado_parcial is None
    assert item.criado_em == item.atualizado_em == AGORA
    # Mesmo id e mesma chave: devolve o existente.
    de_novo, criou = _item(arm, item="i-1", limite=9)
    assert criou is False and de_novo == primeiro
    # Outro id gerado para a mesma chave (nova tentativa do chamador): devolve o primeiro, com o id dele.
    outro_id, criou = _item(arm, item="i-2", limite=9)
    assert (
        criou is False
        and outro_id["work_item_id"] == "i-1"
        and outro_id["limite_tentativas"] == 3
    )
    assert arm.tx.execute("SELECT count(*) FROM work_item").fetchone()[0] == 1
    assert (
        arm.execucao.obter_work_item_por_chave(
            WS_A, "run-1", "coletar", "dominio:example.com", "home"
        )
        == primeiro
    )
    assert arm.execucao.obter_work_item(WS_A, "i-1") == primeiro
    assert arm.execucao.obter_work_item(WS_A, "i-2") is None


def test_chave_diferente_em_qualquer_parte_e_outro_item_e_o_id_de_outro_trabalho_recusa(
    arm,
):
    levar_a(arm, WS_A, "run-1", "na_fila")
    levar_a(arm, WS_A, "run-2", "na_fila")
    _item(arm, item="i-1")
    for n, mudanca in enumerate(
        (
            {"acao": "extrair"},
            {"recurso": "dominio:example.org"},
            {"escopo": "contato"},
            {"run": "run-2"},
        )
    ):
        _, criou = _item(arm, item=f"i-x{n}", **mudanca)
        assert criou is True
    with pytest.raises(ConflitoDeIdentidade, match="outro trabalho"):
        _item(arm, item="i-1", escopo="outro-escopo")
    assert arm.tx.execute("SELECT count(*) FROM work_item").fetchone()[0] == 5
    assert [
        i["work_item_id"] for i in arm.execucao.listar_work_items(WS_A, "run-1")
    ] == ["i-1", "i-x0", "i-x1", "i-x2"]
    assert [
        i["work_item_id"] for i in arm.execucao.listar_work_items(WS_A, "run-2")
    ] == ["i-x3"]


def test_id_de_um_item_com_a_chave_de_outro_e_recusado_sem_gravar(arm):
    """Achado 2 do QA: ID de A + chave de idempotência de B não pode virar "B repetido"."""
    levar_a(arm, WS_A, "run-1", "na_fila")
    levar_a(arm, WS_A, "run-2", "na_fila")
    a, _ = _item(arm, item="i-a", acao="coletar", recurso="dominio:a.example")
    b, _ = _item(arm, item="i-b", acao="coletar", recurso="dominio:b.example")
    c, _ = _item(
        arm, item="i-c", run="run-2", acao="coletar", recurso="dominio:a.example"
    )
    antes = arm.execucao.listar_work_items(WS_A, "run-1") + [c]
    colisoes = (
        {"item": "i-a", "recurso": "dominio:b.example"},  # ID de A, chave de B
        {"item": "i-b", "recurso": "dominio:a.example"},  # ID de B, chave de A
        {"item": "i-a", "run": "run-2"},  # ID de A, chave de C (outra execução)
        {"item": "i-a", "recurso": "dominio:novo.example"},  # ID de A, chave nova
        {"item": "i-c"},  # ID de C, chave de A (na execução run-1)
    )
    for dados in colisoes:
        with pytest.raises(ConflitoDeIdentidade, match="outro trabalho"):
            _item(arm, **dados)
        assert not arm.tx.in_transaction
    assert (
        arm.execucao.listar_work_items(WS_A, "run-1")
        + [arm.execucao.obter_work_item(WS_A, "i-c")]
        == antes
    )
    assert arm.tx.execute("SELECT count(*) FROM work_item").fetchone()[0] == 3
    # A repetição legítima continua idempotente: mesmo ID e mesma chave, ou outro ID e a mesma chave.
    assert _item(arm, item="i-a", acao="coletar", recurso="dominio:a.example") == (
        a,
        False,
    )
    assert _item(arm, item="i-novo", acao="coletar", recurso="dominio:b.example") == (
        b,
        False,
    )


def test_work_item_so_aponta_para_execucao_do_mesmo_workspace(arm):
    levar_a(arm, WS_A, "run-1", "na_fila")
    with pytest.raises(ReferenciaInexistente):
        _item(arm, ws=WS_B, run="run-1")  # a execução existe só no outro Workspace
    with pytest.raises(ReferenciaInexistente):
        _item(arm, run="fantasma")
    assert arm.tx.execute("SELECT count(*) FROM work_item").fetchone()[0] == 0
    arm.execucao.inserir_execucao(WS_B, "run-1", "avulsa", None, AGORA)
    _, criou = _item(arm, ws=WS_B)  # mesma chave local, outro Workspace: outro item
    assert criou is True and arm.execucao.obter_work_item(WS_A, "i-1") is None


@pytest.mark.parametrize("campo", ["work_item_id", "acao", "recurso", "escopo"])
def test_work_item_recusa_campo_vazio_com_o_nome_do_campo(arm, campo):
    levar_a(arm, WS_A, "run-1", "na_fila")
    argumentos = {"item": "i-1", "acao": "a", "recurso": "r", "escopo": "e"}
    argumentos["item" if campo == "work_item_id" else campo] = ""
    with pytest.raises(ExecucaoInvalida, match=campo):
        _item(arm, **argumentos)
    assert arm.tx.execute("SELECT count(*) FROM work_item").fetchone()[0] == 0


@pytest.mark.parametrize("limite", [0, -1, True, "3", 2.5, None])
def test_limite_de_tentativas_invalido_e_recusado(arm, limite):
    levar_a(arm, WS_A, "run-1", "na_fila")
    with pytest.raises(ExecucaoInvalida, match="limite de tentativas"):
        _item(arm, limite=limite)


def test_o_banco_guarda_as_regras_do_item_mesmo_fora_do_adaptador(arm):
    levar_a(arm, WS_A, "run-1", "na_fila")
    _item(arm)
    tx = arm.tx
    invalidos = (
        "UPDATE work_item SET dono = 'w1'",  # dono sem lease
        "UPDATE work_item SET lease_expira_em = '2026-12-01T13:00:00+00:00'",  # lease sem dono
        "UPDATE work_item SET estado = 'em_execucao'",  # em execução sem dono
        "UPDATE work_item SET dono = 'w1', lease_expira_em = '2026-12-01T13:00:00+00:00'",  # dono fora de execução
        "UPDATE work_item SET tentativas = 4",  # acima do limite
        "UPDATE work_item SET tentativas = -1",
        "UPDATE work_item SET checkpoint = 'isto não é json'",
        "UPDATE work_item SET resultado_parcial = '{'",
        "UPDATE work_item SET estado = 'pronto'",
    )
    for comando in invalidos:
        with pytest.raises(sqlite3.IntegrityError):
            tx.execute(comando)
    for coluna, valor in (
        ("acao", "x"),
        ("recurso", "x"),
        ("escopo", "x"),
        ("investigation_run_id", "x"),
        ("limite_tentativas", 9),
        ("criado_em", "x"),
        ("work_item_id", "x"),
    ):
        with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
            tx.execute(f"UPDATE work_item SET {coluna} = ?", (valor,))  # noqa: S608
    # O que a fila altera (#146) é aceito e o checkpoint volta como objeto.
    tx.execute(
        "UPDATE work_item SET estado = 'em_execucao', tentativas = 1, dono = 'w1',"
        " lease_expira_em = '2026-12-01T13:00:00+00:00', checkpoint = '{\"pagina\":2}',"
        " resultado_parcial = '[1,2]', atualizado_em = ?",
        (DEPOIS,),
    )
    linha = arm.execucao.obter_work_item(WS_A, "i-1")
    assert (
        linha["estado"],
        linha["dono"],
        linha["checkpoint"],
        linha["resultado_parcial"],
    ) == ("em_execucao", "w1", {"pagina": 2}, [1, 2])
    assert arm.execucao.listar_work_items(WS_A, "run-1")[0]["checkpoint"] == {
        "pagina": 2
    }


# ---------------------------------------------------------------- RunEvent
def test_sequencias_continuas_por_execucao_e_independentes_entre_execucoes(arm):
    levar_a(arm, WS_A, "run-1", "na_fila")
    levar_a(arm, WS_A, "run-2", "na_fila")
    arm.execucao.inserir_execucao(WS_B, "run-1", "avulsa", None, AGORA)
    ev = arm.execucao.acrescentar_evento
    gravados = [
        ev(
            WS_A, "investigation_run", "run-1", "e1", AGORA, "execucao_criada", {"n": 1}
        ),
        ev(WS_A, "investigation_run", "run-2", "e2", AGORA, "execucao_criada", {}),
        ev(
            WS_A,
            "investigation_run",
            "run-1",
            "e3",
            AGORA,
            "item_criado",
            {"item": "i-1"},
        ),
        ev(
            WS_B, "investigation_run", "run-1", "e1", AGORA, "execucao_criada", {}
        ),  # mesmo event_id em outro Workspace
        ev(
            WS_A,
            "investigation_run",
            "run-1",
            "e4",
            DEPOIS,
            "item_concluido",
            {"ação": "coletar", "n": [1, 2]},
        ),
        ev(WS_A, "investigation_run", "run-2", "e5", DEPOIS, "item_criado", {}),
    ]
    assert [
        (g["workspace_id"], g["execucao_id"], g["sequencia"]) for g in gravados
    ] == [
        (WS_A, "run-1", 1),
        (WS_A, "run-2", 1),
        (WS_A, "run-1", 2),
        (WS_B, "run-1", 1),
        (WS_A, "run-1", 3),
        (WS_A, "run-2", 2),
    ]
    run1 = arm.execucao.listar_eventos(WS_A, "investigation_run", "run-1")
    assert [e["sequencia"] for e in run1] == [1, 2, 3]
    assert [e["event_id"] for e in run1] == ["e1", "e3", "e4"]
    assert run1[2]["carga"] == {
        "ação": "coletar",
        "n": [1, 2],
    }  # volta como objeto, com acento
    ultimo = modelo.RunEvent.de_linha(run1[2])
    assert (ultimo.evento, ultimo.ts, ultimo.tipo_execucao) == (
        "item_concluido",
        DEPOIS,
        "investigation_run",
    )
    assert [
        e["sequencia"]
        for e in arm.execucao.listar_eventos(WS_A, "investigation_run", "run-2")
    ] == [1, 2]
    assert [
        e["sequencia"]
        for e in arm.execucao.listar_eventos(WS_B, "investigation_run", "run-1")
    ] == [1]
    assert [
        e["sequencia"]
        for e in arm.execucao.listar_eventos(
            WS_A, "investigation_run", "run-1", depois_de=1, limite=1
        )
    ] == [2]
    assert (
        arm.execucao.listar_eventos(WS_A, "investigation_run", "run-1", depois_de=3)
        == []
    )
    assert arm.execucao.listar_eventos(WS_A, "investigation_run", "nao-existe") == []


def test_evento_recusado_nao_consome_sequencia(arm):
    levar_a(arm, WS_A, "run-1", "na_fila")
    ev = arm.execucao.acrescentar_evento
    ev(WS_A, "investigation_run", "run-1", "e1", AGORA, "a", {})
    with pytest.raises(Exception, match="restrição"):  # event_id repetido no Workspace
        ev(WS_A, "investigation_run", "run-1", "e1", AGORA, "b", {})
    segundo = ev(WS_A, "investigation_run", "run-1", "e2", AGORA, "c", {})
    assert segundo["sequencia"] == 2  # sem buraco depois da recusa
    assert arm.tx.execute("SELECT count(*) FROM run_event").fetchone()[0] == 2


def test_evento_de_execucao_inexistente_ou_de_outro_workspace_ou_de_outro_tipo_e_recusado(
    arm,
):
    levar_a(arm, WS_A, "run-1", "na_fila")
    ev = arm.execucao.acrescentar_evento
    with pytest.raises(ReferenciaInexistente):
        ev(WS_A, "investigation_run", "fantasma", "e1", AGORA, "a", {})
    with pytest.raises(ReferenciaInexistente):
        ev(WS_B, "investigation_run", "run-1", "e1", AGORA, "a", {})
    with pytest.raises(
        ReferenciaInexistente
    ):  # `run-1` é uma InvestigationRun, não uma ProspectingRun
        ev(WS_A, "prospecting_run", "run-1", "e1", AGORA, "a", {})
    gravar_prospeccao(arm, run_id="p-1")
    with pytest.raises(
        ReferenciaInexistente
    ):  # a ProspectingRun existe, mas no outro Workspace
        ev(WS_B, "prospecting_run", "p-1", "e1", AGORA, "a", {})
    with pytest.raises(ReferenciaInexistente):  # e `p-1` não é uma InvestigationRun
        ev(WS_A, "investigation_run", "p-1", "e1", AGORA, "a", {})
    assert arm.tx.execute("SELECT count(*) FROM run_event").fetchone()[0] == 0
    # Com a ProspectingRun no Workspace certo, o evento entra, com a sequência dela.
    primeiro = ev(WS_A, "prospecting_run", "p-1", "e1", AGORA, "a", {})
    assert primeiro["sequencia"] == 1
    assert (
        ev(WS_A, "investigation_run", "run-1", "e2", AGORA, "a", {})["sequencia"] == 1
    )


@pytest.mark.parametrize(
    ("argumentos", "trecho"),
    [
        ({"tipo": "outra"}, "Tipo de execução"),
        ({"execucao": ""}, "execucao_id"),
        ({"evento_id": ""}, "event_id"),
        ({"ts": ""}, "ts"),
        ({"nome": ""}, "evento"),
        ({"nome": "e" * 101}, "nome do evento"),
        ({"carga": ["lista"]}, "objeto JSON"),
        ({"carga": "texto"}, "objeto JSON"),
        ({"carga": None}, "objeto JSON"),
        ({"carga": {"x": float("nan")}}, "JSON válido"),
        ({"carga": {"x": float("inf")}}, "JSON válido"),
        ({"carga": {"x": object()}}, "JSON válido"),
        ({"carga": {1, 2}}, "objeto JSON"),
        ({"carga": {"x": "y" * 70000}}, "tamanho máximo"),
    ],
)
def test_evento_invalido_e_recusado_com_o_motivo_e_sem_gravar(arm, argumentos, trecho):
    levar_a(arm, WS_A, "run-1", "na_fila")
    dados = {
        "tipo": "investigation_run",
        "execucao": "run-1",
        "evento_id": "e1",
        "ts": AGORA,
        "nome": "a",
        "carga": {},
    }
    dados.update(argumentos)
    with pytest.raises(ExecucaoInvalida, match=trecho):
        arm.execucao.acrescentar_evento(
            WS_A,
            dados["tipo"],
            dados["execucao"],
            dados["evento_id"],
            dados["ts"],
            dados["nome"],
            dados["carga"],
        )
    assert arm.tx.execute("SELECT count(*) FROM run_event").fetchone()[0] == 0


def test_carga_no_limite_de_tamanho_e_aceita(arm):
    levar_a(arm, WS_A, "run-1", "na_fila")
    carga = {"x": "y" * (65536 - len('{"x":""}'))}
    gravado = arm.execucao.acrescentar_evento(
        WS_A, "investigation_run", "run-1", "e1", AGORA, "a", carga
    )
    assert gravado["carga"] == carga


def test_run_event_so_se_acrescenta_e_o_banco_exige_a_proxima_sequencia(arm):
    levar_a(arm, WS_A, "run-1", "na_fila")
    arm.execucao.acrescentar_evento(
        WS_A, "investigation_run", "run-1", "e1", AGORA, "a", {}
    )
    tx = arm.tx
    for comando in (
        "UPDATE run_event SET evento = 'outro'",
        "UPDATE run_event SET sequencia = 7",
        "DELETE FROM run_event",
    ):
        with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
            tx.execute(comando)
    insere = (
        "INSERT INTO run_event (workspace_id, event_id, tipo_execucao, execucao_id, sequencia, ts, evento, carga)"
        " VALUES ('ws-a', ?, 'investigation_run', 'run-1', ?, ?, 'a', ?)"
    )
    for n, sequencia in enumerate(
        (1, 3, 0, -1, 99), start=2
    ):  # repetida, com buraco, zero, negativa
        with pytest.raises(sqlite3.IntegrityError):
            tx.execute(insere, (f"x{n}", sequencia, AGORA, "{}"))
    for carga in ("[]", "1", "nao-json", "null"):
        with pytest.raises(sqlite3.IntegrityError):
            tx.execute(insere, ("y", 2, AGORA, carga))
    with pytest.raises(sqlite3.IntegrityError, match="sequencia_invalida"):
        tx.execute(insere, ("z", 5, AGORA, "{}"))
    tx.execute(insere, ("ok", 2, AGORA, "{}"))
    assert tx.execute("SELECT count(*) FROM run_event").fetchone()[0] == 2


def test_listagem_recusa_limite_e_ponto_de_partida_invalidos(arm):
    for limite, depois_de in ((0, 0), (10_001, 0), (-1, 0), (10, -1)):
        with pytest.raises(ExecucaoInvalida):
            arm.execucao.listar_eventos(
                WS_A, "investigation_run", "run-1", depois_de=depois_de, limite=limite
            )


# ---------------------------------------------------------------- junto numa transação (uso do ciclo, #147)
def test_transicao_e_evento_na_mesma_transacao_ficam_juntos_ou_nenhum(arm):
    levar_a(arm, WS_A, "run-1", "na_fila")
    with arm.execucao.transacao():
        arm.execucao.transicionar_execucao(
            WS_A, "run-1", estado_anterior="na_fila", estado_novo="rodando", em=DEPOIS
        )
        arm.execucao.acrescentar_evento(
            WS_A, "investigation_run", "run-1", "e1", DEPOIS, "iniciada", {}
        )
    assert arm.execucao.obter_execucao(WS_A, "run-1")["estado"] == "rodando"
    assert len(arm.execucao.listar_eventos(WS_A, "investigation_run", "run-1")) == 1

    with pytest.raises(ExecucaoInvalida), arm.execucao.transacao():
        arm.execucao.transicionar_execucao(
            WS_A, "run-1", estado_anterior="rodando", estado_novo="pausando", em=DEPOIS
        )
        arm.execucao.acrescentar_evento(
            WS_A, "investigation_run", "run-1", "e2", DEPOIS, "pausa", ["não é objeto"]
        )
    assert (
        arm.execucao.obter_execucao(WS_A, "run-1")["estado"] == "rodando"
    )  # a transição foi desfeita
    assert len(arm.execucao.listar_eventos(WS_A, "investigation_run", "run-1")) == 1
    assert not arm.tx.in_transaction


def test_toda_escrita_do_adaptador_usa_begin_immediate(arm):
    comandos: list[str] = []
    arm.tx.set_trace_callback(comandos.append)
    levar_a(arm, WS_A, "run-1", "rodando")
    _item(arm)
    arm.execucao.acrescentar_evento(
        WS_A, "investigation_run", "run-1", "e1", AGORA, "a", {}
    )
    arm.execucao.obter_execucao(WS_A, "run-1")
    inicios = [c.upper() for c in comandos if c.upper().startswith("BEGIN")]
    assert inicios and set(inicios) == {"BEGIN IMMEDIATE"}
    assert not [
        c for c in comandos if c.upper().startswith(("SAVEPOINT", "BEGIN DEFERRED"))
    ]
