"""A exportação confere os Leads em lote e fora da transação de escrita (#509).

Sem dublê na leitura nem na gravação: a ligação real da `cli`, o SQLite de verdade e outra conexão
escrevendo no meio. Os ganchos só marcam o instante em que ela escreve. Todos os dados são
inventados.
"""

import csv
import io
import shutil
import sqlite3
from contextlib import contextmanager

import pytest
from duravel_sintetico import WS
from fastapi.testclient import TestClient
from test_acionaveis_api import (
    incluir,
    ofertas_do_cenario,  # noqa: F401 — fixture
)
from test_issue_471_leitura_em_lote import muitos

from raio_x.cli import _qualificacao_das_listas, ligar_exportacoes, ligar_listas
from raio_x.db.sqlite import ARQUIVO_TRANSACIONAL, ArmazenamentoSqlite, pasta_do_banco
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.erros import BancoOcupado
from raio_x.evidencias import Dimensao, Natureza
from raio_x.evidencias.servico import ServicoEvidencias
from raio_x.execucao.qualificacao import ServicoQualificacao
from raio_x.exportar import Exportacoes, Finalidade, Unidade
from raio_x.listas import MotivoDoBloqueio, MotivoDoHistorico, TipoDeBloqueio
from raio_x.listas.servico import ListasGravadas
from raio_x.observacoes import ServicoObservacoes
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao

LEADS = 10
SITE = "Sites das empresas (HTTPX + lxml, Extruct)"
LEADS_DA_LISTA = "/api/listas/lista-1/leads"


@pytest.fixture(scope="module")
def semente(tmp_path_factory):
    """Dez Leads investigados e qualificados. Montar é o que custa: uma vez só (L-042)."""
    saida = tmp_path_factory.mktemp("semente") / "saida"
    with (
        pytest.MonkeyPatch.context() as monkeypatch,
        ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm,
    ):
        c = muitos(arm, monkeypatch, [], LEADS)
    return saida, c


