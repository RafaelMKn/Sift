"""#543: ligação do histórico com empresas e valor de cada campo."""

import pytest
from catalogo_sintetico import cnpj_sintetico, estabelecimento
from icp_historico_suporte import PLATAFORMA, WS, Cenario, csv

from raio_x.empresas import Alvo

pytestmark = pytest.mark.integracao

DA_BASE, SO_DO_CATALOGO, DE_NINGUEM = (cnpj_sintetico(n) for n in (1, 2, 3))


@pytest.fixture
def cenario(tmp_path):
    cenario = Cenario(tmp_path)
    cenario.publicar(estabelecimento(1), estabelecimento(2))
    cenario.icp("uf:um_de:SP")
    with cenario.arm:
        yield cenario


def enviar(cenario, *linhas, **opcoes):
    servico = cenario.servico(**opcoes)
    return servico, servico.enviar(csv(*linhas), None).historico


def alvos(chamada):
    return {r.linha: r.alvo for r in chamada["historico"].registros}


def codigos(historico):
    return {d.codigo: d.linhas for d in historico.descartes}


def fecha(historico):
    return historico.total == historico.aceitos + sum(
        d.quantidade for d in historico.descartes
    )


# ---------------------------------------------------------------- CNPJ
def test_cnpj_da_unidade_do_workspace_vale_a_unidade(cenario):
    cenario.empresa("empresa-1")
    unidade = cenario.unidade("unidade-1", empresa="empresa-1", cnpj=DA_BASE)

    servico, historico = enviar(cenario, f"{DA_BASE},,ganho,,")

    assert (historico.total, historico.aceitos, historico.descartes) == (1, 1, ())
    assert alvos(cenario.testar(servico)) == {2: unidade}


def test_cnpj_so_no_catalogo_vale_so_em_memoria(cenario):
    servico, historico = enviar(cenario, f"{SO_DO_CATALOGO},,ganho,,")

    assert (historico.total, historico.aceitos, historico.descartes) == (1, 1, ())
    assert alvos(cenario.testar(servico)) == {
        2: Alvo("establishment", f"catalogo:{SO_DO_CATALOGO}")
    }
    assert (
        cenario.arm.tx.execute("SELECT COUNT(*) FROM establishment").fetchone()[0] == 0
    )


def test_cnpj_que_nao_esta_em_nenhum_dos_dois_nao_resolve(cenario):
    _, historico = enviar(cenario, f"{DE_NINGUEM},,ganho,,")

    assert (historico.total, historico.aceitos) == (1, 0)
    assert codigos(historico) == {"alvo_nao_resolvido": (2,)}
    assert fecha(historico)


def test_cnpj_do_catalogo_com_o_catalogo_desligado_nao_resolve(cenario):
    _, historico = enviar(cenario, f"{SO_DO_CATALOGO},,ganho,,", catalogo_ligado=False)

    assert codigos(historico) == {"alvo_nao_resolvido": (2,)}


# ---------------------------------------------------------------- domínio
def test_dominio_da_empresa_com_uma_unidade_vale_a_unidade(cenario):
    empresa = cenario.empresa("empresa-1")
    unidade = cenario.unidade("unidade-1", empresa="empresa-1")
    cenario.dominio_da(empresa, "example.com")

    servico, historico = enviar(cenario, ",https://www.example.com/x,perdido,,")

    assert (historico.aceitos, historico.descartes) == (1, ())
    assert alvos(cenario.testar(servico)) == {2: unidade}


def test_dominio_da_empresa_sem_unidade_vale_a_empresa(cenario):
    empresa = cenario.empresa("empresa-1")
    cenario.dominio_da(empresa, "example.com")

    servico, historico = enviar(cenario, ",example.com,ganho,,")

    assert historico.aceitos == 1
    assert alvos(cenario.testar(servico)) == {2: empresa}


