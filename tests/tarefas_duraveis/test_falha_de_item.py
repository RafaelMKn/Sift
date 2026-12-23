"""Na tarefa durável, o erro de um item continua sendo da fila (#278)."""

from contextlib import contextmanager

import pytest

from raio_x.coleta import ERRO_INESPERADO
from raio_x.web.tarefas_duraveis import LIMITE_TENTATIVAS_ITEM

from apoio import (
    URL_A,
    URL_B,
    URL_C,
    csv_de,
    esperar_estado,
    itens_do_banco,
    montar,
)
from test_pipeline import ok

MARCADOR = "marcador-sintetico-da-excecao"


def _fabrica(falhas: int):
    """O segundo site levanta nas primeiras `falhas` leituras; devolve também as URLs pedidas."""
    pedidas: list[str] = []

    def buscar(url: str) -> dict:
        pedidas.append(url)
        if url == URL_B and pedidas.count(URL_B) <= falhas:
            raise RuntimeError(MARCADOR)
        return ok(url)

    @contextmanager
    def abrir():
        yield buscar

    return abrir, pedidas


def _rodar(tmp_path, falhas: int):
    fabrica, pedidas = _fabrica(falhas)
    tarefas = montar(tmp_path, buscador=fabrica)
    tarefa = tarefas.processar_planilha(csv_de(tmp_path, [URL_A, URL_B, URL_C]))
    fim = esperar_estado(tarefas, tarefa["id"])
    coletas = {
        item["recurso"]: (item["estado"], item["tentativas"])
        for item in itens_do_banco(tmp_path, tarefa["id"])
        if item["acao"] == "coletar"
    }
    return fim, coletas, pedidas


def test_issue_278_tarefa_duravel_repete_so_o_item_que_falhou(tmp_path):
    fim, coletas, pedidas = _rodar(tmp_path, falhas=1)

    assert fim["estado_execucao"] == "concluida", fim
    assert coletas == {
        URL_A: ("concluido", 1),
        URL_B: ("concluido", 2),
        URL_C: ("concluido", 1),
    }
    assert sorted(pedidas) == [URL_A, URL_B, URL_B, URL_C]


@pytest.mark.parametrize("falhas", [LIMITE_TENTATIVAS_ITEM, 10])
def test_issue_278_tarefa_duravel_esgota_as_tentativas_pela_fila(tmp_path, falhas):
    fim, coletas, pedidas = _rodar(tmp_path, falhas)

    # Até a #302 a execução terminava `falhou` aqui; agora o site esgotado vira linha com falha.
    assert fim["estado_execucao"] == "concluida", fim
    assert coletas[URL_C] == ("concluido", 1)
    assert coletas[URL_A] == ("concluido", 1)
    assert coletas[URL_B][1] == LIMITE_TENTATIVAS_ITEM
    assert coletas[URL_B][0] == "falhou"
    assert pedidas.count(URL_B) == LIMITE_TENTATIVAS_ITEM
    assert ERRO_INESPERADO not in str(fim)
