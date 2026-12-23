"""Listas, histórico, entrega e projeção acionável (#317). Só dados sintéticos."""

import ast
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import raio_x.listas
from raio_x.empresas import Alvo
from raio_x.listas import (
    Bloqueio,
    Chave,
    CodigoDeRecusa,
    ContatosDoAlvo,
    DeliveryHistory,
    EstadoDaQualificacao,
    LeadList,
    ListaComHistorico,
    ListaRecusada,
    MotivoDoBloqueio,
    MotivoDoHistorico,
    SituacaoDoLead,
    TipoDeBloqueio,
    incluir,
    projetar_acionaveis,
    registrar_entrega,
    remover,
)

WS = "ws-sintetico"
EM = datetime(2026, 1, 10, tzinfo=UTC)
UM_DIA = timedelta(days=1)
ALVO = Alvo("company", "empresa-1")
CHAVE = Chave(ALVO, "oferta-a", "escopo-1")
VAZIA = ListaComHistorico(LeadList(WS, "lista-1", "oferta-a", "Pesquisa", EM))
ENTROU = MotivoDoHistorico.INCLUSAO_MANUAL
SAIU = MotivoDoHistorico.RETIRADA_MANUAL


def com(chave: Chave = CHAVE, atual=VAZIA, ident: str = "m-1"):
    return incluir(atual, chave, membership_id=ident, motivo=ENTROU, em=EM)


def situacao(estado=EstadoDaQualificacao.ACTIONABLE, alvo=ALVO, **mais):
    return SituacaoDoLead(WS, alvo, "oferta-a", estado, **mais)


def ver(atual, situacoes=(), bloqueios=(), entregas=()):
    return projetar_acionaveis(
        atual, situacoes=situacoes, bloqueios=bloqueios, entregas=entregas
    )


def recusa(codigo: CodigoDeRecusa, chamada) -> None:
    with pytest.raises(ListaRecusada) as erro:
        chamada()
    assert erro.value.codigo is codigo


@pytest.mark.parametrize(
    "estado",
    [e for e in EstadoDaQualificacao if e is not EstadoDaQualificacao.ACTIONABLE],
)
def test_issue_317_perde_e_recupera_actionable_sem_perder_historico(estado):
    lista = com()
    assert len(ver(lista, [situacao()])) == 1
    assert ver(lista, [situacao(estado)]) == ()
    assert len(lista.historico) == 1
    de_volta = ver(lista, [situacao()])
    assert [lead.vinculo.membership_id for lead in de_volta] == ["m-1"]


def test_issue_317_pesquisa_aceita_qualquer_alvo_e_sem_situacao_nao_e_acionavel():
    lista = com()
    assert lista.vinculo(CHAVE).presente
    assert ver(lista) == ()


def test_issue_317_entrar_e_sair_gera_historico_e_nada_se_apaga():
    lista = com()
    fora = remover(lista, CHAVE, motivo=SAIU, em=EM + UM_DIA)
    assert ver(fora, [situacao()]) == ()
    assert [(e.presente, e.motivo, e.em) for e in fora.historico] == [
        (True, ENTROU, EM),
        (False, SAIU, EM + UM_DIA),
    ]
    assert fora.vinculo(CHAVE).chave.alvo == ALVO
    volta = incluir(
        fora, CHAVE, membership_id="outro", motivo=ENTROU, em=EM + 2 * UM_DIA
    )
    assert [m.membership_id for m in volta.membros] == ["m-1"]
    assert len(volta.historico) == 3
    # A cópia anterior não mudou.
    assert len(lista.historico) == 1 and lista.vinculo(CHAVE).presente


def test_issue_317_repetir_a_mesma_chave_nao_duplica():
    lista = com()
    assert com(atual=lista, ident="m-2") is lista
    fora = remover(lista, CHAVE, motivo=SAIU, em=EM)
    assert remover(fora, CHAVE, motivo=SAIU, em=EM + UM_DIA) is fora


@pytest.mark.parametrize(
    "outra",
    [
        Chave(ALVO, "oferta-a", "escopo-2"),
        Chave(Alvo("establishment", "empresa-1"), "oferta-a", "escopo-1"),
    ],
)
def test_issue_317_chave_diferente_e_outro_vinculo(outra):
    lista = com(outra, com(), "m-2")
    assert len(lista.membros) == 2 and len(lista.historico) == 2