def test_dominio_lido_no_site_da_unidade_leva_a_ela(cenario):
    cenario.empresa("empresa-1")
    unidade = cenario.unidade("unidade-1", empresa="empresa-1")
    cenario.claim_do_site(
        unidade, "canal_de_atendimento", "atendimento", dominio="example.net"
    )

    servico, historico = enviar(cenario, ",example.net,ganho,,")

    assert historico.aceitos == 1
    assert alvos(cenario.testar(servico)) == {2: unidade}


def test_dominio_lido_numa_pagina_de_terceiro_nao_resolve(cenario):
    cenario.empresa("empresa-1")
    unidade = cenario.unidade("unidade-1", empresa="empresa-1")
    cenario.claim_do_site(
        unidade,
        "canal_de_atendimento",
        "atendimento",
        dominio="example.net",
        pagina=f"https://{PLATAFORMA}/unidade-1",
    )

    _, historico = enviar(cenario, ",example.net,ganho,,")

    assert codigos(historico) == {"alvo_nao_resolvido": (2,)}


def test_dominio_de_empresa_com_duas_unidades_e_ambiguo(cenario):
    empresa = cenario.empresa("empresa-1")
    cenario.unidade("unidade-1", empresa="empresa-1")
    cenario.unidade("unidade-2", empresa="empresa-1")
    cenario.dominio_da(empresa, "example.com")

    _, historico = enviar(cenario, ",example.com,ganho,,")

    assert codigos(historico) == {"alvo_ambiguo": (2,)}
    assert fecha(historico)


def test_dominio_de_duas_empresas_e_ambiguo(cenario):
    cenario.dominio_da(cenario.empresa("empresa-1"), "example.com")
    cenario.dominio_da(cenario.empresa("empresa-2"), "example.com")

    _, historico = enviar(cenario, ",example.com,ganho,,")

    assert codigos(historico) == {"alvo_ambiguo": (2,)}


def test_dominio_sem_dono_nao_resolve(cenario):
    cenario.empresa("empresa-1")

    _, historico = enviar(cenario, ",example.net,ganho,,")

    assert codigos(historico) == {"alvo_nao_resolvido": (2,)}


def test_dominio_de_plataforma_de_terceiro_nao_resolve_nem_com_dono(cenario):
    cenario.dominio_da(cenario.empresa("empresa-1"), PLATAFORMA)

    _, historico = enviar(cenario, f",{PLATAFORMA},ganho,,")

    assert codigos(historico) == {"alvo_nao_resolvido": (2,)}


def test_dominio_de_outro_workspace_nao_resolve(cenario):
    empresa = cenario.empresa("empresa-1")
    cenario.dominio_da(empresa, "example.com")

    _, historico = enviar(cenario, ",example.com,ganho,,", workspace_id="outro")

    assert codigos(historico) == {"alvo_nao_resolvido": (2,)}


# ---------------------------------------------------------------- outro Workspace
def test_cnpj_de_unidade_de_outro_workspace_nao_resolve(cenario):
    cenario.empresa("empresa-1", workspace="outro")
    cenario.unidade("unidade-1", empresa="empresa-1", cnpj=DA_BASE, workspace="outro")

    _, historico = enviar(cenario, f"{DA_BASE},,ganho,,", catalogo_ligado=False)

    assert codigos(historico) == {"alvo_nao_resolvido": (2,)}


def test_unidade_de_outro_workspace_nao_torna_o_dominio_ambiguo(cenario):
    empresa = cenario.empresa("empresa-1")
    unidade = cenario.unidade("unidade-1", empresa="empresa-1")
    cenario.dominio_da(empresa, "example.com")
    cenario.empresa("empresa-1", workspace="outro")
    cenario.unidade("unidade-2", empresa="empresa-1", workspace="outro")

    servico, historico = enviar(cenario, ",example.com,ganho,,")

    assert historico.aceitos == 1
    assert alvos(cenario.testar(servico)) == {2: unidade}


