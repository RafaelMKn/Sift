"""Configuração versionada que acompanha o pacote (#269)."""

import json
import tomllib
from pathlib import Path

from raio_x.frescor import CAMINHO_PADRAO, PoliticaFrescor

RAIZ = Path(__file__).resolve().parents[2]
PACOTE = RAIZ / "src" / "raio_x"


def test_configuracao_padrao_usa_so_as_hipoteses_da_adr_0009() -> None:
    politica = PoliticaFrescor.ler()
    assert politica.padrao == 7
    assert {*politica.campos.values(), *politica.fontes.values()} <= {7, 14, 30}
    for campo, dias in (("cnpj", 30), ("telefone", 14), ("horario", 7)):
        assert politica.prazo(campo, "site").dias == dias
    assert json.loads(CAMINHO_PADRAO.read_text(encoding="utf-8"))["versao"] == (
        politica.versao
    )


def test_frescor_json_entra_no_package_data() -> None:
    pyproject = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))
    padroes = pyproject["tool"]["setuptools"]["package-data"]["raio_x"]
    cobertos = {a.resolve() for padrao in padroes for a in PACOTE.glob(padrao)}
    assert CAMINHO_PADRAO.resolve() in cobertos
