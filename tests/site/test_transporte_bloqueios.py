"""Transporte do site (#169), critério 4: 403 e captcha encerram o domínio; 429 respeita o
Retry-After com teto. Relógio falso, servidor falso, sem rede."""

import httpx
import pytest
from transporte_falso import OUTRO, SITE, Limites, montar, pagina

from raio_x.site.transporte import Motivo

ROBOTS = f"{SITE}/robots.txt"


def resposta(status: int, corpo: bytes = b"", **cabecalhos: str) -> httpx.Response:
    return httpx.Response(
        status, headers={"content-type": "text/html", **cabecalhos}, content=corpo
    )


@pytest.mark.parametrize(
    ("status", "motivo"),
    [
        (403, Motivo.BLOQUEIO),
        (407, Motivo.BLOQUEIO),
        (451, Motivo.BLOQUEIO),
        (401, Motivo.EXIGE_LOGIN),
    ],
)
def test_status_de_bloqueio_encerra_o_dominio(status: int, motivo: Motivo) -> None:
    m = montar({f"{SITE}/a": resposta(status, b"proibido"), f"{SITE}/b": pagina()})
    primeiro = m.transporte.buscar(f"{SITE}/a")
    assert (primeiro.motivo, primeiro.status) == (motivo, status)
    assert primeiro.corpo == b""
    pedidos = len(m.servidor.pedidos)
    segundo = m.transporte.buscar(f"{SITE}/b")
    assert (segundo.motivo, segundo.detalhe) == (Motivo.DOMINIO_ENCERRADO, motivo.value)
    assert len(m.servidor.pedidos) == pedidos  # nenhum pedido novo a esse domínio.
    assert m.transporte.resumo().dominios_encerrados == {"example.com": motivo}


def test_o_bloqueio_de_um_dominio_nao_afeta_outro() -> None:
    m = montar({f"{SITE}/a": resposta(403), f"{OUTRO}/a": pagina()})
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.BLOQUEIO
    assert m.transporte.buscar(f"{OUTRO}/a").motivo is None


def test_o_bloqueio_vale_tambem_para_subrecursos_e_subdominios() -> None:
    m = montar({f"{SITE}/a": resposta(403)})
    m.transporte.buscar(f"{SITE}/a")
    for url in (f"{SITE}/logo.png", "https://www.example.com/x"):
        assert (
            m.transporte.buscar_subrecurso(f"{SITE}/a", url).motivo
            is Motivo.DOMINIO_ENCERRADO
        )
    assert (
        m.transporte.buscar("https://www.example.com/x").motivo
        is Motivo.DOMINIO_ENCERRADO
    )


@pytest.mark.parametrize("status", [401, 403, 407, 451])
def test_robots_bloqueado_encerra_o_dominio_sem_pedir_a_pagina(status: int) -> None:
    m = montar({ROBOTS: resposta(status), f"{SITE}/a": pagina()})
    assert m.transporte.buscar(f"{SITE}/a").motivo in (
        Motivo.BLOQUEIO,
        Motivo.EXIGE_LOGIN,
    )
    assert m.servidor.urls() == [ROBOTS]


CAPTCHA = b"<html><div class='g-recaptcha'>captcha</div></html>"
DESAFIO = b"<html><title>Just a moment...</title><div id='cf-challenge'></div></html>"


@pytest.mark.parametrize(
    ("status", "corpo"),
    [
        (200, CAPTCHA),
        (200, DESAFIO),
        (403, CAPTCHA),
        (503, DESAFIO),
        (500, CAPTCHA),
    ],
)
def test_captcha_ou_desafio_encerra_o_dominio(status: int, corpo: bytes) -> None:
    m = montar({f"{SITE}/a": resposta(status, corpo), f"{SITE}/b": pagina()})
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.DESAFIO
    assert resultado.corpo == b""
    assert m.transporte.buscar(f"{SITE}/b").motivo is Motivo.DOMINIO_ENCERRADO
    assert f"{SITE}/b" not in m.servidor.urls()


def test_pagina_grande_que_cita_captcha_nao_e_desafio() -> None:
    corpo = b"<html>" + b"x" * 20000 + b" captcha </html>"
    m = montar({f"{SITE}/a": resposta(200, corpo)})
    assert m.transporte.buscar(f"{SITE}/a").motivo is None


def test_marcador_de_captcha_em_arquivo_que_nao_e_html_nao_conta() -> None:
    m = montar(
        {
            f"{SITE}/a": httpx.Response(
                200, headers={"content-type": "text/plain"}, content=b"captcha"
            )
        }
    )
    assert m.transporte.buscar(f"{SITE}/a").motivo is None


