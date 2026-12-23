"""Bloqueio de contato (#317). Só dados sintéticos: domínios reservados e números fictícios."""

import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from raio_x.empresas import Alvo
from raio_x.listas import (
    Bloqueio,
    CodigoDeRecusa,
    ContatosDoAlvo,
    ListaRecusada,
    MotivoDoBloqueio,
    TipoDeBloqueio,
    desfazer_bloqueio,
    registrar_bloqueio,
    tipos_bloqueados,
)

WS = "ws-sintetico"
EM = datetime(2026, 1, 10, tzinfo=UTC)
UM_DIA = timedelta(days=1)
EMPRESA = Alvo("company", "empresa-1")
FILIAL = Alvo("establishment", "filial-1")


def bloqueio(tipo: TipoDeBloqueio, valor: str, ident: str = "b-1") -> Bloqueio:
    motivo = MotivoDoBloqueio.PEDIDO_DO_CONTATO
    return Bloqueio(WS, ident, tipo, valor, motivo, EM)


def tipos(b: Bloqueio, alvo: Alvo = EMPRESA, company_id=None, **contatos):
    return tipos_bloqueados(
        (b,), WS, alvo, company_id=company_id, contatos=ContatosDoAlvo(**contatos)
    )


TELEFONE = "(11) 90000-0000"


@pytest.mark.parametrize("bloqueado", [TELEFONE, "+55 11 90000-0000", "5511900000000"])
@pytest.mark.parametrize(
    "contato",
    [
        "11900000000",
        "11.90000.0000",
        "+55 (11) 90000-0000",
        "5511900000000",
        "011 90000-0000",
        "+55 011 90000-0000",
    ],
)
def test_issue_317_telefone_bate_com_e_sem_mascara(bloqueado, contato):
    b = bloqueio(TipoDeBloqueio.TELEFONE, bloqueado)
    assert tipos(b, telefones=(contato,)) == (TipoDeBloqueio.TELEFONE,)


@pytest.mark.parametrize(
    "parecido",
    ["11900000001", "21900000000", "1190000000", "+1 119 000 000 00", "0800 000 0000"],
)
def test_issue_317_telefone_parecido_nao_bate(parecido):
    b = bloqueio(TipoDeBloqueio.TELEFONE, TELEFONE)
    assert tipos(b, telefones=(parecido,)) == ()


@pytest.mark.parametrize(
    ("bloqueado", "contato"),
    [
        ("0800 000 0000", "08000000000"),
        ("+55 0800 000 0000", "0800-000-0000"),
        ("+1 202 555 0100", "12025550100"),
        ("12025550100", "+1 (202) 555-0100"),
    ],
)
def test_issue_317_0800_e_internacional_batem(bloqueado, contato):
    b = bloqueio(TipoDeBloqueio.TELEFONE, bloqueado)
    assert tipos(b, telefones=(contato,)) == (TipoDeBloqueio.TELEFONE,)


def test_issue_317_email_sem_diferenca_de_maiusculas():
    b = bloqueio(TipoDeBloqueio.EMAIL, " Contato@Loja.Example.COM ")
    assert tipos(b, emails=("contato@loja.example.com",)) == (TipoDeBloqueio.EMAIL,)


@pytest.mark.parametrize(
    "parecido",
    [
        "contatos@loja.example.com",
        "con.tato@loja.example.com",
        "contato@example.com",
        "contato+x@loja.example.com",
        "contato@loja.example.net",
    ],
)
def test_issue_317_email_parecido_nao_bate(parecido):
    b = bloqueio(TipoDeBloqueio.EMAIL, "contato@loja.example.com")
    assert tipos(b, emails=(parecido,)) == ()


