"""#395: da seleção da prospecção ao reuso de uma leitura em outra investigação."""

import json
import socket
from collections import Counter
from dataclasses import replace
from datetime import timedelta

import httpx
import pytest
from captura_sintetica import LIMITES
from captura_sintetica import acao as acao_site
from duravel_sintetico import WS, Contador, Relogio
from prospeccao_sintetica import dados_do_candidato, gravar_prospeccao, novo_servico
from site_conector import CNPJ, CNPJ_OUTRO, formatado

from raio_x import claims_site
from raio_x.db.sqlite_leituras import LeiturasSqlite
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.erros import LeaseInvalido
from raio_x.evidencias import ServicoEvidencias
from raio_x.evidencias.atribuicao import cita_so_a_unidade
from raio_x.execucao import investigacao
from raio_x.execucao.captura import LeitorComCaptura
from raio_x.execucao.ciclo import Ciclo
from raio_x.execucao.fila import Fila
from raio_x.execucao.investigacao_modelo import OrcamentoDaInvestigacao, SiteInformado
from raio_x.frescor import PoliticaFrescor
from raio_x.observabilidade import contexto_log
from raio_x.observacoes import ServicoObservacoes
from raio_x.site import reuso
from raio_x.site.extracao import extrair
from raio_x.site.manifesto import FONTE_SITES, MANIFESTO

pytestmark = pytest.mark.integracao
DOMINIO = "example.com"
DESTINO = "https://www.example.com/"
LIMITE = OrcamentoDaInvestigacao(8, 10 * 1024**2, 0)


class Rede:
    def __init__(self):
        self.chamadas = Counter()
        self.falhar = False
        self.validacoes = 0
        self.negar = False
        self.contato = f"Empresa Sintética CNPJ {formatado(CNPJ)} contato@site.test"

    def responder(self, req):
        if req.url.path == "/robots.txt":
            self.chamadas["robots"] += 1
            return httpx.Response(404)
        self.chamadas["http"] += 1
        if self.falhar:
            return httpx.Response(503)
        if req.url.host == DOMINIO:
            return httpx.Response(302, headers={"location": DESTINO})
        texto = (
            self.contato
            if req.url.path == "/contato"
            else '<a href="/contato">Contato</a>'
        )
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=f"<html><body>{texto}</body></html>",
        )


@pytest.fixture
def rede(monkeypatch):
    def proibido(*args, **kwargs):
        pytest.fail("A investigação tentou abrir socket ou resolver um nome externo.")

    monkeypatch.setattr(socket, "socket", proibido)
    monkeypatch.setattr(socket, "getaddrinfo", proibido)
    rede = Rede()
    # O roteador valida a ação antes do leitor. Contar essa chamada à parte
    # sem substituir a política nem o resultado normal do resolvedor.
    original = investigacao._dns_simulado
    abrir = investigacao.abrir_transporte

    def validar(host):
        rede.validacoes += 1
        return [] if rede.negar else original(host)

    def dns(host, porta=443):
        rede.chamadas["dns"] += 1
        return original(host, porta)

    def transporte(*args, **kwargs):
        rede.chamadas["aberturas"] += 1
        assert kwargs["resolvedor_dns"] is validar
        kwargs["resolvedor_dns"] = dns
        return abrir(*args, **kwargs)

    monkeypatch.setattr(investigacao, "_dns_simulado", validar)
    monkeypatch.setattr(investigacao, "abrir_transporte", transporte)
    return rede


