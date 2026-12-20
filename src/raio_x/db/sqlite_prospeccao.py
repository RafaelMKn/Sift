"""Adaptador SQLite da ProspectingRun (#154, migração 0004).

Toda consulta e toda chave começam por `workspace_id`. Toda escrita roda em `BEGIN IMMEDIATE`
(`escrita`) e, dentro de `ExecucaoSqlite.transacao()`, se junta à transação aberta: é assim que a
seleção, as InvestigationRun que ela cria e os RunEvent confirmam juntos ou não confirmam. Este
adaptador não decide nada de domínio (quem pode escolher o quê é do serviço); o banco é a última
barreira: o plano e a descoberta congelados, a seleção única e o vínculo com o Workspace são
gatilhos e restrições da migração. Nenhuma mensagem de erro traz caminho nem valor gravado.
"""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from raio_x.db.sqlite_base import (
    Conexoes,
    Linha,
    escrita,
    todos,
    traduzindo,
    um,
)
from raio_x.erros import ConflitoDeIdentidade, ExecucaoInvalida, ReferenciaInexistente

_RUN = (
    "workspace_id, prospecting_run_id, estado, plano_sha256, plano, duplicada_de, impressao,"
    " versoes, contagens, recusas, avisos, orcamento_esgotado, total_candidatos, total_ambiguos,"
    " modo_selecao, total_selecionados, criada_em, selecionada_em"
)
_CAMPOS_JSON = ("plano", "versoes", "contagens", "recusas", "avisos")
_GRUPOS = ("candidato", "ambiguo")
_MODOS = ("automatica", "manual")
_LIMITE_LISTAGEM = 1_000
_LOTE_DE_IDENTIDADES = 500
_LIMITE_PLANO = 262_144
_LIMITE_LISTA = 65_536
_LIMITE_DADOS = 16_384


def _exigir_texto(valor: object, campo: str) -> None:
    if not isinstance(valor, str) or not valor:
        raise ExecucaoInvalida(f"O campo {campo} é obrigatório e não pode ser vazio.")


def _json(valor: object, campo: str, teto: int) -> str:
    try:
        texto = json.dumps(
            valor,
            ensure_ascii=False,
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        )
    except (TypeError, ValueError, RecursionError) as erro:
        raise ExecucaoInvalida(f"O campo {campo} não é um JSON válido.") from erro
    if len(texto) > teto:
        raise ExecucaoInvalida(f"O campo {campo} passa do tamanho máximo.")
    return texto


def _lida(linha: Linha | None) -> Linha | None:
    if linha is not None:
        for campo in _CAMPOS_JSON:
            linha[campo] = json.loads(linha[campo])
        linha["orcamento_esgotado"] = bool(linha["orcamento_esgotado"])
    return linha


def _candidato(linha: Linha) -> Linha:
    linha["dados"] = json.loads(linha["dados"])
    linha["selecionado"] = bool(linha["selecionado"])
    return linha


