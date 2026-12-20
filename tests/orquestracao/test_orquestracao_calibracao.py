"""Calibração versionada: o arquivo JSON do repositório e a leitura validada (#196)."""

import json
from pathlib import Path
from typing import Any

import pytest

from raio_x.orquestracao import (
    CAMINHO_PADRAO,
    Calibracao,
    ConfiguracaoInvalida,
    Heuristica,
)

MARCADOR = "Marcador Recusado"


def escrever(pasta: Path, conteudo: object) -> Path:
    arquivo = pasta / "calibracao.json"
    texto = conteudo if isinstance(conteudo, str) else json.dumps(conteudo)
    arquivo.write_text(texto, encoding="utf-8")
    return arquivo


@pytest.fixture
def dados() -> dict[str, Any]:
    return json.loads(CAMINHO_PADRAO.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_o_arquivo_versionado_carrega_e_tem_versao() -> None:
    calibracao = Calibracao.ler()
    assert CAMINHO_PADRAO.name == "calibracao.json"
    assert calibracao.heuristica.versao == "h1"
    assert calibracao.capacidades.campos("ler_site") == frozenset({"cnpj"})


def test_os_numeros_da_heuristica_vem_do_arquivo_e_nao_do_codigo(
    tmp_path: Path, dados: dict[str, Any]
) -> None:
    dados["heuristica"]["versao"] = "h2"
    dados["heuristica"]["pesos"]["custo"] = 7
    dados["capacidades"] = {"ler_site": ["cnpj", "telefone"]}
    calibracao = Calibracao.ler(escrever(tmp_path, dados))
    assert calibracao.heuristica.versao == "h2"
    assert calibracao.heuristica.pesos.custo == 7
    assert calibracao.capacidades.campos("ler_site") == frozenset({"cnpj", "telefone"})
    assert Calibracao.carregar(dados) == calibracao


def test_a_heuristica_do_arquivo_e_a_mesma_de_carregar(dados: dict[str, Any]) -> None:
    assert Calibracao.ler().heuristica == Heuristica.carregar(dados["heuristica"])


@pytest.mark.parametrize(
    ("alterar", "trecho"),
    [
        (lambda d: d.pop("heuristica"), "Campos ausentes em calibracao: heuristica"),
        (lambda d: d.pop("capacidades"), "Campos ausentes em calibracao: capacidades"),
        (
            lambda d: d["heuristica"].pop("versao"),
            "Campos ausentes em heuristica: versao",
        ),
        (lambda d: d["heuristica"]["pesos"].update(custo=-1), "pesos.custo"),
        (
            lambda d: d["heuristica"].update(extra=1),
            "desconhecidos em heuristica: extra",
        ),
        (lambda d: d.update(outra=1), "desconhecidos em calibracao: outra"),
        (lambda d: d["capacidades"].update(ler_site="cnpj"), "capacidades.ler_site"),
    ],
)
def test_calibracao_invalida_nomeia_o_campo(
    tmp_path: Path, dados: dict[str, Any], alterar: Any, trecho: str
) -> None:
    alterar(dados)
    with pytest.raises(ConfiguracaoInvalida, match=trecho):
        Calibracao.ler(escrever(tmp_path, dados))


@pytest.mark.parametrize("conteudo", ["{", "", "[1, 2]", "null", '{"a": 1, "a": 2}'])
def test_arquivo_que_nao_e_um_objeto_json_unico_e_recusado(
    tmp_path: Path, conteudo: str
) -> None:
    with pytest.raises(ConfiguracaoInvalida):
        Calibracao.ler(escrever(tmp_path, conteudo))


def test_campo_repetido_no_json_e_recusado_sem_repetir_o_nome(tmp_path: Path) -> None:
    texto = '{"heuristica": {}, "heuristica": {}, "capacidades": {}}'
    with pytest.raises(ConfiguracaoInvalida, match="repete um campo") as erro:
        Calibracao.ler(escrever(tmp_path, texto))
    assert "heuristica" not in str(erro.value)


def test_arquivo_ausente_ou_ilegivel_nao_revela_o_caminho(tmp_path: Path) -> None:
    ausente = tmp_path / "nao_existe_recusado.json"
    with pytest.raises(ConfiguracaoInvalida) as erro:
        Calibracao.ler(ausente)
    assert "nao_existe_recusado" not in str(erro.value)
    binario = tmp_path / "binario.json"
    binario.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ConfiguracaoInvalida, match="Não foi possível ler"):
        Calibracao.ler(binario)


def test_valor_recusado_no_arquivo_nao_aparece_na_mensagem(
    tmp_path: Path, dados: dict[str, Any]
) -> None:
    dados["heuristica"]["pesos"]["custo"] = MARCADOR
    with pytest.raises(ConfiguracaoInvalida) as erro:
        Calibracao.ler(escrever(tmp_path, dados))
    assert "arcador" not in str(erro.value)
    assert "pesos.custo" in str(erro.value)
