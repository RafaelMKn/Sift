"""Concorrência da fila (#146): conexões reais ao mesmo arquivo, cada uma na sua thread.

Sem `sleep`: o relógio é injetado e fixo, e a largada vem de `Barrier`. Um teste mata de verdade um
processo consumidor no meio do trabalho.
"""

import json
import sqlite3
import subprocess
import sys
import threading
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest
from execucao_sintetica import AGORA, WS_A

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.erros import LeaseInvalido
from raio_x.execucao.fila import Fila

INICIO = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)
RUN = "run-1"


@pytest.fixture
def pasta(tmp_path):
    return tmp_path / "dados"


def _preparar(pasta, itens):
    arm = ArmazenamentoSqlite.abrir(pasta)
    try:
        arm.execucao.inserir_execucao(WS_A, RUN, "avulsa", None, AGORA)
        arm.execucao.transicionar_execucao(
            WS_A, RUN, estado_anterior="na_fila", estado_novo="rodando", em=AGORA
        )
        fila = Fila(arm.execucao, WS_A, relogio=lambda: INICIO)
        for n in range(itens):
            fila.enfileirar(RUN, "coletar", f"dominio:{n}.example", "home")
    finally:
        arm.fechar()


def _consumir_em_threads(pasta, consumidores, agora, trabalho):
    """Cada thread tem a sua conexão e consome até a fila esvaziar. Devolve as falhas das threads."""
    largada = threading.Barrier(consumidores)
    falhas: list[BaseException] = []

    def correr(nome: str) -> None:
        arm = ArmazenamentoSqlite.abrir(pasta)  # a conexão do SQLite não cruza threads
        try:
            fila = Fila(arm.execucao, WS_A, relogio=lambda: agora)
            largada.wait(timeout=10)
            while (item := fila.tomar(nome, duracao_lease_s=300)) is not None:
                trabalho(fila, item, nome)
        except BaseException as erro:  # noqa: BLE001 — a thread repassa a falha ao teste.
            falhas.append(erro)
        finally:
            arm.fechar()

    fios = [
        threading.Thread(target=correr, args=(f"w{n}",)) for n in range(consumidores)
    ]
    for fio in fios:
        fio.start()
    for fio in fios:
        fio.join(timeout=60)
    assert not any(fio.is_alive() for fio in fios)
    return falhas


def _linhas(pasta):
    arm = ArmazenamentoSqlite.abrir(pasta)
    try:
        return arm.execucao.listar_work_items(WS_A, RUN)
    finally:
        arm.fechar()


def test_varios_consumidores_na_mesma_fila_nunca_processam_o_mesmo_item(pasta):
    """Critério 1: contagem de execuções por item, com 4 conexões disputando 24 itens."""
    _preparar(pasta, 24)
    execucoes: Counter[str] = Counter()
    donos: dict[str, str] = {}
    trava = threading.Lock()

    def trabalho(fila, item, nome):
        with trava:
            execucoes[item.work_item_id] += 1
            donos[item.work_item_id] = nome
        fila.concluir(item, resultado={"por": nome})

    assert _consumir_em_threads(pasta, 4, INICIO, trabalho) == []
    linhas = _linhas(pasta)
    assert len(linhas) == 24
    assert set(execucoes) == {linha["work_item_id"] for linha in linhas}
    assert set(execucoes.values()) == {1}  # cada item foi executado exatamente uma vez
    assert {linha["estado"] for linha in linhas} == {"concluido"}
    assert {linha["tentativas"] for linha in linhas} == {1}
    assert all(
        linha["resultado_parcial"] == {"por": donos[linha["work_item_id"]]}
        for linha in linhas
    )


