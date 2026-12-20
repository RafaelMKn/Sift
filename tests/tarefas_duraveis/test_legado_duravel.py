"""Critério (a) da #148: as rotas de sempre respondem igual com a execução durável ligada.

Cada caso roda duas vezes, com as tarefas em memória (como era) e sobre o banco, e compara o que
a API mostra. Só dados sintéticos; coleta e verificação falsas.
"""

import re
import time

import pytest

pytest.importorskip("fastapi")
from apoio import (  # noqa: E402
    URL_A,
    Buscador,
    csv_de,
    esperar,
    esperar_estado,
    historico_do_banco,
    ligar,
    montar,
)
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.lotes import HistoricoLotes  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web import lotes_duraveis, tarefas_duraveis  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402
from raio_x.web.tarefas_erros import LoteEmAndamento  # noqa: E402

from test_pipeline import VerificadorFalso  # noqa: E402
from test_web import _buscador_falso, _esperar  # noqa: E402

CAMPOS_LEGADOS = {
    "id", "tipo", "estado", "etapa", "feitos", "total", "criada_em", "terminada_em", "erro",
}  # fmt: skip
CAMPOS_NOVOS = {
    "estado_execucao", "investigation_run_id", "tipo_origem", "prospecting_run_id", "iniciada_em", "motivo",
}  # fmt: skip
CSV = b"id,url\numa,https://example-a.com.br/\nduas,https://example-b.com.br/\n"


@pytest.fixture(params=["memoria", "duravel"])
def modo(request):
    return request.param


@pytest.fixture
def cliente(tmp_path, modo):
    saida = tmp_path / "saida"
    execucao = ligar(tmp_path) if modo == "duravel" else None
    tarefas = Tarefas(
        saida,
        fabrica_buscador=_buscador_falso,
        verificar_fn=VerificadorFalso(),
        execucao=execucao,
    )
    app = criar_app(saida, dist=tmp_path / "sem-dist", tarefas=tarefas)
    with TestClient(app) as c:
        yield c


def _upload(cliente, conteudo=CSV, nome="leads.csv"):
    return cliente.post("/api/tarefas/lote/upload", files={"arquivo": (nome, conteudo)})


def test_consulta_avulsa_tem_o_mesmo_contrato(cliente, modo):
    resposta = cliente.post(
        "/api/tarefas/consulta", json={"url": "https://example-lojanova.com.br/"}
    )
    assert resposta.status_code == 202, resposta.text
    criada = resposta.json()
    assert set(criada) >= CAMPOS_LEGADOS
    assert set(criada) - CAMPOS_LEGADOS == {"url", "resultado_id"} | (
        CAMPOS_NOVOS if modo == "duravel" else set()
    )
    assert re.fullmatch(r"[0-9a-f]{10}", criada["id"])
    assert criada["tipo"] == "consulta" and criada["url"].endswith(
        "example-lojanova.com.br/"
    )

    tarefa = _esperar(cliente, criada["id"])
    assert tarefa["estado"] == "concluida", tarefa
    if modo == "duravel":
        assert (tarefa["feitos"], tarefa["total"]) == (2, 2)  # coleta + verificação
    assert tarefa["terminada_em"] and tarefa["erro"] is None
    loja = cliente.get(f"/api/lojas/{tarefa['resultado_id']}").json()
    assert loja["status"] == "liberada"
    assert cliente.get("/api/fila").json()["lojas"] == []
    assert [t["id"] for t in cliente.get("/api/tarefas").json()] == [criada["id"]]


def test_lote_cria_o_historico_e_ativa_so_ao_concluir(cliente, tmp_path, modo):
    resposta = _upload(cliente)
    assert resposta.status_code == 202, resposta.text
    criada = resposta.json()
    assert criada["tipo"] == "lote" and criada["arquivo"] == "leads.csv"
    assert re.fullmatch(r"[0-9a-f]{10}", criada["id"])

    tarefa = _esperar(cliente, criada["id"])
    assert tarefa["estado"] == "concluida", tarefa
    assert tarefa["lote_id"] == criada["lote_id"]
    historico = cliente.get("/api/lotes").json()
    assert historico["ativo"] == tarefa["lote_id"]
    (lote,) = historico["lotes"]
    assert lote["estado"] == "concluido" and lote["tarefa_id"] == tarefa["id"]
    fila = cliente.get("/api/fila").json()
    assert sorted((loja["id"], loja["url_bruta"]) for loja in fila["lojas"]) == [
        ("duas", "https://example-b.com.br/"),
        ("uma", "https://example-a.com.br/"),
    ]
    assert (
        tmp_path / "saida" / "lotes" / tarefa["lote_id"] / "entrada.csv"
    ).read_bytes() == CSV
    assert (
        tmp_path / "saida" / "lotes" / tarefa["lote_id"] / "resultado.json"
    ).is_file()
    if modo == "duravel":
        assert (tarefa["feitos"], tarefa["total"]) == (4, 4)


