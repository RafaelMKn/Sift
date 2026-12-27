"""Adaptador SQLite da porta `raio_x.ranking.ArmazenamentoRankings` (#433, migração 0015).

Toda leitura e toda chave começam por `workspace_id`. O ranking entra inteiro numa transação
`BEGIN IMMEDIATE` (`escrita`): conferir a chave da coorte e gravar é uma operação indivisível, e de
duas conexões com a mesma coorte uma grava e a outra recebe o id existente. O adaptador não importa o
Domínio: recebe e devolve linhas. Nenhuma mensagem de erro traz valor gravado.
"""

from raio_x.db.sqlite_base import Conexoes, Linha, escrita, todos, traduzindo, um
from raio_x.erros import ErroPersistencia

_DA_POLITICA = (
    "fit",
    "icp_opcional",
    "forca_da_oportunidade",
    "cobertura",
    "criado_em",
)
_DO_RESULTADO = (
    "workspace_id",
    "ranking_id",
    "oferta_id",
    "chave_da_coorte",
    "policy_id",
    "versao",
    "icp_id",
    "icp_versao",
    "icp_tem_opcional",
    "qualificacao_policy_id",
    "qualificacao_policy_versao",
    "criado_em",
    "conteudo_sha256",
)
_DO_ITEM = (
    "workspace_id",
    "ranking_id",
    "alvo_tipo",
    "alvo_id",
    "qualification_id",
    "posicao",
    "incompleto",
    "pontos",
    "nota",
    "contribuicoes",
)


def _conferir_campos(linha: Linha, campos: tuple[str, ...]) -> None:
    if set(linha) != set(campos):
        raise ErroPersistencia(
            "A linha não tem exatamente os campos do contrato; nada foi gravado."
        )


class RankingsSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes

    def _inserir(self, tabela: str, linha: Linha) -> None:
        marcas = ", ".join("?" * len(linha))
        self._c.tx.execute(
            f"INSERT INTO {tabela} ({', '.join(linha)}) VALUES ({marcas})",  # noqa: S608 — tabela e colunas fixas.
            tuple(linha.values()),
        )

    def _inserir_no_fim(self, tabela: str, workspace_id: str, linha: Linha) -> None:
        """Acrescenta com a próxima `sequencia` do Workspace. Só dentro de `escrita`."""
        ultima = self._c.tx.execute(
            f"SELECT COALESCE(MAX(sequencia), 0) FROM {tabela} WHERE workspace_id = ?",  # noqa: S608
            (workspace_id,),
        ).fetchone()[0]
        self._inserir(
            tabela, {"workspace_id": workspace_id, "sequencia": ultima + 1, **linha}
        )

    # ------------------------------------------------------------------ pesos
    @traduzindo
    def inserir_versao(
        self, workspace_id: str, policy_id: str, versao: int, dados: Linha
    ) -> bool:
        _conferir_campos(dados, _DA_POLITICA)
        chave = {
            "workspace_id": workspace_id,
            "policy_id": policy_id,
            "versao": versao,
        }
        with escrita(self._c.tx):
            if self.obter_versao(workspace_id, policy_id, versao) is not None:
                return False
            self._inserir("ranking_policy", chave | dados)
        return True

    @traduzindo
    def obter_versao(
        self, workspace_id: str, policy_id: str, versao: int
    ) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {', '.join(_DA_POLITICA)} FROM ranking_policy"  # noqa: S608
                " WHERE workspace_id = ? AND policy_id = ? AND versao = ?",
                (workspace_id, policy_id, versao),
            )
        )

    @traduzindo
    def ativar(
        self,
        workspace_id: str,
        policy_id: str,
        versao: int,
        *,
        autor: str,
        em: str,
        so_a_primeira: bool = False,
    ) -> None:
        with escrita(self._c.tx):
            ativacoes = self.listar_ativacoes(workspace_id)
            if ativacoes and (
                so_a_primeira
                or (ativacoes[-1]["policy_id"], ativacoes[-1]["versao"])
                == (policy_id, versao)
            ):
                return
            self._inserir_no_fim(
                "ranking_policy_ativacao",
                workspace_id,
                {"policy_id": policy_id, "versao": versao, "autor": autor, "em": em},
            )

    @traduzindo
    def listar_ativacoes(self, workspace_id: str) -> list[Linha]:
        return todos(
            self._c.tx.execute(
                "SELECT policy_id, versao, autor, em FROM ranking_policy_ativacao"
                " WHERE workspace_id = ? ORDER BY sequencia",
                (workspace_id,),
            )
        )

    # ------------------------------------------------------------------ ranking
    @traduzindo
    def gravar_ranking(
        self, workspace_id: str, resultado: Linha, itens: list[Linha]
    ) -> tuple[str, bool] | None:
        """`None`, sem gravar nada, se os pesos ativos já não são os do resultado."""
        _conferir_campos(resultado, _DO_RESULTADO)
        for item in itens:
            _conferir_campos(item, _DO_ITEM)
        ranking_id = resultado["ranking_id"]
        if resultado["workspace_id"] != workspace_id or any(
            (x["workspace_id"], x["ranking_id"]) != (workspace_id, ranking_id)
            for x in itens
        ):
            raise ErroPersistencia(
                "As linhas são de rankings diferentes; nada foi gravado."
            )
        oferta = resultado["oferta_id"]
        with escrita(self._c.tx) as tx:
            ativas = self.listar_ativacoes(workspace_id)
            if ativas and (ativas[-1]["policy_id"], ativas[-1]["versao"]) != (
                resultado["policy_id"],
                resultado["versao"],
            ):
                return None
            existente = tx.execute(
                "SELECT ranking_id FROM ranking_result"
                " WHERE workspace_id = ? AND oferta_id = ? AND chave_da_coorte = ?",
                (workspace_id, oferta, resultado["chave_da_coorte"]),
            ).fetchone()
            if existente is None:
                for item in itens:
                    self._inserir("ranking_item", item)
                self._inserir("ranking_result", resultado)
            else:
                ranking_id = existente[0]
            if self.listar_rankings(workspace_id, oferta)[-1:] != [ranking_id]:
                self._inserir_no_fim(
                    "ranking_vigencia",
                    workspace_id,
                    {"ranking_id": ranking_id, "em": resultado["criado_em"]},
                )
        return str(ranking_id), existente is None

    @traduzindo
    def obter_ranking(
        self, workspace_id: str, ranking_id: str
    ) -> tuple[Linha, list[Linha]] | None:
        chave = (workspace_id, ranking_id)
        resultado = um(
            self._c.tx.execute(
                f"SELECT {', '.join(_DO_RESULTADO)} FROM ranking_result"  # noqa: S608
                " WHERE workspace_id = ? AND ranking_id = ?",
                chave,
            )
        )
        if resultado is None:
            return None
        itens = todos(
            self._c.tx.execute(
                f"SELECT {', '.join(_DO_ITEM)} FROM ranking_item"  # noqa: S608
                " WHERE workspace_id = ? AND ranking_id = ?",
                chave,
            )
        )
        return resultado, itens

    @traduzindo
    def listar_rankings(self, workspace_id: str, oferta_id: str) -> list[str]:
        cursor = self._c.tx.execute(
            "SELECT ranking_id FROM ranking_result"
            " JOIN ranking_vigencia USING (workspace_id, ranking_id)"
            " WHERE workspace_id = ? AND oferta_id = ?"
            " GROUP BY ranking_id ORDER BY MAX(sequencia)",
            (workspace_id, oferta_id),
        )
        return [str(linha[0]) for linha in cursor.fetchall()]
