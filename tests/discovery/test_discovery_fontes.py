"""O espelho do manifesto de fontes bate com o documento e recusa o que ele não autoriza (#153)."""

from pathlib import Path

import pytest

from raio_x.discovery import POLITICAS, FonteNaoAutorizada
from raio_x.discovery.fontes import exigir_autorizadas

MANIFESTO = (
    Path(__file__).resolve().parents[2] / "docs" / "coleta" / "politicas-fontes.md"
)


def _quadro_resumo() -> list[tuple[str, str, str]]:
    linhas = MANIFESTO.read_text(encoding="utf-8").split("## Resumo", 1)[1]
    linhas = linhas.split("\n## ", 1)[0].splitlines()
    tabela = [linha for linha in linhas if linha.startswith("|")][2:]
    celulas = [[c.strip() for c in linha.strip("|").split("|")] for linha in tabela]
    return [(c[0], c[1], c[2]) for c in celulas]


def test_issue_153_cada_linha_do_resumo_tem_uma_politica_igual() -> None:
    quadro = _quadro_resumo()
    esperado = [
        (p.nome_no_manifesto, p.status_no_manifesto) for p in POLITICAS.values()
    ]
    assert [(nome, status) for nome, status, _ in quadro] == esperado


def test_issue_153_so_rfb_e_osm_alimentam_a_descoberta() -> None:
    autorizadas = {p.id for p in POLITICAS.values() if p.descoberta}
    assert autorizadas == {"rfb", "osm"}
    por_nome = {nome: (status, beta) for nome, status, beta in _quadro_resumo()}
    for politica in POLITICAS.values():
        status, beta = por_nome[politica.nome_no_manifesto]
        if politica.descoberta:
            assert status == "`permitido`"
            assert beta == "Sim"


def test_issue_153_fontes_autorizadas_passam() -> None:
    exigir_autorizadas(("rfb", "osm"))
    exigir_autorizadas(("osm",))


@pytest.mark.parametrize(
    "fontes",
    [
        ("busca_brave",),
        ("rfb", "busca_exa"),
        ("sites_das_empresas",),
        ("google_maps",),
        ("instagram",),
        ("linkedin",),
        ("brasilapi_cnpj",),
        ("inventada",),
        ("RFB",),
        (),
        (None,),
    ],
)
def test_issue_153_fonte_restrita_desconhecida_ou_ausente_e_recusada(
    fontes: tuple[object, ...],
) -> None:
    with pytest.raises(FonteNaoAutorizada) as erro:
        exigir_autorizadas(fontes)  # type: ignore[arg-type]
    assert "nada foi consultado" in str(erro.value)


def test_issue_153_mensagem_de_fonte_desconhecida_nao_repete_o_nome() -> None:
    with pytest.raises(FonteNaoAutorizada) as erro:
        exigir_autorizadas(("fonte-sentinela-x",))
    assert "sentinela" not in str(erro.value)


@pytest.mark.parametrize("fontes", [("cnes",), ("rfb", "cnes")])
def test_cnes_consta_no_resumo_mas_nao_alimenta_descoberta(
    fontes: tuple[str, ...],
) -> None:
    assert not POLITICAS["cnes"].descoberta
    with pytest.raises(FonteNaoAutorizada, match="não autoriza `cnes`"):
        exigir_autorizadas(fontes)
