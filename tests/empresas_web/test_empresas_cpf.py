"""Privacidade da base (#313) pela API com o banco sintético do aplicativo."""

import json

import pytest
from base_sintetica import (
    CNPJ_MATRIZ,
    CNPJ_RAIZ,
    CPF_SINTETICO,
    MASCARA,
    company,
    unidade,
)

pytestmark = pytest.mark.integracao
CPF = CPF_SINTETICO.replace(".", "\u200b").replace("-", "–")


def _get(cliente, caminho="", **params):
    resposta = cliente.get(f"/api/empresas{caminho}", params=params)
    assert resposta.status_code == 200
    assert CPF not in resposta.text
    return resposta.json()


def test_issue_313_busca_e_opcoes_sem_eco(base, cliente, caplog):
    id_ = base.empresa(f"Oficina {CPF}", cnpj_raiz=CNPJ_RAIZ)
    base.unidade(id_, cnpj_completo=CNPJ_MATRIZ)
    base.empresas.registrar_alias(base.ws, company(id_), f"Loja {CPF}", "nome_fantasia")
    base.ler(company(id_), municipio=f"Cidade {CPF}", nome_fantasia=CPF)
    for q in (CPF, "12345678901", "123", "456"):
        assert _get(cliente, q=q)["total"] == 0
    for q in ("Oficina", "Loja", CNPJ_RAIZ, CNPJ_MATRIZ):
        pagina = _get(cliente, q=q)
        assert [x["nome"]["valor"] for x in pagina["itens"]] == [f"Oficina {MASCARA}"]
        assert pagina["opcoes"]["municipios"] == [f"Cidade {MASCARA}"]
    assert _get(cliente, municipio=f"Cidade {CPF}")["total"] == 0
    detalhe = _get(cliente, f"/{id_}")
    assert detalhe["apelidos"][0]["nome"] == f"Loja {MASCARA}"
    assert detalhe["nome_fantasia"]["leituras"][0]["valor"] == MASCARA
    erro = cliente.get("/api/empresas", params={"apos": CPF})
    assert erro.status_code == 422
    assert erro.json()["detail"]["codigo"] == "cursor_invalido"
    assert CPF not in erro.text + caplog.text


@pytest.mark.parametrize(
    "campo", ["nome", "razao_social", "pre_mascarado", "nome_fantasia", "nenhum"]
)
def test_issue_313_endereco_das_unidades(base, cliente, campo):
    nome = {"nome": CPF, "pre_mascarado": MASCARA}.get(campo, "24 Horas")
    id_ = base.empresa(f"Oficina {nome}")
    local = base.unidade(id_, endereco="Rua Reservada")
    base.unidade(id_, endereco="Rua Particular")
    base.ler(unidade(local), endereco="Rua Divergente", municipio="Cidade", uf="SP")
    if campo in ("razao_social", "nome_fantasia"):
        base.ler(company(id_), **{campo: f"Titular {CPF}"})
    detalhe = _get(cliente, f"/{id_}")
    assert detalhe["municipio"]["leituras"][0]["valor"] == "Cidade"
    assert detalhe["uf"]["leituras"][0]["valor"] == "SP"
    ocultar = campo in ("nome", "razao_social", "pre_mascarado")
    assert len(detalhe["unidades"]) == 2
    if ocultar:
        assert all(
            u["endereco"] == {"estado": "ausente", "leituras": []}
            for u in detalhe["unidades"]
        )
    for rua in ("Rua Reservada", "Rua Particular", "Rua Divergente"):
        assert (rua in json.dumps(detalhe)) is not ocultar


def test_issue_313_textos_livres_incluindo_metadados(base, cliente):
    id_ = base.empresa("Oficina")
    local = base.unidade(id_, endereco=f"Rua {CPF}")
    base.ler(
        unidade(local),
        f"https://example.com/{CPF}",
        dominio="example12345678901.com",
        email=f"loja{CPF}@example.com",
        telefone=f"CPF: {CPF}",
        perfil_social=f"perfil-{CPF}",
        canal_de_atendimento=CPF,
    )
    detalhe = _get(cliente, f"/{id_}")
    assert (
        detalhe["unidades"][0]["endereco"]["leituras"][0]["valor"] == f"Rua {MASCARA}"
    )
    assert detalhe["recursos"][0]["valor"] == f"example{MASCARA}.com"
    assert len(detalhe["contatos"]) == 4
    for contato in detalhe["contatos"]:
        assert MASCARA in contato["leitura"]["valor"]
        assert MASCARA in contato["leitura"]["fonte"]


@pytest.mark.parametrize("modelo", ["{}", "CPF: {}", "({})", "documento"])
def test_issue_313_excecao_apenas_para_telefone_comercial(base, cliente, modelo):
    from test_catalogo_rfb_cpf import _dv, _pontuado

    corpo = "119000313"
    numero = corpo + _dv(corpo) + _dv(corpo + _dv(corpo))
    telefone = _pontuado(numero) if modelo == "documento" else modelo.format(numero)
    id_ = base.empresa(f"Loja {numero}")
    base.ler(company(id_), telefone=telefone)
    detalhe = _get(cliente, f"/{id_}")
    assert detalhe["nome"]["valor"] == f"Loja {MASCARA}"
    contato = detalhe["contatos"][0]["leitura"]["valor"]
    if modelo == "{}":
        assert contato == numero
    else:
        assert MASCARA in contato
