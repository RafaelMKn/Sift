"""Adaptador SQLite da porta `raio_x.empresas.ArmazenamentoEmpresas` (#102).

Toda consulta e toda chave começam por `workspace_id`. Não aplica regra de domínio: só grava
sem sobrescrever (`ON CONFLICT DO NOTHING`) e informa se a linha foi criada. A porta é
satisfeita por tipagem estrutural; o domínio não é importado aqui (a Infraestrutura não
depende do Domínio).

`ler_base` e `ler_empresa` são a leitura da base de empresas (#322), usada pela `web` por injeção:
devolvem as linhas gravadas, de um só instante do banco, e deixam para quem chama o filtro, a
ordem, a máscara e o estado de cada valor. O valor de uma leitura restrita não sai daqui.
"""

import json
import sqlite3
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager

from raio_x.db.sqlite_base import Conexoes, Linha, escrita, todos, traduzindo, um

_COMPANY = "workspace_id, company_id, nome, cnpj_raiz, criado_em"
_ESTABELECIMENTO = (
    "workspace_id, establishment_id, company_id, cnpj_completo, endereco, criado_em"
)
_ALIAS = "workspace_id, alias_id, alvo_tipo, alvo_id, nome, nome_normalizado, origem, criado_em"
_RECURSO = "workspace_id, tipo, valor_canonico, criado_em"

# Política de fonte das ocorrências migradas do Beta (a de `raio_x.migracao_beta`, que esta camada
# não importa); um teste compara as duas.
POLITICA_DA_MIGRACAO = "legado-beta"

# O alvo é uma Company ou uma unidade: a junção leva os dois à Company.
_UNIDADE_DO_ALVO = (
    "LEFT JOIN establishment e ON {t}.alvo_tipo = 'establishment'"
    " AND e.workspace_id = {t}.workspace_id AND e.establishment_id = {t}.alvo_id"
)
_COMPANY_DO_ALVO = "COALESCE(e.company_id, {t}.alvo_id)"

_BASE_COMPANIES = """
SELECT c.company_id, c.nome, c.cnpj_raiz, c.criado_em, m.company_id IS NOT NULL AS migrada
FROM company c
LEFT JOIN migracao_lead m ON m.workspace_id = c.workspace_id AND m.company_id = c.company_id
WHERE c.workspace_id = :ws"""

_BASE_UNIDADES = """
SELECT company_id, establishment_id, cnpj_completo, endereco, criado_em
FROM establishment WHERE workspace_id = :ws"""

_BASE_APELIDOS = f"""
SELECT {_COMPANY_DO_ALVO.format(t="a")} AS company_id, a.alvo_tipo, a.alvo_id, a.nome, a.origem,
       a.criado_em
FROM alias a {_UNIDADE_DO_ALVO.format(t="a")}
WHERE a.workspace_id = :ws"""  # noqa: S608 — só constantes deste módulo.

# Uma política de fonte é restrita quando alguma Evidence dela foi gravada como restrita (#200):
# é o registro que o banco tem. O valor lido sob essa política fica no banco.
# A entrega (#331) usa a mesma consulta.
COM_EVIDENCIA_RESTRITA = """
    SELECT DISTINCT so.politica_fonte
    FROM claim_evidence ce
    JOIN snapshot sn ON sn.workspace_id = ce.workspace_id AND sn.snapshot_id = ce.snapshot_id
    JOIN source_occurrence so
      ON so.workspace_id = sn.workspace_id AND so.occurrence_id = sn.occurrence_id
    WHERE ce.workspace_id = :ws AND ce.restrita = 1"""

_BASE_LEITURAS = f"""
WITH restrita AS ({COM_EVIDENCIA_RESTRITA}
    UNION
    SELECT value FROM json_each(:vedadas)
)
SELECT {_COMPANY_DO_ALVO.format(t="o")} AS company_id, o.alvo_tipo, o.alvo_id, o.campo,
       CASE WHEN s.politica_fonte IN restrita THEN NULL ELSE o.valor END AS valor,
       s.fonte, s.referencia_de_origem AS pagina, o.lido_em, o.registrado_em,
       s.politica_fonte IN restrita AS restrita
FROM field_observation o
JOIN source_occurrence s
  ON s.workspace_id = o.workspace_id AND s.occurrence_id = o.occurrence_id
{_UNIDADE_DO_ALVO.format(t="o")}
WHERE o.workspace_id = :ws AND o.alvo_tipo IS NOT NULL
  AND o.campo IN (SELECT value FROM json_each(:campos))"""  # noqa: S608 — só constantes.