def buscar(arm, rede, agora, p, ws=WS, dominio=DOMINIO, cnpj=None, cancelar=False):
    dados = dados_do_candidato(1)
    dados["candidato"]["cnpj"] = cnpj
    gravar_prospeccao(
        arm, ws, run_id=p, candidatos=[("osm:node:1", dados)], n_ambiguos=0
    )
    servico = novo_servico(arm, None, ws, gerar_id=Contador(p))
    ((_, run),) = servico.selecionar(p, modo="automatica", identidades=None).execucoes
    s = investigacao.ServicoInvestigacao(
        arm, ws, transporte=investigacao.TransporteDeTeste(rede.responder), agora=agora
    )
    s.iniciar(p, orcamento=LIMITE, sites=[SiteInformado("osm:node:1", (dominio,))])
    if cancelar:
        original = rede.responder

        def interromper(req):
            if req.url.path == "/contato":
                s.cancelar(run)
            return original(req)

        s.transporte = investigacao.TransporteDeTeste(interromper)
    with contexto_log(request_id="pedido", rodada_id="rodada"):
        s.executar(run)
    resultado = s.ler(run)
    assert resultado.estado == ("cancelada" if cancelar else "concluida")
    return run, resultado


def historico(arm):
    return [
        arm.tx.execute("SELECT * FROM source_occurrence ORDER BY rowid").fetchall(),
        arm.tx.execute("SELECT * FROM snapshot ORDER BY rowid").fetchall(),
        arm.tx.execute("SELECT * FROM field_observation ORDER BY rowid").fetchall(),
        arm.tx.execute("SELECT * FROM claim_evidence ORDER BY rowid").fetchall(),
        arm.tx.execute("SELECT * FROM evidence ORDER BY rowid").fetchall(),
        arm.snap.execute("SELECT * FROM conteudo ORDER BY rowid").fetchall(),
        arm.tx.execute("SELECT * FROM claim ORDER BY rowid").fetchall(),
        arm.tx.execute("SELECT * FROM claim_evidence_ref ORDER BY rowid").fetchall(),
    ]


def evento(arm, run, ws=WS):
    eventos = arm.execucao.listar_eventos(ws, "investigation_run", run)
    (carga,) = [e["carga"] for e in eventos if e["evento"] == "leitura_do_site"]
    return carga


@pytest.mark.parametrize(
    "caso", ["distintos", "mesmo", "duplicado_injetado", "divergente"]
)
def test_issue_395_destinos_dos_links(arm, rede, caso):
    agora = Relogio(passo=timedelta())
    inicial = '<a href="/servicos">Serviços</a><a href="/contato">Contato</a>'
    destinos = {"/servicos": "/a", "/contato": "/b" if caso == "distintos" else "/a"}
    visitados = []
    tamanhos = []

    def responder(req):
        caminho = req.url.path
        if caminho == "/robots.txt":
            rede.chamadas["robots"] += 1
            return httpx.Response(404)
        rede.chamadas["http"] += 1
        if caminho in destinos:
            return httpx.Response(302, headers={"location": destinos[caminho]})
        visitados.append(caminho)
        texto = inicial if caminho == "/" else rede.contato
        if caso == "divergente" and caminho == "/a" and visitados.count("/a") == 2:
            texto = "Outra versão"
        corpo = f"<html><body>{texto}</body></html>".encode()
        tamanhos.append(len(corpo))
        return httpx.Response(200, headers={"content-type": "text/html"}, content=corpo)

    rede.responder = responder
    run, primeira = buscar(arm, rede, agora, "p1")
    assert visitados == ["/", *destinos.values()]
    assert primeira.meta.atingida
    assert primeira.orcamento.bytes.gasto_desta == sum(tamanhos) > 0
    assert rede.chamadas["http"] == 5
    assert evento(arm, run)["paginas_lidas"] == 3
    assert evento(arm, run)["paginas_com_falha"] == 0
    antes = historico(arm)
    ids = [linha[1] for linha in antes[1]]
    assert len(ids) == (3 if caso in ("distintos", "divergente") else 2)
    checkpoint = arm.execucao.listar_work_items(WS, run)[0]["checkpoint"]
    assert checkpoint["leitura_site"]["snapshot_ids"] == ids
    if caso == "duplicado_injetado":
        checkpoint["leitura_site"]["snapshot_ids"].append(ids[-1])
        arm.tx.execute(
            "UPDATE work_item SET checkpoint=? WHERE investigation_run_id=?",
            (json.dumps(checkpoint), run),
        )
    rede.chamadas.clear()
    validacoes = rede.validacoes
    agora.avancar(days=1)
    outra, segunda = buscar(arm, rede, agora, "p2")
    assert rede.validacoes == validacoes + 1
    if caso in ("divergente", "duplicado_injetado"):
        assert all(rede.chamadas[k] > 0 for k in ("aberturas", "dns", "robots", "http"))
        assert segunda.orcamento.bytes.gasto_desta > 0
        assert evento(arm, outra)["codigo"] == "nova"
        assert all(
            depois[: len(original)] == original
            for original, depois in zip(antes, historico(arm), strict=True)
        )
        return
    assert not rede.chamadas and segunda.meta.atingida
    assert (
        segunda.orcamento.bytes.gasto_desta == 0
        and segunda.orcamento.acoes.gasto_desta == 1
    )
    assert historico(arm) == antes
    assert evento(arm, outra)["codigo"] == "reaproveitada"
    assert evento(arm, outra)["paginas_lidas"] == len(ids)
    assert [p["snapshot_id"] for p in ultima(arm)] == ids


