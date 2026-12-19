"""Concorrência das execuções (#145): duas conexões reais ao mesmo arquivo (L-041, L-052).

Sem relógio: a ordem vem de travas e de barreiras, não de `sleep`.
"""

import shutil
import threading
from pathlib import Path

import pytest
from execucao_sintetica import AGORA, DEPOIS, WS_A

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.erros import EstadoAnteriorDivergente


@pytest.fixture
def duas(tmp_path):
    """Dois armazenamentos, cada um com a sua conexão, sobre o mesmo arquivo."""
    pasta = tmp_path / "dados"
    primeira = ArmazenamentoSqlite.abrir(pasta)
    segunda = ArmazenamentoSqlite.abrir(pasta)
    assert primeira.tx is not segunda.tx
    assert primeira.caminho_transacional == segunda.caminho_transacional
    yield primeira, segunda
    primeira.fechar()
    segunda.fechar()


def _fotografia(arm, run_id):
    """A execução e a contagem de eventos, para provar que nada mudou."""
    return (
        arm.execucao.obter_execucao(WS_A, run_id),
        arm.tx.execute("SELECT count(*) FROM run_event").fetchone()[0],
    )


def test_transicao_concorrente_com_estado_anterior_divergente_e_recusada_sem_gravar(
    duas,
):
    a, b = duas
    a.execucao.inserir_execucao(WS_A, "run-1", "avulsa", None, AGORA)
    # As duas leram `na_fila` e decidem a partir dele.
    assert a.execucao.obter_execucao(WS_A, "run-1")["estado"] == "na_fila"
    assert b.execucao.obter_execucao(WS_A, "run-1")["estado"] == "na_fila"
    # A primeira confirma; o commit pode estar só no WAL.
    a.execucao.transicionar_execucao(
        WS_A, "run-1", estado_anterior="na_fila", estado_novo="rodando", em=DEPOIS
    )
    antes = _fotografia(b, "run-1")
    assert antes[0]["estado"] == "rodando"
    arquivo = Path(b.caminho_transacional)
    wal_antes = (arquivo.read_bytes(), Path(f"{arquivo}-wal").read_bytes())
    # A segunda ainda acredita em `na_fila` e quer cancelar: recusada, e nada é gravado.
    with pytest.raises(EstadoAnteriorDivergente, match="já não é o esperado"):
        b.execucao.transicionar_execucao(
            WS_A, "run-1", estado_anterior="na_fila", estado_novo="cancelada", em=DEPOIS
        )
    with pytest.raises(
        EstadoAnteriorDivergente
    ):  # mesmo destino que o do vencedor, com o anterior velho
        b.execucao.transicionar_execucao(
            WS_A, "run-1", estado_anterior="na_fila", estado_novo="rodando", em=DEPOIS
        )
    assert _fotografia(b, "run-1") == antes
    assert _fotografia(a, "run-1") == antes
    assert (arquivo.read_bytes(), Path(f"{arquivo}-wal").read_bytes()) == wal_antes
    assert not a.tx.in_transaction and not b.tx.in_transaction


def test_a_recusa_vale_com_a_transicao_ainda_so_no_wal(duas, tmp_path):
    """L-052: o estado conferido é o da versão atual, que inclui os commits que ainda estão no WAL."""
    a, b = duas
    a.execucao.inserir_execucao(WS_A, "run-1", "avulsa", None, AGORA)
    a.execucao.transicionar_execucao(
        WS_A, "run-1", estado_anterior="na_fila", estado_novo="rodando", em=DEPOIS
    )
    wal = Path(f"{a.caminho_transacional}-wal")
    assert (
        wal.exists() and wal.stat().st_size > 0
    )  # o commit está no WAL (nenhum checkpoint ainda)
    with pytest.raises(EstadoAnteriorDivergente):
        b.execucao.transicionar_execucao(
            WS_A, "run-1", estado_anterior="na_fila", estado_novo="pausada", em=DEPOIS
        )
    assert b.execucao.obter_execucao(WS_A, "run-1")["estado"] == "rodando"
    # Uma cópia do arquivo sem o WAL é desatualizada e não vale como prova de nada: a leitura do
    # banco aberto, sim. Conferimos que a cópia sem WAL de fato não tem a transição.
    sem_wal = tmp_path / "copia"
    sem_wal.mkdir()
    shutil.copyfile(a.caminho_transacional, sem_wal / "sift.sqlite3")
    copia = ArmazenamentoSqlite.abrir(sem_wal)
    try:
        assert copia.execucao.obter_execucao(WS_A, "run-1") is None
    finally:
        copia.fechar()


