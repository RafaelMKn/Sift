"""Jornada HTTP do contrato da #357, com catálogo e transporte sintéticos."""

import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from prospeccao_sintetica import CONFIRMACAO, PLANO, identidade, publicar_catalogo

from raio_x import cli
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.execucao.investigacao import ServicoInvestigacao
from raio_x.provedores_ia import ConfigIA
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao


def selecionar(c):
    p = c.post(
        "/api/prospeccoes", json={"plano": PLANO, "confirmacao_orcamento": CONFIRMACAO}
    ).json()
    base = "/api/prospeccoes/" + p["prospecting_run_id"]
    assert c.get(base + "/investigacao").status_code == 409
    ids = [identidade(3), identidade(4)]
    assert (
        c.post(
            base + "/selecao", json={"modo": "manual", "identidades": ids}
        ).status_code
        == 201
    )
    previa = c.get(base + "/previa").json()
    return base, {
        i["identidade"]: i["investigation_run_id"]
        for i in previa["itens"]
        if i["selecionado"]
    }


@pytest.fixture
def cliente(tmp_path):
    raiz = tmp_path / "catalogo"
    publicar_catalogo(raiz)
    args = SimpleNamespace(saida=tmp_path, host="127.0.0.1", catalogo=raiz)
    with TestClient(cli._app_da_web(args, cli.ligar_execucao_web(tmp_path))) as c:
        yield c


def pedido(limites, *sites):
    return {
        "confirmacao_orcamento": limites,
        "sites": [{"identidade": i, "dominios": [d]} for i, d in sites],
    }


def corromper_config_ia(tmp_path):
    arquivo = tmp_path / "workspace" / "config_ia.json"
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_bytes(b'{"provedor_ativo":')


def test_detalhe_da_avulsa_com_config_ia_corrompida(cliente, tmp_path):
    corromper_config_ia(tmp_path)
    resposta = cliente.post(
        "/api/tarefas/consulta", json={"url": "https://example.org/"}
    )
    assert resposta.status_code == 202
    detalhe = aguardar(cliente, "/api/tarefas/" + resposta.json()["id"], "falhou")
    assert detalhe["estado"] == "falhou"
    assert detalhe["erro"].startswith("ConfigIACorrompida:")


def test_orcamento_confirmado_e_controles_sem_reler_config_ia(cliente, tmp_path):
    base, ids = selecionar(cliente)
    rota = base + "/investigacao"
    limites = cliente.get(rota).json()["sugestao"]
    assert cliente.post(rota, json=pedido(limites)).status_code == 201
    corromper_config_ia(tmp_path)
    candidato, run = next(iter(ids.items()))
    tarefa = "/api/tarefas/" + run
    r = cliente.post(rota, json=pedido(limites, (candidato, "example.org")))
    assert r.status_code == 200 and r.json()["sites_gravados"] == 1
    assert cliente.post(rota, json=pedido(dict(limites, acoes=1))).status_code == 409
    assert cliente.get(base + "/investigacoes").status_code == 200
    assert cliente.get(tarefa).status_code == 200
    for acao in ("pausar", "retomar", "cancelar"):
        assert cliente.post(tarefa + "/" + acao).status_code == 200


def test_sugestao_so_le_selecionados_e_revalida_teto(cliente, tmp_path):
    base, _ = selecionar(cliente)
    rota = base + "/investigacao"
    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path)) as arm:
        inicial = cliente.get(rota).json()
        assert inicial == {
            "candidatos": 2,
            "sugestao": {"acoes": 16, "bytes": 20971520, "tokens": 400000},
            "ia_com_limite": True,
            "confirmado": None,
            "leitura_ativa": False,
        }
        assert arm.tx.execute("SELECT count(*) FROM orcamento").fetchone() == (0,)
    ConfigIA(tmp_path).atualizar(provedor_ativo="openai")
    assert cliente.post(rota, json=pedido(inicial["sugestao"])).status_code == 422
    leitura = cliente.get(rota).json()
    assert not leitura["ia_com_limite"] and leitura["sugestao"]["tokens"] == 0
    assert (
        cliente.post(rota, json=pedido(dict(leitura["sugestao"], tokens=1))).status_code
        == 422
    )
    assert cliente.get(rota).json()["confirmado"] is None


