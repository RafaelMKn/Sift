"""A análise durável sobre SQLite, a partir de uma investigação real com site e IA simulados (#414)."""

from datetime import timedelta

import pytest
from analise_sintetica import OFERTA, Simulador
from duravel_sintetico import WS, Relogio
from test_investigacao_servico import A, P, Servidor, selecionar, servico, site

from raio_x.erros import ConteudoAlterado, ConteudoVencido
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.execucao.analise import ServicoAnalise
from raio_x.execucao.analise_passos import IA
from raio_x.execucao.investigacao_modelo import OrcamentoDaInvestigacao
from raio_x.oportunidades import OfertaAnalisada

pytestmark = pytest.mark.integracao

PAGINA = (
    '<script type="application/ld+json">'
    '{"@type":"Organization","legalName":"Oficina Modelo"}</script>'
    "<p>Atendimento dedicado a equipes que controlam pedidos</p>"
)
OFERTAS = (
    OfertaAnalisada(
        WS, "oferta", OFERTA.nome, "", "Ordenar pedidos", ("Equipe", "Pedidos"), "v1"
    ),
)


class Queda(BaseException):
    """O processo morre: nada trata."""


def investigar(arm, agora, tokens=0, pagina=PAGINA):
    run, *_ = selecionar(arm)
    s = servico(arm, Servidor(**{A: pagina}), agora=agora, ia_com_limite=tokens > 0)
    s.iniciar(
        P,
        orcamento=OrcamentoDaInvestigacao(8, 30 * 1024**2, tokens),
        sites=[site(1, A)],
    )
    s.executar(run)
    assert s.ler(run).estado == "concluida"
    return run


def analisar(arm, agora, ia=None):
    return ServicoAnalise(
        arm,
        WS,
        ofertas=lambda: OFERTAS,
        fonte_restrita=lambda _: False,
        ia=lambda: ia,
        agora=agora,
    )


def correr(s):
    for _ in range(5):
        if (run := s.pendente()) is None:
            return
        s.executar(run)
    raise AssertionError("a análise não termina")


def contar(arm, tabela):
    sql = f"SELECT count(*) FROM {tabela}"  # noqa: S608 — nomes fixos do teste
    return arm.tx.execute(sql).fetchone()[0]


def relogio():
    return Relogio(passo=timedelta())


def test_investigacao_concluida_sem_analise_ganha_uma_e_so_uma(
    arm: ArmazenamentoSqlite,
) -> None:
    agora = relogio()
    run = investigar(arm, agora)
    s = analisar(arm, agora)
    assert s.ler(run) is None
    assert s.pendente() == run
    correr(s)
    lida = s.ler(run)
    assert lida.estado == "concluida", lida
    assert [o.codigo_da_ia for o in lida.ofertas] == ["ia_nao_configurada"]
    assert lida.ofertas[0].estado == "pendente"
    assert all(p.estado == "concluido" for p in lida.passos), lida.passos
    assert contar(arm, "oportunidade") == 1
    antes = contar(arm, "work_item")
    assert s.pendente() is None
    s.executar(run)
    s.executar(lida.investigation_run_id)
    assert (contar(arm, "work_item"), contar(arm, "oportunidade")) == (antes, 1)


