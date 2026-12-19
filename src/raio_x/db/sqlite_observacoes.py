"""Adaptador SQLite da porta `raio_x.observacoes.ArmazenamentoObservacoes` (#102).

As referências (ocorrência, Snapshot, FieldObservation) ficam no arquivo transacional; o
conteúdo dos Snapshots fica no arquivo separado (ADR 0011, S1), comprimido com zlib e
endereçado por `(workspace_id, sha256)`. O SHA-256 é conferido a cada leitura. Não aplica
regra de domínio e não importa o Domínio.
"""

import hashlib
import zlib

from raio_x.db.sqlite_base import Conexoes, Linha, escrita, todos, traduzindo, um
from raio_x.erros import ErroPersistencia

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


class ObservacoesSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes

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
            return (
                snap.execute(
                    "INSERT INTO conteudo (workspace_id, sha256, tamanho, dados, criado_em) VALUES (?, ?, ?, ?, ?)"
                    " ON CONFLICT DO NOTHING",
                    (
                        workspace_id,
                        sha256,
                        len(conteudo),
                        zlib.compress(conteudo),
                        criado_em,
                    ),
                ).rowcount
                == 1
            )

    @traduzindo
    def descartar_conteudo_sem_referencia(self, workspace_id: str, sha256: str) -> None:
        """Desfaz uma gravação de conteúdo; nunca apaga conteúdo que algum Snapshot referencia."""
        referenciado = self._c.tx.execute(
            "SELECT 1 FROM snapshot WHERE workspace_id = ? AND sha256 = ? LIMIT 1",
            (workspace_id, sha256),
        ).fetchone()
        if referenciado is None:
            with escrita(self._c.snap) as snap:
                snap.execute(
                    "DELETE FROM conteudo WHERE workspace_id = ? AND sha256 = ?",
                    (workspace_id, sha256),
                )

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
        linha = um(
            self._c.snap.execute(
                "SELECT tamanho, dados FROM conteudo WHERE workspace_id = ? AND sha256 = ?",
                (workspace_id, sha256),
            )
        )
        if linha is None:
            raise ErroPersistencia(
                "O conteúdo do snapshot não foi encontrado no arquivo de snapshots."
            )
        try:
            # O limite de saída impede que um blob adulterado expanda sem controle.
            conteudo = zlib.decompressobj().decompress(
                linha["dados"], linha["tamanho"] + 1
            )
        except zlib.error:
            conteudo = b""
        if (
            len(conteudo) != linha["tamanho"]
            or hashlib.sha256(conteudo).hexdigest() != sha256
        ):
            raise ErroPersistencia(
                "Falha de integridade: o conteúdo do snapshot não confere com o SHA-256."
            )
        return conteudo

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