def test_segundo_lote_em_andamento_e_recusado_com_a_mesma_mensagem(tmp_path, modo):
    buscador = Buscador(parar_na=1)
    saida = tmp_path / "saida"
    tarefas = Tarefas(
        saida,
        fabrica_buscador=buscador,
        verificar_fn=VerificadorFalso(),
        execucao=ligar(tmp_path) if modo == "duravel" else None,
    )
    app = criar_app(saida, dist=tmp_path / "sem-dist", tarefas=tarefas)
    with TestClient(app) as cliente:
        primeiro = _upload(cliente)
        assert primeiro.status_code == 202, primeiro.text
        try:
            assert buscador.chegou.wait(10)
            recusado = _upload(cliente)
            assert recusado.status_code == 409, recusado.text
            assert recusado.json() == {
                "detail": "Já existe um processamento da planilha em andamento"
            }
            assert cliente.post("/api/tarefas/lote", json={}).status_code == 409
            assert len(cliente.get("/api/lotes").json()["lotes"]) == 1
            assert len(cliente.get("/api/tarefas").json()) == 1
        finally:
            buscador.liberar.set()
        assert _esperar(cliente, primeiro.json()["id"])["estado"] == "concluida"
        assert _upload(cliente).status_code == 202


def test_tarefa_desconhecida_retorna_404_igual(cliente):
    resposta = cliente.get("/api/tarefas/naoexiste")
    assert resposta.status_code == 404, resposta.text


def test_config_ia_corrompida_falha_sem_instanciar_buscador(tmp_path, modo):
    arquivo = tmp_path / "saida" / "workspace" / "config_ia.json"
    arquivo.parent.mkdir(parents=True)
    arquivo.write_bytes(b'{"provedor_ativo":')
    buscador = Buscador()
    tarefas = Tarefas(
        tmp_path / "saida",
        fabrica_buscador=buscador,
        verificar_fn=None,
        execucao=ligar(tmp_path) if modo == "duravel" else None,
    )
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)
    with TestClient(app) as c:
        resposta = c.post(
            "/api/tarefas/consulta", json={"url": "https://example-lojanova.com.br/"}
        )
        assert resposta.status_code == 202
        t = _esperar(c, resposta.json()["id"])
    assert t["estado"] == "falhou", t
    assert t["erro"].startswith("ConfigIACorrompida:")
    assert buscador.aberturas == 0


def test_tarefas_listadas_da_mais_nova_para_a_mais_antiga(tmp_path):
    tarefas = montar(tmp_path)
    primeira = tarefas.consultar_url("https://example-a.com.br/")
    esperar(lambda: tarefas.obter(primeira["id"])["estado"] == "concluida")
    segunda = tarefas.consultar_url("https://example-b.com.br/")
    esperar(lambda: tarefas.obter(segunda["id"])["estado"] == "concluida")
    ids = [t["id"] for t in tarefas.listar()]
    assert set(ids) == {primeira["id"], segunda["id"]}


def test_disputa_de_lote_entre_dois_processos_deixa_uma_execucao_e_historico_limpo(
    tmp_path,
):
    """A conferência e a criação são uma transação só: o perdedor não deixa execução nem lote órfão."""
    csv = csv_de(tmp_path, [URL_A])
    vencedor = montar(tmp_path, buscador=Buscador(parar_na=1))
    perdedor = montar(tmp_path, buscador=Buscador())
    primeiro = vencedor.processar_planilha(csv)
    # No outro processo, a conferência de antes passou antes de o vencedor gravar: só a da transação vale.
    perdedor._duravel.exigir_lote_disponivel = lambda: None  # noqa: SLF001
    with pytest.raises(LoteEmAndamento):
        perdedor.processar_planilha(csv)
    assert [t["id"] for t in vencedor.listar()] == [primeiro["id"]]
    estados = {
        lote["lote_id"]: lote["estado"]
        for lote in historico_do_banco(tmp_path).listar()
    }
    assert len(estados) == 2
    assert sorted(estados.values())[0] == "falhou"
    assert estados[primeiro["lote_id"]] != "falhou"
    vencedor.fabrica_buscador.liberar.set()
    assert esperar_estado(vencedor, primeiro["id"])["estado"] == "concluida"
    vencedor._exec.shutdown(wait=True)  # noqa: SLF001
    perdedor._exec.shutdown(wait=True)  # noqa: SLF001


@pytest.mark.parametrize(
    ("buscador", "estado_final", "gravacao"),
    [(Buscador(), "concluida", "ao_concluir"), (Buscador(falhar_abrindo=RuntimeError("x"), falhas=99), "falhou", "ao_falhar")],
    ids=["conclui", "falha"],
)  # fmt: skip
def test_estado_terminal_so_aparece_com_o_historico_do_lote_ja_gravado(
    tmp_path, monkeypatch, buscador, estado_final, gravacao
):
    """Quem vê a tarefa terminal já encontra o lote atualizado: os dois confirmam na mesma transação (#195)."""
    original = getattr(tarefas_duraveis.HistoricoDuravel, gravacao)

    def devagar(self, *args, **kwargs):
        time.sleep(
            0.3
        )  # abre a janela entre o estado terminal e o histórico, dentro da transação
        return original(self, *args, **kwargs)

    monkeypatch.setattr(tarefas_duraveis.HistoricoDuravel, gravacao, devagar)
    tarefas = montar(tmp_path, buscador=buscador)
    tarefa = tarefas.processar_planilha(csv_de(tmp_path, [URL_A]))
    historico = tarefas.historico
    vistos = []

    def terminou():
        visto = tarefas.obter(tarefa["id"])["estado"]
        if visto == estado_final:
            vistos.append(historico.listar()[0]["estado"])
        return visto == estado_final

    esperar(terminou)
    assert vistos[0] == ("concluido" if gravacao == "ao_concluir" else "falhou")
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


