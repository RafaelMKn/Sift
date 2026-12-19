"""Adaptador SQLite da porta `raio_x.empresas.ArmazenamentoEmpresas` (#102).

Toda consulta e toda chave começam por `workspace_id`. Não aplica regra de domínio: só grava
sem sobrescrever (`ON CONFLICT DO NOTHING`) e informa se a linha foi criada. A porta é
satisfeita por tipagem estrutural; o domínio não é importado aqui (a Infraestrutura não
depende do Domínio).
"""

from raio_x.db.sqlite_base import Conexoes, Linha, escrita, todos, traduzindo, um

_COMPANY = "workspace_id, company_id, nome, cnpj_raiz, criado_em"
_ESTABELECIMENTO = (
    "workspace_id, establishment_id, company_id, cnpj_completo, endereco, criado_em"
)
_ALIAS = "workspace_id, alias_id, alvo_tipo, alvo_id, nome, nome_normalizado, origem, criado_em"
_RECURSO = "workspace_id, tipo, valor_canonico, criado_em"


class EmpresasSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes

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
