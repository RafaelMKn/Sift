"""Segurança e escopo das tarefas duráveis: nada de texto de falha no banco, Workspace próprio, sem agendamento."""

import sqlite3
import threading
from datetime import timedelta
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from apoio import (  # noqa: E402
    INICIO,
    URL_A,
    URL_B,
    Buscador,
    Relogio,
    abrir_em,
    csv_de,
    esperar,
    esperar_estado,
    eventos_do_banco,
    itens_do_banco,
    ligar,
    montar,
)
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.lotes import HistoricoLotes  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas import ExecucaoDuravel  # noqa: E402
from raio_x.web.tarefas_erros import TarefaNaoEncontrada  # noqa: E402

SEGREDO = "chave-sintetica-NAO-DEVE-PERSISTIR-7f3a"
RAIZ = Path(__file__).resolve().parents[2] / "src" / "raio_x"


def _tudo_do_banco(tmp_path) -> str:
    """Todo o conteúdo dos arquivos SQLite da saída, em texto, para procurar o que não deve estar lá."""
    texto = []
    for arquivo in sorted((tmp_path / "saida" / "banco").glob("*.sqlite3")):
        conexao = sqlite3.connect(f"file:{arquivo}?mode=ro", uri=True)
        try:
            texto.extend(conexao.iterdump())
        finally:
            conexao.close()
    assert texto, "nenhum arquivo SQLite encontrado"
    return "\n".join(texto)


def test_texto_da_falha_fica_na_memoria_e_o_banco_guarda_so_o_codigo(tmp_path):
    erro = RuntimeError(f"falha de rede com {SEGREDO}")
    buscador = Buscador(falhar_abrindo=erro, falhas=99)
    tarefas = montar(tmp_path, buscador=buscador)
    tarefa = tarefas.consultar_url(URL_A)
    fim = esperar_estado(tarefas, tarefa["id"])

    assert fim["estado"] == "falhou"
    assert (
        fim["erro"] == f"RuntimeError: falha de rede com {SEGREDO}"
    )  # como era, só na memória
    assert fim["motivo"] == "limite_de_tentativas"
    assert SEGREDO not in _tudo_do_banco(tmp_path)
    assert SEGREDO not in str(eventos_do_banco(tmp_path, tarefa["id"]))
    assert SEGREDO not in str(itens_do_banco(tmp_path, tarefa["id"]))
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001

    # Outro processo só tem o código do banco para mostrar.
    outro = montar(tmp_path, buscador=Buscador())
    visto = outro.obter(tarefa["id"])
    assert visto["estado"] == "falhou" and visto["erro"] == "limite_de_tentativas"
    assert SEGREDO not in str(outro.listar())
    outro._exec.shutdown(wait=True)  # noqa: SLF001


def test_uma_falha_passageira_ganha_nova_tentativa_e_a_tarefa_conclui(tmp_path):
    buscador = Buscador(falhar_abrindo=TimeoutError("lento"), falhas=1)
    tarefas = montar(tmp_path, buscador=buscador)
    tarefa = tarefas.consultar_url(URL_A)
    fim = esperar_estado(tarefas, tarefa["id"])
    assert fim["estado"] == "concluida", fim
    assert buscador.aberturas == 2 and buscador.urls == [URL_A]
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


def test_falha_do_lote_grava_no_historico_e_libera_novo_envio(tmp_path):
    buscador = Buscador(falhar_abrindo=RuntimeError("Falha simulada"), falhas=99)
    tarefas = montar(tmp_path, buscador=buscador)
    tarefa = tarefas.processar_planilha(csv_de(tmp_path, [URL_A]))
    fim = esperar_estado(tarefas, tarefa["id"])
    assert fim["estado"] == "falhou" and fim["erro"] == "RuntimeError: Falha simulada"
    (lote,) = HistoricoLotes(tmp_path / "saida").listar()
    assert lote["estado"] == "falhou" and lote["erro"] == "RuntimeError: Falha simulada"
    tarefas.exigir_lote_disponivel()  # não levanta: falha é estado terminal
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


