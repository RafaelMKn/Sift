"""QueryPlan: normalização, serialização canônica, hash e recusas (#153)."""

import dataclasses
import json
from typing import Any

import pytest
from catalogo_sintetico import cnpj_sintetico
from discovery_sintetico import plano

from raio_x.discovery import PlanoInvalido, QueryPlan

SENTINELA = "valor-sentinela-nao-pode-aparecer"
CNPJ_EXCLUIDO = f"cnpj:{cnpj_sintetico(98)}"


def test_issue_153_mesmo_plano_mesmo_hash_com_entradas_equivalentes() -> None:
    a = QueryPlan(
        meta=10,
        orcamento=100,
        texto="  clínicas   no  bairro ",
        ufs=["RJ", "RJ"],
        cnaes=("8630504", "4751201"),
        tipos_negocio=["clinica", "ecommerce"],
        exclusoes=["osm:node:7", CNPJ_EXCLUIDO],
    )
    b = QueryPlan(
        meta=10,
        orcamento=100,
        texto="clínicas no bairro",
        ufs=("RJ",),
        cnaes=("4751201", "8630504"),
        tipos_negocio=("ecommerce", "clinica"),
        exclusoes=(CNPJ_EXCLUIDO, "osm:node:7"),
    )
    assert a == b
    assert a.canonico() == b.canonico()
    assert a.sha256 == b.sha256
    assert hash(a) == hash(b)


def test_issue_153_forma_canonica_e_hash_sao_estaveis() -> None:
    p = plano(cnaes=["4751201"], icp="icp-ref-1", oferta="oferta-ref-1")
    assert p.canonico() == (
        '{"cnaes":["4751201"],"escopo":"ambas","exclusoes":[],"icp":"icp-ref-1",'
        '"meta":50,"municipios":[],"oferta":"oferta-ref-1","orcamento":500,'
        '"texto":"","tipos_negocio":[],"ufs":["RJ"],"versao_plano":1}'
    )
    assert len(p.sha256) == 64
    assert (
        p.sha256
        == plano(cnaes=["4751201"], icp="icp-ref-1", oferta="oferta-ref-1").sha256
    )


@pytest.mark.parametrize(
    "mudanca",
    [
        {"meta": 51},
        {"orcamento": 501},
        {"texto": "x"},
        {"ufs": ["RJ", "SP"]},
        {"municipios": ["9001"]},
        {"cnaes": ["4751201"]},
        {"tipos_negocio": ["saas"]},
        {"icp": "a"},
        {"oferta": "a"},
        {"escopo": "novas"},
        {"exclusoes": ["osm:way:1"]},
    ],
)
def test_issue_153_cada_campo_muda_o_hash(mudanca: dict[str, Any]) -> None:
    assert plano(**mudanca).sha256 != plano().sha256


def test_issue_153_plano_e_congelado_e_editar_valida_de_novo() -> None:
    p = plano()
    with pytest.raises(dataclasses.FrozenInstanceError):
        p.meta = 1  # type: ignore[misc]
    editado = dataclasses.replace(p, meta=20, escopo="novas")
    assert (editado.meta, editado.escopo, p.meta) == (20, "novas", 50)
    with pytest.raises(PlanoInvalido, match="escopo"):
        dataclasses.replace(p, escopo="todas")


def test_issue_153_ida_e_volta_pelo_json_e_pelo_dict() -> None:
    p = plano(texto="café", municipios=["9002"], icp="i", oferta="o")
    assert QueryPlan.de_json(p.canonico()) == p
    assert QueryPlan.de_dict(p.como_dict()) == p
    assert QueryPlan.de_json(p.canonico()).sha256 == p.sha256


RECUSAS: list[tuple[dict[str, Any], str]] = [
    ({"meta": 0}, "meta"),
    ({"meta": -1}, "meta"),
    ({"meta": True}, "meta"),
    ({"meta": 1.0}, "meta"),
    ({"meta": "10"}, "meta"),
    ({"meta": 10_001}, "meta"),
    ({"orcamento": 10, "meta": 11}, "orcamento"),
    ({"orcamento": 1_000_001}, "orcamento"),
    ({"orcamento": None}, "orcamento"),
    ({"escopo": "todas"}, "escopo"),
    ({"escopo": None}, "escopo"),
    ({"escopo": ["novas"]}, "escopo"),
    ({"ufs": ["rj"]}, "ufs"),
    ({"ufs": ["RJX"]}, "ufs"),
    ({"ufs": "RJ"}, "ufs"),
    ({"ufs": [1]}, "ufs"),
    ({"ufs": None}, "ufs"),
    ({"cnaes": ["475120"]}, "cnaes"),
    ({"cnaes": ["475120a"]}, "cnaes"),
    ({"tipos_negocio": ["varejo"]}, "tipos_negocio"),
    ({"municipios": [""]}, "municipios"),
    ({"municipios": ["9 001"]}, "municipios"),
    ({"ufs": [f"A{c}" for c in "ABCDEFGHIJKLMNOPQRSTU"]}, "ufs"),
    ({"texto": 5}, "texto"),
    ({"texto": "a" * 201}, "texto"),
    ({"texto": "a\x00b"}, "texto"),
    ({"texto": "a\x07b"}, "texto"),
    ({"icp": ""}, "icp"),
    ({"icp": "   "}, "icp"),
    ({"icp": 3}, "icp"),
    ({"oferta": "x" * 201}, "oferta"),
    ({"exclusoes": ["cnpj:123"]}, "exclusoes"),
    ({"exclusoes": ["osm:node:0"]}, "exclusoes"),
    ({"exclusoes": ["Empresa X"]}, "exclusoes"),
    ({"exclusoes": [f"osm:node:{i}" for i in range(1, 1_002)]}, "exclusoes"),
]


