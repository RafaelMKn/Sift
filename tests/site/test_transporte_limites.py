"""Transporte do site (#169), critério 5: limites de páginas, bytes e tempo param e contam o
motivo; validação dos limites. Relógio falso e servidor falso, sem rede."""

import httpx
import pytest
from transporte_falso import (
    SITE,
    FluxoLento,
    Limites,
    Relogio,
    montar,
    pagina,
    redirect,
)

from raio_x.site.transporte import Motivo, TransporteInvalido

URLS = [f"{SITE}/p{i}" for i in range(6)]
ROTAS = {u: pagina() for u in URLS}


def com_fluxo(
    relogio: Relogio, pedacos: list[bytes], por_pedaco: float = 0.0, **cab: str
):  # type: ignore[no-untyped-def]
    fluxo = FluxoLento(relogio, pedacos, por_pedaco)

    def rota(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, headers={"content-type": "text/html", **cab}, stream=fluxo
        )

    return rota, fluxo


# ------------------------------------------------------------------------ páginas por host
def test_limite_de_paginas_por_host_para_e_conta_o_motivo() -> None:
    m = montar(ROTAS, limites=Limites(max_paginas_por_host=3))
    motivos = [m.transporte.buscar(u).motivo for u in URLS]
    assert motivos == [None] * 3 + [Motivo.LIMITE_PAGINAS_HOST] * 3
    assert (
        sum(1 for u in m.servidor.urls() if u in ROTAS) == 3
    )  # as 3 últimas nem saíram.
    resumo = m.transporte.resumo()
    assert resumo.motivos == {"limite_paginas_host": 3}
    assert resumo.paginas == 3 and resumo.parada is None


def test_o_limite_de_paginas_e_por_host_nao_por_execucao() -> None:
    m = montar(
        {**ROTAS, "https://example.org/a": pagina()},
        limites=Limites(max_paginas_por_host=1),
    )
    assert m.transporte.buscar(URLS[0]).motivo is None
    assert m.transporte.buscar(URLS[1]).motivo is Motivo.LIMITE_PAGINAS_HOST
    assert m.transporte.buscar("https://example.org/a").motivo is None


def test_pagina_negada_ou_proibida_nao_gasta_o_limite_do_host() -> None:
    m = montar(
        {
            **ROTAS,
            f"{SITE}/robots.txt": httpx.Response(
                200, content=b"User-agent: *\nDisallow: /p0"
            ),
        },
        limites=Limites(max_paginas_por_host=1),
    )
    assert m.transporte.buscar(URLS[0]).motivo is Motivo.ROBOTS_PROIBE
    assert m.transporte.buscar(URLS[1]).motivo is None


def test_redirects_da_mesma_pagina_contam_uma_pagina_so() -> None:
    m = montar(
        {
            f"{SITE}/a": redirect("/b"),
            f"{SITE}/b": redirect("/c"),
            f"{SITE}/c": pagina(),
            **ROTAS,
        },
        limites=Limites(max_paginas_por_host=2),
    )
    assert m.transporte.buscar(f"{SITE}/a").url_final == f"{SITE}/c"
    assert m.transporte.buscar(URLS[0]).motivo is None
    assert m.transporte.buscar(URLS[1]).motivo is Motivo.LIMITE_PAGINAS_HOST


def test_limite_de_subrecursos_por_host() -> None:
    imagens = [f"{SITE}/i{i}.png" for i in range(3)]
    m = montar(
        {i: pagina(b"png") for i in imagens},
        limites=Limites(max_subrecursos_por_host=2),
    )
    motivos = [m.transporte.buscar_subrecurso(f"{SITE}/a", i).motivo for i in imagens]
    assert motivos == [None, None, Motivo.LIMITE_SUBRECURSOS_HOST]
    assert (
        m.transporte.buscar(URLS[0]).motivo is None
    )  # as páginas têm contador próprio.


# ------------------------------------------------------------------- páginas por execução
def test_limite_de_paginas_por_execucao_para_tudo_e_conta() -> None:
    m = montar(
        {**ROTAS, "https://example.org/a": pagina()},
        limites=Limites(max_paginas_por_execucao=2),
    )
    assert [m.transporte.buscar(u).motivo for u in URLS[:2]] == [None, None]
    assert (
        m.transporte.buscar("https://example.org/a").motivo
        is Motivo.LIMITE_PAGINAS_EXECUCAO
    )
    pedidos = len(m.servidor.pedidos)
    assert m.transporte.buscar(URLS[2]).motivo is Motivo.LIMITE_PAGINAS_EXECUCAO
    assert len(m.servidor.pedidos) == pedidos  # parou: nenhum pedido novo.
    assert m.transporte.resumo().parada is Motivo.LIMITE_PAGINAS_EXECUCAO
    assert m.transporte.resumo().motivos == {"limite_paginas_execucao": 2}


