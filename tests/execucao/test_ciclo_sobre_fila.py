"""O ciclo e os eventos (#147) sobre a fila de verdade (#146, já na main).

Aqui não há fila simulada por SQL: o executor toma e termina os itens pela `Fila`, no mesmo adaptador
do ciclo. Prova que as duas partes se compõem: a decisão do ciclo (`pode_tomar_item`) e a tomada do
item na mesma transação, o término do item e o RunEvent juntos, a pausa e o cancelamento entre os
itens, e a recuperação após reinício junto com os leases que a fila grava. Relógio injetado, sem
`sleep`, sem rede e sem dado real.
"""

import pytest
from ciclo_sintetico import Ids, Relogio, nomes, sequencias
from execucao_sintetica import WS_A

from raio_x.execucao.ciclo import Ciclo
from raio_x.execucao.fila import Fila

LEASE_S = 3600


def _montar(arm):
    relogio = Relogio()
    ciclo = Ciclo(arm.execucao, agora=relogio, gerar_id=Ids("ev"))
    fila = Fila(arm.execucao, WS_A, relogio=relogio, gerar_id=Ids("it"))
    return ciclo, fila, relogio


def _executar(arm, ciclo, fila, run_id, *, consumidor="w1", durante=None):
    """Executor mínimo sobre a fila real. Devolve os `(item, tentativa)` que tomou, em ordem."""
    tomados = []
    while ciclo.fechar_pedido(WS_A, run_id).estado == "rodando":
        with ciclo.eventos.transacao():
            if not ciclo.pode_tomar_item(WS_A, run_id):
                break
            item = fila.tomar(
                consumidor, duracao_lease_s=LEASE_S, investigation_run_id=run_id
            )
        if item is None:
            ciclo.concluir(WS_A, run_id)
            break
        tomados.append((item.work_item_id, item.tentativas))
        if durante is not None:
            durante(item.work_item_id)
        with ciclo.eventos.transacao():
            fila.concluir(item, resultado={"item": item.work_item_id})
            ciclo.eventos.registrar_termino_item(WS_A, run_id, item.work_item_id)
    return tomados


def _preparar(arm, ciclo, fila, run_id, quantos, *, iniciar=True):
    ciclo.criar_avulsa(WS_A, investigation_run_id=run_id)
    itens = [
        fila.enfileirar(run_id, "coletar", f"recurso-{n}", "home")[0].work_item_id
        for n in range(1, quantos + 1)
    ]
    if iniciar:
        ciclo.iniciar(WS_A, run_id)
    return itens


def _estado(arm, run_id):
    return arm.execucao.obter_execucao(WS_A, run_id)["estado"]


def _estados_dos_itens(arm, run_id):
    return {
        i["work_item_id"]: i["estado"]
        for i in arm.execucao.listar_work_items(WS_A, run_id)
    }


def test_execucao_completa_pela_fila_conclui_cada_item_uma_vez_com_o_evento(arm):
    ciclo, fila, _ = _montar(arm)
    itens = _preparar(arm, ciclo, fila, "run-a", 3)

    tomados = _executar(arm, ciclo, fila, "run-a")

    assert [t[0] for t in tomados] == itens
    assert {t[1] for t in tomados} == {1}
    assert _estado(arm, "run-a") == "concluida"
    assert set(_estados_dos_itens(arm, "run-a").values()) == {"concluido"}
    assert nomes(arm, "run-a").count("item_concluido") == 3
    assert sequencias(arm, "run-a") == list(range(1, len(sequencias(arm, "run-a")) + 1))


def test_pausa_pedida_no_meio_nao_deixa_a_fila_entregar_item_novo_e_a_retomada_continua(
    arm,
):
    ciclo, fila, _ = _montar(arm)
    itens = _preparar(arm, ciclo, fila, "run-a", 4)

    def pausar_no_primeiro(item_id):
        if item_id == itens[0]:
            ciclo.pedir_pausa(WS_A, "run-a")

    primeira = _executar(arm, ciclo, fila, "run-a", durante=pausar_no_primeiro)

    assert [t[0] for t in primeira] == itens[:1]
    assert _estado(arm, "run-a") == "pausada"
    # Pausada, a fila não entrega nada, nem por fora do ciclo.
    assert fila.tomar("w2", investigation_run_id="run-a") is None
    assert list(_estados_dos_itens(arm, "run-a").values()).count("pendente") == 3

    ciclo.retomar(WS_A, "run-a")
    ciclo.iniciar(WS_A, "run-a")
    segunda = _executar(arm, ciclo, fila, "run-a")

    assert [t[0] for t in segunda] == itens[1:]  # retoma de onde parou, sem repetir
    assert _estado(arm, "run-a") == "concluida"
    assert nomes(arm, "run-a").count("item_concluido") == 4


