"""Gravação de listas, entregas e bloqueios de contato (#320). Só dados sintéticos."""

import logging
import threading
import traceback

import pytest
from listas_gravadas_suporte import (
    EMAIL,
    INICIO,
    INVALIDO,
    LISTA,
    OFERTA,
    TELEFONE,
    TELEFONE_GRAVADO,
    WS_A,
    WS_B,
    Banco,
    alvo,
    chave,
)

from raio_x.empresas import Alvo
from raio_x.erros import ErroSift, ReferenciaInexistente, RegistroImutavel
from raio_x.listas import (
    Chave,
    ContatosDoAlvo,
    LeadList,
    ListaRecusada,
    MotivoDoBloqueio,
    MotivoDoHistorico,
    TipoDeBloqueio,
    bloqueio,
)
from raio_x.listas.servico import LIMITE_MAXIMO

PEDIDO = MotivoDoBloqueio.PEDIDO_DO_CONTATO


def _bloquear(banco, tipo=TipoDeBloqueio.TELEFONE, valor=TELEFONE, ws=WS_A):
    return banco.listas.bloquear(ws, tipo, valor, PEDIDO, autor="Pessoa")


def _com_telefone(banco, numero=1, telefone=TELEFONE):
    banco.contatos[alvo(numero).id] = ContatosDoAlvo(telefones=(telefone,))


# ------------------------------------------------------------------ simultaneidade
def _disputar(banco, pedido):
    """O primeiro para dentro da transação dele e só confirma depois que o segundo, em outra
    conexão, pediu a trava de escrita."""
    segundo_pediu = threading.Event()
    respostas: list[object] = []

    def segundo():
        outro = Banco(banco.pasta, prefixo="outro")
        try:
            outro.arm.tx.set_trace_callback(
                lambda sql: segundo_pediu.set() if sql == "BEGIN IMMEDIATE" else None
            )
            respostas.append(pedido(outro))
        except BaseException as erro:  # noqa: BLE001 — a falha da thread volta ao teste
            respostas.append(erro)
            segundo_pediu.set()
        finally:
            outro.arm.fechar()

    fio = threading.Thread(target=segundo)
    novo_id = banco.listas._novo_id

    def no_meio() -> str:
        fio.start()
        assert segundo_pediu.wait(30)
        return novo_id()

    banco.listas._novo_id = no_meio
    primeira = pedido(banco)
    fio.join(30)
    assert not fio.is_alive()
    return primeira, respostas[0]


def test_issue_320_duas_inclusoes_simultaneas_deixam_uma_linha(banco):
    primeira, segunda = _disputar(banco, lambda b: b.incluir())
    assert primeira == segunda
    assert banco.contar("list_membership") == 1
    assert banco.contar("list_membership_evento") == 1


def test_issue_320_dois_bloqueios_simultaneos_deixam_um_ativo(banco):
    primeira, segunda = _disputar(banco, _bloquear)
    assert primeira == segunda
    assert banco.contar("contact_block") == 1


def test_issue_320_bloqueio_desfeito_aceita_um_novo(banco):
    primeiro = _bloquear(banco)
    desfeito = banco.listas.desfazer(WS_A, primeiro.bloqueio_id, autor="Outra")
    assert not desfeito.ativo
    de_novo = banco.listas.desfazer(WS_A, primeiro.bloqueio_id, autor="Terceira")
    assert de_novo == desfeito
    segundo = _bloquear(banco)
    assert segundo.bloqueio_id != primeiro.bloqueio_id and segundo.ativo
    historico = banco.listas.historico_de_bloqueios(WS_A)
    assert [(h.criado_por, h.desfeito_por) for h in historico] == [
        ("Pessoa", "Outra"),
        ("Pessoa", None),
    ]
    assert historico[0].bloqueio.desfeito_em == desfeito.desfeito_em


