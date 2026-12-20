"""Declaração de perfil no HTML da empresa, sem consultar a plataforma (#238)."""

import builtins
import io
import os
import socket
import sys
from dataclasses import replace

import pytest
from catalogo_sintetico import cnpj_sintetico
from site_conector import CNPJ, SITE, ambiente, formatado, html
from site_sintetico import com_pedaco, valores
from transporte_falso import pagina

from raio_x import empresas
from raio_x.contatos import LIMITE
from raio_x.pistas import Action, Node, Result
from raio_x.site.conector import Situacao, decidir_dominio_oficial
from raio_x.site.extracao import (
    LIMITE_LISTA,
    LIMITE_URL,
    Campo,
    DadosDoSite,
    ExtracaoInvalida,
    Origem,
    extrair,
)
from raio_x.site.manifesto import ACAO_LER, ADAPTADOR

URL = f"{SITE}/empresa"
BASE = "https://instagram.com/"
MARCA = "rastro_sintetico_238"


def ancora(href):
    return f'<a href="{href}">Perfil</a>'


@pytest.mark.parametrize(
    "host", ["instagram.com", "www.instagram.com", "WWW.INSTAGRAM.COM"]
)
def test_primeira_origem_e_identificador(host):
    primeiro = f"https://{host}/Loja_1.Teste/?origem={MARCA}#fim"
    corpo = (
        '<a href="/sobre">Sobre</a>' + ancora(primeiro) + ancora(BASE + "loja_1.teste")
    )
    dados = extrair(URL + "#rodape", com_pedaco(corpo))
    valor = empresas.normalizar_recurso("perfil_plataforma", "instagram/Loja_1.Teste")
    assert valor == "instagram/loja_1.teste"
    assert dados.perfis_declarados == (
        Campo(valor, Origem(URL, "(//a)[2]/@href", "Loja_1.Teste")),
    )


def test_ausencia_e_construcao_posicional_anterior():
    anterior = DadosDoSite(URL, (), (), (), (), (), (), (), (), True)
    assert anterior.identidade_completa and anterior.perfis_declarados == ()
    assert extrair(URL, "<p>Sem links</p>") == anterior
    assert DadosDoSite(URL).perfis_declarados == ()


@pytest.mark.parametrize(
    "href",
    [
        "",
        "/loja",
        "//instagram.com/loja",
        "http://instagram.com/loja",
        "https:instagram.com/loja",
        "https:///instagram.com/loja",
        "https://instagram.com.example.com/loja",
        "https://instagram.com./loja",
        "https://m.instagram.com/loja",
        "https://l.instagram.com/?u=loja",
        "https://instagram.com@example.com/loja",
        "https://teste@instagram.com/loja",
        "https://instagram.com:8443/loja",
        "https://instagram.com:443/loja",
        "https://instagram.com:/loja",
        "https://instagram.com\\@example.com/loja",
        "https://example.com/?url=" + BASE + "loja",
        "https://inſtagram.example.com/loja",
        "https://instagram.com%2eexample.com/loja",
    ],
)
def test_endereco_ambiguo(href):
    assert extrair(URL, ancora(href)).perfis_declarados == ()


@pytest.mark.parametrize(
    "caminho",
    [
        "",
        "?nome=loja",
        "/loja",
        "loja//",
        "loja/fotos",
        "loja/../outra",
        ".",
        "..",
        ".loja",
        "loja.",
        "lo..ja",
        "lo-ja",
        "lo ja",
        "lo&#9;ja",
        "@loja",
        "loja%2F",
        "%6Coja",
        "loja%253F",
        "loja%23",
        "loja\\outra",
        "lojaç",
        "lojaK",
        "a" * 31,
        "P/",
        "p/123",
        "reel/123",
        "reels",
        "tv/123",
        "Stories/",
        "explore",
        "accounts/login",
        "share?url=loja",
        "sharing",
        "share/",
        "reel",
        "accounts",
        "oembed?url=loja",
        "web/redirect",
        "loja?x=ta&#9;b",
        "direct",
        "redirect?url=loja",
        "l/?u=loja",
        "_u/loja",
    ],
)
def test_caminho_invalido_ou_reservado(caminho):
    assert extrair(URL, ancora(BASE + caminho)).perfis_declarados == ()