@pytest.mark.parametrize(("mudanca", "campo"), RECUSAS)
def test_issue_153_plano_malformado_e_recusado_com_o_campo(
    mudanca: dict[str, Any], campo: str
) -> None:
    with pytest.raises(PlanoInvalido) as erro:
        plano(**mudanca)
    assert f"`{campo}`" in str(erro.value)


def test_issue_153_plano_vazio_e_recusado() -> None:
    with pytest.raises(PlanoInvalido, match="plano vazio"):
        QueryPlan(meta=1, orcamento=1)
    with pytest.raises(PlanoInvalido, match="plano vazio"):
        QueryPlan(meta=1, orcamento=1, texto="   ")
    assert QueryPlan(meta=1, orcamento=1, texto="só texto").texto == "só texto"


def test_issue_153_combinacoes_demais_sao_recusadas() -> None:
    ufs = [f"A{c}" for c in "ABCDEFGHI"]
    cnaes = ["4751201", "6204000", "8630504", "6202300", "5510801"]
    assert plano(ufs=ufs[:4], cnaes=cnaes[:4]).combinacoes == 16
    with pytest.raises(PlanoInvalido, match="combinações"):
        plano(ufs=ufs, cnaes=cnaes[:4], tipos_negocio=["saas", "outro"])


def test_issue_153_mensagem_nao_repete_o_valor_recusado() -> None:
    for mudanca in (
        {"texto": SENTINELA + "\x00"},
        {"ufs": [SENTINELA]},
        {"escopo": SENTINELA},
        {"icp": SENTINELA * 10},
        {"exclusoes": [SENTINELA]},
    ):
        with pytest.raises(PlanoInvalido) as erro:
            plano(**mudanca)
        assert SENTINELA not in str(erro.value)


def test_issue_153_obrigatorios_meta_e_orcamento() -> None:
    with pytest.raises(TypeError):
        QueryPlan(ufs=["RJ"])  # type: ignore[call-arg]
    dados = plano().como_dict()
    for campo in ("meta", "orcamento"):
        sem = {k: v for k, v in dados.items() if k != campo}
        with pytest.raises(PlanoInvalido, match=campo):
            QueryPlan.de_dict(sem)


@pytest.mark.parametrize(
    "entrada",
    [
        None,
        [],
        "texto",
        {},
        {"versao_plano": 2, "meta": 1, "orcamento": 1, "texto": "x"},
        {"versao_plano": True, "meta": 1, "orcamento": 1, "texto": "x"},
        {"meta": 1, "orcamento": 1, "texto": "x"},
        {"versao_plano": 1, "meta": 1, "orcamento": 1, "texto": "x", "extra": 1},
    ],
)
def test_issue_153_de_dict_recusa_formato_errado(entrada: object) -> None:
    with pytest.raises(PlanoInvalido):
        QueryPlan.de_dict(entrada)


@pytest.mark.parametrize(
    "texto",
    [
        None,
        "",
        "{",
        "[1]",
        '{"versao_plano":1,"meta":1,"meta":2,"orcamento":2,"texto":"x"}',
        '{"versao_plano":1,"meta":NaN,"orcamento":2,"texto":"x"}',
        '{"versao_plano":1,"meta":1,"orcamento":Infinity,"texto":"x"}',
        "[" * 100_000,
    ],
)
def test_issue_153_de_json_recusa_json_ruim(texto: object) -> None:
    with pytest.raises(PlanoInvalido):
        QueryPlan.de_json(texto)


def test_issue_153_plano_serializado_nao_traz_tipos_fora_do_json() -> None:
    dados = json.loads(plano(exclusoes=["osm:relation:9"]).canonico())
    assert dados["exclusoes"] == ["osm:relation:9"]
    assert dados["icp"] is None
