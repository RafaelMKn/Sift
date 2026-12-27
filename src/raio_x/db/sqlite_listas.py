"""Adaptador SQLite da porta `raio_x.listas.armazenamento.ArmazenamentoListas` (#320, migração 0014).

Toda leitura e toda chave começam por `workspace_id`. `escrevendo` é `BEGIN IMMEDIATE`: de duas
conexões que conferem e gravam a mesma chave, a segunda só confere depois da primeira confirmar.
`lendo` é uma transação de leitura, para a lista, os bloqueios e a qualificação virem do mesmo
estado. O adaptador não importa o Domínio. Nenhuma mensagem de erro traz valor gravado.
"""

import json
import sqlite3
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager

from raio_x.db.sqlite_base import (
    Conexoes,
    Linha,
    escrita,
    todos,
    traduzindo,
    traduzir_erro,
    um,
)
from raio_x.db.sqlite_empresas import (
    _COMPANY_DO_ALVO,
    _UNIDADE_DO_ALVO,
    POLITICA_DA_MIGRACAO,
    EmpresasSqlite,
)
from raio_x.erros import ErroPersistencia

# Tabela -> colunas que quem grava informa, fora `workspace_id`.
_CAMPOS: dict[str, tuple[str, ...]] = {
    "lead_list": ("list_id", "oferta_id", "nome", "criada_em"),
    "list_membership": (
        "membership_id",
        "list_id",
        "alvo_tipo",
        "alvo_id",
        "oferta_id",
        "escopo",
    ),
    "delivery_history": (
        "alvo_tipo",
        "alvo_id",
        "oferta_id",
        "escopo",
        "entregue_em",
    ),
    "contact_block": (
        "bloqueio_id",
        "tipo",
        "valor",
        "motivo",
        "criado_em",
        "criado_por",
    ),
}
_PRESENTE = (
    "(SELECT e.presente FROM list_membership_evento AS e"
    " WHERE e.workspace_id = m.workspace_id AND e.membership_id = m.membership_id"
    " ORDER BY e.sequencia DESC LIMIT 1)"
)
_POSICAO = "(m.alvo_tipo, m.alvo_id, m.escopo)"
# O valor original de cada Claim e o da última correção; a correção não libera um bloqueado.
_CONTATOS_DOS_ALVOS = """
WITH alvo AS (
    SELECT json_extract(value, '$[0]') AS tipo, json_extract(value, '$[1]') AS id
    FROM json_each(:alvos)
), claim_do_alvo AS (
    SELECT c.claim_id, c.alvo_tipo, c.alvo_id, c.campo, c.valor
    FROM alvo a
    JOIN claim c ON c.workspace_id = :ws AND c.alvo_tipo = a.tipo AND c.alvo_id = a.id
     AND c.campo IN ('telefone', 'email')
)
SELECT alvo_tipo, alvo_id, campo, valor FROM claim_do_alvo
UNION
SELECT k.alvo_tipo, k.alvo_id, k.campo, r.valor_corrigido
FROM claim_do_alvo k
JOIN claim_revision r ON r.workspace_id = :ws AND r.claim_id = k.claim_id
WHERE r.versao = (SELECT MAX(u.versao) FROM claim_revision u
                  WHERE u.workspace_id = :ws AND u.claim_id = k.claim_id)"""
# Os domínios das Companies, pelos mesmos caminhos dos recursos da base de empresas.
_DOMINIOS_DAS_COMPANIES = f"""
WITH ocorrencia AS (
    SELECT {_COMPANY_DO_ALVO.format(t="o")} AS company_id, o.occurrence_id
    FROM field_observation o {_UNIDADE_DO_ALVO.format(t="o")}
    WHERE o.workspace_id = :ws AND o.alvo_tipo IS NOT NULL
      AND {_COMPANY_DO_ALVO.format(t="o")} IN (SELECT value FROM json_each(:companies))
    UNION
    SELECT m.company_id, s.occurrence_id
    FROM migracao_lead m
    JOIN source_occurrence s ON s.workspace_id = m.workspace_id
     AND s.referencia_de_origem = m.origem || '/' || m.id_legado
     AND s.politica_fonte = :politica_da_migracao
    WHERE m.workspace_id = :ws AND m.company_id IN (SELECT value FROM json_each(:companies))
)
SELECT DISTINCT ocorrencia.company_id, s.recurso_valor AS valor
FROM ocorrencia
JOIN source_occurrence s ON s.workspace_id = :ws AND s.occurrence_id = ocorrencia.occurrence_id
WHERE s.recurso_tipo = 'dominio'"""  # noqa: S608 — só constantes.


