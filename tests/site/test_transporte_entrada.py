"""Transporte do site (#169): entrada inválida não passa como válida, sem eco de URL ou corpo.

Cobre a construção, as URLs malformadas, o `repr` do resultado e a mensagem de cada falha.
"""

import httpx
import pytest
from transporte_falso import (
    SITE,
    GateSintetico,
    Relogio,
    Servidor,
    manifesto,
    montar,
    pagina,
)

from raio_x.site.transporte import (
    Limites,
    Motivo,
    Pagina,
    Papel,
    Transporte,
    TransporteInvalido,
)

SEGREDO = "marcadorsintetico"


def construir(**troca: object) -> Transporte:
    relogio = Relogio()
    padrao: dict[str, object] = {
        "politica": GateSintetico(),
        "manifesto": manifesto(),
        "cliente": Servidor(relogio).cliente(),
        "relogio": relogio.agora,
        "dormir": relogio.dormir,
    }
    padrao.update(troca)
    politica, mani = padrao.pop("politica"), padrao.pop("manifesto")
    return Transporte(politica, mani, **padrao)  # type: ignore[arg-type]


# ----------------------------------------------------------------------------- construção
@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("politica", None),
        ("politica", object()),
        ("politica", "gate"),
        ("manifesto", None),
        ("manifesto", {"nome": "x"}),
        ("limites", {"max_paginas_por_host": 1}),
        ("cliente", "cliente"),
        ("cliente", httpx.AsyncClient()),
        ("relogio", None),
        ("relogio", 5),
        ("dormir", None),
        ("agora_utc", "agora"),
        ("agente", ""),
        ("agente", "  "),
        ("user_agent", None),
    ],
)
def test_dependencia_invalida_e_recusada_na_construcao(
    campo: str, valor: object
) -> None:
    with pytest.raises(TransporteInvalido):
        construir(**{campo: valor})


def test_politica_sem_um_dos_tres_metodos_e_recusada() -> None:
    class SemSubrecurso:
        def avaliar(self, *_: object) -> None: ...
        def avaliar_redirect(self, *_: object) -> None: ...

    with pytest.raises(TransporteInvalido, match="avaliar_subrecurso"):
        construir(politica=SemSubrecurso())


def test_cliente_que_segue_redirect_sozinho_e_recusado() -> None:
    # Um redirect seguido pelo httpx passaria por cima do Policy Gate.
    cliente = httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200)),
        follow_redirects=True,
    )
    with pytest.raises(TransporteInvalido, match="redirect"):
        construir(cliente=cliente)


def test_o_cliente_injetado_nao_e_fechado_pelo_transporte() -> None:
    cliente = Servidor(Relogio()).cliente()
    with construir(cliente=cliente):
        pass
    assert not cliente.is_closed
    cliente.close()


def test_o_cliente_proprio_e_criado_sem_abrir_rede_e_fechado_no_fim() -> None:
    # Sem `cliente`, o transporte monta o cliente de endereço público; criar e fechar não conecta.
    with Transporte(GateSintetico(), manifesto()) as transporte:
        cliente = transporte._cliente
        assert not cliente.follow_redirects and not cliente.trust_env
    assert cliente.is_closed


# --------------------------------------------------------------------------------- entrada
@pytest.mark.parametrize(
    "url", [None, 5, b"https://example.com/", ["https://example.com/"], "", "   "]
)
def test_busca_com_url_que_nao_e_texto_ou_vazia_levanta(url: object) -> None:
    m = montar()
    with pytest.raises(TransporteInvalido):
        m.transporte.buscar(url)  # type: ignore[arg-type]
    with pytest.raises(TransporteInvalido):
        m.transporte.buscar_subrecurso(url, f"{SITE}/a")  # type: ignore[arg-type]
    with pytest.raises(TransporteInvalido):
        m.transporte.buscar_subrecurso(f"{SITE}/a", url)  # type: ignore[arg-type]
    assert m.servidor.pedidos == [] and m.gate.chamadas == []


@pytest.mark.parametrize(
    "url",
    [
        "example.com/a",
        "//example.com/a",
        "/a",
        "ftp://example.com/a",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "https://",
        "https:///a",
        "https://" + "usuario" + ":" + "x" + "@example.com/a",
        "https://user@example.com/a",
        "https://example.com /a",
        "https://example.com:abc/a",
        "https://example.com:99999999/a",
        "https://[::1]/a",
        "https://a_b.example.com/a",
        "https://-a.example.com/a",
        "https://example.com\n/a",
        "https://" + "a" * 300 + ".com/",
    ],
)
def test_url_malformada_nao_chega_ao_gate_nem_a_rede(url: str) -> None:
    m = montar({f"{SITE}/a": pagina()})
    resultado = m.transporte.buscar(url)
    assert resultado.motivo is Motivo.URL_INVALIDA and resultado.status is None
    assert m.servidor.pedidos == [] and m.gate.chamadas == []
    assert resultado.corpo == b""


def test_url_do_subrecurso_malformada_tambem_e_recusada() -> None:
    m = montar()
    assert (
        m.transporte.buscar_subrecurso(f"{SITE}/a", "https://example.com /i.png").motivo
        is Motivo.URL_INVALIDA
    )
    assert m.servidor.pedidos == [] and m.gate.chamadas == []


def test_fragmento_nao_e_enviado_e_a_url_e_canonica() -> None:
    m = montar({f"{SITE}/a?x=1": pagina()})
    resultado = m.transporte.buscar("HTTPS://Example.COM/a?x=1#parte")
    assert resultado.motivo is None
    assert resultado.url_final == f"{SITE}/a?x=1"
    assert m.gate.chamadas[0] == ("avaliar", f"{SITE}/a?x=1")