def test_preparacao_de_outro_workspace_nao_da_o_tipo_de_negocio(cenario):
    cenario.empresa("empresa-1")
    unidade = cenario.unidade("unidade-1", empresa="empresa-1", cnpj=DA_BASE)
    servico, _ = enviar(cenario, f"{DA_BASE},,ganho,,")
    cenario.icp("tipo_negocio:um_de:saas", versao=2)
    cenario.preparacao(unidade, "saas")
    cenario.preparacao(unidade, "clinica", workspace="outro")

    chamada = cenario.testar(servico, versao=2)

    assert valores(chamada, unidade) == {"tipo_negocio": ["saas"]}


def test_total_fecha_com_aceitos_e_descartes(cenario):
    cenario.empresa("empresa-1")
    cenario.unidade("unidade-1", empresa="empresa-1", cnpj=DA_BASE)

    _, historico = enviar(
        cenario,
        f"{DA_BASE},,ganho,,",
        f"{DA_BASE},,ganho,,",  # repetido
        f"{SO_DO_CATALOGO},,ganho,,",
        f"{SO_DO_CATALOGO},,perdido,,",  # conflito com a linha acima
        f"{DE_NINGUEM},,ganho,,",
        ",,ganho,,",  # sem identidade
    )

    assert (historico.total, historico.aceitos) == (6, 1)
    assert codigos(historico) == {
        "alvo_nao_resolvido": (6,),
        "conflito": (4, 5),
        "repetido": (3,),
        "sem_identidade": (7,),
    }
    assert [d.codigo for d in historico.descartes] == sorted(codigos(historico))
    assert fecha(historico)


def test_leitura_refaz_a_ligacao_a_cada_vez(cenario):
    servico, historico = enviar(cenario, f"{DA_BASE},,ganho,,", catalogo_ligado=False)
    assert codigos(historico) == {"alvo_nao_resolvido": (2,)}

    cenario.empresa("empresa-1")
    cenario.unidade("unidade-1", empresa="empresa-1", cnpj=DA_BASE)

    assert servico.ler().historico.aceitos == 1


# ---------------------------------------------------------------- valores
def valores(chamada, alvo):
    return {campo: list(v) for campo, v in chamada["observados"][alvo].items()}


def unidade_ganha(cenario, *linhas_extra):
    cenario.empresa("empresa-1")
    unidade = cenario.unidade("unidade-1", empresa="empresa-1", cnpj=DA_BASE)
    servico, _ = enviar(cenario, f"{DA_BASE},,ganho,,", *linhas_extra)
    return unidade, servico


def test_valor_da_base_vence_o_do_catalogo(cenario):
    unidade, servico = unidade_ganha(cenario)
    cenario.cadastro(unidade, DA_BASE, uf="SP")

    assert valores(cenario.testar(servico), unidade) == {"uf": ["SP"]}


def test_valor_vencido_da_base_usa_o_do_catalogo(cenario):
    unidade, servico = unidade_ganha(cenario)
    cenario.cadastro(unidade, DA_BASE, mes="2026-09", uf="SP")
    cenario.icp(
        "uf:um_de:SP",
        "municipio_codigo:um_de:9002",
        "cnae_principal:comeca_com:47",
        "telefone:presente",
        versao=2,
    )

    assert valores(cenario.testar(servico, versao=2), unidade) == {
        "uf": ["RJ"],
        "municipio_codigo": ["9002"],
        "cnae_principal": ["6204000"],
        "telefone": [],
    }


def test_claim_de_fonte_sem_prazo_conhecido_nao_vale(cenario):
    unidade, servico = unidade_ganha(cenario)
    cenario.icp("telefone:presente", "email:presente", versao=2)
    cenario.claim_do_site(unidade, "telefone", "1100000000")
    cenario.claim_do_site(
        unidade, "email", "contato@example.net", fonte="Fonte sintética sem prazo"
    )

    assert valores(cenario.testar(servico, versao=2), unidade) == {
        "telefone": ["1100000000"],
        "email": [],
    }


