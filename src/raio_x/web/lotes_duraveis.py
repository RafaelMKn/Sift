"""lotes_duraveis.py — O histórico dos lotes sobre o banco (#195, parte B da #148).

O SQLite é a fonte única do histórico dos lotes e de qual lote está ativo (migração `0006`). O
arquivo `lotes/historico.json` vira derivado: é regravado a partir do banco depois de cada gravação
confirmada e na subida, sob uma trava entre processos, e o formato dele não muda (decisão do Rafael
no #105: as rotas e o arquivo seguem iguais até o fim da M6). Em memória (sem execução durável) o
histórico segue sendo o JSON de `raio_x.lotes.HistoricoLotes`, com a mesma interface.

- Estado da tarefa, conclusão do lote e lote ativo mudam na MESMA transação: quem a abre
  (`TarefasDuraveis`) chama `ao_iniciar`, `ao_concluir` e `ao_falhar` dentro dela, e o arquivo só é
  regravado depois do COMMIT (`ao_confirmar`). Não há janela entre ler e gravar o arquivo.
- A regravação lê o banco DENTRO da trava: quem grava por último escreve o que o banco tinha na hora
  da leitura, e toda confirmação posterior regrava de novo. Falha ao gravar o arquivo só é registrada
  no log: não desfaz o que o banco já confirmou e não derruba a tarefa (o arquivo se conserta na
  próxima gravação ou subida). Esta é a mudança de comportamento declarada na issue.
- Importação: na primeira vez que o banco é usado num Workspace, os lotes que só existiam no JSON
  entram campo a campo, com o ponteiro ativo. Daí em diante o arquivo nunca mais é lido como fonte,
  e um arquivo apagado ou corrompido é regenerado. Antes da importação, um arquivo corrompido é
  recusado como sempre (`HistoricoCorrompido`) e não é alterado.
"""

import logging
import sys
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, datetime
from functools import partial
from pathlib import Path, PureWindowsPath
from typing import IO, Any, Protocol
from uuid import uuid4

from raio_x.arquivos import gravar_json_atomico
from raio_x.lotes import (
    VERSAO_ESQUEMA_HISTORICO,
    HistoricoLotes,
    LoteNaoAtivavel,
    LoteNaoEncontrado,
    validar_historico,
)

_LOG = logging.getLogger("sift.tarefas")

_CAMPOS_ATUALIZAVEIS = frozenset({"estado", "erro", "terminado_em", "tarefa_id"})
type Lote = dict[str, Any]

