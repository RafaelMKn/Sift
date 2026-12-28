"""Adaptador SQLite da porta `raio_x.observacoes.ArmazenamentoObservacoes` (#102).

As referências (ocorrência, Snapshot, FieldObservation) ficam no arquivo transacional; o
conteúdo dos Snapshots fica no arquivo separado (ADR 0011, S1), comprimido com zlib e
endereçado por `(workspace_id, sha256)`. O SHA-256 é conferido a cada leitura. Não aplica
regra de domínio e não importa o Domínio.
"""

import hashlib
import json
import sqlite3
import zlib
from collections.abc import Iterator
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import groupby
from operator import itemgetter
from pathlib import Path
from typing import Any

from raio_x.db.sqlite_base import Conexoes, Linha, escrita, todos, traduzindo, um
from raio_x.db.sqlite_empresas import POLITICA_DA_MIGRACAO
from raio_x.erros import (
    ConteudoVencido,
    ConteudoAusente,
    ConteudoApagado,
    ConteudoIlegivel,
    ConteudoAlterado,
    ContatoApagado,
    ErroPersistencia,
)

_OCORRENCIA = (
    "workspace_id, occurrence_id, recurso_tipo, recurso_valor, fonte, referencia_de_origem,"
    " execucao, politica_fonte, criado_em"
)
_SNAPSHOT = (
    "workspace_id, snapshot_id, occurrence_id, sha256, tamanho, capturado_em, criado_em"
)
_OBSERVACAO = (
    "workspace_id, observation_id, snapshot_id, occurrence_id, recurso_tipo, recurso_valor,"
    " alvo_tipo, alvo_id, campo, valor, politica_fonte, versao_extracao, lido_em, registrado_em"
)
_CAMPOS_DA_OBSERVACAO = (
    "snapshot_id", "occurrence_id", "recurso_tipo", "recurso_valor", "alvo_tipo", "alvo_id",
    "campo", "valor", "politica_fonte", "versao_extracao", "lido_em",
)  # fmt: skip


# Política versionada da #353. O relógio vem do chamador e vale para toda a passada.
PRAZO_PAGINA = timedelta(days=90)
LOTE_PAGINAS = 50
_FONTES_SITE = frozenset({"site", "Sites das empresas (HTTPX + lxml, Extruct)"})
_INTEGRIDADE = (
    "Falha de integridade: o conteúdo não confere com o SHA-256 ou o tamanho."
)
_AUSENTE = "O conteúdo do snapshot não foi encontrado no arquivo de snapshots."
# A página está numa exclusão a pedido (#477) que ainda vale.
_APAGADA_A_PEDIDO = (
    "SELECT 1 FROM exclusao_de_contato_pagina AS p JOIN exclusao_de_contato AS e"
    " ON e.workspace_id = p.workspace_id AND e.exclusao_id = p.exclusao_id"
    " WHERE p.workspace_id = ? AND p.sha256 = ? AND e.desfeita_em IS NULL LIMIT 1"
)


def descomprimir_pagina(sha: str, tamanho: int, dados: bytes) -> bytes:
    """Recusa inclusive zlib incompleto que já produziu todos os bytes."""
    if not isinstance(tamanho, int) or tamanho <= 0:
        raise ConteudoAlterado(_INTEGRIDADE)
    fluxo = zlib.decompressobj()
    try:
        conteudo = fluxo.decompress(dados, tamanho + 1)
    except (TypeError, OverflowError, zlib.error):
        raise ConteudoIlegivel(_INTEGRIDADE) from None
    if len(conteudo) > tamanho:
        raise ConteudoAlterado(_INTEGRIDADE)
    if not fluxo.eof or fluxo.unused_data:
        raise ConteudoIlegivel(_INTEGRIDADE)
    if len(conteudo) != tamanho or hashlib.sha256(conteudo).hexdigest() != sha:
        raise ConteudoAlterado(_INTEGRIDADE)
    return conteudo