# ------------------------------------------------------------------------------------ bytes
def test_limite_de_bytes_por_pagina_para_a_leitura_e_nao_entrega_o_corpo() -> None:
    relogio = Relogio()
    rota, fluxo = com_fluxo(relogio, [b"a" * 400, b"b" * 400, b"c" * 400])
    m = montar({f"{SITE}/a": pagina()}, limites=Limites(max_bytes_por_pagina=1000))
    m.servidor.rotas[f"{SITE}/a"] = rota
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.LIMITE_BYTES_PAGINA
    assert resultado.corpo == b"" and resultado.status == 200
    assert resultado.bytes_lidos == 1200 and fluxo.entregues == 3
    assert m.transporte.resumo().motivos == {"limite_bytes_pagina": 1}
    assert (
        m.transporte.buscar(f"{SITE}/a").motivo is Motivo.LIMITE_BYTES_PAGINA
    )  # a regra não muda.


def test_limite_de_bytes_para_assim_que_o_corpo_passa() -> None:
    relogio = Relogio()
    rota, fluxo = com_fluxo(relogio, [b"a" * 600, b"b" * 600, b"c" * 600])
    m = montar(limites=Limites(max_bytes_por_pagina=1000))
    m.servidor.rotas[f"{SITE}/a"] = rota
    m.transporte.buscar(f"{SITE}/a")
    assert fluxo.entregues == 2  # parou no segundo pedaço, sem ler o terceiro.


def test_content_length_acima_do_limite_nem_le_o_corpo() -> None:
    relogio = Relogio()
    rota, fluxo = com_fluxo(relogio, [b"a" * 10], **{"content-length": "5000"})
    m = montar(limites=Limites(max_bytes_por_pagina=1000))
    m.servidor.rotas[f"{SITE}/a"] = rota
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.LIMITE_BYTES_PAGINA and fluxo.entregues == 0


def test_corpo_no_limite_exato_passa() -> None:
    m = montar(
        {f"{SITE}/a": pagina(b"x" * 1000)}, limites=Limites(max_bytes_por_pagina=1000)
    )
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.bytes_lidos) == (None, 1000)


def test_limite_de_bytes_por_execucao_para_tudo_e_conta() -> None:
    corpos = {u: pagina(b"x" * 400) for u in URLS}
    m = montar(
        corpos, limites=Limites(max_bytes_por_execucao=1000, max_bytes_por_pagina=1000)
    )
    motivos = [m.transporte.buscar(u).motivo for u in URLS[:4]]
    # robots.txt (404 de 4 bytes) + 400 + 400 = 804; o terceiro corpo passa de 1000.
    assert motivos == [
        None,
        None,
        Motivo.LIMITE_BYTES_EXECUCAO,
        Motivo.LIMITE_BYTES_EXECUCAO,
    ]
    assert m.transporte.resumo().parada is Motivo.LIMITE_BYTES_EXECUCAO
    pedidos = len(m.servidor.pedidos)
    m.transporte.buscar(URLS[4])
    assert len(m.servidor.pedidos) == pedidos


# ------------------------------------------------------------------------------------ tempo
def test_limite_de_tempo_por_pagina_para_a_leitura_lenta() -> None:
    m = montar(limites=Limites(tempo_por_pagina_s=5.0))
    rota, fluxo = com_fluxo(m.relogio, [b"a"] * 10, por_pedaco=2.0)
    m.servidor.rotas[f"{SITE}/a"] = rota
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.LIMITE_TEMPO_PAGINA
    assert fluxo.entregues == 3  # 2 s + 2 s + 2 s passa de 5 s.
    assert m.transporte.resumo().motivos == {"limite_tempo_pagina": 1}
    assert (
        m.transporte.buscar(f"{SITE}/b").motivo is None
    )  # o tempo é por página: o site segue.


def test_tempo_da_pagina_nao_conta_a_espera_do_ritmo() -> None:
    m = montar({f"{SITE}/a": pagina()}, limites=Limites(tempo_por_pagina_s=0.5))
    assert (
        m.transporte.buscar(f"{SITE}/a").motivo is None
    )  # esperou 1 s do ritmo e passou.


