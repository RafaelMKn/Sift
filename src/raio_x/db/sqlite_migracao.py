"""Adaptador SQLite das tabelas da migração do Beta (#104, migração 0002).

Toda consulta e toda chave começam por `workspace_id`. Não aplica regra de domínio: só grava sem
sobrescrever (`ON CONFLICT DO NOTHING`) e informa se a linha foi criada. A porta
(`raio_x.migracao_beta.carga.ArmazenamentoMigracao`) é satisfeita por tipagem estrutural; este
módulo não importa a migração (a Infraestrutura não depende das camadas de cima).
"""

from raio_x.db.sqlite_base import Conexoes, Linha, escrita, todos, traduzindo, um

_LOTE = "workspace_id, lote_id, registro, ativo, migrado_em"
_OFERTA = "workspace_id, oferta_id, registro, migrado_em"
_LEAD = (
    "workspace_id, origem, id_legado, tipo_origem, lote_id, company_id, dominio_legado,"
    " arquivo_markdown, migrado_em"
)
_EXECUCAO = (
    "workspace_id, investigation_run_id, estado, tipo_origem, origem, id_legado, rodada_id,"
    " iniciada_em, versao_codigo, migrado_em, criada_em"
)
_REGISTRO = "workspace_id, origem, id_legado, rodada_id, registro, sha256, migrado_em"
_EVIDENCIA = "workspace_id, evidence_id, snapshot_id, trecho, tipo, url_origem, coletado_em, registrado_em"

# Consultas de contagem: só o que a migração gravou. A política de fonte é a que a carga
# registra nas ocorrências; Companies e Snapshots de outras origens do Workspace não entram.
_CONTAGENS = {
    "lotes": "SELECT count(*) FROM lote_legado WHERE workspace_id = :ws",
    "ofertas": "SELECT count(*) FROM oferta WHERE workspace_id = :ws",
    "leads": "SELECT count(*) FROM migracao_lead WHERE workspace_id = :ws",
    "execucoes": "SELECT count(*) FROM investigation_run WHERE workspace_id = :ws",
    "registros_legado": "SELECT count(*) FROM registro_legado WHERE workspace_id = :ws",
    "ocorrencias": (
        "SELECT count(*) FROM source_occurrence"
        " WHERE workspace_id = :ws AND politica_fonte = :politica"
    ),
    "recursos": (
        "SELECT count(DISTINCT recurso_tipo || ':' || recurso_valor) FROM source_occurrence"
        " WHERE workspace_id = :ws AND politica_fonte = :politica"
    ),
    "snapshots": (
        "SELECT count(*) FROM snapshot s JOIN source_occurrence o"
        " ON o.workspace_id = s.workspace_id AND o.occurrence_id = s.occurrence_id"
        " WHERE s.workspace_id = :ws AND o.politica_fonte = :politica"
    ),
    "evidencias": (
        "SELECT count(*) FROM evidence e JOIN snapshot s"
        " ON s.workspace_id = e.workspace_id AND s.snapshot_id = e.snapshot_id"
        " JOIN source_occurrence o"
        " ON o.workspace_id = s.workspace_id AND o.occurrence_id = s.occurrence_id"
        " WHERE e.workspace_id = :ws AND o.politica_fonte = :politica"
    ),
    "observacoes": (
        "SELECT count(*) FROM field_observation"
        " WHERE workspace_id = :ws AND politica_fonte = :politica"
    ),
}


class MigracaoSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes

    # ------------------------------------------------------------------ lotes e ofertas
    @traduzindo
    def inserir_lote(
        self,
        workspace_id: str,
        lote_id: str,
        registro: str,
        ativo: bool,
        migrado_em: str,
    ) -> bool:
        with escrita(self._c.tx) as tx:
            return (
                tx.execute(
                    f"INSERT INTO lote_legado ({_LOTE}) VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",  # noqa: S608 — colunas fixas.
                    (workspace_id, lote_id, registro, int(ativo), migrado_em),
                ).rowcount
                == 1
            )

    @traduzindo
    def obter_lote(self, workspace_id: str, lote_id: str) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {_LOTE} FROM lote_legado WHERE workspace_id = ? AND lote_id = ?",  # noqa: S608
                (workspace_id, lote_id),
            )
        )

    @traduzindo
    def inserir_oferta(
        self, workspace_id: str, oferta_id: str, registro: str, migrado_em: str
    ) -> bool:
        with escrita(self._c.tx) as tx:
            return (
                tx.execute(
                    f"INSERT INTO oferta ({_OFERTA}) VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",  # noqa: S608
                    (workspace_id, oferta_id, registro, migrado_em),
                ).rowcount
                == 1
            )

    @traduzindo
    def obter_oferta(self, workspace_id: str, oferta_id: str) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {_OFERTA} FROM oferta WHERE workspace_id = ? AND oferta_id = ?",  # noqa: S608
                (workspace_id, oferta_id),
            )
        )

    # ------------------------------------------------------------------ correspondência de IDs
    @traduzindo
    def inserir_lead(
        self,
        workspace_id: str,
        origem: str,
        id_legado: str,
        tipo_origem: str,
        lote_id: str | None,
        company_id: str,
        dominio_legado: str | None,
        arquivo_markdown: str | None,
        migrado_em: str,
    ) -> bool:
        with escrita(self._c.tx) as tx:
            return (
                tx.execute(
                    f"INSERT INTO migracao_lead ({_LEAD}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",  # noqa: S608
                    (
                        workspace_id,
                        origem,
                        id_legado,
                        tipo_origem,
                        lote_id,
                        company_id,
                        dominio_legado,
                        arquivo_markdown,
                        migrado_em,
                    ),
                ).rowcount
                == 1
            )

    @traduzindo
    def obter_lead(
        self, workspace_id: str, origem: str, id_legado: str
    ) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {_LEAD} FROM migracao_lead WHERE workspace_id = ? AND origem = ? AND id_legado = ?",  # noqa: S608
                (workspace_id, origem, id_legado),
            )
        )

    # ------------------------------------------------------------------ execução e registro legado
    @traduzindo
    def inserir_execucao(
        self,
        workspace_id: str,
        investigation_run_id: str,
        origem: str,
        id_legado: str,
        rodada_id: str | None,
        iniciada_em: str | None,
        versao_codigo: str | None,
        migrado_em: str,
    ) -> bool:
        with escrita(self._c.tx) as tx:
            return (
                tx.execute(
                    f"INSERT INTO investigation_run ({_EXECUCAO}) VALUES (?, ?, 'concluida', 'migrada', ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",  # noqa: S608
                    (
                        workspace_id,
                        investigation_run_id,
                        origem,
                        id_legado,
                        rodada_id,
                        iniciada_em,
                        versao_codigo,
                        migrado_em,
                        migrado_em,
                    ),
                ).rowcount
                == 1
            )

    @traduzindo
    def inserir_registro_legado(
        self,
        workspace_id: str,
        origem: str,
        id_legado: str,
        rodada_id: str,
        registro: str,
        sha256: str,
        migrado_em: str,
    ) -> bool:
        """Grava a cópia fiel da rodada; `rodada_id` vazio é o registro sem carimbo de rodada."""
        with escrita(self._c.tx) as tx:
            return (
                tx.execute(
                    f"INSERT INTO registro_legado ({_REGISTRO}) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",  # noqa: S608
                    (
                        workspace_id,
                        origem,
                        id_legado,
                        rodada_id,
                        registro,
                        sha256,
                        migrado_em,
                    ),
                ).rowcount
                == 1
            )

    @traduzindo
    def obter_registro_legado(
        self, workspace_id: str, origem: str, id_legado: str, rodada_id: str
    ) -> Linha | None:
        return um(
            self._c.tx.execute(
                f"SELECT {_REGISTRO} FROM registro_legado WHERE workspace_id = ? AND origem = ?"  # noqa: S608
                " AND id_legado = ? AND rodada_id = ?",
                (workspace_id, origem, id_legado, rodada_id),
            )
        )

    # ------------------------------------------------------------------ Evidence
    @traduzindo
    def inserir_evidencia(
        self,
        workspace_id: str,
        evidence_id: str,
        snapshot_id: str,
        trecho: str,
        tipo: str,
        url_origem: str,
        coletado_em: str,
        registrado_em: str,
    ) -> bool:
        with escrita(self._c.tx) as tx:
            return (
                tx.execute(
                    f"INSERT INTO evidence ({_EVIDENCIA}) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",  # noqa: S608
                    (
                        workspace_id,
                        evidence_id,
                        snapshot_id,
                        trecho,
                        tipo,
                        url_origem,
                        coletado_em,
                        registrado_em,
                    ),
                ).rowcount
                == 1
            )

    # ------------------------------------------------------------------ atribuição por Alias
    @traduzindo
    def aliases_de_company_no_texto(
        self, workspace_id: str, texto_normalizado: str
    ) -> list[Linha]:
        """Aliases de Company cujo nome normalizado aparece no texto (já normalizado).

        É um pré-filtro por substring: quem chama confere os limites de palavra.
        """
        return todos(
            self._c.tx.execute(
                "SELECT alvo_id, nome_normalizado FROM alias WHERE workspace_id = ?"
                " AND alvo_tipo = 'company' AND instr(?, nome_normalizado) > 0",
                (workspace_id, texto_normalizado),
            )
        )

    # ------------------------------------------------------------------ contagens
    @traduzindo
    def contagens_da_migracao(
        self, workspace_id: str, politica_fonte: str
    ) -> dict[str, int]:
        """Linhas que a migração gravou no Workspace, por tipo (as chaves do relatório)."""
        parametros = {"ws": workspace_id, "politica": politica_fonte}
        resultado: dict[str, int] = {}
        for chave, consulta in _CONTAGENS.items():
            usados = {k: v for k, v in parametros.items() if f":{k}" in consulta}
            resultado[chave] = int(self._c.tx.execute(consulta, usados).fetchone()[0])
        return resultado
