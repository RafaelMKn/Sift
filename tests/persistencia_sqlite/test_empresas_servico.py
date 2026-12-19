"""Critérios da #102: homônimos e filiais não se fundem; gravação idempotente."""

import pytest

from raio_x.erros import ConflitoDeIdentidade, ReferenciaInexistente
from raio_x.empresas import Alvo, IdentidadeInvalida, ServicoEmpresas
from sinteticos import (
    CNPJ_FILIAL,
    CNPJ_MATRIZ,
    CNPJ_RAIZ_HOMONIMO,
    CNPJ_RAIZ_NORTE_SUL,
    CNPJ_RAIZ_OUTRA,
    WS_A,
    WS_B,
)


def _contagens(tx):
    tabelas = ("company", "establishment", "alias", "resource_identity")
    return {t: tx.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in tabelas}  # noqa: S608 — nomes fixos.


def test_homonimos_com_cnpj_raiz_diferente_nao_se_fundem(servicos):
    e = servicos.empresas
    um = e.registrar_company(WS_A, "Empresa Exemplo", cnpj_raiz=CNPJ_RAIZ_HOMONIMO)
    dois = e.registrar_company(WS_A, "Empresa Exemplo", cnpj_raiz=CNPJ_RAIZ_OUTRA)
    sem_raiz = e.registrar_company(WS_A, "empresa  EXEMPLO")

    ids = {
        um.entidade.company_id,
        dois.entidade.company_id,
        sem_raiz.entidade.company_id,
    }
    assert len(ids) == 3
    assert um.criada and dois.criada and sem_raiz.criada
    # Nome igual gera, no máximo, um Alias por titular; nada é promovido nem unido.
    a1 = e.registrar_alias(
        WS_A, Alvo("company", um.entidade.company_id), "Empresa Exemplo", "razao_social"
    )
    a2 = e.registrar_alias(
        WS_A,
        Alvo("company", dois.entidade.company_id),
        "Empresa Exemplo",
        "razao_social",
    )
    assert a1.entidade.alias_id != a2.entidade.alias_id
    assert e.companies_da_mesma_raiz(WS_A, um.entidade.company_id) == []


def test_mesma_raiz_relaciona_sem_fundir(servicos):
    e = servicos.empresas
    norte = e.registrar_company(
        WS_A, "Empresa Exemplo Norte", cnpj_raiz=CNPJ_RAIZ_NORTE_SUL
    )
    sul = e.registrar_company(
        WS_A, "Empresa Exemplo Sul", cnpj_raiz=CNPJ_RAIZ_NORTE_SUL
    )
    assert norte.entidade.company_id != sul.entidade.company_id
    assert [
        c.company_id for c in e.companies_da_mesma_raiz(WS_A, norte.entidade.company_id)
    ] == [sul.entidade.company_id]
    assert [
        c.company_id for c in e.companies_da_mesma_raiz(WS_A, sul.entidade.company_id)
    ] == [norte.entidade.company_id]


def test_issue_141_subdominio_reaproveita_a_resource_identity_sem_fundir_companies(
    servicos,
):
    e = servicos.empresas
    norte = e.registrar_company(WS_A, "Empresa Norte", cnpj_raiz=CNPJ_RAIZ_NORTE_SUL)
    sul = e.registrar_company(WS_A, "Empresa Sul", cnpj_raiz=CNPJ_RAIZ_NORTE_SUL)

    base = e.registrar_recurso(WS_A, "dominio", "example.com")
    sub = e.registrar_recurso(WS_A, "dominio", "loja.example.com")
    br = e.registrar_recurso(WS_A, "dominio", "loja.example.com.br")

    assert base.criada and not sub.criada
    assert base.entidade == sub.entidade
    assert br.criada and br.entidade.valor_canonico == "example.com.br"
    assert br.entidade != base.entidade
    # A regra 1 da #105 segue: a chave do recurso mudou, nenhuma Company foi fundida.
    assert norte.entidade.company_id != sul.entidade.company_id


