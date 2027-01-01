"""Armazenamento transacional em SQLite (ADR 0011) para a fundação de empresas e observações (#102).

Dois arquivos numa pasta: `sift.sqlite3` (transacional) e `snapshots.sqlite3` (conteúdo dos
Snapshots em BLOB, opção S1). Configuração mínima da ADR 0011, em cada conexão:
WAL, `busy_timeout`, `BEGIN IMMEDIATE` em toda escrita e `PRAGMA optimize` depois de migrar
e de importar (`otimizar`). Chaves estrangeiras e `recursive_triggers` ligados.

Migrações: `migrations/sqlite/<arquivo>/NNNN_nome.sql`, uma pasta por arquivo SQLite. Mesma
política da ADR 0008: o SHA-256 de cada uma fica em `schema_migracao` e qualquer edição ou
remoção depois de aplicada aborta; só para frente (sem `down`). As migrações do Postgres, em
`migrations/*.sql`, não são lidas por aqui e este módulo não lê as delas.

As migrações listadas em `_EDITAM_O_CATALOGO` regravam o texto de um `CHECK` no catálogo. Só
durante elas o modo defensivo do SQLite fica desligado (`_catalogo_gravavel`).

Uso: uma instância por processo e por thread (a conexão do `sqlite3` não é compartilhada).
Local e backup (#103): os dois arquivos ficam em `<saida>/banco/` (`pasta_do_banco`). Copiar um
arquivo com o WAL aberto não é backup; `sift backup` os copia pela API de backup online do SQLite e
`sift restaurar` os confere antes de aceitar (`raio_x.db.backup_sqlite`).
"""

import os
import re
import shutil
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext, suppress
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from raio_x.db import migracoes
from raio_x.db.backup_sqlite import PASTA_BANCO
from raio_x.db.sqlite_base import traduzindo, traduzir_erro
from raio_x.db.sqlite_chaves import ChavesDeMarcaSqlite
from raio_x.db.sqlite_confirmacoes import ConfirmacoesDeSiteSqlite
from raio_x.db.sqlite_empresas import EmpresasSqlite
from raio_x.db.sqlite_exportacoes import ExportacoesSqlite
from raio_x.db.sqlite_evidencias import EvidenciasSqlite
from raio_x.db.sqlite_execucao import ExecucaoSqlite
from raio_x.db.sqlite_grafo import GrafoSqlite
from raio_x.db.sqlite_lotes import LotesSqlite
from raio_x.db.sqlite_migracao import MigracaoSqlite
from raio_x.db.sqlite_prospeccao import ProspeccaoSqlite
from raio_x.db.sqlite_observacoes import ObservacoesSqlite
from raio_x.db.sqlite_listas import ListasSqlite
from raio_x.db.sqlite_oportunidades import OportunidadesSqlite
from raio_x.db.sqlite_qualificacao import QualificacoesSqlite
from raio_x.db.sqlite_ranking import RankingsSqlite
from raio_x.erros import BancoOcupado, ErroPersistencia

BUSY_TIMEOUT_MS = 5000
BUSY_TIMEOUT_MAXIMO_MS = 3_600_000
PASTA_MIGRACOES = Path(__file__).parent / "migrations" / "sqlite"
ARQUIVO_TRANSACIONAL = "sift.sqlite3"
ARQUIVO_SNAPSHOTS = "snapshots.sqlite3"
_NOME_DE_MIGRACAO = re.compile(r"[0-9]{4}_[a-z0-9_]+")
_EDITAM_O_CATALOGO = frozenset({"0022_escala_e_criterios_do_fit"})


def pasta_do_banco(saida: Path | str) -> Path:
    """Onde ficam os dois arquivos do Beta: `<saida>/banco/`, a pasta que o backup de `saida/` cobre."""
    return Path(saida) / PASTA_BANCO


class _SoLeitura:
    """As duas conexões que os adaptadores pedem, aqui a mesma, aberta só para leitura."""

    def __init__(self, conexao: sqlite3.Connection) -> None:
        self.tx = conexao
        self.snap = conexao


_TABELAS_DA_MIGRACAO = ("lote_legado", "oferta", "registro_legado")
_TENTATIVAS_DE_COPIA = (
    2  # a cópia é repetida uma vez se o banco mudar enquanto era copiada
)