@pytest.mark.parametrize(
    ("chamada", "codigo"),
    [
        (lambda: com(Chave(ALVO, "oferta-b", "e")), CodigoDeRecusa.OFERTA_DIVERGENTE),
        (
            lambda: com(Chave(ALVO, "oferta-a", "e2"), com(), "m-1"),
            CodigoDeRecusa.ID_REPETIDO,
        ),
        (
            lambda: remover(VAZIA, CHAVE, motivo=SAIU, em=EM),
            CodigoDeRecusa.VINCULO_AUSENTE,
        ),
        (
            lambda: remover(com(), CHAVE, motivo=SAIU, em=EM - UM_DIA),
            CodigoDeRecusa.DATA_INVALIDA,
        ),
        (
            lambda: remover(com(), CHAVE, motivo=ENTROU, em=EM),
            CodigoDeRecusa.ENTRADA_INVALIDA,
        ),
        (
            lambda: incluir(VAZIA, CHAVE, membership_id="m", motivo=SAIU, em=EM),
            CodigoDeRecusa.ENTRADA_INVALIDA,
        ),
        (lambda: Chave(ALVO, "oferta-a", " "), CodigoDeRecusa.ENTRADA_INVALIDA),
        (lambda: Chave(None, "oferta-a", "e"), CodigoDeRecusa.ENTRADA_INVALIDA),
        (
            lambda: Chave(Alvo("x", "1"), "oferta-a", "e"),
            CodigoDeRecusa.ENTRADA_INVALIDA,
        ),
        (
            lambda: DeliveryHistory(WS, CHAVE, datetime(2026, 1, 1)),
            CodigoDeRecusa.DATA_INVALIDA,
        ),
    ],
)
def test_issue_317_operacao_invalida_e_recusada(chamada, codigo):
    recusa(codigo, chamada)


def test_issue_317_entrega_e_um_fato_e_distingue_conhecido_de_entregue():
    primeira = DeliveryHistory(WS, CHAVE, EM)
    entregas = registrar_entrega((), primeira)
    de_novo = DeliveryHistory(WS, CHAVE, EM + UM_DIA)
    assert registrar_entrega(entregas, de_novo) == (primeira,)
    assert ver(com(), [situacao()])[0].ja_entregue is False
    assert ver(com(), [situacao()], entregas=entregas)[0].ja_entregue is True
    outro_escopo = DeliveryHistory(WS, Chave(ALVO, "oferta-a", "escopo-2"), EM)
    assert ver(com(), [situacao()], entregas=(outro_escopo,))[0].ja_entregue is False
    assert len(registrar_entrega(entregas, outro_escopo)) == 2


@pytest.mark.parametrize(
    ("tipo", "valor", "fora"),
    [
        (TipoDeBloqueio.COMPANY, "empresa-1", True),
        (TipoDeBloqueio.TELEFONE, "11900000000", True),
        (TipoDeBloqueio.TELEFONE, "11900000001", False),
    ],
)
def test_issue_317_bloqueio_novo_tira_da_projecao_na_leitura(tipo, valor, fora):
    motivo = MotivoDoBloqueio.RECLAMACAO
    b = Bloqueio(WS, "b-1", tipo, valor, motivo, EM)
    s = situacao(contatos=ContatosDoAlvo(telefones=("(11) 90000-0000",)))
    assert len(ver(com(), [s])) == 1
    assert (ver(com(), [s], bloqueios=(b,)) == ()) is fora


def test_issue_317_situacao_repetida_divergente_ou_de_outro_workspace():
    assert len(ver(com(), [situacao(), situacao()])) == 1
    recusa(
        CodigoDeRecusa.SITUACAO_DIVERGENTE,
        lambda: ver(com(), [situacao(), situacao(EstadoDaQualificacao.BLOCKED)]),
    )
    alheia = SituacaoDoLead("outro", ALVO, "oferta-a", EstadoDaQualificacao.ACTIONABLE)
    recusa(CodigoDeRecusa.WORKSPACE_DIVERGENTE, lambda: ver(com(), [alheia]))
    entrega = DeliveryHistory("outro", CHAVE, EM)
    recusa(CodigoDeRecusa.WORKSPACE_DIVERGENTE, lambda: ver(com(), entregas=(entrega,)))
    recusa(
        CodigoDeRecusa.WORKSPACE_DIVERGENTE,
        lambda: registrar_entrega((entrega,), DeliveryHistory(WS, CHAVE, EM)),
    )