# ------------------------------------------------------------------------ sem eco no log
def test_resultado_nao_mostra_corpo_nem_url_no_repr() -> None:
    url = f"{SITE}/a?q={SEGREDO}"
    m = montar({url: pagina(f"<p>{SEGREDO}</p>".encode())})
    resultado = m.transporte.buscar(url)
    assert resultado.corpo and SEGREDO.encode() in resultado.corpo
    texto = repr(resultado) + str(resultado)
    assert SEGREDO not in texto and "example.com" not in texto
    assert SEGREDO not in repr(m.transporte.resumo())


def test_falha_de_rede_nao_repete_a_mensagem_do_httpx() -> None:
    def cai(pedido: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"falhou em {pedido.url}")

    m = montar({f"{SITE}/a?q={SEGREDO}": cai})
    resultado = m.transporte.buscar(f"{SITE}/a?q={SEGREDO}")
    assert resultado.motivo is Motivo.ERRO_DE_REDE
    assert SEGREDO not in repr(resultado) and resultado.detalhe is None


def test_erros_de_configuracao_nao_repetem_o_valor_recebido() -> None:
    for campo, valor in (
        ("max_bytes_por_pagina", SEGREDO),
        ("tempo_por_pagina_s", SEGREDO),
    ):
        with pytest.raises(TransporteInvalido) as erro:
            Limites(**{campo: valor})  # type: ignore[arg-type]
        assert SEGREDO not in str(erro.value)
    with pytest.raises(TransporteInvalido) as erro:
        montar().transporte.buscar(5)  # type: ignore[arg-type]
    assert "5" not in str(erro.value)


def test_nada_vai_ao_log_do_python(caplog: pytest.LogCaptureFixture) -> None:
    m = montar(
        {f"{SITE}/a": pagina(f"{SEGREDO}".encode()), f"{SITE}/b": httpx.Response(403)}
    )
    with caplog.at_level(0):
        m.transporte.buscar(f"{SITE}/a")
        m.transporte.buscar(f"{SITE}/b")
        m.transporte.buscar("https://example.com /a")
    # O transporte não emite log. (O INFO do próprio httpx, "HTTP Request: GET <url>", só aparece
    # se alguém ligar o logger `httpx`; `docs/engenharia/site.md` registra o limite.)
    assert [
        r for r in caplog.records if not r.name.startswith(("httpx", "httpcore"))
    ] == []


# ------------------------------------------------------------------------------ resposta
def test_corpo_so_vem_em_resposta_2xx_e_o_tipo_vem_do_cabecalho() -> None:
    m = montar(
        {
            f"{SITE}/ok": httpx.Response(
                200,
                headers={"content-type": "Text/HTML; Charset=UTF-8"},
                content=b"ola",
            ),
            f"{SITE}/vazio": httpx.Response(204),
            f"{SITE}/falta": httpx.Response(404, content=b"nao achei"),
        }
    )
    ok = m.transporte.buscar(f"{SITE}/ok")
    assert (ok.corpo, ok.bytes_lidos, ok.tipo_midia) == (b"ola", 3, "text/html")
    assert ok.tipo_conteudo == "Text/HTML; Charset=UTF-8" and ok.papel is Papel.PAGINA
    vazio = m.transporte.buscar(f"{SITE}/vazio")
    assert (vazio.status, vazio.corpo, vazio.tipo_midia, vazio.motivo) == (
        204,
        b"",
        None,
        None,
    )
    falta = m.transporte.buscar(f"{SITE}/falta")
    assert (falta.status, falta.corpo, falta.bytes_lidos) == (404, b"", 9)


def test_tipo_de_conteudo_enorme_e_cortado() -> None:
    m = montar(
        {
            f"{SITE}/a": httpx.Response(
                200, headers={"content-type": "text/" + "x" * 1000}, content=b"a"
            )
        }
    )
    assert len(m.transporte.buscar(f"{SITE}/a").tipo_conteudo or "") == 200


def test_gzip_conta_os_bytes_depois_de_descomprimir() -> None:
    import gzip

    bruto = gzip.compress(b"a" * 5000)
    rota = httpx.Response(
        200,
        headers={"content-type": "text/html", "content-encoding": "gzip"},
        content=bruto,
    )
    m = montar({f"{SITE}/a": rota}, limites=Limites(max_bytes_por_pagina=1000))
    # O limite vale para o que o chamador recebe, não só para o que veio pela rede.
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.LIMITE_BYTES_PAGINA


def test_cookie_do_site_nao_volta_no_pedido_seguinte() -> None:
    m = montar(
        {
            f"{SITE}/a": httpx.Response(
                200,
                headers={"content-type": "text/html", "set-cookie": "sessao=1; Path=/"},
                content=b"a",
            ),
            f"{SITE}/b": pagina(),
        }
    )
    m.transporte.buscar(f"{SITE}/a")
    m.transporte.buscar(f"{SITE}/b")
    assert all("cookie" not in c for c in m.servidor.cabecalhos)


def test_so_get_e_so_o_user_agent_declarado_sem_credencial() -> None:
    m = montar({f"{SITE}/a": pagina()})
    m.transporte.buscar(f"{SITE}/a")
    assert all(
        "authorization" not in c and "cookie" not in c for c in m.servidor.cabecalhos
    )
    assert {c["user-agent"] for c in m.servidor.cabecalhos} == {"Sift/0.1"}


def test_dataclass_de_resultado_nao_aceita_alteracao() -> None:
    resultado = Pagina(SITE, 200, None, 0, None)
    with pytest.raises(AttributeError):
        resultado.status = 500  # type: ignore[misc]
