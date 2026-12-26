"""O exemplo calculado à mão da documentação é o que o motor devolve (#316)."""

from pathlib import Path

import pytest
from ranking_sintetico import ICP, ICP_SEM_OPCIONAL, WS, candidato

from raio_x.ranking import (
    Componente,
    EstadoDaQualificacao,
    RankingPolicy,
    RankingResult,
    VersaoDoIcp,
    ler_pesos_iniciais,
    ranquear,
)

DOC = Path(__file__).resolve().parents[2] / "docs" / "engenharia" / "ranking.md"
VALORES: dict[str, tuple[str | None, str | None, str | None, str | None]] = {
    "a": ("70", "50", "60", "80"),
    "b": ("100", "0", "60", "80"),
    "c": ("100", None, "60", "80"),
    "d": ("100", "100", "100", "100"),
    "e": ("100", "50", "0", "80"),
}


def _exemplo(icp: VersaoDoIcp) -> RankingResult:
    politica = RankingPolicy(WS, "ranking-1", 1, ler_pesos_iniciais().pesos)
    candidatos = []
    for nome, (fit, opcional, forca, cobertura) in VALORES.items():
        estado = (
            EstadoDaQualificacao.INELIGIBLE
            if nome == "d"
            else EstadoDaQualificacao.ACTIONABLE
        )
        valores = (fit, opcional if icp.tem_opcional else None, forca, cobertura)
        candidatos.append(candidato(nome, valores, icp=icp, estado=estado))
    return ranquear(politica, candidatos)


def _linhas(resultado: RankingResult) -> list[str]:
    """As linhas da tabela de resultado, no formato da documentação."""
    linhas = []
    for c in resultado.ordem:
        parcelas = " + ".join(str(int(x.pontos)) for x in c.contribuicoes)
        nota = str(c.nota).replace(".", ",")
        linhas.append(
            f"| {c.posicao} | `{c.unidade.alvo.id}` | {parcelas} | {int(c.pontos)} | {nota} |"
        )
    return linhas


@pytest.mark.parametrize(
    ("icp", "esperado"),
    [
        (
            ICP,
            [
                "| 1 | `e` | 4000 + 1250 + 0 + 1200 | 6450 | 64,50 |",
                "| 2 | `a` | 2800 + 1250 + 1200 + 1200 | 6450 | 64,50 |",
                "| 3 | `b` | 4000 + 0 + 1200 + 1200 | 6400 | 64,00 |",
            ],
        ),
        (
            ICP_SEM_OPCIONAL,
            [
                "| 1 | `b` | 4000 + 1200 + 1200 | 6400 | 85,33 |",
                "| 2 | `c` | 4000 + 1200 + 1200 | 6400 | 85,33 |",
                "| 3 | `e` | 4000 + 0 + 1200 | 5200 | 69,33 |",
                "| 4 | `a` | 2800 + 1200 + 1200 | 5200 | 69,33 |",
            ],
        ),
    ],
)
def test_issue_316_exemplo_calculado_a_mao_bate_com_a_documentacao(
    icp: VersaoDoIcp, esperado: list[str]
) -> None:
    assert _linhas(_exemplo(icp)) == esperado
    assert "\n".join(esperado) in DOC.read_text(encoding="utf-8")


def test_issue_316_exemplo_separa_o_incompleto_e_o_inelegivel() -> None:
    resultado = _exemplo(ICP)
    [incompleto] = resultado.incompletos
    assert incompleto.unidade.alvo.id == "c"
    assert incompleto.faltam == (Componente.ICP_OPCIONAL,)
    [fora] = resultado.fora_da_ordem
    assert (fora.unidade.alvo.id, fora.motivo.value) == ("d", "ineligible")


def test_issue_316_entradas_do_exemplo_estao_na_documentacao() -> None:
    texto = DOC.read_text(encoding="utf-8")
    for nome, valores in VALORES.items():
        estado = "ineligible" if nome == "d" else "actionable"
        colunas = " | ".join("falta" if v is None else v for v in valores)
        assert f"| `{nome}` | `{estado}` | {colunas} |" in texto


def test_issue_316_documentacao_separa_a_nota_de_chance_de_compra_e_do_potencial() -> (
    None
):
    texto = DOC.read_text(encoding="utf-8")
    assert "não é chance de compra" in texto
    assert "Potencial de 0 a 100" in texto