class Cena:
    """A aplicação com a ligação real da `cli` e os Leads numa lista."""

    def __init__(self, saida, c):
        self.saida, self.c = saida, c
        self.arquivo = pasta_do_banco(saida) / ARQUIVO_TRANSACIONAL
        ligacao = _qualificacao_das_listas(saida, WS, agora=c.agora)
        app = criar_app(
            saida,
            dist=saida / "dist",
            listas=ligar_listas(saida, WS, **ligacao),
            exportacoes=ligar_exportacoes(saida, WS, agora=c.agora),
        )
        self.cliente = TestClient(app)
        nova = {"list_id": "lista-1", "nome": "Lista sintética", "oferta_id": "oferta"}
        assert self.cliente.post("/api/listas", json=nova).status_code == 200
        incluir(self.cliente, c.alvos)

    def previa(self):
        pedido = {"list_id": "lista-1", "leads": None}
        resposta = self.cliente.post("/api/exportacoes/previa", json=pedido)
        assert resposta.status_code == 200, resposta.text
        itens = resposta.json()["itens"]
        assert [x["incluido"] for x in itens] == [True] * LEADS
        return itens

    def gerar(self, itens):
        campos = ("alvo_tipo", "alvo_id", "oferta_id", "assinatura")
        pedido = {
            "list_id": "lista-1",
            "finalidade": "prospeccao_comercial",
            "confirmado": True,
            "leads": [{k: x[k] for k in campos} for x in itens],
            "marcar_entregue": True,
        }
        return self.cliente.post("/api/exportacoes", json=pedido)

    def gerada(self, itens):
        resposta = self.gerar(itens)
        assert resposta.status_code == 200, resposta.text
        return resposta.json()

    def outra(self):
        """Outra conexão com o mesmo banco, que desiste logo se a escrita estiver presa."""
        return ArmazenamentoSqlite.abrir(
            pasta_do_banco(self.saida), busy_timeout_ms=200
        )

    def listas(self, arm):
        """As listas com o relógio de verdade, como a aplicação grava as dela."""
        return ListasGravadas(
            arm.listas.para_bloqueio(Exportacoes.de_plataforma),
            vigente=lambda *_: None,
            contatos=lambda *_: None,
        )

    def bloquear(self, tipo, valor):
        with self.outra() as arm:
            motivo = MotivoDoBloqueio.PEDIDO_DO_CONTATO
            self.listas(arm).bloquear(WS, tipo, valor, motivo, autor="pessoa")

    def retirar(self, item, escopo="geral"):
        alvo = Alvo(item["alvo_tipo"], item["alvo_id"])
        with self.outra() as arm:
            self.listas(arm).remover_varios(
                WS,
                "lista-1",
                [(alvo, escopo)],
                motivo=MotivoDoHistorico.RETIRADA_MANUAL,
            )

    def corrigir_o_telefone(self, item, valor):
        with self.outra() as arm:
            [claim_id] = arm.tx.execute(
                "SELECT claim_id FROM claim WHERE workspace_id=? AND alvo_id=?"
                " AND campo='telefone'",
                (WS, item["alvo_id"]),
            ).fetchone()
            _evidencias(arm).registrar_revisao(
                WS,
                claim_id,
                revisor="Pessoa",
                motivo="Conferido por telefone",
                valor_corrigido=valor,
            )

    def ler_outro_site(self, item, dominio):
        """Uma leitura como a da fila: observação sem alvo, Claim com alvo e prova da página."""
        pagina, trecho = f"https://{dominio}/", "Atendimento sintético"
        with self.outra() as arm:
            agora = self.c.agora()
            arm.execucao.inserir_execucao(
                WS, "avulsa", "avulsa", None, agora.isoformat()
            )
            empresas = ServicoEmpresas(arm.empresas, novo_id=lambda: "sem-uso")
            recurso = empresas.registrar_recurso(WS, "dominio", dominio).entidade
            observacoes = ServicoObservacoes(arm.observacoes)
            ocorrencia = observacoes.registrar_ocorrencia(
                WS,
                recurso,
                fonte=SITE,
                referencia_de_origem=pagina,
                execucao="avulsa",
                politica_fonte=SITE,
            ).entidade
            snapshot = observacoes.registrar_snapshot(
                WS, ocorrencia, f"<p>{trecho}</p>".encode(), capturado_em=agora
            ).entidade
            evidencias = _evidencias(arm)
            evidencias.registrar_claim(
                WS,
                alvo=Alvo(item["alvo_tipo"], item["alvo_id"]),
                campo="canal_de_atendimento",
                valor=trecho,
                dimensao=Dimensao.COMERCIAL,
                natureza=Natureza.FATO,
                claim_id="claim-do-outro-site",
            )
            evidencias.registrar_evidencia(
                WS,
                snapshot_id=snapshot.snapshot_id,
                trecho=trecho,
                url_origem=pagina,
                tipo="observado",
                evidence_id="ev-do-outro-site",
            )
            evidencias.vincular(WS, "claim-do-outro-site", "ev-do-outro-site")

    def entregues(self):
        with self.outra() as arm:
            linhas = arm.tx.execute("SELECT alvo_id, escopo FROM delivery_history")
            return sorted(tuple(x) for x in linhas)

    def gravados(self):
        """Exportações e Leads gravados."""
        with self.outra() as arm:
            return tuple(
                arm.tx.execute(sql).fetchone()[0]
                for sql in (
                    "SELECT count(*) FROM export_run",
                    "SELECT count(*) FROM export_member",
                )
            )


def _evidencias(arm):
    return ServicoEvidencias(
        arm.evidencias, arm.observacoes, fonte_restrita=lambda _: False
    )


@pytest.fixture
def cena(semente, tmp_path, ofertas_do_cenario):  # noqa: F811
    """Cada teste escreve na própria cópia da semente."""
    origem, c = semente
    saida = tmp_path / "saida"
    shutil.copytree(origem, saida)
    ofertas_do_cenario.append(c)
    return Cena(saida, c)


