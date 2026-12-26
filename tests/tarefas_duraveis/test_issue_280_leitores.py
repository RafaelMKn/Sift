"""Quem lê o resultado aguenta a linha cuja URL não se interpreta (#280).

O lote entra pela API, com coleta, verificação e análise falsas, na tarefa em memória e na durável.
"""

import csv
import io
import json

import pytest

pytest.importorskip("fastapi")
from apoio import URL_A, URL_B, Buscador, montar  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402

from test_pipeline import VerificadorFalso  # noqa: E402
from test_web import _esperar  # noqa: E402

VOLATEIS = ("coletado_em", "rodada")
RUINS = [
    "https://[::1/x",
    "loja\u2100.example.com/",
    "exemplo.invalid:abc",
    "[contato@example-a.com.br",
]
IDS = ["colchete", "unicode", "porta", "entrada-d"]


def _memoria(tmp_path, analisar_fn, buscador):
    return Tarefas(
        tmp_path / "saida",
        fabrica_buscador=buscador,
        verificar_fn=VerificadorFalso(),
        analisar_fn=analisar_fn,
    )


def _duravel(tmp_path, analisar_fn, buscador):
    return montar(tmp_path, analisar_fn=analisar_fn, buscador=buscador)


@pytest.fixture(params=[_memoria, _duravel], ids=["memoria", "duravel"])
def abrir(request):
    def abrir_em(tmp_path, buscador=None):
        analisadas = []

        def analisar(entrada):
            analisadas.append(entrada["url_bruta"])
            return {"analise": None, "fit": []}

        tmp_path.mkdir(parents=True, exist_ok=True)
        app = criar_app(
            tmp_path / "saida",
            dist=tmp_path / "sem-dist",
            tarefas=request.param(tmp_path, analisar, buscador or Buscador()),
        )
        return TestClient(app), analisadas

    return abrir_em


def _enviar(cliente, linhas):
    texto = io.StringIO()
    escritor = csv.writer(texto)
    escritor.writerows([("id", "url_bruta"), *linhas])
    resposta = cliente.post(
        "/api/tarefas/lote/upload",
        files={"arquivo": ("leads.csv", texto.getvalue().encode())},
    )
    assert resposta.status_code == 202, resposta.text
    tarefa = _esperar(cliente, resposta.json()["id"])
    assert tarefa["estado"] == "concluida", tarefa


def _ler(cliente, rota):
    resposta = cliente.get(rota)
    assert resposta.status_code == 200, (rota, resposta.text)
    return resposta


def _sem_volateis(registro):
    return {k: v for k, v in registro.items() if k not in VOLATEIS}


def _leituras(cliente, ids):
    """As quatro rotas de leitura, por id, sem os carimbos de cada rodada."""
    fila = _ler(cliente, "/api/fila").json()["lojas"]
    texto = _ler(cliente, "/api/fila/exportar.csv").content.decode("utf-8-sig")
    planilha = list(csv.DictReader(io.StringIO(texto), delimiter=";"))
    fit = _ler(cliente, "/api/fit").json()["linhas"]
    return {
        "fila": {r["id"]: _sem_volateis(r) for r in fila},
        "csv": {r["id"]: _sem_volateis(r) for r in planilha},
        "fit": {r["id"]: r for r in fit},
        "loja": {
            i: _sem_volateis(_ler(cliente, f"/api/lojas/{i}").json()) for i in ids
        },
    }


@pytest.mark.parametrize("ruim", RUINS, ids=IDS)
def test_issue_280_lote_com_linha_ilegivel_nao_derruba_as_rotas(tmp_path, abrir, ruim):
    boas = [("1", URL_A), ("3", URL_B)]
    cliente, _ = abrir(tmp_path / "sem")
    _enviar(cliente, boas)
    esperado = _leituras(cliente, ["1", "3"])

    cliente, analisadas = abrir(tmp_path / "com")
    _enviar(cliente, [boas[0], ("2", ruim), boas[1]])
    obtido = _leituras(cliente, ["1", "2", "3"])

    assert set(obtido["fila"]) == {"1", "2", "3"}
    assert set(obtido["csv"]) == {"1", "2", "3"}
    for rota, linhas in esperado.items():
        assert set(linhas) == {"1", "3"}, rota
        assert {i: obtido[rota][i] for i in linhas} == linhas, rota
    assert obtido["loja"]["2"]["url_bruta"] == ruim
    assert obtido["loja"]["2"]["dominio"] is None
    assert ruim not in analisadas and len(analisadas) == 2