@pytest.mark.parametrize("status", [404, 410, 500, 503])
def test_erro_comum_nao_encerra_o_dominio_e_nao_entrega_corpo(status: int) -> None:
    m = montar({f"{SITE}/a": resposta(status, b"erro"), f"{SITE}/b": pagina()})
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.status, resultado.motivo, resultado.corpo) == (status, None, b"")
    assert m.transporte.buscar(f"{SITE}/b").motivo is None


# --------------------------------------------------------------------------------------- 429
def limitado(vezes: int, **cabecalhos: str):  # type: ignore[no-untyped-def]
    """Rota que responde 429 nas primeiras `vezes` chamadas e 200 depois."""
    chamadas = {"n": 0}

    def rota(_: httpx.Request) -> httpx.Response:
        chamadas["n"] += 1
        if chamadas["n"] <= vezes:
            return httpx.Response(429, headers=cabecalhos, content=b"devagar")
        return pagina()

    return rota


def test_429_espera_o_retry_after_e_tenta_de_novo_uma_vez() -> None:
    m = montar({f"{SITE}/a": limitado(1, **{"retry-after": "7"})})
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.status) == (None, 200)
    pedidos = m.servidor.instantes("/a")
    assert pedidos[1] - pedidos[0] == 7.0  # nem um segundo a menos.
    assert m.relogio.dormidas == [
        1.0,
        7.0,
    ]  # 1 s do robots.txt à página, depois o Retry-After.


def test_429_com_retry_after_no_teto_e_respeitado() -> None:
    m = montar(
        {f"{SITE}/a": limitado(1, **{"retry-after": "30"})},
        limites=Limites(retry_after_max_s=30),
    )
    assert m.transporte.buscar(f"{SITE}/a").status == 200
    assert m.relogio.dormidas[-1] == 30.0


def test_429_com_retry_after_acima_do_teto_encerra_o_dominio_sem_esperar() -> None:
    m = montar(
        {f"{SITE}/a": limitado(1, **{"retry-after": "31"})},
        limites=Limites(retry_after_max_s=30),
    )
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.status) == (
        Motivo.RETRY_AFTER_ACIMA_DO_TETO,
        429,
    )
    assert m.relogio.dormidas == [1.0]  # só o ritmo normal: não dormiu os 31 s.
    assert len(m.servidor.instantes("/a")) == 1  # e não insistiu.
    assert m.transporte.buscar(f"{SITE}/b").motivo is Motivo.DOMINIO_ENCERRADO


def test_429_que_se_repete_depois_da_espera_encerra_o_dominio() -> None:
    m = montar({f"{SITE}/a": limitado(5, **{"retry-after": "2"})})
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.LIMITE_429
    assert len(m.servidor.instantes("/a")) == 2  # um pedido e uma nova tentativa, só.
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.DOMINIO_ENCERRADO


@pytest.mark.parametrize(
    "valor", [None, "", "abc", "-5", "1.5", "12345678901", "Sun, 99 Foo 2026"]
)
def test_429_sem_retry_after_legivel_encerra_o_dominio(valor: str | None) -> None:
    cabecalhos = {} if valor is None else {"retry-after": valor}
    m = montar({f"{SITE}/a": limitado(1, **cabecalhos)})
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.RETRY_AFTER_INVALIDO
    assert len(m.servidor.instantes("/a")) == 1


def test_429_com_retry_after_em_data_http_espera_a_diferenca() -> None:
    # O relógio de parede falso marca 2026-12-20 12:00:00 UTC no início.
    data = "Sun, 20 Dec 2026 12:00:09 GMT"
    m = montar({f"{SITE}/a": limitado(1, **{"retry-after": data})})
    assert m.transporte.buscar(f"{SITE}/a").status == 200
    pedidos = m.servidor.instantes("/a")
    assert pedidos[1] - pedidos[0] >= 8.0  # 9 s a partir do instante da resposta.


def test_429_com_data_no_passado_nao_espera_alem_do_ritmo() -> None:
    m = montar(
        {f"{SITE}/a": limitado(1, **{"retry-after": "Sun, 20 Dec 2026 11:00:00 GMT"})}
    )
    assert m.transporte.buscar(f"{SITE}/a").status == 200
    assert m.relogio.dormidas[-1] == 1.0


def test_429_no_robots_txt_tambem_espera_e_tenta_uma_vez() -> None:
    m = montar({ROBOTS: limitado(1, **{"retry-after": "3"}), f"{SITE}/a": pagina()})
    assert m.transporte.buscar(f"{SITE}/a").status == 200
    robots = m.servidor.instantes("/robots.txt")
    assert robots[1] - robots[0] == 3.0