# ------------------------------------------------------------------ listas e entrega
def test_issue_320_lista_repetida_nao_muda_e_outra_com_o_mesmo_id_e_recusada(banco):
    igual = LeadList(WS_A, LISTA, OFERTA, "Lista", INICIO)
    assert banco.listas.gravar_lista(igual) is False
    with pytest.raises(RegistroImutavel):
        banco.listas.gravar_lista(LeadList(WS_A, LISTA, OFERTA, "Outra", INICIO))
    assert banco.contar("lead_list") == 2


def test_issue_320_entrada_e_saida_so_acrescentam(banco):
    primeiro = banco.incluir()
    saiu = banco.listas.remover(
        WS_A, LISTA, chave(), motivo=MotivoDoHistorico.RETIRADA_MANUAL
    )
    repetiu = banco.listas.remover(
        WS_A, LISTA, chave(), motivo=MotivoDoHistorico.CORRECAO
    )
    assert repetiu == saiu and not saiu.presente
    assert banco.acionaveis() == []
    voltou = banco.incluir()
    assert voltou.membership_id == primeiro.membership_id and voltou.presente
    lista = banco.listas.obter(WS_A, LISTA)
    assert lista is not None
    assert [e.presente for e in lista.historico] == [True, False, True]
    assert lista.membros == (voltou,)


def test_issue_320_entrega_guarda_a_primeira(banco):
    banco.incluir()
    primeira = banco.listas.registrar_entrega(WS_A, chave())
    assert banco.listas.registrar_entrega(WS_A, chave()) == primeira
    assert banco.contar("delivery_history") == 1
    (lead,) = banco.listas.projetar(WS_A, LISTA).acionaveis
    assert lead.ja_entregue


def test_issue_320_falha_no_meio_nao_deixa_vinculo_sem_evento(banco, monkeypatch):
    def falhar(*_args, **_kwargs):
        raise ErroSift("falha sintética")

    monkeypatch.setattr(banco.arm.listas, "inserir_evento", falhar)
    with pytest.raises(ErroSift):
        banco.incluir()
    assert banco.contar("list_membership") == 0


@pytest.mark.parametrize(
    "operacao",
    [
        lambda b: b.listas.incluir(
            WS_A, "nao-existe", chave(), motivo=MotivoDoHistorico.SELECAO
        ),
        lambda b: b.listas.projetar(WS_A, "nao-existe"),
        lambda b: b.listas.registrar_entrega(WS_A, chave(1, WS_B)),
        lambda b: b.listas.desfazer(WS_A, "nao-existe", autor="Pessoa"),
        lambda b: _bloquear(b, TipoDeBloqueio.COMPANY, alvo(1, WS_B).id),
    ],
)
def test_issue_320_referencia_que_nao_existe_no_workspace_e_recusada(banco, operacao):
    with pytest.raises(ReferenciaInexistente):
        operacao(banco)


@pytest.mark.parametrize("limite", [0, LIMITE_MAXIMO + 1, True])
def test_issue_320_limite_fora_da_faixa_e_recusado(banco, limite):
    with pytest.raises(ListaRecusada):
        banco.listas.projetar(WS_A, LISTA, limite=limite)


def test_issue_320_projecao_e_lida_em_paginas(banco):
    for numero in (3, 1, 2):
        banco.incluir(numero)
    primeira = banco.listas.projetar(WS_A, LISTA, limite=2)
    assert primeira.proxima == chave(2)
    segunda = banco.listas.projetar(WS_A, LISTA, limite=2, depois_de=primeira.proxima)
    assert segunda.proxima is None
    ids = [
        lead.vinculo.chave.alvo.id
        for pagina in (primeira, segunda)
        for lead in pagina.acionaveis
    ]
    assert ids == [alvo(n).id for n in (1, 2, 3)]
    assert banco.listas.projetar(WS_A, LISTA, limite=3).proxima is None