def linhas(corpo):
    """As linhas do arquivo, por coluna."""
    texto = corpo["arquivo"]["conteudo"].removeprefix("\ufeff")
    return list(csv.DictReader(io.StringIO(texto, newline=""), delimiter=";"))


def depois_da_conferencia(monkeypatch, acao, vezes=1):
    """Roda `acao` entre a conferência e a gravação, nas primeiras `vezes` conferências."""
    conferencias = []
    avaliar = Exportacoes._avaliar

    def avaliar_e_agir(*argumentos):
        previa = avaliar(*argumentos)
        conferencias.append(previa)
        if len(conferencias) <= vezes:
            acao()
        return previa

    monkeypatch.setattr(Exportacoes, "_avaliar", avaliar_e_agir)
    return conferencias


def no_meio_da_conferencia(monkeypatch, acao):
    """Roda `acao` uma vez, com o primeiro Lead conferido e os outros por conferir."""
    conferidos = []
    membro = Exportacoes._membro

    def conferir_e_agir(*argumentos, **nomeados):
        lido = membro(*argumentos, **nomeados)
        conferidos.append(lido)
        if len(conferidos) == 1:
            acao()
        return lido

    monkeypatch.setattr(Exportacoes, "_membro", conferir_e_agir)
    return conferidos


def impaciente(monkeypatch):
    """A espera pela escrita cai para 100 ms: o teste não precisa dos 5 s de produção."""
    abrir = ArmazenamentoSqlite.abrir
    monkeypatch.setattr(
        ArmazenamentoSqlite,
        "abrir",
        lambda pasta, **opcoes: abrir(pasta, **{"busy_timeout_ms": 100, **opcoes}),
    )


def prender(arquivo):
    """Outra conexão segura a escrita do banco até ser fechada."""
    conexao = sqlite3.connect(arquivo, isolation_level=None, check_same_thread=False)
    conexao.execute("BEGIN IMMEDIATE")
    return conexao


def codigo(resposta):
    return resposta.status_code, resposta.json()["detail"]["codigo"]


def conferir_fora(cena, corpo, item, motivo):
    """O Lead ficou fora com o motivo: não está no arquivo nem foi marcado; os outros, sim."""
    sairam = corpo["diferenca"]["sairam"]
    assert [(x["alvo_id"], x["motivo"]) for x in sairam] == [(item["alvo_id"], motivo)]
    no_arquivo = [x["alvo_id"] for x in linhas(corpo)]
    assert item["alvo_id"] not in no_arquivo and len(no_arquivo) == LEADS - 1
    assert corpo["entrega"] == {"pedida": True, "marcados": LEADS - 1, "falha": None}
    assert sorted(no_arquivo) == [alvo for alvo, _ in cena.entregues()]


# ------------------------------------------------------------------ fora da escrita


@pytest.mark.parametrize("operacao", ["gerar", "repetir"])
def test_issue_509_outra_conexao_grava_durante_a_conferencia(
    cena, monkeypatch, operacao
):
    itens = cena.previa()
    original = cena.gerada(itens)["exportacao"]["export_id"]
    recusas = []

    def gravar():
        with cena.outra() as arm:
            try:
                cena.listas(arm).criar_lista(WS, "outra", "oferta", "Outra lista")
            except BancoOcupado as erro:
                recusas.append(erro)

    conferidos = no_meio_da_conferencia(monkeypatch, gravar)
    if operacao == "gerar":
        resposta = cena.gerar(itens)
    else:
        resposta = cena.cliente.post(f"/api/exportacoes/{original}/repetir")

    assert recusas == []
    assert resposta.status_code == 200, resposta.text
    assert len(conferidos) == LEADS
    assert len(linhas(resposta.json())) == LEADS
    with cena.outra() as arm:
        assert arm.listas.obter_lista(WS, "outra") is not None