def test_filiais_com_mesmo_dominio_e_mesma_razao_social_ficam_distintas(servicos):
    e = servicos.empresas
    empresa = e.registrar_company(
        WS_A, "Empresa Exemplo", cnpj_raiz=CNPJ_RAIZ_NORTE_SUL
    )
    cid = empresa.entidade.company_id
    matriz = e.registrar_estabelecimento(
        WS_A, cid, cnpj_completo=CNPJ_MATRIZ, endereco="Rua A, 1"
    )
    filial = e.registrar_estabelecimento(
        WS_A, cid, cnpj_completo=CNPJ_FILIAL, endereco="Rua B, 2"
    )
    assert matriz.entidade.establishment_id != filial.entidade.establishment_id

    # O domínio compartilhado é uma só ResourceIdentity; nenhuma unidade é fundida.
    d1 = e.registrar_recurso(WS_A, "dominio", "www.example.com")
    d2 = e.registrar_recurso(WS_A, "dominio", "EXAMPLE.com")
    assert d1.criada and not d2.criada
    assert d1.entidade == d2.entidade

    # A mesma razão social em unidades distintas gera um Alias por unidade.
    a1 = e.registrar_alias(
        WS_A,
        Alvo("establishment", matriz.entidade.establishment_id),
        "Empresa Exemplo Ltda",
        "razao_social",
    )
    a2 = e.registrar_alias(
        WS_A,
        Alvo("establishment", filial.entidade.establishment_id),
        "Empresa Exemplo Ltda",
        "razao_social",
    )
    assert a1.criada and a2.criada and a1.entidade.alias_id != a2.entidade.alias_id
    assert len(e.estabelecimentos_da_company(WS_A, cid)) == 2


def test_reencontra_a_unidade_pelo_cnpj_completo_sem_criar_outra(servicos):
    e = servicos.empresas
    cid = e.registrar_company(
        WS_A, "Empresa Exemplo", cnpj_raiz=CNPJ_RAIZ_NORTE_SUL
    ).entidade.company_id
    primeira = e.registrar_estabelecimento(
        WS_A, cid, cnpj_completo="15.740.317/0001-31"
    )
    segunda = e.registrar_estabelecimento(WS_A, cid, cnpj_completo=CNPJ_MATRIZ)
    assert primeira.criada and not segunda.criada
    assert primeira.entidade == segunda.entidade


def test_estabelecimento_sem_cnpj_e_permitido_e_nao_se_funde(servicos):
    e = servicos.empresas
    cid = e.registrar_company(WS_A, "Empresa Exemplo").entidade.company_id
    a = e.registrar_estabelecimento(WS_A, cid, endereco="Rua A, 1")
    b = e.registrar_estabelecimento(WS_A, cid, endereco="Rua A, 1")
    assert a.entidade.establishment_id != b.entidade.establishment_id
    assert a.entidade.cnpj_completo is None


def test_cnpj_completo_de_outra_company_e_recusado_sem_alterar_nada(servicos):
    e = servicos.empresas
    um = e.registrar_company(
        WS_A, "Empresa Exemplo Norte", cnpj_raiz=CNPJ_RAIZ_NORTE_SUL
    ).entidade.company_id
    dois = e.registrar_company(
        WS_A, "Empresa Exemplo Sul", cnpj_raiz=CNPJ_RAIZ_NORTE_SUL
    ).entidade.company_id
    e.registrar_estabelecimento(WS_A, um, cnpj_completo=CNPJ_MATRIZ)
    antes = _contagens(servicos.armazenamento.tx)
    with pytest.raises(ConflitoDeIdentidade):
        e.registrar_estabelecimento(WS_A, dois, cnpj_completo=CNPJ_MATRIZ)
    assert _contagens(servicos.armazenamento.tx) == antes


def test_id_de_estabelecimento_existente_com_outro_cnpj_e_conflito(servicos):
    e = servicos.empresas
    cid = e.registrar_company(
        WS_A, "Empresa Exemplo", cnpj_raiz=CNPJ_RAIZ_NORTE_SUL
    ).entidade.company_id
    e.registrar_estabelecimento(
        WS_A, cid, cnpj_completo=CNPJ_MATRIZ, establishment_id="est-1"
    )
    with pytest.raises(ConflitoDeIdentidade):
        e.registrar_estabelecimento(
            WS_A, cid, cnpj_completo=CNPJ_FILIAL, establishment_id="est-1"
        )