@pytest.mark.parametrize("parte", ["membros", "historico"])
@pytest.mark.parametrize(
    ("troca", "codigo"),
    [
        ({"workspace_id": "outro"}, CodigoDeRecusa.WORKSPACE_DIVERGENTE),
        ({"list_id": "lista-2"}, CodigoDeRecusa.LISTA_DIVERGENTE),
        (
            {"chave": Chave(ALVO, "oferta-b", "escopo-1")},
            CodigoDeRecusa.OFERTA_DIVERGENTE,
        ),
    ],
)
def test_issue_317_vinculo_ou_evento_de_fora_da_lista_e_recusado(parte, troca, codigo):
    lista = remover(com(), CHAVE, motivo=SAIU, em=EM)
    registros = getattr(lista, parte)
    alheio = replace(registros[-1], **troca)
    recusa(codigo, lambda: replace(lista, **{parte: (*registros, alheio)}))
    # Par oposto: o agregado de `incluir` e `remover`, remontado peça por peça, passa.
    assert ListaComHistorico(lista.lista, lista.membros, lista.historico) == lista


@pytest.mark.parametrize(
    "troca",
    [
        {"lista": None},
        {"membros": None},
        {"membros": [*com().membros]},
        {"membros": (None,)},
        {"membros": com().historico},
        {"historico": None},
        {"historico": [*com().historico]},
        {"historico": ("evento",)},
        {"historico": com().membros},
    ],
)
def test_issue_317_agregado_com_peca_errada_e_recusado(troca):
    recusa(CodigoDeRecusa.ENTRADA_INVALIDA, lambda: replace(com(), **troca))


@pytest.mark.parametrize(
    ("troca", "codigo"),
    [
        ({"workspace_id": " "}, CodigoDeRecusa.ENTRADA_INVALIDA),
        ({"list_id": None}, CodigoDeRecusa.ENTRADA_INVALIDA),
        ({"membership_id": ""}, CodigoDeRecusa.ENTRADA_INVALIDA),
        ({"chave": None}, CodigoDeRecusa.ENTRADA_INVALIDA),
        ({"presente": 1}, CodigoDeRecusa.ENTRADA_INVALIDA),
    ],
)
def test_issue_317_campo_invalido_no_vinculo_e_no_evento_e_recusado(troca, codigo):
    for registro in (com().membros[0], com().historico[0]):
        recusa(codigo, lambda r=registro: replace(r, **troca))


def test_issue_317_evento_sem_fuso_ou_com_motivo_de_fora_e_recusado():
    evento = com().historico[0]
    sem_fuso = datetime(2026, 1, 10)
    recusa(CodigoDeRecusa.DATA_INVALIDA, lambda: replace(evento, em=sem_fuso))
    for motivo in ("selecao", None):
        recusa(
            CodigoDeRecusa.ENTRADA_INVALIDA, lambda m=motivo: replace(evento, motivo=m)
        )


def test_issue_317_entrega_que_nao_e_entrega_e_recusada():
    entrega = DeliveryHistory(WS, CHAVE, EM)
    for ruim in (None, com().membros[0]):
        recusa(
            CodigoDeRecusa.ENTRADA_INVALIDA,
            lambda r=ruim: ver(com(), entregas=(entrega, r)),
        )
        recusa(
            CodigoDeRecusa.ENTRADA_INVALIDA,
            lambda r=ruim: registrar_entrega((r,), entrega),
        )


def test_issue_317_projecao_sai_em_ordem_fixa():
    outro = Alvo("company", "empresa-0")
    lista = com(Chave(outro, "oferta-a", "escopo-1"), com(), "m-2")
    s = [situacao(), situacao(alvo=outro)]
    assert [lead.vinculo.chave.alvo.id for lead in ver(lista, s)] == [
        "empresa-0",
        "empresa-1",
    ]


def test_issue_317_estados_sao_os_do_contrato():
    assert [e.value for e in EstadoDaQualificacao] == [
        "actionable",
        "pending",
        "ineligible",
        "blocked",
        "stale",
    ]


def test_issue_317_o_pacote_nao_importa_qualificacao_banco_web_nem_rede():
    importados = set()
    for arquivo in Path(raio_x.listas.__file__).parent.glob("*.py"):
        for no in ast.walk(ast.parse(arquivo.read_text(encoding="utf-8"))):
            if isinstance(no, ast.ImportFrom):
                importados.add(no.module or "")
            elif isinstance(no, ast.Import):
                importados.update(a.name for a in no.names)
    proprios = {m for m in importados if m.startswith("raio_x")}
    assert {m for m in proprios if not m.startswith("raio_x.listas")} == {
        "raio_x.empresas",
        "raio_x.erros",
    }
    assert not {"socket", "sqlite3", "urllib.request", "httpx"} & importados
