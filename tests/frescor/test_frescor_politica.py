"""Política de frescor: prazo por campo e fonte, identidade e recusa da configuração (#269)."""

import hashlib
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from raio_x.frescor import (
    ConfiguracaoDeFrescorInvalida,
    FrescorRecusado,
    PoliticaFrescor,
    PrazoAplicado,
)

MARCADOR = "valor_sintetico_recusado"


def dados(**troca: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "versao": "t1",
        "campos": {"cadastro": 30, "contato": 14},
        "fontes": {"fonte_curta": 14, "fonte_longa": 30},
        "padrao": 7,
    }
    return {**base, **troca}


def carregar(tmp_path: Path, texto: str | bytes) -> PoliticaFrescor:
    caminho = tmp_path / "frescor.json"
    caminho.write_bytes(texto.encode() if isinstance(texto, str) else texto)
    return PoliticaFrescor.ler(caminho)


@pytest.mark.parametrize(
    ("campo", "fonte", "dias", "regra"),
    [
        ("cadastro", "fonte_curta", 14, "fonte"),
        ("contato", "fonte_longa", 14, "campo"),
        ("contato", "fonte_curta", 14, "campo"),  # empate
        ("cadastro", "fonte_sem_regra", 30, "campo"),
        ("outro", "fonte_longa", 7, "padrao"),
        ("outro", "fonte_sem_regra", 7, "padrao"),
    ],
)
def test_menor_prazo_entre_campo_e_fonte_decide(
    campo: str, fonte: str, dias: int, regra: str
) -> None:
    politica = PoliticaFrescor.carregar(dados())
    assert politica.prazo(campo, fonte) == PrazoAplicado(dias, regra, "t1")


def test_campo_sem_regra_usa_padrao_mesmo_com_fonte_no_mesmo_prazo() -> None:
    politica = PoliticaFrescor.carregar(dados(fontes={"fonte_minima": 7}))
    assert politica.prazo("outro", "fonte_minima").regra == "padrao"
    assert politica.prazo("cadastro", "fonte_minima").regra == "fonte"


@pytest.mark.parametrize(
    "nome",
    [
        "Telefone",
        "telefone ",
        " telefone",
        "telefone\n",
        "telefône",
        "tele-fone",
        "tele.fone",
        "1telefone",
        "_telefone",
        "tel١",
        "",
        None,
        1,
    ],
)
@pytest.mark.parametrize("alvo", ["campo", "fonte"])
def test_nome_fora_do_formato_canonico_e_recusado_sem_eco(nome: Any, alvo: str) -> None:
    politica = PoliticaFrescor.carregar(dados())
    pedido = {"campo": "cadastro", "fonte": "fonte_curta", alvo: nome}
    with pytest.raises(FrescorRecusado) as erro:
        politica.prazo(**pedido)
    assert erro.value.codigo == f"{alvo}_fora_do_formato"
    if isinstance(nome, str) and nome.strip():
        assert nome.strip() not in str(erro.value)


def test_hash_nao_depende_da_ordem_das_chaves(tmp_path: Path) -> None:
    original = dados()
    invertido = {
        chave: dict(reversed(valor.items())) if isinstance(valor, dict) else valor
        for chave, valor in reversed(original.items())
    }
    assert (
        carregar(tmp_path, json.dumps(original)).hash
        == carregar(tmp_path, json.dumps(invertido, indent=4)).hash
    )


def test_hash_e_sha256_do_conteudo_canonico() -> None:
    canonico = (
        '{"campos":{"cadastro":30,"contato":14},'
        '"fontes":{"fonte_curta":14,"fonte_longa":30},"padrao":7,"versao":"t1"}'
    )
    assert (
        PoliticaFrescor.carregar(dados()).hash
        == hashlib.sha256(canonico.encode()).hexdigest()
    )


@pytest.mark.parametrize(
    "troca",
    [
        {"versao": "t2"},
        {"padrao": 6},
        {"campos": {"cadastro": 29, "contato": 14}},
        {"campos": {"cadastro": 30, "contato": 13}},
        {"campos": {"cadastro": 30}},
        {"campos": {"cadastro": 30, "contato": 14, "novo": 7}},
        {"fontes": {"fonte_curta": 13, "fonte_longa": 30}},
        {"fontes": {"fonte_curta": 14, "fonte_longa": 29}},
        {"fontes": {}},
    ],
)
def test_hash_muda_com_qualquer_prazo_ou_versao(troca: dict[str, Any]) -> None:
    assert (
        PoliticaFrescor.carregar(dados(**troca)).hash
        != PoliticaFrescor.carregar(dados()).hash
    )


def test_fontes_e_opcional_e_ausente_equivale_a_vazio() -> None:
    sem = dados()
    del sem["fontes"]
    politica = PoliticaFrescor.carregar(sem)
    assert politica.prazo("cadastro", "fonte_curta").dias == 30
    assert politica.hash == PoliticaFrescor.carregar(dados(fontes={})).hash


