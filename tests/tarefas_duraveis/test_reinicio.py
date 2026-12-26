"""Critério (b) da #148: reiniciar no meio de uma tarefa não a perde e não repete item concluído.

O reinício é simulado como nos testes da recuperação (#147): o "processo" cai (uma `Queda`, que não
é `Exception`, atravessa todas as fronteiras de erro), outro `Tarefas` abre o mesmo banco com o
relógio já adiante, e a subida (`na_subida`, ou o `lifespan` do app) recupera uma vez.
"""

import threading

import pytest

pytest.importorskip("fastapi")
from apoio import (  # noqa: E402
    historico_do_banco,
    URL_A,
    URL_B,
    URL_C,
    Buscador,
    Relogio,
    csv_de,
    esperar,
    esperar_estado,
    eventos_do_banco,
    itens_do_banco,
    ligar,
    montar,
)
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.web.app import criar_app  # noqa: E402

LEASE_S = 60.0


def _lote(tarefas, tmp_path, urls=(URL_A, URL_B, URL_C)):
    return tarefas.processar_planilha(csv_de(tmp_path, urls))


def _cair(tmp_path, relogio, *, cair_na=2, urls=(URL_A, URL_B, URL_C)):
    """Um primeiro processo que cai na coleta `cair_na`. Devolve o id da tarefa e o buscador dele."""
    buscador = Buscador(cair_na=cair_na)
    antes = montar(tmp_path, ligar(tmp_path, relogio), buscador)
    tarefa = _lote(antes, tmp_path, urls)
    antes._exec.shutdown(wait=True)  # noqa: SLF001 — a thread do executor termina com a Queda
    assert len(buscador.urls) == cair_na
    return tarefa, buscador


def _segurar_executor(tarefas):
    """Ocupa a única thread do executor: o que for agendado depois fica `na_fila` até a soltura."""
    solta = threading.Event()
    tarefas._exec.submit(lambda: solta.wait(10))  # noqa: SLF001
    return solta


def test_queda_no_meio_nao_perde_a_tarefa_nem_repete_item_concluido(tmp_path):
    relogio = Relogio()
    tarefa, antes = _cair(tmp_path, relogio)
    assert antes.urls == [URL_A, URL_B]
    id_ = tarefa["id"]
    estados = {
        i["acao"] + i["escopo"]: i["estado"] for i in itens_do_banco(tmp_path, id_)
    }
    assert list(estados.values()).count("concluido") == 2  # preparar e a 1ª coleta
    assert (
        list(estados.values()).count("em_execucao") == 1
    )  # a coleta que a queda deixou
    relogio.avancar(LEASE_S * 2)  # o lease do item morto vence

    depois = Buscador()
    tarefas = montar(tmp_path, ligar(tmp_path, relogio), depois)
    solta = _segurar_executor(tarefas)
    try:
        # Antes da subida, o banco ainda diz `rodando`; a subida o põe de volta na fila.
        relatorio = tarefas.na_subida()
        assert relatorio.recuperadas == (id_,) and relatorio.retomadas == (id_,)
        visto = tarefas.obter(id_)
        assert visto["estado"] == "na_fila" and visto["etapa"] == "Na fila"
        assert visto["feitos"] == 1 and visto["total"] == 6  # a coleta A está feita
        assert [t["id"] for t in tarefas.listar()] == [id_]
    finally:
        solta.set()

    fim = esperar_estado(tarefas, id_)
    assert fim["estado"] == "concluida", fim
    assert depois.urls == [URL_B, URL_C]  # a coleta A não se repete
    assert (fim["feitos"], fim["total"]) == (6, 6)
    eventos = [e["evento"] for e in eventos_do_banco(tmp_path, id_)]
    assert eventos.count("item_concluido") == 7  # cada item termina uma vez só
    assert (
        eventos.count("execucao_iniciada") == 2 and eventos[-1] == "execucao_concluida"
    )
    historico = historico_do_banco(tmp_path).listar()
    assert [(lote["estado"], lote["ativo"]) for lote in historico] == [
        ("concluido", True)
    ]
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


def test_o_lifespan_do_app_recupera_e_termina_a_tarefa_sem_ninguem_pedir(tmp_path):
    relogio = Relogio()
    tarefa, _ = _cair(tmp_path, relogio, urls=(URL_A, URL_B))
    relogio.avancar(LEASE_S * 2)
    depois = Buscador()
    tarefas = montar(tmp_path, ligar(tmp_path, relogio), depois)
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)
    with TestClient(app) as cliente:
        esperar(
            lambda: (
                cliente.get(f"/api/tarefas/{tarefa['id']}").json()["estado"]
                == "concluida"
            )
        )
        listagem = cliente.get("/api/tarefas").json()
        assert [(t["id"], t["estado"]) for t in listagem] == [
            (tarefa["id"], "concluida")
        ]
    assert depois.urls == [URL_B]


