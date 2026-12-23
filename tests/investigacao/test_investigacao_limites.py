"""Limites sugeridos da investigação (#350): o arquivo versionado e a recusa do que não confere."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from raio_x.erros import ExecucaoInvalida
from raio_x.execucao.investigacao_limites import CAMINHO_PADRAO, LimitesDaInvestigacao
from raio_x.execucao.investigacao_modelo import OrcamentoDaInvestigacao
from raio_x.orquestracao import ConfiguracaoInvalida
from raio_x.site.manifesto import LIMITE_DE_PAGINAS

MIB = 1024**2


def _dados() -> dict[str, Any]:
    dados = json.loads(CAMINHO_PADRAO.read_text(encoding="utf-8"))
    assert isinstance(dados, dict)
    return dados


def test_os_limites_versionados_sao_os_da_issue() -> None:
    limites = LimitesDaInvestigacao.ler()
    assert limites == LimitesDaInvestigacao(
        versao="i1",
        acoes_por_candidato=8,
        tokens_com_teto_de_saida=200_000,
        tokens_sem_teto_de_saida=0,
        paginas_por_site=5,
        bytes_por_site=10 * MIB,
    )
    assert _dados()["situacao"] == "hipotese"
    assert limites.paginas_por_site == LIMITE_DE_PAGINAS


def test_a_sugestao_multiplica_pelos_candidatos() -> None:
    limites = LimitesDaInvestigacao.ler()
    assert limites.sugestao(3, ia_com_teto_de_saida=False) == OrcamentoDaInvestigacao(
        24, 30 * MIB, 0
    )
    assert limites.sugestao(3, ia_com_teto_de_saida=True) == OrcamentoDaInvestigacao(
        24, 30 * MIB, 600_000
    )


@pytest.mark.parametrize("candidatos", [0, -1, True, 1.0, "3", None])
def test_a_sugestao_recusa_quantidade_invalida(candidatos: Any) -> None:
    with pytest.raises(ExecucaoInvalida):
        LimitesDaInvestigacao.ler().sugestao(candidatos, ia_com_teto_de_saida=False)


def _trocar(*caminho: str, valor: Any) -> Callable[[dict[str, Any]], None]:
    def aplicar(dados: dict[str, Any]) -> None:
        for chave in caminho[:-1]:
            dados = dados[chave]
        dados[caminho[-1]] = valor

    return aplicar


def _tirar(*caminho: str) -> Callable[[dict[str, Any]], None]:
    def aplicar(dados: dict[str, Any]) -> None:
        for chave in caminho[:-1]:
            dados = dados[chave]
        del dados[caminho[-1]]

    return aplicar


@pytest.mark.parametrize(
    ("campo", "mudar"),
    [
        ("versao", _trocar("versao", valor=" ")),
        ("versao", _trocar("versao", valor=7531)),
        ("versao", _tirar("versao")),
        ("situacao", _trocar("situacao", valor="medido-7531")),
        ("por_candidato", _trocar("por_candidato", valor=[7531])),
        ("por_candidato.acoes", _trocar("por_candidato", "acoes", valor=0)),
        ("por_candidato.acoes", _trocar("por_candidato", "acoes", valor="7531")),
        (
            "por_candidato.tokens_com_teto_de_saida",
            _trocar("por_candidato", "tokens_com_teto_de_saida", valor=-7531),
        ),
        (
            "por_candidato.tokens_sem_teto_de_saida",
            _trocar("por_candidato", "tokens_sem_teto_de_saida", valor=False),
        ),
        ("por_candidato", _tirar("por_candidato", "acoes")),
        ("por_site.paginas", _trocar("por_site", "paginas", valor=1.5)),
        ("por_site.bytes", _trocar("por_site", "bytes", valor=0)),
        ("por_site", _trocar("por_site", "extra", valor=7531)),
        ("limites", _trocar("extra", valor=7531)),
    ],
)
def test_arquivo_que_nao_confere_e_recusado_pelo_nome_do_campo(
    tmp_path: Path, campo: str, mudar: Callable[[dict[str, Any]], None]
) -> None:
    dados = _dados()
    mudar(dados)
    arquivo = tmp_path / "limites.json"
    arquivo.write_text(json.dumps(dados), encoding="utf-8")
    with pytest.raises(ConfiguracaoInvalida, match=campo) as erro:
        LimitesDaInvestigacao.ler(arquivo)
    assert "7531" not in str(erro.value)


@pytest.mark.parametrize(
    "texto",
    ["{", "[]", '{"versao": "a", "versao": "b"}', "[" * 100_000, "\xff"],
    ids=["cortado", "lista", "repetido", "fundo", "nao-utf8"],
)
def test_json_invalido_e_recusado(tmp_path: Path, texto: str) -> None:
    arquivo = tmp_path / "limites.json"
    arquivo.write_bytes(texto.encode("latin-1"))
    with pytest.raises(ConfiguracaoInvalida) as erro:
        LimitesDaInvestigacao.ler(arquivo)
    assert erro.value.__cause__ is None


def test_arquivo_ausente_e_recusado_sem_o_caminho(tmp_path: Path) -> None:
    with pytest.raises(ConfiguracaoInvalida) as erro:
        LimitesDaInvestigacao.ler(tmp_path / "nao-existe.json")
    assert "nao-existe" not in str(erro.value)