def test_politica_nao_muda_quando_o_dicionario_de_origem_muda() -> None:
    origem = dados()
    politica = PoliticaFrescor.carregar(origem)
    antes = politica.hash
    origem["campos"]["cadastro"] = 8
    assert politica.prazo("cadastro", "outra").dias == 30
    assert politica.hash == antes
    with pytest.raises(TypeError):
        politica.campos["cadastro"] = 8  # type: ignore[index]


def sem(chave: str) -> dict[str, Any]:
    return {nome: valor for nome, valor in dados().items() if nome != chave}


INVALIDAS = [
    *[(sem(nome), nome) for nome in ("versao", "campos", "padrao")],
    (dados(**{MARCADOR: 1}), "desconhecido"),
    *[
        (dados(padrao=valor), "padrao")
        for valor in (0, -1, 7.5, 7.0, True, False, MARCADOR, None, [7])
    ],
    *[
        (dados(campos={"cadastro": valor}), "campos.cadastro")
        for valor in (0, -1, 30.5, 30.0, True, MARCADOR, None, timedelta.max.days + 1)
    ],
    *[
        (dados(fontes={"fonte_curta": valor}), "fontes.fonte_curta")
        for valor in (0, -1, 14.5, True, MARCADOR, None, timedelta.max.days + 1)
    ],
    *[
        (dados(versao=valor), "versao")
        for valor in ("", "  ", " t1", 1, True, None, [MARCADOR])
    ],
    *[(dados(campos=valor), "campos") for valor in ({}, [], MARCADOR, None, 30)],
    *[(dados(fontes=valor), "fontes") for valor in ([], MARCADOR, None, 14)],
    (dados(campos={"Telefone": 14}), "campos"),
    (dados(campos={"telefone ": 14}), "campos"),
    (dados(fontes={"Fonte": 14}), "fontes"),
    (dados(padrao=15), "padrao"),
    (dados(padrao=31, fontes={}), "padrao"),
    (dados(fontes={"fonte_curta": 6}), "padrao"),
]


@pytest.mark.parametrize(("conteudo", "rotulo"), INVALIDAS)
def test_configuracao_invalida_e_recusada_por_campo_sem_eco(
    tmp_path: Path, conteudo: dict[str, Any], rotulo: str
) -> None:
    with pytest.raises(ConfiguracaoDeFrescorInvalida) as erro:
        carregar(tmp_path, json.dumps(conteudo))
    mensagem = str(erro.value)
    assert rotulo in mensagem
    assert MARCADOR not in mensagem
    assert "Telefone" not in mensagem and "Fonte " not in mensagem


@pytest.mark.parametrize(
    "texto",
    [
        '{"versao": "t1", "versao": "t2", "campos": {"a": 7}, "padrao": 7}',
        '{"versao": "t1", "campos": {"a": 7, "a": 8}, "padrao": 7}',
        '{"versao": "t1", "campos": {"a": 7}, "padrao": 7, "padrao": 7}',
        '{"versao": "t1", "campos": {"a": 7}, "fontes": {"b": 8, "b": 8}, "padrao": 7}',
        '{"versao": "t1", "campos": {"a": 7}, "padrao": ',
        "",
        "[" * 100_000,
        '{"padrao": ' + "9" * 10_000 + "}",
        b"\xff\xfe",
    ],
)
def test_json_repetido_truncado_ou_ilegivel_e_recusado(
    tmp_path: Path, texto: str | bytes
) -> None:
    with pytest.raises(ConfiguracaoDeFrescorInvalida):
        carregar(tmp_path, texto)


@pytest.mark.parametrize("texto", ["[]", "7", "null", '"texto"'])
def test_documento_que_nao_e_objeto_e_recusado(tmp_path: Path, texto: str) -> None:
    with pytest.raises(ConfiguracaoDeFrescorInvalida, match="frescor"):
        carregar(tmp_path, texto)


def test_arquivo_ausente_e_recusado_sem_o_caminho(tmp_path: Path) -> None:
    with pytest.raises(ConfiguracaoDeFrescorInvalida) as erro:
        PoliticaFrescor.ler(tmp_path / MARCADOR)
    assert MARCADOR not in str(erro.value)


def test_construcao_direta_passa_pela_mesma_validacao() -> None:
    with pytest.raises(ConfiguracaoDeFrescorInvalida, match="padrao"):
        PoliticaFrescor("t1", {"a": 7}, {}, 8)


def test_maior_prazo_admitido_carrega() -> None:
    politica = PoliticaFrescor.carregar(dados(campos={"a": timedelta.max.days}))
    assert politica.prazo("a", "b").dias == timedelta.max.days
