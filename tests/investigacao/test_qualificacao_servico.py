"""O serviço de qualificação sobre uma análise real com site simulado (#327).

Todos os dados são inventados para o teste.
"""

import json
import multiprocessing
import socket
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from catalogo_sintetico import cnpj_sintetico, estabelecimento
from duravel_sintetico import WS
from test_analise_duravel import OFERTAS, Ia, contar, correr, relogio
from test_investigacao_servico import A, C, P, Servidor, selecionar, servico, site

from raio_x.catalogo import Estabelecimento, fonte_rfb
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.empresas import Alvo
from raio_x.evidencias import Dimensao, Natureza, ServicoEvidencias
from raio_x.execucao import gates
from raio_x.execucao.analise import ServicoAnalise
from raio_x.execucao.cadastro import LinhaDoCadastro
from raio_x.execucao.investigacao_modelo import OrcamentoDaInvestigacao
from raio_x.execucao.qualificacao import ServicoQualificacao
from raio_x.frescor import PoliticaFrescor
from raio_x.listas import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.listas.servico import ListasGravadas
from raio_x.oportunidades import OportunidadeRecusada
from raio_x.qualificacao import Estado, Icp, QualificationPolicy
from raio_x.qualificacao.servico import HistoricoDeQualificacoes
from raio_x.ranking.tipos import EstadoDaQualificacao

pytestmark = pytest.mark.integracao

PRAZOS = Path(gates.__file__).parents[1] / "frescor" / "frescor.json"
CNPJ = cnpj_sintetico(374)
OUTRO_CNPJ = cnpj_sintetico(373)
TELEFONE = "(11) 5555-0101"
TRECHO = "Atendimento dedicado a equipes que controlam pedidos"
TABELAS = (
    "qualification",
    "ranking_result",
    "ranking_item",
    "chave_de_marca",
    "claim",
    "claim_evidence",
    "icp",
    "qualification_policy",
    "qualification_policy_ativacao",
)


def pagina(**sobre):
    no = {
        "@type": "Organization",
        "legalName": "Oficina Modelo",
        "taxID": CNPJ,
        "telephone": TELEFONE,
        **sobre,
    }
    no = {k: v for k, v in no.items() if v is not None}
    return (
        f'<script type="application/ld+json">{json.dumps(no)}</script><p>{TRECHO}</p>'
    )