def test_confirmacoes_concorrentes_paginacao_e_idempotencia(cliente, tmp_path):
    base, ids = selecionar(cliente)
    rota = base + "/investigacao"
    limites = cliente.get(rota).json()["sugestao"]
    barreira = Barrier(2)

    def enviar(_):
        barreira.wait(timeout=5)
        return cliente.post(rota, json=pedido(limites))

    with ThreadPoolExecutor(2) as pool:
        respostas = sorted(pool.map(enviar, range(2)), key=lambda r: r.status_code)
    assert [(r.status_code, r.json()["criada"]) for r in respostas] == [
        (200, False),
        (201, True),
    ]
    assert cliente.get(rota).json()["confirmado"] == limites
    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path)) as arm:
        assert arm.tx.execute("SELECT count(*) FROM orcamento").fetchone() == (1,)
        assert arm.tx.execute("SELECT count(*) FROM investigation_run").fetchone() == (
            2,
        )
    lista = base + "/investigacoes"
    depois = ""
    for identidade_, run in ids.items():
        pagina = cliente.get(lista, params={"depois": depois, "limite": 1}).json()
        assert pagina["total"] == 2
        (item,) = pagina["itens"]
        assert item == cliente.get("/api/tarefas/" + run).json()
        assert item["investigacao"]["candidato"]["identidade"] == identidade_
        assert item["investigacao"]["aguardando"] == "site"
        assert item["investigacao"]["orcamento"]["ms"] is None
        depois = pagina["proximo"]
    assert depois is None
    site = (next(iter(ids)), "example.com")
    for novos in (1, 0):
        r = cliente.post(rota, json=pedido(limites, site))
        assert r.status_code == 200 and r.json()["sites_gravados"] == novos
    assert cliente.post(rota, json=pedido(dict(limites, acoes=2))).status_code == 409
    assert cliente.get("/api/tarefas").json() == []


def test_pausa_cancelamento_repetidos_sem_evento_extra(cliente, tmp_path):
    _, ids = selecionar(cliente)
    run = next(iter(ids.values()))
    tarefa = "/api/tarefas/" + run
    for pedido_, estado in [
        ("pausar", "pausada"),
        ("retomar", "na_fila"),
        ("cancelar", "cancelada"),
    ]:
        for _ in range(2):
            r = cliente.post(tarefa + "/" + pedido_)
            assert r.status_code == 200 and r.json()["estado_execucao"] == estado
    assert cliente.post(tarefa + "/retomar").status_code == 409
    assert cliente.post(tarefa + "/duplicar").status_code == 409
    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path)) as arm:
        eventos = [
            e["evento"]
            for e in arm.execucao.listar_eventos(
                cli.WORKSPACE_BETA, "investigation_run", run
            )
        ]
        assert (
            eventos.count("execucao_pausada")
            == eventos.count("execucao_cancelada")
            == 1
        )


def test_recusas_fixas_e_sem_eco(cliente, tmp_path, caplog):
    base, ids = selecionar(cliente)
    rota = base + "/investigacao"
    marca = "marcador-sintetico"
    lim = cliente.get(rota).json()["sugestao"]
    for corpo in [
        pedido(lim, (marca, "example.net")),
        pedido(lim, (next(iter(ids)), marca + "/x")),
        pedido(dict(lim, acoes=marca)),
        {"sites": marca},
        pedido(dict(lim, acoes=True)),
    ]:
        r = cliente.post(rota, json=corpo)
        assert (
            r.status_code == 422
            and marca not in r.text
            and r.json()["detail"]["codigo"]
        )
    assert marca not in caplog.text
    assert cliente.get(rota).json()["confirmado"] is None
    assert cliente.get(base + "/investigacoes?limite=0").status_code == 422
    assert cliente.get(base + "/investigacoes?depois=abc").status_code == 422
    assert cliente.get("/api/prospeccoes/outro/investigacao").status_code == 404
    with TestClient(criar_app(tmp_path / "sem")) as c:
        assert c.get(rota).status_code == 503


def test_jornada_357_da_previa_a_conclusao_com_avulsa_livre(tmp_path):
    from contextlib import nullcontext

    from test_pipeline import VerificadorFalso, ok

    from raio_x.execucao.investigacao import TransporteDeTeste
    from raio_x.web.tarefas import Tarefas

    chegou, liberar = Event(), Event()

    def responder(req):
        chegou.set()
        assert liberar.wait(10)
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            content=b"<html>sem pista</html>",
        )

    catalogo = tmp_path / "catalogo"
    publicar_catalogo(catalogo)
    tarefas = Tarefas(
        tmp_path,
        execucao=cli.ligar_execucao_web(tmp_path),
        fabrica_buscador=lambda: nullcontext(ok),
        verificar_fn=VerificadorFalso(),
    )
    app = criar_app(
        tmp_path,
        tarefas=tarefas,
        prospeccao=cli.ligar_prospeccao(pasta_do_banco(tmp_path), catalogo),
        investigacao=cli.ligar_investigacao(
            tmp_path, transporte=TransporteDeTeste(responder)
        ),
    )
    with TestClient(app) as c:
        base, ids = selecionar(c)
        rota = base + "/investigacao"
        lim = c.get(rota).json()["sugestao"]
        assert not chegou.is_set()
        assert (
            c.post(rota, json=pedido(lim, (identidade(3), "example.com"))).status_code
            == 201
        )
        tarefa = "/api/tarefas/" + ids[identidade(3)]
        try:
            assert chegou.wait(5)
            avulsa = c.post(
                "/api/tarefas/consulta", json={"url": "https://example.org/"}
            ).json()
            aguardar(c, "/api/tarefas/" + avulsa["id"])
        finally:
            liberar.set()
        fim = aguardar(c, tarefa)
        assert fim["investigacao"]["parada"] == {
            "codigo": "sem_pistas",
            "natureza": "fim_normal",
        }
        assert c.post(tarefa + "/retomar").status_code == 409
        assert (
            c.post(
                rota,
                json=pedido(
                    lim, (identidade(4), "example.org"), (identidade(3), "example.net")
                ),
            ).status_code
            == 409
        )
        assert (
            c.get("/api/tarefas/" + ids[identidade(4)]).json()["investigacao"][
                "aguardando"
            ]
            == "site"
        )


