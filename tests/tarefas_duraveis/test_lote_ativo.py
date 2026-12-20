"""Rodadas 3 e 4 do QA: o lote ativo só passa a ser um lote cuja execução termina `concluida` no banco.

O histórico grava a conclusão e o ponteiro numa escrita só, logo antes da transição durável; se a
transição perde (um pedido de outro app) ou falha, a conclusão e o ponteiro são desfeitos. Enquanto a
transição não confirma, a rota de ativação recusa o lote: ela decide pelo banco, não pelo histórico.
"""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from apoio import (  # noqa: E402
    URL_A,
    Buscador,
    Relogio,
    csv_de,
    esperar_estado,
    execucao_do_banco,
    ligar,
    montar,
)
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.execucao.ciclo import Ciclo  # noqa: E402
from raio_x.lotes import HistoricoLotes  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas_duraveis import TarefasDuraveis  # noqa: E402


def _lote_concluido(tmp_path, tarefas):
    tarefa = tarefas.processar_planilha(csv_de(tmp_path, [URL_A]))
    assert esperar_estado(tarefas, tarefa["id"])["estado"] == "concluida"
    return tarefa["lote_id"]


def _ativo(tmp_path):
    ativo = HistoricoLotes(tmp_path / "saida").ativo()
    return None if ativo is None else ativo["lote_id"]


def _estados_dos_lotes(tmp_path):
    return {
        lote["lote_id"]: (lote["estado"], lote["erro"])
        for lote in HistoricoLotes(tmp_path / "saida").listar()
    }


_ATIVAR_FORA = """
import json, os, sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from raio_x.lotes import HistoricoLotes

historico = HistoricoLotes(Path(sys.argv[2]))
visto = historico.ativo()
historico.ativar(sys.argv[3])
print(json.dumps({"pid": os.getpid(), "visto": visto and visto["lote_id"]}))
"""


def _ativar_em_outro_processo(tmp_path, lote_id):
    """Ativa o lote por um interpretador à parte: outra leitura do arquivo, outra trava, sem memória comum."""
    import raio_x

    fonte = str(Path(raio_x.__file__).resolve().parent.parent)
    saida = str((tmp_path / "saida").resolve())
    resposta = subprocess.run(  # noqa: S603 — executável do próprio teste, argumentos fixos
        [sys.executable, "-I", "-c", _ATIVAR_FORA, fonte, saida, lote_id],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return json.loads(resposta.stdout)


def _cliente(tmp_path, tarefas):
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)
    return TestClient(app)


@pytest.mark.parametrize("anterior", [False, True], ids=["sem_ativo", "com_ativo"])
def test_cancelamento_de_outro_app_antes_da_transicao_nao_ativa_o_lote(
    tmp_path, monkeypatch, anterior
):
    relogio = Relogio()
    primeiro = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    segundo = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    antigo = _lote_concluido(tmp_path, primeiro) if anterior else None

    chegou, soltar = threading.Event(), threading.Event()
    original = HistoricoLotes.concluir

    def suspensa(self, lote_id):
        if self._saida != (tmp_path / "saida").resolve():  # noqa: SLF001 — só a saída deste teste
            return original(self, lote_id)
        chegou.set()
        assert soltar.wait(10), "o teste não liberou a conclusão"
        return original(self, lote_id)

    monkeypatch.setattr(HistoricoLotes, "concluir", suspensa)
    tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A]))
    assert chegou.wait(10)  # a conclusão está parada antes da transição no banco
    assert segundo.cancelar(tarefa["id"])["estado"] == "cancelando"
    soltar.set()

    fim = esperar_estado(primeiro, tarefa["id"], ("cancelada",))
    assert fim["estado_execucao"] == "cancelada"
    assert _estados_dos_lotes(tmp_path)[tarefa["lote_id"]] == (
        "falhou",
        "Tarefa cancelada",
    )
    assert _ativo(tmp_path) == antigo  # nunca o lote cancelado
    primeiro._exec.shutdown(wait=True)  # noqa: SLF001
    segundo._exec.shutdown(wait=True)  # noqa: SLF001


def test_falha_na_transicao_depois_do_historico_nao_ativa_o_lote(tmp_path, monkeypatch):
    tarefas = montar(tmp_path)
    antigo = _lote_concluido(tmp_path, tarefas)

    def transicao_que_falha(self, *_args, **_kwargs):
        raise RuntimeError("falha simulada na transição")

    monkeypatch.setattr(Ciclo, "concluir", transicao_que_falha)
    tarefa = tarefas.processar_planilha(csv_de(tmp_path, [URL_A]))
    fim = esperar_estado(tarefas, tarefa["id"])
    assert fim["estado"] == "falhou"
    assert fim["erro"] == "RuntimeError: falha simulada na transição"
    assert _estados_dos_lotes(tmp_path)[tarefa["lote_id"]] == (
        "falhou",
        "RuntimeError: falha simulada na transição",
    )
    assert _ativo(tmp_path) == antigo  # o ponteiro segue no lote anterior
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


