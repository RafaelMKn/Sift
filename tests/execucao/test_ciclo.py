"""Ciclo da InvestigationRun (#147): pausa, cancelamento, retomada, duplicação e recusas sem efeito.

Relógio injetado, sem `sleep`, sem rede. A fila (#146) é simulada por SQL em `ciclo_sintetico`.
"""

import threading

import pytest
from ciclo_sintetico import (
    criar_itens,
    eventos,
    executar,
    montar,
    nomes,
    sequencias,
)
from execucao_sintetica import WS_A, WS_B

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.erros import (
    ConflitoDeIdentidade,
    ExecucaoInvalida,
    ReferenciaInexistente,
    TransicaoInvalida,
)
from raio_x.execucao.ciclo import Ciclo


def _estado(arm, run_id, ws=WS_A):
    return arm.execucao.obter_execucao(ws, run_id)["estado"]


def _levar(ciclo, ws, run_id, estado):
    """Leva a execução ao estado pedido, só pelas operações públicas do ciclo."""
    ciclo.criar_avulsa(ws, investigation_run_id=run_id)
    passos = {
        "na_fila": [],
        "rodando": [ciclo.iniciar],
        "pausando": [ciclo.iniciar, ciclo.pedir_pausa],
        "pausada": [ciclo.pedir_pausa],
        "cancelando": [ciclo.iniciar, ciclo.pedir_cancelamento],
        "cancelada": [ciclo.pedir_cancelamento],
        "concluida": [ciclo.iniciar, ciclo.concluir],
        "falhou": [
            lambda w, r: ciclo.iniciar(w, r),
            lambda w, r: ciclo.falhar(w, r, "falha sintetica"),
        ],
    }[estado]
    for passo in passos:
        passo(ws, run_id)


# ---------------------------------------------------------------- criar
def test_criar_avulsa_nasce_na_fila_com_o_evento_de_criacao(arm):
    ciclo, _ = montar(arm)
    execucao = ciclo.criar_avulsa(WS_A)
    assert (execucao.estado, execucao.tipo_origem) == ("na_fila", "avulsa")
    assert execucao.investigation_run_id == "id-1"
    [criada] = eventos(arm, "id-1")
    assert (criada["sequencia"], criada["evento"]) == (1, "execucao_criada")
    assert criada["carga"] == {"estado_novo": "na_fila"}


def test_criar_de_novo_com_o_mesmo_id_e_dados_iguais_nao_duplica_nem_acrescenta_evento(
    arm,
):
    from ciclo_sintetico import INICIO

    ciclo = Ciclo(arm.execucao, agora=lambda: INICIO, gerar_id=lambda: "gerado")
    primeira = ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
    assert ciclo.criar_avulsa(WS_A, investigation_run_id="run-1") == primeira
    assert nomes(arm, "run-1") == ["execucao_criada"]


def test_criar_com_o_mesmo_id_e_dados_diferentes_e_conflito_sem_efeito(arm):
    ciclo, _ = montar(arm)  # o relógio avança: a segunda `criada_em` difere
    ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
    antes = arm.execucao.obter_execucao(WS_A, "run-1")
    with pytest.raises(ConflitoDeIdentidade):
        ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
    assert arm.execucao.obter_execucao(WS_A, "run-1") == antes
    assert nomes(arm, "run-1") == ["execucao_criada"]


def test_criar_com_entrada_invalida_e_recusada_sem_gravar(arm):
    ciclo, _ = montar(arm)
    for ws, run in (("", None), (None, None), (WS_A, ""), (WS_A, 7)):
        with pytest.raises(ExecucaoInvalida):
            ciclo.criar_avulsa(ws, investigation_run_id=run)  # type: ignore[arg-type]
    assert arm.tx.execute("SELECT count(*) FROM investigation_run").fetchone()[0] == 0
    assert arm.tx.execute("SELECT count(*) FROM run_event").fetchone()[0] == 0


def test_relogio_sem_fuso_e_recusado_e_nada_e_gravado(arm):
    from datetime import datetime

    ciclo = Ciclo(
        arm.execucao,
        agora=lambda: datetime(2026, 12, 1, 12, 0, 0),
        gerar_id=lambda: "x",
    )
    with pytest.raises(ExecucaoInvalida):
        ciclo.criar_avulsa(WS_A)
    assert arm.tx.execute("SELECT count(*) FROM investigation_run").fetchone()[0] == 0


