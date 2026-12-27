"""Forma e avaliação dos critérios do ICP (#428)."""

import pytest

from raio_x.execucao.criterios_icp import CAMPOS, Criterio, Operador, avaliar, ler


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("uf:um_de:RJ,SP", Criterio("uf", Operador.UM_DE, ("RJ", "SP"))),
        (
            "cnae_principal:comeca_com:86",
            Criterio("cnae_principal", Operador.COMECA_COM, ("86",)),
        ),
        ("perfil_social:presente", Criterio("perfil_social", Operador.PRESENTE)),
    ],
)
def test_criterio_na_forma(texto, esperado):
    assert ler(texto) == esperado


@pytest.mark.parametrize(
    "texto",
    [
        None,
        7,
        "",
        "uf",
        "uf:um_de",
        "uf:um_de:",
        "uf:um_de:RJ,,SP",
        "uf:um_de:RJ, SP",
        "cnae_principal:comeca_com:",
        "perfil_social:presente:",
        "perfil_social:presente:sim",
        "uf:igual:RJ",
        "uf::RJ",
        "UF:um_de:RJ",
        "faturamento:presente",
        "Empresa que atende clínicas",
    ],
)
def test_fora_da_forma_nao_tem_criterio(texto):
    assert ler(texto) is None


def test_lista_de_campos_e_fechada():
    assert sorted(CAMPOS) == [
        "cnae_principal",
        "email",
        "municipio_codigo",
        "perfil_social",
        "telefone",
        "tipo_negocio",
        "uf",
    ]


@pytest.mark.parametrize(
    ("texto", "observados", "esperado"),
    [
        ("uf:um_de:RJ,SP", ["SP"], True),
        ("uf:um_de:RJ,SP", ["MG"], False),
        ("uf:um_de:RJ,SP", [], None),
        ("uf:um_de:RJ,SP", ["SP", "RJ"], True),
        ("uf:um_de:RJ,SP", ["SP", "MG"], None),
        ("cnae_principal:comeca_com:86", ["8630503"], True),
        ("cnae_principal:comeca_com:86", ["4781400"], False),
        ("perfil_social:presente", ["perfil"], True),
        ("perfil_social:presente", [], None),
        ("perfil_social:um_de:a", ["b", "a"], True),
        ("perfil_social:um_de:a", ["b", "c"], False),
    ],
)
def test_avaliacao(texto, observados, esperado):
    assert avaliar(ler(texto), observados) is esperado