def test_segunda_busca_apos_redirecionamento(arm, rede):
    agora = Relogio(passo=timedelta())
    data = agora().isoformat()
    original, primeira = buscar(arm, rede, agora, "p1")
    assert primeira.meta.atingida
    assert all(rede.chamadas[k] > 0 for k in ("dns", "robots", "http"))
    registrar_contato(arm, agora)
    antes = historico(arm)
    assert antes[2] and antes[3]
    validacoes = rede.validacoes
    assert len(antes[0]) == len(antes[1]) == 2
    rede.chamadas.clear()
    agora.avancar(days=1)
    run, segunda = buscar(arm, rede, agora, "p2")
    assert not rede.chamadas
    assert rede.validacoes == validacoes + 1
    assert segunda.meta.atingida
    assert historico(arm) == antes
    assert arm.tx.execute(
        "SELECT alvo_id FROM claim WHERE campo = 'email'"
    ).fetchall() == [("unidade-0",)]
    assert segunda.orcamento.acoes.gasto_desta == 1
    assert segunda.orcamento.bytes.gasto_desta == 0
    assert evento(arm, original)["codigo"] == "nova"
    # Uma nova prospecção pede o mesmo domínio para outra unidade.
    _, outra = buscar(arm, rede, agora, "p3", cnpj=CNPJ_OUTRO)
    assert not outra.meta.atingida and not rede.chamadas
    assert historico(arm) == antes
    assert evento(arm, run) == dict(
        codigo="reaproveitada",
        motivo=None,
        paginas_lidas=2,
        paginas_com_falha=0,
        capturado_em=data,
    )


def ultima(arm, workspace_id=WS, **opcoes):
    parametros = dict(fonte=FONTE_SITES, politica=MANIFESTO.politica) | opcoes
    return LeiturasSqlite(arm).ultima(workspace_id, DOMINIO, **parametros)


def registrar_contato(arm, agora):
    obs = ServicoObservacoes(arm.observacoes, agora=agora)
    empresas = ServicoEmpresas(arm.empresas, agora=agora)
    empresa = empresas.registrar_company(WS, "Empresa Sintética").entidade
    for n, cnpj in enumerate((CNPJ, CNPJ_OUTRO)):
        empresas.registrar_estabelecimento(
            WS, empresa.company_id, cnpj_completo=cnpj, establishment_id=f"unidade-{n}"
        )
    pagina = ultima(arm)[1]
    snapshot = obs.obter_snapshot(WS, pagina["snapshot_id"])
    origem = obs.obter_ocorrencia(WS, snapshot.occurrence_id)
    recurso = empresas.registrar_recurso(WS, "dominio", DOMINIO).entidade
    html = obs.ler_conteudo(WS, snapshot.snapshot_id).decode()
    dados = extrair(origem.referencia_de_origem, html)
    assert cita_so_a_unidade(html, CNPJ) and not cita_so_a_unidade(html, CNPJ_OUTRO)

    def restrita(_):
        return False

    evidencias = ServicoEvidencias(
        arm.evidencias, arm.observacoes, fonte_restrita=restrita, agora=agora
    )
    resultado = claims_site.registrar(
        WS,
        dados,
        Alvo("establishment", "unidade-0"),
        snapshot=snapshot,
        ocorrencia=origem,
        recurso=recurso,
        evidencias=evidencias,
        observacoes=obs,
        empresas=empresas,
        fonte_restrita=restrita,
    )
    assert any(r.campo == "email" for r in resultado.registradas)


