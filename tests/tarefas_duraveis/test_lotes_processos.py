"""Os casos do laudo da rodada 3 do QA do #192, com PROCESSOS separados sobre o mesmo banco (#195).

O dono da tarefa roda num processo `spawn` (`processos_lotes.py`) e o teste sincroniza por
`multiprocessing.Event`, sem `sleep`. Os casos valem com uma instância (o dono age sozinho) e com duas
(outro processo age sobre a tarefa parada). A última prova é a janela de ler e gravar o
`historico.json`: na `main` o outro processo perdia a ativação manual quando o dono gravava o arquivo
com o que tinha lido antes.
"""

import multiprocessing
from contextlib import closing
import queue
import threading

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
from processos_lotes import agir, dono, visao_dos_lotes  # noqa: E402

from raio_x.db.sqlite_execucao import ExecucaoSqlite  # noqa: E402
from raio_x.lotes import HistoricoLotes  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402

PRAZO = 60
CONTEXTO = multiprocessing.get_context("spawn")
ATORES = pytest.mark.parametrize(
    "ator", ["dono", "outro"], ids=["uma_instancia", "duas_instancias"]
)


class Filho:
    """O processo do dono da tarefa e a fila por onde ele conta o que viu."""

    def __init__(self, tmp_path, parada, acao="", ator="outro", antigo=None):
        self.chegou, self.seguir = CONTEXTO.Event(), CONTEXTO.Event()
        self.saida = CONTEXTO.Queue()
        self.recebidas: dict[str, tuple] = {}
        self.processo = CONTEXTO.Process(
            target=dono,
            args=(
                str(tmp_path),
                str(csv_de(tmp_path, [URL_A])),
                parada,
                acao,
                ator,
                antigo,
                self.chegou,
                self.seguir,
                self.saida,
            ),
        )

    def __enter__(self):
        self.processo.start()
        return self

    def __exit__(self, *_erro):
        self.seguir.set()  # nunca deixa o filho preso se o teste falhou antes de liberá-lo
        self.processo.join(PRAZO)
        if self.processo.is_alive():  # pragma: no cover — só se o filho travar
            self.processo.kill()
        return False

    def mensagem(self, tipo):
        while tipo not in self.recebidas:
            try:
                msg = self.saida.get(timeout=PRAZO)
            except queue.Empty as erro:
                raise AssertionError(f"o filho não mandou {tipo!r}") from erro
            assert msg[0] != "erro", msg[1]
            self.recebidas[msg[0]] = msg[1:]
        return self.recebidas[tipo]

    def esperar_parada(self):
        assert self.chegou.wait(PRAZO), "o filho não chegou ao ponto de parada"

    def terminar(self):
        self.seguir.set()
        fim = self.mensagem("fim")
        self.processo.join(PRAZO)
        assert self.processo.exitcode == 0
        return fim


def _lote_antigo_concluido(tmp_path):
    """Um lote já concluído e ativo, feito neste processo antes de o filho começar."""
    tarefas = montar(tmp_path, ligar(tmp_path, Relogio()), Buscador())
    tarefa = tarefas.processar_planilha(csv_de(tmp_path, [URL_A]))
    assert esperar_estado(tarefas, tarefa["id"])["estado"] == "concluida"
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001
    return tarefa["lote_id"]


def _outra_instancia(tmp_path):
    tarefas = montar(tmp_path, ligar(tmp_path, Relogio()), Buscador())
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)
    return tarefas, TestClient(app)


def _acao(filho, ator, acao, tarefas, cliente, antigo):
    """O resultado da ação: do outro processo (aqui) ou do dono (que a fez parado)."""
    run_id, lote_id = filho.mensagem("tarefa")
    if ator == "dono":
        return filho.mensagem("acao")[0], run_id, lote_id
    return agir(acao, tarefas, cliente, run_id, lote_id, antigo), run_id, lote_id