def _filtro_da_posicao(
    posicao: tuple[str, str, str] | None, comparacao: str = "="
) -> tuple[str, tuple[str, ...]]:
    if posicao is None:
        return "", ()
    return f" AND {_POSICAO} {comparacao} (?, ?, ?)", posicao


class ListasSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes

    @contextmanager
    def lendo(self) -> Iterator[None]:
        conexao = self._c.tx
        if conexao.in_transaction:
            yield
            return
        try:
            conexao.execute("BEGIN")
            try:
                yield
            finally:
                if conexao.in_transaction:
                    conexao.execute("ROLLBACK")
        except sqlite3.Error as erro:
            raise traduzir_erro(erro) from erro

    @contextmanager
    def escrevendo(self) -> Iterator[None]:
        try:
            with escrita(self._c.tx):
                yield
        except sqlite3.Error as erro:
            raise traduzir_erro(erro) from erro

    def _inserir(self, tabela: str, workspace_id: str, linha: Linha) -> None:
        if set(linha) != set(_CAMPOS[tabela]):
            raise ErroPersistencia(
                "A linha não tem exatamente os campos do contrato; nada foi gravado."
            )
        colunas = ("workspace_id", *linha)
        self._c.tx.execute(
            f"INSERT INTO {tabela} ({', '.join(colunas)})"  # noqa: S608 — tabela e colunas fixas.
            f" VALUES ({', '.join('?' * len(colunas))})",
            (workspace_id, *linha.values()),
        )

    def _obter(self, tabela: str, onde: str, valores: tuple[str, ...]) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT * FROM {tabela} WHERE {onde}",  # noqa: S608 — textos fixos.
                valores,
            )
        )

    # ------------------------------------------------------------------ listas
    @traduzindo
    def inserir_lista(self, workspace_id: str, linha: Linha) -> None:
        self._inserir("lead_list", workspace_id, linha)

    @traduzindo
    def obter_lista(self, workspace_id: str, list_id: str) -> Linha | None:
        return self._obter(
            "lead_list", "workspace_id = ? AND list_id = ?", (workspace_id, list_id)
        )

    def _paginar(
        self,
        selecao: str,
        ordem: str,
        onde: tuple[str, ...],
        depois_de: tuple[str | int, ...] | None,
        limite: int,
    ) -> list[Linha]:
        """Continua pela chave, não por posição: item novo entre duas páginas não desloca nada."""
        filtro = ""
        valores: tuple[str | int, ...] = ()
        if depois_de is not None:
            marcas = ", ".join("?" * len(depois_de))
            filtro, valores = f" AND ({ordem}) > ({marcas})", depois_de
        return todos(
            self._c.tx.execute(
                f"{selecao}{filtro} ORDER BY {ordem} LIMIT ?",
                (*onde, *valores, limite),
            )
        )

    @traduzindo
    def paginar_listas(
        self, workspace_id: str, depois_de: tuple[str, str] | None, limite: int
    ) -> list[Linha]:
        return self._paginar(
            "SELECT * FROM lead_list WHERE workspace_id = ?",
            "criada_em, list_id",
            (workspace_id,),
            depois_de,
            limite,
        )

    @traduzindo
    def inserir_vinculo(self, workspace_id: str, linha: Linha) -> None:
        self._inserir("list_membership", workspace_id, linha)

    @traduzindo
    def inserir_evento(
        self,
        workspace_id: str,
        membership_id: str,
        *,
        presente: bool,
        motivo: str,
        em: str,
    ) -> None:
        with escrita(self._c.tx) as tx:
            tx.execute(
                "INSERT INTO list_membership_evento"
                " (workspace_id, membership_id, sequencia, presente, motivo, em)"
                " SELECT ?, ?, COALESCE(MAX(sequencia), 0) + 1, ?, ?, ?"
                " FROM list_membership_evento WHERE workspace_id = ? AND membership_id = ?",
                (
                    workspace_id,
                    membership_id,
                    int(presente),
                    motivo,
                    em,
                    workspace_id,
                    membership_id,
                ),
            )

    @traduzindo
    def listar_vinculos(
        self,
        workspace_id: str,
        list_id: str,
        posicao: tuple[str, str, str] | None = None,
    ) -> list[Linha]:
        filtro, valores = _filtro_da_posicao(posicao)
        return todos(
            self._c.tx.execute(
                f"SELECT m.*, {_PRESENTE} AS presente FROM list_membership AS m"  # noqa: S608
                f" WHERE m.workspace_id = ? AND m.list_id = ?{filtro}"
                f" ORDER BY {_POSICAO[1:-1]}",
                (workspace_id, list_id, *valores),
            )
        )

    @traduzindo
    def listar_eventos(
        self,
        workspace_id: str,
        list_id: str,
        posicao: tuple[str, str, str] | None = None,
    ) -> list[Linha]:
        filtro, valores = _filtro_da_posicao(posicao)
        return todos(
            self._c.tx.execute(
                "SELECT m.*, e.presente, e.motivo, e.em FROM list_membership AS m"  # noqa: S608
                " JOIN list_membership_evento AS e USING (workspace_id, membership_id)"
                f" WHERE m.workspace_id = ? AND m.list_id = ?{filtro}"
                f" ORDER BY e.em, {_POSICAO[1:-1]}, e.sequencia",
                (workspace_id, list_id, *valores),
            )
        )

    @traduzindo
    def paginar_eventos(
        self,
        workspace_id: str,
        list_id: str,
        depois_de: tuple[str, str, str, str, int] | None,
        limite: int,
    ) -> list[Linha]:
        return self._paginar(
            "SELECT m.*, e.presente, e.motivo, e.em, e.sequencia FROM list_membership AS m"
            " JOIN list_membership_evento AS e USING (workspace_id, membership_id)"
            " WHERE m.workspace_id = ? AND m.list_id = ?",
            f"e.em, {_POSICAO[1:-1]}, e.sequencia",
            (workspace_id, list_id),
            depois_de,
            limite,
        )

    @traduzindo
    def listar_presentes(
        self,
        workspace_id: str,
        list_id: str,
        depois_de: tuple[str, str, str] | None,
        limite: int,
    ) -> list[Linha]:
        filtro, valores = _filtro_da_posicao(depois_de, ">")
        return todos(
            self._c.tx.execute(
                "SELECT m.*, d.entregue_em FROM list_membership AS m"  # noqa: S608
                " LEFT JOIN delivery_history AS d"
                " USING (workspace_id, alvo_tipo, alvo_id, oferta_id, escopo)"
                f" WHERE m.workspace_id = ? AND m.list_id = ? AND {_PRESENTE} = 1{filtro}"
                f" ORDER BY {_POSICAO[1:-1]} LIMIT ?",
                (workspace_id, list_id, *valores, limite),
            )
        )

    # ------------------------------------------------------------------ empresa do Lead
    def ler_empresas_dos_alvos(
        self,
        workspace_id: str,
        alvos: Sequence[tuple[str, str]],
        campos: Sequence[str],
        fonte_restrita: Callable[[str], bool],
    ) -> dict[str, list[Linha]]:
        """As linhas das Companies dos alvos, pela mesma leitura da base de empresas (#461)."""
        leitor = EmpresasSqlite(self._c, fonte_restrita)
        return leitor.ler_dos_alvos(workspace_id, alvos, campos)

    # ------------------------------------------------------------------ contatos do Lead
    @traduzindo
    def ler_contatos_dos_alvos(
        self, workspace_id: str, alvos: Sequence[tuple[str, str]]
    ) -> dict[str, list[Linha]]:
        unidades = [id_ for tipo, id_ in alvos if tipo == "establishment"]
        donas = todos(
            self._c.tx.execute(
                "SELECT establishment_id, company_id FROM establishment WHERE workspace_id = ?"
                " AND establishment_id IN (SELECT value FROM json_each(?))",
                (workspace_id, json.dumps(unidades)),
            )
        )
        companies = [id_ for tipo, id_ in alvos if tipo == "company"]
        companies += [str(x["company_id"]) for x in donas]
        contatos = todos(
            self._c.tx.execute(
                _CONTATOS_DOS_ALVOS,
                {"ws": workspace_id, "alvos": json.dumps([list(a) for a in alvos])},
            )
        )
        return {
            "donas": donas,
            "contatos": contatos,
            "dominios": self._dominios(workspace_id, companies),
        }

    def _dominios(self, workspace_id: str, companies: list[str]) -> list[Linha]:
        """Único ponto de leitura dos domínios do Lead; a #467 liga o vínculo dela aqui."""
        return todos(
            self._c.tx.execute(
                _DOMINIOS_DAS_COMPANIES,
                {
                    "ws": workspace_id,
                    "companies": json.dumps(companies),
                    "politica_da_migracao": POLITICA_DA_MIGRACAO,
                },
            )
        )

    # ------------------------------------------------------------------ entrega
    @traduzindo
    def inserir_entrega(self, workspace_id: str, linha: Linha) -> None:
        self._inserir("delivery_history", workspace_id, linha)

    @traduzindo
    def obter_entrega(
        self, workspace_id: str, oferta_id: str, posicao: tuple[str, str, str]
    ) -> Linha | None:
        alvo_tipo, alvo_id, escopo = posicao
        return self._obter(
            "delivery_history",
            "workspace_id = ? AND alvo_tipo = ? AND alvo_id = ? AND oferta_id = ? AND escopo = ?",
            (workspace_id, alvo_tipo, alvo_id, oferta_id, escopo),
        )

    # ------------------------------------------------------------------ bloqueio
    @traduzindo
    def inserir_bloqueio(self, workspace_id: str, linha: Linha) -> None:
        self._inserir("contact_block", workspace_id, linha)

    @traduzindo
    def desfazer_bloqueio(
        self, workspace_id: str, bloqueio_id: str, *, em: str, por: str
    ) -> None:
        with escrita(self._c.tx) as tx:
            tx.execute(
                "UPDATE contact_block SET desfeito_em = ?, desfeito_por = ?"
                " WHERE workspace_id = ? AND bloqueio_id = ? AND desfeito_em IS NULL",
                (em, por, workspace_id, bloqueio_id),
            )

    @traduzindo
    def obter_bloqueio(self, workspace_id: str, bloqueio_id: str) -> Linha | None:
        return self._obter(
            "contact_block",
            "workspace_id = ? AND bloqueio_id = ?",
            (workspace_id, bloqueio_id),
        )

    @traduzindo
    def obter_bloqueio_ativo(
        self, workspace_id: str, tipo: str, valor: str
    ) -> Linha | None:
        return self._obter(
            "contact_block",
            "workspace_id = ? AND tipo = ? AND valor = ? AND desfeito_em IS NULL",
            (workspace_id, tipo, valor),
        )

    @traduzindo
    def listar_bloqueios(
        self, workspace_id: str, *, so_ativos: bool = False
    ) -> list[Linha]:
        filtro = " AND desfeito_em IS NULL" if so_ativos else ""
        return todos(
            self._c.tx.execute(
                f"SELECT * FROM contact_block WHERE workspace_id = ?{filtro}"  # noqa: S608
                " ORDER BY criado_em, bloqueio_id",
                (workspace_id,),
            )
        )

    @traduzindo
    def paginar_bloqueios(
        self, workspace_id: str, depois_de: tuple[str, str] | None, limite: int
    ) -> list[Linha]:
        return self._paginar(
            "SELECT * FROM contact_block WHERE workspace_id = ?",
            "criado_em, bloqueio_id",
            (workspace_id,),
            depois_de,
            limite,
        )
