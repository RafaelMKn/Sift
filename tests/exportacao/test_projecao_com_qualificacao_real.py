"""A projeção das listas sobre a qualificação de verdade (#331, ressalva 6 do PR #436)."""

from datetime import timedelta

from exportacao_suporte import INICIO, OFERTA, WS_A

from raio_x.listas import Chave, ContatosDoAlvo, LeadList, MotivoDoHistorico
from raio_x.listas.servico import ListasGravadas
from raio_x.qualificacao import QualificationPolicy


def _listas(banco):
    return ListasGravadas(
        banco.arm.listas,
        vigente=banco.qualificacoes.vigente,
        contatos=lambda ws, alvo: (alvo.id, ContatosDoAlvo()),
        agora=lambda: banco.agora,
    )


def _acionaveis(banco):
    return [
        x.vinculo.chave.alvo.id for x in _listas(banco).projetar(WS_A, "l").acionaveis
    ]


def _listar(banco):
    banco.listas.gravar_lista(LeadList(WS_A, "l", OFERTA, "Lista", INICIO))
    banco.listas.incluir(
        WS_A,
        "l",
        Chave(banco.alvo(), OFERTA, "geral"),
        motivo=MotivoDoHistorico.SELECAO,
    )


def test_politica_nova_tira_o_lead_e_requalificar_devolve(banco):
    _listar(banco)
    assert _acionaveis(banco) == [banco.alvo().id]

    banco.qualificacoes.gravar_politica(QualificationPolicy(WS_A, "pol-1", 2, 7))
    banco.qualificacoes.ativar_politica(WS_A, "pol-1", 2, autor="Pessoa")
    assert _acionaveis(banco) == []

    banco.qualificar(WS_A)
    assert _acionaveis(banco) == [banco.alvo().id]


def test_prazo_vencido_tira_o_lead_e_requalificar_devolve(banco):
    _listar(banco)

    banco.agora = INICIO + timedelta(days=61)
    assert _acionaveis(banco) == []

    banco.qualificar(WS_A)
    assert _acionaveis(banco) == [banco.alvo().id]
