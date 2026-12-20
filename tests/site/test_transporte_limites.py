"""Transporte do site (#169), critério 5: limites de páginas, bytes e tempo param e contam o
motivo; validação dos limites. Relógio falso e servidor falso, sem rede."""

import gzip
import random
import tracemalloc
import zlib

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


# ------------------------------------------------------ bytes limitados antes de descomprimir
GZIP, DEFLATE_ZLIB, DEFLATE_CRU = 16 + zlib.MAX_WBITS, zlib.MAX_WBITS, -zlib.MAX_WBITS


def comprimir(partes: list[bytes], janela: int) -> bytes:
    compressor = zlib.compressobj(9, zlib.DEFLATED, janela)
    return b"".join(compressor.compress(p) for p in partes) + compressor.flush()


def rota_comprimida(m, bruto: bytes, codificacao: str, pedacos: int = 1):  # type: ignore[no-untyped-def]
    """Resposta 200 cujo corpo TRANSFERIDO é `bruto` (o httpx só descomprime ao ler)."""
    tamanho = max(len(bruto) // pedacos, 1)
    fatias = [bruto[i : i + tamanho] for i in range(0, len(bruto), tamanho)]
    return httpx.Response(
        200,
        headers={"content-type": "text/html", "content-encoding": codificacao},
        stream=FluxoLento(m.relogio, fatias),
    )


@pytest.mark.parametrize(
    ("janela", "codificacao"),
    [(GZIP, "gzip"), (DEFLATE_ZLIB, "deflate"), (DEFLATE_CRU, "deflate")],
)
def test_bomba_de_compressao_nao_aloca_alem_do_limite(
    janela: int, codificacao: str
) -> None:
    bomba = comprimir([b"\0" * (1 << 20)] * 20, janela)  # 20 MiB de zeros em ~20 KB.
    assert len(bomba) < 100_000
    m = montar(limites=Limites(max_bytes_por_pagina=1000))
    m.servidor.rotas[f"{SITE}/a"] = rota_comprimida(m, bomba, codificacao)
    tracemalloc.start()
    try:
        resultado = m.transporte.buscar(f"{SITE}/a")
        _, pico = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert resultado.motivo is Motivo.LIMITE_BYTES_PAGINA and resultado.corpo == b""
    assert pico < 1 << 20  # sem o limite na descompressão seriam 20 MiB de uma vez.


def test_bomba_gasta_o_saldo_da_execucao_so_ate_o_limite() -> None:
    bomba = comprimir([b"\0" * (1 << 20)] * 20, GZIP)
    m = montar(
        limites=Limites(max_bytes_por_execucao=5000, max_bytes_por_pagina=10_000)
    )
    m.servidor.rotas[f"{SITE}/a"] = rota_comprimida(m, bomba, "gzip")
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.LIMITE_BYTES_EXECUCAO
    assert m.transporte.resumo().bytes_lidos < 1 << 20


@pytest.mark.parametrize(
    ("janela", "codificacao", "pedacos"),
    [
        (GZIP, "gzip", 1),
        (GZIP, "gzip", 9),  # a entrada chega em pedaços pequenos.
        (GZIP, "x-gzip", 3),
        (DEFLATE_ZLIB, "deflate", 4),
        (DEFLATE_CRU, "deflate", 4),  # servidores mandam deflate sem o cabeçalho zlib.
        (GZIP, "GZIP", 2),
        (GZIP, "identity, gzip", 2),
    ],
)
def test_corpo_comprimido_dentro_do_limite_chega_descomprimido(
    janela: int, codificacao: str, pedacos: int
) -> None:
    original = b"<html>" + b"ola mundo " * 300 + b"</html>"
    m = montar(limites=Limites(max_bytes_por_pagina=10_000))
    m.servidor.rotas[f"{SITE}/a"] = rota_comprimida(
        m, comprimir([original], janela), codificacao, pedacos
    )
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.corpo) == (None, original)
    assert resultado.bytes_lidos == len(original)


def test_pedido_so_aceita_gzip_e_deflate() -> None:
    m = montar({f"{SITE}/a": pagina()})
    m.transporte.buscar(f"{SITE}/a")
    assert {c["accept-encoding"] for c in m.servidor.cabecalhos} == {"gzip, deflate"}