_Identidade = tuple[int, int, int]  # (st_size, st_mtime_ns, st_ino)


def _identidade(arquivo: Path) -> _Identidade | None:
    """Tamanho, instante de modificação e inode do arquivo, ou `None` se ele não existe."""
    try:
        estado = arquivo.stat()
    except FileNotFoundError:
        return None
    return (estado.st_size, estado.st_mtime_ns, estado.st_ino)


def _abrir_leitura_previa(caminho: Path, temporaria: Path) -> sqlite3.Connection:
    """Abre o banco só para leitura, vendo também os commits que estejam só no `-wal`.

    Sem `-wal` com conteúdo, `mode=ro` com `immutable=1`. Com ele, copia o arquivo e o `-wal`,
    um depois do outro, para `temporaria` e abre a cópia (o SQLite a recupera sozinho). Um
    checkpoint entre as duas cópias dá uma imagem que o SQLite aceita, mas desatualizada: por isso
    o tamanho, o instante de modificação e o inode dos dois arquivos são medidos antes e depois, e
    qualquer diferença descarta a cópia. Descartada, ela é refeita uma vez; se mudar de novo,
    levanta `BancoOcupado` (o banco está em uso). Só a cópia que passa na comparação é aberta.
    """
    wal = caminho.with_name(caminho.name + "-wal")
    for _ in range(_TENTATIVAS_DE_COPIA):
        antes = (_identidade(caminho), _identidade(wal))
        wal_antes = antes[1]
        if wal_antes is None or wal_antes[0] == 0:
            return sqlite3.connect(
                f"{caminho.resolve().as_uri()}?mode=ro&immutable=1", uri=True
            )
        copia = temporaria / ARQUIVO_TRANSACIONAL
        shutil.copyfile(caminho, copia)
        shutil.copyfile(wal, copia.with_name(copia.name + "-wal"))
        if (_identidade(caminho), _identidade(wal)) == antes:
            return sqlite3.connect(copia)
    raise BancoOcupado(
        "O banco mudou enquanto era lido para a conferência prévia (em uso)."
    )