@pytest.mark.parametrize("ruim", RUINS, ids=IDS)
def test_issue_280_consulta_avulsa_ilegivel_abre_o_detalhe(tmp_path, abrir, ruim):
    cliente, _ = abrir(tmp_path)
    resposta = cliente.post("/api/tarefas/consulta", json={"url": ruim})
    assert resposta.status_code == 202, resposta.text
    tarefa = _esperar(cliente, resposta.json()["id"])
    assert tarefa["estado"] == "concluida", tarefa

    loja = _ler(cliente, f"/api/lojas/{tarefa['resultado_id']}").json()

    assert (loja["url_bruta"], loja["dominio"]) == (ruim, None)


def _consultar(cliente, url):
    return cliente.post(
        "/api/tarefas/consulta",
        content=json.dumps({"url": url}, ensure_ascii=True).encode("ascii"),
        headers={"content-type": "application/json"},
    )


@pytest.mark.integracao
@pytest.mark.parametrize("tamanho", [40, 2000])
def test_issue_290_consulta_escapada_recusa_sem_eco(tmp_path, abrir, tamanho):
    buscador = Buscador()
    cliente, analisadas = abrir(tmp_path, buscador)
    url = "https://example.com/?q=marcador".ljust(tamanho - 1, "x") + "\ud800"
    resposta = _consultar(cliente, url)
    assert resposta.status_code == 202, resposta.text
    assert "marcador" not in resposta.text
    tarefa = _esperar(cliente, resposta.json()["id"])
    assert tarefa["estado"] == "concluida", tarefa
    assert not buscador.urls
    assert not analisadas

    detalhe = _ler(cliente, f"/api/lojas/{tarefa['resultado_id']}")
    loja = detalhe.json()
    assert loja["decisao_guardrail"] == "BLOQUEADA"
    assert loja["status_coleta"] == "nao_acessada"
    assert loja["url_bruta"] == "[URL omitida]"
    assert loja["dominio"] is None
    assert "URL malformada: não foi possível interpretar" in [
        alerta["texto"] for alerta in loja["alertas"]
    ]
    assert "marcador" not in detalhe.text
    for rota in (
        "/api/tarefas",
        f"/api/tarefas/{tarefa['id']}",
        "/api/fila",
        "/api/fila/exportar.csv",
        "/api/fit",
        "/api/lotes",
    ):
        assert "marcador" not in _ler(cliente, rota).text


@pytest.mark.integracao
def test_issue_290_valida_tamanho_antes_de_omitir(tmp_path, abrir):
    buscador = Buscador()
    cliente, _ = abrir(tmp_path, buscador)
    for url in ("", "   ", "x" * 2000 + "\udfff"):
        resposta = _consultar(cliente, url)
        assert resposta.status_code == 422
        assert resposta.json() == {"detail": "Informe uma URL"}
    assert _ler(cliente, "/api/tarefas").json() == []
    assert not buscador.urls


@pytest.mark.integracao
def test_issue_290_consulta_preserva_acento_e_emoji(tmp_path, abrir):
    buscador = Buscador()
    cliente, _ = abrir(tmp_path, buscador)
    url = "https://example.com/?q=café😀"
    resposta = _consultar(cliente, url)
    assert resposta.status_code == 202
    tarefa = _esperar(cliente, resposta.json()["id"])
    assert tarefa["estado"] == "concluida"
    loja = _ler(cliente, f"/api/lojas/{tarefa['resultado_id']}").json()
    assert loja["url_bruta"] == url
    assert loja["decisao_guardrail"] == "APROVADA"
    assert loja["url_limpa"] == "https://example.com/?q=caf%C3%A9%F0%9F%98%80"
    assert buscador.urls == [loja["url_limpa"]]
