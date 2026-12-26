"""GET /api/empresas/{id} (#322): identidade, unidades, apelidos, recursos, contatos e o estado de cada valor."""

import json
from urllib.parse import quote

import pytest
from base_sintetica import (
    CNPJ_FILIAL,
    CNPJ_MATRIZ,
    CNPJ_RAIZ,
    CPF_SINTETICO,
    MASCARA,
    OUTRO_WS,
    POLITICA_RESTRITA,
    Base,
    company,
    unidade,
)

pytestmark = pytest.mark.integracao


def obter(cliente, id_):
    r = cliente.get(f"/api/empresas/{id_}")
    assert r.status_code == 200, r.text
    return r.json()


def valores(campo):
    return [x["valor"] for x in campo["leituras"]]


def test_identidade_traz_so_o_que_esta_gravado(base, cliente):
    id_ = base.empresa("Só Nome Exemplo")
    corpo = obter(cliente, id_)
    assert corpo["nome"]["valor"] == "Só Nome Exemplo"
    for campo in (
        "cnpj_raiz",
        "uf",
        "municipio",
        "situacao",
        "razao_social",
        "nome_fantasia",
        "cnae_principal",
    ):
        assert corpo[campo] == {"estado": "ausente", "leituras": []}
    for lista in ("unidades", "apelidos", "recursos", "contatos", "origens"):
        assert corpo[lista] == []


def test_identidade_completa_com_fonte_e_data_em_cada_valor(base, cliente):
    id_ = base.empresa("Completa Exemplo", cnpj_raiz=CNPJ_RAIZ)
    matriz = base.unidade(id_, cnpj_completo=CNPJ_MATRIZ, endereco="Rua Exemplo, 10")
    base.unidade(id_, cnpj_completo=CNPJ_FILIAL)
    base.empresas.registrar_alias(
        base.ws, unidade(matriz), "Filial Fantasia", "nome_fantasia"
    )
    base.ler(unidade(matriz), cnpj=CNPJ_MATRIZ, uf="SP", cnae_principal="4781400")
    base.ler(
        unidade(matriz), "https://www.example.com/contato", telefone="(11) 5555-0101"
    )
    base.ler(company(id_), email="contato@example.com")
    corpo = obter(cliente, id_)
    um, dois = corpo["unidades"]
    assert (valores(um["cnpj"]), um["cnpj"]["leituras"][0]["fonte"]) == (
        [CNPJ_MATRIZ],
        "rfb",
    )
    assert um["endereco"]["leituras"][0] | {"gravado_em": ""} == {
        "valor": "Rua Exemplo, 10",
        "fonte": None,
        "lido_em": None,
        "gravado_em": "",
        "desatualizada": False,
    }
    assert valores(dois["cnpj"]) == [CNPJ_FILIAL]
    assert dois["uf"]["estado"] == "ausente"
    assert valores(corpo["uf"]) == ["SP"]
    assert valores(corpo["cnae_principal"]) == ["4781400"]
    assert [
        (x["nome"], x["origem"], x["establishment_id"]) for x in corpo["apelidos"]
    ] == [("Filial Fantasia", "nome_fantasia", matriz)]
    assert [
        (
            x["campo"],
            x["leitura"]["valor"],
            x["leitura"]["fonte"],
            x["establishment_id"],
        )
        for x in corpo["contatos"]
    ] == [
        ("telefone", "(11) 5555-0101", "https://www.example.com/contato", matriz),
        ("email", "contato@example.com", "rfb", None),
    ]
    # O mesmo domínio em três ocorrências é um recurso só.
    assert [(x["tipo"], x["valor"]) for x in corpo["recursos"]] == [
        ("dominio", "example.com")
    ]
    assert corpo["recursos"][0]["lido_em"]
    assert corpo["origens"] == ["rfb", "site"]


def test_razao_social_lida_na_unidade_aparece_na_empresa_e_da_fonte_ao_nome(
    base, cliente
):
    id_ = base.empresa("Razão Exemplo")
    local = base.unidade(id_, cnpj_completo=CNPJ_MATRIZ)
    base.ler(unidade(local), razao_social="RAZAO EXEMPLO")
    corpo = obter(cliente, id_)
    assert valores(corpo["razao_social"]) == ["RAZAO EXEMPLO"]
    assert (corpo["nome"]["valor"], corpo["nome"]["fonte"]) == ("Razão Exemplo", "rfb")
    outra = base.empresa("Nome Diferente Exemplo")
    base.ler(company(outra), razao_social="OUTRA RAZAO EXEMPLO")
    assert obter(cliente, outra)["nome"]["fonte"] is None  # par oposto


