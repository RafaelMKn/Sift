"""Adaptador SQLite da porta `raio_x.evidencias.ArmazenamentoEvidencias` (#217, migração 0007).

Toda leitura e toda chave começam por `workspace_id`: ler com o Workspace de outro devolve vazio.
Cada `inserir_*` é um `INSERT ... ON CONFLICT DO NOTHING` sob `BEGIN IMMEDIATE` (`escrita`), então
conferir a chave e gravar a linha é uma operação indivisível do banco: de duas gravações da mesma
chave, em threads ou em processos, uma devolve `True` e a outra `False`, e toda confirmação fica
guardada (L-105). Dentro de `ArmazenamentoSqlite.transacao_unica()` a escrita se junta à transação
aberta. O adaptador não decide nada de domínio e não importa o Domínio: recebe e devolve linhas
(`dict`). O banco é a última barreira: chaves estrangeiras, domínios fechados, fonte restrita sem
payload (L-103) e tabelas só de acréscimo são restrições e gatilhos da migração. Uma linha com
campos a mais ou a menos que o contrato é recusada antes de gravar, nunca descartada em silêncio.
Nenhuma mensagem de erro traz caminho nem valor gravado.
"""

from collections.abc import Mapping
from typing import Any

from raio_x.db.sqlite_base import Conexoes, Linha, escrita, todos, traduzindo, um
from raio_x.db.sqlite_chaves import ChavesDeMarcaSqlite
from raio_x.erros import ErroPersistencia

_CLAIM_DADOS = ("alvo_tipo", "alvo_id", "campo", "valor", "dimensao", "natureza")
_EVIDENCIA_DADOS = (
    "snapshot_id",
    "observation_id",
    "url_origem",
    "coletada_em",
    "tipo",
    "trecho",
    "trecho_sha256",
    "restrita",
)
_REF_DADOS = ("relevancia", "metodo", "valor_evidenciado", "valor_sha256")
_REVISAO_DADOS = ("revisor", "motivo", "valor_corrigido", "revisado_em")

_CLAIM = ", ".join(("workspace_id", "claim_id", *_CLAIM_DADOS, "criado_em"))
_EVIDENCIA = ", ".join(("workspace_id", "evidence_id", *_EVIDENCIA_DADOS, "criado_em"))
_REF = ", ".join(("workspace_id", "claim_id", "evidence_id", *_REF_DADOS, "criado_em"))
_REVISAO = ", ".join(("workspace_id", "claim_id", "versao", *_REVISAO_DADOS))


def _valores(dados: Mapping[str, Any], campos: tuple[str, ...]) -> tuple[Any, ...]:
    """Os valores na ordem das colunas; campo a mais ou a menos que o contrato é recusado."""
    if set(dados) != set(campos):
        raise ErroPersistencia(
            "A linha não tem exatamente os campos do contrato; nada foi gravado."
        )
    return tuple(dados[c] for c in campos)


def _inserir(tabela: str, colunas: str, valores: tuple[Any, ...], tx: Any) -> bool:
    marcas = ", ".join("?" * len(valores))
    return bool(
        tx.execute(
            f"INSERT INTO {tabela} ({colunas}) VALUES ({marcas}) ON CONFLICT DO NOTHING",  # noqa: S608 — tabela e colunas fixas.
            valores,
        ).rowcount
        == 1
    )


def _evidencia(linha: Linha | None) -> Linha | None:
    """`restrita` volta como `bool`, como no armazenamento em memória."""
    if linha is not None:
        linha["restrita"] = bool(linha["restrita"])
    return linha


class EvidenciasSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes

    # ------------------------------------------------------------------ Claim
    @traduzindo
    def inserir_claim(
        self, workspace_id: str, claim_id: str, dados: Linha, criado_em: str
    ) -> bool:
        valores = (workspace_id, claim_id, *_valores(dados, _CLAIM_DADOS), criado_em)
        with escrita(self._c.tx) as tx:
            return _inserir("claim", _CLAIM, valores, tx)

    @traduzindo
    def obter_claim(self, workspace_id: str, claim_id: str) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {_CLAIM} FROM claim WHERE workspace_id = ? AND claim_id = ?",  # noqa: S608
                (workspace_id, claim_id),
            )
        )

    @traduzindo
    def listar_claims_do_alvo(
        self, workspace_id: str, alvo_tipo: str, alvo_id: str
    ) -> list[Linha]:
        return todos(
            self._c.tx.execute(
                f"SELECT {_CLAIM} FROM claim WHERE workspace_id = ? AND alvo_tipo = ?"  # noqa: S608
                " AND alvo_id = ? ORDER BY rowid",
                (workspace_id, alvo_tipo, alvo_id),
            )
        )

    # ------------------------------------------------------------------ Evidence
    @traduzindo
    def inserir_evidencia(
        self, workspace_id: str, evidence_id: str, dados: Linha, criado_em: str
    ) -> bool:
        _valores(dados, _EVIDENCIA_DADOS)  # recusa campo a mais ou a menos
        if type(dados["restrita"]) is not bool:
            raise ErroPersistencia("O campo restrita precisa ser verdadeiro ou falso.")
        valores = (
            workspace_id,
            evidence_id,
            *_valores({**dados, "restrita": int(dados["restrita"])}, _EVIDENCIA_DADOS),
            criado_em,
        )
        with escrita(self._c.tx) as tx:
            return _inserir("claim_evidence", _EVIDENCIA, valores, tx)

    @traduzindo
    def obter_evidencia(self, workspace_id: str, evidence_id: str) -> Linha | None:
        return _evidencia(
            um(
                self._c.tx.execute(
                    f"SELECT {_EVIDENCIA} FROM claim_evidence WHERE workspace_id = ? AND evidence_id = ?",  # noqa: S608
                    (workspace_id, evidence_id),
                )
            )
        )

    # ------------------------------------------------------------------ EvidenceRef
    @traduzindo
    def inserir_ref(
        self,
        workspace_id: str,
        claim_id: str,
        evidence_id: str,
        dados: Linha,
        criado_em: str,
    ) -> bool:
        valores = (
            workspace_id,
            claim_id,
            evidence_id,
            *_valores(dados, _REF_DADOS),
            criado_em,
        )
        with escrita(self._c.tx) as tx:
            return _inserir("claim_evidence_ref", _REF, valores, tx)

    @traduzindo
    def listar_refs(self, workspace_id: str, claim_id: str) -> list[Linha]:
        return todos(
            self._c.tx.execute(
                f"SELECT {_REF} FROM claim_evidence_ref WHERE workspace_id = ? AND claim_id = ?"  # noqa: S608
                " ORDER BY rowid",
                (workspace_id, claim_id),
            )
        )

    # ------------------------------------------------------------------ Revisao
    @traduzindo
    def inserir_revisao(
        self, workspace_id: str, claim_id: str, versao: int, dados: Linha
    ) -> bool:
        valores = (workspace_id, claim_id, versao, *_valores(dados, _REVISAO_DADOS))
        with escrita(self._c.tx) as tx:
            return _inserir("claim_revision", _REVISAO, valores, tx)

    @traduzindo
    def listar_revisoes(self, workspace_id: str, claim_id: str) -> list[Linha]:
        return todos(
            self._c.tx.execute(
                f"SELECT {_REVISAO} FROM claim_revision WHERE workspace_id = ? AND claim_id = ?"  # noqa: S608
                " ORDER BY versao",
                (workspace_id, claim_id),
            )
        )

    # ------------------------------------------------------------------ Exclusão (#477)
    @traduzindo
    def listar_alvos_apagados(self, workspace_id: str) -> frozenset[tuple[str, str]]:
        linhas = todos(
            self._c.tx.execute(
                "SELECT alvo_tipo, alvo_id FROM exclusao_de_contato"
                " WHERE workspace_id = ? AND desfeita_em IS NULL",
                (workspace_id,),
            )
        )
        return frozenset((x["alvo_tipo"], x["alvo_id"]) for x in linhas)

    def chave_do_alvo(self, workspace_id: str, alvo_tipo: str, alvo_id: str) -> bytes:
        return ChavesDeMarcaSqlite(self._c).obter_ou_criar(
            workspace_id, alvo_tipo, alvo_id
        )