# ------------------------------------------------------------------ bloqueio no intervalo


def test_issue_509_sem_mudanca_no_intervalo_o_arquivo_sai_igual_ao_da_previa(
    cena, monkeypatch
):
    itens = cena.previa()
    conferencias = depois_da_conferencia(monkeypatch, lambda: None)
    corpo = cena.gerada(itens)
    assert linhas(corpo) == [x["celulas"] for x in itens]
    assert corpo["diferenca"] == {"sairam": [], "mudaram": []}
    assert corpo["entrega"] == {"pedida": True, "marcados": LEADS, "falha": None}
    assert cena.entregues() == sorted((x["alvo_id"], "geral") for x in itens)
    assert len(conferencias) == 1


def test_issue_509_telefone_bloqueado_no_intervalo_nao_sai(cena, monkeypatch):
    itens = cena.previa()
    telefone = itens[0]["celulas"]["telefones"].split(" | ")[0]
    assert telefone, "o contato precisa sair na prévia para o bloqueio tirar"
    conferencias = depois_da_conferencia(
        monkeypatch, lambda: cena.bloquear(TipoDeBloqueio.TELEFONE, telefone)
    )
    corpo = cena.gerada(itens)
    conferir_fora(cena, corpo, itens[0], "bloqueado")
    assert telefone not in corpo["arquivo"]["conteudo"]
    assert len(conferencias) == 2


@pytest.mark.parametrize("tipo", [TipoDeBloqueio.ESTABLISHMENT, TipoDeBloqueio.COMPANY])
def test_issue_509_lead_bloqueado_no_intervalo_nao_sai(cena, monkeypatch, tipo):
    itens = cena.previa()
    valor = itens[0]["alvo_id"]
    if tipo is TipoDeBloqueio.COMPANY:
        with cena.outra() as arm:
            valor = arm.empresas.obter_estabelecimento(WS, valor)["company_id"]
    depois_da_conferencia(monkeypatch, lambda: cena.bloquear(tipo, valor))
    conferir_fora(cena, cena.gerada(itens), itens[0], "bloqueado")


def test_issue_509_telefone_corrigido_no_intervalo_para_um_bloqueado_nao_sai(
    cena, monkeypatch
):
    bloqueado = "(11) 5555-9999"
    cena.bloquear(TipoDeBloqueio.TELEFONE, bloqueado)
    itens = cena.previa()
    depois_da_conferencia(
        monkeypatch, lambda: cena.corrigir_o_telefone(itens[0], bloqueado)
    )
    conferir_fora(cena, cena.gerada(itens), itens[0], "bloqueado")


def test_issue_509_dominio_bloqueado_lido_no_intervalo_nao_sai(cena, monkeypatch):
    cena.bloquear(TipoDeBloqueio.DOMINIO, "example.org")
    itens = cena.previa()
    depois_da_conferencia(
        monkeypatch, lambda: cena.ler_outro_site(itens[0], "example.org")
    )
    conferir_fora(cena, cena.gerada(itens), itens[0], "bloqueado")


def test_issue_509_bloqueio_novo_a_cada_conferencia_responde_banco_ocupado(
    cena, monkeypatch
):
    itens = cena.previa()
    numeros = iter(range(9000, 9100))
    conferencias = depois_da_conferencia(
        monkeypatch,
        lambda: cena.bloquear(TipoDeBloqueio.TELEFONE, f"(11) 5555-{next(numeros)}"),
        vezes=10,
    )
    assert codigo(cena.gerar(itens)) == (503, "banco_ocupado")
    assert len(conferencias) == 3
    assert (cena.gravados(), cena.entregues()) == ((0, 0), [])


# ------------------------------------------------------------------ retirada no intervalo


