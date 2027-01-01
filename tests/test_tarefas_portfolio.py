"""O lote e a consulta usam um snapshot do portfólio da saída raiz."""

import time
from contextlib import contextmanager

import pytest

from raio_x.arquivos import ler_json_resultado
from raio_x.portfolio import Portfolio
from raio_x.web.tarefas import Tarefas

from test_pipeline import VerificadorFalso, escrever_csv, ok


def _esperar(tarefas: Tarefas, tarefa: dict) -> dict:
    prazo = time.monotonic() + 5
    while time.monotonic() < prazo:
        atual = tarefas.obter(tarefa["id"])
        if atual and atual["estado"] in ("concluida", "falhou"):
            assert atual["estado"] == "concluida", atual
            return atual
        time.sleep(0.01)
    raise AssertionError("Tarefa não terminou")


@pytest.mark.parametrize("tipo", ["lote", "consulta"])
def test_tarefa_usa_portfolio_da_raiz_capturado_antes_da_coleta(
    tmp_path, monkeypatch, tipo
):
    saida = tmp_path / "saida"
    portfolio = Portfolio(saida)
    for oferta in portfolio.listar():
        portfolio.arquivar(oferta["id"])
    oferta = portfolio.criar(
        "Agendamento",
        "Atendimento",
        "Formulário",
        "Fila recorrente",
        categoria="Serviços",
    )
    portfolio.atualizar(
        oferta["id"], nome="Agenda comercial", criterio_3="Agendamento online"
    )
    esperado = [
        dict(
            nome="Agenda comercial",
            descricao="Atendimento",
            categoria="Serviços",
            criterios=["Agendamento online", "Fila recorrente"],
            criterio_3="Agendamento online",
            criterio_7="Fila recorrente",
            versao_matriz="v2",
        )
    ]
    leituras, chamadas = [], []
    carregar = Portfolio.produtos_ativos

    def contar_leitura(self):
        leituras.append("snapshot")
        return carregar(self)

    monkeypatch.setattr(Portfolio, "produtos_ativos", contar_leitura)

    @contextmanager
    def buscador():
        portfolio.atualizar(oferta["id"], criterio_7="Editado durante a coleta")
        yield ok

    def analisar(entrada):
        chamadas.append(entrada["produtos"])
        if len(chamadas) == 1:
            portfolio.arquivar(oferta["id"])
        return {"fit": []}

    tarefas = Tarefas(
        saida,
        fabrica_buscador=buscador,
        verificar_fn=VerificadorFalso(),
        analisar_fn=analisar,
    )
    if tipo == "lote":
        csv = escrever_csv(
            tmp_path,
            [(1, "https://example-a.com.br/"), (2, "https://example-b.com.br/")],
        )
        tarefa = _esperar(tarefas, tarefas.processar_planilha(csv))
        pasta, total = saida / "lotes" / tarefa["lote_id"], 2
    else:
        tarefa = _esperar(tarefas, tarefas.consultar_url("https://example-a.com.br/"))
        pasta, total = saida / "consultas" / tarefa["resultado_id"], 1
        assert not (pasta / "workspace" / "portfolio.json").exists()
        assert not (saida / "resultado.json").exists()

    assert chamadas == [esperado] * total
    assert leituras == ["snapshot"]
    resultado = ler_json_resultado(pasta / "resultado.json")
    assert len(resultado) == total
    assert all(reg["fit"] == [] for reg in resultado)