def test_campo_em_conflito_fica_sem_dado_mesmo_com_o_catalogo(cenario):
    unidade, servico = unidade_ganha(cenario)
    cenario.cadastro(unidade, DA_BASE, cnae_principal="6201501")
    cenario.icp("cnae_principal:comeca_com:62", versao=2)
    antes = valores(cenario.testar(servico, versao=2), unidade)
    cenario.claim_do_site(unidade, "cnae_principal", "4781400")

    depois = valores(cenario.testar(servico, versao=2), unidade)

    assert (antes, depois) == (
        {"cnae_principal": ["6201501"]},
        {"cnae_principal": []},
    )


def test_unidade_so_do_catalogo_tem_so_estado_municipio_e_atividade(cenario):
    servico, _ = enviar(cenario, f"{SO_DO_CATALOGO},,ganho,,")
    cenario.icp(
        "uf:um_de:RJ",
        "municipio_codigo:um_de:9001",
        "cnae_principal:comeca_com:86",
        "email:presente",
        "tipo_negocio:um_de:clinica",
        versao=2,
    )

    alvo = Alvo("establishment", f"catalogo:{SO_DO_CATALOGO}")
    assert valores(cenario.testar(servico, versao=2), alvo) == {
        "uf": ["RJ"],
        "municipio_codigo": ["9001"],
        "cnae_principal": ["8630504"],
        "email": [],
        "tipo_negocio": [],
    }


def test_impeditivos_tambem_pedem_valor(cenario):
    unidade, servico = unidade_ganha(cenario)
    cenario.icp("uf:um_de:SP", impeditivos=("cnae_principal:comeca_com:99",), versao=2)

    chamada = cenario.testar(servico, versao=2)

    assert valores(chamada, unidade) == {"uf": ["RJ"], "cnae_principal": ["6204000"]}
    assert chamada["obrigatorios"] == ["uf:um_de:SP"]
    assert chamada["impeditivos"] == ["cnae_principal:comeca_com:99"]


def test_tipo_de_negocio_vem_da_ultima_preparacao_concluida(cenario):
    unidade, servico = unidade_ganha(cenario)
    cenario.icp("tipo_negocio:um_de:saas", versao=2)
    cenario.preparacao(unidade, "clinica")
    cenario.preparacao(unidade, "saas")
    cenario.preparacao(unidade, "outro", estado="pendente")
    cenario.preparacao(Alvo("establishment", "unidade-9"), "ecommerce")

    chamada = cenario.testar(servico, versao=2)

    assert valores(chamada, unidade) == {"tipo_negocio": ["saas"]}


def test_preparacao_sem_tipo_de_negocio_fica_sem_dado(cenario):
    unidade, servico = unidade_ganha(cenario)
    cenario.icp("tipo_negocio:um_de:saas", versao=2)
    cenario.preparacao(unidade, "saas")
    cenario.preparacao(unidade, None)

    assert valores(cenario.testar(servico, versao=2), unidade) == {"tipo_negocio": []}


@pytest.mark.parametrize(
    ("criterio", "observados", "esperado"),
    [
        ("uf:um_de:SP", ["SP"], True),
        ("uf:um_de:SP", ["RJ"], False),
        ("uf:um_de:SP", [], None),
        ("telefone:presente", ["11 0000-0000"], True),
        ("tipo_negocio:presente", ["saas"], None),
        ("tipo_negocio:um_de:saas", ["saas"], True),
        ("criterio fora da forma", ["SP"], None),
    ],
)
def test_criterio_segue_a_regra_dos_gates(cenario, criterio, observados, esperado):
    servico, _ = enviar(cenario, f"{SO_DO_CATALOGO},,ganho,,")

    atendido = cenario.testar(servico)["atendido"]

    assert atendido(criterio, observados) is esperado


def test_parametros_e_workspace_chegam_a_conta(cenario):
    servico, _ = enviar(cenario, f"{SO_DO_CATALOGO},,ganho,,")

    chamada = cenario.testar(servico)

    assert (chamada["workspace_id"], chamada["minimo_amostra"], chamada["topo"]) == (
        WS,
        2,
        3,
    )