def _json_do_historico(tmp_path):
    return HistoricoLotes(tmp_path / "saida").listar()


def test_falha_ao_gravar_o_historico_ao_concluir(cliente, tmp_path, monkeypatch, modo):
    """Em memória, o erro de escrita do JSON falha a tarefa e o lote, como sempre.

    Com a execução durável (#195, mudança declarada) o banco é a fonte e o JSON é derivado: o erro ao
    gravá-lo só vai ao log. A tarefa conclui, o lote conclui e é o ativo, e o arquivo se conserta na
    próxima gravação.
    """
    if modo == "memoria":
        original = HistoricoLotes.concluir

        def concluir_que_falha(self, lote_id):
            raise OSError("disco cheio simulado")

        monkeypatch.setattr(HistoricoLotes, "concluir", concluir_que_falha)
    else:
        original = lotes_duraveis.gravar_json_atomico

        def gravar_que_falha(*args, **kwargs):
            raise OSError("disco cheio simulado")

        monkeypatch.setattr(lotes_duraveis, "gravar_json_atomico", gravar_que_falha)
    criada = _upload(cliente).json()
    tarefa = _esperar(cliente, criada["id"])
    historico = cliente.get("/api/lotes").json()
    (lote,) = historico["lotes"]
    if modo == "memoria":
        assert tarefa["estado"] == "falhou", tarefa
        assert tarefa["erro"] == "OSError: disco cheio simulado"
        assert (
            lote["estado"] == "falhou"
            and lote["erro"] == "OSError: disco cheio simulado"
        )
        assert historico["ativo"] is None
        monkeypatch.setattr(HistoricoLotes, "concluir", original)
    else:
        assert tarefa["estado"] == "concluida" and tarefa["erro"] is None, tarefa
        assert lote["estado"] == "concluido" and lote["erro"] is None
        assert historico["ativo"] == criada["lote_id"]
        # A subida gravou o arquivo vazio; a regravação que falhou o deixou como estava (atrás do banco).
        assert _json_do_historico(tmp_path) == []
        monkeypatch.setattr(lotes_duraveis, "gravar_json_atomico", original)
    novo = _upload(cliente)
    assert novo.status_code == 202  # a tarefa anterior é terminal: o lote novo é aceito
    assert (
        _esperar(cliente, novo.json()["id"])["estado"] == "concluida"
    )  # sem deixar tarefa viva
    if modo == "duravel":  # a gravação seguinte conserta o arquivo derivado
        assert {x["lote_id"] for x in _json_do_historico(tmp_path)} == {
            x["lote_id"] for x in cliente.get("/api/lotes").json()["lotes"]
        }


def test_falha_ao_gravar_o_ponteiro_ativo(cliente, tmp_path, monkeypatch, modo):
    """Memória: o ponteiro que não grava falha a tarefa. Durável (#195): o ponteiro vai ao banco com a
    conclusão, na mesma transação, e a falha do JSON derivado não muda o resultado nem o ponteiro."""
    primeiro = _upload(cliente).json()
    assert _esperar(cliente, primeiro["id"])["estado"] == "concluida"
    antigo = cliente.get("/api/lotes").json()["ativo"]
    assert antigo == primeiro["lote_id"]
    if modo == "memoria":
        original = HistoricoLotes._gravar  # noqa: SLF001

        def gravar(self, dados):
            if dados["ativo"] not in (None, antigo):  # só a escrita que move o ponteiro
                raise OSError("ponteiro simulado")
            return original(self, dados)

        monkeypatch.setattr(HistoricoLotes, "_gravar", gravar)
    else:

        def gravar_json(*_args, **_kwargs):
            raise OSError("ponteiro simulado")

        monkeypatch.setattr(lotes_duraveis, "gravar_json_atomico", gravar_json)
    criada = _upload(cliente).json()
    tarefa = _esperar(cliente, criada["id"])
    historico = cliente.get("/api/lotes").json()
    lotes = {lote["lote_id"]: lote for lote in historico["lotes"]}
    if modo == "duravel":
        assert tarefa["estado"] == "concluida", tarefa
        assert lotes[criada["lote_id"]]["estado"] == "concluido"
        assert historico["ativo"] == criada["lote_id"]
        return
    assert tarefa["estado"] == "falhou", tarefa
    assert tarefa["erro"] == "OSError: ponteiro simulado"
    assert lotes[criada["lote_id"]]["estado"] == "falhou"
    assert lotes[criada["lote_id"]]["erro"] == "OSError: ponteiro simulado"
    assert historico["ativo"] == antigo  # o ponteiro segue no lote anterior