# Os Claims de um campo, com a prova de cada um (#458): a leitura de site grava a observação sem
# alvo, e a empresa só aparece no Claim. Sem prova, a linha vem só do Claim. O valor é o do Claim e
# o de cada correção; o de prova restrita não sai.
_BASE_CLAIMS = f"""
WITH restrita AS ({COM_EVIDENCIA_RESTRITA}
    UNION
    SELECT value FROM json_each(:vedadas)
), valor AS (
    SELECT workspace_id, claim_id, valor FROM claim
    WHERE workspace_id = :ws AND campo IN (SELECT value FROM json_each(:campos))
    UNION
    SELECT workspace_id, claim_id, valor_corrigido FROM claim_revision WHERE workspace_id = :ws
), lida AS (
    SELECT k.rowid AS ordem, {_COMPANY_DO_ALVO.format(t="k")} AS company_id,
           k.alvo_tipo, k.alvo_id, k.campo, v.valor, s.fonte,
           s.referencia_de_origem AS pagina,
           COALESCE(ce.coletada_em, k.criado_em) AS lido_em,
           COALESCE(ce.restrita = 1 OR s.politica_fonte IN restrita, 0) AS restrita,
           COALESCE(r.relevancia = 'sustenta', 0) AS sustenta
    FROM claim k
    JOIN valor v ON v.workspace_id = k.workspace_id AND v.claim_id = k.claim_id
    LEFT JOIN claim_evidence_ref r
      ON r.workspace_id = k.workspace_id AND r.claim_id = k.claim_id
    LEFT JOIN claim_evidence ce
      ON ce.workspace_id = r.workspace_id AND ce.evidence_id = r.evidence_id
    LEFT JOIN snapshot sn
      ON sn.workspace_id = ce.workspace_id AND sn.snapshot_id = ce.snapshot_id
    LEFT JOIN source_occurrence s
      ON s.workspace_id = sn.workspace_id AND s.occurrence_id = sn.occurrence_id
    {_UNIDADE_DO_ALVO.format(t="k")}
    WHERE k.workspace_id = :ws AND k.campo IN (SELECT value FROM json_each(:campos))
)
SELECT company_id, alvo_tipo, alvo_id, campo,
       CASE WHEN restrita THEN NULL ELSE valor END AS valor,
       fonte, pagina, lido_em, restrita, sustenta
FROM lida
WHERE 1 = 1"""  # noqa: S608 — só constantes.

# Recurso não tem coluna de Company: o caminho é a leitura com alvo ou a ocorrência do Lead migrado.
_RECURSOS_DA_COMPANY = f"""
WITH ocorrencia AS (
    SELECT o.occurrence_id
    FROM field_observation o {_UNIDADE_DO_ALVO.format(t="o")}
    WHERE o.workspace_id = :ws AND o.alvo_tipo IS NOT NULL
      AND {_COMPANY_DO_ALVO.format(t="o")} = :company
    UNION
    SELECT s.occurrence_id
    FROM migracao_lead m
    JOIN source_occurrence s ON s.workspace_id = m.workspace_id
     AND s.referencia_de_origem = m.origem || '/' || m.id_legado
     AND s.politica_fonte = :politica_da_migracao
    WHERE m.workspace_id = :ws AND m.company_id = :company
)
SELECT s.recurso_tipo AS tipo, s.recurso_valor AS valor, s.fonte, s.criado_em,
       (SELECT MAX(n.capturado_em) FROM snapshot n
        WHERE n.workspace_id = s.workspace_id AND n.occurrence_id = s.occurrence_id) AS lido_em
FROM ocorrencia
JOIN source_occurrence s ON s.workspace_id = :ws AND s.occurrence_id = ocorrencia.occurrence_id
ORDER BY s.rowid"""  # noqa: S608 — só constantes.