@pytest.mark.parametrize(
    "acao",
    [
        "preparar_analise",
        "registrar_cadastro",
        "registrar_claims",
        "avaliar_cobertura",
        "avaliar_fit",
        "montar_oportunidade",
    ],
)
def test_reinicio_antes_de_cada_passo_conclui_sem_repetir(
    arm: ArmazenamentoSqlite, acao: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    agora = relogio()
    run = investigar(arm, agora)
    s = analisar(arm, agora)
    original = ServicoAnalise._fazer

    def cair(passos, item):
        if item.acao == acao:
            raise Queda
        return original(passos, item)

    monkeypatch.setattr(ServicoAnalise, "_fazer", staticmethod(cair))
    with pytest.raises(Queda):
        correr(s)
    monkeypatch.undo()
    assert s.pendente() is None  # o lease do item interrompido ainda vale
    agora.avancar(seconds=421)
    outro = analisar(arm, agora)
    outro.ciclo.recuperar_apos_reinicio([WS])
    correr(outro)
    assert outro.ler(run).estado == "concluida"
    assert contar(arm, "oportunidade") == 1
    chaves = arm.tx.execute(
        "SELECT investigation_run_id,acao,escopo FROM work_item"
    ).fetchall()
    assert len(chaves) == len({tuple(c) for c in chaves})


class Ia:
    """IA simulada: conta as chamadas e pode cair no meio de uma."""

    def __init__(self):
        self.sim = Simulador()
        self.sim.em_voo = 1
        self.cair = None
        self.ia = IA("anthropic", "simulado", self.fit, self.propor)

    def fit(self, *args):
        if self.cair == "fit":
            raise Queda
        return self.sim.fit(*args)

    def propor(self, *args, **kwargs):
        if self.cair == "proposta":
            raise Queda
        return self.sim.propor(*args, **kwargs)


def orcamento(arm):
    return arm.tx.execute("SELECT confirmado_tokens FROM orcamento").fetchone()[0]


def reservas(arm):
    return contar(arm, "orcamento_reserva")


def test_com_ia_a_oportunidade_tem_hipotese_e_o_gasto_e_confirmado(
    arm: ArmazenamentoSqlite,
) -> None:
    agora = relogio()
    run = investigar(arm, agora, tokens=400_000)
    ia = Ia()
    s = analisar(arm, agora, ia.ia)
    correr(s)
    lida = s.ler(run)
    assert [o.codigo_da_ia for o in lida.ofertas] == ["proposta"], lida
    assert 0 < orcamento(arm) <= 400_000
    assert reservas(arm) == 0


@pytest.mark.parametrize("onde", ["fit", "proposta"])
def test_queda_durante_a_ia_cobra_o_que_ficou_em_voo(
    arm: ArmazenamentoSqlite, onde: str
) -> None:
    agora = relogio()
    run = investigar(arm, agora, tokens=400_000)
    ia = Ia()
    ia.cair = onde
    s = analisar(arm, agora, ia.ia)
    with pytest.raises(Queda):
        correr(s)
    assert not arm.tx.in_transaction
    antes = orcamento(arm)
    (voo,) = arm.tx.execute(
        "SELECT estimativa_tokens FROM orcamento_reserva"
    ).fetchone()
    ia.cair = None
    agora.avancar(seconds=421)
    outro = analisar(arm, agora, ia.ia)
    outro.ciclo.recuperar_apos_reinicio([WS])
    correr(outro)
    assert outro.ler(run).estado == "concluida"
    assert orcamento(arm) > antes + voo
    assert reservas(arm) == 0


def test_sem_saldo_nao_chama_a_ia(arm: ArmazenamentoSqlite) -> None:
    agora = relogio()
    run = investigar(arm, agora, tokens=10)
    ia = Ia()
    s = analisar(arm, agora, ia.ia)
    correr(s)
    lida = s.ler(run)
    assert [o.codigo_da_ia for o in lida.ofertas] == ["sem_orcamento_de_tokens"]
    assert not ia.sim.pedidos


# ------------------------------------------------------------- pelo executor, como no servidor
def executor(arm, agora, ia=None):
    s = analisar(arm, agora, ia)
    return servico(arm, Servidor(**{A: PAGINA}), agora=agora, analise=s)


def rodar_tudo(porta):
    for _ in range(12):
        if (run := porta.proxima()) is None:
            return
        porta.executar(run)
    raise AssertionError("a fila não esvazia")


def test_o_executor_da_investigacao_conduz_a_analise_e_a_leitura_a_mostra(
    arm: ArmazenamentoSqlite,
) -> None:
    agora = relogio()
    run = investigar(arm, agora)
    porta = executor(arm, agora)
    assert porta.ler(run).como_dict()["analise"] is None
    rodar_tudo(porta)
    bloco = porta.ler(run).como_dict()["analise"]
    assert bloco["estado"] == "concluida"
    assert bloco["investigation_run_id"].startswith("ana-")
    assert bloco["ofertas"][0]["estado"] == "pendente"
    (item,) = [i for i in porta.listar(P, depois=None, limite=10).itens if i.analise]
    assert item.investigation_run_id == run


def test_outro_workspace_nao_le_nem_cria_analise(arm: ArmazenamentoSqlite) -> None:
    agora = relogio()
    run = investigar(arm, agora)
    correr(analisar(arm, agora))
    outro = ServicoAnalise(
        arm,
        "outro",
        ofertas=lambda: OFERTAS,
        fonte_restrita=lambda _: False,
        agora=agora,
    )
    antes = contar(arm, "work_item"), contar(arm, "investigation_run")
    assert outro.pendente() is None and outro.ler(run) is None
    outro.executar(run)
    assert (contar(arm, "work_item"), contar(arm, "investigation_run")) == antes


def test_falha_num_passo_preserva_os_anteriores_com_codigo_fixo(
    arm: ArmazenamentoSqlite, caplog: pytest.LogCaptureFixture
) -> None:
    agora = relogio()
    run = investigar(arm, agora)

    s = analisar(arm, agora)
    original = s._oportunidades.registrar_analise

    def falhar(*args, **kwargs):
        raise RuntimeError("segredo-da-falha")

    s._oportunidades.registrar_analise = falhar
    correr(s)
    s._oportunidades.registrar_analise = original
    lida = s.ler(run)
    assert lida.estado == "falhou"
    passos = {p.passo: (p.estado, p.codigo) for p in lida.passos}
    assert passos["montar_oportunidade"] == ("falhou", "montar_oportunidade_falhou")
    assert passos["preparar_analise"][0] == "concluido"
    assert passos["avaliar_fit"][0] == "concluido"
    assert contar(arm, "oportunidade") == 0
    assert "segredo-da-falha" not in repr(lida) + caplog.text


@pytest.mark.parametrize(
    ("erro", "codigo", "tentativas"),
    [
        (ConteudoVencido, "conteudo_vencido", 1),
        (ConteudoAlterado, "conteudo_alterado", 2),
    ],
)
def test_pagina_indisponivel_encerra_o_passo_com_o_codigo(
    arm: ArmazenamentoSqlite, erro, codigo: str, tentativas: int
) -> None:
    agora = relogio()
    run = investigar(arm, agora, tokens=400_000)
    ia = Ia()
    s = analisar(arm, agora, ia.ia)

    def indisponivel(*_):
        raise erro("texto que não deve sair")

    s._observacoes.ler_conteudo = indisponivel
    correr(s)
    lida = s.ler(run)
    (falho,) = [p for p in lida.passos if p.estado == "falhou"]
    assert (falho.passo, falho.codigo) == ("preparar_analise", codigo)
    assert lida.estado == "falhou"
    assert s.pendente() is None
    (feitas,) = arm.tx.execute(
        "SELECT tentativas FROM work_item WHERE acao='preparar_analise'"
    ).fetchone()
    assert feitas == tentativas
    assert not ia.sim.pedidos and reservas(arm) == 0
    assert contar(arm, "claim") == 0
