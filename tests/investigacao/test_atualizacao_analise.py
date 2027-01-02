"""#321: a atualização concluída ganha análise e qualificação sozinha, sem rede e sem IA real.

Todos os dados são inventados para o teste.
"""

import socket
from contextlib import nullcontext
from dataclasses import replace

import pytest
from catalogo_sintetico import estabelecimento
from duravel_sintetico import WS, Contador
from prospeccao_sintetica import dados_do_candidato, gravar_prospeccao
from test_investigacao_servico import A, P, Servidor, novo_servico, servico, site
from test_qualificacao_servico import CNPJ, TELEFONE, Cenario, contagens, pagina

from raio_x.catalogo import Estabelecimento, fonte_rfb
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_analise import AnaliseSqlite

from raio_x.execucao.analise import ServicoAnalise
from raio_x.execucao.analise_modelo import Passo
from raio_x.execucao.cadastro import LinhaDoCadastro
from raio_x.execucao.investigacao_modelo import OrcamentoDaInvestigacao
from raio_x.frescor import PoliticaFrescor
from raio_x.listas import MotivoDoHistorico
from raio_x.qualificacao import Estado

pytestmark = pytest.mark.integracao

RETIRADO = "(11) 5555-0202"
SEM_TOKENS = OrcamentoDaInvestigacao(8, 10 * 1024**2, 0)
COM_IA = OrcamentoDaInvestigacao(8, 10 * 1024**2, 200_000)  # o teto de um candidato
ANTES = pagina(telephone=[TELEFONE, RETIRADO])
DEPOIS = pagina(legalName="Oficina Modelo Nova")


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch):
    def proibido(*_, **__):
        pytest.fail("Tentou abrir socket ou resolver um nome externo.")

    monkeypatch.setattr(socket, "socket", proibido)
    monkeypatch.setattr(socket, "getaddrinfo", proibido)


CADASTRO = LinhaDoCadastro(
    Estabelecimento(
        **estabelecimento(
            374, situacao_cadastral="ativa", nome_empresarial="Oficina Modelo"
        )
    ),
    fonte=fonte_rfb("").fonte,
    versao_fonte="2026-11",
)


def analise_de(c, arm=None):
    return ServicoAnalise(
        arm or c.arm,
        WS,
        ofertas=lambda: c.ofertas,
        fonte_restrita=lambda _: False,
        ia=lambda: c.ia.ia,
        agora=c.agora,
        ler_cadastro=lambda: nullcontext(lambda n: CADASTRO if n == CNPJ else None),
    )


def investigacoes(c, texto=DEPOIS, arm=None):
    arm = arm or c.arm
    analise = analise_de(c, arm)
    return servico(
        arm,
        Servidor(**{A: texto}),
        analise=analise,
        agora=c.agora,
        ia_com_limite=True,
    )


def correr(s):
    """O consumidor: tudo o que houver de leitura e de análise, na ordem em que ele pega."""
    for _ in range(40):
        if (run := s.proxima()) is None:
            return
        s.executar(run)
    raise AssertionError("a fila não termina")


def pedir(c, s, orcamento=SEM_TOKENS, *, dias=1):
    c.agora.avancar(days=dias)
    return s.atualizar(P, c.run, orcamento=orcamento).investigation_run_id


def atualizar(c, texto=DEPOIS, orcamento=SEM_TOKENS, *, dias=1):
    s = investigacoes(c, texto)
    nova = pedir(c, s, orcamento, dias=dias)
    correr(s)
    assert s.ler(nova).estado == "concluida"
    return nova


def contatos(c, campo):
    """Estado e data da coleta mais nova de cada valor do campo."""
    politica = PoliticaFrescor.ler()
    lidos = {}
    for linha in c.arm.evidencias.listar_claims_do_alvo(WS, c.alvo.tipo, c.alvo.id):
        if linha["campo"] != campo:
            continue
        s = c.evidencias.situacao_por_politica(WS, linha["claim_id"], politica=politica)
        datas = [e.evidencia.coletada_em[:10] for e in s.evidencias]
        lidos[s.valor_vigente] = (s.estado.value, max(datas, default=None))
    return lidos