@ATORES
@pytest.mark.parametrize("anterior", [False, True], ids=["sem_ativo", "com_ativo"])
@pytest.mark.parametrize(
    ("acao", "pedido", "estado_final", "lote_final"),
    [
        ("cancelar", "cancelando", "cancelada", ("falhou", "Tarefa cancelada")),
        ("pausar", "pausando", "pausada", ("rodando", None)),
    ],
)
def test_pausa_ou_cancelamento_antes_da_conclusao_nao_fecha_com_item_de_outro_dono(
    tmp_path, ator, anterior, acao, pedido, estado_final, lote_final
):
    """Caso 1: o pedido chega com o dono parado antes de concluir; o lote não vira o ativo."""
    antigo = _lote_antigo_concluido(tmp_path) if anterior else None
    tarefas, cliente = _outra_instancia(tmp_path)
    with (
        closing(cliente),
        Filho(tmp_path, "antes_de_concluir", acao, ator, antigo) as filho,
    ):
        filho.esperar_parada()
        resultado, run_id, lote_id = _acao(filho, ator, acao, tarefas, cliente, antigo)
        assert resultado == pedido
        assert execucao_do_banco(tmp_path, run_id)["estado"] in ("rodando", pedido)
        assert (
            visao_dos_lotes(cliente)["ativo"] == antigo
        )  # o lote ainda não concluído não é o ativo
        estado, visao = filho.terminar()
        assert estado == estado_final
        assert visao == visao_dos_lotes(cliente)
        assert tuple(visao["lotes"][lote_id]) == lote_final
        assert visao["ativo"] == antigo  # nunca o lote cancelado ou pausado
    assert execucao_do_banco(tmp_path, run_id)["estado"] == estado_final
    assert HistoricoLotes(
        tmp_path / "saida"
    ).listar()  # o arquivo derivado segue legível
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


@ATORES
def test_rota_de_ativacao_nao_aceita_lote_provisorio_e_o_banco_decide(tmp_path, ator):
    """Caso 2: com a execução ainda `rodando` no banco, a ativação manual do lote novo é recusada."""
    antigo = _lote_antigo_concluido(tmp_path)
    tarefas, cliente = _outra_instancia(tmp_path)
    with (
        closing(cliente),
        Filho(
            tmp_path, "antes_de_concluir", "ativar_o_lote_novo", ator, antigo
        ) as filho,
    ):
        filho.esperar_parada()
        status, run_id, lote_id = _acao(
            filho, ator, "ativar_o_lote_novo", tarefas, cliente, antigo
        )
        assert status == 409
        assert execucao_do_banco(tmp_path, run_id)["estado"] == "rodando"
        assert visao_dos_lotes(cliente)["ativo"] == antigo
        estado, visao = filho.terminar()
        assert estado == "concluida"
        assert visao["ativo"] == lote_id  # a conclusão ativa o lote, junto da transição
        assert cliente.post(f"/api/lotes/{antigo}/ativar").status_code == 200
        assert visao_dos_lotes(cliente)["ativo"] == antigo
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


def test_erro_ao_regravar_o_arquivo_derivado_nao_muda_o_resultado_da_tarefa(tmp_path):
    """Caso 3 (mudança declarada): o JSON é derivado; falhar ao gravá-lo não falha a tarefa nem o lote."""
    antigo = _lote_antigo_concluido(tmp_path)
    tarefas, cliente = _outra_instancia(tmp_path)
    with (
        closing(cliente),
        Filho(tmp_path, "arquivo_que_falha", "", "outro", antigo) as filho,
    ):
        run_id, lote_id = filho.mensagem("tarefa")
        estado, visao_do_dono = filho.terminar()
        assert estado == "concluida"
        visao = visao_dos_lotes(cliente)  # o outro processo lê o mesmo banco
        assert visao == visao_do_dono
        assert visao["ativo"] == lote_id
        assert tuple(visao["lotes"][lote_id]) == ("concluido", None)
        assert tuple(visao["lotes"][antigo]) == ("concluido", None)
        assert execucao_do_banco(tmp_path, run_id)["estado"] == "concluida"
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


