"""Resolução de candidatos contra as empresas do Workspace (#153, ADR 0010)."""

from pathlib import Path

import pytest
from catalogo_sintetico import cnpj_sintetico
from discovery_sintetico import (
    SITE_A,
    WS,
    ArmazenamentoFalso,
    candidato,
    cnpj_invalido,
)

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.discovery import ResolvedorDeEmpresas
from raio_x.empresas import IdentidadeInvalida, ServicoEmpresas


def _resolvedor(arm: ArmazenamentoFalso, ws: str = WS) -> ResolvedorDeEmpresas:
    return ResolvedorDeEmpresas(arm, ws)  # type: ignore[arg-type]


def test_issue_153_cnpj_igual_e_empresa_conhecida() -> None:
    arm = ArmazenamentoFalso()
    arm.com_unidade(WS, cnpj_invalido(1), "co-1", "es-1")
    r = _resolvedor(arm).resolver(candidato(1))
    assert (r.situacao, r.criterio) == ("conhecida", "cnpj_completo")
    assert (r.company_ids, r.establishment_id) == (("co-1",), "es-1")


def test_issue_153_cnpj_sem_correspondencia_e_novo() -> None:
    r = _resolvedor(ArmazenamentoFalso()).resolver(candidato(2))
    assert (r.situacao, r.criterio, r.company_ids) == (
        "nova",
        "sem_correspondencia",
        (),
    )


def test_issue_153_raiz_com_uma_company_e_conhecida_sem_unidade() -> None:
    arm = ArmazenamentoFalso()
    arm.com_company(WS, "co-9", "Outro Nome", cnpj_invalido(3)[:8])
    r = _resolvedor(arm).resolver(candidato(3))
    assert (r.situacao, r.criterio) == ("conhecida", "cnpj_raiz")
    assert (r.company_ids, r.establishment_id) == (("co-9",), None)


def test_issue_153_raiz_com_duas_companies_e_ambigua() -> None:
    arm = ArmazenamentoFalso()
    arm.com_company(WS, "co-b", "Norte", cnpj_invalido(4)[:8])
    arm.com_company(WS, "co-a", "Sul", cnpj_invalido(4)[:8])
    r = _resolvedor(arm).resolver(candidato(4))
    assert (r.situacao, r.criterio) == ("ambigua", "cnpj_raiz")
    assert r.company_ids == ("co-a", "co-b")
    assert r.establishment_id is None


def test_issue_153_cnpj_completo_vence_a_raiz_compartilhada() -> None:
    arm = ArmazenamentoFalso()
    arm.com_company(WS, "co-a", "Norte", cnpj_invalido(5)[:8])
    arm.com_company(WS, "co-b", "Sul", cnpj_invalido(5)[:8])
    arm.com_unidade(WS, cnpj_invalido(5), "co-b", "es-5")
    r = _resolvedor(arm).resolver(candidato(5))
    assert (r.situacao, r.company_ids, r.establishment_id) == (
        "conhecida",
        ("co-b",),
        "es-5",
    )


def test_issue_153_sem_cnpj_o_candidato_e_novo_mesmo_com_nome_e_dominio_iguais() -> (
    None
):
    arm = ArmazenamentoFalso()
    arm.com_company(WS, "co-1", "Empresa Sintética 0007", None)
    sem_cnpj = candidato(7, cnpj=None, chave="node:7", fonte="osm", dominio=SITE_A)
    r = _resolvedor(arm).resolver(sem_cnpj)
    assert (r.situacao, r.criterio) == ("nova", "sem_cnpj")
    assert arm.chamadas == []  # nem o nome nem o domínio são consultados


def test_issue_153_resolver_so_le_dois_pontos_da_porta() -> None:
    arm = ArmazenamentoFalso()
    _resolvedor(arm).resolver(candidato(8))
    assert arm.chamadas == [
        "obter_estabelecimento_por_cnpj",
        "listar_companies_da_raiz",
    ]


def test_issue_153_outro_workspace_nao_e_visto() -> None:
    arm = ArmazenamentoFalso()
    arm.com_unidade("outro-ws", cnpj_invalido(9), "co-x", "es-x")
    arm.com_company("outro-ws", "co-y", "Y", cnpj_invalido(9)[:8])
    assert _resolvedor(arm).resolver(candidato(9)).situacao == "nova"


def test_issue_153_workspace_invalido_e_recusado() -> None:
    with pytest.raises(IdentidadeInvalida):
        _resolvedor(ArmazenamentoFalso(), "ws inválido!")


@pytest.mark.integracao
def test_issue_153_resolve_pelo_armazenamento_sqlite_real(tmp_path: Path) -> None:
    arm = ArmazenamentoSqlite.abrir(tmp_path / "dados")
    try:
        servico = ServicoEmpresas(arm.empresas)
        cnpj = cnpj_sintetico(11)  # só o ServicoEmpresas exige verificador válido
        outra = cnpj_sintetico(12)
        empresa = servico.registrar_company(
            WS, "Empresa Sintética 0011", cnpj_raiz=cnpj[:8]
        )
        unidade = servico.registrar_estabelecimento(
            WS, empresa.entidade.company_id, cnpj_completo=cnpj
        )
        servico.registrar_company(WS, "Norte", cnpj_raiz=outra[:8])
        servico.registrar_company(WS, "Sul", cnpj_raiz=outra[:8])
        resolvedor = ResolvedorDeEmpresas(arm.empresas, WS)

        igual = resolvedor.resolver(candidato(11, cnpj=cnpj, chave=cnpj))
        assert (igual.situacao, igual.company_ids) == (
            "conhecida",
            (empresa.entidade.company_id,),
        )
        assert igual.establishment_id == unidade.entidade.establishment_id
        ambigua = resolvedor.resolver(candidato(12, cnpj=outra, chave=outra))
        assert ambigua.situacao == "ambigua"
        assert len(ambigua.company_ids) == 2
        assert resolvedor.resolver(candidato(13)).situacao == "nova"
    finally:
        arm.fechar()