class Cenario:
    """Uma investigação e uma análise reais de um alvo com CNPJ, com site e IA simulados."""

    def __init__(
        self,
        arm,
        *,
        pag=None,
        situacao="ativa",
        fonte="2026-11",
        ia=None,
        com_ia=True,
        ofertas=OFERTAS,
        icp_antes=False,
        prospeccao=None,
    ):
        self.arm, self.ofertas = arm, ofertas
        self.agora = agora = relogio()
        linha = LinhaDoCadastro(
            Estabelecimento(
                **estabelecimento(
                    374,
                    situacao_cadastral=situacao,
                    nome_empresarial="Oficina Modelo",
                )
            ),
            fonte=fonte_rfb("").fonte,
            versao_fonte=fonte,
        )
        self.run, *self.outras = selecionar(arm, cnpj=CNPJ, **(prospeccao or {}))
        s = servico(
            arm,
            Servidor(**{A: pag or pagina()}),
            agora=agora,
            ia_com_limite=True,
        )
        s.iniciar(
            P,
            orcamento=OrcamentoDaInvestigacao(8, 30 * 1024**2, 400_000),
            sites=[site(1, A)],
        )
        s.executar(self.run)
        self.investigacao = s
        self.ia = ia or Ia()
        if icp_antes:
            historico = HistoricoDeQualificacoes(
                arm.qualificacoes, lambda _ws, r: r, agora=agora
            )
            historico.gravar_icp(Icp(WS, "icp", 1, ("uf:um_de:RJ",)))
            historico.ativar_icp(WS, "icp", 1, autor="pessoa")
        correr(
            ServicoAnalise(
                arm,
                WS,
                ofertas=lambda: self.ofertas,
                fonte_restrita=lambda _: False,
                ia=lambda: self.ia.ia if com_ia else None,
                agora=agora,
                ler_cadastro=lambda: nullcontext(
                    lambda n: linha if n == CNPJ else None
                ),
            )
        )
        tipo, alvo_id = arm.tx.execute(
            "SELECT alvo_tipo, alvo_id FROM claim LIMIT 1"
        ).fetchone()
        self.alvo = Alvo(tipo, alvo_id)
        self.servico = ServicoQualificacao(
            arm,
            WS,
            ofertas=lambda: self.ofertas,
            fonte_restrita=lambda _: False,
            agora=agora,
        )
        self.historico = HistoricoDeQualificacoes(
            arm.qualificacoes, lambda _ws, r: r, agora=agora
        )
        self.evidencias = ServicoEvidencias(
            arm.evidencias,
            arm.observacoes,
            fonte_restrita=lambda _: False,
            agora=agora,
        )
        self.listas = ListasGravadas(
            arm.listas,
            vigente=lambda *_: None,
            contatos=lambda *_: None,
            agora=agora,
        )

    def ativar_icp(self, *criterios, versao=1):
        self.historico.gravar_icp(Icp(WS, "icp", versao, criterios or ("uf:um_de:RJ",)))
        self.historico.ativar_icp(WS, "icp", versao, autor="pessoa")

    def qualificar(self):
        return self.servico.qualificar(self.alvo, "oferta")

    def estado(self):
        return self.servico.situacao_vigente(self.alvo, "oferta").estado

    def claim(self, campo, prefixo=""):
        return next(
            linha["claim_id"]
            for linha in self.arm.evidencias.listar_claims_do_alvo(
                WS, self.alvo.tipo, self.alvo.id
            )
            if linha["campo"] == campo and linha["claim_id"].startswith(prefixo)
        )

    def corrigir(self, claim_id, valor):
        self.evidencias.registrar_revisao(
            WS, claim_id, revisor="pessoa", motivo="teste", valor_corrigido=valor
        )

    def bloquear(self, tipo=TipoDeBloqueio.TELEFONE, valor=TELEFONE):
        return self.listas.bloquear(
            WS, tipo, valor, MotivoDoBloqueio.PEDIDO_DO_CONTATO, autor="pessoa"
        )


def resultados(qualificacao):
    return {g.gate.value: g.resultado.value for g in qualificacao.gates}


def contagens(arm):
    return {t: contar(arm, t) for t in TABELAS}


def test_os_oito_gates_passam_e_o_alvo_entra_no_ranking(arm):
    c = Cenario(arm)
    c.ativar_icp()
    feito = c.qualificar()
    assert set(resultados(feito.qualificacao).values()) == {"passou"}
    assert len(feito.qualificacao.gates) == 8
    assert c.estado() is Estado.ACTIONABLE
    ranking = c.servico.ranquear("oferta").ranking
    assert [x.unidade.alvo for x in ranking.resultado.ordem] == [c.alvo]
    assert ranking.qualificacoes == {c.alvo: feito.qualificacao.qualification_id}


def _sem_cnpj_no_site(c):
    c.ativar_icp()


def _cnpj_corrigido(c):
    c.ativar_icp()
    c.corrigir(c.claim("cnpj", "site-"), OUTRO_CNPJ)


def _icp_de_outra_uf(c):
    c.ativar_icp("uf:um_de:SP")


def _criterio_fora_da_forma(c):
    c.ativar_icp("uf:qualquer")


def _limiar_acima_da_nota(c):
    c.ativar_icp()
    c.historico.gravar_politica(QualificationPolicy(WS, "da-pessoa", 1, 10))
    c.historico.ativar_politica(WS, "da-pessoa", 1, autor="pessoa")


def _oferta_mudou(c):
    c.ativar_icp()
    c.ofertas = (
        type(OFERTAS[0])(
            WS, "oferta", "Outra", "", "Outro problema", ("Outra", "Outros"), "v2"
        ),
    )


def _telefone_bloqueado(c):
    c.ativar_icp()
    c.bloquear()


def _contato_ilegivel(c):
    c.ativar_icp()
    c.evidencias.registrar_claim(
        WS,
        alvo=c.alvo,
        campo="telefone",
        valor="sem numero",
        dimensao=list(Dimensao)[0],
        natureza=Natureza.FATO,
    )


class NotaCinco(Ia):
    def __init__(self):
        super().__init__()
        self.sim.nota = 5