@contextmanager
def _leitura_sem_tocar(
    pasta: Path | str,
) -> Iterator[tuple[sqlite3.Connection, set[str]] | None]:
    """Abre o banco transacional só para leitura e entrega a conexão e os nomes das tabelas.

    Devolve `None` se o arquivo não existe. Não cria, não migra e não altera nada na pasta do banco
    (o mecanismo está descrito em `consultar_migracao_sem_tocar`).
    """
    caminho = Path(pasta) / ARQUIVO_TRANSACIONAL
    if not caminho.is_file():
        yield None
        return
    with tempfile.TemporaryDirectory(prefix="sift-leitura-") as temporaria:
        try:
            conexao = _abrir_leitura_previa(caminho, Path(temporaria))
        except sqlite3.Error as erro:
            raise traduzir_erro(erro) from erro
        except OSError as erro:
            raise ErroPersistencia(
                "Não foi possível ler o banco para a conferência prévia."
            ) from erro
        try:
            try:
                conexao.execute("PRAGMA query_only = ON")
                nomes = {
                    linha[0]
                    for linha in conexao.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
            except sqlite3.Error as erro:
                raise traduzir_erro(erro) from erro
            yield conexao, nomes
        finally:
            conexao.close()


@contextmanager
def consultar_migracao_sem_tocar(pasta: Path | str) -> Iterator[MigracaoSqlite | None]:
    """Lê as tabelas da migração (#104) sem criar, migrar nem alterar nada na pasta do banco.

    Devolve `None` se o arquivo transacional não existe ou ainda não tem as tabelas da migração
    `0002`: nada foi migrado. Sem `-wal` com conteúdo, abre o arquivo com `mode=ro` e `immutable=1`
    (sem trava, sem `-wal` nem `-shm` novos). Com commits ainda no WAL (outra conexão aberta, ou um
    desligamento sem o checkpoint), `immutable=1` não os veria e ler o WAL escreveria no `-shm`: a
    leitura é feita numa cópia temporária do arquivo e do `-wal`, fora da pasta do banco. Os
    originais só são lidos (o hash e o instante de modificação dos arquivos do banco não mudam).
    A cópia só vale se o tamanho, o instante de modificação e o inode do arquivo e do `-wal` forem
    os mesmos antes e depois de copiar; se não forem, ela é refeita uma vez e, se mudarem de novo,
    levanta `BancoOcupado`. O que a comparação não pega: uma escrita que deixe esses três valores
    iguais (o instante de modificação tem a resolução do sistema de arquivos) e uma escrita
    durante a leitura sem `-wal` com conteúdo, que não é copiada. A conferência definitiva é a que
    roda dentro da transação de escrita, e é ela que garante o resultado.
    """
    with _leitura_sem_tocar(pasta) as aberto:
        if aberto is None or not set(_TABELAS_DA_MIGRACAO) <= aberto[1]:
            yield None
        else:
            yield MigracaoSqlite(_SoLeitura(aberto[0]))


@contextmanager
def consultar_evidencias_sem_tocar(
    pasta: Path | str,
) -> Iterator[tuple[EvidenciasSqlite, ObservacoesSqlite]]:
    """Abre as portas usadas pela consulta da 0007 apenas no banco transacional."""
    with _leitura_sem_tocar(pasta) as aberto:
        if aberto is None:
            raise ErroPersistencia("A pasta de saída não tem banco SQLite.")
        conexao, tabelas = aberto
        if (
            not {"claim", "claim_evidence", "claim_evidence_ref", "claim_revision"}
            <= tabelas
        ):
            raise ErroPersistencia(
                "O esquema de evidências está pendente. Aplique a migração 0007 antes da consulta."
            )
        leitura = _SoLeitura(conexao)
        yield EvidenciasSqlite(leitura), ObservacoesSqlite(leitura)


class _LeitorDeLotes(LotesSqlite):
    def __init__(self, conexao: sqlite3.Connection) -> None:
        self._c = _SoLeitura(conexao)


def consultar_lotes_sem_tocar(
    pasta: Path | str, workspace_id: str
) -> list[dict[str, Any]] | None:
    """Lê os lotes do banco (#195) sem criar, migrar nem alterar nada, como `consultar_migracao_sem_tocar`.

    Devolve `None` se não há banco, se ele ainda não tem as tabelas de lote ou se o histórico em JSON
    ainda não foi importado para o Workspace (a fonte ainda é o arquivo). Do contrário devolve os
    lotes na ordem do histórico, com `ativo`, como o histórico em JSON os entregava.
    """
    with _leitura_sem_tocar(pasta) as aberto:
        if aberto is None or not {"lote", "lote_ativo"} <= aberto[1]:
            return None
        leitor = _LeitorDeLotes(aberto[0])
        if not leitor.lotes_importados(workspace_id):
            return None
        return leitor.listar_lotes(workspace_id)


def abrir_conexao(caminho: Path, busy_timeout_ms: int) -> sqlite3.Connection:
    """Abre uma conexão em autocommit (as escritas usam `BEGIN IMMEDIATE` explícito)."""
    existia = caminho.exists()
    try:
        conexao = sqlite3.connect(
            caminho, isolation_level=None, timeout=busy_timeout_ms / 1000
        )
    except sqlite3.Error as erro:
        raise traduzir_erro(erro) from erro
    try:
        conexao.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
        modo = conexao.execute("PRAGMA journal_mode = WAL").fetchone()[0]
        if str(modo).lower() != "wal":
            raise ErroPersistencia(
                "O SQLite não aceitou o modo WAL neste armazenamento."
            )
        conexao.execute("PRAGMA foreign_keys = ON")
        # Sem isto, o `INSERT OR REPLACE` apaga a linha antiga sem disparar o gatilho de DELETE (#248).
        conexao.execute("PRAGMA recursive_triggers = ON")
        if not existia:
            os.chmod(
                caminho, 0o600
            )  # dado de empresas: só o dono lê; o -wal herda o modo.
    except BaseException as erro:
        conexao.close()
        if isinstance(erro, sqlite3.Error):
            raise traduzir_erro(erro) from erro
        raise
    return conexao


def _comandos(sql: str) -> list[str]:
    """Divide o script em comandos completos (um gatilho `BEGIN ... END;` conta como um)."""
    comandos: list[str] = []
    atual = ""
    for linha in sql.splitlines(keepends=True):
        atual += linha
        if sqlite3.complete_statement(atual):
            comandos.append(atual.strip())
            atual = ""
    resto = [
        x for x in atual.splitlines() if x.strip() and not x.strip().startswith("--")
    ]
    if resto:
        comandos.append(atual.strip())
    return comandos


class MigracaoDivergente(migracoes.MigracaoAlterada, ErroPersistencia):
    """O banco registra uma migração que a pasta não tem, ou com outro checksum (ADR 0008)."""


def _conferir_registradas(
    conexao: sqlite3.Connection, arquivos: dict[str, Path]
) -> set[str]:
    """Versões registradas, cada uma conferida contra o arquivo; divergência aborta tudo."""
    feitas: set[str] = set()
    for versao, registrado in conexao.execute(
        "SELECT versao, checksum FROM schema_migracao"
    ).fetchall():
        arquivo = arquivos.get(versao)
        if arquivo is None:
            raise MigracaoDivergente(
                f"Migração aplicada {versao} não existe mais, ou o banco é de uma versão mais nova do Sift."
            )
        if registrado != migracoes.checksum(arquivo):
            raise MigracaoDivergente(
                f"Migração {versao} foi editada depois de aplicada. "
                "Restaure o arquivo original e crie uma migração nova."
            )
        feitas.add(versao)
    return feitas


def _preparar_controle(
    conexao: sqlite3.Connection, arquivos: dict[str, Path]
) -> set[str]:
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS schema_migracao ("
        "versao TEXT PRIMARY KEY, checksum TEXT NOT NULL, aplicada_em TEXT NOT NULL)"
    )
    return _conferir_registradas(conexao, arquivos)


def aplicar_migracoes(conexao: sqlite3.Connection, pasta: Path) -> list[str]:
    """Aplica, em ordem e cada uma numa transação, as migrações ainda não aplicadas.

    Devolve as versões aplicadas nesta chamada. Uma migração que falha é desfeita por inteiro e
    não é registrada; as anteriores ficam aplicadas.
    """
    arquivos = migracoes._arquivos(pasta)
    if not arquivos or not all(_NOME_DE_MIGRACAO.fullmatch(v) for v in arquivos):
        raise ErroPersistencia(
            "Pasta de migrações vazia, inexistente ou com nome fora do padrão NNNN_nome.sql."
        )
    feitas = _preparar_controle(conexao, arquivos)
    aplicadas = []
    for versao, arquivo in arquivos.items():
        if versao in feitas:
            continue
        if _aplicar_uma(conexao, versao, arquivo, arquivos):
            aplicadas.append(versao)
    return aplicadas


@contextmanager
def _catalogo_gravavel(conexao: sqlite3.Connection) -> Iterator[None]:
    """Desliga o modo defensivo para a migração regravar o catálogo e devolve a conexão como estava.

    Se a migração não terminar, a transação é desfeita aqui, inclusive numa interrupção (Ctrl+C).
    `writable_schema` não é transacional, e o ROLLBACK não refaz o esquema em memória: o RESET fecha
    o catálogo e faz esta conexão reler o que ficou no arquivo.
    """
    defensivo = conexao.getconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE)
    conexao.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, False)
    try:
        if conexao.getconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE):
            raise ErroPersistencia(
                "A atualização do banco precisa desligar o modo defensivo do SQLite, e ele "
                "continuou ligado. Nada foi alterado."
            )
        yield
    finally:
        if conexao.in_transaction:
            conexao.execute("ROLLBACK")
        conexao.execute("PRAGMA writable_schema = RESET")
        conexao.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, defensivo)