@pytest.mark.parametrize(
    ("acao", "ativo_final"),
    [("adotar", "novo"), ("adotar_e_ativar_o_antigo", "antigo")],
    ids=["outra_conclui_antes", "outra_conclui_antes_e_ha_ativacao_manual"],
)
def test_dupla_conclusao_entre_processos_nao_toma_o_ponteiro_de_volta(
    tmp_path, acao, ativo_final
):
    """Casos 2 e 5 da dupla conclusão: dois processos terminam a mesma execução; o que perde não grava.

    O dono (outro processo) para antes da transação; a adotante conclui a execução e, no caso 5, o
    usuário ativa o lote antigo; o dono volta, perde a transição e não mexe no lote nem no ponteiro.
    """
    antigo = _lote_antigo_concluido(tmp_path)
    tarefas, cliente = _outra_instancia(tmp_path)
    with (
        closing(cliente),
        Filho(tmp_path, "antes_de_concluir", acao, "outro", antigo) as filho,
    ):
        filho.esperar_parada()
        resultado, run_id, lote_id = _acao(
            filho, "outro", acao, tarefas, cliente, antigo
        )
        assert (resultado if acao == "adotar" else resultado[0]) is True
        if acao != "adotar":
            assert resultado[1] == 200
        assert execucao_do_banco(tmp_path, run_id)["estado"] == "concluida"
        estado, visao = filho.terminar()
        assert estado == "concluida"
        assert visao == visao_dos_lotes(cliente)
        assert visao["ativo"] == {"novo": lote_id, "antigo": antigo}[ativo_final]
        assert tuple(visao["lotes"][lote_id]) == ("concluido", None)
        assert tuple(visao["lotes"][antigo]) == ("concluido", None)
    assert (
        HistoricoLotes(tmp_path / "saida").ativo()["lote_id"]
        == ({"novo": lote_id, "antigo": antigo}[ativo_final])
    )
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001


def test_gravacao_atrasada_do_arquivo_nao_apaga_a_ativacao_manual_do_outro_processo(
    tmp_path, monkeypatch
):
    """A janela de ler e gravar o `historico.json`: o dono grava com o que tinha antes de a ativação chegar.

    O dono para antes de gravar o arquivo com o lote novo como ativo. Outro processo ativa o lote
    antigo nesse meio tempo. Quando o dono grava, o arquivo e a rota têm de mostrar a ativação
    manual, que é a última escrita do banco (na `main`, a gravação velha a apagava).
    """
    antigo = _lote_antigo_concluido(tmp_path)
    tarefas, cliente = _outra_instancia(tmp_path)
    pronto = threading.Event()
    original = ExecucaoSqlite.ao_confirmar

    def avisar(self, acao):
        def depois():
            pronto.set()  # a ativação confirmou: a regravação do arquivo vem a seguir
            acao()

        original(self, depois)

    monkeypatch.setattr(ExecucaoSqlite, "ao_confirmar", avisar)
    resposta: list = []

    def ativar():
        try:
            resposta.append(cliente.post(f"/api/lotes/{antigo}/ativar"))
        finally:
            pronto.set()  # sem o aviso acima (a `main` grava o arquivo na hora), o fim da rota basta

    with (
        closing(cliente),
        Filho(tmp_path, "gravacao_do_arquivo", "", "outro", antigo) as filho,
    ):
        filho.esperar_parada()
        run_id, lote_id = filho.mensagem("tarefa")
        ativando = threading.Thread(target=ativar)
        ativando.start()
        assert pronto.wait(PRAZO)
        filho.seguir.set()  # o dono grava o arquivo com o lote novo, que já está velho
        ativando.join(PRAZO)
        assert not ativando.is_alive()
        assert resposta[0].status_code == 200, resposta[0].text
        estado, visao_do_dono = filho.terminar()
        assert estado == "concluida"
        assert visao_do_dono["ativo"] == antigo
        assert visao_dos_lotes(cliente)["ativo"] == antigo
    assert HistoricoLotes(tmp_path / "saida").ativo()["lote_id"] == antigo
    assert execucao_do_banco(tmp_path, run_id)["estado"] == "concluida"
    assert lote_id in {
        x["lote_id"] for x in HistoricoLotes(tmp_path / "saida").listar()
    }
    tarefas._exec.shutdown(wait=True)  # noqa: SLF001