def test_leases_vencidos_disputados_por_varios_consumidores_tem_um_so_dono_por_item(
    pasta,
):
    """Um item vencido é retomado por um consumidor só, mesmo com todos tomando ao mesmo tempo."""
    _preparar(pasta, 12)
    morto = ArmazenamentoSqlite.abrir(pasta)
    try:
        fila_morta = Fila(morto.execucao, WS_A, relogio=lambda: INICIO)
        primeiros = [fila_morta.tomar("morto", duracao_lease_s=10) for _ in range(12)]
        assert all(item is not None for item in primeiros)
    finally:
        morto.fechar()
    depois = INICIO + timedelta(seconds=10)  # todos os leases venceram
    execucoes: Counter[str] = Counter()
    trava = threading.Lock()

    def trabalho(fila, item, nome):
        with trava:
            execucoes[item.work_item_id] += 1
        assert item.tentativas == 2 and item.dono == nome
        fila.concluir(item, resultado=None)

    assert _consumir_em_threads(pasta, 4, depois, trabalho) == []
    linhas = _linhas(pasta)
    assert set(execucoes.values()) == {1} and len(execucoes) == 12
    assert {(linha["estado"], linha["tentativas"]) for linha in linhas} == {
        ("concluido", 2)
    }


def test_conexao_que_perde_a_corrida_pelo_item_nao_o_altera(pasta):
    """Dois consumidores pedem ao mesmo tempo o único item pronto: um recebe, o outro recebe `None`."""
    _preparar(pasta, 1)
    recebidos: list[tuple[str, object]] = []
    trava = threading.Lock()

    def trabalho(fila, item, nome):
        with trava:
            recebidos.append((nome, item.work_item_id))

    assert _consumir_em_threads(pasta, 2, INICIO, trabalho) == []
    assert len(recebidos) == 1
    (linha,) = _linhas(pasta)
    assert (linha["estado"], linha["dono"], linha["tentativas"]) == (
        "em_execucao",
        recebidos[0][0],
        1,
    )


_CONSUMIDOR_QUE_MORRE = """
import os, sys
from datetime import UTC, datetime
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.execucao.fila import Fila

arm = ArmazenamentoSqlite.abrir(sys.argv[1])
fila = Fila(arm.execucao, "ws-a", relogio=lambda: datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC))
item = fila.tomar("processo-morto", duracao_lease_s=30)
fila.gravar_checkpoint(item, checkpoint={"feitos": 2}, resultado_parcial={"achados": ["a", "b"]})
os._exit(9)  # morre no meio do trabalho: sem concluir, sem fechar, sem soltar o lease
"""


