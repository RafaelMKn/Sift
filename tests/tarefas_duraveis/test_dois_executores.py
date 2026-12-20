"""Rodada 2 do QA: dois apps sobre o mesmo SQLite nunca têm duas coletas ao mesmo tempo na mesma tarefa.

O segundo app só fecha um pedido de pausa ou de cancelamento, e só inicia uma tarefa na fila, depois
de o item do primeiro terminar ou de o lease dele vencer. Relógio injetado; sem `sleep` longo.
"""

import threading
import time
from contextlib import contextmanager

import pytest

pytest.importorskip("fastapi")
from apoio import (  # noqa: E402
    URL_A,
    URL_B,
    URL_C,
    WS,
    Buscador,
    Relogio,
    csv_de,
    esperar,
    esperar_estado,
    execucao_do_banco,
    itens_do_banco,
    ligar,
    montar,
)

from test_pipeline import ok  # noqa: E402

from raio_x.execucao.ciclo import Ciclo  # noqa: E402
from raio_x.execucao.fila import Fila  # noqa: E402
from raio_x.web.tarefas_duraveis import _Passada  # noqa: E402

LEASE_S = 60.0


def _em_execucao(tmp_path, id_):
    return [i for i in itens_do_banco(tmp_path, id_) if i["estado"] == "em_execucao"]


def _estado(tmp_path, id_):
    return execucao_do_banco(tmp_path, id_)["estado"]


@pytest.mark.parametrize(
    ("pedido", "aberto", "fechada"),
    [("pausar", "pausando", "pausada"), ("cancelar", "cancelando", "cancelada")],
)
def test_subida_nao_fecha_pedido_enquanto_o_outro_app_tem_o_item(
    tmp_path, pedido, aberto, fechada
):
    relogio = Relogio()
    primeiro_buscador = Buscador(parar_na=1)
    primeiro = montar(tmp_path, ligar(tmp_path, relogio), primeiro_buscador)
    tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A, URL_B, URL_C]))
    id_ = tarefa["id"]
    assert primeiro_buscador.chegou.wait(10)
    assert getattr(primeiro, pedido)(id_)["estado"] == aberto

    visto_na_espera = []

    def esperar_passo(segundos):
        # O segundo app está esperando o lease: o pedido ainda não pode estar fechado.
        visto_na_espera.append(
            (_estado(tmp_path, id_), len(_em_execucao(tmp_path, id_)))
        )
        if len(visto_na_espera) == 1:
            primeiro_buscador.liberar.set()  # o primeiro app termina a coleta e fecha o pedido
            esperar(lambda: _estado(tmp_path, id_) == fechada)
        relogio.avancar(1)

    segundo_buscador = Buscador()
    segundo = montar(
        tmp_path, ligar(tmp_path, relogio, esperar=esperar_passo), segundo_buscador
    )
    relatorio = segundo.na_subida()
    assert relatorio.retomadas == (id_,)
    esperar(lambda: segundo._exec._work_queue.empty())  # noqa: SLF001
    segundo._exec.shutdown(wait=True)  # noqa: SLF001
    primeiro._exec.shutdown(wait=True)  # noqa: SLF001

    assert visto_na_espera[0] == (aberto, 1)  # pedido aberto, item do primeiro vivo
    assert _estado(tmp_path, id_) == fechada
    assert not _em_execucao(tmp_path, id_)
    assert segundo_buscador.urls == [] and primeiro_buscador.urls == [URL_A]


def test_pausada_por_lease_vencido_so_depois_do_vencimento(tmp_path):
    relogio = Relogio()
    primeiro_buscador = Buscador(parar_na=1)
    primeiro = montar(tmp_path, ligar(tmp_path, relogio), primeiro_buscador)
    tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A, URL_B]))
    id_ = tarefa["id"]
    assert primeiro_buscador.chegou.wait(10)
    primeiro.pausar(id_)
    esperas = []

    def esperar_passo(segundos):
        esperas.append(_estado(tmp_path, id_))
        relogio.avancar(LEASE_S + 1)  # o dono do item sumiu: o lease vence

    segundo = montar(tmp_path, ligar(tmp_path, relogio, esperar=esperar_passo))
    segundo.na_subida()
    esperar(lambda: _estado(tmp_path, id_) == "pausada")
    assert esperas == ["pausando"]  # esperou uma vez, ainda com o pedido aberto
    primeiro_buscador.liberar.set()
    primeiro._exec.shutdown(wait=True)  # noqa: SLF001
    segundo._exec.shutdown(wait=True)  # noqa: SLF001