def test_recusa_do_roteador_antes_do_reuso(arm, rede, monkeypatch):
    agora = Relogio()
    buscar(arm, rede, agora, "p1")
    assert len(ultima(arm)) == 2
    validacoes = rede.validacoes

    def proibir_leitura(*args, **kwargs):
        pytest.fail("A ação recusada chegou ao leitor.")

    monkeypatch.setattr(LeitorComCaptura, "executar", proibir_leitura)
    rede.negar = True
    rede.chamadas.clear()
    run, resultado = buscar(arm, rede, agora, "p2")
    assert rede.validacoes == validacoes + 1
    assert not rede.chamadas and not resultado.meta.atingida
    assert not any(
        e["evento"] == "leitura_do_site"
        for e in arm.execucao.listar_eventos(WS, "investigation_run", run)
    )


@pytest.mark.parametrize(
    ("ws", "dominio", "dias", "motivo"),
    [
        ("outro", DOMINIO, 0, "sem_leitura"),
        (WS, "example.org", 0, "sem_leitura"),
        (WS, DOMINIO, 60, "vencida"),
        (WS, DOMINIO, -1, "relogio_anterior"),
    ],
)
def test_rele_na_rede(arm, rede, ws, dominio, dias, motivo):
    agora = Relogio(passo=timedelta())
    buscar(arm, rede, agora, "p1")
    rede.chamadas.clear()
    agora.avancar(days=dias)
    run, segunda = buscar(arm, rede, agora, "p2", ws, dominio)
    assert all(rede.chamadas[k] > 0 for k in ("dns", "robots", "http"))
    assert segunda.orcamento.bytes.gasto_desta > 0
    assert evento(arm, run, ws)["motivo"] == motivo
    assert evento(arm, run, ws)["codigo"] == "nova"


def test_mais_recente_de_item_concluido_e_politica(arm, rede):
    agora = Relogio()
    buscar(arm, rede, agora, "p1")
    primeiras = ultima(arm)
    assert [p["referencia_de_origem"] for p in primeiras] == [
        DESTINO,
        DESTINO + "contato",
    ]
    assert not ultima(arm, politica="outra")
    assert not ultima(arm, fonte="outra")
    agora.avancar(days=60)
    buscar(arm, rede, agora, "p2")
    recentes = ultima(arm)
    assert (
        len(recentes) == 2 and recentes[0]["snapshot_id"] != primeiras[0]["snapshot_id"]
    )
    agora.avancar(days=-65)
    buscar(arm, rede, agora, "p3")
    assert ultima(arm) == recentes


@pytest.mark.parametrize("estado", ["cancelado", "pendente", "falhou", "concluido"])
def test_estado_do_item(arm, rede, estado):
    agora = Relogio()
    buscar(arm, rede, agora, "p1")
    arm.tx.execute("UPDATE work_item SET estado = ?", (estado,))
    rede.chamadas.clear()
    run, _ = buscar(arm, rede, agora, "p2")
    assert bool(rede.chamadas) == (estado != "concluido")
    assert evento(arm, run)["codigo"] == (
        "nova" if estado != "concluido" else "reaproveitada"
    )