if sys.platform == "win32":
    import msvcrt

    def _travar(arquivo: IO[bytes]) -> None:
        arquivo.seek(0)
        msvcrt.locking(arquivo.fileno(), msvcrt.LK_LOCK, 1)

    def _destravar(arquivo: IO[bytes]) -> None:
        arquivo.seek(0)
        msvcrt.locking(arquivo.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _travar(arquivo: IO[bytes]) -> None:
        fcntl.flock(arquivo.fileno(), fcntl.LOCK_EX)

    def _destravar(arquivo: IO[bytes]) -> None:
        fcntl.flock(arquivo.fileno(), fcntl.LOCK_UN)


@contextmanager
def trava_entre_processos(arquivo: Path) -> Iterator[None]:
    """Trava exclusiva do arquivo, que vale entre processos (o SO a solta se o processo morrer)."""
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    with arquivo.open("ab") as aberto:
        _travar(aberto)
        try:
            yield
        finally:
            _destravar(aberto)


class PortaLotes(Protocol):
    """O que o histórico dos lotes usa do armazenamento (`raio_x.db.sqlite_lotes`)."""

    def transacao_atomica(self) -> AbstractContextManager[None]: ...

    def ao_confirmar(self, acao: Callable[[], None]) -> None: ...

    def lotes_importados(self, workspace_id: str) -> bool: ...

    def importar_lotes(
        self, workspace_id: str, lotes: Any, ativo: str | None, em: str
    ) -> int: ...

    def registrar_lote(self, workspace_id: str, lote: Any) -> None: ...

    def listar_lotes(self, workspace_id: str) -> list[Lote]: ...

    def obter_lote(self, workspace_id: str, lote_id: str) -> Lote | None: ...

    def lote_ativo(self, workspace_id: str) -> str | None: ...

    def atualizar_lote(self, workspace_id: str, lote_id: str, campos: Any) -> bool: ...

    def iniciar_lote(self, workspace_id: str, lote_id: str) -> bool: ...

    def concluir_lote(self, workspace_id: str, lote_id: str, em: str) -> bool: ...

    def falhar_lote(
        self, workspace_id: str, lote_id: str, erro: str, em: str
    ) -> bool: ...

    def ativar_lote(self, workspace_id: str, lote_id: str) -> str: ...


def _agora() -> datetime:
    return datetime.now(UTC)


def _agora_iso() -> str:
    return _agora().isoformat(timespec="seconds")


class HistoricoDuravel:
    """O histórico dos lotes de um Workspace sobre o banco, com a interface de `HistoricoLotes`.

    `abrir` entrega uma conexão nova a cada uso (a do SQLite não passa de uma thread para outra).
    Os métodos `ao_*` e `garantir_importacao` recebem a porta da transação que o chamador já abriu.
    """

    def __init__(
        self,
        saida: Path,
        workspace_id: str,
        abrir: Callable[[], AbstractContextManager[PortaLotes]],
    ) -> None:
        self._saida = saida.resolve()
        self._ws = workspace_id
        self._abrir = abrir
        self._arquivo = self._saida / "lotes" / "historico.json"
        self._trava = self._saida / "lotes" / "historico.json.lock"

    # ------------------------------------------------------------------ importação e arquivo derivado
    def garantir_importacao(self, porta: PortaLotes) -> None:
        """Importa o JSON na primeira vez; depois, não faz nada. JSON corrompido: `HistoricoCorrompido`."""
        if porta.lotes_importados(self._ws):
            return
        dados = HistoricoLotes(self._saida).ler_arquivo()
        porta.importar_lotes(self._ws, dados["lotes"], dados["ativo"], _agora_iso())

    def derivar(self, porta: PortaLotes) -> None:
        """Regrava o JSON a partir do banco, depois do COMMIT da transação aberta (ou já, sem ela)."""
        porta.ao_confirmar(partial(self._regravar, porta))

    def _regravar(self, porta: PortaLotes, *, forcar: bool = False) -> None:
        """Regrava o arquivo derivado. Sem lote e sem arquivo, só a subida (`forcar`) o recria vazio."""
        try:
            with trava_entre_processos(self._trava):
                lotes = porta.listar_lotes(self._ws)
                if not forcar and not lotes and not self._arquivo.exists():
                    return
                dados = {
                    "ativo": next((x["lote_id"] for x in lotes if x["ativo"]), None),
                    "lotes": [
                        {c: v for c, v in lote.items() if c != "ativo"}
                        for lote in lotes
                    ],
                }
                validar_historico(dados)
                gravar_json_atomico(
                    self._arquivo, dados, versao_esquema=VERSAO_ESQUEMA_HISTORICO
                )
        except Exception:  # noqa: BLE001 — o banco já confirmou: falha do arquivo derivado só vai ao log.
            _LOG.exception("historico_json_nao_regravado")

    def regravar_na_subida(self) -> None:
        """Importa o que faltar e regrava o arquivo (mesmo vazio), que pode ter sumido ou estar corrompido."""
        with self._abrir() as porta:
            self.garantir_importacao(porta)
            porta.ao_confirmar(partial(self._regravar, porta, forcar=True))

    # ------------------------------------------------------------------ dentro da transação do chamador
    def ao_iniciar(self, porta: PortaLotes, lote_id: str) -> None:
        porta.iniciar_lote(self._ws, lote_id)
        self.derivar(porta)

    def ao_concluir(self, porta: PortaLotes, lote_id: str) -> bool:
        """Conclui o lote e o torna o ativo. Falso se ele já estava concluído (nada muda)."""
        mudou = porta.concluir_lote(self._ws, lote_id, _agora_iso())
        self.derivar(porta)
        return mudou

    def ao_falhar(self, porta: PortaLotes, lote_id: str, erro: str) -> None:
        porta.falhar_lote(self._ws, lote_id, erro, _agora_iso())
        self.derivar(porta)

    def ao_vincular(self, porta: PortaLotes, lote_id: str, tarefa_id: str) -> None:
        if not porta.atualizar_lote(self._ws, lote_id, {"tarefa_id": tarefa_id}):
            raise LoteNaoEncontrado(f"Lote não encontrado: {lote_id}.")
        self.derivar(porta)

    # ------------------------------------------------------------------ a interface de HistoricoLotes
    def registrar(
        self, arquivo_original: str, total_urls: int, ignoradas: int, coluna_url: str
    ) -> Lote:
        with self._abrir() as porta:
            lote = self.ao_registrar(
                porta, arquivo_original, total_urls, ignoradas, coluna_url
            )
            self.derivar(porta)
            return lote

    def ao_registrar(
        self,
        porta: PortaLotes,
        arquivo_original: str,
        total_urls: int,
        ignoradas: int,
        coluna_url: str,
    ) -> Lote:
        """Cria a pasta e insere o lote pela conexão do chamador.

        Depois do retorno, o chamador assume a pasta e agenda a atualização do JSON.
        """
        self.garantir_importacao(porta)
        agora = _agora()
        while True:
            lote_id = f"L{agora:%Y%m%d%H%M%S}{uuid4().hex[:4]}"
            pasta = f"lotes/{lote_id}"
            if (
                porta.obter_lote(self._ws, lote_id) is None
                and not (self._saida / pasta).exists()
            ):
                break
        lote = {
            "lote_id": lote_id,
            "arquivo_original": PureWindowsPath(arquivo_original).name,
            "criado_em": agora.isoformat(timespec="seconds"),
            "terminado_em": None,
            "total_urls": total_urls,
            "ignoradas": ignoradas,
            "coluna_url": coluna_url,
            "estado": "na_fila",
            "erro": None,
            "tarefa_id": None,
            "pasta": pasta,
        }
        (self._saida / pasta).mkdir(parents=True)
        try:
            porta.registrar_lote(self._ws, lote)
        except BaseException:
            (self._saida / pasta).rmdir()
            raise
        return {**lote, "ativo": False}

    def atualizar(self, lote_id: str, **campos: Any) -> Lote:
        proibidos = campos.keys() - _CAMPOS_ATUALIZAVEIS
        if proibidos:
            raise ValueError(f"Campos não permitidos: {', '.join(sorted(proibidos))}.")
        with self._abrir() as porta:
            self.garantir_importacao(porta)
            if not porta.atualizar_lote(self._ws, lote_id, campos):
                raise LoteNaoEncontrado(f"Lote não encontrado: {lote_id}.")
            self.derivar(porta)
            return self._exigir(porta, lote_id)

    def falhar(self, lote_id: str, erro: str) -> Lote:
        """Marca o lote `falhou`. Um lote que falhou nunca fica como o ativo."""
        with self._abrir() as porta:
            self.garantir_importacao(porta)
            if not porta.falhar_lote(self._ws, lote_id, erro, _agora_iso()):
                raise LoteNaoEncontrado(f"Lote não encontrado: {lote_id}.")
            self.derivar(porta)
            return self._exigir(porta, lote_id)

    def ativar(self, lote_id: str) -> Lote:
        """Ativa um lote concluído. A decisão é do banco: só vale lote que ele já guarda como concluído."""
        with self._abrir() as porta:
            self.garantir_importacao(porta)
            resultado = porta.ativar_lote(self._ws, lote_id)
            if resultado == "inexistente":
                raise LoteNaoEncontrado(f"Lote não encontrado: {lote_id}.")
            if resultado != "ok":
                raise LoteNaoAtivavel(f"O lote {lote_id} ainda não está concluído.")
            self.derivar(porta)
            return self._exigir(porta, lote_id)

    def listar(self) -> list[Lote]:
        with self._abrir() as porta:
            self.garantir_importacao(porta)
            lotes = porta.listar_lotes(self._ws)
        return sorted(lotes, key=lambda x: (x["criado_em"], x["lote_id"]), reverse=True)

    def obter(self, lote_id: str) -> Lote | None:
        with self._abrir() as porta:
            self.garantir_importacao(porta)
            return porta.obter_lote(self._ws, lote_id)

    def ativo(self) -> Lote | None:
        with self._abrir() as porta:
            self.garantir_importacao(porta)
            lotes = porta.listar_lotes(self._ws)
        return next((lote for lote in lotes if lote["ativo"]), None)

    def pasta(self, lote_id: str) -> Path:
        lote = self.obter(lote_id)
        if lote is None:
            raise LoteNaoEncontrado(f"Lote não encontrado: {lote_id}.")
        return self._saida / str(lote["pasta"])

    def _exigir(self, porta: PortaLotes, lote_id: str) -> Lote:
        lote = porta.obter_lote(self._ws, lote_id)
        if lote is None:
            raise LoteNaoEncontrado(f"Lote não encontrado: {lote_id}.")
        return lote
