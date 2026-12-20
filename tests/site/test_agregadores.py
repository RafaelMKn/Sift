"""Agregadores (#232). Roteador e Policy Gate reais, direitos e leituras em memória."""

import logging
import socket
from dataclasses import replace
from unittest.mock import Mock, call

import pytest
from site_conector import PUBLICO

from raio_x import arquivos
from raio_x.db.sqlite_grafo import GrafoSqlite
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
from raio_x.site.agregadores import Agregador
from raio_x.site.manifesto import MANIFESTO

FONTE = "Agregadores de links"
LIVRE = Direitos("permitido", executar=True, repassar=True)
DIREITOS = {**DIREITOS_PADRAO, FONTE: LIVRE}
PAGINA = Node("url_canonica", "HTTPS://LINKS.EXAMPLE.ORG/alvo#topo")
SITE = Node("dominio", "example.com")
PERFIL = Node("perfil_plataforma", "rede/institucional")
ORIGEM = Origem("leitor_agregador", FONTE, PAGINA)
ACAO = Action("ler_links", PAGINA, "completo", "leitor_agregador")
EV_SITE = EvidenciaRef("ev-site")
EV_PERFIL = EvidenciaRef("ev-perfil")
VOLTA = Edge(Relacao.LINKS_TO, PAGINA, SITE, ORIGEM, EV_SITE)
REDE = Edge(Relacao.LINKS_TO, PAGINA, PERFIL, ORIGEM, EV_PERFIL)
MARCA = "resposta-bruta-232"


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch):
    def barrar(*args, **kwargs):
        pytest.fail("acesso à rede")

    for nome in ("socket", "create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, nome, barrar)


def evidencia(origem, destino):
    return {(ORIGEM, SITE): EV_SITE, (ORIGEM, PERFIL): EV_PERFIL}.get((origem, destino))


def roteador(leitor, *outros, direitos=DIREITOS, limite=5, verificar=evidencia):
    gate = PolicyGate(
        resolvedor=lambda _: [PUBLICO],
        guardrail_url=lambda _: {"decisao": "APROVADA"},
        direitos=direitos,
    )
    return Roteador(
        alvo="alvo",
        adaptadores=[Agregador(PAGINA, leitor, verificar), *outros],
        avaliador=gate,
        limite_de_acoes=limite,
    )


def site_falso(*, identidades=()):
    manifesto = replace(MANIFESTO, emits=("url_canonica",))
    origem = Origem(manifesto.nome, manifesto.politica, SITE)
    ida = Edge(
        Relacao.LINKS_TO, SITE, PAGINA, origem, EvidenciaRef("ev-ida"), identidades
    )
    site = Mock(manifesto=manifesto)
    site.executar.side_effect = lambda acao: Result(acao, (ida, ida))
    return site, ida


@pytest.mark.parametrize(
    ("direitos", "motivo"),
    [
        (DIREITOS_PADRAO, "destino_sem_direito"),
        (
            {k: v for k, v in DIREITOS_PADRAO.items() if k != FONTE},
            "destino_desconhecido",
        ),
    ],
)
def test_destino_recusado_antes_do_leitor(direitos, motivo):
    site, ida = site_falso()
    leitor = Mock()
    r = roteador(leitor, site, direitos=direitos).executar([SITE])
    assert r.arestas == (ida,)
    assert r.descartes == (Descarte(Motivo.POLITICA_NEGADA, PAGINA, motivo),)
    leitor.assert_not_called()


def test_sem_repasse_nao_volta_como_semente():
    site, _ = site_falso()
    leitor = Mock(return_value=[SITE])
    direitos = {**DIREITOS, FONTE: replace(LIVRE, repassar=False)}
    r = roteador(leitor, site, direitos=direitos).executar([PAGINA])
    assert r.acoes == (ACAO,)
    assert r.arestas == (VOLTA,)
    assert r.descartes == (
        Descarte(Motivo.POLITICA_NEGADA, SITE, "origem_sem_direito"),
    )
    site.executar.assert_not_called()


def test_manifesto_e_resultado_por_link():
    assert Agregador.manifesto == Manifesto(
        "leitor_agregador",
        ("url_canonica",),
        ("dominio", "perfil_plataforma"),
        ("ler_links",),
        1,
        1,
        FONTE,
    )
    leitor = Mock(return_value=[Node("dominio", "WWW.EXAMPLE.COM"), PERFIL])
    verificar = Mock(side_effect=evidencia)
    perfil = Mock(
        manifesto=Manifesto(
            "rede",
            ("perfil_plataforma",),
            ("dominio",),
            ("ler_perfil",),
            1,
            1,
            "LinkedIn",
        )
    )
    r = roteador(leitor, perfil, verificar=verificar).executar([PAGINA])
    leitor.assert_called_once_with(
        Node("url_canonica", "https://links.example.org/alvo")
    )
    assert verificar.call_args_list == [call(ORIGEM, SITE), call(ORIGEM, PERFIL)]
    assert r.acoes == (ACAO,)
    assert r.resultados == (Result(ACAO, (VOLTA, REDE)),)
    assert r.arestas == (VOLTA, REDE)
    assert (
        Descarte(Motivo.POLITICA_NEGADA, PERFIL, "destino_sem_direito") in r.descartes
    )
    perfil.executar.assert_not_called()


@pytest.mark.parametrize("links", [[SITE, PERFIL, SITE], [PERFIL, SITE, PERFIL]])
def test_ciclo_no_limite_preserva_volta(links):
    leitor = Mock(return_value=links)
    site, ida = site_falso()
    r = roteador(leitor, site, limite=2).executar([SITE, SITE])
    inicial = Action("ler_site", SITE, "completo", "leitor_site")
    site.executar.assert_called_once_with(inicial)
    leitor.assert_called_once_with(PAGINA)
    assert r.acoes == (inicial, ACAO)
    assert r.resultados[1] == Result(ACAO, (VOLTA, REDE))
    assert r.arestas == tuple(sorted((ida, VOLTA, REDE)))
    assert r.completo
    assert r.descartes == (
        Descarte(Motivo.DUPLICADA, SITE, "ler_site/completo"),
        Descarte(Motivo.SEM_ADAPTADOR, PERFIL, "perfil_plataforma"),
    )


def test_limite_antes_da_leitura():
    leitor = Mock()
    site, ida = site_falso()
    r = roteador(leitor, site, limite=1).executar([SITE])
    assert not r.completo
    assert r.arestas == (ida,)
    assert r.descartes == (
        Descarte(Motivo.LIMITE_DE_PASSOS, PAGINA, "ler_links/completo"),
    )
    leitor.assert_not_called()


def test_outro_alvo_sem_vinculo():
    leitor = Mock()
    site, _ = site_falso(identidades=("outro",))
    r = roteador(leitor, site).executar([SITE])
    assert not r.arestas
    assert r.descartes == (Descarte(Motivo.SEM_VINCULO, PAGINA, "resolve outro alvo"),)
    leitor.assert_not_called()


@pytest.mark.parametrize(
    "acao",
    [
        None,
        replace(ACAO, recurso=Node("url_canonica", "https://links.example.org/outro")),
        replace(ACAO, acao="coletar"),
        replace(ACAO, escopo="outro"),
        replace(ACAO, adaptador="outro"),
    ],
)
def test_acao_incompativel(acao):
    leitor = Mock()
    with pytest.raises(PistaInvalida, match="Ação incompatível"):
        Agregador(PAGINA, leitor, evidencia).executar(acao)
    leitor.assert_not_called()


def test_configuracao_invalida():
    with pytest.raises(PistaInvalida, match="Página"):
        Agregador(SITE, Mock(), evidencia)
    with pytest.raises(PistaInvalida, match="obrigatórios"):
        Agregador(PAGINA, Mock(), None)


def test_pagina_vazia_nao_reaproveita_resultado():
    leitor = Mock(side_effect=[[SITE], []])
    adaptador = Agregador(PAGINA, leitor, evidencia)
    assert adaptador.executar(ACAO) == Result(ACAO, (VOLTA,))
    assert adaptador.executar(ACAO) == Result(ACAO)


def interromper():
    yield SITE
    raise OSError(MARCA)


@pytest.mark.parametrize(
    "resposta",
    [
        None,
        "",
        {},
        [SITE, MARCA],
        [SITE, PAGINA],
        [SITE, Node("perfil_plataforma", f"rede/{MARCA}")],
        interromper(),
    ],
)
def test_falha_sem_efeito_parcial(resposta, monkeypatch, tmp_path, caplog, capsys):
    escritas = Mock()
    for objeto, nome in [
        (GrafoSqlite, "gravar_nos"),
        (GrafoSqlite, "gravar_arestas"),
        (arquivos, "gravar_bytes_atomico"),
    ]:
        monkeypatch.setattr(objeto, nome, escritas)
    monkeypatch.chdir(tmp_path)
    caplog.set_level(logging.DEBUG)
    leitor = Mock(return_value=resposta)
    site, ida = site_falso()
    router = roteador(leitor, site)
    with pytest.raises(
        ResultadoInvalido, match="Leitura de links inválida ou interrompida"
    ) as erro:
        router.executar([SITE])
    leitor.assert_called_once_with(PAGINA)
    r = router.instantaneo()
    assert r.arestas == (ida,)
    assert len(r.resultados) == 1
    assert erro.value.__context__ is erro.value.__cause__ is None
    assert MARCA not in repr(
        (erro.value, r, caplog.records, caplog.text, capsys.readouterr())
    )
    escritas.assert_not_called()
    assert not list(tmp_path.iterdir())