def test_retomar_nao_comeca_enquanto_outro_dono_tem_item_da_tarefa(tmp_path):
    """Tarefa na fila com um item em execução de outro dono: só segue quando o lease vence."""
    relogio = Relogio()
    primeiro = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    solta = _segurar(primeiro)
    tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A, URL_B]))
    id_ = tarefa["id"]
    primeiro._exec.shutdown(wait=False, cancel_futures=True)  # noqa: SLF001
    solta.set()
    execucao = ligar(tmp_path, relogio)
    with (
        execucao.abrir() as porta
    ):  # outro dono tomou um item e a tarefa voltou à fila com ele vivo
        ciclo = Ciclo(porta, agora=relogio)
        ciclo.iniciar(WS, id_)
        tomado = Fila(porta, WS, relogio=relogio).tomar(
            "outro-app", duracao_lease_s=LEASE_S, investigation_run_id=id_
        )
        assert tomado is not None
        ciclo.pedir_pausa(WS, id_)
        ciclo.fechar_pedido(WS, id_)
        ciclo.retomar(WS, id_)
    assert _estado(tmp_path, id_) == "na_fila" and len(_em_execucao(tmp_path, id_)) == 1

    vistos = []
    buscador = Buscador()

    def esperar_passo(segundos):
        vistos.append((_estado(tmp_path, id_), len(buscador.urls)))
        relogio.avancar(LEASE_S + 1)

    segundo = montar(
        tmp_path, ligar(tmp_path, relogio, esperar=esperar_passo), buscador
    )
    segundo.na_subida()
    assert esperar_estado(segundo, id_)["estado"] == "concluida"
    assert vistos == [("na_fila", 0)]  # nada rodou, nem o início, antes do lease vencer
    segundo._exec.shutdown(wait=True)  # noqa: SLF001


def _segurar(tarefas):
    solta = threading.Event()
    tarefas._exec.submit(lambda: solta.wait(10))  # noqa: SLF001
    return solta


class _Revezamento:
    """Buscador dos dois apps: cada coleta espera o teste e conta quantas rodam ao mesmo tempo."""

    def __init__(self):
        self.urls: list[str] = []
        self.ativas = self.max_ativas = 0
        self._trava = threading.Lock()
        self.chegou = [threading.Event() for _ in range(10)]
        self.liberar = [threading.Event() for _ in range(10)]

    @contextmanager
    def __call__(self):
        yield self._buscar

    def _buscar(self, url):
        with self._trava:
            n = len(self.urls)
            self.urls.append(url)
            self.ativas += 1
            self.max_ativas = max(self.max_ativas, self.ativas)
        self.chegou[n].set()
        assert self.liberar[n].wait(10), "o teste não liberou a coleta"
        with self._trava:
            self.ativas -= 1
        return ok(url)


def _parar_no_intervalo(monkeypatch, tarefas, depois):
    """Segura `tarefas` no intervalo entre dois itens (antes de fechar o pedido), quando `depois()` for verdade."""
    no_intervalo, seguir = threading.Event(), threading.Event()
    fechar_pedido = _Passada._fechar_pedido  # noqa: SLF001

    def com_intervalo(self):
        if self.dono is tarefas._duravel and depois() and not no_intervalo.is_set():  # noqa: SLF001
            no_intervalo.set()
            assert seguir.wait(10), "o teste não liberou o app parado no intervalo"
        return fechar_pedido(self)

    monkeypatch.setattr(_Passada, "_fechar_pedido", com_intervalo)
    return no_intervalo, seguir


def test_dois_apps_na_mesma_execucao_nunca_tem_dois_itens_em_execucao(
    tmp_path, monkeypatch
):
    """Depois da adoção, o adotante toma o item que o dono original deixa livre; o dono não toma outro."""
    relogio = Relogio()  # parado: nenhum lease vence durante o teste

    def esperar_pouco(_segundos):
        time.sleep(0.005)

    busca = _Revezamento()
    primeiro = montar(tmp_path, ligar(tmp_path, relogio, esperar=esperar_pouco), busca)
    segundo = montar(tmp_path, ligar(tmp_path, relogio, esperar=esperar_pouco), busca)

    # O primeiro app para num intervalo entre itens, logo depois da coleta 1: aí o segundo toma a 2.
    no_intervalo, seguir = _parar_no_intervalo(
        monkeypatch, primeiro, busca.liberar[0].is_set
    )

    tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A, URL_B, URL_C]))
    id_ = tarefa["id"]
    assert busca.chegou[0].wait(10)  # o primeiro app segura a coleta 1
    segundo.na_subida()  # o segundo adota a execução e espera o lease
    busca.liberar[0].set()
    assert no_intervalo.wait(10)  # o primeiro terminou a coleta 1 e parou entre itens
    assert busca.chegou[1].wait(10)  # o segundo toma a coleta 2 e a segura
    seguir.set()  # o primeiro volta a tentar tomar um item

    time.sleep(0.3)  # tempo de sobra para o primeiro app tomar mais um item, se pudesse
    assert len(busca.urls) == 2, busca.urls
    assert len(_em_execucao(tmp_path, id_)) == 1
    busca.liberar[1].set()
    assert busca.chegou[2].wait(10)  # a coleta 3 vai a quem tomar primeiro; ainda um só
    time.sleep(0.1)
    assert len(busca.urls) == 3 and len(_em_execucao(tmp_path, id_)) == 1
    busca.liberar[2].set()

    assert esperar_estado(primeiro, id_)["estado"] == "concluida"
    assert busca.max_ativas == 1
    assert sorted(busca.urls) == [URL_A, URL_B, URL_C]  # nenhuma coleta repetida
    primeiro._exec.shutdown(wait=True)  # noqa: SLF001
    segundo._exec.shutdown(wait=True)  # noqa: SLF001


