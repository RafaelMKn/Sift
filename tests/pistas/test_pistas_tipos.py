"""Tipos imutáveis do grafo de pistas (#150): validação na criação, sem rede."""

import dataclasses

import pytest

from raio_x.empresas import IdentidadeInvalida
from raio_x.pistas import (
    Action,
    Clue,
    Edge,
    EvidenciaRef,
    Node,
    Origem,
    PistaInvalida,
    Relacao,
    Result,
)

from pistas_sinteticas import CNPJ, CNPJ_DV_ERRADO, MANIFESTO_SITE, OUTRO_SITE, SITE


def _com_mascara(cnpj: str) -> str:
    return f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}"


def _origem() -> Origem:
    return Origem("leitor_site", MANIFESTO_SITE.politica, SITE)


def _aresta(**mudancas: object) -> Edge:
    base: dict[str, object] = {
        "relacao": Relacao.DECLARA,
        "de": SITE,
        "para": CNPJ,
        "origem": _origem(),
        "evidencia": EvidenciaRef("ev-1"),
    }
    return Edge(**{**base, **mudancas})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("tipo", "valor", "canonico"),
    [
        ("dominio", "example.com", "example.com"),
        ("dominio", "WWW.Example.com.", "example.com"),
        ("dominio", "example.com.br", "example.com.br"),
        (
            "url_canonica",
            "HTTPS://Example.com/contato#topo",
            "https://example.com/contato",
        ),
        ("perfil_plataforma", " Agregador/Exemplo ", "agregador/exemplo"),
        ("cnpj", CNPJ.valor, CNPJ.valor),
        ("cnpj", _com_mascara(CNPJ.valor), CNPJ.valor),
    ],
)
def test_no_normaliza_o_valor(tipo: str, valor: str, canonico: str) -> None:
    assert Node(tipo, valor).valor == canonico


@pytest.mark.parametrize(
    ("tipo", "valor"),
    [
        ("dominio", "https://example.com"),
        ("dominio", ""),
        ("url_canonica", "ftp://example.com/x"),
        ("perfil_plataforma", "sem-barra"),
    ],
)
def test_no_recusa_recurso_invalido_pelo_normalizador_da_empresa(
    tipo: str, valor: str
) -> None:
    with pytest.raises(IdentidadeInvalida):
        Node(tipo, valor)


@pytest.mark.parametrize(
    ("tipo", "valor", "motivo"),
    [
        ("pessoa", "alguem", "Tipo de nó desconhecido"),
        ("cnpj", "1234567800010", "CNPJ inválido"),
        ("cnpj", "123456780001000", "CNPJ inválido"),
        ("cnpj", "1234567800010a", "CNPJ inválido"),
        ("cnpj", "", "CNPJ inválido"),
        ("cnpj", 12345678000100, "CNPJ inválido"),
    ],
)
def test_no_recusa_tipo_e_cnpj_invalidos_com_o_motivo(
    tipo: str, valor: object, motivo: str
) -> None:
    with pytest.raises(PistaInvalida, match=motivo):
        Node(tipo, valor)  # type: ignore[arg-type]


def test_no_cnpj_guarda_o_formato_e_deixa_os_digitos_para_o_roteador() -> None:
    assert Node("cnpj", CNPJ_DV_ERRADO.valor).valor == CNPJ_DV_ERRADO.valor
    assert CNPJ_DV_ERRADO != CNPJ


def test_no_e_imutavel_e_ordenavel() -> None:
    no = Node("dominio", "example.com")
    with pytest.raises(dataclasses.FrozenInstanceError):
        no.valor = "outro.example.com"  # type: ignore[misc]
    assert sorted([OUTRO_SITE, CNPJ, SITE]) == [CNPJ, SITE, OUTRO_SITE]


@pytest.mark.parametrize(
    ("campo", "valor", "motivo"),
    [
        ("origem", None, "precisa de origem"),
        ("evidencia", None, "precisa de evidência"),
        ("de", "example.com", "de da aresta"),
        ("para", None, "para da aresta"),
        ("relacao", "inventada", "Relação desconhecida"),
        ("para", SITE, "para ele mesmo"),
        ("identidades", "alvo", "sequência de textos"),
        ("identidades", ("",), "identidade é obrigatório"),
        ("escopo", "Completo", "escopo inválido"),
    ],
)
def test_aresta_sem_origem_ou_evidencia_ou_malformada_e_recusada(
    campo: str, valor: object, motivo: str
) -> None:
    with pytest.raises(PistaInvalida, match=motivo):
        _aresta(**{campo: valor})


def test_aresta_aceita_as_quatro_relacoes_e_normaliza_identidades() -> None:
    relacoes = ("declara", "links_to", "corroborates", "conflicts")
    assert [r.value for r in Relacao] == list(relacoes)
    aresta = _aresta(relacao="links_to", identidades=["b_alvo", "a_alvo", "b_alvo"])
    assert aresta.relacao is Relacao.LINKS_TO
    assert aresta.identidades == ("a_alvo", "b_alvo")


@pytest.mark.parametrize(
    ("campo", "valor"),
    [("adaptador", "Leitor Site"), ("fonte", "  "), ("recurso", "example.com")],
)
def test_origem_exige_adaptador_fonte_e_recurso(campo: str, valor: object) -> None:
    dados: dict[str, object] = {
        "adaptador": "leitor_site",
        "fonte": "Busca web",
        "recurso": SITE,
    }
    with pytest.raises(PistaInvalida):
        Origem(**{**dados, campo: valor})  # type: ignore[arg-type]


def test_evidencia_exige_id() -> None:
    with pytest.raises(PistaInvalida, match="evidence_id é obrigatório"):
        EvidenciaRef(" ")


def test_acao_tem_a_triade_de_deduplicacao_e_valida_os_campos() -> None:
    acao = Action("ler_site", SITE, "completo", "leitor_site")
    assert acao.chave == ("ler_site", SITE, "completo")
    for dados in (
        ("Ler", SITE, "completo", "leitor_site"),
        ("ler_site", SITE, "", "leitor_site"),
        ("ler_site", "example.com", "completo", "leitor_site"),
        ("ler_site", SITE, "completo", "Leitor"),
    ):
        with pytest.raises(PistaInvalida):
            Action(*dados)  # type: ignore[arg-type]


def test_pista_e_resultado_validam_o_que_recebem() -> None:
    assert Clue(SITE, "completo").aresta is None
    with pytest.raises(PistaInvalida):
        Clue("example.com", "completo")  # type: ignore[arg-type]
    with pytest.raises(PistaInvalida):
        Clue(SITE, "Completo")
    acao = Action("ler_site", SITE, "completo", "leitor_site")
    assert Result(acao, [_aresta()]).arestas == (_aresta(),)  # type: ignore[arg-type]
    for arestas in ("texto", 3, ("nao-e-aresta",)):
        with pytest.raises(PistaInvalida):
            Result(acao, arestas)  # type: ignore[arg-type]
    with pytest.raises(PistaInvalida, match="acao do resultado"):
        Result("ler_site")  # type: ignore[arg-type]
