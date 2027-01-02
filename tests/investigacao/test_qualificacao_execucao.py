"""Requalificação, meta e leitura da qualificação (#327).

Todos os dados são inventados para o teste.
"""

import json
import socket
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace

import pytest
from catalogo_sintetico import estabelecimento
from duravel_sintetico import WS
from prospeccao_sintetica import (
    PLANO_JSON,
    Contador,
    dados_do_candidato,
    gravar_prospeccao,
    novo_servico,
)
from test_analise_duravel import OFERTAS, Ia, contar, correr, relogio
from test_investigacao_servico import A, B, C, P, Servidor, servico, site
from test_qualificacao_servico import (
    NotaCinco,
    CNPJ,
    TABELAS,
    TELEFONE,
    Cenario,
    contagens,
    pagina,
)

from raio_x.catalogo import Estabelecimento, fonte_rfb
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.execucao.analise import ServicoAnalise
from raio_x.execucao.cadastro import LinhaDoCadastro
from raio_x.execucao.investigacao_modelo import OrcamentoDaInvestigacao
from raio_x.execucao.qualificacao import planejar_complemento
from raio_x.qualificacao import Gate, QualificationPolicy
from raio_x.ranking.servico import HistoricoDeRankings
from raio_x.ranking.tipos import Componente, Pesos, RankingPolicy

pytestmark = pytest.mark.integracao

DUAS_OFERTAS = (*OFERTAS, replace(OFERTAS[0], oferta_id="outra", nome="Outra oferta"))


class IaDeDuas(Ia):
    """Pontua as duas ofertas sintéticas."""

    def fit(self, *args):
        lido = json.loads(super().fit(*args))
        # Com mais de uma oferta, o nome vai numerado ao modelo.
        lido["fit"] = [
            {**lido["fit"][0], "produto": f"Oferta {n}: {o.nome}"}
            for n, o in enumerate(DUAS_OFERTAS, 1)
        ]
        return json.dumps(lido)


def analise_de(c):
    return ServicoAnalise(
        c.arm,
        WS,
        ofertas=lambda: c.ofertas,
        fonte_restrita=lambda _: False,
        ia=lambda: c.ia.ia,
        agora=c.agora,
        ler_cadastro=lambda: nullcontext(lambda _: None),
    )


def passos(c):
    return [
        linha[0]
        for linha in c.arm.tx.execute(
            "SELECT acao FROM work_item WHERE acao IN ('qualificar','ordenar')"
            " AND estado='concluido' ORDER BY rowid"
        )
    ]


def test_com_icp_ativo_a_analise_termina_qualificando_e_ordenando(arm):
    c = Cenario(arm, icp_antes=True)
    assert passos(c) == ["qualificar", "ordenar"]
    lido = analise_de(c).qualificacao_de(c.run)
    assert lido["icp_ativo"] is True
    assert lido["versoes"] == {"icp": 1, "politica": 1, "ranking": 1}
    [oferta] = lido["ofertas"]
    assert oferta["estado"] == "actionable"
    assert oferta["motivos_de_stale"] == []
    assert [g["resultado"] for g in oferta["gates"]] == ["passou"] * 8
    assert {g["acao"] for g in oferta["gates"]} == {None}
    assert oferta["ranking"]["posicao"] == 1


def test_sem_icp_a_leitura_mostra_os_outros_sete_gates_e_nada_e_gravado(arm):
    c = Cenario(arm)
    assert passos(c) == []
    analise = analise_de(c)
    assert analise.pendente() is None
    antes = contagens(arm)
    lido = analise.qualificacao_de(c.run)
    assert contagens(arm) == antes and antes["qualification"] == 0
    assert lido["icp_ativo"] is False
    assert lido["versoes"] == {"icp": None, "politica": None, "ranking": None}
    [oferta] = lido["ofertas"]
    gates = {g["gate"]: g for g in oferta["gates"]}
    assert len(gates) == 8
    assert gates["icp"] == {
        "gate": "icp",
        "resultado": "desconhecido",
        "codigo": "sem_dado",
        "acao": "ativar_icp",
    }
    assert all(g["resultado"] == "passou" for n, g in gates.items() if n != "icp")
    assert oferta["estado"] == "pending" and oferta["ranking"] is None