def test_subida_dentro_do_lease_espera_o_item_do_outro_dono_vencer(tmp_path):
    relogio = Relogio()
    tarefa, _ = _cair(tmp_path, relogio, urls=(URL_A, URL_B))
    relogio.avancar(10)  # o lease do item morto ainda vale
    esperas: list[float] = []

    def esperar_passo(segundos):
        esperas.append(segundos)
        relogio.avancar(LEASE_S)  # cada espera deixa o tempo andar

    depois = Buscador()
    tarefas = montar(tmp_path, ligar(tmp_path, relogio, esperar=esperar_passo), depois)
    relatorio = tarefas.na_subida()
    assert relatorio.recuperadas == () and relatorio.retomadas == (tarefa["id"],)
    fim = esperar_estado(tarefas, tarefa["id"])
    assert fim["estado"] == "concluida", fim
    assert len(esperas) >= 1
    assert depois.urls == [
        URL_B
    ]  # nada do item vivo foi tocado antes de o lease vencer
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


def test_na_subida_so_recupera_uma_vez(tmp_path):
    relogio = Relogio()
    tarefa, _ = _cair(tmp_path, relogio, urls=(URL_A, URL_B))
    relogio.avancar(LEASE_S * 2)
    tarefas = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    solta = _segurar_executor(tarefas)
    try:
        primeiro = tarefas.na_subida()
        segundo = tarefas.na_subida()
        assert segundo is primeiro
    finally:
        solta.set()
    esperar_estado(tarefas, tarefa["id"])
    recuperacao = [
        e["evento"]
        for e in eventos_do_banco(tmp_path, tarefa["id"])
        if e["carga"].get("origem") == "recuperacao"
    ]
    # rodando -> pausando -> pausada -> na_fila: o caminho da recuperação, uma vez só
    assert recuperacao == [
        "execucao_pausa_pedida",
        "execucao_pausada",
        "execucao_retomada",
    ]
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


def test_pausada_e_cancelada_continuam_como_estavam_e_nada_roda(tmp_path):
    relogio = Relogio()
    parar = Buscador(parar_na=1)
    antes = montar(tmp_path, ligar(tmp_path, relogio), parar)
    pausada = _lote(antes, tmp_path, (URL_A, URL_B))
    assert parar.chegou.wait(10)
    antes.pausar(pausada["id"])
    parar.liberar.set()
    esperar_estado(antes, pausada["id"], ("pausada",))

    # A consulta usa o mesmo buscador. A próxima coleta precisa de sinais novos.
    parar.chegou.clear()
    parar.liberar.clear()
    parar.parar_na = len(parar.urls) + 1
    cancelada = antes.consultar_url(URL_C)
    try:
        if not parar.chegou.wait(10):
            pytest.fail("A consulta não chegou à coleta")
        antes.cancelar(cancelada["id"])
    finally:
        parar.liberar.set()
    esperar_estado(antes, cancelada["id"], ("cancelada",))
    antes._exec.shutdown(wait=True)  # noqa: SLF001
    relogio.avancar(LEASE_S * 5)

    depois = Buscador()
    tarefas = montar(tmp_path, ligar(tmp_path, relogio), depois)
    relatorio = tarefas.na_subida()
    assert relatorio.recuperadas == () and relatorio.retomadas == ()
    assert {t["id"]: t["estado_execucao"] for t in tarefas.listar()} == {
        pausada["id"]: "pausada",
        cancelada["id"]: "cancelada",
    }
    assert depois.urls == [] and depois.aberturas == 0
    retomada = tarefas.retomar(pausada["id"])
    assert retomada["estado"] == "na_fila"
    assert esperar_estado(tarefas, pausada["id"])["estado"] == "concluida"
    assert depois.urls == [URL_B]
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


def test_tarefa_ainda_na_fila_antes_do_reinicio_roda_depois_dele(tmp_path):
    relogio = Relogio()
    antes = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    solta = _segurar_executor(antes)
    tarefa = antes.consultar_url(URL_A)
    assert tarefa["estado"] == "na_fila"
    # O processo some antes de o executor chegar nela (a thread presa nunca solta o trabalho).
    antes._exec.shutdown(wait=False, cancel_futures=True)  # noqa: SLF001
    solta.set()

    depois = Buscador()
    tarefas = montar(tmp_path, ligar(tmp_path, relogio), depois)
    assert tarefas.na_subida().retomadas == (tarefa["id"],)
    fim = esperar_estado(tarefas, tarefa["id"])
    assert fim["estado"] == "concluida" and fim["resultado_id"]
    assert depois.urls == [URL_A]
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


def test_historico_de_lote_que_ficou_para_tras_e_alinhado_na_subida(tmp_path):
    relogio = Relogio()
    antes = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    tarefa = _lote(antes, tmp_path, (URL_A,))
    esperar_estado(antes, tarefa["id"])
    antes._exec.shutdown(wait=True)  # noqa: SLF001
    # Um lote de antes da #195, que a execução terminou sem o alinhar: o lote ficou `rodando`.
    historico = antes.historico
    historico.atualizar(tarefa["lote_id"], estado="rodando")
    assert historico.listar()[0]["estado"] == "rodando"

    tarefas = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    relatorio = tarefas.na_subida()
    assert relatorio.lotes_reconciliados == (tarefa["lote_id"],)
    (lote,) = tarefas.historico.listar()
    assert lote["estado"] == "concluido"
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001
