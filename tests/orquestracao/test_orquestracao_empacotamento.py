"""A calibração padrão entra no pacote instalado: o JSON precisa estar no package-data (#196)."""

import tomllib
from pathlib import Path

from raio_x.orquestracao.calibracao import CAMINHO_PADRAO, Calibracao

RAIZ = Path(__file__).resolve().parents[2]
PACOTE = RAIZ / "src" / "raio_x"


def padroes_de_dados_do_pacote() -> list[str]:
    pyproject = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))
    dados = pyproject["tool"]["setuptools"]["package-data"]
    padroes = dados["raio_x"]
    assert isinstance(padroes, list)
    return [str(padrao) for padrao in padroes]


def arquivos_cobertos(padroes: list[str]) -> set[Path]:
    # O setuptools expande cada padrão com glob a partir da pasta do pacote.
    return {arquivo for padrao in padroes for arquivo in PACOTE.glob(padrao)}


def test_issue_196_calibracao_json_entra_no_package_data() -> None:
    alvo = CAMINHO_PADRAO.resolve()
    assert alvo.parent == (PACOTE / "orquestracao").resolve()
    assert alvo in {
        a.resolve() for a in arquivos_cobertos(padroes_de_dados_do_pacote())
    }


def test_o_padrao_do_package_data_so_alcanca_json_da_orquestracao() -> None:
    cobertos = arquivos_cobertos(["orquestracao/*.json"])
    assert {a.name for a in cobertos} == {"calibracao.json"}


def test_a_calibracao_padrao_continua_legivel_no_caminho_declarado() -> None:
    assert Calibracao.ler().heuristica.versao