def test_ativar_o_icp_requalifica_pelo_worker_uma_vez_so(arm):
    c = Cenario(arm)
    c.ativar_icp()
    analise = analise_de(c)
    correr(analise)
    assert c.estado().value == "actionable"
    assert contar(arm, "ranking_result") == 1
    antes = contagens(arm)
    assert analise.pendente() is None
    assert contagens(arm) == antes


def test_bloqueio_vale_na_leitura_seguinte_e_desfeito_volta_ao_requalificar(arm):
    c = Cenario(arm, icp_antes=True)
    analise = analise_de(c)
    correr(analise)
    bloqueio = c.bloquear()
    [oferta] = analise.qualificacao_de(c.run)["ofertas"]
    assert oferta["estado"] == "blocked" and oferta["ranking"] is None
    correr(analise)
    c.listas.desfazer(WS, bloqueio.bloqueio_id, autor="pessoa")
    [oferta] = analise.qualificacao_de(c.run)["ofertas"]
    assert oferta["estado"] != "actionable"
    correr(analise)
    [oferta] = analise.qualificacao_de(c.run)["ofertas"]
    assert oferta["estado"] == "actionable" and oferta["ranking"]["posicao"] == 1


@pytest.mark.parametrize("campo", ["cnpj", "telefone"])
def test_corrigir_claim_vence_e_reler_o_mesmo_valor_nao_muda(arm, campo):
    c = Cenario(arm, icp_antes=True)
    analise = analise_de(c)
    correr(analise)
    claim = c.claim(campo, "site-")
    antes = contagens(arm)
    assert not c.qualificar().criada and contagens(arm) == antes
    c.corrigir(claim, "11222333000181" if campo == "cnpj" else "(11) 5555-0199")
    [oferta] = analise.qualificacao_de(c.run)["ofertas"]
    assert oferta["estado"] == "stale"
    assert oferta["motivos_de_stale"] and oferta["ranking"] is None


def test_peso_novo_gera_outro_ranking_sem_mexer_na_qualificacao(arm):
    c = Cenario(arm, icp_antes=True)
    analise = analise_de(c)
    correr(analise)
    antes = contagens(arm)
    pesos = HistoricoDeRankings(arm.rankings, agora=c.agora)
    primeiro = pesos.vigente(WS, "oferta")
    nova = Pesos(**{k.value: 100 if k is Componente.FIT else 0 for k in Componente})
    pesos.gravar_pesos(RankingPolicy(WS, "da-pessoa", 1, nova))
    pesos.ativar_pesos(WS, "da-pessoa", 1, autor="pessoa")
    correr(analise)
    assert contar(arm, "qualification") == antes["qualification"]
    assert contar(arm, "ranking_result") == antes["ranking_result"] + 1
    assert pesos.obter(WS, primeiro.ranking_id) == primeiro


def test_politica_nova_requalifica(arm):
    c = Cenario(arm, icp_antes=True, ia=NotaCinco())
    analise = analise_de(c)
    correr(analise)
    c.historico.gravar_politica(QualificationPolicy(WS, "da-pessoa", 1, 10))
    c.historico.ativar_politica(WS, "da-pessoa", 1, autor="pessoa")
    correr(analise)
    assert c.estado().value == "ineligible"
    assert analise.acionaveis(P) == (0, 0)


def test_um_alvo_com_duas_ofertas_e_uma_unidade_e_dois_leads(arm):
    c = Cenario(arm, icp_antes=True, ofertas=DUAS_OFERTAS, ia=IaDeDuas())
    assert analise_de(c).acionaveis(P) == (1, 2)


def _filial():
    corpo = CNPJ[:8] + "0002"
    for _ in range(2):
        pesos = [*range(len(corpo) - 7, 1, -1), *range(9, 1, -1)]
        resto = sum(int(d) * p for d, p in zip(corpo, pesos, strict=True)) % 11
        corpo += str(0 if resto < 2 else 11 - resto)
    return corpo


def _linha(cnpj):
    dados = estabelecimento(
        374, situacao_cadastral="ativa", nome_empresarial="Oficina Modelo"
    )
    return LinhaDoCadastro(
        Estabelecimento(**{**dados, "cnpj": cnpj}),
        fonte=fonte_rfb("").fonte,
        versao_fonte="2026-11",
    )