class SemDados(Ia):
    def __init__(self):
        super().__init__()
        self.sim.nota = None


CASOS = {
    "identidade_desconhecida": (
        {"pag": pagina(taxID=None)},
        _sem_cnpj_no_site,
        "identidade",
        "desconhecido",
    ),
    "identidade_falhou": ({}, _cnpj_corrigido, "identidade", "falhou"),
    "cadastro_baixado": (
        {"situacao": "baixada"},
        _sem_cnpj_no_site,
        "cadastro_ativo",
        "falhou",
    ),
    "cadastro_vencido": (
        {"fonte": "2026-01"},
        _sem_cnpj_no_site,
        "cadastro_ativo",
        "desconhecido",
    ),
    "icp_falhou": ({}, _icp_de_outra_uf, "icp", "falhou"),
    "icp_desconhecido": ({}, _criterio_fora_da_forma, "icp", "desconhecido"),
    "fit_falhou": ({"ia": NotaCinco}, _limiar_acima_da_nota, "fit", "falhou"),
    "fit_desconhecido": (
        {"ia": SemDados},
        _sem_cnpj_no_site,
        "fit",
        "desconhecido",
    ),
    "oportunidade_sem_ia": (
        {"com_ia": False},
        _sem_cnpj_no_site,
        "oportunidade",
        "desconhecido",
    ),
    "oportunidade_vencida": ({}, _oferta_mudou, "oportunidade", "desconhecido"),
    "abordagem_vencida": ({}, _oferta_mudou, "abordagem", "desconhecido"),
    "contato_ausente": (
        {"pag": pagina(telephone=None)},
        _sem_cnpj_no_site,
        "contato",
        "desconhecido",
    ),
    "email_de_agencia": (
        {"pag": pagina(telephone=None, email="contato@agencia.example")},
        _sem_cnpj_no_site,
        "contato",
        "desconhecido",
    ),
    "bloqueios_bloqueado": ({}, _telefone_bloqueado, "bloqueios", "bloqueado"),
    "bloqueios_desconhecido": ({}, _contato_ilegivel, "bloqueios", "desconhecido"),
}


@pytest.mark.parametrize("caso", CASOS)
def test_um_gate_sem_passar_nao_e_acionavel_nem_entra_no_ranking(arm, caso):
    opcoes, preparar, gate, esperado = CASOS[caso]
    if "ia" in opcoes:
        opcoes = {**opcoes, "ia": opcoes["ia"]()}
    c = Cenario(arm, **opcoes)
    preparar(c)
    feito = c.qualificar()
    assert resultados(feito.qualificacao)[gate] == esperado
    assert feito.qualificacao.estado is not Estado.ACTIONABLE
    assert c.estado() is not Estado.ACTIONABLE
    assert c.servico.ranquear("oferta") is None
    assert contar(arm, "ranking_result") == 0


def test_o_email_de_agencia_foi_lido_e_mesmo_assim_nao_serve_de_contato(arm):
    c = Cenario(arm, pag=pagina(telephone=None, email="contato@agencia.example"))
    assert c.claim("email", "site-")


def test_sem_icp_ativo_nada_e_gravado_e_ativar_permite_qualificar(arm):
    c = Cenario(arm)
    antes = contagens(arm)
    assert c.qualificar() is None
    assert contagens(arm) == antes
    c.ativar_icp()
    assert c.qualificar().criada
    assert c.estado() is Estado.ACTIONABLE


def test_repetir_nao_grava_outra_qualificacao_nem_outro_ranking(arm):
    c = Cenario(arm)
    c.ativar_icp()
    assert c.qualificar().criada
    assert c.servico.ranquear("oferta").criado
    antes = contagens(arm)
    c.agora.avancar(seconds=1)
    assert not c.qualificar().criada
    assert not c.servico.ranquear("oferta").criado
    assert contagens(arm) == antes


def test_leitura_nunca_grava(arm):
    c = Cenario(arm)
    c.ativar_icp()
    c.qualificar()
    c.bloquear()
    antes = contagens(arm)
    assert c.estado() is Estado.BLOCKED
    assert contagens(arm) == antes


