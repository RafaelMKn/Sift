"""Critério 4 da #211: `POST /api/tarefas/{id}/duplicar` cria com a mesma entrada e respeita o lote em aberto."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest

pytest.importorskip("fastapi")
from apoio import (  # noqa: E402
    WS,
    Buscador,
    esperar,
    eventos_do_banco,
    execucao_do_banco,
    itens_do_banco,
    ligar,
)
from apoio_detalhe import (  # noqa: E402
    URL_A,
    URL_B,
    URL_C,
    contar_tabelas,
    linhas,
    portas,  # noqa: E402
)
from fastapi.testclient import TestClient  # noqa: E402
from test_pipeline import VerificadorFalso  # noqa: E402

from raio_x.erros import ExecucaoInvalida, ReferenciaInexistente  # noqa: E402
from raio_x.web import tarefas_duraveis  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402
from raio_x.web.tarefas_duraveis import (  # noqa: E402
    MENSAGEM_LOTE_EM_ANDAMENTO,
    TarefasDuraveis,
)

CSV = f"id,url\n1,{URL_A}\n2,{URL_B}\n3,{URL_C}\n".encode()


def _montar(tmp_path, buscador, **opcoes):
    tarefas = Tarefas(
        tmp_path / "saida",
        fabrica_buscador=buscador,
        verificar_fn=VerificadorFalso(),
        execucao=ligar(tmp_path),
    )
    return criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)


@pytest.fixture
def cliente(tmp_path):
    with TestClient(_montar(tmp_path, Buscador())) as c:
        yield c


def _estado(cliente, id_):
    return cliente.get(f"/api/tarefas/{id_}").json()["estado_execucao"]


def _aguardar(cliente, id_, estados=("concluida", "falhou", "cancelada")):
    esperar(lambda: _estado(cliente, id_) in estados)
    return cliente.get(f"/api/tarefas/{id_}").json()


def _enviar(cliente, conteudo=CSV, nome="leads.csv"):
    r = cliente.post("/api/tarefas/lote/upload", files={"arquivo": (nome, conteudo)})
    assert r.status_code == 202, r.text
    return r.json()


def _entrada(tmp_path, run_id):
    """O que a execução guarda como entrada: `(acao, recurso, escopo)` dos itens de coleta e verificação."""
    return [
        (i["acao"], i["recurso"], i["escopo"])
        for i in itens_do_banco(tmp_path, run_id)
        if i["acao"] != "preparar"
    ]


def _foto(tmp_path):
    """Tudo o que a duplicação poderia gravar: execuções, itens, eventos, lotes e pastas de lote."""
    pastas = sorted(p.name for p in (tmp_path / "saida" / "lotes").glob("L*"))
    tabelas = contar_tabelas(tmp_path)
    return tabelas, pastas


# ------------------------------------------------------------------------------ o caminho feliz
def test_duplicar_lote_cria_tarefa_nova_com_a_mesma_entrada(cliente, tmp_path):
    origem = _enviar(cliente)
    _aguardar(cliente, origem["id"])
    antes = (
        execucao_do_banco(tmp_path, origem["id"]),
        itens_do_banco(tmp_path, origem["id"]),
        eventos_do_banco(tmp_path, origem["id"]),
    )

    resposta = cliente.post(f"/api/tarefas/{origem['id']}/duplicar")

    assert resposta.status_code == 201, resposta.text
    nova = resposta.json()
    assert nova["id"] != origem["id"] and nova["investigation_run_id"] == nova["id"]
    assert (nova["tipo"], nova["estado"], nova["estado_execucao"]) == (
        "lote",
        "na_fila",
        "na_fila",
    )
    assert nova["arquivo"] == "leads.csv" and nova["lote_id"] != origem["lote_id"]
    assert _entrada(tmp_path, nova["id"]) == _entrada(tmp_path, origem["id"])
    assert len(_entrada(tmp_path, nova["id"])) == 6  # 3 coletas e 3 verificações
    # O evento de criação cita a origem.
    primeiro = eventos_do_banco(tmp_path, nova["id"])[0]
    assert primeiro["evento"] == "execucao_criada" and primeiro["sequencia"] == 1
    assert primeiro["carga"]["duplicada_de"] == origem["id"]
    assert primeiro["carga"]["estado_novo"] == "na_fila"
    # A origem não muda.
    assert antes == (
        execucao_do_banco(tmp_path, origem["id"]),
        itens_do_banco(tmp_path, origem["id"]),
        eventos_do_banco(tmp_path, origem["id"]),
    )
    # E a nova roda até o fim, como um envio novo, com o lote dela ativo.
    fim = _aguardar(cliente, nova["id"])
    assert fim["estado_execucao"] == "concluida" and (fim["feitos"], fim["total"]) == (
        6,
        6,
    )
    lotes = cliente.get("/api/lotes").json()
    assert lotes["ativo"] == nova["lote_id"]
    assert {origem["lote_id"], nova["lote_id"]} == {
        x["lote_id"] for x in lotes["lotes"]
    }
    assert all(x["estado"] == "concluido" for x in lotes["lotes"])
    assert eventos_do_banco(tmp_path, nova["id"])[-1]["evento"] == "execucao_concluida"


def test_duplicar_lote_copia_a_planilha_enviada(cliente, tmp_path):
    origem = _enviar(cliente)
    _aguardar(cliente, origem["id"])
    nova = cliente.post(f"/api/tarefas/{origem['id']}/duplicar").json()
    lotes = tmp_path / "saida" / "lotes"
    assert (lotes / nova["lote_id"] / "entrada.csv").read_bytes() == CSV
    assert (lotes / origem["lote_id"] / "entrada.csv").read_bytes() == CSV
    registro = {x["lote_id"]: x for x in cliente.get("/api/lotes").json()["lotes"]}
    for campo in ("arquivo_original", "total_urls", "ignoradas", "coluna_url"):
        assert registro[nova["lote_id"]][campo] == registro[origem["lote_id"]][campo]
    assert registro[nova["lote_id"]]["tarefa_id"] == nova["id"]


def test_duplicar_consulta_repete_a_url_e_nao_sobrescreve_o_resultado(
    cliente, tmp_path
):
    origem = cliente.post("/api/tarefas/consulta", json={"url": URL_A}).json()
    fim = _aguardar(cliente, origem["id"])
    assert fim["estado_execucao"] == "concluida"

    resposta = cliente.post(f"/api/tarefas/{origem['id']}/duplicar")

    assert resposta.status_code == 201, resposta.text
    nova = resposta.json()
    assert (
        nova["tipo"] == "consulta"
        and nova["url"] == URL_A
        and nova["estado"] == "na_fila"
    )
    cid = linhas(
        tmp_path,
        "SELECT escopo FROM work_item WHERE investigation_run_id = ? AND acao = 'preparar'",
        (nova["id"],),
    )[0][0]
    assert _entrada(tmp_path, nova["id"]) == [
        ("coletar", URL_A, f"1:{cid}"),
        ("verificar", URL_A, f"1:{cid}"),
    ]
    novo_fim = _aguardar(cliente, nova["id"])
    assert novo_fim["estado_execucao"] == "concluida"
    assert novo_fim["resultado_id"] != fim["resultado_id"]  # outro id de resultado
    assert (tmp_path / "saida" / "consultas" / fim["resultado_id"]).is_dir()
    assert (tmp_path / "saida" / "consultas" / novo_fim["resultado_id"]).is_dir()
    primeiro = eventos_do_banco(tmp_path, nova["id"])[0]
    assert primeiro["carga"]["duplicada_de"] == origem["id"]


def test_issue_211_resultados_distintos_no_mesmo_segundo(
    cliente, tmp_path, monkeypatch
):
    class RelogioFixo(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 20, 12, 0, 0, tzinfo=tz)

    ids = iter(("ab12000000", "ab12000001"))
    monkeypatch.setattr(tarefas_duraveis, "datetime", RelogioFixo)
    monkeypatch.setattr(tarefas_duraveis, "_novo_id", lambda: next(ids))
    resposta = cliente.post("/api/tarefas/consulta", json={"url": URL_A})
    assert resposta.status_code == 202, resposta.text
    origem = _aguardar(cliente, resposta.json()["id"], ("concluida",))
    consultas = tmp_path / "saida" / "consultas"
    original = consultas / origem["resultado_id"] / "resultado.json"
    antes = b'[{"marcador": "resultado sintetico da origem"}]'
    original.write_bytes(antes)

    resposta = cliente.post(f"/api/tarefas/{origem['id']}/duplicar")
    assert resposta.status_code == 201, resposta.text
    copia = _aguardar(cliente, resposta.json()["id"], ("concluida",))
    assert copia["id"] != origem["id"]
    assert (copia["resultado_id"] == origem["resultado_id"], original.read_bytes()) == (
        False,
        antes,
    )
    assert (consultas / copia["resultado_id"] / "resultado.json").is_file()


def test_origem_cancelada_pode_ser_duplicada(tmp_path):
    buscador = Buscador(parar_na=1)
    with TestClient(_montar(tmp_path, buscador)) as cliente:
        origem = _enviar(cliente)
        assert buscador.chegou.wait(10)
        assert cliente.post(f"/api/tarefas/{origem['id']}/cancelar").status_code == 200
        buscador.liberar.set()
        _aguardar(cliente, origem["id"], ("cancelada",))
        resposta = cliente.post(f"/api/tarefas/{origem['id']}/duplicar")
        assert resposta.status_code == 201, resposta.text
        assert _entrada(tmp_path, resposta.json()["id"]) == _entrada(
            tmp_path, origem["id"]
        )


def test_origem_que_falhou_pode_ser_duplicada(tmp_path):
    class Falha(Buscador):
        def _buscar(self, url):
            raise RuntimeError("falha sintética do buscador")

    with TestClient(_montar(tmp_path, Falha())) as cliente:
        origem = _enviar(cliente)
        assert _aguardar(cliente, origem["id"])["estado_execucao"] == "falhou"
        resposta = cliente.post(f"/api/tarefas/{origem['id']}/duplicar")
        assert resposta.status_code == 201, resposta.text
        assert _entrada(tmp_path, resposta.json()["id"]) == _entrada(
            tmp_path, origem["id"]
        )


def test_lote_de_uma_so_url_e_o_limite_inferior(cliente, tmp_path):
    origem = _enviar(cliente, f"id,url\n1,{URL_A}\n".encode())
    _aguardar(cliente, origem["id"])
    nova = cliente.post(f"/api/tarefas/{origem['id']}/duplicar").json()
    assert _entrada(tmp_path, nova["id"]) == [
        ("coletar", URL_A, "1:1"),
        ("verificar", URL_A, "1:1"),
    ]
    assert _aguardar(cliente, nova["id"])["total"] == 2


@pytest.mark.parametrize(
    ("planilha", "escopos"),
    [
        (f"id,url\nloja-7,{URL_A}\nloja_8,{URL_B}\n", ["1:loja-7", "2:loja_8"]),
        (
            f"url\n{URL_A}\n{URL_B}\n",
            ["1:1", "2:2"],
        ),  # sem coluna de id: o número da linha
    ],
)
def test_id_da_linha_e_o_mesmo_na_copia(cliente, tmp_path, planilha, escopos):
    origem = _enviar(cliente, planilha.encode())
    _aguardar(cliente, origem["id"])
    nova = cliente.post(f"/api/tarefas/{origem['id']}/duplicar").json()
    assert _entrada(tmp_path, nova["id"]) == _entrada(tmp_path, origem["id"])
    assert [e[2] for e in _entrada(tmp_path, nova["id"])] == escopos * 2


# ------------------------------------------------------------------------ o lote em aberto
@pytest.fixture
def com_lote_em_aberto(tmp_path):
    """Um lote `X` concluído e um lote `Y` parado na primeira coleta (em aberto, 2º acesso do buscador)."""
    buscador = Buscador(parar_na=2)
    with TestClient(_montar(tmp_path, buscador)) as cliente:
        x = _enviar(cliente)
        _aguardar(cliente, x["id"])
        y = _enviar(cliente)
        assert buscador.chegou.wait(10)
        yield cliente, x, y, buscador
        buscador.liberar.set()
        _aguardar(cliente, y["id"])


def test_com_outro_lote_em_aberto_e_409_e_nada_e_gravado(com_lote_em_aberto, tmp_path):
    cliente, x, _, buscador = com_lote_em_aberto
    antes = _foto(tmp_path)
    arquivos = sorted(p.name for p in (tmp_path / "saida" / "lotes").iterdir())

    resposta = cliente.post(f"/api/tarefas/{x['id']}/duplicar")

    assert resposta.status_code == 409, resposta.text
    assert resposta.json() == {"detail": MENSAGEM_LOTE_EM_ANDAMENTO}
    assert _foto(tmp_path) == antes  # nenhuma execução, item, evento, lote nem pasta
    assert sorted(p.name for p in (tmp_path / "saida" / "lotes").iterdir()) == arquivos
    assert buscador.urls == [URL_A, URL_A]  # e nada rodou


def test_duplicar_o_lote_que_ainda_esta_em_aberto_tambem_e_409(
    com_lote_em_aberto, tmp_path
):
    cliente, _, y, _ = com_lote_em_aberto
    antes = _foto(tmp_path)
    assert cliente.post(f"/api/tarefas/{y['id']}/duplicar").status_code == 409
    assert _foto(tmp_path) == antes


def test_a_regra_do_lote_nao_vale_para_consulta(com_lote_em_aberto):
    cliente, *_ = com_lote_em_aberto
    # Uma consulta avulsa pode ser duplicada com um lote em aberto: a regra é só do lote.
    # O buscador do fixture está parado no 2º acesso: a consulta de origem nasce e fica na fila.
    origem = cliente.post("/api/tarefas/consulta", json={"url": URL_B}).json()
    resposta = cliente.post(f"/api/tarefas/{origem['id']}/duplicar")
    assert resposta.status_code == 201, resposta.text
    assert resposta.json()["tipo"] == "consulta"


def test_duplo_post_com_o_primeiro_ainda_aberto_cria_so_uma(tmp_path):
    buscador = Buscador(parar_na=2)
    with TestClient(_montar(tmp_path, buscador)) as cliente:
        x = _enviar(cliente)
        _aguardar(cliente, x["id"])
        primeira = cliente.post(f"/api/tarefas/{x['id']}/duplicar")
        assert primeira.status_code == 201, primeira.text
        assert buscador.chegou.wait(
            10
        )  # a nova ficou parada na primeira coleta: segue em aberto
        depois = _foto(tmp_path)
        segunda = cliente.post(f"/api/tarefas/{x['id']}/duplicar")
        assert segunda.status_code == 409, segunda.text
        assert _foto(tmp_path) == depois
        assert linhas(tmp_path, "SELECT COUNT(*) FROM investigation_run") == [(2,)]
        assert [
            e["carga"].get("duplicada_de")
            for i in (x["id"], primeira.json()["id"])
            for e in eventos_do_banco(tmp_path, i)
            if e["evento"] == "execucao_criada"
        ] == [None, x["id"]]
        buscador.liberar.set()
        _aguardar(cliente, primeira.json()["id"])


def test_dois_post_ao_mesmo_tempo_criam_uma_so(tmp_path):
    buscador = Buscador(parar_na=2)
    with TestClient(_montar(tmp_path, buscador)) as cliente:
        x = _enviar(cliente)
        _aguardar(cliente, x["id"])
        largada, respostas = threading.Barrier(2), []

        def duplicar():
            largada.wait(10)
            respostas.append(cliente.post(f"/api/tarefas/{x['id']}/duplicar"))

        threads = [threading.Thread(target=duplicar) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        assert sorted(r.status_code for r in respostas) == [201, 409]
        assert linhas(tmp_path, "SELECT COUNT(*) FROM investigation_run") == [(2,)]
        assert linhas(tmp_path, "SELECT COUNT(*) FROM lote") == [(2,)]
        buscador.liberar.set()
        _aguardar(
            cliente, next(r.json()["id"] for r in respostas if r.status_code == 201)
        )


def test_issue_211_409_em_duas_instancias_nao_deixa_residuos(tmp_path, monkeypatch):
    with (
        TestClient(_montar(tmp_path, Buscador())) as app_a,
        TestClient(_montar(tmp_path, Buscador())) as app_b,
    ):
        origem = _enviar(app_a)
        _aguardar(app_a, origem["id"], ("concluida",))
        antes, pastas_antes = _foto(tmp_path)
        lotes = tmp_path / "saida" / "lotes"
        entrada = lotes / origem["lote_id"] / "entrada.csv"
        largada, apos_leitura = threading.Barrier(2), threading.Barrier(2)
        checar = TarefasDuraveis.exigir_lote_disponivel

        def sincronizar_leitura_antiga(self):
            checar(self)
            apos_leitura.wait(10)

        # No código antigo, ambas as instâncias passam pela leitura antes de escrever.
        monkeypatch.setattr(
            TarefasDuraveis, "exigir_lote_disponivel", sincronizar_leitura_antiga
        )
        # Com o executor pausado, a única escrita legítima é a criação da tarefa vencedora.
        monkeypatch.setattr(TarefasDuraveis, "_agendar", lambda self, id_: None)
        rota = f"/api/tarefas/{origem['id']}/duplicar"

        def duplicar(app):
            largada.wait(10)
            return app.post(rota)

        with ThreadPoolExecutor(max_workers=2) as pool:
            respostas = list(pool.map(duplicar, (app_a, app_b)))

        assert sorted(r.status_code for r in respostas) == [201, 409]
        criada, recusada = sorted(respostas, key=lambda r: r.status_code)
        assert recusada.json() == {"detail": MENSAGEM_LOTE_EM_ANDAMENTO}
        nova = criada.json()
        depois, pastas_depois = _foto(tmp_path)
        assert depois == tuple(a + b for a, b in zip(antes, (1, 7, 1, 1), strict=True))
        assert set(pastas_depois) == {*pastas_antes, nova["lote_id"]}
        pasta_nova = lotes / nova["lote_id"]
        assert list(pasta_nova.iterdir()) == [pasta_nova / "entrada.csv"]
        assert (pasta_nova / "entrada.csv").read_bytes() == entrada.read_bytes() == CSV
        assert _entrada(tmp_path, nova["id"]) == _entrada(tmp_path, origem["id"])
        assert (
            eventos_do_banco(tmp_path, nova["id"])[0]["carga"]["duplicada_de"]
            == origem["id"]
        )
        assert {
            lote["lote_id"]: lote["tarefa_id"]
            for lote in app_a.get("/api/lotes").json()["lotes"]
        } == {
            origem["lote_id"]: origem["id"],
            nova["lote_id"]: nova["id"],
        }


# --------------------------------------------------------------------------- falha no meio
def test_falha_no_meio_nao_deixa_execucao_item_nem_evento_e_nao_trava_o_lote(
    tmp_path, monkeypatch
):
    with TestClient(
        _montar(tmp_path, Buscador()), raise_server_exceptions=False
    ) as cliente:
        x = _enviar(cliente)
        _aguardar(cliente, x["id"])
        antes = _foto(tmp_path)
        entrada = tmp_path / "saida" / "lotes" / x["lote_id"] / "entrada.csv"
        chamadas = []
        original = TarefasDuraveis._enfileirar

        def quebra_na_quarta(fila, run_id, acao, recurso, escopo):
            chamadas.append(escopo)
            if len(chamadas) == 4:
                raise RuntimeError("falha sintética no meio dos itens")
            original(fila, run_id, acao, recurso, escopo)

        monkeypatch.setattr(
            TarefasDuraveis, "_enfileirar", staticmethod(quebra_na_quarta)
        )
        resposta = cliente.post(f"/api/tarefas/{x['id']}/duplicar")
        monkeypatch.undo()

        assert resposta.status_code == 500 and len(chamadas) == 4
        assert _foto(tmp_path) == antes
        assert entrada.read_bytes() == CSV
        # Nada ficou em aberto: duplicar de novo funciona.
        assert cliente.post(f"/api/tarefas/{x['id']}/duplicar").status_code == 201


# ------------------------------------------------------------------- entrada ausente ou inválida
def test_id_desconhecido_e_404_e_o_corpo_enviado_e_ignorado(cliente, tmp_path):
    antes = _foto(tmp_path)
    resposta = cliente.post("/api/tarefas/nao-existe/duplicar", json={"url": URL_A})
    assert resposta.status_code == 404 and resposta.json() == {
        "detail": "Tarefa não encontrada"
    }
    assert _foto(tmp_path) == antes


def test_corpo_enviado_nao_muda_a_entrada_da_copia(cliente, tmp_path):
    origem = cliente.post("/api/tarefas/consulta", json={"url": URL_A}).json()
    _aguardar(cliente, origem["id"])
    nova = cliente.post(
        f"/api/tarefas/{origem['id']}/duplicar", json={"url": URL_C}
    ).json()
    assert nova["url"] == URL_A


# ------------------------------------------------------------------ o ciclo (a peça compartilhada)
def test_ciclo_duplicar_aceita_o_id_novo_e_recusa_o_da_origem(tmp_path):
    with portas(tmp_path) as (_, ciclo, _):
        ciclo.criar_avulsa(WS, investigation_run_id="origem-1")
        nova = ciclo.duplicar(WS, "origem-1", novo_id="copia-1")
        assert nova.investigation_run_id == "copia-1" and nova.estado == "na_fila"
        gerada = ciclo.duplicar(
            WS, "origem-1"
        )  # sem `novo_id`, o comportamento de sempre
        assert gerada.investigation_run_id not in ("origem-1", "copia-1")
        for invalido in ("origem-1", "", 7):
            with pytest.raises(ExecucaoInvalida):
                ciclo.duplicar(WS, "origem-1", novo_id=invalido)
        with pytest.raises(ReferenciaInexistente):
            ciclo.duplicar(WS, "nao-existe", novo_id="copia-2")
        assert execucao_ausente(ciclo, "copia-2")
    primeiro = eventos_do_banco(tmp_path, "copia-1")[0]
    assert primeiro["carga"] == {"estado_novo": "na_fila", "duplicada_de": "origem-1"}


def execucao_ausente(ciclo, run_id):
    return ciclo._arm.obter_execucao(WS, run_id) is None