def test_duas_filiais_contam_duas_e_a_mesma_em_duas_fontes_conta_uma(arm):
    c = Cenario(arm, icp_antes=True)
    filial = _filial()
    sites = {1: (CNPJ, A), 2: (filial, B), 3: (CNPJ, C)}
    candidatos = []
    for n, (cnpj, dominio) in sites.items():
        dados = dados_do_candidato(n)
        dados["candidato"].update(cnpj=cnpj, dominio=dominio)
        candidatos.append((f"osm:node:{n}", dados))
    gravar_prospeccao(arm, WS, run_id="p-2", candidatos=candidatos, ambiguos=[])
    runs = [
        run
        for _, run in novo_servico(arm, None, WS, gerar_id=Contador("p2"))
        .selecionar("p-2", modo="automatica", identidades=None)
        .execucoes
    ]
    paginas = {
        A: pagina(),
        B: pagina(taxID=filial, telephone="(11) 5555-0102"),
        C: pagina(),
    }
    s = servico(arm, Servidor(**paginas), agora=c.agora, ia_com_limite=True)
    s.iniciar(
        "p-2",
        orcamento=s.consultar("p-2").sugestao,
        sites=[site(n, dominio) for n, (_, dominio) in sites.items()],
    )
    for run in runs:
        s.executar(run)
    analise = ServicoAnalise(
        arm,
        WS,
        ofertas=lambda: OFERTAS,
        fonte_restrita=lambda _: False,
        ia=lambda: c.ia.ia,
        agora=c.agora,
        ler_cadastro=lambda: nullcontext(
            lambda n: _linha(n) if n in (CNPJ, filial) else None
        ),
    )
    correr_todas(analise)
    assert analise.acionaveis("p-2") == (2, 2)


def correr_todas(analise):
    for _ in range(20):
        if (run := analise.pendente()) is None:
            return
        analise.executar(run)
    raise AssertionError("a análise não termina")


def segunda_prospeccao(arm, c):
    """Outra prospecção, `p-2`, que investiga o mesmo alvo do cenário."""
    candidato = dados_do_candidato(1)
    candidato["candidato"].update(cnpj=CNPJ, dominio=A)
    gravar_prospeccao(
        arm, WS, run_id="p-2", candidatos=[("osm:node:1", candidato)], ambiguos=[]
    )
    [(_, run)] = (
        novo_servico(arm, None, WS, gerar_id=Contador("p2"))
        .selecionar("p-2", modo="automatica", identidades=None)
        .execucoes
    )
    s = servico(arm, Servidor(**{A: pagina()}), agora=c.agora, ia_com_limite=True)
    s.iniciar("p-2", orcamento=s.consultar("p-2").sugestao, sites=[site(1, A)])
    s.executar(run)
    return run


@pytest.mark.parametrize("ativacao", ["antes", "entre", "depois"])
def test_issue_327_duas_prospeccoes_com_o_mesmo_alvo_contam_um_nas_duas(arm, ativacao):
    plano = {**json.loads(PLANO_JSON), "meta": 1}
    c = Cenario(arm, icp_antes=ativacao == "antes", prospeccao={"plano": plano})
    analise = analise_de(c)
    if ativacao == "entre":
        # A primeira já foi analisada; o worker ainda não a requalificou.
        c.ativar_icp()
    segunda_prospeccao(arm, c)
    correr_todas(analise)
    if ativacao == "depois":
        c.ativar_icp()
        correr_todas(analise)
    assert analise.acionaveis(P) == (1, 1)
    assert analise.acionaveis("p-2") == (1, 1)
    rede = Servidor()
    s = servico(arm, rede, analise=analise, agora=c.agora)
    s.informar_sites(P, [site(2, A), site(3, A)])
    assert s.proxima() is None
    assert not rede.pedidos


class IaQueIntercala(Ia):
    """Roda `antes_de_pontuar` uma vez, entre a preparação e a qualificação."""

    antes_de_pontuar = None

    def fit(self, *args):
        if (intercalar := self.antes_de_pontuar) is not None:
            self.antes_de_pontuar = None
            intercalar()
        return super().fit(*args)