@pytest.mark.parametrize(
    "cabecalho", ["br", "zstd", "compress", "gzip, deflate", "gzip, br", "desconhecida"]
)
def test_codificacao_que_nao_da_para_limitar_para_a_leitura(cabecalho: str) -> None:
    m = montar({f"{SITE}/b": pagina()})
    m.servidor.rotas[f"{SITE}/a"] = rota_comprimida(m, b"qualquer coisa", cabecalho)
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.corpo) == (Motivo.CORPO_ILEGIVEL, b"")
    assert m.transporte.resumo().motivos == {"corpo_ilegivel": 1}
    assert m.transporte.buscar(f"{SITE}/b").motivo is None  # o domínio segue aberto.


@pytest.mark.parametrize("estrago", ["lixo", "truncado", "mexido"])
def test_corpo_comprimido_corrompido_ou_incompleto_nao_passa_como_valido(
    estrago: str,
) -> None:
    valido = comprimir([b"<html>" + b"x" * 500 + b"</html>"], GZIP)
    bruto = {
        "lixo": b"isto nao e gzip nenhum",
        "truncado": valido[: len(valido) // 2],
        "mexido": valido[:12] + bytes(b ^ 0xFF for b in valido[12:20]) + valido[20:],
    }[estrago]
    m = montar()
    m.servidor.rotas[f"{SITE}/a"] = rota_comprimida(m, bruto, "gzip")
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.corpo) == (Motivo.CORPO_ILEGIVEL, b"")
    assert resultado.status == 200


def test_corpo_vazio_com_codificacao_declarada_e_vazio() -> None:
    m = montar()
    m.servidor.rotas[f"{SITE}/a"] = httpx.Response(
        200,
        headers={"content-type": "text/html", "content-encoding": "gzip"},
        stream=FluxoLento(m.relogio, []),
    )
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.corpo) == (None, b"")


def test_gzip_pre_lido_pelo_cliente_injetado_continua_valendo() -> None:
    # Um MockTransport com `content=` já entrega a resposta lida e decodificada.
    bruto = gzip.compress(b"a" * 50)
    rota = httpx.Response(
        200,
        headers={"content-type": "text/html", "content-encoding": "gzip"},
        content=bruto,
    )
    m = montar({f"{SITE}/a": rota})
    assert m.transporte.buscar(f"{SITE}/a").corpo == b"a" * 50


# ------------------------------------------------------ prazo restante em cada pedido de rede
def registra_prazos(m, prazos: list[dict[str, float | None]]):  # type: ignore[no-untyped-def]
    """Rota que anota o `timeout` que o transporte pediu ao httpx para cada pedido."""

    def rota(pedido: httpx.Request) -> httpx.Response:
        prazos.append(dict(pedido.extensions["timeout"]))
        return pagina()

    return rota


def test_o_tempo_que_resta_vai_como_timeout_de_cada_pedido() -> None:
    prazos: list[dict[str, float | None]] = []
    m = montar(limites=Limites(tempo_por_pagina_s=10.0, tempo_por_execucao_s=3.0))
    m.servidor.rotas[f"{SITE}/robots.txt"] = registra_prazos(m, prazos)
    m.servidor.rotas[f"{SITE}/a"] = registra_prazos(m, prazos)
    assert m.transporte.buscar(f"{SITE}/a").motivo is None
    # O robots.txt sai com os 3 s da execução; a página, 1 s depois do ritmo, com os 2 que restam.
    assert [set(p.values()) for p in prazos] == [{3.0}, {2.0}]


def test_o_prazo_da_pagina_vale_quando_e_menor_que_o_da_execucao() -> None:
    prazos: list[dict[str, float | None]] = []
    m = montar(limites=Limites(tempo_por_pagina_s=4.0, tempo_por_execucao_s=300.0))
    m.servidor.rotas[f"{SITE}/a"] = registra_prazos(m, prazos)
    m.transporte.buscar(f"{SITE}/a")
    assert {v for p in prazos for v in p.values()} == {4.0}