# ---------------------------------------------------------------- caminho feliz e eventos
def test_ciclo_completo_pausa_retoma_e_conclui_com_um_evento_por_transicao(arm):
    ciclo, _ = montar(arm)
    ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
    primeira = ciclo.iniciar(WS_A, "run-1")
    assert ciclo.pedir_pausa(WS_A, "run-1").estado == "pausando"
    assert ciclo.fechar_pedido(WS_A, "run-1").estado == "pausada"
    assert ciclo.retomar(WS_A, "run-1").estado == "na_fila"
    segunda = ciclo.iniciar(WS_A, "run-1")
    assert segunda.iniciada_em == primeira.iniciada_em  # a retomada não reescreve
    final = ciclo.concluir(WS_A, "run-1")
    assert (final.estado, final.terminada_em is not None) == ("concluida", True)
    assert nomes(arm, "run-1") == [
        "execucao_criada",
        "execucao_iniciada",
        "execucao_pausa_pedida",
        "execucao_pausada",
        "execucao_retomada",
        "execucao_iniciada",
        "execucao_concluida",
    ]
    assert sequencias(arm, "run-1") == [1, 2, 3, 4, 5, 6, 7]
    ultimo = eventos(arm, "run-1")[-1]["carga"]
    assert (ultimo["estado_anterior"], ultimo["estado_novo"], ultimo["origem"]) == (
        "rodando",
        "concluida",
        "executor",
    )


def test_falhar_grava_o_motivo_e_o_evento_o_leva(arm):
    ciclo, _ = montar(arm)
    _levar(ciclo, WS_A, "run-1", "rodando")
    execucao = ciclo.falhar(WS_A, "run-1", "limite_de_tentativas")
    assert (execucao.estado, execucao.motivo) == ("falhou", "limite_de_tentativas")
    assert eventos(arm, "run-1")[-1]["carga"]["motivo"] == "limite_de_tentativas"


def test_pedido_na_fila_fecha_direto_porque_nada_roda(arm):
    ciclo, _ = montar(arm)
    _levar(ciclo, WS_A, "run-1", "na_fila")
    _levar(ciclo, WS_A, "run-2", "na_fila")
    assert ciclo.pedir_pausa(WS_A, "run-1").estado == "pausada"
    assert ciclo.pedir_cancelamento(WS_A, "run-2").estado == "cancelada"
    assert (
        ciclo.pedir_cancelamento(WS_A, "run-1").estado == "cancelada"
    )  # pausada -> cancelada


def test_fechar_pedido_em_rodando_nao_faz_nada_nem_grava_evento(arm):
    ciclo, _ = montar(arm)
    _levar(ciclo, WS_A, "run-1", "rodando")
    antes = nomes(arm, "run-1")
    assert ciclo.fechar_pedido(WS_A, "run-1").estado == "rodando"
    assert nomes(arm, "run-1") == antes


# ---------------------------------------------------------------- recusa sem efeito
# Estados de onde cada operação é aceita. Escrito à mão, de propósito: o contrato é o da parte 1.
ACEITAS = {
    "iniciar": {"na_fila"},
    "pedir_pausa": {"na_fila", "rodando"},
    "pedir_cancelamento": {"na_fila", "pausada", "rodando", "pausando"},
    "retomar": {"pausada"},
    "concluir": {"rodando", "pausando"},
    "falhar": {"rodando", "pausando"},
    "fechar_pedido": None,  # nunca recusa: em estado sem pedido devolve o estado
}
ESTADOS = (
    "na_fila",
    "rodando",
    "pausando",
    "pausada",
    "cancelando",
    "cancelada",
    "concluida",
    "falhou",
)


@pytest.mark.parametrize("operacao", [o for o, a in ACEITAS.items() if a is not None])
def test_operacao_fora_do_contrato_e_recusada_sem_gravar_nem_evento(arm, operacao):
    ciclo, _ = montar(arm)
    for estado in ESTADOS:
        run = f"run-{estado}"
        _levar(ciclo, WS_A, run, estado)
        antes = (arm.execucao.obter_execucao(WS_A, run), eventos(arm, run))
        args = ("falha sintetica",) if operacao == "falhar" else ()
        chamar = lambda run=run, args=args: getattr(ciclo, operacao)(WS_A, run, *args)  # noqa: E731
        if estado in ACEITAS[operacao]:
            chamar()
            assert len(eventos(arm, run)) == len(antes[1]) + 1, (operacao, estado)
        else:
            with pytest.raises(TransicaoInvalida):
                chamar()
            assert (
                arm.execucao.obter_execucao(WS_A, run),
                eventos(arm, run),
            ) == antes, (operacao, estado)