def test_issue_509_lead_retirado_no_intervalo_nao_sai_nem_e_marcado(cena, monkeypatch):
    itens = cena.previa()
    depois_da_conferencia(monkeypatch, lambda: cena.retirar(itens[0]))
    corpo = cena.gerada(itens)
    ficaram = [x["alvo_id"] for x in itens[1:]]
    assert [x["alvo_id"] for x in linhas(corpo)] == ficaram
    assert corpo["exportacao"]["incluidos"] == LEADS - 1
    assert cena.gravados() == (1, LEADS - 1)
    assert corpo["entrega"] == {"pedida": True, "marcados": LEADS - 1, "falha": None}
    assert cena.entregues() == sorted((alvo, "geral") for alvo in ficaram)
    assert corpo["diferenca"] == {"sairam": [], "mudaram": []}


def test_issue_509_escopo_retirado_no_intervalo_nao_e_marcado(cena, monkeypatch):
    itens = cena.previa()
    lead = {k: itens[0][k] for k in ("alvo_tipo", "alvo_id")} | {"escopo": "outro"}
    pedido = {"motivo": "selecao", "leads": [lead]}
    assert cena.cliente.post(LEADS_DA_LISTA, json=pedido).status_code == 200
    depois_da_conferencia(monkeypatch, lambda: cena.retirar(itens[0]))
    corpo = cena.gerada(itens)
    assert len(linhas(corpo)) == LEADS
    assert corpo["entrega"] == {"pedida": True, "marcados": LEADS, "falha": None}
    do_lead = [e for alvo, e in cena.entregues() if alvo == itens[0]["alvo_id"]]
    assert do_lead == ["outro"]


def test_issue_509_todos_retirados_no_intervalo_nada_e_gravado(cena, monkeypatch):
    itens = cena.previa()
    depois_da_conferencia(monkeypatch, lambda: [cena.retirar(x) for x in itens])
    assert codigo(cena.gerar(itens)) == (404, "vinculo_ausente")
    assert (cena.gravados(), cena.entregues()) == ((0, 0), [])


def test_issue_509_quem_ja_ficava_fora_continua_no_registro_mesmo_retirado(
    cena, monkeypatch
):
    itens = cena.previa()
    cena.bloquear(TipoDeBloqueio.ESTABLISHMENT, itens[0]["alvo_id"])
    depois_da_conferencia(monkeypatch, lambda: [cena.retirar(x) for x in itens])
    corpo = cena.gerada(itens)
    assert corpo["arquivo"] is None
    resumo = corpo["exportacao"]
    assert (resumo["incluidos"], resumo["excluidos"]) == (0, 1)
    sairam = [x["alvo_id"] for x in corpo["diferenca"]["sairam"]]
    assert sairam == [itens[0]["alvo_id"]]
    assert (cena.gravados(), cena.entregues()) == ((1, 1), [])


# ------------------------------------------------------------------ recusas na marcação e na rota


@pytest.mark.parametrize("caso", [None, "lead_bloqueado", "banco_ocupado"])
def test_issue_509_recusa_na_marcacao_vira_falha_e_o_arquivo_sai(
    cena, monkeypatch, caso
):
    impaciente(monkeypatch)
    itens = cena.previa()
    registrar = ListasGravadas.registrar_entregas
    marcacoes = []

    def registrar_no_caso(*argumentos):
        marcacoes.append(caso)
        if caso == "lead_bloqueado":
            cena.bloquear(TipoDeBloqueio.ESTABLISHMENT, itens[0]["alvo_id"])
        trava = prender(cena.arquivo) if caso == "banco_ocupado" else None
        try:
            return registrar(*argumentos)
        finally:
            if trava is not None:
                trava.close()

    monkeypatch.setattr(ListasGravadas, "registrar_entregas", registrar_no_caso)
    corpo = cena.gerada(itens)
    marcados = 0 if caso else LEADS
    assert corpo["entrega"] == {"pedida": True, "marcados": marcados, "falha": caso}
    assert len(cena.entregues()) == marcados
    assert len(linhas(corpo)) == LEADS
    assert marcacoes == [caso]