@pytest.mark.parametrize("nome", ["x", "a" * 30])
def test_limites_de_nome_e_url(nome):
    inicio = BASE + nome + "#"
    href = inicio.ljust(LIMITE_URL, "x")
    assert valores(extrair(URL, ancora(href)).perfis_declarados) == [
        "instagram/" + nome
    ]
    assert extrair(URL, ancora(href + "x")).perfis_declarados == ()


def test_sem_inferencia_de_texto_json_ou_html_descartado():
    href = BASE + "loja_teste"
    link = ancora(href)
    corpo = (
        f'<p>@loja_teste {href}</p><a data-href="{href}">Perfil</a>'
        f'<script type="application/ld+json">{{"@type":"Organization","sameAs":"{href}"}}</script>'
        f"<!--{link}--><template>{link}</template><noscript>{link}</noscript>"
        f"<script>{link}</script><svg>{link}</svg><iframe>{link}</iframe>"
    )
    dados = extrair(URL, com_pedaco(corpo))
    assert href in valores(dados.json_ld)
    assert dados.perfis_declarados == ()


@pytest.mark.parametrize("total", [LIMITE_LISTA, LIMITE_LISTA + 1])
@pytest.mark.parametrize("quantidade", [0, 1, LIMITE, LIMITE + 1])
def test_ordem_limite_e_identidade_independentes(total, quantidade):
    corpo = (
        '<a href="/sobre">Sobre</a><h2>Serviços</h2><ul><li>Teste</li></ul>'
        + "".join(
            f"<p>CNPJ {formatado(cnpj_sintetico(11 + n))}</p>"
            for n in range(quantidade)
        )
    )
    links = "".join(
        ancora(f"{BASE}Exemplo_{n}") + ancora(f"{BASE}exemplo_{n}/?x=1")
        for n in range(total)
    )
    sem = extrair(URL, com_pedaco(corpo))
    com = extrair(URL, com_pedaco(corpo + links))
    assert extrair(URL, com_pedaco(corpo + links)) == com
    assert valores(com.perfis_declarados) == [
        f"instagram/exemplo_{n}" for n in range(LIMITE_LISTA)
    ]
    assert replace(com, perfis_declarados=()) == sem
    assert com.identidade_completa is (quantidade <= LIMITE)
    assert len(com.cnpjs) == min(quantidade, LIMITE)
    assert com.links_institucionais and com.servicos and not com.links_agregadores
    antes = decidir_dominio_oficial({"example.com": [sem]}, cnpj=CNPJ)
    assert decidir_dominio_oficial({"example.com": [com]}, cnpj=CNPJ) == antes
    assert antes.situacao == (
        Situacao.OFICIAL if quantidade else Situacao.SEM_EVIDENCIA
    )


def test_sem_efeitos_e_sem_rastro(monkeypatch, caplog, capsys):
    def proibido(*args, **kwargs):
        pytest.fail("acesso externo ou abertura de arquivo")

    href = f"{BASE}loja_teste/?origem={MARCA}#{MARCA}"
    corpo = ancora(href) + ancora(f"{BASE}loja%2F{MARCA}")
    with monkeypatch.context() as m:
        for nome in ("socket", "create_connection", "getaddrinfo", "gethostbyname"):
            m.setattr(socket, nome, proibido)
        for modulo in (builtins, io, os):
            m.setattr(modulo, "open", proibido)
        for nome in ("anthropic", "openai", "raio_x.provedores_ia"):
            m.setitem(sys.modules, nome, None)
        dados = extrair(URL, corpo)
        with pytest.raises(ExtracaoInvalida, match="URL da página inválida") as erro:
            extrair(MARCA, corpo)
    assert valores(dados.perfis_declarados) == ["instagram/loja_teste"]
    assert MARCA not in repr(dados.perfis_declarados)
    assert MARCA not in str(erro.value) + caplog.text + repr(capsys.readouterr())


def test_perfil_nao_propoe_acao_nem_aresta():
    corpo = ancora(BASE + "loja_teste")
    amb = ambiente({f"{SITE}/": pagina(html(corpo))})
    acao = Action(ACAO_LER, Node("dominio", "example.com"), "completo", ADAPTADOR)
    assert amb.conector().executar(acao) == Result(acao)
    assert [u for u in amb.servidor.urls() if not u.endswith("robots.txt")] == [
        f"{SITE}/"
    ]
