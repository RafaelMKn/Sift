"""Parâmetros versionados do cliente ideal (#542): leitura fechada, sem repetir o conteúdo."""

import json
import tomllib
from dataclasses import asdict
from pathlib import Path

import pytest

from raio_x.icp_historico import (
    CAMINHO_DOS_PARAMETROS,
    ErroHistorico,
    ler_parametros,
)

RAIZ = Path(__file__).parents[2]
PACOTE = RAIZ / "src" / "raio_x"
MARCA = "segredo-do-arquivo"
NOMES = (
    "minimo_amostra",
    "topo",
    "limite_de_tokens",
    "tentativas",
    "prazo_s",
    "maximo_de_linhas",
)


def base(**trocas):
    dados = {
        "versao": "t1",
        "hipotese": True,
        "fonte": MARCA,
        "parametros": dict.fromkeys(NOMES, 1),
    }
    return dados | trocas


def com_parametro(nome, valor):
    dados = base()
    dados["parametros"][nome] = valor
    return dados


def sem(chave, dentro=None):
    dados = base()
    del (dados[dentro] if dentro else dados)[chave]
    return dados


RECUSADOS = {
    "json_invalido": f'{{"{MARCA}":',
    "vazio": "",
    "nao_utf8": b"\xff\xfe",
    "aninhado_demais": "[" * 100_000,
    "raiz_lista": [MARCA],
    "chave_a_mais": base(**{MARCA: 1}),
    "chave_a_menos": sem("fonte"),
    "chave_repetida": json.dumps(base())[:-1] + ', "versao": "t2"}',
    "parametro_a_mais": com_parametro(MARCA, 1),
    "parametro_a_menos": sem("topo", "parametros"),
    "parametro_repetido": json.dumps(base()).replace(
        '"topo": 1', '"topo": 1, "topo": 2'
    ),
    "parametros_lista": base(parametros=[MARCA]),
    "versao_vazia": base(versao=" "),
    "versao_numero": base(versao=1),
    "fonte_nula": base(fonte=None),
    "hipotese_texto": base(hipotese="false"),
    **{
        f"{nome}_{rotulo}": com_parametro(nome, valor)
        for nome in NOMES
        for rotulo, valor in (("zero", 0), ("texto", MARCA), ("booleano", True))
    },
    "negativo": com_parametro("topo", -1),
    "decimal": com_parametro("prazo_s", 1.5),
    "nulo": com_parametro("tentativas", None),
}


def gravar(pasta: Path, conteudo: object) -> Path:
    caminho = pasta / "parametros.json"
    if isinstance(conteudo, bytes):
        caminho.write_bytes(conteudo)
    else:
        texto = conteudo if isinstance(conteudo, str) else json.dumps(conteudo)
        caminho.write_text(texto, encoding="utf-8")
    return caminho


def recusar(caminho: Path) -> None:
    with pytest.raises(ErroHistorico) as erro:
        ler_parametros(caminho)
    assert erro.value.codigo == str(erro.value) == "configuracao_invalida"
    assert erro.value.__cause__ is None
    assert erro.value.__context__ is None or erro.value.__suppress_context__


@pytest.mark.parametrize("nome", RECUSADOS)
def test_configuracao_fora_do_formato_e_recusada_sem_conteudo(nome, tmp_path):
    recusar(gravar(tmp_path, RECUSADOS[nome]))


def test_arquivo_ausente_e_recusado(tmp_path):
    recusar(tmp_path / f"{MARCA}.json")


def test_menor_valor_aceito_e_um(tmp_path):
    lido = ler_parametros(gravar(tmp_path, base()))
    assert asdict(lido.parametros) == dict.fromkeys(NOMES, 1)
    assert (lido.versao, lido.hipotese, lido.fonte) == ("t1", True, MARCA)


def test_arquivo_versionado_traz_os_valores_de_partida():
    lido = ler_parametros()
    assert (lido.versao, lido.hipotese) == ("h1", True)
    assert asdict(lido.parametros) == {
        "minimo_amostra": 10,
        "topo": 20,
        "limite_de_tokens": 75000,
        "tentativas": 2,
        "prazo_s": 120,
        "maximo_de_linhas": 2000,
    }


def test_parametros_json_entra_no_package_data():
    pyproject = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))
    padroes = pyproject["tool"]["setuptools"]["package-data"]["raio_x"]
    assert CAMINHO_DOS_PARAMETROS in {a for p in padroes for a in PACOTE.glob(p)}