def test_tarefa_de_outro_workspace_nao_aparece_nem_se_controla(tmp_path):
    do_outro = ExecucaoDuravel(
        "outro", abrir_em(tmp_path / "saida" / "banco"), Relogio()
    )
    alheia = montar(tmp_path, execucao=do_outro, buscador=Buscador(parar_na=1))
    criada = alheia.consultar_url(URL_B)
    esperar(lambda: alheia.obter(criada["id"])["estado"] == "rodando")

    propria = montar(tmp_path, buscador=Buscador())
    assert propria.listar() == []
    assert propria.obter(criada["id"]) is None
    for pedido in (propria.pausar, propria.cancelar, propria.retomar):
        with pytest.raises(TarefaNaoEncontrada):
            pedido(criada["id"])
    assert propria.na_subida().recuperadas == ()
    assert (
        alheia.obter(criada["id"])["estado"] == "rodando"
    )  # nada mudou para a dona dela
    propria._exec.shutdown(wait=True)  # noqa: SLF001
    alheia.fabrica_buscador.liberar.set()  # solta a coleta da dona para o teste terminar
    assert esperar_estado(alheia, criada["id"])["estado"] == "concluida"
    alheia._exec.shutdown(wait=True)  # noqa: SLF001


def test_pulso_do_lease_renova_o_item_enquanto_ele_roda_e_some_depois(tmp_path):
    relogio = Relogio()
    buscador = Buscador(parar_na=1)
    tarefas = montar(
        tmp_path, ligar(tmp_path, relogio, lease_s=60.0, pulso_s=0.01), buscador
    )
    tarefa = tarefas.consultar_url(URL_A)
    assert buscador.chegou.wait(10)

    def lease_da_coleta():
        (item,) = [
            i for i in itens_do_banco(tmp_path, tarefa["id"]) if i["acao"] == "coletar"
        ]
        return item["lease_expira_em"]

    inicial = lease_da_coleta()
    relogio.avancar(30)
    novo = (INICIO + timedelta(seconds=30 + 60)).isoformat()
    esperar(lambda: lease_da_coleta() != inicial)
    assert lease_da_coleta().startswith(novo[:19])  # renovado a partir do relógio novo
    assert [t.name for t in threading.enumerate()].count("raio-x-lease") == 1

    buscador.liberar.set()
    assert esperar_estado(tarefas, tarefa["id"])["estado"] == "concluida"
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001
    assert "raio-x-lease" not in [t.name for t in threading.enumerate()]


def test_sem_agendamento_recorrente_no_codigo():
    """Critério (d): nenhum temporizador, agendador ou laço de verificação periódica nas tarefas."""
    proibidos = (
        "threading.Timer", "sched.", "apscheduler", "schedule.", "crontab", "celery",
        "asyncio.create_task", "loop.call_later", "call_repeatedly", "BackgroundScheduler",
    )  # fmt: skip
    for arquivo in (
        "web/tarefas.py",
        "web/tarefas_duraveis.py",
        "web/tarefas_erros.py",
        "web/processamento.py",
        "web/app.py",
    ):
        fonte = (RAIZ / arquivo).read_text(encoding="utf-8")
        achados = [p for p in proibidos if p in fonte]
        assert achados == [], (arquivo, achados)
    fonte = (RAIZ / "web" / "tarefas_duraveis.py").read_text(encoding="utf-8")
    assert fonte.count("recuperar_apos_reinicio(") == 1  # uma chamada, em `_recuperar`
    assert "def na_subida" in fonte


def test_sem_tarefa_nada_roda_sozinho_depois_da_subida(tmp_path):
    relogio = Relogio()
    buscador = Buscador()
    tarefas = montar(tmp_path, ligar(tmp_path, relogio), buscador)
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)
    with TestClient(app) as cliente:
        assert cliente.get("/api/tarefas").json() == []
        relogio.avancar(3600)
        assert cliente.get("/api/tarefas").json() == []
        assert buscador.aberturas == 0
    assert "raio-x-lease" not in [t.name for t in threading.enumerate()]