def test_falhar_sem_motivo_ou_com_motivo_longo_e_recusado_sem_gravar(arm):
    ciclo, _ = montar(arm)
    _levar(ciclo, WS_A, "run-1", "rodando")
    antes = (arm.execucao.obter_execucao(WS_A, "run-1"), eventos(arm, "run-1"))
    for motivo in ("", None, "x" * 501):
        with pytest.raises(ExecucaoInvalida):
            ciclo.falhar(WS_A, "run-1", motivo)  # type: ignore[arg-type]
    assert (arm.execucao.obter_execucao(WS_A, "run-1"), eventos(arm, "run-1")) == antes


def test_execucao_inexistente_ou_de_outro_workspace_e_referencia_inexistente(arm):
    ciclo, _ = montar(arm)
    _levar(ciclo, WS_A, "run-1", "na_fila")
    for operacao in (
        ciclo.iniciar,
        ciclo.pedir_pausa,
        ciclo.pedir_cancelamento,
        ciclo.retomar,
        ciclo.concluir,
        ciclo.fechar_pedido,
        ciclo.pode_tomar_item,
    ):
        with pytest.raises(ReferenciaInexistente):
            operacao(WS_A, "nao-existe")
        with pytest.raises(ReferenciaInexistente):
            operacao(WS_B, "run-1")
    with pytest.raises(ExecucaoInvalida):
        ciclo.iniciar("", "run-1")
    assert nomes(arm, "run-1") == ["execucao_criada"]


def test_pedidos_concorrentes_deixam_estado_e_eventos_coerentes(tmp_path):
    """Duas conexões, cada uma na sua thread (a conexão do SQLite não cruza threads), pedem ao mesmo tempo."""
    pasta = tmp_path / "dados"
    preparo = ArmazenamentoSqlite.abrir(pasta)
    ciclo, _ = montar(preparo)
    _levar(ciclo, WS_A, "run-1", "rodando")
    preparo.fechar()
    largada = threading.Barrier(2)
    resultados: dict[str, object] = {}

    def pedir(nome, operacao):
        arm = ArmazenamentoSqlite.abrir(pasta)
        try:
            meu, _ = montar(arm, prefixo=nome)
            largada.wait(timeout=10)
            try:
                resultados[nome] = getattr(meu, operacao)(WS_A, "run-1").estado
            except TransicaoInvalida as erro:
                resultados[nome] = erro
        finally:
            arm.fechar()

    fios = [
        threading.Thread(target=pedir, args=("pausa", "pedir_pausa")),
        threading.Thread(target=pedir, args=("cancela", "pedir_cancelamento")),
    ]
    for fio in fios:
        fio.start()
    for fio in fios:
        fio.join(timeout=30)
    assert not any(fio.is_alive() for fio in fios)
    # Cancelar sempre vale. Pausar só vale se vier antes: `cancelando -> pausando` não existe.
    assert resultados["cancela"] == "cancelando"
    pausa_recusada = isinstance(resultados["pausa"], TransicaoInvalida)
    leitor = ArmazenamentoSqlite.abrir(pasta)
    try:
        assert _estado(leitor, "run-1") == "cancelando"
        registrados = eventos(leitor, "run-1")
        assert [e["sequencia"] for e in registrados] == list(
            range(1, len(registrados) + 1)
        )
        assert len(registrados) == (
            3 if pausa_recusada else 4
        )  # criada, iniciada e um por pedido aceito
        assert registrados[-1]["carga"]["estado_novo"] == "cancelando"
    finally:
        leitor.fechar()


# ---------------------------------------------------------------- critério 1: cancelada não toma item; pausada retoma
def test_cancelada_nao_toma_item_novo(arm):
    ciclo, _ = montar(arm)
    _levar(ciclo, WS_A, "run-1", "na_fila")
    itens = criar_itens(arm, "run-1", 4)
    ciclo.iniciar(WS_A, "run-1")
    assert ciclo.pode_tomar_item(WS_A, "run-1") is True
    tomados = executar(
        arm,
        ciclo,
        "run-1",
        durante=lambda item: (
            ciclo.pedir_cancelamento(WS_A, "run-1") if item == itens[1] else None
        ),
    )
    assert tomados == itens[:2]  # o item em andamento termina; o seguinte não é tomado
    assert _estado(arm, "run-1") == "cancelada"
    assert not ciclo.pode_tomar_item(WS_A, "run-1")
    restantes = [i["estado"] for i in arm.execucao.listar_work_items(WS_A, "run-1")]
    assert restantes == ["concluido", "concluido", "pendente", "pendente"]
    # Depois de cancelada, o executor não toma nada, por mais que seja chamado.
    assert executar(arm, ciclo, "run-1") == []
    assert nomes(arm, "run-1")[-3:] == [
        "execucao_cancelamento_pedido",
        "item_concluido",
        "execucao_cancelada",
    ]


