"""Do HTML ao roteador e de volta ao site (#237), sem acesso externo."""

import logging
import socket
from dataclasses import replace
from unittest.mock import Mock

import httpx
import pytest
from site_conector import (
    CNPJ,
    SITE,
    ambiente,
    aprova_tudo,
    dns_publico,
    formatado,
    html,
)
from transporte_falso import HTML, pagina, redirect

from raio_x.pistas import (
    DIREITOS_PADRAO,
    Action,
    Descarte,
    Direitos,
    Edge,
    EvidenciaRef,
    Manifesto,
    Motivo,
    Node,
    Origem,
    PistaInvalida,
    PolicyGate,
    Relacao,
    Result,
    ResultadoInvalido,
    Roteador,
)
from raio_x.site import extracao
from raio_x.site.agregadores import Agregador
from raio_x.site.conector import ConectorSite, VinculoAgregador
from raio_x.site.manifesto import FONTE_SITES, MANIFESTO

DOMINIO = Node("dominio", "example.com")
URL = "https://links.example.org/alvo"
PAGINA = Node("url_canonica", URL)
PERFIL = Node("perfil_plataforma", "rede/alvo")
FONTE = Agregador.manifesto.politica
ORIGEM = Origem("leitor_site", FONTE_SITES, DOMINIO)
RETORNO = Origem("leitor_agregador", FONTE, PAGINA)
SITE_ACAO = Action("ler_site", DOMINIO, "completo", "leitor_site")
LINKS_ACAO = Action("ler_links", PAGINA, "completo", "leitor_agregador")
REF = EvidenciaRef("ev-ida")
LIVRE = Direitos("permitido", executar=True, repassar=True)
DIREITOS = {**DIREITOS_PADRAO, FONTE: LIVRE}
MARCA = "corpo-sintetico-237"
GUIA = "https://guia.example.org/outro"
MAPA = "https://google.example.org/maps/outro"
LINKS = ("HTTPS://LINKS.EXAMPLE.ORG/alvo#topo", GUIA, MAPA, URL + "#fim")


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch):
    def barrar(*args, **kwargs):
        pytest.fail("acesso externo")

    for nome in ("socket", "create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, nome, barrar)
    # Só os nomes da lista são sintéticos. O classificador e o extrator são reais.
    monkeypatch.setattr(
        extracao, "_AGREGADORES", ("links.example.org", "guia.example.org")
    )


def corpo(links, *, cnpj=False, menu=""):
    texto = f"<p>CNPJ {formatado(CNPJ)}</p>" if cnpj else ""
    return html(
        menu + texto + MARCA + "".join(f'<a href="{url}">Links</a>' for url in links)
    )


def site(links=LINKS, *, cnpj=False):
    return ambiente({f"{SITE}/": pagina(corpo(links, cnpj=cnpj))})


def conector(amb, verificar, dominio=DOMINIO, destino=PAGINA):
    return ConectorSite(
        amb.transporte(), agregador=VinculoAgregador(dominio, destino, verificar)
    )


def referencia(origem, destino):
    return {(ORIGEM, PAGINA): REF}.get((origem, destino))


@pytest.mark.parametrize("links", [LINKS, LINKS[::-1], ()])
def test_mesmas_paginas_preservam_cnpj_e_acrescentam_uma_pista(links):
    rotas = {
        f"{SITE}/": pagina(corpo(links, menu='<a href="/sobre">Sobre</a>')),
        f"{SITE}/sobre": pagina(corpo([LINKS[0]], cnpj=True)),
    }
    padrao = ambiente(rotas).conector()
    verificar = Mock(side_effect=referencia)
    opcional = conector(ambiente(rotas), verificar)
    assert padrao.manifesto is ConectorSite.manifesto is MANIFESTO
    assert MANIFESTO.emits == ("cnpj",)
    assert opcional.manifesto == replace(MANIFESTO, emits=("cnpj", "url_canonica"))
    (cnpj,) = padrao.executar(SITE_ACAO).arestas
    assert cnpj.relacao == Relacao.DECLARA
    assert cnpj.para == Node("cnpj", CNPJ)
    original, pista = opcional.executar(SITE_ACAO).arestas
    assert original == cnpj
    assert pista == Edge(Relacao.LINKS_TO, DOMINIO, PAGINA, ORIGEM, REF)
    assert pista.identidades == ()
    verificar.assert_called_once_with(ORIGEM, PAGINA)


@pytest.mark.parametrize(
    ("dominio", "destino", "verificar", "motivo"),
    [
        (None, PAGINA, referencia, "Domínio"),
        (PAGINA, PAGINA, referencia, "Domínio"),
        (DOMINIO, DOMINIO, referencia, "Página"),
        (DOMINIO, PAGINA, None, "Verificador"),
    ],
)
def test_vinculo_invalido_antes_de_ler(dominio, destino, verificar, motivo):
    amb = site()
    with pytest.raises(PistaInvalida, match=motivo):
        conector(amb, verificar, dominio, destino)
    assert not amb.servidor.pedidos


@pytest.mark.parametrize(
    ("links", "dominio", "destino"),
    [
        ([], DOMINIO, PAGINA),
        ([""], DOMINIO, PAGINA),
        ([URL + "/outro"], DOMINIO, PAGINA),
        ([URL + "?alvo=outro"], DOMINIO, PAGINA),
        ([GUIA, MAPA], DOMINIO, PAGINA),
        ([URL], Node("dominio", "example.net"), PAGINA),
        ([URL], DOMINIO, Node("url_canonica", URL + "2")),
        ([SITE + "/sobre"], DOMINIO, Node("url_canonica", SITE + "/sobre")),
    ],
)
def test_sem_par_observado_nao_consulta_evidencia(links, dominio, destino):
    verificar = Mock(return_value=REF)
    r = conector(site(links), verificar, dominio, destino).executar(SITE_ACAO)
    assert r == Result(SITE_ACAO)
    verificar.assert_not_called()


def test_configuracao_parcial_nao_habilita_manifesto():
    amb = site()
    with pytest.raises(PistaInvalida, match="Vínculo de agregador"):
        ConectorSite(amb.transporte(), agregador=PAGINA)
    assert not amb.servidor.pedidos


def test_escopo_diferente_nao_herda_vinculo():
    verificar = Mock(return_value=REF)
    acao = replace(SITE_ACAO, escopo="outro")
    assert conector(site(), verificar).executar(acao) == Result(acao)
    verificar.assert_not_called()


def test_redirect_para_outro_host_nao_atribui_link_ao_site():
    outro = "https://outra.example.com/"
    amb = ambiente(
        {f"{SITE}/": redirect(outro), outro: pagina(corpo([URL], cnpj=True))}
    )
    verificar = Mock(return_value=REF)
    (declaracao,) = conector(amb, verificar).executar(SITE_ACAO).arestas
    assert outro in amb.servidor.urls()
    assert declaracao.para == Node("cnpj", CNPJ)
    verificar.assert_not_called()


@pytest.mark.parametrize(
    "resposta",
    [
        pagina(b""),
        pagina(corpo([URL]), **{"content-type": "text/plain"}),
        httpx.Response(404, headers=HTML, content=corpo([URL])),
        httpx.Response(206, headers=HTML, content=corpo([URL])),
        pagina(html(f'<div id="root"></div><a href="{URL}">Links</a>')),
    ],
)
def test_leitura_invalida_nao_propoe_link(resposta, caplog, capsys):
    verificar = Mock(return_value=REF)
    r = conector(ambiente({f"{SITE}/": resposta}), verificar).executar(SITE_ACAO)
    assert r == Result(SITE_ACAO)
    verificar.assert_not_called()
    assert MARCA not in repr((r, caplog.text, capsys.readouterr()))


def test_evidencia_recusada_na_segunda_chamada_preserva_so_cnpj():
    verificar = Mock(side_effect=[REF, None])
    leitor = conector(site(cnpj=True), verificar)
    primeira = leitor.executar(SITE_ACAO)
    cnpj, link = primeira.arestas
    assert link.evidencia == REF
    assert leitor.executar(SITE_ACAO).arestas == (cnpj,)
    assert verificar.call_count == 2


def roteador(
    amb, leitor, perfil, *, direitos=DIREITOS_PADRAO, limite=2, verificar=referencia
):
    gate = PolicyGate(
        resolvedor=dns_publico, guardrail_url=aprova_tudo, direitos=direitos
    )
    evidencias = {
        (RETORNO, DOMINIO): EvidenciaRef("ev-volta"),
        (RETORNO, PERFIL): EvidenciaRef("ev-perfil"),
    }
    agregador = Agregador(PAGINA, leitor, lambda o, d: evidencias.get((o, d)))
    perfil.manifesto = Manifesto(
        "rede", ("perfil_plataforma",), ("dominio",), ("ler_perfil",), 1, 1, "LinkedIn"
    )
    return Roteador(
        alvo="alvo",
        adaptadores=[conector(amb, verificar), agregador, perfil],
        avaliador=gate,
        limite_de_acoes=limite,
    )


@pytest.mark.parametrize("falha", [MARCA, ValueError(MARCA)])
def test_verificador_invalido_sem_resposta_bruta_ou_efeito_parcial(
    falha, caplog, capsys
):
    caplog.set_level(logging.DEBUG)
    leitor = Mock()
    router = roteador(
        site(cnpj=True), leitor, Mock(), verificar=Mock(side_effect=[falha])
    )
    with pytest.raises(
        ResultadoInvalido, match="verificação de evidência inválida"
    ) as erro:
        router.executar([DOMINIO])
    r = router.instantaneo()
    assert r.resultados == r.arestas == ()
    assert erro.value.__context__ is erro.value.__cause__ is None
    assert MARCA not in repr((erro.value, r, caplog.text, capsys.readouterr()))
    leitor.assert_not_called()


@pytest.mark.parametrize(
    ("direitos", "limite", "motivo", "detalhe"),
    [
        (DIREITOS_PADRAO, 2, Motivo.POLITICA_NEGADA, "destino_sem_direito"),
        (
            {**DIREITOS, FONTE_SITES: replace(LIVRE, repassar=False)},
            2,
            Motivo.POLITICA_NEGADA,
            "origem_sem_direito",
        ),
        (DIREITOS, 1, Motivo.LIMITE_DE_PASSOS, "ler_links/completo"),
    ],
)
def test_parada_antes_do_leitor(direitos, limite, motivo, detalhe):
    amb, leitor, perfil = site(), Mock(), Mock()
    router = roteador(amb, leitor, perfil, direitos=direitos, limite=limite)
    r = router.executar([DOMINIO])
    assert r.acoes == (SITE_ACAO,)
    assert r.custo_total == MANIFESTO.custo
    assert r.completo == (limite != 1)
    assert r.descartes == (Descarte(motivo, PAGINA, detalhe),)
    assert len(r.arestas) == 1 and r.arestas[0].para == PAGINA
    assert amb.servidor.urls() == [f"{SITE}/robots.txt", f"{SITE}/"]
    leitor.assert_not_called()
    perfil.executar.assert_not_called()


@pytest.mark.parametrize("links", [LINKS, LINKS[::-1]])
def test_ciclo_desde_html_sem_repetir_acao_nem_ler_perfil(links):
    amb = site(links)
    leitor = Mock(return_value=[DOMINIO, PERFIL, DOMINIO])
    perfil = Mock()
    r = roteador(amb, leitor, perfil, direitos=DIREITOS, limite=3).executar(
        [DOMINIO, DOMINIO]
    )
    assert r.acoes == (SITE_ACAO, LINKS_ACAO)
    assert r.completo and r.custo_total == 3
    assert len(r.arestas) == 3
    assert r.resultados[0].arestas[0].origem == ORIGEM
    assert (
        Edge(Relacao.LINKS_TO, PAGINA, DOMINIO, RETORNO, EvidenciaRef("ev-volta"))
        in r.arestas
    )
    assert r.descartes == (
        Descarte(Motivo.DUPLICADA, DOMINIO, "ler_site/completo"),
        Descarte(Motivo.POLITICA_NEGADA, PERFIL, "destino_sem_direito"),
    )
    assert amb.servidor.urls() == [f"{SITE}/robots.txt", f"{SITE}/"]
    leitor.assert_called_once_with(PAGINA)
    perfil.executar.assert_not_called()
    assert MARCA not in repr(r)


def test_interrupcao_apos_ida_preserva_resultado_do_site(caplog, capsys):
    def interromper(pagina):
        yield DOMINIO
        raise OSError(MARCA)

    leitor, perfil = Mock(side_effect=interromper), Mock()
    router = roteador(site(), leitor, perfil, direitos=DIREITOS)
    with pytest.raises(ResultadoInvalido, match="Leitura de links inválida") as erro:
        router.executar([DOMINIO])
    r = router.instantaneo()
    assert len(r.resultados) == len(r.arestas) == 1
    assert r.resultados[0].acao == SITE_ACAO
    assert r.arestas[0].para == PAGINA
    assert erro.value.__context__ is erro.value.__cause__ is None
    assert MARCA not in repr((erro.value, r, caplog.text, capsys.readouterr()))
    leitor.assert_called_once_with(PAGINA)
    perfil.executar.assert_not_called()


MALFORMADOS = {
    "rotulo_vazio": "https://a..links.example.org/outro",
    "rotulo_longo": f"https://{'a' * 64}.links.example.org/outro",
}


@pytest.mark.parametrize("malformado", MALFORMADOS.values(), ids=MALFORMADOS)
@pytest.mark.parametrize("antes", [True, False], ids=["antes", "depois"])
def test_issue_254_link_malformado_nao_impede_cnpj_nem_pista(antes, malformado):
    links = (malformado, URL) if antes else (URL, malformado)
    verificar = Mock(side_effect=referencia)
    cnpj, pista = (
        conector(site(links, cnpj=True), verificar).executar(SITE_ACAO).arestas
    )
    assert cnpj.para == Node("cnpj", CNPJ)
    assert pista == Edge(Relacao.LINKS_TO, DOMINIO, PAGINA, ORIGEM, REF)
    verificar.assert_called_once_with(ORIGEM, PAGINA)


@pytest.mark.parametrize("malformado", MALFORMADOS.values(), ids=MALFORMADOS)
def test_issue_254_so_link_malformado_mantem_cnpj_sem_pista(malformado):
    verificar = Mock(return_value=REF)
    (cnpj,) = (
        conector(site((malformado,), cnpj=True), verificar).executar(SITE_ACAO).arestas
    )
    assert cnpj.para == Node("cnpj", CNPJ)
    verificar.assert_not_called()


@pytest.mark.parametrize("falha", [MARCA, ValueError(MARCA)])
def test_issue_254_link_malformado_nao_esconde_verificador_invalido(
    falha, caplog, capsys
):
    caplog.set_level(logging.DEBUG)
    links = (*MALFORMADOS.values(), URL)
    leitor = conector(site(links, cnpj=True), Mock(side_effect=[falha]))
    with pytest.raises(
        ResultadoInvalido, match="verificação de evidência inválida"
    ) as erro:
        leitor.executar(SITE_ACAO)
    assert erro.value.__context__ is erro.value.__cause__ is None
    assert MARCA not in repr((erro.value, caplog.text, capsys.readouterr()))