@pytest.mark.parametrize("apps", [1, 2], ids=["uma_instancia", "duas_instancias"])
def test_rota_de_ativacao_recusa_o_lote_ate_a_transicao_duravel(
    tmp_path, monkeypatch, apps
):
    """O histórico já diz `concluido`, mas a execução ainda está `rodando`: a rota decide pelo banco."""
    relogio = Relogio()
    primeiro = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    segundo = (
        primeiro
        if apps == 1
        else montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    )
    chegou, soltar = threading.Event(), threading.Event()
    original = Ciclo.concluir

    def suspensa(self, *args, **kwargs):
        chegou.set()
        assert soltar.wait(10), "o teste não liberou a transição"
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Ciclo, "concluir", suspensa)
    with _cliente(tmp_path, segundo) as cliente:
        tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A]))
        lote = tarefa["lote_id"]
        assert chegou.wait(10)  # o histórico foi gravado; a transição ainda não
        assert execucao_do_banco(tmp_path, tarefa["id"])["estado"] == "rodando"
        recusa = cliente.post(f"/api/lotes/{lote}/ativar")
        assert recusa.status_code == 409, recusa.text
        assert recusa.json()["detail"] == f"O lote {lote} ainda não está concluído."

        soltar.set()
        assert esperar_estado(primeiro, tarefa["id"])["estado"] == "concluida"
        aceita = cliente.post(f"/api/lotes/{lote}/ativar")
        assert aceita.status_code == 200, aceita.text
        assert cliente.get("/api/lotes").json()["ativo"] == lote
    primeiro._exec.shutdown(wait=True)  # noqa: SLF001
    segundo._exec.shutdown(wait=True)  # noqa: SLF001


def test_transicao_que_perde_desfaz_o_lote_e_recusa_a_ativacao(tmp_path, monkeypatch):
    """Com a transição suspensa, outro app cancela: o lote volta a `rodando` e termina `falhou`."""
    relogio = Relogio()
    primeiro = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    segundo = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    antigo = _lote_concluido(tmp_path, primeiro)
    chegou, soltar = threading.Event(), threading.Event()
    original = Ciclo.concluir

    def suspensa(self, *args, **kwargs):
        chegou.set()
        assert soltar.wait(10), "o teste não liberou a transição"
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Ciclo, "concluir", suspensa)
    with _cliente(tmp_path, segundo) as cliente:
        tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A]))
        assert chegou.wait(10)
        assert segundo.cancelar(tarefa["id"])["estado"] == "cancelando"
        soltar.set()
        esperar_estado(primeiro, tarefa["id"], ("cancelada",))
        assert _estados_dos_lotes(tmp_path)[tarefa["lote_id"]] == (
            "falhou",
            "Tarefa cancelada",
        )
        assert _ativo(tmp_path) == antigo
        assert cliente.get("/api/lotes").json()["ativo"] == antigo
        assert cliente.post(f"/api/lotes/{tarefa['lote_id']}/ativar").status_code == 409
    primeiro._exec.shutdown(wait=True)  # noqa: SLF001
    segundo._exec.shutdown(wait=True)  # noqa: SLF001


def test_dupla_conclusao_de_duas_instancias_mantem_lote_concluido_e_ativo(
    tmp_path, monkeypatch
):
    """Rodada 5 (QA em a09529d): as duas instâncias terminam a mesma execução; a que perde não desfaz nada.

    O dono original para antes da transição, o adotante conclui a execução, e o dono volta e recebe
    `TransicaoInvalida`: a execução está `concluida`, então o lote segue `concluido` e ativo.
    """
    relogio = Relogio()
    primeiro = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    segundo = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    chegou, seguir = threading.Event(), threading.Event()
    original = Ciclo.concluir

    def concluir(ciclo, *args, **kwargs):
        if not chegou.is_set():  # só a primeira tentativa, a do dono original
            chegou.set()
            assert seguir.wait(10), "o teste não liberou o dono original"
        return original(ciclo, *args, **kwargs)

    monkeypatch.setattr(Ciclo, "concluir", concluir)
    try:
        tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A]))
        assert chegou.wait(10)
        assert execucao_do_banco(tmp_path, tarefa["id"])["estado"] == "rodando"
        assert tarefa["id"] in segundo.na_subida().retomadas
        segundo._exec.shutdown(wait=True)  # noqa: SLF001
        assert execucao_do_banco(tmp_path, tarefa["id"])["estado"] == "concluida"
    finally:
        seguir.set()
        primeiro._exec.shutdown(wait=True)  # noqa: SLF001
        segundo._exec.shutdown(wait=True)  # noqa: SLF001

    assert execucao_do_banco(tmp_path, tarefa["id"])["estado"] == "concluida"
    assert _estados_dos_lotes(tmp_path)[tarefa["lote_id"]][0] == "concluido"
    assert _ativo(tmp_path) == tarefa["lote_id"]


