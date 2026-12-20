"""O buscador reutilizado guarda o ritmo e os domínios encerrados de cada site (#171, rodada 2).

Trocar de site não pode zerar o intervalo (Crawl-delay incluído, e a releitura do robots.txt conta)
nem reabrir um domínio que o transporte já encerrou.
"""

import httpx
from site_conector import html
from transporte_falso import pagina
from site_conector import ambiente as montar

A = "https://example.com"
B = "https://example.org"
ROBOTS_COM_ATRASO = b"User-agent: *\nCrawl-delay: 10\n"


def rotas_simples() -> dict:
    corpo = html("<h1>Início</h1><p>" + "texto da página inicial. " * 20 + "</p>")
    return {
        f"{A}/": pagina(corpo),
        f"{B}/": pagina(corpo),
        f"{A}/robots.txt": pagina(ROBOTS_COM_ATRASO, **{"content-type": "text/plain"}),
    }


def instantes(amb, base: str) -> list[float]:
    return [t for t, u in amb.servidor.pedidos if u.startswith(base)]


def test_crawl_delay_vale_quando_o_buscador_volta_ao_dominio():
    amb = montar(rotas_simples())
    buscador = amb.buscador()

    buscador(f"{A}/")
    buscador(f"{B}/")
    buscador(f"{A}/")

    tempos = instantes(amb, A)
    assert len(tempos) >= 2
    assert all(b - a >= 10.0 for a, b in zip(tempos, tempos[1:], strict=False)), tempos


def test_o_robots_nao_e_baixado_de_novo_ao_voltar_ao_dominio():
    amb = montar(rotas_simples())
    buscador = amb.buscador()

    for url in (f"{A}/", f"{B}/", f"{A}/"):
        buscador(url)

    assert amb.servidor.urls().count(f"{A}/robots.txt") == 1


def test_dominio_encerrado_continua_encerrado_depois_da_troca_de_site():
    rotas = rotas_simples()
    rotas[f"{A}/"] = httpx.Response(
        403, headers={"content-type": "text/html"}, content=b"no"
    )
    amb = montar(rotas)
    buscador = amb.buscador()

    primeira = buscador(f"{A}/")
    buscador(f"{B}/")
    pedidos_antes = len(instantes(amb, A))
    segunda = buscador(f"{A}/")

    assert primeira["erro"].startswith("bloqueio")
    assert segunda["erro"].startswith("dominio_encerrado")
    assert (
        len(instantes(amb, A)) == pedidos_antes
    )  # nenhum pedido novo ao domínio encerrado.