def test_bloqueio_tira_do_ranking_e_desfeito_volta_depois_de_requalificar(arm):
    c = Cenario(arm)
    c.ativar_icp()
    c.qualificar()
    bloqueio = c.bloquear()
    assert c.estado() is Estado.BLOCKED
    assert c.servico.ranquear("oferta") is None
    assert c.qualificar().qualificacao.estado is Estado.BLOCKED
    c.listas.desfazer(WS, bloqueio.bloqueio_id, autor="pessoa")
    assert c.estado() is not Estado.ACTIONABLE
    c.qualificar()
    assert c.estado() is Estado.ACTIONABLE
    assert c.servico.ranquear("oferta")


@pytest.mark.parametrize("campo", ["cnpj", "telefone", "uf"])
def test_correcao_humana_deixa_vencida_e_fora_do_ranking(arm, campo):
    c = Cenario(arm)
    c.ativar_icp()
    c.qualificar()
    novo = {"cnpj": OUTRO_CNPJ, "telefone": "(11) 5555-0199", "uf": "SP"}[campo]
    c.corrigir(c.claim(campo, "site-" if campo == "cnpj" else ""), novo)
    assert c.estado() is Estado.STALE
    assert c.servico.ranquear("oferta") is None


def test_vale_no_instante_do_vencimento_e_vence_um_microssegundo_depois(arm):
    c = Cenario(arm)
    c.ativar_icp()
    vence = c.qualificar().qualificacao.valida_ate
    c.agora.agora = vence
    assert c.estado() is Estado.ACTIONABLE
    assert c.servico.ranquear("oferta")
    c.agora.agora = vence + timedelta(microseconds=1)
    assert c.estado() is Estado.STALE
    assert c.servico.ranquear("oferta") is None


def _contato_restrito(c, monkeypatch):
    """A fonte do telefone passa a ser restrita: as evidências dele, e só elas."""
    do_telefone = {
        r["evidence_id"] for r in c.arm.evidencias.listar_refs(WS, c.claim("telefone"))
    }
    assert do_telefone
    obter = c.arm.evidencias.obter_evidencia

    def restrita(ws, evidence_id):
        linha = obter(ws, evidence_id)
        if evidence_id in do_telefone:
            return {**dict(linha), "restrita": 1, "trecho": None}
        return linha

    monkeypatch.setattr(c.arm.evidencias, "obter_evidencia", restrita)


@pytest.mark.parametrize("caso", ["vencido", "restrito"])
def test_issue_321_contato_vencido_ou_restrito_nunca_e_actionable(
    arm, monkeypatch, caso
):
    c = Cenario(arm)
    c.ativar_icp()
    # Só o telefone vence antes dos outros dados, para o gate que reprova ser o dele.
    prazos = json.loads(PRAZOS.read_text(encoding="utf-8"))
    prazos["campos"]["telefone"] = prazos["padrao"] = 3
    c.servico._frescor = PoliticaFrescor.carregar(prazos)
    no_prazo = c.qualificar().qualificacao
    assert no_prazo.estado is Estado.ACTIONABLE

    if caso == "vencido":
        c.agora.agora = no_prazo.valida_ate + timedelta(microseconds=1)
    else:
        _contato_restrito(c, monkeypatch)

    depois = c.qualificar().qualificacao
    assert depois.estado is not Estado.ACTIONABLE
    assert c.estado() is not Estado.ACTIONABLE
    # O par no prazo passa o gate; vencido ou restrito, o contato deixa de valer.
    assert resultados(no_prazo)["contato"] == "passou"
    assert resultados(depois)["contato"] == "desconhecido"
    assert c.servico.ranquear("oferta") is None


def test_contato_que_fica_ilegivel_vence_a_leitura(arm):
    c = Cenario(arm)
    c.ativar_icp()
    c.qualificar()
    # Nenhuma referência gravada muda; só a lista de contatos deixa de ser conferível.
    _contato_ilegivel(c)
    assert c.estado() is Estado.STALE


def test_identidade_que_deixa_de_valer_vence_a_leitura(arm, monkeypatch):
    c = Cenario(arm)
    c.ativar_icp()
    c.qualificar()
    original = c.servico._montar

    def sem_identidade(*args):
        montada = original(*args)
        entrada = replace(montada.entrada, identidade=None)
        return replace(montada, entrada=entrada)

    monkeypatch.setattr(c.servico, "_montar", sem_identidade)
    assert c.estado() is Estado.STALE