# ------------------------------------------------------------------ projeção
def test_issue_320_mudanca_de_gate_entre_leituras_tira_o_lead(banco):
    banco.incluir()
    assert banco.acionaveis() == [alvo(1).id]
    banco.estados[alvo(1).id] = "stale"
    assert banco.acionaveis() == []


def test_issue_320_qualificacao_e_lida_na_transacao_da_projecao(banco):
    banco.incluir()
    dentro = []
    vigente = banco.listas._vigente

    def espiar(*args):
        dentro.append(banco.arm.tx.in_transaction)
        return vigente(*args)

    banco.listas._vigente = espiar
    banco.acionaveis()
    assert dentro == [True]
    assert not banco.arm.tx.in_transaction


@pytest.mark.parametrize(
    ("tipo", "valor", "contatos"),
    [
        (TipoDeBloqueio.TELEFONE, TELEFONE_GRAVADO, {"telefones": (TELEFONE,)}),
        (TipoDeBloqueio.EMAIL, " Contato@EXAMPLE.com ", {"emails": (EMAIL,)}),
        (TipoDeBloqueio.DOMINIO, "www.example.com", {"emails": (EMAIL,)}),
        (TipoDeBloqueio.COMPANY, alvo(1).id, {}),
    ],
)
def test_issue_320_bloqueio_vale_na_proxima_leitura_pela_forma_normalizada(
    banco, tipo, valor, contatos
):
    banco.incluir(1)
    banco.incluir(2)
    banco.contatos[alvo(1).id] = ContatosDoAlvo(**contatos)
    assert banco.acionaveis() == [alvo(1).id, alvo(2).id]
    novo = _bloquear(banco, tipo, valor)
    assert banco.acionaveis() == [alvo(2).id]
    banco.listas.desfazer(WS_A, novo.bloqueio_id, autor="Pessoa")
    assert banco.acionaveis() == [alvo(1).id, alvo(2).id]


def test_issue_320_dois_workspaces_nao_se_enxergam(banco):
    banco.incluir(1)
    banco.incluir(1, WS_B)
    for ws in (WS_A, WS_B):
        banco.contatos[alvo(1, ws).id] = ContatosDoAlvo(telefones=(TELEFONE,))
    banco.listas.registrar_entrega(WS_A, chave())
    do_a = _bloquear(banco)
    assert banco.acionaveis(WS_A) == []
    assert banco.acionaveis(WS_B) == [alvo(1, WS_B).id]
    (lead,) = banco.listas.projetar(WS_B, LISTA).acionaveis
    assert not lead.ja_entregue
    assert banco.listas.historico_de_bloqueios(WS_B) == ()
    with pytest.raises(ReferenciaInexistente):
        banco.listas.desfazer(WS_B, do_a.bloqueio_id, autor="Pessoa")
    lista = banco.listas.obter(WS_B, LISTA)
    assert lista is not None and [m.workspace_id for m in lista.membros] == [WS_B]


def test_issue_320_contato_que_nao_normaliza_vai_a_parte_sem_o_valor(banco, caplog):
    caplog.set_level(logging.DEBUG)
    for numero in (1, 2, 3):
        banco.incluir(numero)
    _com_telefone(banco, 2, INVALIDO)
    projecao = banco.listas.projetar(WS_A, LISTA)
    assert [x.vinculo.chave.alvo for x in projecao.acionaveis] == [alvo(1), alvo(3)]
    assert [v.chave for v in projecao.nao_conferidos] == [chave(2)]
    assert INVALIDO not in repr(projecao) + caplog.text


def test_issue_320_bloqueado_pelo_id_nao_volta_como_nao_conferido(banco):
    banco.incluir()
    _com_telefone(banco, 1, INVALIDO)
    _bloquear(banco, TipoDeBloqueio.COMPANY, alvo(1).id)
    projecao = banco.listas.projetar(WS_A, LISTA)
    assert projecao.acionaveis == () and projecao.nao_conferidos == ()


