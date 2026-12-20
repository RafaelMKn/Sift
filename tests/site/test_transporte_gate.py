"""Transporte do site (#169), critério 3: o Policy Gate vale antes de cada pedido, redirect e
sub-recurso, e o que ele nega não é buscado. Gate sintético e, no fim, o Gate real com DNS falso."""

import pytest
from transporte_falso import (
    OUTRO,
    SITE,
    GateSintetico,
    Montagem,
    montar,
    pagina,
    redirect,
)

from raio_x.guardrails_url import avaliar_url
from raio_x.pistas.politica import MotivoNegacao, PolicyGate
from raio_x.site.transporte import Motivo, Papel


def negada(m: Montagem, url: str) -> bool:
    return url not in m.servidor.urls()


def test_url_negada_pelo_gate_nao_e_buscada_nem_o_robots_dela() -> None:
    gate = GateSintetico({f"{SITE}/a": "destino_sem_direito"})
    m = montar({f"{SITE}/a": pagina()}, gate=gate)
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.detalhe) == (
        Motivo.NEGADO_PELO_GATE,
        "destino_sem_direito",
    )
    assert m.servidor.pedidos == []  # nada foi pedido: nem a página, nem o robots.txt.
    assert m.relogio.dormidas == []


def test_o_gate_decide_antes_do_primeiro_pedido_de_cada_busca() -> None:
    m = montar({f"{SITE}/a": pagina()})
    m.transporte.buscar(f"{SITE}/a")
    assert m.gate.chamadas[0] == ("avaliar", f"{SITE}/a")
    assert m.servidor.urls()[0].endswith("/robots.txt")


def test_redirect_negado_pelo_gate_nao_e_buscado() -> None:
    destino = f"{OUTRO}/destino"
    gate = GateSintetico({destino: "redirect_para_fora"})
    m = montar({f"{SITE}/a": redirect(destino), destino: pagina()}, gate=gate)
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.detalhe) == (
        Motivo.NEGADO_PELO_GATE,
        "redirect_para_fora",
    )
    assert resultado.status is None and resultado.corpo == b""
    assert negada(m, destino) and negada(m, f"{OUTRO}/robots.txt")
    assert ("redirect", f"{SITE}/a", destino) in m.gate.chamadas


def test_redirect_aprovado_e_seguido_e_a_url_final_e_a_do_destino() -> None:
    m = montar({f"{SITE}/a": redirect("/b", 301), f"{SITE}/b": pagina()})
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.motivo is None
    assert resultado.url_final == f"{SITE}/b"
    assert m.gate.tipos() == [
        "avaliar",
        "subrecurso",
        "redirect",
    ]  # o do meio é o robots.txt.


def test_redirect_a_cada_salto_passa_pelo_gate() -> None:
    m = montar(
        {
            f"{SITE}/a": redirect("/b"),
            f"{SITE}/b": redirect("/c", 307),
            f"{SITE}/c": pagina(),
        }
    )
    assert m.transporte.buscar(f"{SITE}/a").url_final == f"{SITE}/c"
    assert [c for c in m.gate.chamadas if c[0] == "redirect"] == [
        ("redirect", f"{SITE}/a", f"{SITE}/b"),
        ("redirect", f"{SITE}/b", f"{SITE}/c"),
    ]


def test_o_segundo_salto_negado_para_a_cadeia_sem_buscar_o_terceiro() -> None:
    gate = GateSintetico({f"{SITE}/c": "url_bloqueada_pelo_guardrail"})
    m = montar(
        {
            f"{SITE}/a": redirect("/b"),
            f"{SITE}/b": redirect("/c"),
            f"{SITE}/c": pagina(),
        },
        gate=gate,
    )
    assert m.transporte.buscar(f"{SITE}/a").motivo is Motivo.NEGADO_PELO_GATE
    assert negada(m, f"{SITE}/c")


def test_subrecurso_negado_pelo_gate_nao_e_buscado() -> None:
    img = f"{OUTRO}/logo.png"
    gate = GateSintetico({img: "subrecurso_fora_do_dominio"})
    m = montar({img: pagina(b"png")}, gate=gate)
    resultado = m.transporte.buscar_subrecurso(f"{SITE}/a", img)
    assert (resultado.motivo, resultado.detalhe) == (
        Motivo.NEGADO_PELO_GATE,
        "subrecurso_fora_do_dominio",
    )
    assert resultado.papel is Papel.SUBRECURSO
    assert m.servidor.pedidos == []
    assert m.gate.chamadas == [("subrecurso", f"{SITE}/a", img)]


def test_subrecurso_aprovado_e_buscado_com_robots_e_ritmo() -> None:
    img = f"{SITE}/img/logo.png"
    m = montar({img: pagina(b"png")})
    resultado = m.transporte.buscar_subrecurso(f"{SITE}/a", img)
    assert (resultado.motivo, resultado.corpo) == (None, b"png")
    assert m.servidor.urls() == [f"{SITE}/robots.txt", img]