def gate(c, nome):
    [oferta] = analise_de(c).qualificacao_de(c.run)["ofertas"]
    return next(g["resultado"] for g in oferta["gates"] if g["gate"] == nome)


def retrato(c):
    """Tudo o que uma atualização sem leitura nova não pode mudar."""
    return (
        contatos(c, "telefone"),
        contatos(c, "razao_social"),
        contagens(c.arm),
        analise_de(c).qualificacao_de(c.run),
    )


def leads(c):
    lida = investigacoes(c).listar(P, depois=None, limite=10)
    ranking = c.servico._rankings.vigente(WS, "oferta").resultado
    vigentes = c.historico.vigentes_da_prospeccao(WS, P)
    return (
        lida.total,
        analise_de(c).acionaveis(P),
        [(q.alvo, q.oferta_id) for q in vigentes],
        [(x.posicao, x.unidade.alvo) for x in ranking.ordem],
    )


def test_issue_321_atualizacao_leva_a_leitura_nova_ao_lead(arm):
    c = Cenario(arm, pag=ANTES, icp_antes=True)
    primeira, numero = "2026-12-01", "551155550101"
    assert contatos(c, "telefone") == {
        numero: ("observado", primeira),
        "551155550202": ("observado", primeira),
    }
    assert contatos(c, "razao_social") == {"Oficina Modelo": ("observado", primeira)}
    qualificacoes = contagens(arm)["qualification"]

    nova = atualizar(c)

    assert contatos(c, "telefone") == {
        numero: ("observado", "2026-12-02"),
        "551155550202": ("desatualizado", None),
    }
    razoes = contatos(c, "razao_social")
    assert razoes["Oficina Modelo"] == ("desatualizado", None)
    assert razoes["Oficina Modelo Nova"][1] == "2026-12-02"
    assert contagens(arm)["qualification"] == qualificacoes + 1
    analise = analise_de(c)
    assert analise.ler(nova).estado == "concluida"
    assert analise.pendente() is None

    # A reanálise parte das páginas da atualização, não das da primeira leitura.
    c.ofertas = (replace(c.ofertas[0], criterios=("outro", "Pedidos")),)
    depois = contatos(c, "telefone")
    s = investigacoes(c)
    (execucao,) = analise_de(c).reanalisar(P, tokens=400_000).execucoes
    correr(s)
    lida = arm.execucao.obter_execucao(WS, execucao.investigation_run_id)
    assert lida["estado"] == "concluida"
    assert contatos(c, "telefone") == depois
    assert contatos(c, "razao_social")["Oficina Modelo"] == ("desatualizado", None)


