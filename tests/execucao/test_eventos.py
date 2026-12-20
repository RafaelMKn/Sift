"""RunEvent do ciclo (#147): mesma transação, sequência contínua, correlação e a linha de log.

Sem rede e sem `sleep`; o relógio é injetado e a captura do log usa o formatador de produção.
"""

import json

import pytest
from ciclo_sintetico import (
    INICIO,
    CapturaLog,
    criar_itens,
    eventos,
    montar,
    nomes,
    sequencias,
    terminar,
    tomar,
)
from execucao_sintetica import WS_A, WS_B

from raio_x.erros import ExecucaoInvalida
from raio_x.execucao.eventos import EVENTOS_DE_ITEM, EVENTOS_DE_TRANSICAO
from raio_x.execucao.modelo import ESTADOS, RunEvent
from raio_x.observabilidade import contexto_log


def test_cada_estado_de_chegada_tem_um_nome_de_evento_distinto():
    assert set(EVENTOS_DE_TRANSICAO) == set(ESTADOS)
    assert len(set(EVENTOS_DE_TRANSICAO.values())) == len(ESTADOS)
    assert set(EVENTOS_DE_ITEM) == {"concluido", "falhou", "cancelado"}


def test_o_evento_grava_ts_do_relogio_injetado_e_a_sequencia_segue_por_execucao_e_workspace(
    arm,
):
    ciclo, _ = montar(arm)
    ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
    ciclo.criar_avulsa(WS_B, investigation_run_id="run-1")
    ciclo.criar_avulsa(WS_A, investigation_run_id="run-2")
    ciclo.iniciar(WS_A, "run-1")
    assert sequencias(arm, "run-1") == [1, 2]
    assert sequencias(arm, "run-1", WS_B) == [1]
    assert sequencias(arm, "run-2") == [1]
    ts = [e["ts"] for e in eventos(arm, "run-1")]
    assert ts == sorted(ts) and len(set(ts)) == 2
    assert all(t.endswith("+00:00") and t.startswith("2026-12-01T12:00:") for t in ts)
    # Cada evento é uma linha inteira e legível como RunEvent.
    assert all(
        RunEvent.de_linha(e).tipo_execucao == "investigation_run"
        for e in eventos(arm, "run-1")
    )


def test_transicao_e_evento_confirmam_juntos_e_uma_falha_desfaz_os_dois(arm):
    ciclo, _ = montar(arm)
    ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
    antes = (arm.execucao.obter_execucao(WS_A, "run-1"), eventos(arm, "run-1"))
    with CapturaLog() as log, pytest.raises(RuntimeError), ciclo.eventos.transacao():
        ciclo.iniciar(WS_A, "run-1")  # junta-se à transação de fora
        assert arm.execucao.obter_execucao(WS_A, "run-1")["estado"] == "rodando"
        raise RuntimeError("falha depois da transição e do evento")
    assert (arm.execucao.obter_execucao(WS_A, "run-1"), eventos(arm, "run-1")) == antes
    assert log.linhas == []  # o que foi desfeito não deixa linha de log
    assert not arm.tx.in_transaction


def test_o_log_sai_depois_de_confirmar_com_a_mesma_linha_do_evento(arm):
    ciclo, _ = montar(arm)
    with (
        CapturaLog() as log,
        contexto_log(request_id="req-sintetico-1", rodada_id="rodada-sintetica-1"),
    ):
        ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
        ciclo.iniciar(WS_A, "run-1")
    gravados = eventos(arm, "run-1")
    assert [linha["evento"] for linha in log.linhas] == [e["evento"] for e in gravados]
    for linha, gravado in zip(log.linhas, gravados, strict=True):
        assert (linha["logger"], linha["nivel"]) == ("sift.execucao", "INFO")
        assert linha["execucao_id"] == "run-1" and linha["workspace_id"] == WS_A
        assert (
            linha["sequencia"] == gravado["sequencia"]
            and linha["event_id"] == gravado["event_id"]
        )
        assert linha["ts_evento"] == gravado["ts"]
        assert linha["carga"] == gravado["carga"]  # a mesma carga que foi para o banco
        assert (linha["request_id"], linha["rodada_id"]) == (
            "req-sintetico-1",
            "rodada-sintetica-1",
        )
        assert (gravado["carga"]["request_id"], gravado["carga"]["rodada_id"]) == (
            "req-sintetico-1",
            "rodada-sintetica-1",
        )


def test_sem_contexto_de_log_a_carga_nao_leva_correlacao_inventada(arm):
    ciclo, _ = montar(arm)
    ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
    assert "request_id" not in eventos(arm, "run-1")[0]["carga"]
    assert "rodada_id" not in eventos(arm, "run-1")[0]["carga"]


def test_recusa_nao_deixa_linha_de_log(arm):
    ciclo, _ = montar(arm)
    ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
    with CapturaLog() as log, pytest.raises(ExecucaoInvalida):
        ciclo.concluir(WS_A, "run-1")
    assert log.linhas == []