PEDIDOS = [("pausar", "pausando", "pausada"), ("cancelar", "cancelando", "cancelada")]


@pytest.mark.parametrize(("pedido", "aberto", "fechada"), PEDIDOS)
def test_dois_apps_pedido_nao_fecha_no_laco_com_item_de_outro_app(
    tmp_path, monkeypatch, pedido, aberto, fechada
):
    """Rodada 4 (achado 1): o dono antigo, de volta ao laço, só fecha o pedido sem lease vivo do adotante."""
    relogio = Relogio()  # parado: nenhum lease vence durante o teste

    def esperar_pouco(_segundos):
        time.sleep(0.005)

    busca = _Revezamento()
    primeiro = montar(tmp_path, ligar(tmp_path, relogio, esperar=esperar_pouco), busca)
    segundo = montar(tmp_path, ligar(tmp_path, relogio, esperar=esperar_pouco), busca)
    no_intervalo, seguir = _parar_no_intervalo(
        monkeypatch, primeiro, busca.liberar[0].is_set
    )
    tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A, URL_B, URL_C]))
    id_ = tarefa["id"]
    assert busca.chegou[0].wait(10)
    segundo.na_subida()  # adota a execução e espera o lease do primeiro
    busca.liberar[0].set()
    assert no_intervalo.wait(10)  # o primeiro acabou a coleta 1 e está entre dois itens
    assert busca.chegou[1].wait(10)  # o segundo toma a coleta 2 e a segura
    assert getattr(segundo, pedido)(id_)["estado"] == aberto
    seguir.set()  # o primeiro volta ao laço com o pedido aberto e o item do segundo vivo

    time.sleep(0.3)  # tempo de sobra para o primeiro app fechar o pedido, se pudesse
    assert _estado(tmp_path, id_) == aberto
    assert len(_em_execucao(tmp_path, id_)) == 1
    busca.liberar[1].set()  # o segundo termina a coleta 2 e só então o pedido fecha
    esperar_estado(primeiro, id_, (fechada,))
    assert not _em_execucao(tmp_path, id_)
    assert busca.urls == [URL_A, URL_B]  # nenhuma coleta depois do pedido
    primeiro._exec.shutdown(wait=True)  # noqa: SLF001
    segundo._exec.shutdown(wait=True)  # noqa: SLF001


@pytest.mark.parametrize(("pedido", "aberto", "fechada"), PEDIDOS)
def test_pedido_nao_fecha_no_laco_com_lease_vivo_de_outro_dono(
    tmp_path, monkeypatch, pedido, aberto, fechada
):
    """Rodada 4 (achado 1), com uma instância: o lease vivo é de um consumidor de fora."""
    relogio = Relogio()
    buscador = Buscador(parar_na=1)
    app = montar(
        tmp_path,
        ligar(tmp_path, relogio, esperar=lambda _s: time.sleep(0.005)),
        buscador,
    )
    no_intervalo, seguir = _parar_no_intervalo(
        monkeypatch, app, buscador.liberar.is_set
    )
    tarefa = app.processar_planilha(csv_de(tmp_path, [URL_A, URL_B, URL_C]))
    id_ = tarefa["id"]
    assert buscador.chegou.wait(10)
    buscador.liberar.set()
    assert no_intervalo.wait(10)  # o app acabou a coleta 1 e está entre dois itens
    with ligar(
        tmp_path, relogio
    ).abrir() as porta:  # outro processo toma um item e pede o pedido
        tomado = Fila(porta, WS, relogio=relogio).tomar(
            "outro-app", duracao_lease_s=LEASE_S, investigation_run_id=id_
        )
        assert tomado is not None
        getattr(Ciclo(porta, agora=relogio), _PEDIDO_DO_CICLO[pedido])(WS, id_)
    assert _estado(tmp_path, id_) == aberto
    seguir.set()

    time.sleep(0.3)
    assert _estado(tmp_path, id_) == aberto  # lease vivo: o pedido segue aberto
    assert len(_em_execucao(tmp_path, id_)) == 1
    relogio.avancar(LEASE_S + 1)  # o outro dono sumiu: o lease vence e o pedido fecha
    esperar_estado(app, id_, (fechada,))
    assert not _em_execucao(tmp_path, id_)
    assert buscador.urls == [URL_A]  # a coleta do outro dono nem chegou a rodar aqui
    app._exec.shutdown(wait=True)  # noqa: SLF001


_PEDIDO_DO_CICLO = {"pausar": "pedir_pausa", "cancelar": "pedir_cancelamento"}
