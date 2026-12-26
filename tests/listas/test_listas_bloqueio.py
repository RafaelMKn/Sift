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


# Cada linha é o mesmo número escrito de vários jeitos; linhas diferentes não batem.
MESMO_NUMERO = [
    [
        TELEFONE,
        "+55 11 90000-0000",
        "0055 11 90000-0000",
        "0 11 90000-0000",
        "0 21 11 90000-0000",
        "+55 0 21 11 90000-0000",
        "55 0 11 90000-0000",
    ],
    [
        "(11) 5550-0100",
        "1155500100",
        "+55 11 5550-0100",
        "551155500100",
        "02111 55500100",
    ],
    ["(55) 5550-0100", "5555500100", "+55 55 5550-0100", "555555500100"],
    # O link de WhatsApp de um celular pode vir sem o nono dígito.
    ["(31) 98000-0000", "+55 31 98000-0000", "(31) 8000-0000", "553180000000"],
    ["0800 000 0000", "800 000 0000", "+55 0800 000 0000", "+55 800 000 0000"],
    # Só o celular ganha o nono dígito: este não é o fixo da segunda linha.
    ["(11) 95550-0100"],
    ["0800 00 0000", "+55 800 00 0000"],
    ["+1 202 555 0100", "+1 (202) 555-0100"],
    ["+351 210 000 000", "+351210000000"],
]


@pytest.mark.parametrize("linha", range(len(MESMO_NUMERO)))
def test_issue_317_o_mesmo_numero_bate_em_todas_as_formas_e_outro_nao(linha):
    for bloqueado in MESMO_NUMERO[linha]:
        b = bloqueio(TipoDeBloqueio.TELEFONE, bloqueado)
        for outra, formas in enumerate(MESMO_NUMERO):
            esperado = (TipoDeBloqueio.TELEFONE,) if outra == linha else ()
            for contato in formas:
                assert tipos(b, telefones=(contato,)) == esperado, (bloqueado, contato)
        # A forma guardada volta igual quando o registro é relido.
        assert replace(b).valor == b.valor


@pytest.mark.parametrize("parecido", ["11900000001", "21900000000", "(11) 5000-0000"])
def test_issue_317_telefone_parecido_nao_bate(parecido):
    b = bloqueio(TipoDeBloqueio.TELEFONE, TELEFONE)
    assert tipos(b, telefones=(parecido,)) == ()


@pytest.mark.parametrize(
    "valor",
    [
        # Sem DDD.
        "90000-0000",
        "5550-0100",
        "+55 90000-0000",
        "+55 5550-0100",
        # Dígitos a mais ou a menos.
        "11 90000-00001",
        "+55 11 90000-00001",
        "11 90000-00",
        # DDD ou começo que não existem no Brasil.
        "10 90000-0000",
        "01 90000-0000",
        "11 80000-0000",
        "11 1550-0100",
        # Internacional sem o `+`, com `00`, com zero no começo e nos limites de tamanho.
        "12025550100",
        "00 1 202 555 0100",
        "00 1 555 555 0100",
        "00 11 90000-0000",
        "351210000000",
        "+0 202 555 0100",
        "+1234567",
        "+1234567890123456",
        "0300 000 0000",
        "4000-0000",
        "0800 000",
        "+",
    ],
)
def test_issue_317_telefone_que_nao_fecha_e_recusado_nos_dois_lados(valor):
    chamadas = (
        lambda: bloqueio(TipoDeBloqueio.TELEFONE, valor),
        lambda: tipos(bloqueio(TipoDeBloqueio.COMPANY, "x"), telefones=(valor,)),
    )
    for chamada in chamadas:
        with pytest.raises(ListaRecusada) as erro:
            chamada()
        assert erro.value.codigo is CodigoDeRecusa.TELEFONE_INVALIDO


@pytest.mark.parametrize("valor", ["+12345678", "+123456789012345"])
def test_issue_317_internacional_nos_limites_de_tamanho_e_aceito(valor):
    b = bloqueio(TipoDeBloqueio.TELEFONE, valor)
    assert tipos(b, telefones=(valor,)) == (TipoDeBloqueio.TELEFONE,)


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
    "invisivel",
    ["\u200b", "\ufeff", "\u00ad", "\u200e", "\u202e", "\x00", "\x7f", "\x1b"],
)
def test_issue_317_email_com_caractere_invisivel_e_recusado(invisivel):
    sujo = f"con{invisivel}tato@example.com"
    chamadas = (
        lambda: bloqueio(TipoDeBloqueio.EMAIL, sujo),
        lambda: bloqueio(TipoDeBloqueio.EMAIL, f"{invisivel}.contato@example.com"),
        lambda: tipos(bloqueio(TipoDeBloqueio.COMPANY, "x"), emails=(sujo,)),
    )
    for chamada in chamadas:
        with pytest.raises(ListaRecusada) as erro:
            chamada()
        assert erro.value.codigo is CodigoDeRecusa.EMAIL_INVALIDO
    limpo = bloqueio(TipoDeBloqueio.EMAIL, "contato@example.com")
    assert tipos(limpo, emails=("contato@example.com",)) == (TipoDeBloqueio.EMAIL,)