def _disputar(pasta, run_id):
    """Duas conexões, cada uma na sua thread, pedem ao mesmo tempo transições diferentes de `na_fila`."""
    largada = threading.Barrier(2)
    resultados: dict[str, object] = {}

    def correr(nome: str, novo: str) -> None:
        arm = ArmazenamentoSqlite.abrir(pasta)  # a conexão do SQLite não cruza threads
        try:
            largada.wait(timeout=10)
            try:
                resultados[nome] = arm.execucao.transicionar_execucao(
                    WS_A, run_id, estado_anterior="na_fila", estado_novo=novo, em=DEPOIS
                )["estado"]
            except EstadoAnteriorDivergente as erro:
                resultados[nome] = erro
        finally:
            arm.fechar()

    fios = [
        threading.Thread(target=correr, args=("um", "rodando")),
        threading.Thread(target=correr, args=("dois", "cancelada")),
    ]
    for fio in fios:
        fio.start()
    for fio in fios:
        fio.join(timeout=30)
    assert not any(fio.is_alive() for fio in fios)
    return resultados


def test_corrida_de_duas_conexoes_pela_mesma_transicao_tem_um_so_vencedor(tmp_path):
    pasta = tmp_path / "dados"
    preparo = ArmazenamentoSqlite.abrir(pasta)
    rodadas = [f"run-{n}" for n in range(6)]
    for run_id in rodadas:
        preparo.execucao.inserir_execucao(WS_A, run_id, "avulsa", None, AGORA)
    preparo.fechar()
    for run_id in rodadas:
        resultados = _disputar(pasta, run_id)
        vencedores = {k: v for k, v in resultados.items() if isinstance(v, str)}
        perdedores = [
            v for v in resultados.values() if isinstance(v, EstadoAnteriorDivergente)
        ]
        assert len(vencedores) == 1 and len(perdedores) == 1, resultados
        leitura = ArmazenamentoSqlite.abrir(pasta)
        try:
            assert leitura.execucao.obter_execucao(WS_A, run_id)["estado"] == next(
                iter(vencedores.values())
            )
        finally:
            leitura.fechar()


def test_eventos_de_duas_conexoes_na_mesma_execucao_tem_sequencia_unica_e_continua(
    tmp_path,
):
    pasta = tmp_path / "dados"
    preparo = ArmazenamentoSqlite.abrir(pasta)
    preparo.execucao.inserir_execucao(WS_A, "run-1", "avulsa", None, AGORA)
    preparo.fechar()
    por_fio = 15
    largada = threading.Barrier(2)
    falhas: list[Exception] = []

    def escrever(prefixo: str) -> None:
        arm = ArmazenamentoSqlite.abrir(pasta)
        try:
            largada.wait(timeout=10)
            for n in range(por_fio):
                arm.execucao.acrescentar_evento(
                    WS_A,
                    "investigation_run",
                    "run-1",
                    f"{prefixo}{n}",
                    AGORA,
                    "tick",
                    {"n": n},
                )
        except Exception as erro:  # noqa: BLE001 — a thread repassa a falha ao teste.
            falhas.append(erro)
        finally:
            arm.fechar()

    fios = [threading.Thread(target=escrever, args=(p,)) for p in ("a", "b")]
    for fio in fios:
        fio.start()
    for fio in fios:
        fio.join(timeout=60)
    assert not falhas and not any(fio.is_alive() for fio in fios)
    leitura = ArmazenamentoSqlite.abrir(pasta)
    try:
        eventos = leitura.execucao.listar_eventos(
            WS_A, "investigation_run", "run-1", limite=100
        )
    finally:
        leitura.fechar()
    assert [e["sequencia"] for e in eventos] == list(range(1, 2 * por_fio + 1))
    assert len({e["event_id"] for e in eventos}) == 2 * por_fio
    # Dentro de cada conexão a ordem em que ela escreveu se mantém.
    for prefixo in ("a", "b"):
        proprios = [
            e["carga"]["n"] for e in eventos if e["event_id"].startswith(prefixo)
        ]
        assert proprios == list(range(por_fio))