@pytest.mark.parametrize(
    ("raiz_da_company", "cnpj_da_unidade"),
    [(CNPJ_RAIZ_OUTRA, CNPJ_MATRIZ), (CNPJ_RAIZ_HOMONIMO, CNPJ_FILIAL)],
)
def test_cnpj_da_unidade_com_raiz_diferente_da_company_e_recusado(
    servicos, raiz_da_company, cnpj_da_unidade
):
    e = servicos.empresas
    cid = e.registrar_company(
        WS_A, "Empresa Exemplo", cnpj_raiz=raiz_da_company
    ).entidade.company_id
    with pytest.raises(IdentidadeInvalida) as erro:
        e.registrar_estabelecimento(WS_A, cid, cnpj_completo=cnpj_da_unidade)
    assert "raiz" in str(erro.value)
    assert _contagens(servicos.armazenamento.tx)["establishment"] == 0


def test_estabelecimento_de_company_inexistente_ou_de_outro_workspace_e_recusado(
    servicos,
):
    e = servicos.empresas
    cid = e.registrar_company(WS_A, "Empresa Exemplo").entidade.company_id
    with pytest.raises(ReferenciaInexistente):
        e.registrar_estabelecimento(WS_A, "company-que-nao-existe")
    with pytest.raises(ReferenciaInexistente):
        e.registrar_estabelecimento(WS_B, cid)


def test_alias_de_alvo_inexistente_ou_de_outro_workspace_e_recusado(servicos):
    e = servicos.empresas
    cid = e.registrar_company(WS_A, "Empresa Exemplo").entidade.company_id
    with pytest.raises(ReferenciaInexistente):
        e.registrar_alias(WS_A, Alvo("company", "inexistente"), "Nome", "razao_social")
    with pytest.raises(ReferenciaInexistente):
        e.registrar_alias(WS_B, Alvo("company", cid), "Nome", "razao_social")
    with pytest.raises(ReferenciaInexistente):
        e.registrar_alias(WS_A, Alvo("establishment", cid), "Nome", "razao_social")


@pytest.mark.parametrize(
    "chamada",
    [
        lambda e: e.registrar_company(WS_A, ""),
        lambda e: e.registrar_company(WS_A, "Empresa", cnpj_raiz="123"),
        lambda e: e.registrar_company("a b", "Empresa"),
        lambda e: e.registrar_estabelecimento(WS_A, "", cnpj_completo=CNPJ_MATRIZ),
        lambda e: e.registrar_alias(WS_A, Alvo("outro", "x"), "Nome", "razao_social"),
        lambda e: e.registrar_alias(WS_A, Alvo("company", "x"), "Nome", ""),
        lambda e: e.registrar_recurso(WS_A, "dominio", "https://example.com"),
    ],
)
def test_entrada_invalida_falha_sem_gravar(servicos, chamada):
    antes = _contagens(servicos.armazenamento.tx)
    with pytest.raises(IdentidadeInvalida):
        chamada(servicos.empresas)
    assert _contagens(servicos.armazenamento.tx) == antes