@dataclass(frozen=True, slots=True)
class _Grupo:
    tamanho: int
    ultima: datetime
    resumo: str
    de_site: bool
    """Só página de site vence pelo prazo."""

    def prova(self, instante: datetime) -> str:
        return hashlib.sha256(
            f"{self.resumo}:{instante.isoformat()}".encode()
        ).hexdigest()

    def prova_de_exclusao(self, instante: datetime) -> str:
        """O descarte a pedido (#477) não depende do prazo nem da origem da página."""
        return hashlib.sha256(
            f"exclusao:{self.resumo}:{instante.isoformat()}".encode()
        ).hexdigest()


def _instante(data: str) -> datetime:
    valor = datetime.fromisoformat(data)
    if valor.tzinfo is None:
        raise ValueError
    return valor.astimezone(UTC)


def _pagina_de_site(fonte: str | None, politica: str | None) -> bool:
    """A migração do Beta grava a URL em `fonte`: a origem dela é reconhecida pela política."""
    return fonte in _FONTES_SITE or politica == POLITICA_DA_MIGRACAO


def _grupo(ws: str, sha: str, linhas: Iterator[tuple[Any, ...]]) -> _Grupo | None:
    """Vincula também os IDs, inclusive de uma segunda captura na mesma data."""
    resumo = hashlib.sha256(json.dumps([ws, sha]).encode())
    ultima = None
    tamanho = None
    de_site = True
    for _, sid, oid, n, data, fonte, politica in linhas:
        if tamanho is not None and n != tamanho:
            return None
        try:
            agora = _instante(data)
        except (ValueError, TypeError, OverflowError):
            return None
        de_site = de_site and _pagina_de_site(fonte, politica)
        ultima = max(ultima, agora) if ultima else agora
        tamanho = n
        resumo.update(json.dumps([sid, oid, n, data, fonte]).encode())
    if not ultima or not isinstance(tamanho, int) or tamanho <= 0:
        return None
    return _Grupo(tamanho, ultima, resumo.hexdigest(), de_site)


def _grupos(
    tx: sqlite3.Connection, ws: str, chaves: list[str]
) -> Iterator[tuple[str, _Grupo]]:
    """Uma consulta de referências por lote. Uma origem ausente também veta a remoção."""
    refs = tx.execute(
        "SELECT s.sha256,s.snapshot_id,s.occurrence_id,s.tamanho,s.capturado_em,o.fonte,o.politica_fonte "
        "FROM snapshot s LEFT JOIN source_occurrence o ON s.workspace_id=o.workspace_id "
        "AND s.occurrence_id=o.occurrence_id WHERE s.workspace_id=? "
        "AND s.sha256 IN (SELECT value FROM json_each(?)) ORDER BY s.sha256,s.snapshot_id",
        (ws, json.dumps(chaves)),
    )
    for sha, linhas in groupby(refs, key=itemgetter(0)):
        grupo = _grupo(ws, sha, linhas)
        if grupo:
            yield sha, grupo


def validar_descartes(con: sqlite3.Connection) -> bool:
    """Verifica o par de cópias anexadas, sem varrer todos os Snapshots a cada ausência."""
    possui = con.execute(
        "SELECT 1 FROM s.sqlite_master WHERE type='table' AND name='descarte_pagina'"
    ).fetchone()
    if (
        possui
        and con.execute(
            "SELECT 1 FROM s.conteudo c WHERE c.reativado_por IS NOT NULL AND NOT EXISTS "
            "(SELECT 1 FROM main.snapshot r WHERE r.workspace_id=c.workspace_id "
            "AND r.snapshot_id=c.reativado_por AND r.sha256=c.sha256) LIMIT 1"
        ).fetchone()
    ):
        return False
    refs = con.execute(
        "SELECT r.sha256,r.snapshot_id,r.occurrence_id,r.tamanho,r.capturado_em,o.fonte,o.politica_fonte,r.workspace_id "
        "FROM main.snapshot r LEFT JOIN s.conteudo c ON c.workspace_id=r.workspace_id AND c.sha256=r.sha256 "
        "LEFT JOIN main.source_occurrence o ON r.workspace_id=o.workspace_id AND r.occurrence_id=o.occurrence_id "
        "WHERE c.sha256 IS NULL OR c.tamanho<>r.tamanho ORDER BY r.workspace_id,r.sha256,r.snapshot_id"
    )
    total = 0
    for (ws, sha), linhas in groupby(refs, key=itemgetter(7, 0)):
        marca = (
            possui
            and con.execute(
                "SELECT tamanho,ultima_coleta,descartado_em,comprovante FROM s.descarte_pagina "
                "WHERE workspace_id=? AND sha256=?",
                (ws, sha),
            ).fetchone()
        )
        grupo = _grupo(ws, sha, (linha[:7] for linha in linhas))
        if not marca or not _confere(grupo, marca):
            return False
        total += 1
    if not possui:
        return True
    return (
        con.execute("SELECT count(*) FROM s.descarte_pagina").fetchone()[0] == total
        and not con.execute(
            "SELECT 1 FROM s.descarte_pagina JOIN s.conteudo USING(workspace_id,sha256) LIMIT 1"
        ).fetchone()
    )


