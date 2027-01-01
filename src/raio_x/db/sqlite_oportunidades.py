"""Adaptador SQLite da porta `raio_x.oportunidades.ArmazenamentoOportunidades` (#315, migrações 0012 e 0022).

Toda leitura e toda chave começam por `workspace_id`. A análise entra inteira numa transação
`BEGIN IMMEDIATE` (`escrita`), e conferir a chave e gravar é uma operação indivisível: de duas
conexões com a mesma entrada, uma grava e a outra recebe o id existente. A conferência vem antes do
INSERT porque os gatilhos recusam a linha repetida, e o `ON CONFLICT DO NOTHING` não os evita.
O adaptador não importa o Domínio: recebe e devolve linhas. Nenhuma mensagem de erro traz valor gravado.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from raio_x.db.sqlite_base import Conexoes, Linha, escrita, todos, traduzindo, um
from raio_x.erros import ErroPersistencia

_CHAVE = ("workspace_id", "oportunidade_id")
# Tabela -> colunas depois da chave da análise, na ordem de gravação (a das referências).
_TABELAS: dict[str, tuple[str, ...]] = {
    "oportunidade": (
        "alvo_tipo",
        "alvo_id",
        "oferta_id",
        "oferta_sha256",
        "chave_de_entrada",
        "chave_da_ia",
        "versao_regras",
        "estado",
        "motivos",
        "criada_em",
        "conteudo_sha256",
    ),
    "oportunidade_fit": ("estado", "nota", "chave_do_fit", "codigo"),
    "oportunidade_fit_evidencia": ("evidence_id",),
    "oportunidade_fit_criterio": ("posicao", "criterio", "situacao", "evidence_id"),
    "oportunidade_proposicao": ("codigo", "hipotese", "pergunta", "condicoes"),
    "oportunidade_claim": ("claim_id", "papel", "marca", "motivo", "citado"),
    "oportunidade_claim_evidencia": ("claim_id", "evidence_id"),
    "oportunidade_contraindicacao": ("posicao", "descricao"),
    "oportunidade_contraindicacao_claim": ("posicao", "claim_id"),
}
_VERSAO = ("autor", "motivo", "texto_da_pessoa", "em", "conteudo_sha256")
_SEM_IA = "sem_ia"
_UNICA = ("alvo_tipo", "alvo_id", "oferta_id", "chave_de_entrada", "chave_da_ia")

# A última vigência de cada análise; a maior de um alvo e oferta é a da vigente.
_ORDEM = (
    "SELECT workspace_id, oportunidade_id, MAX(sequencia) AS sequencia"
    " FROM oportunidade_vigencia WHERE workspace_id = ? GROUP BY oportunidade_id"
)


def _conferir_campos(dados: Linha, campos: tuple[str, ...]) -> None:
    if set(dados) != set(campos):
        raise ErroPersistencia(
            "A linha não tem exatamente os campos do contrato; nada foi gravado."
        )


@contextmanager
def _tudo_ou_nada(tx: sqlite3.Connection) -> Iterator[None]:
    """Desfaz só esta gravação se ela falhar dentro de uma transação maior, que pode ser confirmada."""
    tx.execute("SAVEPOINT sift_oportunidade")
    try:
        yield
    except BaseException:
        if tx.in_transaction:
            tx.execute("ROLLBACK TO sift_oportunidade")
            tx.execute("RELEASE sift_oportunidade")
        raise
    tx.execute("RELEASE sift_oportunidade")


class OportunidadesSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes

    def _inserir(self, tabela: str, linha: Linha) -> None:
        marcas = ", ".join("?" * len(linha))
        self._c.tx.execute(
            f"INSERT INTO {tabela} ({', '.join(linha)}) VALUES ({marcas})",  # noqa: S608 — tabela e colunas fixas.
            tuple(linha.values()),
        )

    def _inserir_partes(self, workspace_id: str, linhas: dict[str, list[Linha]]) -> str:
        oportunidade_id = str(linhas["oportunidade"][0]["oportunidade_id"])
        chave = dict(zip(_CHAVE, (workspace_id, oportunidade_id), strict=True))
        for tabela, campos in _TABELAS.items():
            for linha in linhas[tabela]:
                _conferir_campos(linha, (*_CHAVE, *campos))
                if any(linha[c] != v for c, v in chave.items()):
                    raise ErroPersistencia(
                        "As linhas são de análises diferentes; nada foi gravado."
                    )
                self._inserir(tabela, linha)
        return oportunidade_id

    @traduzindo
    def gravar_analise(
        self, workspace_id: str, linhas: dict[str, list[Linha]], em: str
    ) -> tuple[str, bool]:
        if set(linhas) != set(_TABELAS) or len(linhas["oportunidade"]) != 1:
            raise ErroPersistencia(
                "As linhas não formam uma análise; nada foi gravado."
            )
        nova = linhas["oportunidade"][0]
        with escrita(self._c.tx) as tx, _tudo_ou_nada(tx):
            existente = self.buscar_analise(workspace_id, nova)
            oportunidade_id = existente or self._inserir_partes(workspace_id, linhas)
            if existente is None or self._passa_a_frente(existente, nova):
                self._por_em_vigor(workspace_id, oportunidade_id, em)
        return oportunidade_id, existente is None

    @traduzindo
    def buscar_analise(self, workspace_id: str, cabeca: Linha) -> str | None:
        # Com `sem_ia`, servem todas as análises da entrada: primeiro a última com IA.
        linha = um(
            self._c.tx.execute(
                f"SELECT oportunidade_id FROM oportunidade JOIN ({_ORDEM}) USING (workspace_id, oportunidade_id)"  # noqa: S608
                " WHERE alvo_tipo = ? AND alvo_id = ? AND oferta_id = ? AND chave_de_entrada = ?"
                f" AND ? IN (chave_da_ia, '{_SEM_IA}')"
                f" ORDER BY chave_da_ia = '{_SEM_IA}', sequencia DESC LIMIT 1",
                (workspace_id, *(cabeca.get(c) for c in _UNICA)),
            )
        )
        return None if linha is None else str(linha["oportunidade_id"])

    def _passa_a_frente(self, oportunidade_id: str, nova: Linha) -> bool:
        """A análise repetida volta a valer se a vigente é de outra entrada ou é a sem IA desta."""
        vigente = um(
            self._c.tx.execute(
                f"SELECT oportunidade_id, chave_de_entrada, chave_da_ia FROM oportunidade JOIN ({_ORDEM})"  # noqa: S608
                " USING (workspace_id, oportunidade_id) WHERE alvo_tipo = ? AND alvo_id = ? AND oferta_id = ?"
                " ORDER BY sequencia DESC LIMIT 1",
                [
                    nova[c]
                    for c in ("workspace_id", "alvo_tipo", "alvo_id", "oferta_id")
                ],
            )
        )
        if vigente is None or vigente["chave_de_entrada"] != nova["chave_de_entrada"]:
            return True
        return bool(
            vigente["chave_da_ia"] == _SEM_IA
            and vigente["oportunidade_id"] != oportunidade_id
        )

    def _por_em_vigor(self, workspace_id: str, oportunidade_id: str, em: str) -> None:
        self._c.tx.execute(
            "INSERT INTO oportunidade_vigencia (workspace_id, sequencia, oportunidade_id, em)"
            " SELECT ?, COALESCE(MAX(sequencia), 0) + 1, ?, ? FROM oportunidade_vigencia"
            " WHERE workspace_id = ?",
            (workspace_id, oportunidade_id, em, workspace_id),
        )

    @traduzindo
    def obter_analise(
        self, workspace_id: str, oportunidade_id: str
    ) -> dict[str, list[Linha]] | None:
        linhas = {
            tabela: todos(
                self._c.tx.execute(
                    f"SELECT {', '.join((*_CHAVE, *campos))} FROM {tabela}"  # noqa: S608
                    " WHERE workspace_id = ? AND oportunidade_id = ?",
                    (workspace_id, oportunidade_id),
                )
            )
            for tabela, campos in _TABELAS.items()
        }
        return linhas if linhas["oportunidade"] else None

    @traduzindo
    def listar_analises(
        self, workspace_id: str, alvo_tipo: str, alvo_id: str, oferta_id: str
    ) -> list[str]:
        cursor = self._c.tx.execute(
            f"SELECT oportunidade_id FROM oportunidade JOIN ({_ORDEM}) USING (workspace_id, oportunidade_id)"  # noqa: S608
            " WHERE alvo_tipo = ? AND alvo_id = ? AND oferta_id = ? ORDER BY sequencia",
            (workspace_id, alvo_tipo, alvo_id, oferta_id),
        )
        return [str(linha[0]) for linha in cursor.fetchall()]

    @traduzindo
    def listar_vigentes(self, workspace_id: str) -> list[Linha]:
        # Com MAX, o SQLite tira as outras colunas da mesma linha da maior sequência.
        return todos(
            self._c.tx.execute(
                "SELECT oportunidade_id, alvo_tipo, alvo_id, oferta_id, oferta_sha256, MAX(sequencia) AS sequencia"  # noqa: S608
                f" FROM oportunidade JOIN ({_ORDEM}) USING (workspace_id, oportunidade_id)"
                " GROUP BY alvo_tipo, alvo_id, oferta_id ORDER BY alvo_tipo, alvo_id, oferta_id",
                (workspace_id,),
            )
        )

    @traduzindo
    def inserir_versao(
        self, workspace_id: str, oportunidade_id: str, versao: int, dados: Linha
    ) -> bool:
        _conferir_campos(dados, _VERSAO)
        with escrita(self._c.tx) as tx:
            repetida = tx.execute(
                "SELECT 1 FROM briefing_versao WHERE workspace_id = ? AND oportunidade_id = ? AND versao = ?",
                (workspace_id, oportunidade_id, versao),
            ).fetchone()
            if repetida:
                return False
            self._inserir(
                "briefing_versao",
                {
                    "workspace_id": workspace_id,
                    "oportunidade_id": oportunidade_id,
                    "versao": versao,
                    **dados,
                },
            )
        return True

    @traduzindo
    def listar_versoes(self, workspace_id: str, oportunidade_id: str) -> list[Linha]:
        return todos(
            self._c.tx.execute(
                f"SELECT {', '.join((*_CHAVE, 'versao', *_VERSAO))} FROM briefing_versao"  # noqa: S608
                " WHERE workspace_id = ? AND oportunidade_id = ? ORDER BY versao",
                (workspace_id, oportunidade_id),
            )
        )