def test_interrupcao_depois_da_segunda_pagina(arm, rede, monkeypatch):
    class Queda(BaseException):
        pass

    original = LeitorComCaptura.executar

    def cair(self, acao):
        original(self, acao)
        raise Queda

    agora = Relogio()
    with monkeypatch.context() as m:
        m.setattr(LeitorComCaptura, "executar", cair)
        with pytest.raises(Queda):
            buscar(arm, rede, agora, "p1")
    assert len(historico(arm)[1]) == 2 and not ultima(arm)
    rede.chamadas.clear()
    run, _ = buscar(arm, rede, agora, "p2")
    assert rede.chamadas["http"] and evento(arm, run)["codigo"] == "nova"


@pytest.mark.parametrize("com_contato", [False, True], ids=["so-inicial", "ambas"])
def test_reuso_apenas_da_tentativa_concluida(arm, rede, monkeypatch, com_contato):
    class Queda(BaseException):
        pass

    agora = Relogio(passo=timedelta())
    instante = agora()
    executar = LeitorComCaptura.executar

    def cair(self, acao):
        executar(self, acao)
        raise Queda

    with monkeypatch.context() as m:
        m.setattr(LeitorComCaptura, "executar", cair)
        with pytest.raises(Queda):
            buscar(arm, rede, agora, "p1")
    (run,) = arm.tx.execute("SELECT investigation_run_id FROM work_item").fetchone()
    antes = historico(arm)
    assert len(antes[0]) == len(antes[1]) == 2 and not ultima(arm)
    responder = rede.responder

    def retomar(req):
        if req.url.path == "/contato" and not com_contato:
            return httpx.Response(503)
        return responder(req)

    # A fila precisa vencer o lease. As duas capturas têm o mesmo instante
    # e a mesma inicial, por isso o Snapshot da inicial já existe.
    agora.avancar(hours=1)

    def reler(self, acao):
        self._agora = lambda: instante
        return executar(self, acao)

    servico = investigacao.ServicoInvestigacao(
        arm, WS, transporte=investigacao.TransporteDeTeste(retomar), agora=agora
    )
    with monkeypatch.context() as m:
        m.setattr(LeitorComCaptura, "executar", reler)
        servico.executar(run)
    assert arm.tx.execute("SELECT estado, tentativas FROM work_item").fetchall() == [
        ("concluido", 2)
    ]
    assert servico.ler(run).meta.atingida is com_contato
    assert historico(arm) == antes
    rede.chamadas.clear()
    validacoes = rede.validacoes
    outro, resultado = buscar(arm, rede, agora, "p2")
    assert not rede.chamadas and rede.validacoes == validacoes + 1
    assert historico(arm) == antes
    assert resultado.meta.atingida is com_contato
    urls = [DESTINO, DESTINO + "contato"] if com_contato else [DESTINO]
    assert [p["referencia_de_origem"] for p in ultima(arm)] == urls
    assert all(p["capturado_em"] == instante.isoformat() for p in ultima(arm))
    assert evento(arm, outro) == dict(
        codigo="reaproveitada",
        motivo=None,
        paginas_lidas=len(urls),
        paginas_com_falha=0,
        capturado_em=instante.isoformat(),
    )
    assert not ultima(arm, workspace_id="outro")
    item = arm.execucao.listar_work_items(WS, run)[0]
    assert item["checkpoint"] == {
        "passo": 1,
        "leitura_site": {
            "tentativa": 2,
            "snapshot_ids": [p["snapshot_id"] for p in ultima(arm)],
        },
    }
    assert arm.execucao.listar_work_items(WS, outro)[0]["checkpoint"] == {"passo": 1}
    terceiro, repetida = buscar(arm, rede, agora, "p3")
    assert repetida.meta.atingida is com_contato
    assert evento(arm, terceiro) == evento(arm, outro)
    assert not rede.chamadas and historico(arm) == antes