def _aplicar_uma(
    conexao: sqlite3.Connection,
    versao: str,
    arquivo: Path,
    arquivos: dict[str, Path],
) -> bool:
    """Aplica uma migração sob a trava de escrita; False se outra conexão já a tinha aplicado.

    A lista de aplicadas foi lida antes da trava e pode ter mudado: sob a trava, todas as
    versões registradas são conferidas de novo, com o checksum. Divergência aborta antes de
    aplicar qualquer outra migração.
    """
    comandos = _comandos(arquivo.read_text(encoding="utf-8"))
    catalogo = (
        _catalogo_gravavel(conexao) if versao in _EDITAM_O_CATALOGO else nullcontext()
    )
    try:
        with catalogo:
            conexao.execute("BEGIN IMMEDIATE")
            if versao in _conferir_registradas(conexao, arquivos):
                conexao.execute("ROLLBACK")
                return False
            for comando in comandos:
                conexao.execute(comando)
            conexao.execute(
                "INSERT INTO schema_migracao (versao, checksum, aplicada_em) VALUES (?, ?, ?)",
                (versao, migracoes.checksum(arquivo), datetime.now(UTC).isoformat()),
            )
            conexao.execute("COMMIT")
            return True
    except MigracaoDivergente:
        if conexao.in_transaction:
            conexao.execute("ROLLBACK")
        raise
    except sqlite3.Error as erro:
        if conexao.in_transaction:
            conexao.execute("ROLLBACK")
        causa = traduzir_erro(erro)
        raise type(causa)(
            f"A migração {versao} falhou e foi desfeita: {causa}"
        ) from erro


