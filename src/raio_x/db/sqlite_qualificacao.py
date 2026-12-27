"""Adaptador SQLite da porta `raio_x.qualificacao.ArmazenamentoQualificacoes` (#319, migração 0013).

Toda leitura e toda chave começam por `workspace_id`. A qualificação entra inteira numa transação
`BEGIN IMMEDIATE` (`escrita`), e conferir a chave e gravar é uma operação indivisível: de duas
conexões com a mesma entrada, uma grava e a outra recebe o id existente. A conferência vem antes do
INSERT porque os gatilhos recusam a linha repetida, e o `ON CONFLICT DO NOTHING` não os evita.
O adaptador não importa o Domínio: recebe e devolve linhas. Nenhuma mensagem de erro traz valor gravado.
"""

from raio_x.db.sqlite_base import Conexoes, Linha, escrita, todos, traduzindo, um
from raio_x.erros import ErroPersistencia

# O que tem versão -> tabela, coluna do id e as demais colunas.
_VERSOES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "icp": (
        "icp",
        "icp_id",
        ("obrigatorios", "impeditivos", "opcionais", "criado_em"),
    ),
    "politica": (
        "qualification_policy",
        "policy_id",
        ("limiar_de_fit", "criado_em"),
    ),
}
# Tabela -> colunas, na ordem de gravação: a linha de `qualification` fecha os gates.
_TABELAS: dict[str, tuple[str, ...]] = {
    "gate_result": (
        "workspace_id",
        "gate_result_id",
        "qualification_id",
        "gate",
        "resultado",
        "codigo",
    ),
    "gate_result_claim": ("workspace_id", "gate_result_id", "claim_id", "marca"),
    "gate_result_evidencia": ("workspace_id", "gate_result_id", "evidence_id", "marca"),
    "qualification": (
        "workspace_id",
        "qualification_id",
        "alvo_tipo",
        "alvo_id",
        "oferta_id",
        "icp_id",
        "icp_versao",
        "policy_id",
        "policy_versao",
        "chave_da_entrada",
        "estado",
        "criada_em",
        "valida_ate",
        "conteudo_sha256",
    ),
}
_UNIDADE = ("alvo_tipo", "alvo_id", "oferta_id")
_UNICA = (*_UNIDADE, "policy_id", "policy_versao", "chave_da_entrada")
_DOS_GATES = (
    " WHERE workspace_id = ? AND gate_result_id IN"
    " (SELECT gate_result_id FROM gate_result WHERE workspace_id = ? AND qualification_id = ?)"
)


def _conferir_campos(linha: Linha, campos: tuple[str, ...]) -> None:
    if set(linha) != set(campos):
        raise ErroPersistencia(
            "A linha não tem exatamente os campos do contrato; nada foi gravado."
        )


def _conferir_partes(workspace_id: str, linhas: dict[str, list[Linha]]) -> Linha:
    """As linhas são de uma qualificação só, do Workspace. Devolve a de `qualification`."""
    if set(linhas) != set(_TABELAS) or len(linhas["qualification"]) != 1:
        raise ErroPersistencia(
            "As linhas não formam uma qualificação; nada foi gravado."
        )
    for tabela, campos in _TABELAS.items():
        for linha in linhas[tabela]:
            _conferir_campos(linha, campos)
    (nova,) = linhas["qualification"]
    gates = {g["gate_result_id"] for g in linhas["gate_result"]}
    citados = [*linhas["gate_result_claim"], *linhas["gate_result_evidencia"]]
    if (
        any(
            x["workspace_id"] != workspace_id
            for lista in linhas.values()
            for x in lista
        )
        or any(
            g["qualification_id"] != nova["qualification_id"]
            for g in linhas["gate_result"]
        )
        or any(c["gate_result_id"] not in gates for c in citados)
    ):
        raise ErroPersistencia(
            "As linhas são de qualificações diferentes; nada foi gravado."
        )
    return nova