def test_esgotar_o_prazo_da_execucao_na_rede_conta_o_motivo_da_execucao() -> None:
    m = montar(limites=Limites(tempo_por_pagina_s=10.0, tempo_por_execucao_s=300.0))

    def demora(_: httpx.Request) -> httpx.Response:
        m.relogio.t += (
            400  # o prazo da execução acabou enquanto o pedido esperava a rede.
        )
        raise httpx.ReadTimeout("demorou")

    m.servidor.rotas[f"{SITE}/a"] = demora
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.LIMITE_TEMPO_EXECUCAO
    assert m.transporte.resumo().parada is Motivo.LIMITE_TEMPO_EXECUCAO
    pedidos = len(m.servidor.pedidos)
    assert m.transporte.buscar(f"{SITE}/b").motivo is Motivo.LIMITE_TEMPO_EXECUCAO
    assert len(m.servidor.pedidos) == pedidos  # parou: nenhum pedido novo.


def test_esgotar_so_o_prazo_da_pagina_na_rede_conta_o_motivo_da_pagina() -> None:
    m = montar(limites=Limites(tempo_por_pagina_s=5.0, tempo_por_execucao_s=300.0))

    def demora(_: httpx.Request) -> httpx.Response:
        m.relogio.t += 6
        raise httpx.ConnectTimeout("demorou")

    m.servidor.rotas[f"{SITE}/a"] = demora
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.LIMITE_TEMPO_PAGINA
    assert m.transporte.resumo().parada is None
    assert m.transporte.buscar(f"{SITE}/b").motivo is None  # a execução segue.


def test_deflate_que_nao_e_zlib_nem_cru_nao_passa_como_valido() -> None:
    m = montar()
    m.servidor.rotas[f"{SITE}/a"] = rota_comprimida(m, b"isto nao e deflate", "deflate")
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.CORPO_ILEGIVEL


# ------------------------------------------------------------- gzip de vários membros (L-078)
PRIMEIRO = b"<html><body>primeiro membro. "
SEGUNDO = b"segundo membro.</body></html>"


@pytest.mark.parametrize("pedacos", [1, 2, 7, 1000])
def test_gzip_de_dois_membros_devolve_o_corpo_inteiro(pedacos: int) -> None:
    bruto = comprimir([PRIMEIRO], GZIP) + comprimir([SEGUNDO], GZIP)
    m = montar(limites=Limites(max_bytes_por_pagina=10_000))
    m.servidor.rotas[f"{SITE}/a"] = rota_comprimida(m, bruto, "gzip", pedacos)
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.corpo) == (None, PRIMEIRO + SEGUNDO)


def test_gzip_de_tres_membros_com_um_vazio_devolve_a_concatenacao() -> None:
    bruto = b"".join(comprimir([p], GZIP) for p in (PRIMEIRO, b"", SEGUNDO))
    m = montar()
    m.servidor.rotas[f"{SITE}/a"] = rota_comprimida(m, bruto, "gzip", 5)
    assert m.transporte.buscar(f"{SITE}/a").corpo == PRIMEIRO + SEGUNDO


@pytest.mark.parametrize("pedacos", [1, 3, 1000])
@pytest.mark.parametrize(
    "resto",
    [b"lixo depois do membro", b"\x00\x00\x00\x00", b"\x1f\x8b", b"\x1f\x8b\x08"],
)
def test_membro_gzip_valido_seguido_de_lixo_e_corpo_ilegivel(
    resto: bytes, pedacos: int
) -> None:
    bruto = comprimir([PRIMEIRO], GZIP) + resto
    m = montar()
    m.servidor.rotas[f"{SITE}/a"] = rota_comprimida(m, bruto, "gzip", pedacos)
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.corpo) == (Motivo.CORPO_ILEGIVEL, b"")