def test_o_fit_vale_no_instante_do_vencimento_dele(arm):
    c = Cenario(arm)
    c.ativar_icp()
    qualificacao = c.qualificar().qualificacao
    coleta = c.servico._coletar(c.alvo, "oferta", qualificacao.icp, ())
    vence = min(
        c.servico._frescor.avaliar(
            "evidencia_de_fit",
            "site",
            coletado_em=datetime.fromisoformat(e.coletada_em),
            agora=c.agora(),
        ).vence_em
        for e in coleta.dados.evidencias_do_fit
    )
    c.agora.agora = vence
    assert c.servico._montar(coleta.dados, b"k" * 32).entrada.fit.nota is not None
    c.agora.agora = vence + timedelta(microseconds=1)
    assert c.servico._montar(coleta.dados, b"k" * 32).entrada.fit.nota is None


def test_chave_descartada_vence_a_marca_e_requalificar_cria_outra(arm):
    c = Cenario(arm)
    c.ativar_icp()
    primeira = c.qualificar().qualificacao
    chave = arm.chaves_de_marca.obter(WS, c.alvo.tipo, c.alvo.id)
    arm.chaves_de_marca.apagar(WS, c.alvo.tipo, c.alvo.id)
    assert c.estado() is Estado.STALE
    assert c.servico.ranquear("oferta") is None
    nova = c.qualificar()
    assert nova.criada
    assert nova.qualificacao.qualification_id != primeira.qualification_id
    assert arm.chaves_de_marca.obter(WS, c.alvo.tipo, c.alvo.id) != chave
    assert c.estado() is Estado.ACTIONABLE


def test_a_politica_ativa_de_uma_pessoa_vale_e_nenhuma_outra_e_criada(arm):
    c = Cenario(arm)
    c.ativar_icp()
    c.historico.gravar_politica(QualificationPolicy(WS, "da-pessoa", 1, 7))
    c.historico.ativar_politica(WS, "da-pessoa", 1, autor="pessoa")
    antes = contar(arm, "qualification_policy")
    assert c.qualificar().qualificacao.politica.policy_id == "da-pessoa"
    assert contar(arm, "qualification_policy") == antes


def test_rascunho_da_pessoa_fica_e_a_do_sistema_usa_o_proximo_numero(arm):
    c = Cenario(arm)
    c.ativar_icp()
    rascunho = QualificationPolicy(WS, "politica", 1, 10)
    c.historico.gravar_politica(rascunho)
    usada = c.qualificar().qualificacao.politica
    assert (usada.policy_id, usada.versao, usada.limiar_de_fit) == ("politica", 2, 5)
    assert c.historico.gravar_politica(rascunho) is False
    ativacoes = contar(arm, "qualification_policy_ativacao")
    c.qualificar()
    assert contar(arm, "qualification_policy_ativacao") == ativacoes


def test_os_estados_da_qualificacao_e_do_ranking_sao_os_mesmos():
    assert {e.value for e in Estado} == {e.value for e in EstadoDaQualificacao}


def test_requalificar_mil_vezes_sem_rede_e_sem_ia(arm, monkeypatch):
    c = Cenario(arm)
    c.ativar_icp()
    c.qualificar()

    def proibido(*_, **__):
        raise AssertionError("requalificar não usa rede nem IA")

    monkeypatch.setattr(socket, "socket", proibido)
    monkeypatch.setattr(socket, "create_connection", proibido)
    c.ia.sim.fit = c.ia.sim.propor = proibido
    for _ in range(1_000):
        assert not c.qualificar().criada


def test_nenhum_contato_cnpj_ou_chave_no_que_so_se_acrescenta(arm, caplog):
    c = Cenario(arm)
    c.ativar_icp()
    feito = c.qualificar()
    ranking = c.servico.ranquear("oferta")
    chave = arm.chaves_de_marca.obter(WS, c.alvo.tipo, c.alvo.id)
    gravado = "".join(
        str(tuple(linha))
        for tabela in (
            "qualification",
            "ranking_result",
            "ranking_item",
            "qualification_policy",
            "qualification_policy_ativacao",
            "qualification_vigencia",
            "gate_result",
            "gate_result_claim",
            "gate_result_evidencia",
        )
        for linha in arm.tx.execute(f"SELECT * FROM {tabela}")  # noqa: S608
    )
    texto = gravado + repr(feito) + repr(ranking) + caplog.text
    for segredo in (CNPJ, TELEFONE, "+551155550101", chave.hex(), repr(chave)):
        assert segredo not in texto