class ArmazenamentoSqlite:
    """Os dois arquivos abertos e os adaptadores das portas `empresas`, `observacoes`, `migracao`, `execucao`, `prospeccao`, `grafo`, `evidencias`, `oportunidades`, `qualificacao`, `listas`, `exportar` e das confirmações de site."""

    def __init__(
        self,
        caminho_transacional: Path,
        caminho_snapshots: Path,
        tx: sqlite3.Connection,
        snap: sqlite3.Connection,
    ):
        self.caminho_transacional = caminho_transacional
        self.caminho_snapshots = caminho_snapshots
        self._tx: sqlite3.Connection | None = tx
        self._snap: sqlite3.Connection | None = snap
        self.empresas = EmpresasSqlite(self)
        self.observacoes = ObservacoesSqlite(self)
        self.migracao = MigracaoSqlite(self)
        self.execucao = ExecucaoSqlite(self)
        self.prospeccao = ProspeccaoSqlite(self)
        self.grafo = GrafoSqlite(self)
        self.evidencias = EvidenciasSqlite(self)
        self.oportunidades = OportunidadesSqlite(self)
        self.qualificacoes = QualificacoesSqlite(self)
        self.listas = ListasSqlite(self)
        self.rankings = RankingsSqlite(self)
        self.exportacoes = ExportacoesSqlite(self)
        self.chaves_de_marca = ChavesDeMarcaSqlite(self)
        self.confirmacoes_de_site = ConfirmacoesDeSiteSqlite(self)

    @classmethod
    def abrir(
        cls, pasta: Path | str, *, busy_timeout_ms: int = BUSY_TIMEOUT_MS
    ) -> Self:
        """Cria a pasta se preciso, abre os dois arquivos e aplica as migrações pendentes."""
        if not 0 < busy_timeout_ms <= BUSY_TIMEOUT_MAXIMO_MS:
            raise ErroPersistencia(
                "busy_timeout fora do intervalo permitido (1 a 3600000 ms)."
            )
        pasta = Path(pasta)
        if pasta.exists() and not pasta.is_dir():
            raise ErroPersistencia(
                "O destino do armazenamento existe e não é uma pasta."
            )
        pasta.mkdir(parents=True, exist_ok=True)
        tx = abrir_conexao(pasta / ARQUIVO_TRANSACIONAL, busy_timeout_ms)
        try:
            snap = abrir_conexao(pasta / ARQUIVO_SNAPSHOTS, busy_timeout_ms)
        except BaseException:
            tx.close()
            raise
        armazenamento = cls(
            pasta / ARQUIVO_TRANSACIONAL, pasta / ARQUIVO_SNAPSHOTS, tx, snap
        )
        try:
            aplicou = aplicar_migracoes(tx, PASTA_MIGRACOES / "transacional")
            aplicou += aplicar_migracoes(snap, PASTA_MIGRACOES / "snapshots")
            if aplicou:
                armazenamento.otimizar()
        except BaseException:
            armazenamento.fechar()
            raise
        return armazenamento

    @property
    def tx(self) -> sqlite3.Connection:
        if self._tx is None:
            raise ErroPersistencia("O armazenamento está fechado.")
        return self._tx

    @property
    def snap(self) -> sqlite3.Connection:
        if self._snap is None:
            raise ErroPersistencia("O armazenamento está fechado.")
        return self._snap

    @contextmanager
    def transacao_unica(self) -> Iterator[None]:
        """Tudo o que for gravado dentro do bloco é confirmado junto, ou desfeito junto.

        Abre uma transação de escrita nos dois arquivos (as gravações do bloco entram nela, sem
        confirmar uma a uma) e a trava de escrita fica com o bloco até o fim. Os dois arquivos têm
        confirmações separadas no SQLite, então a ordem importa: o conteúdo dos Snapshots é
        confirmado primeiro, e as referências (arquivo transacional) por último. Quem lê só chega ao
        conteúdo por uma referência, então nada da carga fica visível antes da confirmação final.
        Se a confirmação final falhar ainda sob a mesma trava, a compensação apaga os bytes
        criados e restaura os comprovantes anteriores. Uma queda entre os dois commits pode
        deixar bytes sem nova referência. A leitura recusa reativação sem essa confirmação.
        """
        if self.tx.in_transaction or self.snap.in_transaction:
            raise ErroPersistencia(
                "Já existe uma transação aberta neste armazenamento."
            )
        antes = self._abrir_transacoes()
        with self.observacoes.acompanhar_reativacoes():
            try:
                self.tx.execute("SAVEPOINT antes_da_carga")
                yield
                novos = self._chaves_de_conteudo() - antes
                self.snap.execute("COMMIT")
            except BaseException as erro:
                self._desfazer(self.snap)
                self._desfazer(self.tx)
                if isinstance(erro, sqlite3.Error):
                    raise traduzir_erro(erro) from erro
                raise
            try:
                self._confirmar_transacional()
            except BaseException as erro:
                self._compensar_carga(novos)
                if isinstance(erro, sqlite3.Error):
                    raise traduzir_erro(erro) from erro
                raise

    def _compensar_carga(self, novos: set[tuple[str, str]]) -> None:
        # in_transaction por si só não distingue outra transação após o COMMIT.
        if not self.tx.in_transaction:
            return
        try:
            with suppress(sqlite3.Error):
                self.tx.execute("RELEASE antes_da_carga")
                self._apagar_conteudo(novos)
                return
            raise ErroPersistencia(
                "Houve falha ao confirmar e não foi possível garantir a compensação."
            ) from None
        finally:
            self._desfazer(self.tx)

    @traduzindo
    def _abrir_transacoes(self) -> set[tuple[str, str]]:
        """Abre a transação dos dois arquivos e devolve o conteúdo que já existia."""
        self.tx.execute("BEGIN IMMEDIATE")
        try:
            self.snap.execute("BEGIN IMMEDIATE")
            return self._chaves_de_conteudo()
        except BaseException:
            self._desfazer(self.snap)
            self._desfazer(self.tx)
            raise

    def _confirmar_transacional(self) -> None:
        self.tx.execute("COMMIT")

    @staticmethod
    def _desfazer(conexao: sqlite3.Connection) -> None:
        if conexao.in_transaction:
            conexao.execute("ROLLBACK")

    def _chaves_de_conteudo(self) -> set[tuple[str, str]]:
        return {
            (ws, sha)
            for ws, sha in self.snap.execute(
                "SELECT workspace_id, sha256 FROM conteudo"
            )
        }

    def _apagar_conteudo(self, chaves: set[tuple[str, str]]) -> None:
        """Desfaz o conteúdo já confirmado. Roda com a trava do arquivo transacional ainda nossa."""
        if not chaves:
            return
        self.snap.execute("BEGIN IMMEDIATE")
        try:
            cursor = self.snap.executemany(
                "DELETE FROM conteudo WHERE workspace_id = ? AND sha256 = ?",
                sorted(chaves),
            )
            if cursor.rowcount != len(chaves):
                raise sqlite3.IntegrityError("Compensação incompleta.")
            self.observacoes.repor_descartes(chaves)
            self.snap.execute("COMMIT")
        except BaseException:
            self._desfazer(self.snap)
            raise

    @traduzindo
    def otimizar(self) -> None:
        """`PRAGMA optimize` (ADR 0011): chame depois de uma importação em lote."""
        self.tx.execute("PRAGMA optimize")
        self.snap.execute("PRAGMA optimize")

    def fechar(self) -> None:
        for conexao in (self._tx, self._snap):
            if conexao is not None:
                conexao.close()
        self._tx = self._snap = None

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        valor: BaseException | None,
        rastro: TracebackType | None,
    ) -> None:
        self.fechar()