@contextmanager
def _leitura(conexao: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Várias consultas sobre o mesmo instante do banco; junta-se à transação já aberta."""
    if conexao.in_transaction:
        yield conexao
        return
    conexao.execute("BEGIN")
    try:
        yield conexao
    finally:
        conexao.execute("ROLLBACK")  # só leu: não há o que confirmar


class EmpresasSqlite:
    def __init__(
        self,
        conexoes: Conexoes,
        fonte_restrita: Callable[[str], bool] | None = None,
    ) -> None:
        """`fonte_restrita`, se dada, é a mesma do serviço de evidências (#414)."""
        self._c = conexoes
        self._fonte_restrita = fonte_restrita

    @traduzindo
    def inserir_company(
        self,
        workspace_id: str,
        company_id: str,
        nome: str,
        cnpj_raiz: str | None,
        criado_em: str,
    ) -> bool:
        with escrita(self._c.tx) as tx:
            return (
                tx.execute(
                    f"INSERT INTO company ({_COMPANY}) VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",  # noqa: S608 — colunas fixas.
                    (workspace_id, company_id, nome, cnpj_raiz, criado_em),
                ).rowcount
                == 1
            )

    @traduzindo
    def obter_company(self, workspace_id: str, company_id: str) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {_COMPANY} FROM company WHERE workspace_id = ? AND company_id = ?",  # noqa: S608
                (workspace_id, company_id),
            )
        )

    @traduzindo
    def listar_companies_da_raiz(
        self, workspace_id: str, cnpj_raiz: str
    ) -> list[Linha]:
        return todos(
            self._c.tx.execute(
                f"SELECT {_COMPANY} FROM company WHERE workspace_id = ? AND cnpj_raiz = ? ORDER BY rowid",  # noqa: S608
                (workspace_id, cnpj_raiz),
            )
        )

    @traduzindo
    def inserir_estabelecimento(
        self,
        workspace_id: str,
        establishment_id: str,
        company_id: str,
        cnpj_completo: str | None,
        endereco: str | None,
        criado_em: str,
    ) -> bool:
        with escrita(self._c.tx) as tx:
            return (
                tx.execute(
                    f"INSERT INTO establishment ({_ESTABELECIMENTO}) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",  # noqa: S608
                    (
                        workspace_id,
                        establishment_id,
                        company_id,
                        cnpj_completo,
                        endereco,
                        criado_em,
                    ),
                ).rowcount
                == 1
            )

    @traduzindo
    def obter_estabelecimento(
        self, workspace_id: str, establishment_id: str
    ) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {_ESTABELECIMENTO} FROM establishment WHERE workspace_id = ? AND establishment_id = ?",  # noqa: S608
                (workspace_id, establishment_id),
            )
        )

    @traduzindo
    def obter_estabelecimento_por_cnpj(
        self, workspace_id: str, cnpj_completo: str
    ) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {_ESTABELECIMENTO} FROM establishment WHERE workspace_id = ? AND cnpj_completo = ?",  # noqa: S608
                (workspace_id, cnpj_completo),
            )
        )

    @traduzindo
    def listar_estabelecimentos(
        self, workspace_id: str, company_id: str
    ) -> list[Linha]:
        return todos(
            self._c.tx.execute(
                f"SELECT {_ESTABELECIMENTO} FROM establishment WHERE workspace_id = ? AND company_id = ? ORDER BY rowid",  # noqa: S608
                (workspace_id, company_id),
            )
        )

    @traduzindo
    def inserir_alias(
        self,
        workspace_id: str,
        alias_id: str,
        alvo_tipo: str,
        alvo_id: str,
        nome: str,
        nome_normalizado: str,
        origem: str,
        criado_em: str,
    ) -> bool:
        with escrita(self._c.tx) as tx:
            return (
                tx.execute(
                    f"INSERT INTO alias ({_ALIAS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",  # noqa: S608
                    (
                        workspace_id,
                        alias_id,
                        alvo_tipo,
                        alvo_id,
                        nome,
                        nome_normalizado,
                        origem,
                        criado_em,
                    ),
                ).rowcount
                == 1
            )

    @traduzindo
    def obter_alias(
        self,
        workspace_id: str,
        alvo_tipo: str,
        alvo_id: str,
        nome_normalizado: str,
        origem: str,
    ) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {_ALIAS} FROM alias WHERE workspace_id = ? AND alvo_tipo = ? AND alvo_id = ?"  # noqa: S608
                " AND nome_normalizado = ? AND origem = ?",
                (workspace_id, alvo_tipo, alvo_id, nome_normalizado, origem),
            )
        )

    @traduzindo
    def listar_aliases(
        self, workspace_id: str, alvo_tipo: str, alvo_id: str
    ) -> list[Linha]:
        return todos(
            self._c.tx.execute(
                f"SELECT {_ALIAS} FROM alias WHERE workspace_id = ? AND alvo_tipo = ? AND alvo_id = ? ORDER BY rowid",  # noqa: S608
                (workspace_id, alvo_tipo, alvo_id),
            )
        )

    @traduzindo
    def inserir_recurso(
        self, workspace_id: str, tipo: str, valor_canonico: str, criado_em: str
    ) -> bool:
        with escrita(self._c.tx) as tx:
            return (
                tx.execute(
                    f"INSERT INTO resource_identity ({_RECURSO}) VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",  # noqa: S608
                    (workspace_id, tipo, valor_canonico, criado_em),
                ).rowcount
                == 1
            )

    @traduzindo
    def obter_recurso(
        self, workspace_id: str, tipo: str, valor_canonico: str
    ) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {_RECURSO} FROM resource_identity WHERE workspace_id = ? AND tipo = ? AND valor_canonico = ?",  # noqa: S608
                (workspace_id, tipo, valor_canonico),
            )
        )

    # ------------------------------------------------------------------ base de empresas (#322)
    @traduzindo
    def ler_base(
        self, workspace_id: str, campos: Sequence[str]
    ) -> dict[str, list[Linha]]:
        """Companies, unidades, apelidos, leituras com alvo e Claims, na ordem de gravação."""
        with _leitura(self._c.tx) as tx:
            return self._linhas(tx, workspace_id, campos, None)

    @traduzindo
    def ler_empresa(
        self, workspace_id: str, company_id: str, campos: Sequence[str]
    ) -> dict[str, list[Linha]] | None:
        """O mesmo de `ler_base`, de uma Company só, com os recursos; `None` se ela não é do Workspace."""
        with _leitura(self._c.tx) as tx:
            linhas = self._linhas(tx, workspace_id, campos, [company_id])
            if not linhas["companies"]:
                return None
            parametros = {
                "ws": workspace_id,
                "company": company_id,
                "politica_da_migracao": POLITICA_DA_MIGRACAO,
            }
            linhas["recursos"] = todos(tx.execute(_RECURSOS_DA_COMPANY, parametros))
            return linhas

    @traduzindo
    def ler_dos_alvos(
        self,
        workspace_id: str,
        alvos: Sequence[tuple[str, str]],
        campos: Sequence[str],
    ) -> dict[str, list[Linha]]:
        """O mesmo de `ler_base`, só das Companies dos alvos `(tipo, id)` e das donas das unidades.

        O número de consultas não depende de quantos alvos vêm (#461).
        """
        companies = [id_ for tipo, id_ in alvos if tipo == "company"]
        unidades = [id_ for tipo, id_ in alvos if tipo == "establishment"]
        with _leitura(self._c.tx) as tx:
            donas = todos(
                tx.execute(
                    "SELECT company_id FROM establishment WHERE workspace_id = ?"
                    " AND establishment_id IN (SELECT value FROM json_each(?))",
                    (workspace_id, json.dumps(unidades)),
                )
            )
            companies += [str(x["company_id"]) for x in donas]
            return self._linhas(tx, workspace_id, campos, companies)

    def _vedadas(self, tx: sqlite3.Connection, workspace_id: str) -> list[str]:
        if self._fonte_restrita is None:
            return []
        return [
            str(linha[0])
            for linha in tx.execute(
                "SELECT DISTINCT politica_fonte FROM source_occurrence"
                " WHERE workspace_id = ?",
                (workspace_id,),
            )
            # Só um `False` explícito libera.
            if self._fonte_restrita(str(linha[0])) is not False
        ]

    def _linhas(
        self,
        tx: sqlite3.Connection,
        workspace_id: str,
        campos: Sequence[str],
        company_ids: Sequence[str] | None,
    ) -> dict[str, list[Linha]]:
        """`company_ids` limita a leitura a essas Companies; `None` é o Workspace inteiro."""
        consultas = {
            "companies": (_BASE_COMPANIES, "c.company_id", "c.rowid"),
            "unidades": (_BASE_UNIDADES, "company_id", "rowid"),
            "apelidos": (_BASE_APELIDOS, _COMPANY_DO_ALVO.format(t="a"), "a.rowid"),
            "leituras": (_BASE_LEITURAS, _COMPANY_DO_ALVO.format(t="o"), "o.rowid"),
            "claims": (_BASE_CLAIMS, "company_id", "ordem"),
        }
        parametros = {
            "ws": workspace_id,
            "campos": json.dumps(list(campos)),
            "companies": json.dumps(None if company_ids is None else list(company_ids)),
            "vedadas": json.dumps(self._vedadas(tx, workspace_id)),
        }
        so_estas = " AND {} IN (SELECT value FROM json_each(:companies))"
        return {
            nome: todos(
                tx.execute(
                    sql
                    + ("" if company_ids is None else so_estas.format(coluna))
                    + f" ORDER BY {ordem}",
                    parametros,
                )
            )
            for nome, (sql, coluna, ordem) in consultas.items()
        }
