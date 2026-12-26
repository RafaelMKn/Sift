"""Atualização explícita de um candidato, com conexões SQLite independentes."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from duravel_sintetico import Relogio
from fastapi.testclient import TestClient
from prospeccao_sintetica import gravar_prospeccao, novo_servico
from test_investigacao_servico import A, B, C, LIM, P, Servidor, site
from test_prospeccao_openapi import Observador

from raio_x import cli
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.execucao.captura import LeitorComCaptura
from raio_x.execucao.investigacao import ServicoInvestigacao, TransporteDeTeste
from raio_x.execucao.investigacao_modelo import OrcamentoDaInvestigacao
from raio_x.migracao_beta import WORKSPACE_BETA as WS
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao
BASE = f"/api/prospeccoes/{P}"
ROTA = BASE + "/atualizacao"
MODELO = "/api/prospeccoes/{prospecting_run_id}/atualizacao"
TETO = {"acoes": 8, "bytes": 10485760, "tokens": 0}


def cliente(raiz, ws=WS):
    return TestClient(
        criar_app(
            raiz,
            execucao=cli.ligar_execucao_web(raiz) if ws == WS else None,
            investigacao=cli.ligar_investigacao(raiz, ws),
        )
    )


def pedido(run, teto=TETO):
    return {"investigation_run_id": run, "confirmacao_orcamento": teto}


def identificador(run, n=1):
    partes = json.dumps([WS, run, n], separators=(",", ":")).encode()
    return "atu-" + hashlib.sha256(partes).hexdigest()


@pytest.fixture
def banco(tmp_path):
    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path)) as arm:
        gravar_prospeccao(arm, WS)
        selecao = novo_servico(arm, None, WS).selecionar(
            P, modo="automatica", identidades=None
        )
        primeiro, segundo, terceiro = [i for _, i in selecao.execucoes]
        s = ServicoInvestigacao(arm, WS, transporte=TransporteDeTeste(Servidor()))
        s.iniciar(P, orcamento=LIM, sites=[site(1, A), site(2, B)])
        s.executar(primeiro)
        s.cancelar(terceiro)
        yield arm, primeiro, segundo, terceiro


def livros(arm):
    return arm.tx.execute("SELECT * FROM orcamento ORDER BY rowid").fetchall()


def test_concorrencia_pausa_reinicio_e_novo_pedido(banco, tmp_path):
    arm, original, *_ = banco
    antes = livros(arm)
    barreira = Barrier(2)
    run = identificador(original)
    tarefa = "/api/tarefas/" + run
    with cliente(tmp_path) as c:
        previa = c.get(BASE + "/investigacoes").json()

        def enviar(_):
            barreira.wait(timeout=5)
            return c.post(ROTA, json=pedido(original))

        with ThreadPoolExecutor(2) as pool:
            respostas = sorted(pool.map(enviar, range(2)), key=lambda r: r.status_code)
        assert [r.status_code for r in respostas] == [200, 201]
        for r in respostas:
            assert r.json() == dict(
                prospecting_run_id=P,
                investigation_run_id=run,
                orcamento=TETO,
                criada=r.status_code == 201,
            )
        assert c.post(tarefa + "/pausar").json()["estado_execucao"] == "pausada"
        eventos = c.get(tarefa + "/eventos")
        assert eventos.status_code == 200 and "atualizacao" not in eventos.text
        assert c.get(BASE + "/investigacoes").json() == previa
    with cliente(tmp_path) as novo:
        repetido = novo.post(ROTA, json=pedido(original))
        assert repetido.status_code == 200 and repetido.json() == respostas[0].json()
        assert len(livros(arm)) == 2 and livros(arm)[1][1] == "atualizacao:" + run
        detalhe = novo.get(tarefa).json()["investigacao"]
        assert detalhe["candidato"] == previa["itens"][0]["investigacao"]["candidato"]
        assert detalhe["orcamento"]["acoes"]["limite"] == TETO["acoes"]
        assert novo.post(tarefa + "/retomar").json()["estado_execucao"] == "na_fila"
        assert novo.post(tarefa + "/cancelar").json()["estado_execucao"] == "cancelada"
        outro = novo.post(ROTA, json=pedido(original))
        assert outro.status_code == 201
        assert outro.json()["investigation_run_id"] == identificador(original, 2)
        assert len(livros(arm)) == 3 and livros(arm)[:1] == antes
        assert novo.get(BASE + "/investigacoes").json() == previa


def estado(arm):
    return list(arm.tx.iterdump()), list(arm.snap.iterdump())


def test_contrato_recusas_sem_efeito_ou_eco(banco, tmp_path, caplog):
    arm, original, em_curso, sem_site = banco
    marca = "teste@privado.example"
    with (
        cliente(tmp_path) as c,
        cliente(tmp_path, "outro") as outro,
        TestClient(criar_app(tmp_path)) as sem,
    ):
        o = Observador(c.app.openapi())

        def enviar(api, corpo, status, codigo=None, rota=ROTA):
            antes = estado(arm)
            r = o.conferir(api.post(rota, json=corpo), "post", MODELO)
            assert r.status_code == status
            if codigo:
                assert r.json()["detail"]["codigo"] == codigo
                assert marca not in r.text and "posicao" not in r.text
            if status != 201:
                assert estado(arm) == antes
            return r.json()

        valido = pedido(original)
        enviar(sem, valido, 503, "investigacao_indisponivel")
        enviar(outro, valido, 404, "investigacao_inexistente")
        enviar(
            c,
            valido,
            404,
            "investigacao_inexistente",
            "/api/prospeccoes/outra/atualizacao",
        )
        arm.execucao.inserir_execucao(
            WS, "sem-selecao", "prospeccao", P, "2026-12-01T12:00:00+00:00"
        )
        for ausente in (marca, "sem-selecao", "osm:node:5001", "atu-invalida"):
            enviar(c, pedido(ausente), 404, "investigacao_inexistente")
        for indisponivel in (em_curso, sem_site):
            enviar(c, pedido(indisponivel), 409, "conflito_atualizacao")
        for corpo in [
            None,
            {},
            pedido(""),
            pedido(" "),
            pedido(42),
            pedido(original, {}),
            pedido(original, dict(TETO, acoes=True)),
            pedido(original, dict(TETO, bytes=0)),
            {"investigation_run_id": original},
            {"confirmacao_orcamento": TETO},
        ]:
            enviar(c, corpo, 422, "corpo_invalido")
        for nome in ("url", "dominio", "sites", "workspace_id", "transporte"):
            enviar(c, {**valido, nome: marca}, 422, "corpo_invalido")
        for campo, excesso in (("acoes", 9), ("bytes", 10485761), ("tokens", 200001)):
            enviar(
                c, pedido(original, {**TETO, campo: excesso}), 422, "orcamento_invalido"
            )
        novo = enviar(c, valido, 201)["investigation_run_id"]
        enviar(c, valido, 200)
        enviar(c, pedido(novo), 404, "investigacao_inexistente")
        enviar(c, pedido(original, dict(TETO, acoes=1)), 409, "conflito_atualizacao")
        assert o.vistos["post", MODELO] == set(
            o.spec["paths"][MODELO]["post"]["responses"]
        )
        assert marca not in caplog.text


def test_criacao_atomica(banco, monkeypatch):
    arm, original, *_ = banco
    s = ServicoInvestigacao(arm, WS)
    antes = estado(arm)
    gravar = arm.grafo.gravar_nos

    def interromper(*args, **kwargs):
        gravar(*args, **kwargs)
        assert len(livros(arm)) == 2
        assert arm.execucao.listar_eventos(
            WS, "investigation_run", identificador(original)
        )
        raise RuntimeError("queda simulada")

    with monkeypatch.context() as m:
        m.setattr(arm.grafo, "gravar_nos", interromper)
        with pytest.raises(RuntimeError, match="queda simulada"):
            s.atualizar(P, original, orcamento=OrcamentoDaInvestigacao(**TETO))
    assert estado(arm) == antes
    assert s.atualizar(
        P, original, orcamento=OrcamentoDaInvestigacao(**TETO)
    ).investigation_run_id == identificador(original)


@pytest.mark.parametrize(
    "defeito",
    [
        "ausente",
        "sem_evento",
        "posicao_bool",
        "n_bool",
        "n_zero",
        "n_errado",
        "posicao_errada",
        "sem_livro",
        "livro_invalido",
        "semente",
        "orfao",
    ],
)
def test_vinculo_invalido_nao_gasta_nem_bloqueia_fila(banco, defeito):
    from raio_x.db.sqlite_orcamento import OrcamentoSqlite
    from raio_x.execucao.investigacao_modelo import ConflitoAtualizacao

    arm, original, segundo, _ = banco
    rede = Servidor()
    s = ServicoInvestigacao(arm, WS, transporte=TransporteDeTeste(rede))
    s.cancelar(segundo)
    run = identificador(original)
    em = "2026-12-01T12:00:00+00:00"
    if defeito != "sem_livro":
        OrcamentoSqlite(arm, workspace_id=WS, orcamento_id="atualizacao:" + run).abrir(
            dict(TETO, ms=1, acoes=0 if defeito == "livro_invalido" else 8)
        )
    if defeito != "orfao":
        arm.execucao.inserir_execucao(WS, run, "prospeccao", P, em)
        dados = {"posicao": 0, "n": 1}
        dados.update(
            {
                "posicao_bool": {"posicao": False},
                "n_bool": {"n": True},
                "n_zero": {"n": 0},
                "n_errado": {"n": 2},
                "posicao_errada": {"posicao": 1},
            }.get(defeito, {})
        )
        if defeito != "sem_evento":
            s.eventos.registrar_criacao(
                WS, run, {} if defeito == "ausente" else {"atualizacao": dados}
            )
        arm.grafo.gravar_nos(
            WS, run, [("dominio", C if defeito == "semente" else A)], em=em
        )
    teto = OrcamentoDaInvestigacao(**TETO)
    valido = s.atualizar(P, segundo, orcamento=teto).investigation_run_id
    antes = estado(arm)
    with pytest.raises(ConflitoAtualizacao):
        s.atualizar(P, original, orcamento=teto)
    assert s.ler(run) is None
    s.executar(run)
    assert s.proxima() == valido and not rede.pedidos
    assert estado(arm) == antes
    s.executar(valido)
    assert rede.pedidos and s.ler(valido).orcamento.acoes.gasto == 1


def test_somente_sementes_da_origem(banco):
    arm, original, *_ = banco
    em = "2026-12-01T12:00:00+00:00"
    arm.grafo.gravar_nos(WS, original, [("dominio", C)], em=em)
    arm.grafo.gravar_arestas(
        WS,
        original,
        [
            dict(
                relacao="links_to",
                de_tipo="dominio",
                de_valor=A,
                para_tipo="dominio",
                para_valor=C,
                origem_adaptador="site",
                origem_fonte="site",
                origem_recurso_tipo="dominio",
                origem_recurso_valor=A,
                evidence_id="e1",
                escopo="site",
                identidades=[],
            )
        ],
        em=em,
    )
    s = ServicoInvestigacao(arm, WS)
    novo = s.atualizar(P, original, orcamento=OrcamentoDaInvestigacao(**TETO))
    assert arm.grafo.listar_nos(WS, novo.investigation_run_id) == [("dominio", A)]


def test_queda_apos_captura_nao_duplica_gasto_ou_ocorrencia(
    banco, tmp_path, monkeypatch
):
    arm, original, outro, _ = banco
    agora = Relogio(passo=timedelta())
    transporte = TransporteDeTeste(Servidor())
    s = ServicoInvestigacao(arm, WS, agora=agora, transporte=transporte)
    s.pausar(outro)
    inicial = livros(arm)
    limite = OrcamentoDaInvestigacao(**TETO)
    run = s.atualizar(P, original, orcamento=limite).investigation_run_id
    executar = LeitorComCaptura.executar

    class Queda(BaseException):
        pass

    def cair(self, acao):
        executar(self, acao)
        raise Queda

    with monkeypatch.context() as m:
        m.setattr(LeitorComCaptura, "executar", cair)
        with pytest.raises(Queda):
            s.executar(run)
    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path)) as nova:
        retomada = ServicoInvestigacao(nova, WS, agora=agora, transporte=transporte)
        assert not retomada.atualizar(P, original, orcamento=limite).criada
        assert retomada.proxima() is None
        assert retomada.ler(run).orcamento.acoes.gasto == 0
        agora.avancar(seconds=421)
        assert retomada.proxima() == run
        retomada.executar(run)
        resultado = retomada.ler(run)
        assert resultado.estado == "concluida"
        assert (
            resultado.orcamento.acoes.gasto
            == resultado.orcamento.acoes.gasto_desta
            == 1
        )
        assert resultado.orcamento.acoes.reservado == 0
        assert resultado.orcamento.bytes.gasto > 0
        assert livros(arm)[:1] == inicial
        assert arm.tx.execute("SELECT count(*) FROM source_occurrence").fetchone() == (
            2,
        )
        assert arm.tx.execute("SELECT count(*) FROM snapshot").fetchone() == (2,)
        assert retomada.atualizar(
            P, original, orcamento=limite
        ).investigation_run_id == identificador(original, 2)


def test_falhou_com_tres_sites_e_atualizacao_encerrada(banco, tmp_path):
    arm, _, segundo, _ = banco
    s = ServicoInvestigacao(arm, WS)
    s.informar_sites(P, [site(2, A, C)])
    s.ciclo.iniciar(WS, segundo)
    s.ciclo.falhar(WS, segundo, "erro")
    with cliente(tmp_path) as c:
        r = c.post(ROTA, json=pedido(segundo, dict(TETO, tokens=200000)))
        assert r.status_code == 201
        novo = r.json()["investigation_run_id"]
        assert arm.grafo.listar_nos(WS, novo) == arm.grafo.listar_nos(WS, segundo)
        assert c.post(f"/api/tarefas/{novo}/cancelar").status_code == 200
        assert c.post(ROTA, json=pedido(novo)).status_code == 404
        assert s.ler(segundo).estado == "falhou"