def _bloquear_em_outro_processo(pasta, tentando, feito):
    arm = ArmazenamentoSqlite.abrir(pasta)
    listas = ListasGravadas(
        arm.listas, vigente=lambda *_: None, contatos=lambda *_: None
    )
    tentando.set()
    listas.bloquear(
        WS,
        TipoDeBloqueio.TELEFONE,
        TELEFONE,
        MotivoDoBloqueio.PEDIDO_DO_CONTATO,
        autor="pessoa",
    )
    feito.set()
    arm.fechar()


def test_bloqueio_de_outro_processo_durante_a_qualificacao_nao_fica_acionavel(
    tmp_path, monkeypatch
):
    arm = ArmazenamentoSqlite.abrir(tmp_path / "dados")
    c = Cenario(arm)
    c.ativar_icp()
    ctx = multiprocessing.get_context("spawn")
    tentando, feito = ctx.Event(), ctx.Event()
    outro = ctx.Process(
        target=_bloquear_em_outro_processo,
        args=(tmp_path / "dados", tentando, feito),
    )
    montar = gates.montar

    def montar_com_bloqueio_no_meio(*args, **kwargs):
        montada = montar(*args, **kwargs)
        outro.start()
        assert tentando.wait(30)
        # A transação está aberta: o outro processo espera, não entra no meio.
        assert not feito.wait(0.5)
        return montada

    monkeypatch.setattr(gates, "montar", montar_com_bloqueio_no_meio)
    c.qualificar()
    monkeypatch.undo()
    outro.join(30)
    assert outro.exitcode == 0 and feito.is_set()
    assert c.estado() is Estado.BLOCKED
    assert c.servico.ranquear("oferta") is None
    arm.fechar()


def _qualificar_em_outro_processo(pasta, alvo, tentando, feito):
    arm = ArmazenamentoSqlite.abrir(pasta)
    servico = ServicoQualificacao(
        arm,
        WS,
        ofertas=lambda: OFERTAS,
        fonte_restrita=lambda _: False,
        agora=lambda: datetime.now(UTC),
    )
    tentando.set()
    servico.qualificar(Alvo(*alvo), "oferta")
    feito.set()
    arm.fechar()


def test_duas_qualificacoes_ao_mesmo_tempo_nao_mexem_na_politica_da_pessoa(
    tmp_path, monkeypatch
):
    arm = ArmazenamentoSqlite.abrir(tmp_path / "dados")
    c = Cenario(arm)
    c.ativar_icp()
    c.historico.gravar_politica(QualificationPolicy(WS, "da-pessoa", 1, 7))
    c.historico.ativar_politica(WS, "da-pessoa", 1, autor="pessoa")
    tabelas = ("qualification_policy", "qualification_policy_ativacao")
    antes = [contar(arm, t) for t in tabelas]
    ctx = multiprocessing.get_context("spawn")
    tentando, feito = ctx.Event(), ctx.Event()
    outro = ctx.Process(
        target=_qualificar_em_outro_processo,
        args=(tmp_path / "dados", (c.alvo.tipo, c.alvo.id), tentando, feito),
    )
    montar = gates.montar

    def montar_com_outro_no_meio(*args, **kwargs):
        outro.start()
        assert tentando.wait(30)
        assert not feito.wait(0.5)
        return montar(*args, **kwargs)

    monkeypatch.setattr(gates, "montar", montar_com_outro_no_meio)
    c.qualificar()
    monkeypatch.undo()
    outro.join(30)
    assert outro.exitcode == 0 and feito.is_set()
    assert [contar(arm, t) for t in tabelas] == antes
    arm.fechar()