@pytest.mark.parametrize("presa", [True, False])
def test_issue_509_escrita_presa_na_hora_de_gravar_responde_503(
    cena, monkeypatch, presa
):
    impaciente(monkeypatch)
    itens = cena.previa()
    travas = []
    depois_da_conferencia(
        monkeypatch, lambda: travas.append(prender(cena.arquivo)) if presa else None
    )
    resposta = cena.gerar(itens)
    for trava in travas:
        trava.close()
    if presa:
        assert codigo(resposta) == (503, "banco_ocupado")
        assert (cena.gravados(), cena.entregues()) == ((0, 0), [])
    else:
        assert resposta.status_code == 200, resposta.text
        assert cena.gravados() == (1, LEADS)


# ------------------------------------------------------------------ consultas


@pytest.fixture
def consultas_da_conferencia(monkeypatch):
    """O que o SQLite executa na conferência da qualificação: a leitura do lote e o `vigente`."""
    consultas: list[str] = []
    dentro: list[bool] = []

    @contextmanager
    def contando():
        dentro.append(True)
        try:
            yield
        finally:
            dentro.pop()

    abrir = ArmazenamentoSqlite.abrir
    em_lote = ServicoQualificacao.em_lote
    iniciar = Exportacoes.__init__

    def abrir_contando(*argumentos, **nomeados):
        arm = abrir(*argumentos, **nomeados)
        arm.tx.set_trace_callback(lambda sql: consultas.append(sql) if dentro else None)
        return arm

    def em_lote_contado(servico, alvos):
        with contando():
            return em_lote(servico, alvos)

    def iniciar_contado(exportacoes, *argumentos, vigente, **nomeados):
        def vigente_contado(*pedido):
            with contando():
                return vigente(*pedido)

        iniciar(exportacoes, *argumentos, vigente=vigente_contado, **nomeados)

    monkeypatch.setattr(ArmazenamentoSqlite, "abrir", abrir_contando)
    monkeypatch.setattr(ServicoQualificacao, "em_lote", em_lote_contado)
    monkeypatch.setattr(Exportacoes, "__init__", iniciar_contado)
    return consultas


def medir_as_tres(saida, c, consultas):
    """Quantas consultas a conferência faz na prévia, na geração e na repetição."""
    unidades = [Unidade(alvo, "oferta") for alvo in c.alvos]
    medidas = []
    with ligar_exportacoes(saida, WS, agora=c.agora).abrir() as exportacoes:
        consultas.clear()
        previa = exportacoes.previa(WS, unidades)
        medidas.append(len(consultas))
        consultas.clear()
        entrega = exportacoes.gerar(
            WS, unidades, finalidade=Finalidade.PROSPECCAO_COMERCIAL, autor="pessoa"
        )
        medidas.append(len(consultas))
        consultas.clear()
        repetida = exportacoes.repetir(WS, entrega.export_id, autor="pessoa")
        medidas.append(len(consultas))
    incluidos = [len(x.incluidos) for x in (previa, entrega.previa, repetida.previa)]
    assert incluidos == [len(c.alvos)] * 3
    return medidas


def test_issue_509_10_e_100_leads_fazem_o_mesmo_numero_de_consultas(
    semente,
    tmp_path,
    monkeypatch,
    ofertas_do_cenario,  # noqa: F811
    consultas_da_conferencia,
):
    origem, dez = semente
    shutil.copytree(origem, tmp_path / "dez")
    ofertas_do_cenario.append(dez)
    poucas = medir_as_tres(tmp_path / "dez", dez, consultas_da_conferencia)

    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path / "cem")) as arm:
        cem = muitos(arm, monkeypatch, ofertas_do_cenario, 100)
    assert len(cem.alvos) == 100
    muitas = medir_as_tres(tmp_path / "cem", cem, consultas_da_conferencia)

    assert muitas == poucas
    assert all(poucas)