@pytest.mark.parametrize(
    "contato",
    [
        {"dominios": ("www.example.com",)},
        {"dominios": ("EXAMPLE.COM.",)},
        {"dominios": ("loja.example.com",)},
        {"emails": ("alguem@loja.example.com",)},
    ],
)
def test_issue_317_dominio_bate_com_www_subdominio_e_email(contato):
    b = bloqueio(TipoDeBloqueio.DOMINIO, "www.Example.com")
    assert TipoDeBloqueio.DOMINIO in tipos(b, **contato)


@pytest.mark.parametrize("parecido", ["example.net", "example.org", "example.com.br"])
def test_issue_317_dominio_parecido_nao_bate(parecido):
    b = bloqueio(TipoDeBloqueio.DOMINIO, "example.com")
    assert tipos(b, dominios=(parecido,), emails=(f"x@{parecido}",)) == ()


@pytest.mark.parametrize(
    ("tipo", "valor", "alvo", "company_id", "pega"),
    [
        ("company", "empresa-1", EMPRESA, None, True),
        ("company", "empresa-1", FILIAL, "empresa-1", True),
        ("company", "empresa-1", Alvo("establishment", "filial-2"), "empresa-1", True),
        ("company", "empresa-2", FILIAL, "empresa-1", False),
        ("establishment", "filial-1", FILIAL, "empresa-1", True),
        (
            "establishment",
            "filial-1",
            Alvo("establishment", "filial-2"),
            "empresa-1",
            False,
        ),
        ("establishment", "filial-1", EMPRESA, None, False),
        # Ids iguais em tipos diferentes não se confundem.
        ("establishment", "empresa-1", EMPRESA, None, False),
        ("company", "filial-1", FILIAL, "empresa-1", False),
    ],
)
def test_issue_317_empresa_pega_filiais_e_filial_nao_pega_as_outras(
    tipo, valor, alvo, company_id, pega
):
    b = bloqueio(TipoDeBloqueio(tipo), valor)
    assert bool(tipos(b, alvo, company_id)) is pega


def test_issue_317_desfeito_deixa_de_valer_e_continua_registrado():
    b = bloqueio(TipoDeBloqueio.TELEFONE, TELEFONE)
    desfeito = desfazer_bloqueio(b, em=EM + UM_DIA)
    assert tipos(desfeito, telefones=(TELEFONE,)) == ()
    assert desfeito.desfeito_em == EM + UM_DIA
    assert (desfeito.bloqueio_id, desfeito.valor) == (b.bloqueio_id, b.valor)
    assert desfazer_bloqueio(desfeito, em=EM + 2 * UM_DIA) is desfeito
    assert tipos(b, telefones=(TELEFONE,)) == (TipoDeBloqueio.TELEFONE,)


def test_issue_317_repetir_nao_duplica_e_id_reaproveitado_e_recusado():
    b = bloqueio(TipoDeBloqueio.EMAIL, "a@example.com")
    lista = registrar_bloqueio((), b)
    assert registrar_bloqueio(lista, b) is lista
    igual = bloqueio(TipoDeBloqueio.EMAIL, "A@EXAMPLE.COM", "b-2")
    assert registrar_bloqueio(lista, igual) == lista
    with pytest.raises(ListaRecusada) as erro:
        registrar_bloqueio(lista, bloqueio(TipoDeBloqueio.EMAIL, "b@example.com"))
    assert erro.value.codigo is CodigoDeRecusa.ID_REPETIDO
    # Depois de desfeito, o mesmo contato pode ser bloqueado de novo.
    desfeitos = (desfazer_bloqueio(b, em=EM),)
    assert len(registrar_bloqueio(desfeitos, igual)) == 2


