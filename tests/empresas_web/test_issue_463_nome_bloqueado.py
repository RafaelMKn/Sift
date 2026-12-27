"""O nome da empresa segue a regra de contato bloqueado nas listas (#463). Só dados sintéticos."""

import sys

import pytest
from base_sintetica import company
from base_sintetica import unidade as alvo_unidade
from fastapi.testclient import TestClient
from test_listas_empresa_do_lead import (
    BLOQUEIOS,
    LISTA,
    Mundo,
    Situacao,
    app_das_listas,
    bloquear,
    cliente,
    criar_lista,
    incluir,
    ler,
    mundo,
)

from raio_x.web.empresas_contatos import TEXTO_BLOQUEADO

pytestmark = pytest.mark.integracao

__all__ = ["cliente", "mundo"]

# Fictícios: o prefixo 555 não é distribuído e o domínio é reservado.
TELEFONE_NO_NOME = "(11) 5555-0463"
NOME = f"Marcador Exemplo {TELEFONE_NO_NOME}"
DOMINIO = "example.net"


@pytest.fixture
def com_contato_no_nome(base, cliente, mundo):
    dona = base.empresa(NOME)
    filial = base.unidade(dona)
    mundo.donas[filial] = dona
    incluir(cliente, company(dona), alvo_unidade(filial))
    return dona, filial


def nomes(cliente, caminho, chave="itens"):
    return {x["nome"]["valor"] for x in ler(cliente, caminho, chave).values()}


@pytest.mark.parametrize(
    ("caminho", "chave"),
    [
        ("pesquisa", "itens"),
        ("historico", "itens"),
        ("acionaveis", "acionaveis"),
    ],
)
def test_issue_463_nome_com_telefone_bloqueado_sai_oculto(
    cliente, com_contato_no_nome, caminho, chave
):
    assert nomes(cliente, caminho, chave) == {NOME}  # sem bloqueio, sai

    bloquear(cliente, "telefone", TELEFONE_NO_NOME)

    assert nomes(cliente, caminho, chave) == {TEXTO_BLOQUEADO}
    assert TELEFONE_NO_NOME not in cliente.get(f"{LISTA}/{caminho}").text


@pytest.mark.parametrize("caminho", ["pesquisa", "historico"])
def test_issue_463_nome_da_empresa_bloqueada_com_contato_sai_oculto(
    cliente, com_contato_no_nome, caminho
):
    dona, _ = com_contato_no_nome

    bloquear(cliente, "company", dona)

    assert nomes(cliente, caminho) == {TEXTO_BLOQUEADO}


def test_issue_463_nome_oculto_no_filtro_dos_acionaveis_nao_e_achado_pelo_conteudo(
    cliente, com_contato_no_nome
):
    def achados(q):
        resposta = cliente.get(f"{LISTA}/acionaveis", params={"q": q})
        return [x["empresa"]["nome"]["valor"] for x in resposta.json()["acionaveis"]]

    assert achados("Marcador Exemplo") == [NOME, NOME]

    bloquear(cliente, "telefone", TELEFONE_NO_NOME)

    assert achados("Marcador Exemplo") == []
    assert achados("5555 0463") == []


def test_issue_463_nome_na_resposta_e_na_pagina_de_bloqueios(
    cliente, com_contato_no_nome
):
    dona, filial = com_contato_no_nome

    def da_pagina():
        itens = cliente.get(BLOQUEIOS).json()["itens"]
        return {x["empresa"]["nome"]["valor"] for x in itens if x["empresa"]}

    criado = bloquear(cliente, "establishment", filial)
    assert criado["empresa"]["nome"]["valor"] == TEXTO_BLOQUEADO
    assert da_pagina() == {TEXTO_BLOQUEADO}

    desfeito = cliente.post(f"{BLOQUEIOS}/{criado['bloqueio_id']}/desfazer").json()

    assert desfeito["empresa"]["nome"]["valor"] == NOME  # sem bloqueio ativo, sai
    assert da_pagina() == {NOME}


class MundoDoBanco(Mundo):
    """Os contatos e os domínios vêm do banco, como na instalação."""

    def ligar(self, _armazenamento):
        return lambda *_: Situacao(), None


def test_issue_463_nome_usa_o_dominio_da_empresa(tmp_path, base):
    dona = base.empresa(NOME)
    base.ler(company(dona), dominio=DOMINIO, municipio_nome="Marcador Norte")
    with TestClient(app_das_listas(tmp_path, MundoDoBanco())) as c:
        criar_lista(c)
        incluir(c, company(dona))
        assert nomes(c, "pesquisa") == {NOME}

        bloquear(c, "dominio", DOMINIO)

        assert nomes(c, "pesquisa") == {TEXTO_BLOQUEADO}


@pytest.mark.parametrize("caminho", ["pesquisa", "historico"])
def test_issue_463_nome_sem_contato_continua_visivel_na_empresa_bloqueada(
    base, cliente, mundo, caminho
):
    dona = base.empresa("Marcador Exemplo 2012")
    incluir(cliente, company(dona))

    bloquear(cliente, "company", dona)

    assert nomes(cliente, caminho) == {"Marcador Exemplo 2012"}


@pytest.mark.parametrize(
    ("caminho", "chave"),
    [
        ("pesquisa", "itens"),
        ("historico", "itens"),
        ("acionaveis", "acionaveis"),
    ],
)
def test_issue_463_nome_que_nao_se_decodifica_nao_derruba_a_lista(
    base, cliente, mundo, caminho, chave
):
    nome = "Loja &#" + "9" * (sys.get_int_max_str_digits() + 1) + "; modelo"
    incluir(cliente, company(base.empresa(nome)))
    assert nomes(cliente, caminho, chave) == {nome}  # sem bloqueio, sai

    bloquear(cliente, "telefone", TELEFONE_NO_NOME)

    assert nomes(cliente, caminho, chave) == {TEXTO_BLOQUEADO}