def test_cancelamento_no_meio_nao_deixa_a_fila_entregar_item_novo(arm):
    ciclo, fila, _ = _montar(arm)
    itens = _preparar(arm, ciclo, fila, "run-a", 3)

    def cancelar_no_primeiro(item_id):
        if item_id == itens[0]:
            ciclo.pedir_cancelamento(WS_A, "run-a")

    tomados = _executar(arm, ciclo, fila, "run-a", durante=cancelar_no_primeiro)

    assert [t[0] for t in tomados] == itens[:1]
    assert _estado(arm, "run-a") == "cancelada"
    assert fila.tomar("w2", investigation_run_id="run-a") is None
    assert list(_estados_dos_itens(arm, "run-a").values()).count("pendente") == 2


def test_termino_do_item_e_evento_andam_juntos_se_o_evento_falha_o_item_nao_termina(
    arm,
):
    ciclo, fila, _ = _montar(arm)
    _preparar(arm, ciclo, fila, "run-a", 1)
    item = fila.tomar("w1", duracao_lease_s=LEASE_S, investigation_run_id="run-a")
    antes = nomes(arm, "run-a")

    with pytest.raises(RuntimeError, match="queda"), ciclo.eventos.transacao():
        fila.concluir(item, resultado={"ok": True})
        ciclo.eventos.registrar_termino_item(WS_A, "run-a", item.work_item_id)
        raise RuntimeError("queda depois do evento")

    atual = arm.execucao.obter_work_item(WS_A, item.work_item_id)
    assert atual["estado"] == "em_execucao"
    assert atual["dono"] == "w1"
    assert nomes(arm, "run-a") == antes
    # O dono ainda pode terminar, agora de verdade.
    with ciclo.eventos.transacao():
        fila.concluir(item, resultado={"ok": True})
        ciclo.eventos.registrar_termino_item(WS_A, "run-a", item.work_item_id)
    assert nomes(arm, "run-a").count("item_concluido") == 1


def test_lease_valido_da_fila_mantem_a_execucao_na_recuperacao(arm):
    ciclo, fila, _ = _montar(arm)
    _preparar(arm, ciclo, fila, "run-a", 2)
    item = fila.tomar("w1", duracao_lease_s=LEASE_S, investigation_run_id="run-a")

    relatorio = ciclo.recuperar_apos_reinicio()

    assert relatorio.recuperadas == ()
    assert relatorio.mantidas == ((WS_A, "run-a"),)
    assert _estado(arm, "run-a") == "rodando"
    assert (
        arm.execucao.obter_work_item(WS_A, item.work_item_id)["estado"] == "em_execucao"
    )


@pytest.mark.parametrize("lease", ["vencido", "ilegivel", "sem_fuso"])
def test_lease_vencido_ou_ilegivel_solta_a_execucao_e_a_fila_devolve_o_item(arm, lease):
    ciclo, fila, relogio = _montar(arm)
    itens = _preparar(arm, ciclo, fila, "run-a", 3)
    # Um item já concluído antes da queda: não pode voltar.
    pronto = fila.tomar("w1", duracao_lease_s=LEASE_S, investigation_run_id="run-a")
    with ciclo.eventos.transacao():
        fila.concluir(pronto, resultado={"item": pronto.work_item_id})
        ciclo.eventos.registrar_termino_item(WS_A, "run-a", pronto.work_item_id)
    preso = fila.tomar("w1", duracao_lease_s=LEASE_S, investigation_run_id="run-a")
    assert preso.work_item_id == itens[1]
    if lease == "vencido":
        relogio.avancar(seconds=LEASE_S + 60)
    else:
        grava = "lixo" if lease == "ilegivel" else "2026-12-01T20:00:00"
        arm.tx.execute(
            "UPDATE work_item SET lease_expira_em = ? WHERE workspace_id = ? AND work_item_id = ?",
            (grava, WS_A, preso.work_item_id),
        )

    relatorio = ciclo.recuperar_apos_reinicio()

    # Para o ciclo, o lease que não vale não segura a execução...
    assert [(r.estado_anterior, r.estado_final) for r in relatorio.recuperadas] == [
        ("rodando", "na_fila")
    ]
    assert _estado(arm, "run-a") == "na_fila"
    # ... e a fila, pela mesma regra, devolve o item preso e preserva o concluído.
    liberados = fila.liberar_vencidos(investigation_run_id="run-a")
    assert [i.work_item_id for i in liberados] == [preso.work_item_id]
    assert _estados_dos_itens(arm, "run-a") == {
        itens[0]: "concluido",
        itens[1]: "pendente",
        itens[2]: "pendente",
    }

    ciclo.iniciar(WS_A, "run-a")
    tomados = _executar(arm, ciclo, fila, "run-a", consumidor="w2")

    # Só o que faltava roda: o concluído não é refeito.
    assert [t[0] for t in tomados] == itens[1:]
    assert dict(tomados)[itens[1]] == 2  # o item preso gastou a tentativa da queda
    assert _estado(arm, "run-a") == "concluida"
    assert nomes(arm, "run-a").count("item_concluido") == 3