def aguardar(c, tarefa, estado="concluida"):
    fim = time.monotonic() + 6
    while time.monotonic() < fim:
        resposta = c.get(tarefa)
        assert resposta.status_code == 200
        dados = resposta.json()
        if dados["estado_execucao"] == estado:
            return dados
        time.sleep(0.02)
    raise AssertionError(dados)


def aguardar_analise(c, tarefa):
    # A análise continua depois de a investigação concluir: quem a compara espera o fim dela.
    fim = time.monotonic() + 6
    analise = None
    while time.monotonic() < fim:
        analise = c.get(tarefa).json()["investigacao"]["analise"]
        if analise and analise["estado"] == "concluida":
            return
        time.sleep(0.02)
    raise AssertionError(analise)


def test_respostas_openapi_da_investigacao(cliente, tmp_path):
    from test_prospeccao_openapi import Observador

    o = Observador(cliente.app.openapi())
    base, ids = selecionar(cliente)
    lim = cliente.get(base + "/investigacao").json()["sugestao"]
    novo = cliente.post(
        "/api/prospeccoes", json={"plano": PLANO, "confirmacao_orcamento": CONFIRMACAO}
    ).json()
    sem_selecao = "/api/prospeccoes/" + novo["prospecting_run_id"]
    with TestClient(criar_app(tmp_path / "sem-fabrica")) as sem:
        for metodo, sufixo in [
            ("get", "/investigacao"),
            ("post", "/investigacao"),
            ("get", "/investigacoes"),
        ]:
            modelo = "/api/prospeccoes/{prospecting_run_id}" + sufixo

            def conferir(c, p, metodo=metodo, sufixo=sufixo, modelo=modelo, **opcoes):
                return o.conferir(
                    getattr(c, metodo)(p + sufixo, **opcoes), metodo, modelo
                )

            corpo = {"json": pedido(lim)} if metodo == "post" else {}
            for c, p in [
                (sem, base),
                (cliente, "/api/prospeccoes/outro"),
                (cliente, sem_selecao),
                (cliente, base),
            ]:
                conferir(c, p, **corpo)
            if metodo == "post":
                conferir(cliente, base, **corpo)
                r = conferir(cliente, base, json=pedido(dict(lim, acoes=True)))
                assert r.json()["detail"]["codigo"] == "orcamento_invalido"
                r = conferir(cliente, base, json=pedido(lim, (next(iter(ids)), None)))
                assert r.json()["detail"]["codigo"] == "site_invalido"
            elif sufixo.endswith("es"):
                conferir(cliente, base, params={"limite": 0})
            else:
                conferir(cliente, "/api/prospeccoes/" + "a" * 201)
            assert o.vistos[metodo, modelo] == set(
                o.spec["paths"][modelo][metodo]["responses"]
            )


def test_subida_nao_rouba_posse_valida_e_recupera_vencida(cliente, tmp_path):
    from datetime import UTC, datetime

    from raio_x.db.sqlite_posse import PosseSqlite
    from raio_x.execucao.ciclo import Ciclo

    base, ids = selecionar(cliente)
    viva, vencida = ids.values()
    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path)) as arm:
        for run in ids.values():
            Ciclo(arm.execucao).iniciar(cli.WORKSPACE_BETA, run)
        assert PosseSqlite(arm, workspace_id=cli.WORKSPACE_BETA).assumir(viva, 420)
        assert PosseSqlite(
            arm,
            workspace_id=cli.WORKSPACE_BETA,
            relogio=lambda: datetime(2020, 1, 1, tzinfo=UTC),
        ).assumir(vencida, 420)
    args = SimpleNamespace(saida=tmp_path, catalogo=None, host="127.0.0.1")
    with TestClient(cli._app_da_web(args, cli.ligar_execucao_web(tmp_path))) as outro:
        assert outro.get("/api/tarefas/" + viva).json()["estado_execucao"] == "rodando"
        assert (
            outro.get("/api/tarefas/" + vencida).json()["estado_execucao"] == "na_fila"
        )