def test_recurso_e_contato_de_outra_empresa_nao_aparecem(base, cliente):
    a, b = base.empresa("Uma Exemplo"), base.empresa("Outra Exemplo")
    base.ler(company(a), email="a@example.com", dominio="example.com")
    base.ler(company(b), email="b@example.com", dominio="example.org")
    base.ler(None, email="sem-alvo@example.net", dominio="example.net")
    texto = json.dumps(obter(cliente, a))
    assert "a@example.com" in texto
    for alheio in ("b@example.com", "example.org", "example.net"):
        assert alheio not in texto


def test_outro_workspace_recebe_o_mesmo_404_de_uma_empresa_que_nao_existe(
    base, cliente, tmp_path
):
    minha = base.empresa("Minha Exemplo")
    with Base(tmp_path / "saida", ws=OUTRO_WS) as alheia:
        id_ = alheia.empresa("Alheia Exemplo", id_="id-alheio")
    r = cliente.get(f"/api/empresas/{id_}")
    inexistente = cliente.get("/api/empresas/nao-existe")
    assert r.status_code == inexistente.status_code == 404
    assert r.json() == inexistente.json()
    assert r.json()["detail"]["codigo"] == "empresa_inexistente"
    assert "Alheia" not in r.text
    assert "id-alheio" not in r.text
    assert obter(cliente, minha)["company_id"] == minha  # par oposto


@pytest.mark.parametrize(
    "contato", ["contato@example.com", "(11) 5555-0101", "+551155550101"]
)
def test_contato_no_lugar_do_id_recebe_o_404_fixo_que_nao_o_repete(
    base, cliente, contato
):
    id_ = base.empresa("Contato Exemplo")
    base.ler(company(id_), email="contato@example.com", telefone="(11) 5555-0101")
    r = cliente.get(f"/api/empresas/{quote(contato, safe='')}")
    assert r.status_code == 404
    assert r.json() == {
        "detail": {
            "codigo": "empresa_inexistente",
            "mensagem": "Empresa não encontrada.",
        }
    }
    # Par oposto: pelo id a página abre, e os contatos vêm no corpo.
    assert len(obter(cliente, id_)["contatos"]) == 2


def test_o_caminho_das_rotas_so_leva_o_id_da_empresa(cliente):
    rotas = {
        caminho: [
            p["name"]
            for p in next(iter(rota.values()))["parameters"]
            if p["in"] == "path"
        ]
        for caminho, rota in cliente.app.openapi()["paths"].items()
        if caminho.startswith("/api/empresas")
    }
    assert rotas == {
        "/api/empresas": [],
        "/api/empresas/{company_id}": ["company_id"],
        "/api/empresas/{company_id}/dossie": ["company_id"],
        "/api/empresas/{company_id}/oportunidades/{oportunidade_id}/briefing": [
            "company_id",
            "oportunidade_id",
        ],
    }


def test_o_workspace_do_pedido_e_ignorado(base, cliente, tmp_path):
    with Base(tmp_path / "saida", ws=OUTRO_WS) as alheia:
        id_ = alheia.empresa("Alheia Exemplo")
    r = cliente.get(
        f"/api/empresas/{id_}",
        params={"workspace_id": OUTRO_WS, "workspace": OUTRO_WS},
        headers={"X-Workspace": OUTRO_WS},
    )
    assert r.status_code == 404


def test_o_mesmo_id_em_dois_workspaces_devolve_so_o_do_servidor(
    base, cliente, tmp_path
):
    base.empresa("Minha Exemplo", id_="mesmo-id")
    with Base(tmp_path / "saida", ws=OUTRO_WS) as alheia:
        alheia.empresa("Alheia Exemplo", id_="mesmo-id")
        alheia.unidade("mesmo-id", cnpj_completo=CNPJ_MATRIZ)
        alheia.ler(
            company("mesmo-id"), email="alheio@example.org", dominio="example.net"
        )
        alheia.empresas.registrar_alias(
            alheia.ws, company("mesmo-id"), "Apelido Alheio", "nome_fantasia"
        )
    for termo, total in (("Apelido Alheio", 0), ("Minha Exemplo", 1)):
        busca = cliente.get("/api/empresas", params={"q": termo}).json()
        assert busca["total"] == total, termo
    corpo = obter(cliente, "mesmo-id")
    assert corpo["nome"]["valor"] == "Minha Exemplo"
    assert (corpo["unidades"], corpo["contatos"]) == ([], [])
    assert (corpo["apelidos"], corpo["recursos"]) == ([], [])