def test_o_log_redige_segredo_de_formato_conhecido_no_motivo(arm):
    """O motivo é texto do chamador e não deve levar segredo; o log redige o que reconhece."""
    ciclo, _ = montar(arm)
    ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
    ciclo.iniciar(WS_A, "run-1")
    with CapturaLog() as log:
        ciclo.falhar(WS_A, "run-1", "falhou com Bearer abcdefghijklmnop123456")
    assert "abcdefghijklmnop123456" not in json.dumps(log.linhas)


# ---------------------------------------------------------------- término de WorkItem
def test_termino_de_item_acrescenta_evento_sem_recurso_nem_resultado(arm):
    ciclo, _ = montar(arm)
    ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
    [item] = criar_itens(arm, "run-1", 1)
    ciclo.iniciar(WS_A, "run-1")
    tomar(arm, item, "2026-12-01T13:00:00+00:00")
    with CapturaLog() as log:
        evento = terminar(
            arm, ciclo, item, resultado={"conteudo": "texto coletado sintetico"}
        )
    assert evento.evento == "item_concluido" and evento.sequencia == 3
    assert evento.carga == {
        "work_item_id": item,
        "acao": "coletar",
        "estado": "concluido",
        "tentativas": 1,
    }
    assert "texto coletado sintetico" not in json.dumps(
        log.linhas
    ) and "recurso-1" not in json.dumps(log.linhas)
    assert [linha["evento"] for linha in log.linhas] == ["item_concluido"]


@pytest.mark.parametrize(
    ("estado", "nome"), [("falhou", "item_falhou"), ("cancelado", "item_cancelado")]
)
def test_termino_de_item_falho_ou_cancelado_tem_o_proprio_nome(arm, estado, nome):
    ciclo, _ = montar(arm)
    ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
    [item] = criar_itens(arm, "run-1", 1)
    assert terminar(arm, ciclo, item, estado=estado).evento == nome


def test_termino_de_item_invalido_e_recusado_sem_gravar_evento(arm):
    ciclo, _ = montar(arm)
    ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
    ciclo.criar_avulsa(WS_A, investigation_run_id="run-2")
    [pendente] = criar_itens(arm, "run-1", 1)
    [de_outra] = criar_itens(arm, "run-2", 1)
    antes = (nomes(arm, "run-1"), nomes(arm, "run-2"))
    registrar = ciclo.eventos.registrar_termino_item
    with pytest.raises(ExecucaoInvalida):  # ainda pendente: não terminou
        registrar(WS_A, "run-1", pendente)
    with pytest.raises(ExecucaoInvalida):  # item de outra execução
        registrar(WS_A, "run-1", de_outra)
    with pytest.raises(ExecucaoInvalida):  # item que não existe
        registrar(WS_A, "run-1", "nao-existe")
    with pytest.raises(ExecucaoInvalida):  # item de outro Workspace
        registrar(WS_B, "run-1", pendente)
    with pytest.raises(ExecucaoInvalida):
        registrar(WS_A, "run-1", "")
    assert (nomes(arm, "run-1"), nomes(arm, "run-2")) == antes


def test_item_terminado_e_evento_desfazem_juntos(arm):
    ciclo, _ = montar(arm)
    ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
    [item] = criar_itens(arm, "run-1", 1)
    antes = (arm.execucao.obter_work_item(WS_A, item), nomes(arm, "run-1"))
    with pytest.raises(RuntimeError), ciclo.eventos.transacao():
        terminar(arm, ciclo, item)
        raise RuntimeError("falha depois do término")
    assert (arm.execucao.obter_work_item(WS_A, item), nomes(arm, "run-1")) == antes


# ---------------------------------------------------------------- limites do evento
def test_carga_grande_ou_nao_serializavel_e_recusada_sem_consumir_sequencia(arm):
    ciclo, _ = montar(arm)
    ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
    for carga in ({"x": "a" * 70_000}, {"x": object()}):
        with pytest.raises(ExecucaoInvalida):
            ciclo.eventos.registrar(WS_A, "run-1", "evento_sintetico", carga)
    with pytest.raises(ExecucaoInvalida):
        ciclo.eventos.registrar(WS_A, "run-1", "e" * 101)
    assert sequencias(arm, "run-1") == [1]
    ciclo.eventos.registrar(WS_A, "run-1", "evento_sintetico", {"ok": 1})
    assert sequencias(arm, "run-1") == [1, 2]


def test_o_relogio_do_evento_e_o_injetado(arm):
    ciclo, relogio = montar(arm)
    ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
    relogio.avancar(hours=2)
    ciclo.iniciar(WS_A, "run-1")
    horas = [e["ts"][:13] for e in eventos(arm, "run-1")]
    assert horas == [INICIO.strftime("%Y-%m-%dT%H"), "2026-12-01T14"]