def test_processo_consumidor_morto_no_meio_tem_o_item_retomado_do_checkpoint(pasta):
    """Critério 2, com um processo de verdade: o lease vence e o item volta com o checkpoint."""
    _preparar(pasta, 1)
    processo = subprocess.run(  # noqa: S603 — interpretador do próprio teste, código fixo.
        [sys.executable, "-c", _CONSUMIDOR_QUE_MORRE, str(pasta)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert processo.returncode == 9, processo.stderr
    arm = ArmazenamentoSqlite.abrir(pasta)
    try:
        relogio = [INICIO + timedelta(seconds=29)]
        fila = Fila(arm.execucao, WS_A, relogio=lambda: relogio[0])
        assert fila.tomar("w2", duracao_lease_s=30) is None  # o lease ainda vale
        relogio[0] = INICIO + timedelta(seconds=30)
        retomado = fila.tomar("w2", duracao_lease_s=30)
        assert retomado is not None
        assert (retomado.dono, retomado.tentativas) == ("w2", 2)
        assert retomado.checkpoint == {"feitos": 2}  # retoma do que o outro registrou
        assert retomado.resultado_parcial == {"achados": ["a", "b"]}
        pronto = fila.concluir(retomado, resultado={"achados": ["a", "b", "c"]})
        assert pronto.estado == "concluido"
        assert len(arm.execucao.listar_work_items(WS_A, RUN)) == 1
    finally:
        arm.fechar()


def test_espera_pela_trava_que_cruza_a_validade_do_lease_recusa_a_escrita(pasta):
    """Achado 1 (L-011), com duas conexões reais: outra transação segura a trava de escrita e só
    deixa o relógio passar do prazo antes de soltá-la; quem esperava já não é o dono."""
    _preparar(pasta, 1)
    agora = [INICIO]
    trava_tomada = threading.Event()
    leu_o_relogio = threading.Event()
    falhas: list[BaseException] = []

    def relogio() -> datetime:
        leu_o_relogio.set()
        return agora[0]

    arm = ArmazenamentoSqlite.abrir(pasta)
    try:
        tomado = Fila(arm.execucao, WS_A, relogio=lambda: INICIO).tomar(
            "w1", duracao_lease_s=30
        )
        caminho = arm.tx.execute("PRAGMA database_list").fetchone()[2]

        def segurar_a_trava() -> None:
            outra = sqlite3.connect(caminho, isolation_level=None, timeout=5)
            try:
                outra.execute("BEGIN IMMEDIATE")
                trava_tomada.set()
                # Quem lê o relógio antes de ter a trava o fixa em INICIO e avisa aqui; quem o lê
                # depois só avisa quando esta transação já terminou.
                leu_o_relogio.wait(timeout=0.3)
                agora[0] = INICIO + timedelta(
                    seconds=31
                )  # o lease venceu com a trava presa
                outra.execute("ROLLBACK")
            except BaseException as erro:  # noqa: BLE001 — repassada ao teste.
                falhas.append(erro)
                trava_tomada.set()
            finally:
                outra.close()

        fio = threading.Thread(target=segurar_a_trava)
        fio.start()
        assert trava_tomada.wait(timeout=10)
        atrasada = Fila(arm.execucao, WS_A, relogio=relogio)
        with pytest.raises(LeaseInvalido):
            atrasada.renovar(
                tomado, duracao_lease_s=30
            )  # espera a trava, que só sai após 31 s
        fio.join(timeout=30)
        assert not fio.is_alive() and falhas == []
        (linha,) = arm.execucao.listar_work_items(WS_A, RUN)
        assert (
            linha["lease_expira_em"] == "2026-12-01T12:00:30.000000+00:00"
        )  # intocado
    finally:
        arm.fechar()


_CONSUMIDOR_DE_UM_PROCESSO = """
import json, sys, time
from pathlib import Path
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.execucao.fila import Fila

pasta, nome, sinais = sys.argv[1], sys.argv[2], Path(sys.argv[3])
arm = ArmazenamentoSqlite.abrir(pasta)
fila = Fila(arm.execucao, "ws-a")  # relógio real: este processo não combina nada com o outro
item = fila.tomar(nome, duracao_lease_s=300)
(sinais / nome).write_text("segurando")  # só segue quando os dois seguram um item ao mesmo tempo
limite = time.monotonic() + 30
while len(list(sinais.iterdir())) < 2:
    if time.monotonic() > limite:
        sys.exit(3)
    time.sleep(0.01)
feitos = []
while item is not None:
    feitos.append(item.work_item_id)
    fila.concluir(item, resultado={"por": nome})
    item = fila.tomar(nome, duracao_lease_s=300)
arm.fechar()
print(json.dumps(feitos))
"""


def test_dois_processos_consumindo_a_mesma_fila_executam_cada_item_uma_vez(
    pasta, tmp_path
):
    """Critério 1 com processos de verdade: cada um com a sua conexão, os dois participam."""
    _preparar(pasta, 24)
    sinais = tmp_path / "sinais"
    sinais.mkdir()
    comando = [sys.executable, "-c", _CONSUMIDOR_DE_UM_PROCESSO, str(pasta)]
    processos = {
        nome: subprocess.Popen(  # noqa: S603 — interpretador do próprio teste, código fixo.
            [*comando, nome, str(sinais)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for nome in ("proc-a", "proc-b")
    }
    feitos: dict[str, list[str]] = {}
    for nome, processo in processos.items():
        saida, erro = processo.communicate(timeout=60)
        assert processo.returncode == 0, erro
        feitos[nome] = json.loads(saida)
    assert all(feitos.values())  # os dois processos executaram itens
    execucoes = Counter(item for ids in feitos.values() for item in ids)
    linhas = _linhas(pasta)
    assert len(linhas) == 24
    assert set(execucoes) == {linha["work_item_id"] for linha in linhas}
    assert set(execucoes.values()) == {1}  # cada item foi executado exatamente uma vez
    assert {(linha["estado"], linha["tentativas"]) for linha in linhas} == {
        ("concluido", 1)
    }
    por_quem = {item: nome for nome, ids in feitos.items() for item in ids}
    assert all(
        linha["resultado_parcial"] == {"por": por_quem[linha["work_item_id"]]}
        for linha in linhas
    )