@pytest.mark.parametrize(
    ("parada", "ativacao", "ativo_final"),
    [
        ("antes_da_escrita", None, "novo"),
        ("antes_da_escrita", "rota", "antigo"),
        ("antes_da_transicao", None, "novo"),
        ("antes_da_transicao", "rota", "antigo"),
        ("antes_da_escrita", "outro_processo", "antigo"),
        ("antes_da_transicao", "outro_processo", "antigo"),
    ],
    ids=[
        "outra_conclui_antes_e_ninguem_mexe",
        "outra_conclui_antes_e_ha_ativacao_manual",
        "esta_escreve_antes_da_outra_concluir",
        "ativacao_manual_depois_da_escrita_desta",
        "ativacao_manual_de_outro_processo_antes_da_escrita_desta",
        "ativacao_manual_de_outro_processo_depois_da_escrita_desta",
    ],
)
def test_dupla_conclusao_nao_toma_o_ponteiro_de_volta_nem_apaga_a_ativacao_manual(
    tmp_path, monkeypatch, parada, ativacao, ativo_final
):
    """Rodada 6 (QA em 3f25db4): quem perde a conclusão não sobrescreve o ponteiro que ficou.

    A primeira instância para antes de gravar o histórico (`antes_da_escrita`) ou antes da
    transição no banco (`antes_da_transicao`); a segunda adota a execução e a conclui. Com ativação
    manual do lote de antes (depois da conclusão da segunda), a escolha manual fica; sem ela, o
    ponteiro fica no lote novo. A ativação vem da rota do segundo app ou de outro processo, que lê e
    grava o arquivo por conta própria. O lote termina `concluido` e a execução `concluida` sempre.
    """
    relogio = Relogio()
    primeiro = montar(tmp_path, ligar(tmp_path, relogio), Buscador())
    buscador_adotante = Buscador()
    segundo = montar(tmp_path, ligar(tmp_path, relogio), buscador_adotante)
    antigo = _lote_concluido(tmp_path, primeiro)
    chegou, seguir = threading.Event(), threading.Event()
    alvo, nome = (
        (TarefasDuraveis, "ao_concluir")
        if parada == "antes_da_escrita"
        else (Ciclo, "concluir")
    )
    original = getattr(alvo, nome)

    def parar(dono, *args, **kwargs):
        if not chegou.is_set():  # só a primeira tentativa, a do dono original
            chegou.set()
            assert seguir.wait(10), "o teste não liberou o dono original"
        return original(dono, *args, **kwargs)

    monkeypatch.setattr(alvo, nome, parar)
    cliente = _cliente(tmp_path, segundo)
    try:
        tarefa = primeiro.processar_planilha(csv_de(tmp_path, [URL_A]))
        novo = tarefa["lote_id"]
        assert chegou.wait(10)
        assert execucao_do_banco(tmp_path, tarefa["id"])["estado"] == "rodando"
        assert tarefa["id"] in segundo.na_subida().retomadas
        segundo._exec.shutdown(wait=True)  # noqa: SLF001
        assert execucao_do_banco(tmp_path, tarefa["id"])["estado"] == "concluida"
        assert not buscador_adotante.urls  # a adotante não repetiu a coleta
        assert _ativo(tmp_path) == novo
        if ativacao == "rota":
            assert cliente.post(f"/api/lotes/{antigo}/ativar").status_code == 200
        elif ativacao == "outro_processo":
            fora = _ativar_em_outro_processo(tmp_path, antigo)
            assert fora["pid"] != os.getpid()
            assert (
                fora["visto"] == novo
            )  # leu do disco o que a segunda instância gravou
        if ativacao:
            assert _ativo(tmp_path) == antigo
    finally:
        seguir.set()
        primeiro._exec.shutdown(wait=True)  # noqa: SLF001
        segundo._exec.shutdown(wait=True)  # noqa: SLF001
        cliente.close()

    assert execucao_do_banco(tmp_path, tarefa["id"])["estado"] == "concluida"
    estados = _estados_dos_lotes(tmp_path)
    assert estados[novo][0] == "concluido"
    assert estados[antigo][0] == "concluido"
    assert _ativo(tmp_path) == {"novo": novo, "antigo": antigo}[ativo_final]