class QualificacoesSqlite:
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

    # ------------------------------------------------------------------ ICP e política
    @traduzindo
    def inserir_versao(
        self, workspace_id: str, tipo: str, id_: str, versao: int, dados: Linha
    ) -> bool:
        tabela, coluna, campos = _VERSOES[tipo]
        _conferir_campos(dados, campos)
        chave = {"workspace_id": workspace_id, coluna: id_, "versao": versao}
        with escrita(self._c.tx):
            if self.obter_versao(workspace_id, tipo, id_, versao) is not None:
                return False
            self._inserir(tabela, chave | dados)
        return True

    @traduzindo
    def obter_versao(
        self, workspace_id: str, tipo: str, id_: str, versao: int
    ) -> Linha | None:
        tabela, coluna, campos = _VERSOES[tipo]
        return um(
            self._c.tx.execute(
                f"SELECT {coluna} AS id, versao, {', '.join(campos)} FROM {tabela}"  # noqa: S608
                f" WHERE workspace_id = ? AND {coluna} = ? AND versao = ?",
                (workspace_id, id_, versao),
            )
        )

    @traduzindo
    def ativar(
        self,
        workspace_id: str,
        tipo: str,
        id_: str,
        versao: int,
        *,
        autor: str,
        em: str,
    ) -> None:
        tabela, coluna, _ = _VERSOES[tipo]
        with escrita(self._c.tx):
            ativacoes = self.listar_ativacoes(workspace_id, tipo)
            if ativacoes and (ativacoes[-1]["id"], ativacoes[-1]["versao"]) == (
                id_,
                versao,
            ):
                return
            self._inserir_no_fim(
                f"{tabela}_ativacao",
                workspace_id,
                {coluna: id_, "versao": versao, "autor": autor, "em": em},
            )

    @traduzindo
    def listar_ativacoes(self, workspace_id: str, tipo: str) -> list[Linha]:
        tabela, coluna, _ = _VERSOES[tipo]
        return todos(
            self._c.tx.execute(
                f"SELECT {coluna} AS id, versao, autor, em FROM {tabela}_ativacao"  # noqa: S608
                " WHERE workspace_id = ? ORDER BY sequencia",
                (workspace_id,),
            )
        )

    # ------------------------------------------------------------------ qualificação
    @traduzindo
    def gravar_qualificacao(
        self,
        workspace_id: str,
        linhas: dict[str, list[Linha]],
        *,
        investigation_run_id: str,
        em: str,
    ) -> tuple[str, bool]:
        nova = _conferir_partes(workspace_id, linhas)
        with escrita(self._c.tx) as tx:
            condicao = " AND ".join(f"{c} = ?" for c in _UNICA)
            existente = tx.execute(
                f"SELECT qualification_id FROM qualification WHERE workspace_id = ? AND {condicao}",  # noqa: S608
                (workspace_id, *(nova[c] for c in _UNICA)),
            ).fetchone()
            if existente is None:
                for tabela in _TABELAS:
                    for linha in linhas[tabela]:
                        self._inserir(tabela, linha)
            qualification_id = str(
                nova["qualification_id"] if existente is None else existente[0]
            )
            da_unidade = self.listar_qualificacoes(
                workspace_id, *(nova[c] for c in _UNIDADE)
            )
            if da_unidade[-1:] != [qualification_id]:
                self._inserir_no_fim(
                    "qualification_vigencia",
                    workspace_id,
                    {"qualification_id": qualification_id, "em": em},
                )
            self._ligar(workspace_id, investigation_run_id, qualification_id, em)
        return qualification_id, existente is None

    def _ligar(
        self,
        workspace_id: str,
        investigation_run_id: str,
        qualification_id: str,
        em: str,
    ) -> None:
        ligada = self._c.tx.execute(
            "SELECT 1 FROM qualification_execucao"
            " WHERE workspace_id = ? AND investigation_run_id = ? AND qualification_id = ?",
            (workspace_id, investigation_run_id, qualification_id),
        ).fetchone()
        if ligada is None:
            self._inserir(
                "qualification_execucao",
                {
                    "workspace_id": workspace_id,
                    "investigation_run_id": investigation_run_id,
                    "qualification_id": qualification_id,
                    "em": em,
                },
            )

    @traduzindo
    def obter_qualificacao(
        self, workspace_id: str, qualification_id: str
    ) -> dict[str, list[Linha]] | None:
        chave = (workspace_id, qualification_id)
        filtros = {
            tabela: (" WHERE workspace_id = ? AND qualification_id = ?", chave)
            if "qualification_id" in campos
            else (_DOS_GATES, (workspace_id, *chave))
            for tabela, campos in _TABELAS.items()
        }
        linhas = {
            tabela: todos(
                self._c.tx.execute(
                    f"SELECT {', '.join(_TABELAS[tabela])} FROM {tabela}{filtro}",  # noqa: S608
                    valores,
                )
            )
            for tabela, (filtro, valores) in filtros.items()
        }
        return linhas if linhas["qualification"] else None

    @traduzindo
    def listar_qualificacoes(
        self, workspace_id: str, alvo_tipo: str, alvo_id: str, oferta_id: str
    ) -> list[str]:
        cursor = self._c.tx.execute(
            "SELECT qualification_id FROM qualification"
            " JOIN qualification_vigencia USING (workspace_id, qualification_id)"
            " WHERE workspace_id = ? AND alvo_tipo = ? AND alvo_id = ? AND oferta_id = ?"
            " GROUP BY qualification_id ORDER BY MAX(sequencia)",
            (workspace_id, alvo_tipo, alvo_id, oferta_id),
        )
        return [str(linha[0]) for linha in cursor.fetchall()]

    @traduzindo
    def listar_vigentes(
        self, workspace_id: str, prospecting_run_id: str
    ) -> list[str] | None:
        chave = (workspace_id, prospecting_run_id)
        existe = self._c.tx.execute(
            "SELECT 1 FROM prospecting_run WHERE workspace_id = ? AND prospecting_run_id = ?",
            chave,
        ).fetchone()
        if existe is None:
            return None
        # Com MAX, o SQLite tira as outras colunas da mesma linha da maior sequência.
        cursor = self._c.tx.execute(
            "WITH vigente AS ("
            " SELECT alvo_tipo, alvo_id, oferta_id, qualification_id, MAX(sequencia)"
            " FROM qualification JOIN qualification_vigencia USING (workspace_id, qualification_id)"
            " WHERE workspace_id = ? GROUP BY alvo_tipo, alvo_id, oferta_id"
            "), da_prospeccao AS ("
            " SELECT DISTINCT alvo_tipo, alvo_id, oferta_id FROM investigation_run"
            " JOIN qualification_execucao USING (workspace_id, investigation_run_id)"
            " JOIN qualification USING (workspace_id, qualification_id)"
            " WHERE workspace_id = ? AND prospecting_run_id = ?"
            ") SELECT qualification_id FROM vigente"
            " JOIN da_prospeccao USING (alvo_tipo, alvo_id, oferta_id)"
            " ORDER BY alvo_tipo, alvo_id, oferta_id",
            (workspace_id, *chave),
        )
        return [str(linha[0]) for linha in cursor.fetchall()]

    @traduzindo
    def listar_alvos_da_prospeccao(
        self, workspace_id: str, prospecting_run_id: str
    ) -> list[tuple[str, str]]:
        """Os alvos que a prospecção qualificou, para a leitura em lote (#471)."""
        cursor = self._c.tx.execute(
            "SELECT DISTINCT alvo_tipo, alvo_id FROM investigation_run"
            " JOIN qualification_execucao USING (workspace_id, investigation_run_id)"
            " JOIN qualification USING (workspace_id, qualification_id)"
            " WHERE workspace_id = ? AND prospecting_run_id = ?"
            " ORDER BY alvo_tipo, alvo_id",
            (workspace_id, prospecting_run_id),
        )
        return [(str(x[0]), str(x[1])) for x in cursor.fetchall()]

    @traduzindo
    def listar_alvos_da_oferta(
        self, workspace_id: str, oferta_id: str
    ) -> list[tuple[str, str]]:
        """Os alvos com alguma qualificação gravada para a oferta, em ordem estável."""
        cursor = self._c.tx.execute(
            "SELECT DISTINCT alvo_tipo, alvo_id FROM qualification"
            " WHERE workspace_id = ? AND oferta_id = ? ORDER BY alvo_tipo, alvo_id",
            (workspace_id, oferta_id),
        )
        return [(str(x[0]), str(x[1])) for x in cursor.fetchall()]