@pytest.mark.parametrize("estado", [e for e in ESTADOS if e != "rodando"])
def test_so_a_execucao_rodando_entrega_item(arm, estado):
    ciclo, _ = montar(arm)
    _levar(ciclo, WS_A, "run-1", estado)
    assert ciclo.pode_tomar_item(WS_A, "run-1") is False


def test_pausada_retoma_do_ponto_em_que_parou(arm):
    ciclo, _ = montar(arm)
    _levar(ciclo, WS_A, "run-1", "na_fila")
    itens = criar_itens(arm, "run-1", 5)
    ciclo.iniciar(WS_A, "run-1")
    antes = executar(
        arm,
        ciclo,
        "run-1",
        durante=lambda item: (
            ciclo.pedir_pausa(WS_A, "run-1") if item == itens[1] else None
        ),
    )
    assert antes == itens[:2]
    assert _estado(arm, "run-1") == "pausada"
    assert ciclo.pode_tomar_item(WS_A, "run-1") is False
    assert executar(arm, ciclo, "run-1") == []  # pausada não toma item
    ciclo.retomar(WS_A, "run-1")
    ciclo.iniciar(WS_A, "run-1")
    depois = executar(arm, ciclo, "run-1")
    assert (
        depois == itens[2:]
    )  # continua do terceiro: nenhum dos dois primeiros se repete
    assert _estado(arm, "run-1") == "concluida"
    por_item = {
        i["work_item_id"]: (i["estado"], i["tentativas"])
        for i in arm.execucao.listar_work_items(WS_A, "run-1")
    }
    assert set(por_item.values()) == {("concluido", 1)}
    assert sequencias(arm, "run-1") == list(range(1, len(eventos(arm, "run-1")) + 1))


# ---------------------------------------------------------------- critério 4: duplicar
def test_duplicar_cria_execucao_nova_com_id_novo_e_nao_altera_a_origem(arm):
    ciclo, _ = montar(arm)
    _levar(ciclo, WS_A, "run-1", "na_fila")
    criar_itens(arm, "run-1", 2)
    ciclo.iniciar(WS_A, "run-1")
    executar(arm, ciclo, "run-1")
    antes = (
        arm.execucao.obter_execucao(WS_A, "run-1"),
        eventos(arm, "run-1"),
        arm.execucao.listar_work_items(WS_A, "run-1"),
    )
    copia = ciclo.duplicar(WS_A, "run-1")
    outra = ciclo.duplicar(WS_A, "run-1")
    assert len({"run-1", copia.investigation_run_id, outra.investigation_run_id}) == 3
    assert (copia.estado, copia.tipo_origem, copia.iniciada_em, copia.terminada_em) == (
        "na_fila",
        "avulsa",
        None,
        None,
    )
    assert arm.execucao.listar_work_items(WS_A, copia.investigation_run_id) == []
    [criada] = eventos(arm, copia.investigation_run_id)
    assert criada["carga"]["duplicada_de"] == "run-1"
    assert (
        arm.execucao.obter_execucao(WS_A, "run-1"),
        eventos(arm, "run-1"),
        arm.execucao.listar_work_items(WS_A, "run-1"),
    ) == antes


def test_duplicar_execucao_inexistente_ou_de_outro_workspace_nao_cria_nada(arm):
    ciclo, _ = montar(arm)
    _levar(ciclo, WS_A, "run-1", "na_fila")
    for ws, run in ((WS_A, "nao-existe"), (WS_B, "run-1")):
        with pytest.raises(ReferenciaInexistente):
            ciclo.duplicar(ws, run)
    with pytest.raises(ExecucaoInvalida):
        ciclo.duplicar(WS_A, "")
    assert arm.tx.execute("SELECT count(*) FROM investigation_run").fetchone()[0] == 1
    assert arm.tx.execute("SELECT count(*) FROM run_event").fetchone()[0] == 1