def test_issue_321_nova_busca_atualizacao_e_reanalise_encadeadas(arm):
    c = Cenario(arm, pag=ANTES, icp_antes=True)
    dados = dados_do_candidato(1)
    dados["candidato"].update(cnpj=CNPJ, dominio=A)
    gravar_prospeccao(
        arm, WS, run_id="p2", candidatos=[("osm:node:1", dados)], n_ambiguos=0
    )
    c.agora.avancar(days=1)
    busca = novo_servico(arm, None, WS, gerar_id=Contador("p2"))
    busca.selecionar("p2", modo="automatica", identidades=None)
    rede = Servidor(**{A: ANTES})
    s = servico(arm, rede, analise=analise_de(c), agora=c.agora, ia_com_limite=True)
    s.iniciar("p2", orcamento=COM_IA, sites=[site(1, A)])
    correr(s)
    assert not rede.pedidos  # a nova busca reaproveita a leitura, ainda no prazo
    assert analise_de(c).acionaveis("p2") == (1, 1)

    nova = atualizar(c, orcamento=COM_IA)

    assert contatos(c, "telefone") == {
        "551155550101": ("observado", "2026-12-03"),
        "551155550202": ("desatualizado", None),
    }
    razoes = contatos(c, "razao_social")
    assert razoes["Oficina Modelo"] == ("desatualizado", None)
    assert razoes["Oficina Modelo Nova"][1] == "2026-12-03"
    assert analise_de(c).ler(nova).estado == "concluida"
    assert gate(c, "contato") == "passou"
    assert analise_de(c).acionaveis(P) == (1, 1)

    c.ofertas = (replace(c.ofertas[0], criterios=("outro", "Pedidos")),)
    s = investigacoes(c)
    (execucao,) = analise_de(c).reanalisar(P, tokens=400_000).execucoes
    correr(s)
    lida = arm.execucao.obter_execucao(WS, execucao.investigation_run_id)
    assert lida["estado"] == "concluida"
    assert contatos(c, "telefone")["551155550202"] == ("desatualizado", None)
    assert contatos(c, "razao_social")["Oficina Modelo"] == ("desatualizado", None)
    assert gate(c, "contato") == "passou"
    assert analise_de(c).acionaveis(P) == (1, 1)


def test_issue_321_contato_que_sumiu_tira_o_lead_dos_acionaveis(arm):
    c = Cenario(arm, pag=ANTES, icp_antes=True)
    assert analise_de(c).acionaveis(P) == (1, 1)
    atualizar(c, pagina(telephone=None))
    assert gate(c, "contato") == "desconhecido"
    assert analise_de(c).acionaveis(P) == (0, 0)


def test_issue_321_lead_vencido_volta_a_ter_contato_conhecido(arm):
    c = Cenario(arm, icp_antes=True)
    c.agora.avancar(days=40)
    c.qualificar()
    assert c.estado() is not Estado.ACTIONABLE
    assert gate(c, "contato") != "passou"
    atualizar(c, pagina())
    assert gate(c, "contato") == "passou"


@pytest.mark.parametrize("caso", ["falhou", "cancelada", "pausada"])
def test_issue_321_atualizacao_sem_conclusao_nao_muda_nada(arm, caso):
    c = Cenario(arm, pag=ANTES, icp_antes=True)
    s = investigacoes(c, None if caso == "falhou" else DEPOIS)
    nova = pedir(c, s)
    antes = retrato(c)
    if caso == "cancelada":
        s.cancelar(nova)
    if caso == "pausada":
        s.pausar(nova)
    correr(s)
    esperado = {"falhou": "concluida", "cancelada": "cancelada", "pausada": "pausada"}
    assert s.ler(nova).estado == esperado[caso]
    assert analise_de(c).criar(nova) is None
    assert retrato(c) == antes
    assert analise_de(c).ler(nova) is None


def test_issue_321_duas_atualizacoes_vale_a_mais_nova_e_repetir_nao_cria(arm, tmp_path):
    c = Cenario(arm, pag=ANTES, icp_antes=True)
    meio = pagina(legalName="Oficina do Meio", telephone=[TELEFONE, RETIRADO])
    s = investigacoes(c, meio)
    primeira = pedir(c, s)
    s.executar(primeira)
    s = investigacoes(c, DEPOIS)
    segunda = pedir(c, s)
    s.executar(segunda)
    correr(s)
    assert contatos(c, "telefone")[_numero(RETIRADO)] == ("desatualizado", None)
    assert contatos(c, "razao_social")["Oficina do Meio"] == ("desatualizado", None)
    feito = retrato(c), contar_itens(arm)

    reaberto = ArmazenamentoSqlite.abrir(tmp_path / "dados")
    try:
        s = investigacoes(c, DEPOIS, reaberto)
        for _ in range(2):
            assert s.proxima() is None
            assert analise_de(c, reaberto).pendente() is None
    finally:
        reaberto.fechar()
    assert (retrato(c), contar_itens(arm)) == feito