def test_nome_com_cpf_sai_mascarado_em_todos_os_nomes(base, cliente):
    nome = f"Fulana Exemplo {CPF_SINTETICO}"
    id_ = base.empresa(nome)
    base.empresas.registrar_alias(base.ws, company(id_), nome, "razao_social")
    base.ler(company(id_), razao_social=nome, nome_fantasia=f"Loja {CPF_SINTETICO}")
    r = cliente.get(f"/api/empresas/{id_}")
    corpo = r.json()
    mascarado = f"Fulana Exemplo {MASCARA}"
    assert corpo["nome"]["valor"] == corpo["apelidos"][0]["nome"] == mascarado
    assert valores(corpo["razao_social"]) == [mascarado]
    assert valores(corpo["nome_fantasia"]) == [f"Loja {MASCARA}"]
    assert CPF_SINTETICO not in r.text


def test_telefone_com_onze_digitos_nao_e_mascarado(base, cliente):
    id_ = base.empresa("Telefone Exemplo")
    base.ler(company(id_), telefone="11955550101")
    assert obter(cliente, id_)["contatos"][0]["leitura"]["valor"] == "11955550101"


# ---------------------------------------------------------------------- estado de cada valor
def test_fontes_que_divergem_dao_conflito_e_as_que_concordam_nao(base, cliente):
    diverge, concorda = (
        base.empresa("Diverge Exemplo"),
        base.empresa("Concorda Exemplo"),
    )
    base.ler(company(diverge), "rfb", ha_dias=2, municipio_nome="Campinas")
    base.ler(company(diverge), "osm", ha_dias=1, municipio_nome="Santos")
    base.ler(company(concorda), "rfb", ha_dias=2, municipio_nome="Niterói")
    base.ler(company(concorda), "osm", ha_dias=1, municipio_nome="NITEROI")
    municipio = obter(cliente, diverge)["municipio"]
    assert municipio["estado"] == "conflitante"
    assert [(x["valor"], x["fonte"]) for x in municipio["leituras"]] == [
        ("Santos", "osm"),
        ("Campinas", "rfb"),
    ]
    municipio = obter(cliente, concorda)["municipio"]
    assert (municipio["estado"], valores(municipio)) == ("presente", ["NITEROI"])


def test_leitura_nova_da_mesma_fonte_substitui_a_antiga_sem_conflito(base, cliente):
    id_ = base.empresa("Releitura Exemplo")
    base.ler(company(id_), "rfb", ha_dias=5, situacao_cadastral="ativa")
    base.ler(company(id_), "rfb", ha_dias=1, situacao_cadastral="baixada")
    situacao = obter(cliente, id_)["situacao"]
    assert (situacao["estado"], valores(situacao)) == ("presente", ["baixada"])
    # E o filtro acompanha o que a tela mostra.
    assert (
        cliente.get("/api/empresas", params={"situacao": "ativa"}).json()["total"] == 0
    )
    assert (
        cliente.get("/api/empresas", params={"situacao": "baixada"}).json()["total"]
        == 1
    )


def test_duas_leituras_do_mesmo_instante_e_fonte_que_divergem_sao_conflito(
    base, cliente
):
    id_ = base.empresa("Empate Exemplo")
    base.ler(company(id_), "rfb", uf="SP")
    base.ler(company(id_), "rfb", uf="RJ")
    assert obter(cliente, id_)["uf"]["estado"] == "conflitante"


def test_unidades_em_estados_diferentes_nao_sao_conflito(base, cliente):
    id_ = base.empresa("Duas Unidades Exemplo")
    for uf in ("SP", "RJ"):
        base.ler(unidade(base.unidade(id_)), uf=uf)
    corpo = obter(cliente, id_)
    assert corpo["uf"]["estado"] == "presente"
    assert sorted(valores(corpo["uf"])) == ["RJ", "SP"]


