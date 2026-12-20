"""Objetivo, Capacidades e GapAnalyzer: três classes de campo, na ordem das classes (#196)."""

import pytest

from raio_x.orquestracao import (
    Capacidades,
    ClasseDeCampo,
    ConfiguracaoInvalida,
    GapAnalyzer,
    Lacuna,
    Objetivo,
    OrquestracaoInvalida,
)

MAPA = Capacidades.carregar(
    {"ler_site": ["cnpj", "telefone"], "consultar_cnpj": ["cnpj", "porte"]}
)


def objetivo() -> Objetivo:
    return Objetivo(
        gates=frozenset({"gate_b", "gate_a"}),
        comerciais=frozenset({"telefone", "cnpj"}),
        opcionais=frozenset({"porte"}),
    )


def test_lacunas_saem_na_ordem_das_classes_e_depois_por_nome() -> None:
    lacunas = GapAnalyzer(MAPA).analisar(objetivo(), ())
    assert [(lac.campo, lac.classe) for lac in lacunas] == [
        ("gate_a", ClasseDeCampo.GATE_IMPEDITIVO),
        ("gate_b", ClasseDeCampo.GATE_IMPEDITIVO),
        ("cnpj", ClasseDeCampo.COMERCIAL),
        ("telefone", ClasseDeCampo.COMERCIAL),
        ("porte", ClasseDeCampo.OPCIONAL),
    ]


def test_o_que_ja_se_sabe_sai_das_lacunas_de_qualquer_classe() -> None:
    lacunas = GapAnalyzer(MAPA).analisar(
        objetivo(), {"gate_a", "cnpj", "porte", "outro"}
    )
    assert [lac.campo for lac in lacunas] == ["gate_b", "telefone"]
    assert (
        GapAnalyzer(MAPA).analisar(
            objetivo(), objetivo().gates | {"telefone", "cnpj", "porte"}
        )
        == ()
    )


def test_a_lacuna_traz_as_capacidades_que_podem_preenche_la() -> None:
    por_campo = {
        lac.campo: lac.capacidades for lac in GapAnalyzer(MAPA).analisar(objetivo(), ())
    }
    assert por_campo["cnpj"] == ("consultar_cnpj", "ler_site")
    assert por_campo["telefone"] == ("ler_site",)
    assert por_campo["gate_a"] == ()  # nenhuma capacidade conhecida: a lacuna continua
    assert Lacuna("x", ClasseDeCampo.OPCIONAL).capacidades == ()


def test_capacidades_consulta() -> None:
    assert MAPA.campos("ler_site") == frozenset({"cnpj", "telefone"})
    assert MAPA.campos("desconhecida") == frozenset()
    assert MAPA.capacidades_de("porte") == ("consultar_cnpj",)
    assert Capacidades().campos("ler_site") == frozenset()


def test_a_mesma_entrada_da_a_mesma_saida() -> None:
    primeira = GapAnalyzer(MAPA).analisar(objetivo(), ["cnpj"])
    segunda = GapAnalyzer(MAPA).analisar(objetivo(), ("cnpj",))
    assert primeira == segunda
    assert GapAnalyzer(MAPA).capacidades is MAPA


@pytest.mark.parametrize(
    "argumentos",
    [
        {"gates": frozenset(), "comerciais": frozenset()},
        {"gates": frozenset({"x"}), "comerciais": frozenset({"x"})},
        {"gates": frozenset({"x"}), "comerciais": frozenset(), "opcionais": {"x"}},
        {"gates": frozenset({"Maiuscula"}), "comerciais": frozenset()},
        {"gates": frozenset({"com espaço"}), "comerciais": frozenset()},
        {"gates": frozenset({""}), "comerciais": frozenset()},
        {"gates": frozenset({1}), "comerciais": frozenset()},
        {"gates": "texto", "comerciais": frozenset({"a"})},
        {"gates": None, "comerciais": frozenset({"a"})},
    ],
)
def test_objetivo_invalido_e_recusado(argumentos: dict[str, object]) -> None:
    with pytest.raises(OrquestracaoInvalida):
        Objetivo(**argumentos)  # type: ignore[arg-type]


def test_so_gate_ou_so_comercial_ja_basta_e_opcional_nao_conta_como_exigido() -> None:
    assert Objetivo(gates=frozenset({"g"}), comerciais=frozenset()).exigidos == {"g"}
    obj = Objetivo(gates=frozenset(), comerciais=frozenset({"c"}), opcionais=["o"])  # type: ignore[arg-type]
    assert obj.exigidos == {"c"}
    assert obj.opcionais == {"o"}


@pytest.mark.parametrize(
    ("dados", "trecho"),
    [
        ([], "capacidades deve ser um objeto"),
        ({"ler_site": "cnpj"}, "capacidades.ler_site deve ser uma lista"),
        ({"ler_site": None}, "capacidades.ler_site deve ser uma lista"),
        ({"ler_site": ["cnpj", "cnpj"]}, "capacidades.ler_site deve listar"),
        ({"ler_site": ["Campo Ruim"]}, "capacidades.ler_site deve listar"),
        ({"ler_site": [1]}, "capacidades.ler_site deve listar"),
        ({"Ler Site": ["cnpj"]}, "nome de capacidade inválido"),
        ({1: ["cnpj"]}, "capacidades deve ser um objeto"),
    ],
)
def test_capacidades_invalidas_apontam_o_campo(dados: object, trecho: str) -> None:
    with pytest.raises(ConfiguracaoInvalida, match=trecho):
        Capacidades.carregar(dados)  # type: ignore[arg-type]


def test_capacidades_recusa_pares_repetidos_ou_invalidos_na_criacao() -> None:
    with pytest.raises(ConfiguracaoInvalida):
        Capacidades((("a", frozenset({"x"})), ("a", frozenset({"y"}))))
    with pytest.raises(ConfiguracaoInvalida):
        Capacidades((("Ruim", frozenset({"x"})),))
    with pytest.raises(ConfiguracaoInvalida):
        Capacidades((("a", frozenset({"Ruim"})),))


def test_a_mensagem_de_capacidade_invalida_nao_repete_o_valor() -> None:
    with pytest.raises(ConfiguracaoInvalida) as erro:
        Capacidades.carregar({"ler_site": ["marcador_recusado", "Marcador Recusado"]})
    assert "arcador" not in str(erro.value)
    with pytest.raises(ConfiguracaoInvalida) as erro:
        Capacidades.carregar({"Marcador Recusado": ["cnpj"]})
    assert "arcador" not in str(erro.value)