@pytest.mark.parametrize("perde_posse", [True, False])
def test_reverte_checkpoint_e_conclusao(arm, rede, monkeypatch, perde_posse):
    agora = Relogio(passo=timedelta())
    concluir = Fila.concluir
    capturas = []

    def falhar(self, item, *, resultado):
        assert item.checkpoint["leitura_site"]["tentativa"] == item.tentativas
        assert len(item.checkpoint["leitura_site"]["snapshot_ids"]) == 2
        capturas.append(historico(arm))
        if perde_posse:
            return concluir(self, replace(item, dono="outro"), resultado=resultado)
        raise RuntimeError("interrupção na conclusão")

    monkeypatch.setattr(Fila, "concluir", falhar)
    with pytest.raises(LeaseInvalido if perde_posse else RuntimeError):
        buscar(arm, rede, agora, "p1")
    (run,) = arm.tx.execute("SELECT investigation_run_id FROM work_item").fetchone()
    item = arm.execucao.listar_work_items(WS, run)[0]
    assert item["checkpoint"] == {"passo": 1}
    assert item["resultado_parcial"] is None and item["estado"] != "concluido"
    assert not ultima(arm) and capturas == [historico(arm)]
    servico = investigacao.ServicoInvestigacao(arm, WS, transporte=None, agora=agora)
    assert servico.ler(run).orcamento.acoes.gasto_desta == 0
    assert not servico.ler(run).meta.atingida


@pytest.mark.parametrize(
    "defeito",
    [
        "legado",
        "sem_passo",
        "tentativa",
        "booleano",
        "ausente",
        "duplicado",
        "vazio",
        "tipo",
        "outra_execucao",
    ],
)
def test_vinculo_invalido_nao_volta_a_captura_anterior(arm, rede, defeito):
    agora = Relogio(passo=timedelta())
    anterior, _ = buscar(arm, rede, agora, "p1")
    antigo = ultima(arm)[1]["snapshot_id"]
    arm.tx.execute("UPDATE work_item SET estado='pendente'")
    agora.avancar(days=1)
    atual, _ = buscar(arm, rede, agora, "p2")
    arm.tx.execute(
        "UPDATE work_item SET estado='concluido' WHERE investigation_run_id=?",
        (anterior,),
    )
    dados = arm.execucao.listar_work_items(WS, atual)[0]["checkpoint"]
    leitura = dados["leitura_site"]
    ids = leitura["snapshot_ids"]
    assert ids[1] != antigo
    if defeito == "legado":
        del dados["leitura_site"]
    elif defeito == "sem_passo":
        del dados["passo"]
    elif defeito in ("tentativa", "booleano"):
        leitura["tentativa"] = 2 if defeito == "tentativa" else True
    else:
        leitura["snapshot_ids"] = {
            "ausente": [ids[0], "inexistente"],
            "duplicado": [ids[0], ids[0]],
            "vazio": [],
            "tipo": [ids[0], 1],
            "outra_execucao": [ids[0], antigo],
        }[defeito]
    arm.tx.execute(
        "UPDATE work_item SET checkpoint=? WHERE investigation_run_id=?",
        (json.dumps(dados), atual),
    )
    assert not ultima(arm)
    rede.chamadas.clear()
    run, _ = buscar(arm, rede, agora, "p3")
    assert evento(arm, run)["codigo"] == "nova"
    assert all(rede.chamadas[k] for k in ("dns", "robots", "http"))


@pytest.mark.parametrize("adulterado", [True, False])
def test_conteudo_integro_ou_ausente_ou_adulterado(arm, rede, adulterado):
    agora = Relogio()
    buscar(arm, rede, agora, "p1")
    assert len(ultima(arm)) == 2
    chave = arm.tx.execute(
        "SELECT sha256 FROM snapshot ORDER BY rowid DESC LIMIT 1"
    ).fetchone()
    arm.snap.execute("DELETE FROM conteudo WHERE sha256 = ?", chave)
    if adulterado:
        arm.observacoes.gravar_conteudo(WS, chave[0], b"outro", agora().isoformat())
    rede.chamadas.clear()
    rede.contato += " atualizado"
    run, _ = buscar(arm, rede, agora, "p2")
    assert rede.chamadas["http"] and evento(arm, run)["motivo"] == "ilegivel"


