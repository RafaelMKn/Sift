"""Falha de um site não derruba o lote (#274). Só dados sintéticos, sem rede."""

import asyncio
import json
import logging

import pytest

from raio_x.coleta import ERRO_INESPERADO, coletar

PRIMEIRO = "https://www.example-primeira.com.br/"
SEGUNDO = "https://www.example-segunda.com.br/"
MARCADOR = "trecho-sintetico-da-pagina"


def _ok(url: str) -> dict:
    return {
        "status": 200,
        "url_final": url,
        "evidencia_loja": True,
        "markdown": f"loja {url}",
    }


def _sem_hora(registro: dict) -> dict:
    return {k: v for k, v in registro.items() if k not in ("coletado_em", "id")}


def _que_levanta(alvo: str, erro: BaseException):
    chamadas: list[str] = []

    def buscar(url: str) -> dict:
        chamadas.append(url)
        if url.startswith(alvo):
            raise erro
        return _ok(url)

    return buscar, chamadas


@pytest.mark.parametrize("ordem", [(PRIMEIRO, SEGUNDO), (SEGUNDO, PRIMEIRO)])
def test_issue_274_erro_inesperado_vira_falha_so_daquele_site(ordem, caplog):
    buscar, _ = _que_levanta(PRIMEIRO, RuntimeError(MARCADOR))

    with caplog.at_level(logging.INFO, logger="sift"):
        lote = {r["url_bruta"]: r for r in coletar(ordem, buscar)}

    falha = lote[PRIMEIRO]
    assert falha["status_coleta"] == "inconclusiva"
    assert falha["pendencia"] == ERRO_INESPERADO == "erro_inesperado_no_site"
    assert falha["evidencia"] is None
    assert _sem_hora(lote[SEGUNDO]) == _sem_hora(coletar([SEGUNDO], _ok)[0])
    assert MARCADOR not in json.dumps(list(lote.values()))
    assert ERRO_INESPERADO in caplog.messages
    assert MARCADOR not in caplog.text
    assert [r.tipo_erro for r in caplog.records if r.message == ERRO_INESPERADO] == [
        "RuntimeError"
    ]


def test_issue_274_erro_na_recuperacao_do_404_nao_deixa_registro_pela_metade():
    interna = f"{PRIMEIRO}produtos"

    def buscar(url: str) -> dict:
        if url == interna:
            return {**_ok(url), "status": 404}
        if url == PRIMEIRO:
            raise RuntimeError(MARCADOR)
        return _ok(url)

    falha, outro = coletar([interna, SEGUNDO], buscar)

    assert (falha["status_coleta"], falha["pendencia"]) == (
        "inconclusiva",
        ERRO_INESPERADO,
    )
    assert (falha["tentativas"], falha["evidencia"]) == ([], None)
    assert outro["status_coleta"] == "ok"


@pytest.mark.parametrize(
    "erro", [KeyboardInterrupt(), SystemExit(3), asyncio.CancelledError()]
)
def test_issue_274_cancelamento_e_interrupcao_se_propagam(erro):
    buscar, chamadas = _que_levanta(PRIMEIRO, erro)

    with pytest.raises(type(erro)):
        coletar([PRIMEIRO, SEGUNDO], buscar)

    assert chamadas == [PRIMEIRO]