def test_issue_327_passo_da_analise_liga_a_qualificacao_a_propria_prospeccao(
    arm, monkeypatch
):
    # A requalificação refaria o vínculo e esconderia o do passo (R6 do laudo do #454).
    monkeypatch.setattr(ServicoAnalise, "_criar_requalificacao", lambda _: None)
    outro = SimpleNamespace(arm=arm, agora=relogio(), ofertas=OFERTAS, ia=Ia())

    def analisar_a_segunda():
        analise_de(outro).executar(segunda_prospeccao(arm, outro))

    ia = IaQueIntercala()
    ia.antes_de_pontuar = analisar_a_segunda
    c = Cenario(arm, icp_antes=True, ia=ia)
    assert ia.antes_de_pontuar is None, "a segunda análise precisa ter rodado no meio"
    analise = analise_de(c)
    ordem = [
        linha[0]
        for linha in arm.tx.execute(
            "SELECT acao FROM work_item WHERE acao IN ('preparar_analise','qualificar')"
            " ORDER BY rowid"
        )
    ]
    assert ordem == ["preparar_analise", "preparar_analise", "qualificar", "qualificar"]
    # Sem requalificação: o vínculo vem do passo da própria análise.
    assert analise.acionaveis(P) == (1, 1)
    assert analise.acionaveis("p-2") == (1, 1)


def test_meta_alcancada_deixa_as_investigacoes_que_restam_na_fila(arm):
    plano = {**json.loads(PLANO_JSON), "meta": 1}
    c = Cenario(arm, icp_antes=True, prospeccao={"plano": plano})
    assert c.outras, "o cenário precisa de investigações que restam"
    analise = analise_de(c)
    rede = Servidor()
    s = servico(arm, rede, analise=analise, agora=c.agora)
    s.informar_sites(P, [site(2, A), site(3, A)])
    assert s.proxima() is None
    s.executar(c.outras[0])
    lida = s.ler(c.outras[0])
    assert lida.estado == "na_fila" and lida.meta_atingida
    assert lida.aguardando is None
    assert not rede.pedidos
    pagina_ = s.listar(P, depois=None, limite=10)
    assert pagina_.resumo_da_meta.como_dict() == {
        "meta": 1,
        "unidades_acionaveis": 1,
        "leads_acionaveis": 1,
        "atingida": True,
    }
    c.bloquear()
    assert not s.ler(c.outras[0]).meta_atingida
    s.executar(c.outras[0])
    assert s.ler(c.outras[0]).estado == "concluida"


def test_corrigir_claim_requalifica_pelo_worker(arm):
    c = Cenario(arm, icp_antes=True)
    analise = analise_de(c)
    correr(analise)
    assert analise.pendente() is None
    antes = contar(arm, "qualification")
    c.corrigir(c.claim("telefone"), "(11) 5555-0199")
    correr(analise)
    assert contar(arm, "qualification") > antes