def test_prazo_inclusivo_da_mais_antiga(arm, rede):
    agora = Relogio(passo=timedelta())
    data = agora()
    buscar(arm, rede, agora, "p1")
    obs = ServicoObservacoes(arm.observacoes)
    snap = obs.obter_snapshot(WS, ultima(arm)[0]["snapshot_id"])
    agora.avancar(days=1)
    nova = obs.registrar_snapshot(
        WS,
        obs.obter_ocorrencia(WS, snap.occurrence_id),
        b"<p>nova inicial</p>",
        capturado_em=agora(),
    )
    # A inicial mais nova foi lida antes da segunda página deduplicada.
    arm.tx.execute(
        "UPDATE work_item SET checkpoint=json_set(checkpoint,'$.leitura_site.snapshot_ids[0]',?)",
        (nova.entidade.snapshot_id,),
    )
    assert [p["referencia_de_origem"] for p in ultima(arm)] == [
        DESTINO,
        DESTINO + "contato",
    ]
    assert ultima(arm)[0]["snapshot_id"] == nova.entidade.snapshot_id
    dias = min(
        PoliticaFrescor.ler().prazo(c, "site").dias
        for c in claims_site.CAMPOS_PROPOSTOS
    )
    agora.avancar(days=dias - 1)
    rede.chamadas.clear()
    run, _ = buscar(arm, rede, agora, "p2")
    assert not rede.chamadas and evento(arm, run)["capturado_em"] == data.isoformat()
    agora.avancar(microseconds=1)
    run, _ = buscar(arm, rede, agora, "p3")
    assert rede.chamadas["http"] and evento(arm, run)["motivo"] == "vencida"


@pytest.mark.parametrize("falhar", [True, False])
def test_atualizacao_explicita_e_falha_preserva_historico(arm, rede, falhar):
    agora = Relogio()
    buscar(arm, rede, agora, "p1")
    registrar_contato(arm, agora)
    antes = historico(arm)
    rede.chamadas.clear()
    rede.falhar = falhar
    transporte = investigacao.TransporteDeTeste(rede.responder)
    ciclo = Ciclo(arm.execucao, agora=agora)
    ciclo.criar_avulsa(WS, investigation_run_id="atu-1")
    with transporte.cliente() as cliente:
        leitor = LeitorComCaptura(
            workspace_id=WS,
            investigation_run_id="atu-1",
            abrir=lambda limites: transporte.abrir(cliente, limites),
            limites=LIMITES,
            empresas=ServicoEmpresas(arm.empresas),
            observacoes=ServicoObservacoes(arm.observacoes),
            transacao=ciclo.eventos.transacao,
            agora=agora,
            leituras=LeiturasSqlite(arm),
            eventos=ciclo.eventos,
            modo="atualizar",
        )
        resultado = leitor.executar(acao_site())
    assert all(rede.chamadas[k] > 0 for k in ("dns", "robots", "http"))
    carga = evento(arm, "atu-1")
    assert carga["motivo"] == "pedido_de_atualizacao"
    if falhar:
        assert resultado.falha and historico(arm) == antes
        assert carga["codigo"] == "falhou" and carga["capturado_em"] is None
        assert carga["paginas_com_falha"] == 1 and carga["paginas_lidas"] == 0
    else:
        assert carga["codigo"] == "nova" and len(historico(arm)[1]) == 4


@pytest.mark.parametrize("corpo", [None, b"", b"\xff\xfe"])
def test_pagina_ilegivel_invalida_leitura_inteira(arm, rede, corpo):
    agora = Relogio()
    buscar(arm, rede, agora, "p1")
    obs = ServicoObservacoes(arm.observacoes)
    segunda = ultima(arm)[1]["snapshot_id"]

    def ler(ws, snap):
        return corpo if snap == segunda else obs.ler_conteudo(ws, snap)

    decisao = reuso.obter(
        WS,
        DOMINIO,
        modo="normal",
        agora=agora(),
        leituras=LeiturasSqlite(arm),
        ler_conteudo=ler,
        campos=claims_site.CAMPOS_PROPOSTOS,
    )
    assert decisao.motivo == "ilegivel" and decisao.leitura is None


