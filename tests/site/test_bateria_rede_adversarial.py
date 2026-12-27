"""Bateria do Beta (#323): site hostil visto pelo caminho de produção (`BuscadorSite` e o lote).

O Policy Gate e o transporte são os de verdade, ligados como em produção; só o DNS, o socket, o
servidor e o relógio são falsos. Sem rede, sem espera real e só com domínios reservados.
"""

import httpx
import pytest
from site_conector import OUTRO, SITE, ambiente, aprova_tudo, html, site_completo
from test_transporte_rede import PUBLICO, FluxoFalso, RedeFalsa
from transporte_falso import Relogio, pagina, redirect

from raio_x.arquivos import ler_json_resultado
from raio_x.pipeline import coletar_csv
from raio_x.site.conector import BuscadorSite

TEXTO = "<p>" + "Atendimento sintético com hora marcada. " * 20 + "</p>"


# ------------------------------------------------------------------ DNS que muda de resposta
class DnsQueMuda:
    """Responde o endereço público nas primeiras `n` consultas de cada nome e o interno depois."""

    def __init__(self, interno: str, publicas: dict[str, int]) -> None:
        self.interno, self.publicas = interno, dict(publicas)

    def __call__(self, host: str, _porta: int) -> list[str]:
        self.publicas[host] -= 1
        return [PUBLICO if self.publicas[host] >= 0 else self.interno]


class RedeComRedirect(RedeFalsa):
    """`example.com/` manda para `www.example.com`; o resto responde 200."""

    def connect_tcp(self, host, port, **_opcoes):  # type: ignore[no-untyped-def]
        self.conexoes.append((host, port))
        return _FluxoComRedirect(self, host)


class _FluxoComRedirect(FluxoFalso):
    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        super().write(buffer, timeout)
        if buffer and self.rede.pedidos[-1][1:] == ("example.com", "/"):
            self.pendente = (
                b"HTTP/1.1 302 Found\r\nlocation: https://www.example.com/\r\n"
                b"content-length: 0\r\n\r\n"
            )


def _buscar(rede: RedeFalsa, dns: DnsQueMuda) -> dict:
    relogio = Relogio()
    with BuscadorSite(
        relogio=relogio.agora,
        dormir=relogio.dormir,
        resolvedor_dns=dns,
        guardrail_url=aprova_tudo,
        rede=rede,
    ) as buscador:
        return buscador(f"{SITE}/")


@pytest.mark.parametrize("interno", ["127.0.0.1", "169.254.169.254", "10.0.0.7", "::1"])
def test_nome_publico_para_o_gate_e_interno_na_conexao_nao_conecta(interno: str):
    rede = RedeFalsa()
    # 2 consultas do Gate (página e robots.txt) antes da primeira conexão.
    resposta = _buscar(rede, DnsQueMuda(interno, {"example.com": 2}))

    assert rede.conexoes == []
    assert resposta["erro"].startswith("destino_nao_publico")
    assert (resposta["markdown"], resposta["evidencia_loja"]) == ("", False)


def test_destino_do_redirect_que_muda_para_interno_nao_conecta():
    rede = RedeComRedirect()
    dns = DnsQueMuda("169.254.169.254", {"example.com": 99, "www.example.com": 2})
    resposta = _buscar(rede, dns)

    assert {endereco for endereco, _ in rede.conexoes} == {PUBLICO}
    assert "www.example.com" not in {host for _, host, _ in rede.pedidos}
    assert resposta["erro"].startswith("destino_nao_publico")
    assert (resposta["markdown"], resposta["evidencia_loja"]) == ("", False)


# ------------------------------------------------------------------------- sub-recursos
INTERNO = "http://127.0.0.1:8000"
SUBRECURSOS = f"""
<link rel="stylesheet" href="{INTERNO}/a.css"><link rel="preload" href="{OUTRO}/b.js" as="script">
<link rel="icon" href="/favicon.ico"><link rel="manifest" href="/app.webmanifest">
<style>@import url("{OUTRO}/c.css"); body {{ background: url({INTERNO}/d.png) }}</style>
<meta http-equiv="refresh" content="0;url={INTERNO}/painel">
<img src="{INTERNO}/e.png" srcset="{OUTRO}/f.png 2x, /g.png 3x" loading="eager">
<picture><source srcset="/h.webp"></picture><input type="image" src="/i.png">
<video src="/j.mp4" poster="{OUTRO}/k.png"></video><audio src="/l.mp3"></audio>
<iframe src="{INTERNO}/m"></iframe><iframe srcdoc="<img src='{INTERNO}/n.png'>"></iframe>
<object data="{INTERNO}/o.pdf"></object>
<svg><image href="{OUTRO}/q.svg"/><use href="{INTERNO}/r.svg#x"/></svg>
<script src="{OUTRO}/s.js"></script><script>fetch("{INTERNO}/t")</script>
<form action="{INTERNO}/u" method="post"><button>Enviar</button></form>
"""
FIM = '<embed src="/p.swf">'
# Links com nome de página prioritária que levam para fora do site ou para a rede interna.
LINKS_HOSTIS = """
<a href="http://127.0.0.1:8000/sobre">Quem somos</a>
<a href="//169.254.169.254/servicos">Serviços</a>
<a href="https://example.com@www.example.org/contato">Contato</a>
<a href="https://www.example.org/agendamento">Agendamento</a>
"""


