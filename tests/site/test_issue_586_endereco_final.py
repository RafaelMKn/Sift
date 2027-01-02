"""Endereço final das páginas além da inicial, pelo leitor do site (#586). Só dados sintéticos."""

import httpx
import pytest
from site_conector import SITE, ambiente, site_completo
from transporte_falso import HTML, redirect

from raio_x import coleta

OUTRAS = [f"{SITE}/{nome}" for nome in ("servicos", "contato", "agendamento")]


def coletar(rotas) -> list[str]:
    url = SITE + "/"
    item = {"id": 1, "url_bruta": url, "url_limpa": url, "decisao": "APROVADA"}
    registro = coleta.coletar_linha(
        {**item, "motivos": "", "tipo": "site"}, ambiente(rotas).buscador()
    )
    return [p["fonte"] for p in registro["evidencia"]["paginas"]]


def site_com_final(tamanho: int, corpo: bytes | None = None):
    """Site em que a página "sobre" termina num endereço de `tamanho` caracteres."""
    rotas = site_completo()
    inicio = f"{SITE}/sobre/"
    final = inicio + "a" * (tamanho - len(inicio))
    rotas[final] = (
        rotas[f"{SITE}/sobre"]
        if corpo is None
        else httpx.Response(200, headers=HTML, content=corpo)
    )
    rotas[f"{SITE}/sobre"] = redirect(final)
    return rotas, final


@pytest.mark.parametrize(("tamanho", "entra"), [(2048, True), (2049, False)])
def test_issue_586_endereco_final_vale_ate_o_limite_do_leitor(tamanho, entra):
    rotas, final = site_com_final(tamanho)
    assert coletar(rotas) == [*([final] if entra else []), *OUTRAS]


def test_issue_586_endereco_so_e_conferido_em_pagina_com_texto(monkeypatch):
    conferidos = []
    original = coleta._contato_no_endereco

    def anotar(url, inicial):
        conferidos.append(url)
        return original(url, inicial)

    monkeypatch.setattr(coleta, "_contato_no_endereco", anotar)
    rotas, _ = site_com_final(2049, corpo=b"")
    assert coletar(rotas) == OUTRAS
    assert conferidos == OUTRAS
