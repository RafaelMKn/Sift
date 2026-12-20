"""Descoberta sobre catálogo publicado e Workspace em SQLite real (#153, L-057 e L-059)."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from catalogo_sintetico import (
    FONTE_RFB,
    cnpj_sintetico,
    estabelecimento,
)
from discovery_sintetico import WS, cnpj_invalido, plano

from raio_x.catalogo import VersaoCatalogo, abrir, publicar
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.discovery import (
    AdaptadorCatalogo,
    CursorInvalido,
    Descoberta,
    Descobridor,
    Recusa,
    ResolvedorDeEmpresas,
)
from raio_x.empresas import ServicoEmpresas

pytestmark = pytest.mark.integracao

VALIDO = 1  # CNPJ completo igual ao de uma unidade registrada
RAIZ_INVALIDA = 2  # a Company da raiz existe; o CNPJ do catálogo tem o DV trocado
OUTROS = (3, 4, 5)


@pytest.fixture
def catalogo(tmp_path: Path) -> Iterator[VersaoCatalogo]:
    registros = [estabelecimento(n) for n in (VALIDO, *OUTROS)]
    registros.append(estabelecimento(RAIZ_INVALIDA, cnpj=cnpj_invalido(RAIZ_INVALIDA)))
    pasta = tmp_path / "catalogo"
    publicar(pasta, estabelecimentos=registros, fonte_estabelecimentos=FONTE_RFB)
    with abrir(pasta) as aberto:
        yield aberto


def _workspace(pasta: Path) -> ArmazenamentoSqlite:
    """Workspace sintético: uma unidade com CNPJ válido e uma Company só com a raiz."""
    arm = ArmazenamentoSqlite.abrir(pasta)
    servico = ServicoEmpresas(arm.empresas)
    cnpj = cnpj_sintetico(VALIDO)
    empresa = servico.registrar_company(
        WS, "Empresa Sintética 0001", cnpj_raiz=cnpj[:8]
    )
    servico.registrar_estabelecimento(
        WS, empresa.entidade.company_id, cnpj_completo=cnpj
    )
    raiz = cnpj_sintetico(RAIZ_INVALIDA)[:8]
    servico.registrar_company(WS, "Empresa Sintética 0002", cnpj_raiz=raiz)
    return arm


def _descobrir(
    catalogo: VersaoCatalogo, arm: ArmazenamentoSqlite, **sobre: object
) -> Descoberta:
    resolvedor = ResolvedorDeEmpresas(arm.empresas, WS)
    return Descobridor([AdaptadorCatalogo(catalogo)], resolvedor).descobrir(
        plano(meta=100, orcamento=1000, **sobre)
    )


@pytest.mark.parametrize("escopo", ["conhecidas", "novas", "ambas"])
def test_issue_153_cnpj_invalido_da_raiz_conhecida_nao_vira_candidato(
    catalogo: VersaoCatalogo, tmp_path: Path, escopo: str
) -> None:
    arm = _workspace(tmp_path / "dados")
    try:
        d = _descobrir(catalogo, arm, escopo=escopo)
    finally:
        arm.fechar()
    invalido = f"cnpj:{cnpj_invalido(RAIZ_INVALIDA)}"
    achados = [c.candidato.identidade for c in (*d.candidatos, *d.ambiguos)]
    assert invalido not in achados
    assert d.contagens.recusados == 1
    assert d.recusas == (Recusa("catalogo", "cnpj_invalido"),)
    assert all(c.candidato.cnpj != cnpj_invalido(RAIZ_INVALIDA) for c in d.candidatos)


def test_issue_153_cnpj_completo_valido_e_conhecido_com_a_company_e_a_unidade(
    catalogo: VersaoCatalogo, tmp_path: Path
) -> None:
    arm = _workspace(tmp_path / "dados")
    try:
        d = _descobrir(catalogo, arm, escopo="conhecidas")
        unidade = arm.empresas.obter_estabelecimento_por_cnpj(
            WS, cnpj_sintetico(VALIDO)
        )
    finally:
        arm.fechar()
    assert unidade is not None
    (unico,) = d.candidatos
    assert unico.candidato.cnpj == cnpj_sintetico(VALIDO)
    assert unico.resolucao.criterio == "cnpj_completo"
    assert unico.resolucao.company_ids == (unidade["company_id"],)
    assert unico.resolucao.establishment_id == unidade["establishment_id"]
    assert d.contagens.recusados == 1


def test_issue_153_novas_nao_traz_o_conhecido_nem_o_invalido(
    catalogo: VersaoCatalogo, tmp_path: Path
) -> None:
    arm = _workspace(tmp_path / "dados")
    try:
        d = _descobrir(catalogo, arm, escopo="novas")
    finally:
        arm.fechar()
    esperado = {f"cnpj:{cnpj_sintetico(n)}" for n in OUTROS}
    assert {c.candidato.identidade for c in d.candidatos} == esperado
    assert d.ambiguos == ()


def _dois_estados(tmp_path: Path) -> tuple[ArmazenamentoSqlite, ArmazenamentoSqlite]:
    return _workspace(tmp_path / "a"), _workspace(tmp_path / "b")


def test_issue_153_cursor_nao_vale_em_outro_estado_com_vinculos_diferentes(
    catalogo: VersaoCatalogo, tmp_path: Path
) -> None:
    primeiro, segundo = _dois_estados(tmp_path)
    try:
        a = _descobrir(catalogo, primeiro)
        b = _descobrir(catalogo, segundo)
        outra = _descobrir(catalogo, primeiro)
    finally:
        primeiro.fechar()
        segundo.fechar()
    # Mesmo plano, catálogo, CNPJ e situação; só Company e Establishment diferem.
    assert [c.candidato.identidade for c in a.candidatos] == [
        c.candidato.identidade for c in b.candidatos
    ]
    assert [c.resolucao.situacao for c in a.candidatos] == [
        c.resolucao.situacao for c in b.candidatos
    ]
    assert a.candidatos != b.candidatos
    cursor = a.pagina(1).proximo
    assert cursor is not None
    with pytest.raises(CursorInvalido, match="estado do Workspace"):
        b.pagina(1, cursor)
    # O mesmo estado aceita o próprio cursor, também em outra descoberta.
    assert outra.pagina(1, cursor).itens == a.pagina(1, cursor).itens
    assert a.pagina(1, cursor).itens