def _confere(grupo: _Grupo | None, marca: tuple[Any, ...]) -> bool:
    tamanho, ultima, quando, prova = marca
    if not grupo or grupo.tamanho != tamanho or grupo.ultima.isoformat() != ultima:
        return False
    try:
        instante = _instante(quando)
    except (ValueError, TypeError, OverflowError):
        return False
    if instante.isoformat() != quando:
        return False
    vencida = grupo.de_site and instante - grupo.ultima > PRAZO_PAGINA
    return prova == grupo.prova_de_exclusao(instante) or (
        vencida and prova == grupo.prova(instante)
    )


def _anterior(criado_em: str, corte: datetime) -> bool:
    """True só para data válida, com fuso, estritamente anterior ao corte; na dúvida, não remove."""
    try:
        return datetime.fromisoformat(criado_em) < corte
    except (TypeError, ValueError):
        return False


@dataclass
class ConexoesRetencao:
    tx: sqlite3.Connection
    snap: sqlite3.Connection


def abrir_para_leitura(caminho: Path) -> sqlite3.Connection:
    # mode=ro sozinho ainda cria auxiliares se o banco em WAL estiver fechado.
    wal = caminho.with_name(caminho.name + "-wal")
    uri = caminho.as_uri() + "?mode=ro"
    if not wal.exists() or not wal.stat().st_size:
        uri += "&immutable=1"
    elif not caminho.with_name(caminho.name + "-shm").exists():
        raise ErroPersistencia("Banco com WAL pendente. Recupere antes de simular.")
    return sqlite3.connect(uri, uri=True)


@traduzindo
def simular_retencao(transacional: Path, snapshots: Path, ws: str) -> int:
    """Só leitura, inclusive em banco anterior à 0003. Não aplicar migrações na simulação."""
    with (
        closing(abrir_para_leitura(transacional)) as tx,
        closing(abrir_para_leitura(snapshots)) as snap,
    ):
        return ObservacoesSqlite(ConexoesRetencao(tx, snap)).expirar_paginas(
            ws, datetime.now(UTC), simular=True
        )


class ObservacoesSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes
        self._originais: dict[tuple[str, str], tuple[Any, ...]] | None = None

    @contextmanager
    def acompanhar_reativacoes(self) -> Iterator[None]:
        """Apenas metadados do bloco corrente. A compensação ocorre antes de sair."""
        self._originais = {}
        try:
            yield
        finally:
            self._originais = None

    def repor_descartes(self, chaves: set[tuple[str, str]]) -> None:
        if not self._originais:
            return
        for chave, marca in self._originais.items():
            if chave in chaves:
                cursor = self._c.snap.execute(
                    "INSERT INTO descarte_pagina (workspace_id,sha256,tamanho,ultima_coleta,descartado_em,comprovante) VALUES (?,?,?,?,?,?)",
                    (*chave, *marca),
                )
                if cursor.rowcount != 1:
                    raise sqlite3.IntegrityError("Descarte não restaurado.")

    def _marca(self, ws: str, sha: str) -> tuple[Any, ...] | None:
        marca: tuple[Any, ...] | None = self._c.snap.execute(
            "SELECT tamanho,ultima_coleta,descartado_em,comprovante FROM descarte_pagina "
            "WHERE workspace_id=? AND sha256=?",
            (ws, sha),
        ).fetchone()
        return marca

    def _ler_confirmado(
        self, ws: str, sha: str, *, legado: bool = False
    ) -> bytes | None:
        linha = self._c.snap.execute(
            "SELECT tamanho,dados,NULL FROM conteudo WHERE workspace_id=? AND sha256=?"
            if legado
            else "SELECT tamanho,dados,reativado_por FROM conteudo WHERE workspace_id=? AND sha256=?",
            (ws, sha),
        ).fetchone()
        if not linha:
            return None
        tamanho, dados, sid = linha
        if sid is not None:
            ref = self.obter_snapshot(ws, sid)
            if not ref or ref["sha256"] != sha or ref["tamanho"] != tamanho:
                raise ConteudoAusente("Reativação sem referência confirmada.")
        return descomprimir_pagina(sha, tamanho, dados)

    # ------------------------------------------------------------------ ocorrências
    @traduzindo
    def inserir_ocorrencia(
        self,
        workspace_id: str,
        occurrence_id: str,
        recurso_tipo: str,
        recurso_valor: str,
        fonte: str,
        referencia_de_origem: str,
        execucao: str,
        politica_fonte: str,
        criado_em: str,
    ) -> bool:
        with escrita(self._c.tx) as tx:
            return tx.execute(
                f"INSERT INTO source_occurrence ({_OCORRENCIA}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"  # noqa: S608 — colunas fixas.
                " ON CONFLICT DO NOTHING",
                (
                    workspace_id, occurrence_id, recurso_tipo, recurso_valor, fonte,
                    referencia_de_origem, execucao, politica_fonte, criado_em,
                ),
            ).rowcount == 1  # fmt: skip

    @traduzindo
    def obter_ocorrencia(self, workspace_id: str, occurrence_id: str) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {_OCORRENCIA} FROM source_occurrence WHERE workspace_id = ? AND occurrence_id = ?",  # noqa: S608
                (workspace_id, occurrence_id),
            )
        )

    @traduzindo
    def obter_ocorrencia_por_chave(
        self, workspace_id: str, fonte: str, referencia_de_origem: str, execucao: str
    ) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {_OCORRENCIA} FROM source_occurrence WHERE workspace_id = ?"  # noqa: S608
                " AND fonte = ? AND referencia_de_origem = ? AND execucao = ?",
                (workspace_id, fonte, referencia_de_origem, execucao),
            )
        )

    # ------------------------------------------------------------------ snapshots
    @traduzindo
    def inserir_snapshot(
        self,
        workspace_id: str,
        snapshot_id: str,
        occurrence_id: str,
        sha256: str,
        tamanho: int,
        capturado_em: str,
        criado_em: str,
    ) -> bool:
        with escrita(self._c.tx) as tx:
            return (
                tx.execute(
                    f"INSERT INTO snapshot ({_SNAPSHOT}) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",  # noqa: S608
                    (
                        workspace_id,
                        snapshot_id,
                        occurrence_id,
                        sha256,
                        tamanho,
                        capturado_em,
                        criado_em,
                    ),
                ).rowcount
                == 1
            )

    @traduzindo
    def gravar_conteudo(
        self, workspace_id: str, sha256: str, conteudo: bytes, criado_em: str
    ) -> bool:
        with escrita(self._c.snap) as snap:
            # O gatilho da 0002 recusa o INSERT sobre linha existente antes de qualquer ON CONFLICT;
            # a consulta e o INSERT ficam sob a mesma trava de escrita.
            if snap.execute(
                "SELECT 1 FROM conteudo WHERE workspace_id = ? AND sha256 = ?",
                (workspace_id, sha256),
            ).fetchone():
                return False
            if self._marca(workspace_id, sha256):
                raise ErroPersistencia("Reativação exige uma nova referência.")
            snap.execute(
                "INSERT INTO conteudo (workspace_id, sha256, tamanho, dados, criado_em) VALUES (?, ?, ?, ?, ?)",
                (
                    workspace_id,
                    sha256,
                    len(conteudo),
                    zlib.compress(conteudo),
                    criado_em,
                ),
            )
            return True

    @traduzindo
    def gravar_snapshot(
        self,
        workspace_id: str,
        snapshot_id: str,
        occurrence_id: str,
        sha256: str,
        conteudo: bytes,
        capturado_em: str,
        criado_em: str,
    ) -> bool:
        """Conteúdo e referência sob a trava de escrita do transacional, que fica segurada até o fim.

        A coleta de conteúdo sem referência (`remover_conteudo_sem_referencia`) pega a mesma
        trava antes de conferir as referências: ela não enxerga uma gravação pela metade nem
        remove o conteúdo que esta acabou de reaproveitar.

        Chave nova: se a referência falha, o transacional é desfeito e o conteúdo já confirmado
        no outro arquivo fica, sem referência até a coleta. Reativação de página vencida: a falha
        ao gravar a referência desfaz também o conteúdo e mantém o comprovante. Se só a
        confirmação do transacional falha, `transacao_unica` repõe o comprovante; fora dela
        sobram bytes sem referência confirmada, que a leitura e o backup recusam (runbook de
        restauração).
        """
        with escrita(self._c.tx) as tx:
            # Os mesmos bytes não voltam enquanto a exclusão valer (#477).
            if tx.execute(_APAGADA_A_PEDIDO, (workspace_id, sha256)).fetchone():
                raise ContatoApagado("Página apagada a pedido; nada foi gravado.")
            # Repetir a mesma ocorrência não é uma nova coleta. Não reponha os bytes
            # descartados sem uma nova referência que possa renovar o prazo.
            if self.obter_snapshot_por_chave(workspace_id, occurrence_id, sha256):
                with suppress(ConteudoVencido, ConteudoApagado):
                    self.ler_conteudo(workspace_id, sha256)
                return False

            def registrar() -> bool:
                return self.inserir_snapshot(
                    workspace_id,
                    snapshot_id,
                    occurrence_id,
                    sha256,
                    len(conteudo),
                    capturado_em,
                    criado_em,
                )

            marca = self._marca(workspace_id, sha256)
            if marca:
                if not _confere(
                    dict(_grupos(self._c.tx, workspace_id, [sha256])).get(sha256), marca
                ):
                    raise ConteudoAusente(_AUSENTE)
                with escrita(self._c.snap) as snap:
                    if self._originais is not None:
                        self._originais.setdefault((workspace_id, sha256), marca)
                    snap.execute(
                        "INSERT INTO conteudo (workspace_id,sha256,tamanho,dados,criado_em,reativado_por) VALUES (?,?,?,?,?,?)",
                        (
                            workspace_id,
                            sha256,
                            len(conteudo),
                            zlib.compress(conteudo),
                            criado_em,
                            snapshot_id,
                        ),
                    )
                    if not registrar():
                        raise ErroPersistencia("Falha na referência da reativação.")
                return True
            if (
                not self.gravar_conteudo(workspace_id, sha256, conteudo, criado_em)
                and self._ler_confirmado(workspace_id, sha256) != conteudo
            ):
                raise ConteudoAlterado(_INTEGRIDADE)
            return registrar()

    @traduzindo
    def remover_conteudo_sem_referencia(
        self, workspace_id: str, criado_antes_de: str
    ) -> Linha:
        """Remove o conteúdo do Workspace sem Snapshot que o referencie e criado antes do corte.

        A trava de escrita do transacional (a mesma da gravação) é pega antes de ler as
        referências e só é solta depois da remoção: a conferência e a decisão de apagar são
        uma coisa só. Conteúdo com data ilegível ou sem fuso nunca é removido. Tudo ou nada.
        """
        corte = datetime.fromisoformat(criado_antes_de)
        with escrita(self._c.tx) as tx:
            referenciados = {
                linha[0]
                for linha in tx.execute(
                    "SELECT DISTINCT sha256 FROM snapshot WHERE workspace_id = ?",
                    (workspace_id,),
                )
            }
            with escrita(self._c.snap) as snap:
                alvos = [
                    linha
                    for linha in snap.execute(
                        "SELECT sha256, tamanho, length(dados), criado_em FROM conteudo"
                        " WHERE workspace_id = ?",
                        (workspace_id,),
                    )
                    if linha[0] not in referenciados and _anterior(linha[3], corte)
                ]
                snap.executemany(
                    "DELETE FROM conteudo WHERE workspace_id = ? AND sha256 = ?",
                    [(workspace_id, alvo[0]) for alvo in alvos],
                )
        return {
            "removidos": len(alvos),
            "bytes": sum(alvo[1] for alvo in alvos),
            "bytes_armazenados": sum(alvo[2] for alvo in alvos),
        }

    @traduzindo
    def obter_snapshot(self, workspace_id: str, snapshot_id: str) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {_SNAPSHOT} FROM snapshot WHERE workspace_id = ? AND snapshot_id = ?",  # noqa: S608
                (workspace_id, snapshot_id),
            )
        )

    @traduzindo
    def obter_snapshot_por_chave(
        self, workspace_id: str, occurrence_id: str, sha256: str
    ) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {_SNAPSHOT} FROM snapshot WHERE workspace_id = ? AND occurrence_id = ? AND sha256 = ?",  # noqa: S608
                (workspace_id, occurrence_id, sha256),
            )
        )

    @traduzindo
    def ler_conteudo(self, workspace_id: str, sha256: str) -> bytes | None:
        dados = self._ler_confirmado(workspace_id, sha256)
        if dados is not None:
            return dados
        with escrita(self._c.tx) as tx:
            dados = self._ler_confirmado(workspace_id, sha256)
            if dados is not None:
                return dados
            marca = self._marca(workspace_id, sha256)
            grupo = dict(_grupos(tx, workspace_id, [sha256])).get(sha256)
            if marca is None or grupo is None or not _confere(grupo, marca):
                raise ConteudoAusente(_AUSENTE)
            # Quem pediu para apagar não recebe o convite de ler de novo (#477).
            if marca[3] == grupo.prova_de_exclusao(_instante(marca[2])):
                raise ConteudoApagado("O conteúdo desta página foi apagado a pedido.")
            raise ConteudoVencido("Página vencida. Faça uma nova leitura.")

    def _incoerencia(
        self, ws: str, sha: str, grupo: _Grupo, legado: bool
    ) -> ErroPersistencia | None:
        """Só leitura: o que impede o descarte desta página, sem tocar em nada."""
        try:
            dados = self._ler_confirmado(ws, sha, legado=legado)
        except (ConteudoAusente, ConteudoIlegivel, ConteudoAlterado) as erro:
            return erro
        if dados is None or len(dados) != grupo.tamanho:
            return ConteudoAlterado(_INTEGRIDADE)
        return None

    def _descartar(
        self,
        ws: str,
        sha: str,
        grupo: _Grupo,
        agora: datetime,
        prova: str,
    ) -> None:
        snap = self._c.snap
        marca = snap.execute(
            "INSERT INTO descarte_pagina (workspace_id,sha256,tamanho,ultima_coleta,descartado_em,comprovante) VALUES (?,?,?,?,?,?)",
            (
                ws,
                sha,
                grupo.tamanho,
                grupo.ultima.isoformat(),
                agora.isoformat(),
                prova,
            ),
        )
        if marca.rowcount != 1:
            raise ErroPersistencia("Não foi possível registrar o descarte.")
        if (
            snap.execute(
                "DELETE FROM conteudo WHERE workspace_id=? AND sha256=?", (ws, sha)
            ).rowcount
            != 1
        ):
            raise ConteudoAusente(_AUSENTE)

    @traduzindo
    def expirar_paginas(
        self, workspace_id: str, agora: datetime, *, simular: bool
    ) -> int:
        """Cada lote libera as duas travas. O cursor também avança na simulação.

        Uma página incoerente fica como está e não segura as outras: a falha sobe no fim.
        """
        if self._c.tx.in_transaction or self._c.snap.in_transaction:
            raise ErroPersistencia(
                "A retenção exige uma conexão sem transação em curso."
            )
        # A simulação também aceita cópias da 0002, sem a coluna de reativação.
        legado = (
            simular
            and not self._c.snap.execute(
                "SELECT 1 FROM pragma_table_info('conteudo') WHERE name='reativado_por'"
            ).fetchone()
        )
        if not simular:
            self._c.snap.execute("PRAGMA secure_delete=ON")
        total = 0
        falha: ErroPersistencia | None = None
        cursor = ""
        while True:
            with escrita(self._c.tx) as tx, escrita(self._c.snap) as snap:
                hashes = [
                    r[0]
                    for r in snap.execute(
                        "SELECT sha256 FROM conteudo WHERE workspace_id=? AND sha256>? ORDER BY sha256 LIMIT ?",
                        (workspace_id, cursor, LOTE_PAGINAS),
                    )
                ]
                if not hashes:
                    break
                for sha, grupo in _grupos(tx, workspace_id, hashes):
                    if not grupo.de_site or agora - grupo.ultima <= PRAZO_PAGINA:
                        continue
                    erro = self._incoerencia(workspace_id, sha, grupo, legado)
                    if erro:
                        falha = falha or erro
                        continue
                    if not simular:
                        prova = grupo.prova(agora)
                        self._descartar(workspace_id, sha, grupo, agora, prova)
                    total += 1
                cursor = hashes[-1]
        if falha:
            raise falha
        return total

    @traduzindo
    def listar_paginas_apagadas(self, workspace_id: str) -> frozenset[str]:
        """O SHA-256 das páginas presas por uma exclusão a pedido (#477) que ainda vale."""
        linhas = todos(
            self._c.tx.execute(
                "SELECT p.sha256 FROM exclusao_de_contato_pagina p"
                " JOIN exclusao_de_contato e USING (workspace_id, exclusao_id)"
                " WHERE e.workspace_id = ? AND e.desfeita_em IS NULL",
                (workspace_id,),
            )
        )
        return frozenset(x["sha256"] for x in linhas)

    @traduzindo
    def descartar_por_exclusao(
        self, workspace_id: str, hashes: list[str], agora: datetime
    ) -> None:
        """Apaga agora as páginas citadas, sem esperar prazo, e deixa o comprovante (#477).

        Repetível: em página já descartada, refaz o comprovante sobre as referências atuais.
        """
        self._c.snap.execute("PRAGMA secure_delete=ON")
        with escrita(self._c.tx) as tx, escrita(self._c.snap) as snap:
            grupos = dict(_grupos(tx, workspace_id, hashes))
            for sha in hashes:
                marca = self._marca(workspace_id, sha)
                presente = snap.execute(
                    "SELECT 1 FROM conteudo WHERE workspace_id=? AND sha256=?",
                    (workspace_id, sha),
                ).fetchone()
                grupo = grupos.get(sha)
                if grupo is None:
                    if marca or presente:
                        raise ConteudoAlterado(_INTEGRIDADE)
                    continue
                if presente:
                    prova = grupo.prova_de_exclusao(agora)
                    self._descartar(workspace_id, sha, grupo, agora, prova)
                elif marca:
                    snap.execute(
                        "UPDATE descarte_pagina SET comprovante=? WHERE workspace_id=? AND sha256=?",
                        (
                            grupo.prova_de_exclusao(_instante(marca[2])),
                            workspace_id,
                            sha,
                        ),
                    )

    # ------------------------------------------------------------------ observações
    @traduzindo
    def inserir_observacao(
        self, workspace_id: str, observation_id: str, dados: Linha, registrado_em: str
    ) -> bool:
        colunas = ", ".join(
            ("workspace_id", "observation_id", *_CAMPOS_DA_OBSERVACAO, "registrado_em")
        )
        valores = (
            workspace_id,
            observation_id,
            *(dados[c] for c in _CAMPOS_DA_OBSERVACAO),
            registrado_em,
        )
        marcas = ", ".join("?" * len(valores))
        with escrita(self._c.tx) as tx:
            return (
                tx.execute(
                    f"INSERT INTO field_observation ({colunas}) VALUES ({marcas}) ON CONFLICT DO NOTHING",  # noqa: S608 — colunas fixas.
                    valores,
                ).rowcount
                == 1
            )

    @traduzindo
    def obter_observacao(self, workspace_id: str, observation_id: str) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {_OBSERVACAO} FROM field_observation WHERE workspace_id = ? AND observation_id = ?",  # noqa: S608
                (workspace_id, observation_id),
            )
        )

    @traduzindo
    def listar_observacoes(self, workspace_id: str, campo: str | None) -> list[Linha]:
        filtro, parametros = (
            ("", (workspace_id,))
            if campo is None
            else (" AND campo = ?", (workspace_id, campo))
        )
        return todos(
            self._c.tx.execute(
                f"SELECT {_OBSERVACAO} FROM field_observation WHERE workspace_id = ?{filtro} ORDER BY rowid",  # noqa: S608
                parametros,
            )
        )