def _numero(telefone):
    return "55" + "".join(x for x in telefone if x.isdigit())


def contar_itens(arm):
    return arm.tx.execute("SELECT count(*) FROM work_item").fetchone()[0]


def test_issue_321_o_lead_nao_se_repete(arm):
    c = Cenario(arm, pag=ANTES, icp_antes=True)
    c.listas.criar_lista(WS, "lista", "oferta", "Lista sintética")
    escopo = c.run
    c.listas.incluir_varios(
        WS, "lista", [(c.alvo, escopo)], motivo=MotivoDoHistorico.SELECAO
    )

    def estado():
        lista = c.listas.historico_da_lista(WS, "lista", limite=10)
        return leads(c), lista.itens

    antes = estado()
    atualizar(c, ANTES, COM_IA)
    atualizar(c, ANTES, COM_IA)
    assert estado() == antes


def test_issue_321_atualizacao_de_outro_workspace_nao_interfere(arm):
    c = Cenario(arm, pag=ANTES, icp_antes=True)
    s = investigacoes(c)
    nova = pedir(c, s)
    s.executar(nova)
    outro = AnaliseSqlite(arm, "ws-outro")
    assert outro.investigacoes_sem_analise(Passo.PREPARAR) == []
    assert not outro.leu_o_site(nova)
    vizinho = ServicoAnalise(
        arm,
        "ws-outro",
        ofertas=lambda: (),
        fonte_restrita=lambda _: False,
        agora=c.agora,
    )
    assert vizinho.pendente() is None
    vizinho.executar(nova)
    assert analise_de(c).ler(nova) is None
    assert analise_de(c).pendente() == nova


def test_issue_321_vinculo_invalido_e_pulado_e_a_fila_segue(arm):
    c = Cenario(arm, pag=ANTES, icp_antes=True)
    s = investigacoes(c)
    invalida = pedir(c, s)
    s.executar(invalida)
    valida = pedir(c, s)
    s.executar(valida)
    arm.grafo.gravar_nos(
        WS, invalida, [("dominio", "outro.example")], em="2026-12-03T12:00:00+00:00"
    )
    analise = analise_de(c)
    assert analise.pendente() == valida
    analise.executar(invalida)
    assert analise.ler(invalida) is None
    correr(s)
    assert analise.ler(valida).estado == "concluida"


def test_issue_321_analise_da_atualizacao_gasta_o_orcamento_dela(arm):
    c = Cenario(arm, pag=ANTES, icp_antes=True)

    def gastos():
        return dict(
            arm.tx.execute(
                "SELECT orcamento_id, confirmado_tokens FROM orcamento"
            ).fetchall()
        )

    antes = gastos()
    nova = atualizar(c, orcamento=OrcamentoDaInvestigacao(8, 10 * 1024**2, 80_000))
    depois = gastos()
    assert depois.pop("atualizacao:" + nova) > 0
    assert depois == antes


@pytest.mark.parametrize("pedido", ["cancelar", "pausar"])
def test_issue_321_interrompida_depois_de_ler_nao_muda_nada(arm, pedido):
    """A página já foi lida quando a interrupção vale: sem concluir, não há análise."""
    c = Cenario(arm, pag=ANTES, icp_antes=True)
    site_novo = Servidor(**{A: DEPOIS})

    def no_meio(req):
        resposta = site_novo(req)
        if req.url.path != "/robots.txt":
            getattr(s, pedido)(nova)
        return resposta

    s = servico(arm, no_meio, analise=analise_de(c), agora=c.agora, ia_com_limite=True)
    nova = pedir(c, s)
    antes = retrato(c)
    s.executar(nova)
    assert AnaliseSqlite(arm, WS).leu_o_site(nova)
    assert s.ler(nova).estado != "concluida"
    correr(s)
    analise = analise_de(c)
    assert analise.criar(nova) is None
    assert retrato(c) == antes
