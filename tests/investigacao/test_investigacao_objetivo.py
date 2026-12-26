"""O extrator do objetivo (#350): quando o site informado confirma o CNPJ do candidato."""

from collections.abc import Iterable
from typing import Any

import pytest
from orquestracao_sinteticas import PoliticaSintetica
from site_conector import CNPJ, CNPJ_OUTRO, formatado

from raio_x.empresas import IdentidadeInvalida
from raio_x.erros import ExecucaoInvalida
from raio_x.execucao.investigacao_objetivo import OBJETIVO, CnpjConfirmadoNoSite
from raio_x.pistas import (
    Action,
    Edge,
    EvidenciaRef,
    Manifesto,
    Node,
    Origem,
    Relacao,
    Result,
)
from raio_x.pistas.roteador import Roteador, Roteamento

INFORMADO = Node("dominio", "example.com")
SEGUNDO = Node("dominio", "example.org")
ALHEIO = Node("dominio", "example.net")
FONTE = "Sites das empresas (HTTPX + lxml, Extruct)"
CAMPO = frozenset({"cnpj"})
DIGITO_ERRADO = CNPJ_OUTRO[:-1] + str((int(CNPJ_OUTRO[-1]) + 1) % 10)
NADA: frozenset[str] = frozenset()


class LeitorDado:
    """Um leitor de site que só devolve as arestas dadas (domínio, relação, CNPJ)."""

    manifesto = Manifesto(
        nome="leitor_site",
        accepts=("dominio",),
        emits=("cnpj",),
        capabilities=("ler_site",),
        custo=1,
        limite=10,
        politica=FONTE,
    )

    def __init__(self, arestas: Iterable[tuple[Node, Relacao, str]]) -> None:
        self._arestas = list(arestas)

    def executar(self, acao: Action) -> Result:
        origem = Origem("leitor_site", FONTE, acao.recurso)
        return Result(
            acao,
            tuple(
                Edge(relacao, de, Node("cnpj", cnpj), origem, EvidenciaRef("ev-1"))
                for de, relacao, cnpj in self._arestas
                if de == acao.recurso
            ),
        )


def roteamento(*arestas: tuple[Node, str]) -> Roteamento:
    """O roteamento real depois de ler os três domínios."""
    leitor = LeitorDado((de, Relacao.DECLARA, cnpj) for de, cnpj in arestas)
    roteador = Roteador(
        alvo="alvo_exemplo",
        adaptadores=[leitor],
        avaliador=PoliticaSintetica(),
        limite_de_acoes=10,
    )
    return roteador.executar([INFORMADO, SEGUNDO, ALHEIO])


@pytest.mark.parametrize(
    ("dominios", "cnpj", "arestas", "campos"),
    [
        # Com o CNPJ do candidato.
        (["example.com"], CNPJ, [(INFORMADO, CNPJ)], CAMPO),
        (["example.com"], CNPJ, [(INFORMADO, CNPJ_OUTRO)], NADA),
        (["example.com"], CNPJ, [(INFORMADO, CNPJ_OUTRO), (INFORMADO, CNPJ)], CAMPO),
        (["example.com"], CNPJ, [(ALHEIO, CNPJ)], NADA),
        (["example.com", "example.org"], CNPJ, [(SEGUNDO, CNPJ)], CAMPO),
        (["example.com"], CNPJ, [], NADA),
        (["www.example.com"], formatado(CNPJ), [(INFORMADO, CNPJ)], CAMPO),
        # Sem o CNPJ do candidato: exatamente um, somando os domínios informados.
        (["example.com"], None, [(INFORMADO, CNPJ)], CAMPO),
        (["example.com"], None, [(INFORMADO, CNPJ), (INFORMADO, CNPJ_OUTRO)], NADA),
        (
            ["example.com", "example.org"],
            None,
            [(INFORMADO, CNPJ), (SEGUNDO, CNPJ_OUTRO)],
            NADA,
        ),
        (
            ["example.com", "example.org"],
            None,
            [(INFORMADO, CNPJ), (SEGUNDO, CNPJ)],
            CAMPO,
        ),
        (["example.com"], None, [(INFORMADO, CNPJ), (ALHEIO, CNPJ_OUTRO)], CAMPO),
        (["example.com"], None, [(ALHEIO, CNPJ)], NADA),
        (["example.com"], None, [], NADA),
        # O CNPJ de dígito verificador errado não conta nem atrapalha.
        (["example.com"], None, [(INFORMADO, DIGITO_ERRADO)], NADA),
        (["example.com"], None, [(INFORMADO, CNPJ), (INFORMADO, DIGITO_ERRADO)], CAMPO),
    ],
)
def test_o_cnpj_so_confirma_pelo_dominio_informado(
    dominios: list[str],
    cnpj: str | None,
    arestas: list[tuple[Node, str]],
    campos: frozenset[str],
) -> None:
    extrator = CnpjConfirmadoNoSite(dominios, cnpj)
    assert extrator.campos(roteamento(*arestas)) == campos


@pytest.mark.parametrize(
    ("dominios", "cnpj", "erro"),
    [
        ([], CNPJ, ExecucaoInvalida),
        ("example.com", CNPJ, ExecucaoInvalida),
        (["localhost"], CNPJ, IdentidadeInvalida),
        (["example.com"], "", IdentidadeInvalida),
        (["example.com"], DIGITO_ERRADO, IdentidadeInvalida),
    ],
    ids=["sem-dominio", "texto", "dominio-invalido", "vazio", "digito-errado"],
)
def test_entrada_invalida_e_recusada_e_nao_vira_candidato_sem_cnpj(
    dominios: Any, cnpj: str, erro: type[Exception]
) -> None:
    with pytest.raises(erro):
        CnpjConfirmadoNoSite(dominios, cnpj)


def test_o_objetivo_so_pede_o_cnpj_e_nao_tem_gates() -> None:
    assert OBJETIVO.comerciais == CAMPO
    assert OBJETIVO.gates == NADA


def test_o_repr_nao_traz_dominio_nem_cnpj() -> None:
    texto = repr(CnpjConfirmadoNoSite(["example.com"], CNPJ))
    assert "example.com" not in texto
    assert CNPJ not in texto


def test_outra_relacao_nao_declara_o_cnpj():
    leitor = LeitorDado([(INFORMADO, Relacao.CORROBORATES, CNPJ)])
    resultado = Roteador(
        alvo="teste",
        adaptadores=[leitor],
        avaliador=PoliticaSintetica(),
        limite_de_acoes=10,
    ).executar([INFORMADO])
    assert resultado.arestas
    assert not CnpjConfirmadoNoSite([INFORMADO.valor], CNPJ).campos(resultado)