def test_gravacao_repetida_e_idempotente_com_zero_linhas_alteradas(servicos):
    e = servicos.empresas
    tx = servicos.armazenamento.tx

    def gravar():
        c = e.registrar_company(
            WS_A, "Empresa Exemplo", cnpj_raiz=CNPJ_RAIZ_NORTE_SUL, company_id="c-1"
        )
        u = e.registrar_estabelecimento(
            WS_A, "c-1", cnpj_completo=CNPJ_MATRIZ, endereco="Rua A, 1"
        )
        a = e.registrar_alias(
            WS_A, Alvo("company", "c-1"), "Empresa Exemplo Ltda", "razao_social"
        )
        r = e.registrar_recurso(WS_A, "dominio", "example.com")
        return c, u, a, r

    primeira = gravar()
    assert all(g.criada for g in primeira)
    fotografia = tx.execute(
        "SELECT (SELECT group_concat(criado_em) FROM company), (SELECT group_concat(criado_em) FROM establishment),"
        " (SELECT group_concat(criado_em) FROM alias), (SELECT group_concat(criado_em) FROM resource_identity)"
    ).fetchone()
    alteracoes = tx.total_changes

    segunda = gravar()

    assert not any(g.criada for g in segunda)
    assert [g.entidade for g in segunda] == [g.entidade for g in primeira]
    assert tx.total_changes == alteracoes  # 0 linhas alteradas na segunda gravação
    assert _contagens(tx) == {
        "company": 1,
        "establishment": 1,
        "alias": 1,
        "resource_identity": 1,
    }
    assert (
        tx.execute(
            "SELECT (SELECT group_concat(criado_em) FROM company), (SELECT group_concat(criado_em) FROM establishment),"
            " (SELECT group_concat(criado_em) FROM alias), (SELECT group_concat(criado_em) FROM resource_identity)"
        ).fetchone()
        == fotografia
    )


def test_company_existente_com_outro_nome_ou_raiz_e_conflito(servicos):
    e = servicos.empresas
    e.registrar_company(
        WS_A, "Empresa Exemplo", cnpj_raiz=CNPJ_RAIZ_NORTE_SUL, company_id="c-1"
    )
    for nome, raiz in [
        ("Outro Nome", CNPJ_RAIZ_NORTE_SUL),
        ("Empresa Exemplo", CNPJ_RAIZ_OUTRA),
        ("Empresa Exemplo", None),
    ]:
        with pytest.raises(ConflitoDeIdentidade):
            e.registrar_company(WS_A, nome, cnpj_raiz=raiz, company_id="c-1")
    assert e.obter_company(WS_A, "c-1").nome == "Empresa Exemplo"


def test_isolamento_por_workspace_leitura_e_gravacao(servicos):
    e = servicos.empresas
    a = e.registrar_company(
        WS_A, "Empresa Exemplo", cnpj_raiz=CNPJ_RAIZ_NORTE_SUL, company_id="c-1"
    )
    est = e.registrar_estabelecimento(
        WS_A, "c-1", cnpj_completo=CNPJ_MATRIZ, establishment_id="est-1"
    )
    e.registrar_alias(
        WS_A, Alvo("company", "c-1"), "Empresa Exemplo Ltda", "razao_social"
    )

    # B não lê nada de A.
    assert e.obter_company(WS_B, "c-1") is None
    assert e.obter_estabelecimento(WS_B, "est-1") is None
    assert e.estabelecimentos_da_company(WS_B, "c-1") == []
    assert e.aliases_do_alvo(WS_B, Alvo("company", "c-1")) == []
    assert e.companies_da_mesma_raiz(WS_B, "c-1") == []

    # B grava a mesma chave natural e o mesmo id sem colidir com A, e A não muda.
    b = e.registrar_company(
        WS_B, "Empresa de B", cnpj_raiz=CNPJ_RAIZ_NORTE_SUL, company_id="c-1"
    )
    ub = e.registrar_estabelecimento(
        WS_B, "c-1", cnpj_completo=CNPJ_MATRIZ, establishment_id="est-1"
    )
    assert b.criada and ub.criada
    assert e.obter_company(WS_A, "c-1") == a.entidade
    assert e.obter_estabelecimento(WS_A, "est-1") == est.entidade
    assert e.obter_company(WS_B, "c-1").nome == "Empresa de B"
    # Companies do mesmo CNPJ raiz em outro workspace não se relacionam.
    assert e.companies_da_mesma_raiz(WS_A, "c-1") == []


class _ArmazenamentoQueEsquece:
    """Porta que perde a linha logo depois de gravar: o serviço precisa falhar, não inventar."""

    def inserir_company(self, *args):
        return True

    def obter_company(self, *args):
        return None


def test_linha_que_some_depois_da_gravacao_vira_erro_e_nao_resultado_inventado():
    servico = ServicoEmpresas(_ArmazenamentoQueEsquece())
    with pytest.raises(ReferenciaInexistente):
        servico.registrar_company(WS_A, "Empresa Exemplo")
