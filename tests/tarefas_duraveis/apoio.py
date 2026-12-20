"""Apoio das tarefas da web sobre a execução durável (#148): banco real, relógio e buscador controlados.

Só dados sintéticos (domínios reservados), sem rede e sem `sleep` além da espera curta por um
estado. O buscador e a verificação são falsos; o armazenamento é o SQLite de verdade, numa pasta
temporária, e cada reinício simulado abre o mesmo arquivo com outra instância de `Tarefas`.
"""

import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.web.lotes_duraveis import HistoricoDuravel
from raio_x.web.tarefas import ExecucaoDuravel, Tarefas

from test_pipeline import VerificadorFalso, escrever_csv, ok

WS = "beta"
INICIO = datetime(2026, 12, 20, 9, 0, 0, tzinfo=UTC)
TERMINAIS = ("concluida", "falhou", "cancelada")
URL_A = "https://example-a.com.br/"
URL_B = "https://example-b.com.br/"
URL_C = "https://example-c.com.br/"


class Queda(BaseException):
    """Simula o processo caindo: não é `Exception`, então nenhuma fronteira de erro a trata."""


class Relogio:
    """Relógio que só anda quando o teste manda (a thread do executor e a do lease o leem)."""

    def __init__(self, inicio: datetime = INICIO) -> None:
        self._agora = inicio
        self._trava = threading.Lock()

    def __call__(self) -> datetime:
        with self._trava:
            return self._agora

    def avancar(self, segundos: float) -> None:
        with self._trava:
            self._agora += timedelta(seconds=segundos)


class Buscador:
    """Fábrica de buscador que conta as chamadas e pode parar numa delas até o teste liberar."""

    def __init__(
        self,
        *,
        parar_na: int | None = None,
        cair_na: int | None = None,
        falhar_abrindo: Exception | None = None,
        falhas: int = 1,
    ):
        """`falhar_abrindo`: o erro que a abertura do navegador levanta nas primeiras `falhas` vezes."""
        self.falhar_abrindo = falhar_abrindo
        self.falhas = falhas
        self.urls: list[str] = []
        self.parar_na = parar_na
        self.cair_na = cair_na
        self.chegou = threading.Event()
        self.liberar = threading.Event()
        self.aberturas = 0

    @contextmanager
    def __call__(self):
        self.aberturas += 1
        if self.falhar_abrindo is not None and self.aberturas <= self.falhas:
            raise self.falhar_abrindo
        yield self._buscar

    def _buscar(self, url: str):
        self.urls.append(url)
        n = len(self.urls)
        if n == self.cair_na:
            raise Queda
        if n == self.parar_na:
            self.chegou.set()
            assert self.liberar.wait(10), "o teste não liberou o buscador"
        return ok(url)


def abrir_em(pasta):
    @contextmanager
    def abrir():
        with ArmazenamentoSqlite.abrir(pasta) as armazenamento:
            yield armazenamento.execucao

    return abrir


def ligar(tmp_path, relogio=None, **opcoes) -> ExecucaoDuravel:
    """A ligação ao banco da saída de teste; `opcoes` ajusta lease, pulso e espera."""
    return ExecucaoDuravel(
        WS, abrir_em(tmp_path / "saida" / "banco"), relogio or Relogio(), **opcoes
    )


def montar(tmp_path, execucao=None, buscador=None, **opcoes) -> Tarefas:
    buscador = buscador or Buscador()
    return Tarefas(
        tmp_path / "saida",
        fabrica_buscador=buscador,
        verificar_fn=opcoes.pop("verificar_fn", VerificadorFalso()),
        execucao=execucao or ligar(tmp_path),
        **opcoes,
    )


def csv_de(tmp_path, urls):
    return escrever_csv(tmp_path, list(enumerate(urls, 1)))


def esperar_estado(tarefas, id_, estados=TERMINAIS, prazo=10.0):
    limite = time.monotonic() + prazo
    while time.monotonic() < limite:
        tarefa = tarefas.obter(id_)
        if tarefa is not None and tarefa["estado_execucao"] in estados:
            return tarefa
        time.sleep(0.005)
    raise AssertionError(f"a tarefa não chegou a {estados}: {tarefas.obter(id_)}")


def esperar(condicao, prazo=10.0):
    limite = time.monotonic() + prazo
    while time.monotonic() < limite:
        if condicao():
            return
        time.sleep(0.005)
    raise AssertionError("a condição não se cumpriu a tempo")


def itens_do_banco(tmp_path, run_id):
    with ArmazenamentoSqlite.abrir(tmp_path / "saida" / "banco") as arm:
        return arm.execucao.listar_work_items(WS, run_id)


def eventos_do_banco(tmp_path, run_id):
    with ArmazenamentoSqlite.abrir(tmp_path / "saida" / "banco") as arm:
        return arm.execucao.listar_eventos(WS, "investigation_run", run_id)


def execucao_do_banco(tmp_path, run_id):
    with ArmazenamentoSqlite.abrir(tmp_path / "saida" / "banco") as arm:
        return arm.execucao.obter_execucao(WS, run_id)


def historico_do_banco(tmp_path) -> HistoricoDuravel:
    """O histórico dos lotes lido do banco (a fonte). O `historico.json` é derivado e só é regravado
    depois do COMMIT: quem confere o estado logo depois de a tarefa terminar lê o banco, não o arquivo."""
    return HistoricoDuravel(
        tmp_path / "saida", WS, abrir_em(tmp_path / "saida" / "banco")
    )
