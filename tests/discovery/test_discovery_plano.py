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


# Dígitos escritos como escapes: arábico-índicos (U+0661...), arábico-índicos
# estendidos (U+06F1...) e de largura total (U+FF11...), todos aceitos por `\d` sem ASCII.
_ARABICOS = (
    "\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669\u0661\u0662\u0663\u0664"
)
_ARABICOS_ESTENDIDOS = (
    "\u06f1\u06f2\u06f3\u06f4\u06f5\u06f6\u06f7\u06f8\u06f9\u06f1\u06f2\u06f3\u06f4"
)
_LARGURA_TOTAL = (
    "\uff11\uff12\uff13\uff14\uff15\uff16\uff17\uff18\uff19\uff11\uff12\uff13\uff14"
)
_SISTEMAS = {
    "arabico": _ARABICOS,
    "arabico_estendido": _ARABICOS_ESTENDIDOS,
    "largura_total": _LARGURA_TOTAL,
}
_CNPJ_ASCII = cnpj_sintetico(98)

CASOS_NAO_ASCII: list[tuple[str, dict[str, Any]]] = []
for _nome, _digitos in _SISTEMAS.items():
    CASOS_NAO_ASCII += [
        (f"cnae_{_nome}", {"cnaes": [_digitos[:7]]}),
        (f"cnae_{_nome}_misturado", {"cnaes": ["475120" + _digitos[0]]}),
        (f"cnpj_{_nome}", {"exclusoes": ["cnpj:" + _digitos + _digitos[0]]}),
        (
            f"cnpj_{_nome}_misturado",
            {"exclusoes": ["cnpj:" + _CNPJ_ASCII[:13] + _digitos[0]]},
        ),
        (f"osm_node_{_nome}", {"exclusoes": ["osm:node:" + _digitos[:3]]}),
        (f"osm_way_{_nome}", {"exclusoes": ["osm:way:" + _digitos[0]]}),
        (
            f"osm_relation_{_nome}_misturado",
            {"exclusoes": ["osm:relation:1" + _digitos[1]]},
        ),
    ]


@pytest.mark.parametrize(
    ("mudanca", "campo"),
    [(mudanca, next(iter(mudanca))) for _, mudanca in CASOS_NAO_ASCII],
    ids=[nome for nome, _ in CASOS_NAO_ASCII],
)
def test_issue_185_digito_nao_ascii_e_recusado_sem_ecoar_o_valor(
    mudanca: dict[str, Any], campo: str
) -> None:
    valor = mudanca[campo][0]
    with pytest.raises(PlanoInvalido) as erro:
        plano(**mudanca)
    mensagem = str(erro.value)
    assert f"`{campo}` tem valor fora do formato" in mensagem
    assert valor not in mensagem
    assert not any(ord(c) > 127 for c in mensagem)


def test_issue_185_recusa_tambem_pelo_de_dict_e_pelo_de_json() -> None:
    dados = plano().como_dict() | {"cnaes": [_ARABICOS[:7]]}
    with pytest.raises(PlanoInvalido, match="`cnaes`"):
        QueryPlan.de_dict(dados)
    with pytest.raises(PlanoInvalido, match="`cnaes`"):
        QueryPlan.de_json(json.dumps(dados))


def test_issue_185_plano_ascii_mantem_forma_canonica_e_hash_fixos() -> None:
    p = plano(
        cnaes=["8630504", "4751201"],
        exclusoes=["osm:relation:9223372036854775807", CNPJ_EXCLUIDO, "osm:node:7"],
        municipios=["9001"],
        tipos_negocio=["saas"],
        texto="café",
    )
    assert p.canonico() == (
        '{"cnaes":["4751201","8630504"],"escopo":"ambas",'
        '"exclusoes":["cnpj:90000098000170","osm:node:7","osm:relation:9223372036854775807"],'
        '"icp":null,"meta":50,"municipios":["9001"],"oferta":null,"orcamento":500,'
        '"texto":"caf\\u00e9","tipos_negocio":["saas"],"ufs":["RJ"],"versao_plano":1}'
    )
    assert (
        p.sha256 == "d7e990ddeb8635c0fc55d3ab69bb8bb5cb315d6ac6d808c5cd2f34e39346fba7"
    )
    simples = plano(cnaes=["4751201"], icp="icp-ref-1", oferta="oferta-ref-1")
    assert (
        simples.sha256
        == "78bd95c1b86dd81586e71594fa545d199535395470889854761a75d9a7ed1f37"
    )
