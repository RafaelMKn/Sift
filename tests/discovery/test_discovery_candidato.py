"""Candidato: validação, identidade e mesclagem (#153)."""

from typing import Any

import pytest
from discovery_sintetico import SITE_A, SITE_B, candidato, cnpj_invalido

from raio_x.discovery import Candidato, CandidatoInvalido, Origem


def test_issue_153_identidade_e_o_cnpj_ou_a_chave_da_fonte() -> None:
    assert candidato(1).identidade == f"cnpj:{cnpj_invalido(1)}"
    ponto = Candidato(fonte="osm", chave="node:5", nome="Ponto")
    assert ponto.identidade == "osm:node:5"
    assert ponto.origens == (Origem("osm", "node:5"),)


def test_issue_153_nome_e_dominio_nao_entram_na_identidade() -> None:
    a = candidato(1, dominio=SITE_A, nome="Igual")
    b = candidato(2, dominio=SITE_A, nome="Igual")
    assert a.dominio == b.dominio == "example.com"
    assert a.identidade != b.identidade


@pytest.mark.parametrize(
    "campos",
    [
        {"fonte": ""},
        {"fonte": None},
        {"chave": "  "},
        {"nome": 3},
        {"nome": ""},
        {"cnpj": "123"},
        {"cnpj": 10**13},
        {"cnpj": "1234567800019x"},
        {"dominio": "https://example.com/x"},
        {"dominio": "sem ponto"},
        {"dominio": ""},
        {"latitude": True},
        {"longitude": "1.5"},
        {"uf": ""},
    ],
)
def test_issue_153_candidato_malformado_e_recusado(campos: dict[str, Any]) -> None:
    base: dict[str, Any] = {"fonte": "rfb", "chave": "k"}
    with pytest.raises(CandidatoInvalido):
        Candidato(**{**base, **campos})


def test_issue_153_mesclar_preenche_o_que_falta_e_junta_as_origens() -> None:
    a = candidato(1, nome=None)
    b = Candidato(
        fonte="osm",
        chave="k",
        cnpj=cnpj_invalido(1),
        nome="Nome do outro",
        dominio=SITE_B,
        uf="RJ",
    )
    junto = a.mesclar(b)
    assert (junto.nome, junto.dominio, junto.uf) == (
        "Nome do outro",
        "example.com.br",
        "RJ",
    )
    assert junto.fonte == "rfb"
    assert junto.origens == (Origem("osm", "k"), Origem("rfb", cnpj_invalido(1)))
    assert candidato(1).mesclar(candidato(1, nome="x")).nome == candidato(1).nome


def test_issue_153_mesclar_recusa_identidades_diferentes() -> None:
    with pytest.raises(CandidatoInvalido):
        candidato(1).mesclar(candidato(2))
