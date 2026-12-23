"""Rubrica em dados: carga, recusas e distribuição no pacote (#252)."""

import json
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from raio_x.rubricas import (
    GRUPOS,
    RubricaInvalida,
    TipoDeNegocio,
    carregar_rubrica,
    rubrica_padrao,
)

RAIZ = Path(__file__).resolve().parents[2]
ARQUIVO = RAIZ / "src" / "raio_x" / "rubricas" / "rubricas.json"


def _dados() -> dict[str, Any]:
    dados: dict[str, Any] = json.loads(ARQUIVO.read_text(encoding="utf-8"))
    return dados


def _eixo(d: dict[str, Any], grupo: int = 0, eixo: int = 0) -> dict[str, Any]:
    alvo: dict[str, Any] = d["grupos"][grupo]["eixos"][eixo]
    return alvo


Mutacao = Callable[[dict[str, Any]], object]

INVALIDAS: dict[str, tuple[Mutacao, str]] = {
    "versao_ausente": (lambda d: d.pop("versao"), "ausentes em rubrica: versao"),
    "versao_vazia": (lambda d: d.update(versao=""), "versao ausente"),
    "versao_numero": (lambda d: d.update(versao=1), "versao ausente"),
    "campo_extra_na_raiz": (lambda d: d.update(segredo=1), "campo extra em rubrica"),
    "grupos_nao_lista": (lambda d: d.update(grupos={}), "grupos deve ser uma lista"),
    "sem_grupos": (lambda d: d.update(grupos=[]), "exige os 5"),
    "grupo_ausente": (lambda d: d["grupos"].pop(), "exige os 5"),
    "grupo_nao_objeto": (lambda d: d["grupos"].append("segredo"), "deve ser um objeto"),
    "grupo_desconhecido": (
        lambda d: d["grupos"][0].update(nome="segredo"),
        "grupo desconhecido",
    ),
    "grupo_nome_lista": (
        lambda d: d["grupos"][0].update(nome=[]),
        "nome deve ser um texto",
    ),
    "grupo_repetido": (
        lambda d: d["grupos"].append(d["grupos"][0]),
        "grupo repetido",
    ),
    "grupo_sem_eixo": (
        lambda d: d["grupos"][0].update(eixos=[]),
        "ao menos um eixo",
    ),
    "eixo_campo_ausente": (lambda d: _eixo(d).pop("campos"), "ausentes"),
    "eixo_campo_extra": (lambda d: _eixo(d).update(segredo=1), "campo extra"),
    "eixo_repetido": (
        lambda d: _eixo(d, 1).update(nome=_eixo(d)["nome"]),
        "eixo repetido",
    ),
    "eixo_nome_invalido": (lambda d: _eixo(d).update(nome="Segredo!"), "formato"),
    "campos_vazios": (lambda d: _eixo(d).update(campos=[]), "ao menos um item"),
    "campos_texto": (lambda d: _eixo(d).update(campos="cnpj"), "deve ser uma lista"),
    "campo_invalido": (lambda d: _eixo(d).update(campos=[1]), "desconhecido"),
    "campo_repetido": (
        lambda d: _eixo(d).update(campos=["cnpj", "cnpj"]),
        "item repetido",
    ),
    "tipo_desconhecido": (
        lambda d: _eixo(d).update(tipos_negocio=["segredo"]),
        "desconhecido",
    ),
    "tipo_objeto": (
        lambda d: _eixo(d).update(tipos_negocio=[{}]),
        "desconhecido",
    ),
    "tipos_vazios": (
        lambda d: _eixo(d).update(tipos_negocio=[]),
        "ao menos um item",
    ),
    "tipo_repetido": (
        lambda d: _eixo(d).update(tipos_negocio=["saas", "saas"]),
        "item repetido",
    ),
    "porte_divide_campo": (
        lambda d: _eixo(d, 3, 1).update(campos=["porte_rfb"]),
        "não dividem campos",
    ),
}


@pytest.mark.parametrize("caso", sorted(INVALIDAS))
def test_rubrica_invalida_e_recusada_com_motivo(caso: str) -> None:
    mutacao, motivo = INVALIDAS[caso]
    dados = _dados()
    mutacao(dados)
    with pytest.raises(RubricaInvalida, match=motivo) as recusa:
        carregar_rubrica(json.dumps(dados))
    assert "segredo" not in str(recusa.value).lower()


@pytest.mark.parametrize(
    ("texto", "motivo"),
    [
        ("", "JSON válido"),
        ('{"versao": "segredo"', "JSON válido"),
        ("[" * 100_000, "JSON válido"),
        ("[]", "deve ser um objeto"),
        ('{"versao": "1", "versao": "2", "grupos": []}', "chave repetida"),
        (None, "texto JSON"),
    ],
)
def test_texto_invalido_e_recusado(texto: Any, motivo: str) -> None:
    with pytest.raises(RubricaInvalida, match=motivo) as recusa:
        carregar_rubrica(texto)
    assert "segredo" not in str(recusa.value)
    assert recusa.value.__suppress_context__ or recusa.value.__context__ is None


def test_rubrica_padrao_tem_os_cinco_grupos_e_todos_os_tipos() -> None:
    rubrica = rubrica_padrao()
    assert tuple(g.nome for g in rubrica.grupos) == GRUPOS
    for tipo in TipoDeNegocio:
        assert any(tipo in e.tipos_negocio for g in rubrica.grupos for e in g.eixos)


def test_rubrica_padrao_nao_tem_campo_de_faturamento_equipe_ou_sla() -> None:
    campos = [c for g in rubrica_padrao().grupos for e in g.eixos for c in e.campos]
    for campo in campos:
        assert not {"faturamento", "equipe", "sla"} & set(campo.split("_"))


def test_tipos_de_negocio_sao_os_da_analise() -> None:
    from typing import get_args

    from raio_x.analise import AnaliseLLM

    anotacao = AnaliseLLM.model_fields["tipo_negocio"].annotation
    assert set(get_args(anotacao)) == {t.value for t in TipoDeNegocio}


def test_json_entra_no_package_data() -> None:
    pyproject = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))
    padroes = pyproject["tool"]["setuptools"]["package-data"]["raio_x"]
    pacote = RAIZ / "src" / "raio_x"
    assert ARQUIVO in {a for p in padroes for a in pacote.glob(p)}