def test_issue_321_reanalise_por_regras_no_worker_sem_rede_e_sem_ia(arm, monkeypatch):
    c = Cenario(arm, icp_antes=True)
    analise = analise_de(c)
    correr(analise)
    antes = contar(arm, "qualification")
    c.corrigir(c.claim("telefone"), "(11) 5555-0199")
    chamadas = []

    def proibido(*_, **__):
        chamadas.append(1)
        raise AssertionError("reanálise por regras não usa rede nem IA")

    for nome in ("socket", "create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, nome, proibido)
    c.ia.sim.fit = c.ia.sim.propor = proibido

    correr(analise)

    assert not chamadas
    assert contar(arm, "qualification") > antes
    assert analise.pendente() is None
    (estado,) = arm.tx.execute(
        "SELECT estado FROM investigation_run"
        " WHERE investigation_run_id GLOB 'req-*' ORDER BY rowid DESC LIMIT 1"
    ).fetchone()
    assert estado == "concluida"


def _meta_ja_alcancada(arm):
    plano = {**json.loads(PLANO_JSON), "meta": 1}
    c = Cenario(arm, icp_antes=True, prospeccao={"plano": plano})
    analise = analise_de(c)
    correr(analise)
    s = servico(arm, Servidor(**{A: pagina()}), analise=analise, agora=c.agora)
    assert s.listar(P, depois=None, limite=10).resumo_da_meta.como_dict()["atingida"]
    return c, s


def test_meta_alcancada_nao_para_a_investigacao_que_ja_roda(arm):
    c, s = _meta_ja_alcancada(arm)
    s.informar_sites(P, [site(2, A), site(3, A)])
    s.ciclo.iniciar(WS, c.outras[0])
    assert not s.ler(c.outras[0]).meta_atingida
    s.executar(c.outras[0])
    assert s.ler(c.outras[0]).estado == "concluida"


def test_meta_alcancada_nao_segura_a_atualizacao_pedida(arm):
    c, s = _meta_ja_alcancada(arm)
    nova = s.atualizar(
        P, c.run, orcamento=OrcamentoDaInvestigacao(8, 10 * 1024**2, 0)
    ).investigation_run_id
    lida = s.ler(nova)
    assert lida.estado == "na_fila" and not lida.meta_atingida
    assert s.proxima() == nova
    s.executar(nova)
    assert s.ler(nova).estado == "concluida"


def test_leitura_da_investigacao_nunca_grava_nem_mostra_contato(arm):
    c = Cenario(arm, icp_antes=True)
    analise = analise_de(c)
    s = servico(arm, analise=analise, agora=c.agora)
    c.bloquear()
    tabelas = (*TABELAS, "investigation_run", "work_item", "ranking_policy")
    antes = {t: contar(arm, t) for t in tabelas}
    texto = json.dumps(
        [
            s.ler(c.run).como_dict(),
            s.listar(P, depois=None, limite=10).resumo_da_meta.como_dict(),
        ]
    )
    assert {t: contar(arm, t) for t in tabelas} == antes
    qualificacao = json.dumps(s.ler(c.run).qualificacao)
    chave = arm.chaves_de_marca.obter(WS, c.alvo.tipo, c.alvo.id)
    for segredo in (CNPJ, TELEFONE, "+551155550101", chave.hex()):
        assert segredo not in qualificacao
    assert TELEFONE not in texto


def test_requalificar_mil_alvos_sem_rede_e_sem_ia(arm, monkeypatch):
    c = Cenario(arm, icp_antes=True)

    def proibido(*_, **__):
        raise AssertionError("requalificar não usa rede nem IA")

    original = c.servico._db.ultima_preparacao
    monkeypatch.setattr(
        c.servico._db,
        "ultima_preparacao",
        lambda acao, *_: original(acao, c.alvo.tipo, c.alvo.id),
    )
    monkeypatch.setattr(socket, "socket", proibido)
    monkeypatch.setattr(socket, "create_connection", proibido)
    c.ia.sim.fit = c.ia.sim.propor = proibido
    antes = contar(arm, "qualification")
    empresas = ServicoEmpresas(arm.empresas)
    empresa = arm.tx.execute("SELECT company_id FROM company").fetchone()[0]
    for _ in range(1_000):
        unidade = empresas.registrar_estabelecimento(WS, empresa).entidade
        alvo = Alvo("establishment", unidade.establishment_id)
        assert c.servico.qualificar(alvo, "oferta").criada
    assert contar(arm, "qualification") == antes + 1_000
    assert c.servico.ranquear("oferta").ranking.qualificacoes.keys() == {c.alvo}


def test_complemento_no_maximo_um_por_alvo_com_saldo_fonte_e_sem_repetir():
    a, b = Alvo("company", "a"), Alvo("company", "b")
    faltas = {a: {Gate.CONTATO, Gate.IDENTIDADE}, b: {Gate.CONTATO}}
    fontes = {Gate.IDENTIDADE: ("um",), Gate.CONTATO: ("dois",)}
    assert planejar_complemento(faltas, fontes, saldo=5) == [(a, "um"), (b, "dois")]
    assert planejar_complemento(faltas, fontes, saldo=1) == [(a, "um")]
    assert planejar_complemento(faltas, fontes, saldo=0) == []
    assert planejar_complemento(faltas, {}, saldo=5) == []
    assert (
        planejar_complemento(
            faltas, fontes, tentadas={(a, "um"), (a, "dois"), (b, "dois")}, saldo=5
        )
        == []
    )