@pytest.mark.parametrize(
    ("campo", "resposta", "prazo"),
    [("uf", "uf", 45), ("situacao_cadastral", "situacao", 45)],
)
def test_o_prazo_de_frescor_vale_ate_o_ultimo_dia(
    base, cliente, campo, resposta, prazo
):
    """No limite ainda vale; um dia depois, `desatualizado`, com o valor e a data preservados."""
    no_limite, passou = base.empresa("Limite Exemplo"), base.empresa("Passou Exemplo")
    valor = {"uf": "SP", "situacao_cadastral": "ativa"}[campo]
    base.ler(company(no_limite), ha_dias=prazo, **{campo: valor})
    base.ler(company(passou), ha_dias=prazo + 1, **{campo: valor})
    assert obter(cliente, no_limite)[resposta]["estado"] == "presente"
    vencido = obter(cliente, passou)[resposta]
    assert (vencido["estado"], valores(vencido)) == ("desatualizado", [valor])
    assert vencido["leituras"][0]["lido_em"]


def test_contato_lido_numa_pagina_tambem_vence(base, cliente):
    id_ = base.empresa("Contato Exemplo")
    pagina = "https://www.example.com/"
    base.ler(company(id_), pagina, ha_dias=15, email="velho@example.com")
    base.ler(company(id_), pagina, ha_dias=14, telefone="(11) 5555-0101")
    estados = {x["campo"]: x["estado"] for x in obter(cliente, id_)["contatos"]}
    assert estados == {"email": "desatualizado", "telefone": "presente"}


def test_leitura_com_data_adiante_do_relogio_nao_quebra_nem_vence(base, cliente):
    id_ = base.empresa("Adiantada Exemplo")
    base.ler(company(id_), ha_dias=-1, uf="SP")
    assert obter(cliente, id_)["uf"]["estado"] == "presente"


def test_o_mesmo_contato_em_duas_leituras_aparece_uma_vez_com_a_data_mais_recente(
    base, cliente
):
    id_ = base.empresa("Repetido Exemplo")
    base.ler(company(id_), ha_dias=3, telefone="(11) 5555-0101")
    recente = base.ler(company(id_), "osm", ha_dias=1, telefone="1155550101")
    base.ler(company(id_), ha_dias=1, telefone="(11) 5555-0102")
    contatos = obter(cliente, id_)["contatos"]
    assert sorted(x["leitura"]["valor"] for x in contatos) == [
        "(11) 5555-0102",
        "1155550101",
    ]
    repetido = next(x for x in contatos if x["leitura"]["valor"] == "1155550101")
    assert repetido["leitura"]["lido_em"] == recente.capturado_em


def test_contato_restrito_sai_sem_o_valor_e_o_livre_sai_inteiro(base, cliente):
    id_ = base.empresa("Contato Restrito Exemplo")
    base.ler(company(id_), email="livre@example.com")
    snapshot = base.ler(
        company(id_), "osm", politica=POLITICA_RESTRITA, email="restrito@example.com"
    )
    base.marcar_restrita(snapshot)
    r = cliente.get(f"/api/empresas/{id_}")
    assert "restrito@example.com" not in r.text
    assert [(x["estado"], x["leitura"]["valor"]) for x in r.json()["contatos"]] == [
        ("presente", "livre@example.com"),
        ("restrito", None),
    ]


def test_valor_livre_vale_quando_outra_fonte_e_restrita(base, cliente):
    id_ = base.empresa("Mista Exemplo")
    base.ler(company(id_), "rfb", uf="SP")
    base.marcar_restrita(
        base.ler(company(id_), "osm", politica=POLITICA_RESTRITA, uf="RJ")
    )
    uf = obter(cliente, id_)["uf"]
    assert (uf["estado"], valores(uf)) == ("presente", ["SP"])


def test_endereco_da_unidade_que_diverge_da_leitura_mostra_os_dois(base, cliente):
    id_ = base.empresa("Endereço Exemplo")
    local = base.unidade(id_, endereco="Rua Exemplo, 10")
    base.ler(unidade(local), endereco="Avenida Exemplo, 20")
    endereco = obter(cliente, id_)["unidades"][0]["endereco"]
    assert endereco["estado"] == "conflitante"
    assert valores(endereco) == ["Avenida Exemplo, 20", "Rua Exemplo, 10"]


def test_sem_nome_do_municipio_sai_o_codigo_e_com_nome_sai_o_nome(base, cliente):
    so_codigo, os_dois = base.empresa("Código Exemplo"), base.empresa("Nome Exemplo")
    base.ler(company(so_codigo), municipio_codigo="6001")
    base.ler(company(os_dois), municipio_codigo="6001", municipio_nome="Niterói")
    assert valores(obter(cliente, so_codigo)["municipio"]) == ["6001"]
    assert valores(obter(cliente, os_dois)["municipio"]) == ["Niterói"]