@pytest.mark.parametrize("resposta", [None, False, "aprovada", 1, object()])
def test_resposta_do_gate_que_nao_e_aprovacao_explicita_nega(resposta: object) -> None:
    class Gate(GateSintetico):
        def avaliar(self, acao, manifesto, pista):  # type: ignore[no-untyped-def]
            return resposta

    m = montar({f"{SITE}/a": pagina()}, gate=Gate())
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.detalhe) == (
        Motivo.NEGADO_PELO_GATE,
        "motivo_invalido",
    )
    assert m.servidor.pedidos == []


def test_o_motivo_do_gate_so_vira_detalhe_se_for_um_codigo_estavel() -> None:
    gate = GateSintetico({f"{SITE}/a": "https://example.net/segredo?q=1"})
    m = montar({f"{SITE}/a": pagina()}, gate=gate)
    resultado = m.transporte.buscar(f"{SITE}/a")
    assert resultado.detalhe == "motivo_invalido"
    assert "segredo" not in repr(resultado)


def test_a_politica_do_manifesto_e_a_do_gate_real() -> None:
    # Com o Gate real: fonte negada na tabela de direitos nega a página sem buscar nada.
    from transporte_falso import Relogio, Servidor

    from raio_x.site.transporte import Transporte
    from transporte_falso import manifesto

    relogio = Relogio()
    servidor = Servidor(relogio, {f"{SITE}/a": pagina()})
    gate = PolicyGate(
        resolvedor=lambda _h: ["93.184.216.34"], guardrail_url=avaliar_url
    )
    transporte = Transporte(
        gate,
        manifesto("Instagram"),
        cliente=servidor.cliente(),
        relogio=relogio.agora,
        dormir=relogio.dormir,
    )
    resultado = transporte.buscar(f"{SITE}/a")
    assert (resultado.motivo, resultado.detalhe) == (
        Motivo.NEGADO_PELO_GATE,
        MotivoNegacao.DESTINO_SEM_DIREITO.value,
    )
    assert servidor.pedidos == []


def montar_com_gate_real(rotas, dns):  # type: ignore[no-untyped-def]
    from transporte_falso import Relogio, Servidor, manifesto

    from raio_x.site.transporte import Transporte

    relogio = Relogio()
    servidor = Servidor(relogio, rotas)
    gate = PolicyGate(resolvedor=dns, guardrail_url=avaliar_url)
    transporte = Transporte(
        gate,
        manifesto(),
        cliente=servidor.cliente(),
        relogio=relogio.agora,
        dormir=relogio.dormir,
    )
    return transporte, servidor


def test_gate_real_aprova_site_publico_e_nega_redirect_para_outro_dominio() -> None:
    destino = f"{OUTRO}/x"
    transporte, servidor = montar_com_gate_real(
        {f"{SITE}/a": pagina(), f"{SITE}/r": redirect(destino), destino: pagina()},
        lambda _h: ["93.184.216.34"],
    )
    assert transporte.buscar(f"{SITE}/a").motivo is None
    resultado = transporte.buscar(f"{SITE}/r")
    assert (resultado.motivo, resultado.detalhe) == (
        Motivo.NEGADO_PELO_GATE,
        MotivoNegacao.REDIRECT_PARA_FORA.value,
    )
    assert destino not in servidor.urls()


@pytest.mark.parametrize(
    ("destino", "motivo"),
    [
        ("http://localhost/x", MotivoNegacao.HOST_PRIVADO),
        ("http://127.0.0.1/x", MotivoNegacao.HOST_PRIVADO),
        ("http://169.254.169.254/latest", MotivoNegacao.HOST_PRIVADO),
        ("http://example.com/x", MotivoNegacao.ESQUEMA_REBAIXADO),
    ],
)
def test_gate_real_nega_redirect_para_destino_interno_ou_rebaixado(
    destino: str, motivo: MotivoNegacao
) -> None:
    transporte, servidor = montar_com_gate_real(
        {f"{SITE}/r": redirect(destino), destino: pagina()},
        lambda _h: ["93.184.216.34"],
    )
    resultado = transporte.buscar(f"{SITE}/r")
    assert (resultado.motivo, resultado.detalhe) == (
        Motivo.NEGADO_PELO_GATE,
        motivo.value,
    )
    assert destino not in servidor.urls()


def test_gate_real_nega_nome_que_resolve_para_endereco_interno() -> None:
    transporte, servidor = montar_com_gate_real(
        {f"{SITE}/a": pagina()}, lambda _h: ["10.0.0.7"]
    )
    resultado = transporte.buscar(f"{SITE}/a")
    assert resultado.detalhe == MotivoNegacao.DNS_INTERNO.value
    assert servidor.pedidos == []


@pytest.mark.parametrize(
    "destino",
    [
        "http://[::1]/x",
        "ftp://example.com/x",
        "javascript:alert(1)",
        "http://:80/",
        "http://example.com /",
    ],
)
def test_redirect_que_nao_vira_url_valida_e_recusado_sem_chamar_o_gate(
    destino: str,
) -> None:
    m = montar({f"{SITE}/r": redirect(destino)})
    resultado = m.transporte.buscar(f"{SITE}/r")
    assert resultado.motivo is Motivo.REDIRECT_INVALIDO
    assert [c[0] for c in m.gate.chamadas if c[0] == "redirect"] == []
    assert m.servidor.urls() == [f"{SITE}/robots.txt", f"{SITE}/r"]