def test_issue_320_unidade_sem_company_fica_como_nao_conferida(banco):
    banco.arm.tx.execute(
        "INSERT INTO establishment (workspace_id, establishment_id, company_id, criado_em)"
        " VALUES (?, 'unidade-1', ?, ?)",
        (WS_A, alvo(1).id, INICIO.isoformat()),
    )
    unidade = Chave(Alvo("establishment", "unidade-1"), OFERTA, "geral")
    banco.listas.incluir(WS_A, LISTA, unidade, motivo=MotivoDoHistorico.SELECAO)
    projecao = banco.listas.projetar(WS_A, LISTA)
    assert [v.chave for v in projecao.nao_conferidos] == [unidade]


def test_issue_320_monta_uma_chave_por_bloqueio_e_nao_uma_por_lead(banco, monkeypatch):
    total = LIMITE_MAXIMO
    assert total == 2000
    with banco.arm.listas.escrevendo():
        for numero in range(10, 10 + total):
            banco.empresa(WS_A, alvo(numero).id)
            banco.incluir(numero)
        for numero in range(total):
            _bloquear(banco, valor=f"+551155{numero:06d}")
    montagens = []
    original = bloqueio._valor_guardado
    monkeypatch.setattr(
        bloqueio,
        "_valor_guardado",
        lambda *args: montagens.append(1) or original(*args),
    )
    projecao = banco.listas.projetar(WS_A, LISTA, limite=total)
    assert len(projecao.acionaveis) == total
    assert len(montagens) == total


# ------------------------------------------------------------------ o valor não vaza
def _textos(erro: BaseException) -> str:
    return "".join(traceback.format_exception(erro)) + repr(erro)


@pytest.mark.parametrize(
    "operacao",
    [
        lambda b: _bloquear(b, valor=INVALIDO),
        lambda b: _bloquear(b, TipoDeBloqueio.EMAIL, INVALIDO),
        lambda b: _bloquear(b, TipoDeBloqueio.COMPANY, INVALIDO),
        lambda b: _bloquear(b, TipoDeBloqueio.COMPANY, f"{INVALIDO}\udcff"),
        lambda b: b.listas.bloquear(
            WS_A, TipoDeBloqueio.TELEFONE, TELEFONE, PEDIDO, autor=" "
        ),
    ],
)
def test_issue_320_recusa_nao_traz_o_valor(banco, caplog, operacao):
    caplog.set_level(logging.DEBUG)
    with pytest.raises(ErroSift) as recusa:
        operacao(banco)
    for valor in (INVALIDO, TELEFONE, TELEFONE_GRAVADO):
        assert valor not in _textos(recusa.value) + caplog.text
    assert banco.contar("contact_block") == 0


def test_issue_320_bloqueio_nao_mostra_o_valor(banco, caplog):
    caplog.set_level(logging.DEBUG)
    novo = _bloquear(banco)
    historico = banco.listas.historico_de_bloqueios(WS_A)
    assert TELEFONE_GRAVADO not in repr(novo) + repr(historico) + caplog.text


def test_issue_320_contato_entregue_so_fica_na_tabela_do_bloqueio(banco):
    banco.incluir()
    banco.contatos[alvo(1).id] = ContatosDoAlvo(
        telefones=(TELEFONE,), emails=(EMAIL,), dominios=("example.com",)
    )
    banco.listas.registrar_entrega(WS_A, chave())
    banco.acionaveis()
    _bloquear(banco)
    onde = {
        tabela
        for tabela in (
            "lead_list",
            "list_membership",
            "list_membership_evento",
            "delivery_history",
            "contact_block",
        )
        for linha in banco.arm.tx.execute(f"SELECT * FROM {tabela}")  # noqa: S608
        for celula in linha
        for valor in (TELEFONE, TELEFONE_GRAVADO, EMAIL, "example.com")
        if valor in str(celula)
    }
    assert onde == {"contact_block"}