class ProspeccaoSqlite:
    def __init__(self, conexoes: Conexoes) -> None:
        self._c = conexoes

    # ------------------------------------------------------------------ ProspectingRun
    @traduzindo
    def inserir_prospeccao(  # noqa: PLR0913 — o resultado congelado da descoberta, campo a campo.
        self,
        workspace_id: str,
        prospecting_run_id: str,
        *,
        plano_sha256: str,
        plano: Mapping[str, Any],
        duplicada_de: str | None,
        impressao: str,
        versoes: Sequence[Any],
        contagens: Mapping[str, Any],
        recusas: Sequence[Any],
        avisos: Sequence[str],
        orcamento_esgotado: bool,
        candidatos: Sequence[tuple[str, Mapping[str, Any]]],
        ambiguos: Sequence[tuple[str, Mapping[str, Any]]],
        criada_em: str,
    ) -> None:
        """Grava a execução em `previa_pronta`, com o plano congelado e a prévia, numa só transação.

        `candidatos` e `ambiguos` são pares `(identidade, dados)` na ordem da descoberta. O mesmo
        id nunca é regravado: a identidade já usada é `ConflitoDeIdentidade`, com nada alterado.
        """
        for campo, valor in (
            ("prospecting_run_id", prospecting_run_id),
            ("plano_sha256", plano_sha256),
            ("impressao", impressao),
            ("criada_em", criada_em),
        ):
            _exigir_texto(valor, campo)
        if duplicada_de is not None:
            _exigir_texto(duplicada_de, "duplicada_de")
        linhas = [
            (grupo, posicao, identidade, _json(dados, "dados", _LIMITE_DADOS))
            for grupo, itens in (("candidato", candidatos), ("ambiguo", ambiguos))
            for posicao, (identidade, dados) in enumerate(itens)
        ]
        with escrita(self._c.tx) as tx:
            if (
                um(
                    tx.execute(
                        "SELECT 1 AS x FROM prospecting_run WHERE workspace_id = ? AND prospecting_run_id = ?",
                        (workspace_id, prospecting_run_id),
                    )
                )
                is not None
            ):
                raise ConflitoDeIdentidade("A prospecção já existe; nada foi alterado.")
            if duplicada_de is not None and (
                um(
                    tx.execute(
                        "SELECT 1 AS x FROM prospecting_run WHERE workspace_id = ? AND prospecting_run_id = ?",
                        (workspace_id, duplicada_de),
                    )
                )
                is None
            ):
                raise ReferenciaInexistente(
                    "A referência não existe neste Workspace; nada foi gravado."
                )
            tx.execute(
                f"INSERT INTO prospecting_run ({_RUN}) VALUES"  # noqa: S608 — colunas fixas.
                " (?, ?, 'previa_pronta', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, NULL)",
                (
                    workspace_id,
                    prospecting_run_id,
                    plano_sha256,
                    _json(plano, "plano", _LIMITE_PLANO),
                    duplicada_de,
                    impressao,
                    _json(list(versoes), "versoes", _LIMITE_LISTA),
                    _json(dict(contagens), "contagens", 4096),
                    _json(list(recusas), "recusas", _LIMITE_LISTA),
                    _json(list(avisos), "avisos", _LIMITE_LISTA),
                    int(orcamento_esgotado),
                    len(candidatos),
                    len(ambiguos),
                    criada_em,
                ),
            )
            tx.executemany(
                "INSERT INTO prospecting_candidate (workspace_id, prospecting_run_id, grupo, posicao,"
                " identidade, dados) VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (
                        workspace_id,
                        prospecting_run_id,
                        grupo,
                        posicao,
                        identidade,
                        dados,
                    )
                    for grupo, posicao, identidade, dados in linhas
                ],
            )

    @traduzindo
    def obter_prospeccao(
        self, workspace_id: str, prospecting_run_id: str
    ) -> Linha | None:
        return _lida(
            um(
                self._c.tx.execute(
                    f"SELECT {_RUN} FROM prospecting_run"  # noqa: S608 — colunas fixas.
                    " WHERE workspace_id = ? AND prospecting_run_id = ?",
                    (workspace_id, prospecting_run_id),
                )
            )
        )

    # ------------------------------------------------------------------ candidatos
    @traduzindo
    def listar_candidatos(
        self,
        workspace_id: str,
        prospecting_run_id: str,
        grupo: str,
        *,
        inicio: int = 0,
        limite: int = 50,
    ) -> list[Linha]:
        """Os itens do grupo a partir da posição `inicio`, na ordem da descoberta."""
        if grupo not in _GRUPOS:
            raise ExecucaoInvalida("Grupo de candidatos inválido.")
        if not 1 <= limite <= _LIMITE_LISTAGEM or inicio < 0:
            raise ExecucaoInvalida("Limite ou ponto de partida da listagem inválido.")
        return [
            _candidato(linha)
            for linha in todos(
                self._c.tx.execute(
                    "SELECT posicao, identidade, dados, selecionado, investigation_run_id"
                    " FROM prospecting_candidate WHERE workspace_id = ? AND prospecting_run_id = ?"
                    " AND grupo = ? AND posicao >= ? ORDER BY posicao LIMIT ?",
                    (workspace_id, prospecting_run_id, grupo, inicio, limite),
                )
            )
        ]

    @traduzindo
    def identidades(
        self, workspace_id: str, prospecting_run_id: str, grupo: str
    ) -> list[str]:
        """Todas as identidades do grupo, na ordem da descoberta (o grupo `candidato` tem no máximo a meta)."""
        if grupo not in _GRUPOS:
            raise ExecucaoInvalida("Grupo de candidatos inválido.")
        return [
            linha[0]
            for linha in self._c.tx.execute(
                "SELECT identidade FROM prospecting_candidate WHERE workspace_id = ?"
                " AND prospecting_run_id = ? AND grupo = ? ORDER BY posicao",
                (workspace_id, prospecting_run_id, grupo),
            ).fetchall()
        ]

    @traduzindo
    def obter_por_identidade(
        self,
        workspace_id: str,
        prospecting_run_id: str,
        identidades: Sequence[str],
    ) -> dict[str, Linha]:
        """Os candidatos, de qualquer grupo, com essas identidades (as que não existem faltam no mapa)."""
        achados: dict[str, Linha] = {}
        for inicio in range(0, len(identidades), _LOTE_DE_IDENTIDADES):
            lote = list(identidades[inicio : inicio + _LOTE_DE_IDENTIDADES])
            marcas = ", ".join("?" for _ in lote)
            for linha in todos(
                self._c.tx.execute(
                    "SELECT grupo, posicao, identidade, selecionado, investigation_run_id"  # noqa: S608 — marcas fixas.
                    " FROM prospecting_candidate WHERE workspace_id = ? AND prospecting_run_id = ?"
                    f" AND identidade IN ({marcas})",
                    (workspace_id, prospecting_run_id, *lote),
                )
            ):
                linha["selecionado"] = bool(linha["selecionado"])
                achados[linha["identidade"]] = linha
        return achados

    @traduzindo
    def listar_selecionados(
        self, workspace_id: str, prospecting_run_id: str
    ) -> list[Linha]:
        """Os candidatos escolhidos e a InvestigationRun de cada um, na ordem da descoberta."""
        return todos(
            self._c.tx.execute(
                "SELECT identidade, investigation_run_id FROM prospecting_candidate"
                " WHERE workspace_id = ? AND prospecting_run_id = ? AND selecionado = 1"
                " ORDER BY posicao",
                (workspace_id, prospecting_run_id),
            )
        )

    # ------------------------------------------------------------------ seleção
    @traduzindo
    def registrar_selecao(
        self,
        workspace_id: str,
        prospecting_run_id: str,
        *,
        modo: str,
        escolhidos: Sequence[tuple[str, str]],
        em: str,
    ) -> None:
        """Marca os candidatos escolhidos e fecha a ProspectingRun em `selecionada`.

        `escolhidos` são pares `(identidade, investigation_run_id)`; as InvestigationRun já foram
        criadas na mesma transação. O banco recusa a segunda seleção, o ambíguo, uma execução de
        outra prospecção e uma contagem que não bate. A decisão (quem pode escolher o quê) é do serviço.
        """
        _exigir_texto(em, "em")
        if modo not in _MODOS:
            raise ExecucaoInvalida("Modo de seleção inválido.")
        if not escolhidos:
            raise ExecucaoInvalida("A seleção precisa de pelo menos um candidato.")
        with escrita(self._c.tx) as tx:
            for identidade, execucao in escolhidos:
                _exigir_texto(identidade, "identidade")
                _exigir_texto(execucao, "investigation_run_id")
                marcou = tx.execute(
                    "UPDATE prospecting_candidate SET selecionado = 1, investigation_run_id = ?"
                    " WHERE workspace_id = ? AND prospecting_run_id = ? AND grupo = 'candidato'"
                    " AND identidade = ?",
                    (execucao, workspace_id, prospecting_run_id, identidade),
                ).rowcount
                if marcou != 1:
                    raise ReferenciaInexistente(
                        "A referência não existe neste Workspace; nada foi gravado."
                    )
            atualizou = tx.execute(
                "UPDATE prospecting_run SET estado = 'selecionada', modo_selecao = ?,"
                " total_selecionados = ?, selecionada_em = ?"
                " WHERE workspace_id = ? AND prospecting_run_id = ?",
                (modo, len(escolhidos), em, workspace_id, prospecting_run_id),
            ).rowcount
            if atualizou != 1:
                raise ReferenciaInexistente(
                    "A referência não existe neste Workspace; nada foi gravado."
                )


__all__ = ["ProspeccaoSqlite"]