def test_segundo_membro_gzip_truncado_e_corpo_ilegivel() -> None:
    segundo = comprimir([SEGUNDO * 20], GZIP)
    bruto = comprimir([PRIMEIRO], GZIP) + segundo[: len(segundo) // 2]
    m = montar()
    m.servidor.rotas[f"{SITE}/a"] = rota_comprimida(m, bruto, "gzip", 4)
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.CORPO_ILEGIVEL


@pytest.mark.parametrize("janela", [DEFLATE_ZLIB, DEFLATE_CRU])
def test_deflate_com_dados_depois_do_fim_do_fluxo_e_corpo_ilegivel(janela: int) -> None:
    # `deflate` tem um fluxo só: um segundo fluxo ou lixo depois do fim não é corpo.
    for resto in (comprimir([SEGUNDO], janela), b"lixo"):
        bruto = comprimir([PRIMEIRO], janela) + resto
        m = montar()
        m.servidor.rotas[f"{SITE}/a"] = rota_comprimida(m, bruto, "deflate", 3)
        assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.CORPO_ILEGIVEL


def test_gzip_de_varios_membros_continua_sob_o_limite_de_bytes() -> None:
    bomba = b"".join(comprimir([b"\0" * (1 << 20)] * 4, GZIP) for _ in range(5))
    m = montar(limites=Limites(max_bytes_por_pagina=1000))
    m.servidor.rotas[f"{SITE}/a"] = rota_comprimida(m, bomba, "gzip")
    tracemalloc.start()
    try:
        resultado = m.transporte.buscar(f"{SITE}/a")
        _, pico = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert resultado.motivo is Motivo.LIMITE_BYTES_PAGINA and pico < 1 << 20


# ------------------------------------------- o saldo da execução perde o maior dos dois totais
def _aleatorio(n: int) -> bytes:
    return random.Random(169).randbytes(n)  # noqa: S311 — conteúdo sintético repetível.


def test_saldo_da_execucao_perde_os_bytes_transferidos_quando_passam_dos_expandidos() -> (
    None
):
    original = _aleatorio(2000)  # não comprime: a entrada fica maior que a saída.
    bruto = comprimir([original], GZIP)
    assert len(bruto) > len(original)
    m = montar(limites=Limites(max_bytes_por_pagina=10_000))
    m.servidor.rotas[f"{SITE}/robots.txt"] = httpx.Response(404, content=b"")
    m.servidor.rotas[f"{SITE}/a"] = rota_comprimida(m, bruto, "gzip", 3)
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.corpo == original
    assert m.transporte.resumo().bytes_lidos == len(bruto)


def test_leitura_interrompida_tambem_debita_o_que_ja_foi_transferido() -> None:
    bruto = comprimir([_aleatorio(3000)], GZIP)
    cortado = bruto[: len(bruto) - 40]  # termina antes do fim do membro.
    m = montar(limites=Limites(max_bytes_por_pagina=10_000))
    m.servidor.rotas[f"{SITE}/robots.txt"] = httpx.Response(404, content=b"")
    m.servidor.rotas[f"{SITE}/a"] = rota_comprimida(m, cortado, "gzip", 3)
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.CORPO_ILEGIVEL
    assert m.transporte.resumo().bytes_lidos == len(cortado)


@pytest.mark.parametrize("pedacos", [1, 4, 1000])
def test_robots_gzip_de_dois_membros_vale_inteiro(pedacos: int) -> None:
    # A regra que proíbe está no segundo membro: lido só o primeiro, a página sairia.
    bruto = comprimir([b"User-agent: *\nAllow: /ok\n"], GZIP) + comprimir(
        [b"Disallow: /proibido\n"], GZIP
    )
    m = montar({f"{SITE}/proibido": pagina(), f"{SITE}/ok": pagina()})
    m.servidor.rotas[f"{SITE}/robots.txt"] = rota_comprimida(m, bruto, "gzip", pedacos)
    assert m.transporte.buscar(f"{SITE}/proibido").motivo is Motivo.ROBOTS_PROIBE
    assert m.transporte.buscar(f"{SITE}/ok").motivo is None


@pytest.mark.parametrize("resto", [b"lixo", b"\x1f\x8b\x08"])
def test_robots_gzip_com_lixo_depois_do_membro_e_corpo_ilegivel_e_nao_busca_a_pagina(
    resto: bytes,
) -> None:
    bruto = comprimir([b"User-agent: *\nDisallow: /proibido\n"], GZIP) + resto
    m = montar({f"{SITE}/a": pagina()})
    m.servidor.rotas[f"{SITE}/robots.txt"] = rota_comprimida(m, bruto, "gzip", 4)
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is Motivo.CORPO_ILEGIVEL
    assert m.servidor.urls() == [f"{SITE}/robots.txt"]