@pytest.mark.parametrize(
    "cabeca", ["", f'<base href="{OUTRO}/">'], ids=["sem-base", "base-de-fora"]
)
def test_pagina_hostil_nao_faz_o_coletor_buscar_subrecurso_nem_link_de_fora(
    cabeca: str,
):
    corpo = html(f"<h1>Loja</h1>{SUBRECURSOS}{LINKS_HOSTIS}{TEXTO}{FIM}")
    amb = ambiente(
        {f"{SITE}/": pagina(corpo.replace(b"<head>", b"<head>" + cabeca.encode()))}
    )
    with amb.buscador() as buscador:
        resposta = buscador(f"{SITE}/")

    assert amb.servidor.urls() == [f"{SITE}/robots.txt", f"{SITE}/"]
    assert [p["url"] for p in resposta["paginas"]] == [f"{SITE}/"]
    assert "Atendimento sintético" in resposta["markdown"]


# ------------------------------------------------------------------------------- ciclos
@pytest.mark.parametrize(
    "rotas",
    [
        {"/": redirect("/")},
        {"/": redirect("/b"), "/b": redirect("/")},
        {"/": redirect("/b"), "/b": redirect("/c"), "/c": redirect("/b")},
    ],
    ids=["para-si-mesma", "a-b-a", "a-b-c-b"],
)
def test_ciclo_de_redirects_termina_com_o_motivo(rotas: dict):
    amb = ambiente({f"{SITE}{caminho}": rota for caminho, rota in rotas.items()})
    with amb.buscador() as buscador:
        resposta = buscador(f"{SITE}/")

    assert resposta["erro"].startswith("redirects_demais")
    paginas = [u for u in amb.servidor.urls() if not u.endswith("/robots.txt")]
    assert len(paginas) == 6  # a página pedida e os 5 redirects do limite padrão.


def test_paginas_que_linkam_umas_as_outras_e_a_si_mesmas_sao_lidas_uma_vez():
    menu = (
        '<a href="/">Início</a><a href="/sobre">Quem somos</a>'
        '<a href="/servicos">Serviços</a><a href="/contato">Contato</a>'
    )
    paginas = ("/sobre", "/servicos", "/contato")
    amb = ambiente(
        {f"{SITE}{p}": pagina(html(f"<h1>{p}</h1>{menu}{TEXTO}")) for p in paginas}
    )
    with amb.buscador() as buscador:
        buscador(f"{SITE}/sobre")

    assert amb.servidor.urls() == [f"{SITE}/robots.txt", *(SITE + p for p in paginas)]


# ------------------------------------------------------- recusa e tempo esgotado no lote
HOSTIL = "https://example-a.com.br"
BOM = "https://example-b.com.br"


def _tempo_esgotado(pedido: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("sintético", request=pedido)


def _status(status: int, **cabecalhos: str) -> httpx.Response:
    return httpx.Response(status, headers=cabecalhos, content=b"")


@pytest.mark.parametrize(
    ("rota", "motivo", "pedidos"),
    [
        pytest.param(_status(403), "bloqueio", 1, id="403"),
        pytest.param(_status(429), "retry_after_invalido", 1, id="429-sem-espera"),
        pytest.param(
            _status(429, **{"retry-after": "5"}), "limite_429", 2, id="429-repetido"
        ),
        pytest.param(_tempo_esgotado, "limite_tempo_pagina", 1, id="tempo-esgotado"),
    ],
)
def test_site_que_recusa_no_lote_fica_com_o_motivo_e_nao_afeta_o_vizinho(
    tmp_path, rota, motivo: str, pedidos: int
):
    entrada = tmp_path / "leads.csv"
    entrada.write_text(f"id,url_bruta\n1,{HOSTIL}/\n2,{BOM}/\n", encoding="utf-8")
    amb = ambiente({f"{HOSTIL}/": rota} | site_completo(BOM))
    with amb.buscador() as buscador:
        coletar_csv(entrada, tmp_path / "saida", buscador)

    recusado, vizinho = ler_json_resultado(tmp_path / "saida" / "resultado.json")
    assert recusado["status_coleta"] == "inconclusiva"
    assert recusado["pendencia"].startswith(motivo)
    assert not recusado.get("evidencia")
    assert amb.servidor.urls().count(f"{HOSTIL}/") == pedidos
    assert vizinho["status_coleta"] == "ok"
    assert vizinho["evidencia"]["fonte"] == f"{BOM}/"