@pytest.mark.parametrize("operacao", ["registro", "conferencia"])
@pytest.mark.parametrize(
    "local",
    [
        "\tsegredo",
        " \x1csegredo",
        "\x85segredo",
        "segre\ndo",
        "\u200bsegredo",
        "segre\u200bdo",
        "segredo\u200b",
        "segredo\t",
    ],
)
def test_issue_317_controle_ou_formato_no_email_antes_de_aparar(operacao, local):
    email = f"{local}@example.com"
    original = bloqueio(TipoDeBloqueio.EMAIL, "segredo@example.com")
    with pytest.raises(ListaRecusada) as erro:
        if operacao == "registro":
            registrar_bloqueio((), bloqueio(TipoDeBloqueio.EMAIL, email))
        else:
            tipos(original, emails=(email,))
    assert erro.value.codigo is CodigoDeRecusa.EMAIL_INVALIDO
    saida = str(erro.value) + repr(erro.value)
    assert "segredo" not in saida
    assert "example.com" not in saida


@pytest.mark.parametrize("email", ["segredo@example.com", " segredo@example.com "])
def test_issue_317_email_limpo_ou_com_espacos_nas_margens(email):
    (registrado,) = registrar_bloqueio((), bloqueio(TipoDeBloqueio.EMAIL, email))
    assert registrado.valor == "segredo@example.com"
    assert tipos(registrado, emails=(email,)) == (TipoDeBloqueio.EMAIL,)


def test_issue_317_caractere_invisivel_no_dominio_do_email_some_e_o_endereco_bate():
    b = bloqueio(TipoDeBloqueio.EMAIL, "contato@loja\u200b.example.com")
    assert tipos(b, emails=("contato@loja.example.com",)) == (TipoDeBloqueio.EMAIL,)


@pytest.mark.parametrize("dominio", ["com.br", "COM.BR.", "org.br"])
def test_issue_317_email_em_dominio_que_e_so_sufixo_publico(dominio):
    email = f"contato@{dominio}"
    b = bloqueio(TipoDeBloqueio.EMAIL, email)
    assert tipos(b, emails=(email.lower().rstrip("."),)) == (TipoDeBloqueio.EMAIL,)
    assert tipos(b, emails=(f"outro@{dominio}",)) == ()
    # O domínio que é só sufixo continua sem bloqueio de domínio, e não pega o vizinho.
    with pytest.raises(ListaRecusada) as erro:
        bloqueio(TipoDeBloqueio.DOMINIO, dominio)
    assert erro.value.codigo is CodigoDeRecusa.DOMINIO_INVALIDO
    vizinho = bloqueio(TipoDeBloqueio.DOMINIO, "example.com")
    assert tipos(vizinho, emails=(email, "x@loja.example.com")) == (
        TipoDeBloqueio.DOMINIO,
    )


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
        ("email", "segredo@192.0.2.1", CodigoDeRecusa.EMAIL_INVALIDO),
        ("email", "segredo@-loja.example.com", CodigoDeRecusa.EMAIL_INVALIDO),
        ("email", "segredo@loja..example.com", CodigoDeRecusa.EMAIL_INVALIDO),
        ("email", "segredo@lo_ja.example.com", CodigoDeRecusa.EMAIL_INVALIDO),
        ("email", f"segredo@{'a.' * 126}com", CodigoDeRecusa.EMAIL_INVALIDO),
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


@pytest.mark.parametrize(
    ("campo", "valor"),
    [("tipo", "telefone"), ("tipo", "fax"), ("motivo", "reclamacao"), ("motivo", None)],
)
def test_issue_317_tipo_ou_motivo_fora_da_lista_fechada_e_recusado(campo, valor):
    valido = bloqueio(TipoDeBloqueio.TELEFONE, TELEFONE)
    with pytest.raises(ListaRecusada) as erro:
        replace(valido, **{campo: valor})
    assert erro.value.codigo is CodigoDeRecusa.ENTRADA_INVALIDA
    for motivo in MotivoDoBloqueio:
        assert replace(valido, motivo=motivo).motivo is motivo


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