def test_icp_e_bloqueio_de_outro_workspace_nao_valem(arm):
    c = Cenario(arm)
    c.historico.gravar_icp(Icp("ws-vizinho", "icp", 1, ("uf:um_de:RJ",)))
    c.historico.ativar_icp("ws-vizinho", "icp", 1, autor="pessoa")
    assert c.qualificar() is None
    c.ativar_icp()
    c.listas.bloquear(
        "ws-vizinho",
        TipoDeBloqueio.TELEFONE,
        TELEFONE,
        MotivoDoBloqueio.PEDIDO_DO_CONTATO,
        autor="pessoa",
    )
    assert c.qualificar().qualificacao.estado is Estado.ACTIONABLE


def test_oferta_de_outro_workspace_recusa_tudo(arm):
    c = Cenario(arm)
    c.ativar_icp()
    o = OFERTAS[0]
    c.ofertas = (type(o)("ws-vizinho", o.oferta_id, "Outra", "", "x", ("y",), "v1"),)
    antes = contagens(arm)
    with pytest.raises(OportunidadeRecusada):
        c.qualificar()
    assert contagens(arm) == antes


def test_a_montagem_recebe_so_as_evidences_do_registro_do_fit(arm, monkeypatch):
    c = Cenario(arm)
    c.ativar_icp()
    recebidas = []
    montar = gates.montar

    def espiar(dados, **opcoes):
        recebidas.append(dados)
        return montar(dados, **opcoes)

    monkeypatch.setattr(gates, "montar", espiar)
    c.qualificar()
    gravada = c.servico._oportunidades.vigente(WS, c.alvo, "oferta")
    do_fit = {e.evidence_id for e in recebidas[0].evidencias_do_fit}
    assert do_fit == set(gravada.fit.evidence_ids)
    # Há outras Evidences válidas do mesmo alvo, e nenhuma delas sustenta a nota.
    assert contar(arm, "claim_evidence") > len(do_fit)
    assert recebidas[0].oferta_do_briefing == "oferta"
    assert recebidas[0].oportunidade_vencida is False


def test_dominio_bloqueado_entre_varios_lidos_bloqueia(arm, monkeypatch):
    c = Cenario(arm)
    c.ativar_icp()
    monkeypatch.setattr(
        type(c.servico._db),
        "dominios_dos_snapshots",
        lambda *_: [A, C],
    )
    c.bloquear(TipoDeBloqueio.DOMINIO, C)
    assert c.qualificar().qualificacao.estado is Estado.BLOCKED


def test_sem_dominio_conhecido_os_bloqueios_ficam_desconhecidos(arm, monkeypatch):
    c = Cenario(arm)
    c.ativar_icp()
    monkeypatch.setattr(type(c.servico._db), "dominios_dos_snapshots", lambda *_: [])
    assert resultados(c.qualificar().qualificacao)["bloqueios"] == "desconhecido"


def test_o_mesmo_telefone_em_dois_workspaces_gera_marcas_diferentes(arm):
    c = Cenario(arm)
    c.ativar_icp()
    c.qualificar()
    situacao = c.evidencias.situacao_por_politica(
        WS, c.claim("telefone"), politica=c.servico._frescor
    )
    daqui = arm.chaves_de_marca.obter(WS, c.alvo.tipo, c.alvo.id)
    de_la = arm.chaves_de_marca.obter_ou_criar("ws-vizinho", c.alvo.tipo, c.alvo.id)
    assert gates.marca_no_gate(situacao, daqui) != gates.marca_no_gate(situacao, de_la)


def test_issue_327_qualifica_sobre_a_analise_refeita(arm):
    """A análise refeita (#326) não tem investigação própria: vale a da origem."""
    c = Cenario(arm)
    c.ativar_icp()
    assert c.qualificar().qualificacao.estado is Estado.ACTIONABLE
    c.ofertas = tuple(
        replace(o, descricao="Ordenar pedidos do balcão") for o in OFERTAS
    )
    analise = ServicoAnalise(
        arm,
        WS,
        ofertas=lambda: c.ofertas,
        fonte_restrita=lambda _: False,
        ia=lambda: c.ia.ia,
        agora=c.agora,
        ler_cadastro=lambda: nullcontext(lambda _: None),
    )
    assert analise.reanalisar(P, tokens=400_000).criada
    correr(analise)
    feito = c.qualificar()
    assert feito.qualificacao.estado is Estado.ACTIONABLE
    assert c.estado() is Estado.ACTIONABLE