def test_execucao_cancelada_nao_fornece_paginas(arm, rede):
    agora = Relogio()
    run, _ = buscar(arm, rede, agora, "p1", cancelar=True)
    assert arm.execucao.listar_work_items(WS, run)[0]["estado"] == "concluido"
    assert len(historico(arm)[1]) == 2 and not ultima(arm)
    rede.chamadas.clear()
    run, _ = buscar(arm, rede, agora, "p2")
    assert rede.chamadas["http"] and evento(arm, run)["codigo"] == "nova"


def test_falha_de_uma_pagina_conserva_as_legiveis(arm, rede):
    agora = Relogio()
    original = rede.responder

    def parcial(req):
        if req.url.path == "/contato":
            return httpx.Response(503)
        return original(req)

    rede.responder = parcial
    run, _ = buscar(arm, rede, agora, "p1")
    carga = evento(arm, run)
    assert carga["codigo"] == "nova"
    assert carga["paginas_lidas"] == carga["paginas_com_falha"] == 1
    rede.chamadas.clear()
    outro, _ = buscar(arm, rede, agora, "p2")
    assert evento(arm, outro)["codigo"] == "reaproveitada"
    assert not rede.chamadas and len(ultima(arm)) == 1


@pytest.mark.parametrize("caso", ["sucesso", "falha", "recusa"])
def test_pedido_apos_reuso_com_politica_e_orcamento_proprios(arm, rede, caso):
    agora = Relogio(passo=timedelta())
    original, inicial = buscar(arm, rede, agora, "p1")
    registrar_contato(arm, agora)
    antes = historico(arm)
    assert antes[2] and antes[3]
    rede.chamadas.clear()
    validacoes = rede.validacoes
    agora.avancar(days=1)
    rede.negar = caso == "recusa"
    normal, resultado = buscar(arm, rede, agora, "p2")
    assert rede.validacoes == validacoes + 1 and not rede.chamadas
    assert resultado.orcamento.bytes.gasto == 0
    assert historico(arm) == antes
    if not rede.negar:
        assert evento(arm, normal)["codigo"] == "reaproveitada"
        assert resultado.orcamento.acoes.gasto == 1

    def responder(req):
        assert not arm.tx.in_transaction
        return rede.responder(req)

    rede.falhar = caso == "falha"
    s = investigacao.ServicoInvestigacao(
        arm, WS, transporte=investigacao.TransporteDeTeste(responder), agora=agora
    )
    run = s.atualizar("p1", original, orcamento=LIMITE).investigation_run_id
    assert s.proxima() == run and not rede.chamadas
    s.executar(run)
    assert s.ler(original) == inicial
    assert rede.validacoes == validacoes + 2
    atual = s.ler(run)
    if rede.negar:
        assert not rede.chamadas and historico(arm) == antes
        assert atual.orcamento.acoes.gasto == 0
        assert not any(
            e["evento"] == "leitura_do_site"
            for e in arm.execucao.listar_eventos(WS, "investigation_run", run)
        )
        return
    assert all(rede.chamadas[k] > 0 for k in ("aberturas", "dns", "robots", "http"))
    assert atual.orcamento.acoes.gasto == atual.orcamento.acoes.gasto_desta == 1
    carga = evento(arm, run)
    assert carga["motivo"] == "pedido_de_atualizacao"
    if rede.falhar:
        assert carga["codigo"] == "falhou" and carga["capturado_em"] is None
        assert atual.parada.codigo == "site_nao_respondeu"
        assert historico(arm) == antes
    else:
        assert (
            carga["codigo"] == "nova" and carga["capturado_em"] == agora().isoformat()
        )
        assert atual.orcamento.bytes.gasto > 0
        depois = historico(arm)
        assert len(depois[0]) == len(depois[1]) == 4
        assert depois[0][:2] == antes[0] and depois[1][:2] == antes[1]
        assert depois[2:4] == antes[2:4]