@pytest.mark.parametrize(
    ("tipo", "valor", "codigo"),
    [
        ("telefone", "90000-0000", CodigoDeRecusa.TELEFONE_INVALIDO),
        ("telefone", "segredo", CodigoDeRecusa.TELEFONE_INVALIDO),
        ("telefone", "11900000000 ramal 2", CodigoDeRecusa.TELEFONE_INVALIDO),
        ("telefone", "", CodigoDeRecusa.TELEFONE_INVALIDO),
        ("email", "segredo", CodigoDeRecusa.EMAIL_INVALIDO),
        ("email", "segredo@@example.com", CodigoDeRecusa.EMAIL_INVALIDO),
        ("email", "segredo alguem@example.com", CodigoDeRecusa.EMAIL_INVALIDO),
        ("email", "segredo@localhost", CodigoDeRecusa.EMAIL_INVALIDO),
        ("dominio", "https://segredo.example.com/x", CodigoDeRecusa.DOMINIO_INVALIDO),
        ("dominio", "segredo", CodigoDeRecusa.DOMINIO_INVALIDO),
        ("company", " ", CodigoDeRecusa.ENTRADA_INVALIDA),
        ("establishment", None, CodigoDeRecusa.ENTRADA_INVALIDA),
    ],
)
def test_issue_317_valor_invalido_e_recusado_sem_eco(tipo, valor, codigo):
    with pytest.raises(ListaRecusada) as erro:
        bloqueio(TipoDeBloqueio(tipo), valor)
    assert erro.value.codigo is codigo
    assert "segredo" not in str(erro.value)
    assert erro.value.__cause__ is None


@pytest.mark.parametrize(
    "contatos",
    [{"telefones": ("segredo",)}, {"emails": ("segredo",)}, {"dominios": ("segredo",)}],
)
def test_issue_317_contato_que_nao_normaliza_nao_passa_como_livre(contatos):
    with pytest.raises(ListaRecusada) as erro:
        tipos(bloqueio(TipoDeBloqueio.COMPANY, "outra"), **contatos)
    assert "segredo" not in str(erro.value)


def test_issue_317_filial_sem_a_empresa_e_outro_workspace_sao_recusados():
    b = bloqueio(TipoDeBloqueio.COMPANY, "empresa-1")
    with pytest.raises(ListaRecusada):
        tipos(b, FILIAL)
    with pytest.raises(ListaRecusada):
        tipos(b, EMPRESA, "empresa-2")
    with pytest.raises(ListaRecusada) as erro:
        tipos_bloqueados((replace(b, workspace_id="outro"),), WS, EMPRESA)
    assert erro.value.codigo is CodigoDeRecusa.WORKSPACE_DIVERGENTE


def test_issue_317_valor_nao_aparece_em_repr_resposta_nem_log(caplog):
    caplog.set_level(logging.DEBUG)
    b = bloqueio(TipoDeBloqueio.EMAIL, "segredo@example.com")
    contatos = ContatosDoAlvo(
        dominios=("segredo.example.com",),
        telefones=("11900000000",),
        emails=("segredo@example.com",),
    )
    achados = tipos_bloqueados((b,), WS, EMPRESA, contatos=contatos)
    saida = repr(b) + repr(contatos) + repr(achados) + str(b) + caplog.text
    assert achados == (TipoDeBloqueio.EMAIL,)
    assert "segredo" not in saida and "11900000000" not in saida


def test_issue_317_varios_tipos_saem_em_ordem_fixa():
    lista = (
        bloqueio(TipoDeBloqueio.EMAIL, "a@example.com", "b-1"),
        bloqueio(TipoDeBloqueio.COMPANY, "empresa-1", "b-2"),
    )
    contatos = ContatosDoAlvo(emails=("a@example.com",))
    for ordem in (lista, lista[::-1]):
        achados = tipos_bloqueados(ordem, WS, EMPRESA, contatos=contatos)
        assert achados == (TipoDeBloqueio.COMPANY, TipoDeBloqueio.EMAIL)


def test_issue_317_desfazer_antes_de_criar_e_recusado():
    with pytest.raises(ListaRecusada) as erro:
        desfazer_bloqueio(bloqueio(TipoDeBloqueio.COMPANY, "x"), em=EM - UM_DIA)
    assert erro.value.codigo is CodigoDeRecusa.DATA_INVALIDA