def test_cliente_da_357_usa_o_servidor_real_em_memoria(tmp_path):
    import json
    import subprocess
    from pathlib import Path
    from raio_x.execucao.investigacao import TransporteDeTeste

    catalogo = tmp_path / "catalogo"
    publicar_catalogo(catalogo)

    def responder(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            content=b"<html>sem pista</html>",
        )

    app = criar_app(
        tmp_path,
        execucao=cli.ligar_execucao_web(tmp_path),
        prospeccao=cli.ligar_prospeccao(pasta_do_banco(tmp_path), catalogo),
        investigacao=cli.ligar_investigacao(
            tmp_path, transporte=TransporteDeTeste(responder)
        ),
    )
    arquivo = Path(__file__).with_name("cliente_investigacao.mjs")
    with TestClient(app) as c:
        base, ids = selecionar(c)
        comando = ["node", str(arquivo), base.rsplit("/", 1)[1]]
        with subprocess.Popen(  # noqa: S603 — cliente fixo do repositório, sem shell.
            comando, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        ) as cliente_js:
            try:
                for linha in cliente_js.stdout:
                    pedido_js = json.loads(linha)
                    r = c.request(
                        pedido_js["metodo"],
                        pedido_js["url"],
                        content=pedido_js.get("corpo"),
                        headers={"content-type": "application/json"},
                    )
                    if r.status_code == 201:
                        tarefa = "/api/tarefas/" + next(iter(ids.values()))
                        aguardar(c, tarefa)
                        aguardar_analise(c, tarefa)
                    print(
                        json.dumps({"status": r.status_code, "resposta": r.json()}),
                        file=cliente_js.stdin,
                        flush=True,
                    )
                assert cliente_js.wait(timeout=10) == 0
            finally:
                if cliente_js.poll() is None:
                    cliente_js.kill()


def test_qualificacao_e_resumo_da_meta_na_rota(cliente, tmp_path):
    from datetime import UTC, datetime

    from raio_x.qualificacao import Icp
    from raio_x.qualificacao.servico import HistoricoDeQualificacoes

    base, ids = selecionar(cliente)
    rota = base + "/investigacoes"
    resumo = {
        "meta": PLANO["meta"],
        "unidades_acionaveis": 0,
        "leads_acionaveis": 0,
        "atingida": False,
    }
    lista = cliente.get(rota).json()
    assert lista["resumo_da_meta"] == resumo
    tarefa = "/api/tarefas/" + next(iter(ids.values()))
    sem_icp = cliente.get(tarefa).json()["investigacao"]["qualificacao"]
    assert sem_icp == {
        "icp_ativo": False,
        "versoes": {"icp": None, "politica": None, "ranking": None},
        "ofertas": [],
    }
    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path)) as arm:
        historico = HistoricoDeQualificacoes(
            arm.qualificacoes, lambda _ws, r: r, agora=lambda: datetime.now(UTC)
        )
        historico.gravar_icp(Icp(cli.WORKSPACE_BETA, "icp", 1, ("uf:um_de:RJ",)))
        historico.ativar_icp(cli.WORKSPACE_BETA, "icp", 1, autor="pessoa")
    com_icp = cliente.get(tarefa).json()["investigacao"]["qualificacao"]
    assert com_icp["icp_ativo"] is True and com_icp["versoes"]["icp"] == 1
    assert cliente.get(rota).json()["resumo_da_meta"] == resumo


def test_meta_atingida_e_campo_a_parte_de_aguardando_na_rota(cliente, monkeypatch):
    base, ids = selecionar(cliente)
    (i1, run1), (_, run2) = ids.items()

    def lido(run):
        bloco = cliente.get("/api/tarefas/" + run).json()["investigacao"]
        return bloco["aguardando"], bloco["meta_atingida"]

    assert lido(run1) == lido(run2) == ("confirmacao", False)
    rota = base + "/investigacao"
    limites = cliente.get(rota).json()["sugestao"]
    atingida = []
    monkeypatch.setattr(
        ServicoInvestigacao, "_meta_atingida", lambda _s, _p: bool(atingida)
    )
    assert cliente.post(rota, json=pedido(limites)).status_code == 201
    assert lido(run1) == lido(run2) == ("site", False)
    atingida.append(True)
    assert (
        cliente.post(rota, json=pedido(limites, (i1, "example.com"))).status_code == 200
    )
    assert lido(run1) == (None, True)
    assert lido(run2) == ("site", True)