def test_timeout_do_socket_vira_limite_de_tempo_da_pagina() -> None:
    def lenta(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("demorou")

    m = montar({f"{SITE}/a": lenta})
    # O robots.txt já usa a rota padrão (404); a página estoura o tempo.
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.LIMITE_TEMPO_PAGINA and "demorou" not in repr(
        resultado
    )


def test_limite_de_tempo_por_execucao_para_tudo_e_conta() -> None:
    m = montar(
        {f"{SITE}/b": pagina()},
        limites=Limites(tempo_por_execucao_s=10.0, tempo_por_pagina_s=100.0),
    )
    rota, _ = com_fluxo(m.relogio, [b"a"] * 4, por_pedaco=3.0)
    m.servidor.rotas[f"{SITE}/a"] = rota
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.LIMITE_TEMPO_EXECUCAO
    assert m.transporte.resumo().parada is Motivo.LIMITE_TEMPO_EXECUCAO
    pedidos = len(m.servidor.pedidos)
    assert m.transporte.buscar(f"{SITE}/b").motivo is Motivo.LIMITE_TEMPO_EXECUCAO
    assert len(m.servidor.pedidos) == pedidos


# -------------------------------------------------------------------------------- redirects
def test_redirects_demais_param_a_cadeia() -> None:
    rotas = {f"{SITE}/{i}": redirect(f"/{i + 1}") for i in range(10)}
    m = montar(rotas, limites=Limites(max_redirects=3))
    resultado = m.transporte.buscar(f"{SITE}/0")
    assert resultado.motivo is Motivo.REDIRECTS_DEMAIS
    assert [u for u in m.servidor.urls() if u != f"{SITE}/robots.txt"] == [
        f"{SITE}/{i}" for i in range(4)
    ]


def test_redirect_sem_location_e_resposta_final() -> None:
    m = montar(
        {
            f"{SITE}/a": httpx.Response(
                302, headers={"content-type": "text/html"}, content=b"x"
            )
        }
    )
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.status) == (None, 302)


def test_redirect_para_tela_de_login_e_exige_login_sem_encerrar_o_dominio() -> None:
    m = montar({f"{SITE}/conta": redirect("/login?next=/conta"), f"{SITE}/b": pagina()})
    resultado = m.transporte.buscar(f"{SITE}/conta")
    assert (resultado.motivo, resultado.detalhe) == (
        Motivo.EXIGE_LOGIN,
        "redirect_login",
    )
    assert f"{SITE}/login?next=/conta" not in m.servidor.urls()
    assert m.transporte.buscar(f"{SITE}/b").motivo is None


# ----------------------------------------------------------------- validação dos limites
@pytest.mark.parametrize(
    "campo",
    [
        "max_paginas_por_host",
        "max_subrecursos_por_host",
        "max_paginas_por_execucao",
        "max_bytes_por_pagina",
        "max_bytes_por_execucao",
    ],
)
@pytest.mark.parametrize("valor", [0, -1, 1.5, "10", None, True, float("nan")])
def test_limite_inteiro_invalido_e_recusado_sem_eco_do_valor(
    campo: str, valor: object
) -> None:
    with pytest.raises(TransporteInvalido) as erro:
        Limites(**{campo: valor})  # type: ignore[arg-type]
    assert campo in str(erro.value) and "10" not in str(erro.value).replace(
        "maior ou igual a 1", ""
    )


@pytest.mark.parametrize(
    "campo",
    [
        "tempo_por_pagina_s",
        "tempo_por_execucao_s",
        "crawl_delay_max_s",
        "retry_after_max_s",
    ],
)
@pytest.mark.parametrize("valor", [0, -1, float("nan"), float("inf"), "5", None, True])
def test_limite_de_tempo_invalido_e_recusado(campo: str, valor: object) -> None:
    with pytest.raises(TransporteInvalido, match=campo):
        Limites(**{campo: valor})  # type: ignore[arg-type]


def test_max_redirects_aceita_zero_e_recusa_negativo() -> None:
    assert Limites(max_redirects=0).max_redirects == 0
    for valor in (-1, 1.5, "3", None, True):
        with pytest.raises(TransporteInvalido, match="max_redirects"):
            Limites(max_redirects=valor)  # type: ignore[arg-type]


def test_zero_redirects_nao_segue_nenhum() -> None:
    m = montar(
        {f"{SITE}/a": redirect("/b"), f"{SITE}/b": pagina()},
        limites=Limites(max_redirects=0),
    )
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.REDIRECTS_DEMAIS
    assert f"{SITE}/b" not in m.servidor.urls()


def test_resumo_lista_cada_resultado_sem_o_corpo() -> None:
    m = montar(
        {f"{SITE}/a": pagina(b"conteudo")}, limites=Limites(max_paginas_por_host=1)
    )
    m.transporte.buscar(f"{SITE}/a")
    m.transporte.buscar(f"{SITE}/b")
    resultados = m.transporte.resumo().resultados
    assert [(r.status, r.motivo) for r in resultados] == [
        (200, None),
        (None, Motivo.LIMITE_PAGINAS_HOST),
    ]
    assert all(r.corpo == b"" for r in resultados) and resultados[0].bytes_lidos == 8
