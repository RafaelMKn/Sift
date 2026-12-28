"""Exclusão dos contatos de um alvo no SQLite (#477): travas, registro e troca das linhas.

Aqui não se reconhece contato: quem chama entrega o `Detector`. Este módulo trava os dois bancos,
lê as linhas do Workspace, calcula as trocas (marcador, resumo apagado, texto sem o contato), grava
pela chave primária e compacta. Os gatilhos da 0020 só deixam passar essas trocas, e só com uma
exclusão em andamento. Nenhuma mensagem daqui traz caminho, valor ou contato.
"""

import json
import re
import secrets
import sqlite3
from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from raio_x.db import migracoes
from raio_x.db.sqlite import (
    ARQUIVO_SNAPSHOTS,
    ARQUIVO_TRANSACIONAL,
    PASTA_MIGRACOES,
    ArmazenamentoSqlite,
    _conferir_registradas,
)
from raio_x.db.sqlite_base import todos, traduzindo, traduzir_erro
from raio_x.db.sqlite_empresas import POLITICA_DA_MIGRACAO
from raio_x.db.sqlite_observacoes import descomprimir_pagina
from raio_x.erros import MARCADOR_DE_CONTATO_APAGADO as MARCADOR
from raio_x.erros import (
    RESUMO_APAGADO,
    TRECHO_APAGADO,
    BancoOcupado,
    ErroPersistencia,
    ExclusaoRecusada,
)

Alvo = tuple[str, str]
Trocas = dict[tuple[str, int], dict[str, Any]]
"""(tabela, posição da linha) -> colunas novas."""

# Colunas que guardam o próprio valor: viram o marcador inteiro.
_VALORES = frozenset(
    {
        ("claim", "valor"),
        ("claim_evidence_ref", "valor_evidenciado"),
        ("claim_revision", "valor_corrigido"),
        ("field_observation", "valor"),
    }
)
_CAMPOS_DE_CONTATO = frozenset({"telefone", "email"})
# Identificadores, instantes e resumos não são lidos como texto.
_TECNICAS = frozenset(
    [
        "workspace_id",
        "versao",
        "checksum",
        "impressao",
        "comprovante",
        "marca",
        "sha256",
        "cnpj_raiz",
        "cnpj_completo",
        "em",
        "ts",
        "valida_ate",
    ]
)
# Quem só assinou com o contato não é um alvo que o divide.
_AUTORIA = frozenset(
    ["autor", "criado_por", "revisor", "confirmado_por", "desfeito_por", "desfeita_por"]
)
_FORA_DA_LEITURA = frozenset(
    [
        "schema_migracao",
        "contact_block",
        "chave_de_marca",
        "exclusao_de_contato",
        "exclusao_de_contato_pagina",
    ]
)
# O histórico de vendas (#543) não aceita troca de valor: o contato só sai com a remoção dele,
# no produto. O comando confere os textos e recusa.
_HISTORICO = "icp_historico"
_LIMITE = re.compile(
    r"length\(\s*(\w+)\s*\)\s*(?:<=|BETWEEN\s+\d+\s+AND)\s*(\d+)", re.I | re.ASCII
)
_RECURSO = re.compile(r'("recurso_sha256"\s*:\s*")([0-9a-f]{64})')
_DO_SITE = re.compile(r"site:[0-9a-f]{24}")


class Detector(Protocol):
    def tem(self, texto: str) -> bool: ...

    def apagar(self, texto: str) -> str: ...


@dataclass(frozen=True)
class Tabela:
    pk: tuple[str, ...]  # sem workspace_id
    chaves: frozenset[str]  # parte de chave primária, única ou estrangeira
    limites: dict[str, int]
    linhas: list[dict[str, Any]]


Tabelas = dict[str, Tabela]


@dataclass(frozen=True)
class Plano:
    trocas: Trocas
    alvos: frozenset[Alvo]
    """O alvo pedido e os que também perdem o contato."""
    sem_alvo: int
    """Quantas das trocas são em observações sem alvo vindas do próprio lead (Beta antigo)."""


# ---------------------------------------------------------------------------- travas
def _travar(caminho: Path) -> sqlite3.Connection:
    """Conexão única: enquanto aberta, nenhuma outra lê nem grava esse arquivo."""
    conexao = sqlite3.connect(caminho, timeout=0, isolation_level=None)
    try:
        # Sem checkpoint ao fechar, simular e recusar deixam os arquivos byte a byte.
        conexao.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
        conexao.execute("PRAGMA locking_mode = EXCLUSIVE")
        conexao.execute("BEGIN EXCLUSIVE")
        conexao.execute("SELECT count(*) FROM sqlite_master").fetchone()
        conexao.execute("COMMIT")
        for ajuste in ("foreign_keys", "recursive_triggers", "secure_delete"):
            conexao.execute(f"PRAGMA {ajuste} = ON")
    except sqlite3.Error as erro:
        conexao.close()
        if "locked" in str(erro) or "busy" in str(erro):
            raise BancoOcupado(
                "Outra conexão usa o banco. Pare a aplicação e repita; nada mudou."
            ) from None
        raise traduzir_erro(erro) from None
    return conexao


@contextmanager
def abrir_exclusivo(pasta: Path) -> Iterator[ArmazenamentoSqlite]:
    """Os dois bancos só para quem chama. Não cria banco nem aplica migração."""
    transacional, snapshots = pasta / ARQUIVO_TRANSACIONAL, pasta / ARQUIVO_SNAPSHOTS
    if not (transacional.is_file() and snapshots.is_file()):
        raise ExclusaoRecusada("O banco não existe nessa pasta de saída.")
    tx = _travar(transacional)
    try:
        snap = _travar(snapshots)
    except BaseException:
        tx.close()
        raise
    armazenamento = ArmazenamentoSqlite(transacional, snapshots, tx, snap)
    try:
        yield armazenamento
    finally:
        armazenamento.fechar()


@traduzindo
def conferir_migracoes(armazenamento: ArmazenamentoSqlite) -> None:
    for conexao, nome in (
        (armazenamento.tx, "transacional"),
        (armazenamento.snap, "snapshots"),
    ):
        arquivos = migracoes._arquivos(PASTA_MIGRACOES / nome)
        if len(_conferir_registradas(conexao, arquivos)) != len(arquivos):
            raise ExclusaoRecusada(
                "Há migração pendente no banco. Suba a aplicação uma vez e repita."
            )


@traduzindo
def compactar(conexao: sqlite3.Connection) -> None:
    """Reescreve o arquivo e zera o WAL: o valor antigo não fica em página livre."""
    conexao.execute("VACUUM")
    conexao.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()


# ---------------------------------------------------------------------------- registro
@traduzindo
def registrar(tx: sqlite3.Connection, ws: str, alvo: Alvo, autor: str, em: str) -> str:
    """Põe em vigor o registro do alvo, um só.

    O anterior, se houver e estiver concluído, sai de vigor na mesma transação: o alvo não fica
    liberado em nenhum instante. Um anterior incompleto recusa o novo. As páginas de todos os
    anteriores passam para o novo: apagar de novo não solta nenhuma.
    """
    anteriores = {
        sha
        for (sha,) in tx.execute(
            "SELECT p.sha256 FROM exclusao_de_contato_pagina p"
            " JOIN exclusao_de_contato e USING (workspace_id, exclusao_id)"
            " WHERE e.workspace_id = ? AND e.alvo_tipo = ? AND e.alvo_id = ?",
            (ws, *alvo),
        )
    }
    desfazer(tx, ws, alvo, autor, em)
    exclusao_id = secrets.token_hex(16)
    tx.execute(
        "INSERT INTO exclusao_de_contato"
        " (workspace_id, exclusao_id, alvo_tipo, alvo_id, autor, criada_em)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (ws, exclusao_id, *alvo, autor, em),
    )
    registrar_paginas(tx, ws, exclusao_id, anteriores)
    return exclusao_id


@traduzindo
def em_vigor(tx: sqlite3.Connection, ws: str, alvo: Alvo) -> str:
    """O registro que vale para um alvo já apagado."""
    (exclusao_id,) = tx.execute(
        "SELECT exclusao_id FROM exclusao_de_contato"
        " WHERE workspace_id = ? AND alvo_tipo = ? AND alvo_id = ?"
        " AND desfeita_em IS NULL",
        (ws, *alvo),
    ).fetchone()
    return str(exclusao_id)


@traduzindo
def registrar_paginas(
    tx: sqlite3.Connection, ws: str, exclusao_id: str, hashes: Collection[str]
) -> None:
    """Liga as páginas ao registro. A que já está nele fica como está."""
    tx.executemany(
        # `INSERT OR IGNORE` não serve: o gatilho da 0020 recusa a repetida antes.
        "INSERT INTO exclusao_de_contato_pagina (workspace_id, exclusao_id, sha256)"
        " SELECT ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM exclusao_de_contato_pagina"
        " WHERE workspace_id = ? AND exclusao_id = ? AND sha256 = ?)",
        [(ws, exclusao_id, sha) * 2 for sha in sorted(hashes)],
    )


@traduzindo
def pendentes(tx: sqlite3.Connection, ws: str) -> dict[Alvo, list[str]]:
    """Os alvos com exclusão incompleta e as páginas que falta apagar."""
    achados: dict[Alvo, list[str]] = {}
    for tipo, alvo_id, sha in tx.execute(
        "SELECT e.alvo_tipo, e.alvo_id, p.sha256 FROM exclusao_de_contato e"
        " LEFT JOIN exclusao_de_contato_pagina p USING (workspace_id, exclusao_id)"
        " WHERE e.workspace_id = ? AND e.concluida_em IS NULL ORDER BY p.sha256",
        (ws,),
    ):
        hashes = achados.setdefault((tipo, alvo_id), [])
        if sha is not None:
            hashes.append(sha)
    return achados


@traduzindo
def concluir(tx: sqlite3.Connection, ws: str, em: str) -> None:
    tx.execute(
        "UPDATE exclusao_de_contato SET concluida_em = ?"
        " WHERE workspace_id = ? AND concluida_em IS NULL",
        (em, ws),
    )


@traduzindo
def desfazer(tx: sqlite3.Connection, ws: str, alvo: Alvo, autor: str, em: str) -> int:
    return tx.execute(
        "UPDATE exclusao_de_contato SET desfeita_em = ?, desfeita_por = ?"
        " WHERE workspace_id = ? AND alvo_tipo = ? AND alvo_id = ?"
        " AND concluida_em IS NOT NULL AND desfeita_em IS NULL",
        (em, autor, ws, *alvo),
    ).rowcount


@traduzindo
def liberados(tx: sqlite3.Connection, ws: str) -> set[Alvo]:
    """Os alvos que tiveram exclusão e foram liberados com `desfazer-exclusao`."""
    return {
        (tipo, alvo_id)
        for tipo, alvo_id in tx.execute(
            "SELECT alvo_tipo, alvo_id FROM exclusao_de_contato WHERE workspace_id = ?"
            " GROUP BY alvo_tipo, alvo_id HAVING COUNT(*) = COUNT(desfeita_em)",
            (ws,),
        )
    }


@traduzindo
def anotadas(tx: sqlite3.Connection, ws: str, alvo: Alvo) -> set[str]:
    """As páginas ligadas à exclusão em vigor do alvo."""
    return {
        sha
        for (sha,) in tx.execute(
            "SELECT p.sha256 FROM exclusao_de_contato_pagina p"
            " JOIN exclusao_de_contato e USING (workspace_id, exclusao_id)"
            " WHERE e.workspace_id = ? AND e.alvo_tipo = ? AND e.alvo_id = ?"
            " AND e.desfeita_em IS NULL",
            (ws, *alvo),
        )
    }


@traduzindo
def anotadas_guardadas(
    tx: sqlite3.Connection, snap: sqlite3.Connection, ws: str
) -> set[str]:
    """As páginas ligadas a uma exclusão em vigor que ainda têm o conteúdo guardado."""
    anotadas = [
        sha
        for (sha,) in tx.execute(
            "SELECT DISTINCT p.sha256 FROM exclusao_de_contato_pagina p"
            " JOIN exclusao_de_contato e USING (workspace_id, exclusao_id)"
            " WHERE e.workspace_id = ? AND e.desfeita_em IS NULL",
            (ws,),
        )
    ]
    if not anotadas:
        return set()
    return {
        sha
        for (sha,) in snap.execute(
            "SELECT sha256 FROM conteudo WHERE workspace_id = ?"
            " AND sha256 IN (SELECT value FROM json_each(?))",
            (ws, json.dumps(anotadas)),
        )
    }


@traduzindo
def paginas_do_run(
    tx: sqlite3.Connection, ws: str, execucao: str, fontes: Collection[str]
) -> set[str]:
    """As páginas que uma investigação guardou dessas fontes."""
    marcas = ", ".join("?" * len(fontes))
    return {
        sha
        for (sha,) in tx.execute(
            "SELECT s.sha256 FROM snapshot s"  # noqa: S608 — só marcas de parâmetro.
            " JOIN source_occurrence o USING (workspace_id, occurrence_id)"
            f" WHERE o.workspace_id = ? AND o.execucao = ? AND o.fonte IN ({marcas})",
            (ws, execucao, *fontes),
        )
    }


@traduzindo
def zerar_wal(conexao: sqlite3.Connection) -> None:
    """Zera o WAL quando nenhuma outra conexão segura o arquivo; senão fica para depois."""
    with suppress(sqlite3.OperationalError):
        conexao.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()


# ---------------------------------------------------------------------------- leitura
@traduzindo
def ler(tx: sqlite3.Connection, ws: str) -> Tabelas:
    """Toda tabela do banco, pela lista dele mesmo: tabela nova entra sem mudar este código."""
    tabelas: Tabelas = {}
    for nome, sql in tx.execute(
        "SELECT name, sql FROM sqlite_master"
        " WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall():
        if nome in _FORA_DA_LEITURA:
            continue
        colunas = tx.execute(f'PRAGMA table_info("{nome}")').fetchall()
        pk = tuple(c[1] for c in sorted(colunas, key=lambda c: c[5]) if c[5])
        chaves = set(pk)
        for indice in tx.execute(f'PRAGMA index_list("{nome}")').fetchall():
            if indice[2]:
                campos = tx.execute(f'PRAGMA index_info("{indice[1]}")').fetchall()
                chaves.update(c[2] for c in campos if c[2])
        chaves.update(
            r[3] for r in tx.execute(f'PRAGMA foreign_key_list("{nome}")').fetchall()
        )
        tabelas[nome] = Tabela(
            tuple(c for c in pk if c != "workspace_id"),
            frozenset(chaves - {"workspace_id"}),
            {coluna: int(n) for coluna, n in _LIMITE.findall(sql)},
            todos(
                tx.execute(f'SELECT * FROM "{nome}" WHERE workspace_id = ?', (ws,))  # noqa: S608 — nome do próprio esquema.
            ),
        )
    return tabelas


def _linhas(tabelas: Tabelas, nome: str) -> list[dict[str, Any]]:
    tabela = tabelas.get(nome)
    return [] if tabela is None else tabela.linhas


def _alvo_da_linha(linha: dict[str, Any]) -> set[Alvo]:
    """O alvo que a própria linha nomeia. Observação pode não nomear nenhum (ADR 0010, regra 3)."""
    tipo = linha["alvo_tipo"]
    return {(tipo, linha["alvo_id"])} if tipo else set()


def _contatos_do_lead(tabelas: Tabelas) -> Iterator[tuple[str, set[Alvo]]]:
    """A observação sem alvo na página do próprio lead do Beta antigo é contato da empresa dele.

    Vale só para a exclusão: a observação continua sem alvo no banco (ADR 0010, regra 3).
    """
    leads = {
        f"{m['origem']}/{m['id_legado']}": m["company_id"]
        for m in _linhas(tabelas, "migracao_lead")
        if m["company_id"]
    }
    paginas = {
        s["occurrence_id"]: ("company", leads[s["referencia_de_origem"]])
        for s in _linhas(tabelas, "source_occurrence")
        if s["politica_fonte"] == POLITICA_DA_MIGRACAO
        and s["referencia_de_origem"] in leads
    }
    for o in _linhas(tabelas, "field_observation"):
        if not o["alvo_tipo"] and o["occurrence_id"] in paginas:
            yield o["observation_id"], {paginas[o["occurrence_id"]]}


class _Donos:
    """De qual alvo é cada linha, pelas ligações do próprio banco."""

    def __init__(self, tabelas: Tabelas) -> None:
        def alvos(nome: str, chave: str) -> dict[Any, set[Alvo]]:
            return {
                linha[chave]: _alvo_da_linha(linha) for linha in _linhas(tabelas, nome)
            }

        self.sem_alvo = {
            o["observation_id"]
            for o in _linhas(tabelas, "field_observation")
            if not o["alvo_tipo"]
        }
        self.claim = alvos("claim", "claim_id")
        self.observacao = alvos("field_observation", "observation_id")
        do_lead = dict(_contatos_do_lead(tabelas))
        self.observacao.update(do_lead)
        self.do_lead = frozenset(do_lead)  # observações sem alvo atribuídas ao lead
        self.qualificacao = alvos("qualification", "qualification_id")
        self.oportunidade = alvos("oportunidade", "oportunidade_id")
        self.gate = {
            g["gate_result_id"]: self.qualificacao.get(g["qualification_id"], set())
            for g in _linhas(tabelas, "gate_result")
        }
        self.confirmacao = {
            c["confirmacao_id"]: {("establishment", c["establishment_id"])}
            for c in _linhas(tabelas, "confirmacao_de_site")
        }
        self.legado = {
            (m["origem"], m["id_legado"]): {("company", m["company_id"])}
            for m in _linhas(tabelas, "migracao_lead")
            if m["company_id"]
        }
        self.evidencia: dict[Any, set[Alvo]] = {}
        for ref in _linhas(tabelas, "claim_evidence_ref"):
            self.evidencia.setdefault(ref["evidence_id"], set()).update(
                self.claim.get(ref["claim_id"], set())
            )
        self.pagina: dict[Any, set[Alvo]] = {}  # por snapshot_id ou occurrence_id
        for obs in _linhas(tabelas, "field_observation"):
            for chave in (obs["snapshot_id"], obs["occurrence_id"]):
                if chave is not None:
                    donos = self.observacao[obs["observation_id"]]
                    self.pagina.setdefault(chave, set()).update(donos)
        for evidencia in _linhas(tabelas, "claim_evidence"):
            donos = self.evidencia.setdefault(evidencia["evidence_id"], set())
            donos.update(self.observacao.get(evidencia["observation_id"], set()))
            self.pagina.setdefault(evidencia["snapshot_id"], set()).update(donos)

    def de(self, nome: str, linha: dict[str, Any]) -> set[Alvo]:
        if nome == "field_observation":
            return self.observacao[linha["observation_id"]]
        if "alvo_tipo" in linha:
            return _alvo_da_linha(linha)  # a linha diz de quem é, mesmo que de ninguém
        if linha.get("establishment_id"):
            return {("establishment", linha["establishment_id"])}
        if linha.get("company_id"):
            return {("company", linha["company_id"])}
        if nome not in ("evidence", "grafo_aresta"):
            donos = {
                *self.claim.get(linha.get("claim_id"), set()),
                *self.observacao.get(linha.get("observation_id"), set()),
                *self.evidencia.get(linha.get("evidence_id"), set()),
            }
            # A observação sem alvo não passa o contato a quem só divide a página com ela.
            if donos or linha.get("observation_id") in self.sem_alvo:
                return donos
        for mapa, coluna in (
            (self.qualificacao, "qualification_id"),
            (self.gate, "gate_result_id"),
            (self.oportunidade, "oportunidade_id"),
            (self.confirmacao, "confirmacao_id"),
        ):
            if linha.get(coluna) in mapa:
                return mapa[linha[coluna]]
        if nome == "registro_legado":
            return self.legado.get((linha["origem"], linha["id_legado"]), set())
        return {
            *self.pagina.get(linha.get("snapshot_id"), set()),
            *self.pagina.get(linha.get("occurrence_id"), set()),
        }


def _confirmacoes_vigentes(tabelas: Tabelas) -> Iterator[dict[str, Any]]:
    desfeitas = {
        d["confirmacao_id"] for d in _linhas(tabelas, "confirmacao_de_site_desfeita")
    }
    for confirmacao in _linhas(tabelas, "confirmacao_de_site"):
        if confirmacao["confirmacao_id"] not in desfeitas:
            yield confirmacao


def donos_das_paginas(tabelas: Tabelas) -> dict[str, set[Alvo]]:
    """Que alvos cada página guardada sustenta, pelo resumo dos bytes dela."""
    donos = _Donos(tabelas)
    confirmados: dict[str, set[Alvo]] = {}
    for c in _confirmacoes_vigentes(tabelas):
        confirmados.setdefault(c["evidence_id"], set()).add(
            ("establishment", c["establishment_id"])
        )
    por_pagina: dict[Any, set[Alvo]] = {}
    for evidencia in _linhas(tabelas, "claim_evidence"):
        por_pagina.setdefault(evidencia["snapshot_id"], set()).update(
            confirmados.get(evidencia["evidence_id"], set())
        )
    achados: dict[str, set[Alvo]] = {}
    for snapshot in _linhas(tabelas, "snapshot"):
        de = achados.setdefault(snapshot["sha256"], set())
        for chave in (snapshot["snapshot_id"], snapshot["occurrence_id"]):
            de.update(donos.pagina.get(chave, set()))
        de.update(por_pagina.get(snapshot["snapshot_id"], set()))
    return achados


def sites_dos_alvos(
    tabelas: Tabelas,
    lidas: Mapping[Alvo, Collection[str]],
    fontes: Collection[str],
) -> dict[Alvo, set[str]]:
    """Os endereços de cada alvo: os das páginas de site que o sustentam ou foram lidas para ele
    (`lidas`, por snapshot), o site confirmado e o do cadastro antigo. Alvo `company` inclui as
    unidades dele.
    """
    donos = _Donos(tabelas)
    estabelecimentos = _linhas(tabelas, "establishment")
    ocorrencia_de = {
        s["snapshot_id"]: s["occurrence_id"] for s in _linhas(tabelas, "snapshot")
    }
    achados: dict[Alvo, set[str]] = {}
    for alvo, paginas in lidas.items():
        tipo, alvo_id = alvo
        alvos = {alvo}
        empresas = {alvo_id}
        if tipo == "company":
            alvos |= {
                ("establishment", e["establishment_id"])
                for e in estabelecimentos
                if e["company_id"] == alvo_id
            }
        else:
            empresas = {
                e["company_id"]
                for e in estabelecimentos
                if e["establishment_id"] == alvo_id
            }
        chaves = {c for c, de in donos.pagina.items() if de & alvos} | set(paginas)
        chaves |= {ocorrencia_de[c] for c in chaves if c in ocorrencia_de}
        enderecos = achados.setdefault(alvo, set())
        for o in _linhas(tabelas, "source_occurrence"):
            if o["occurrence_id"] in chaves and o["fonte"] in fontes:
                enderecos.add(o["referencia_de_origem"])
                if o["recurso_tipo"] == "dominio":
                    enderecos.add(o["recurso_valor"])
        enderecos.update(
            c["dominio"]
            for c in _confirmacoes_vigentes(tabelas)
            if ("establishment", c["establishment_id"]) in alvos
        )
        enderecos.update(
            m["dominio_legado"]
            for m in _linhas(tabelas, "migracao_lead")
            if m["company_id"] in empresas and m["dominio_legado"]
        )
    return achados


# ---------------------------------------------------------------------------- plano
def _texto_livre(nome: str, coluna: str) -> bool:
    if (nome, coluna) == ("grafo_aresta", "evidence_id"):
        return True
    return not (
        coluna in _TECNICAS
        or coluna.endswith(("_id", "_em", "_sha256"))
        or coluna.startswith("chave_")
    )


class _Montagem:
    def __init__(self, tabelas: Tabelas, detector: Detector) -> None:
        self.tabelas = tabelas
        self.detector = detector
        self.donos = _Donos(tabelas)
        self.trocas: Trocas = {}
        self.com_contato: set[tuple[str, int]] = set()
        self.resumos: dict[str, str] = {}
        self._nomes: dict[str, str] = {}
        self._usados = {
            linha[c]
            for t in tabelas.values()
            for linha in t.linhas
            for c in t.chaves
            if isinstance(linha[c], str)
        }

    def linhas(self, nome: str) -> Iterator[tuple[int, dict[str, Any]]]:
        yield from enumerate(_linhas(self.tabelas, nome))

    def trocar(self, nome: str, i: int, coluna: str, novo: Any) -> None:
        if self.tabelas[nome].linhas[i][coluna] != novo:
            self.trocas.setdefault((nome, i), {})[coluna] = novo

    def resumo(self, antigo: str) -> str:
        """Resumo apagado. Resumos iguais continuam iguais entre si."""
        if antigo.startswith(RESUMO_APAGADO):
            return antigo
        return self.resumos.setdefault(antigo, RESUMO_APAGADO + secrets.token_hex(8))

    def apagar_resumo(self, nome: str, i: int, coluna: str) -> None:
        antigo = self.tabelas[nome].linhas[i][coluna]
        if antigo:
            self.trocar(nome, i, coluna, self.resumo(antigo))

    def _sem_contato(self, nome: str, coluna: str, texto: str) -> str:
        novo = self.detector.apagar(texto)
        limite = self.tabelas[nome].limites.get(coluna)
        if limite is None or len(novo) <= limite:
            return novo
        inicio = texto.lstrip()[:1]
        if inicio == "{":
            return f'{{"apagado": "{MARCADOR}"}}'
        return f'["{MARCADOR}"]' if inicio == "[" else MARCADOR

    def _renomear(self, antigo: str, base: str) -> str:
        """Chave nova sem colisão; o mesmo texto vira sempre o mesmo, em toda tabela."""
        novo = self._nomes.get(antigo)
        if novo is None:
            novo, n = base, 1
            while novo in self._usados:
                n += 1
                # O número entra junto do marcador: uma lista JSON continua válida.
                marcado = base.replace(MARCADOR, f"{MARCADOR}~{n}", 1)
                novo = marcado if marcado != base else f"{base}~{n}"
            self._usados.add(novo)
            self._nomes[antigo] = novo
        return novo

    def valores(self, alvo: Alvo) -> None:
        """Claim, observação, vínculo e revisão: o valor vira o marcador, com o resumo dele."""
        do_alvo, claims = self._contatos_em("claim", "claim_id", alvo)
        _, observacoes = self._contatos_em("field_observation", "observation_id", alvo)
        self._ligados_ao_claim(do_alvo, claims)
        evidencias = {
            ref["evidence_id"]
            for _, ref in self.linhas("claim_evidence_ref")
            if ref["claim_id"] in claims
        }
        self._trechos(evidencias, observacoes)

    def _contatos_em(
        self, nome: str, chave: str, alvo: Alvo
    ) -> tuple[set[str], set[str]]:
        """Os Claims ou observações que são contato do alvo, e todos os que perdem o valor."""
        do_alvo: set[str] = set()
        trocados: set[str] = set()
        for i, linha in self.linhas(nome):
            seu = (
                alvo in self.donos.de(nome, linha)
                and linha["campo"] in _CAMPOS_DE_CONTATO
            )
            achou = self.detector.tem(linha["valor"])
            if seu:
                do_alvo.add(linha[chave])
            if seu or achou:
                self.trocar(nome, i, "valor", MARCADOR)
                trocados.add(linha[chave])
            if achou:
                self.com_contato.add((nome, i))
        return do_alvo, trocados

    def _ligados_ao_claim(self, do_alvo: set[str], trocados: set[str]) -> None:
        """Revisão e vínculo acompanham o valor do Claim."""
        for nome, coluna in (
            ("claim_evidence_ref", "valor_evidenciado"),
            ("claim_revision", "valor_corrigido"),
        ):
            for i, linha in self.linhas(nome):
                valor = linha[coluna]
                achou = valor is not None and self.detector.tem(valor)
                if achou:
                    self.com_contato.add((nome, i))
                sem_valor = valor is None and linha["claim_id"] in trocados
                if linha["claim_id"] in do_alvo or achou or sem_valor:
                    self._apagar_ligado(nome, i, coluna, valor)
        for i, ref in self.linhas("claim_evidence_ref"):
            if ref["valor_sha256"] in self.resumos:
                self.apagar_resumo("claim_evidence_ref", i, "valor_sha256")

    def _apagar_ligado(self, nome: str, i: int, coluna: str, valor: Any) -> None:
        if valor is not None:
            self.trocar(nome, i, coluna, MARCADOR)
        if nome == "claim_evidence_ref":
            self.apagar_resumo(nome, i, "valor_sha256")

    def _trechos(self, evidencias: set[str], observacoes: set[str]) -> None:
        """O trecho com o contato sai inteiro e vira restrito; o resumo dele também.

        O que era aberto fica com `TRECHO_APAGADO`, para não restringir a fonte inteira (#200).
        O que já era restrito não ganha essa marca: continua contando para a fonte dele.
        """
        abertos: set[str] = set()
        for i, linha in self.linhas("claim_evidence"):
            trecho = linha["trecho"]
            if trecho is not None and self.detector.tem(trecho):
                self.com_contato.add(("claim_evidence", i))
                self.trocar("claim_evidence", i, "trecho", None)
                self.trocar("claim_evidence", i, "restrita", 1)
                self.trocar("claim_evidence", i, "trecho_sha256", TRECHO_APAGADO)
                abertos.add(linha["trecho_sha256"])
        restritas = [
            (i, linha)
            for i, linha in self.linhas("claim_evidence")
            if linha["trecho"] is None
        ]
        # Junta os resumos antes de trocar: a ordem das linhas não muda o resultado.
        antigos = abertos | {
            linha["trecho_sha256"]
            for _, linha in restritas
            if linha["evidence_id"] in evidencias
            or linha["observation_id"] in observacoes
        }
        for i, linha in restritas:
            resumo = linha["trecho_sha256"]
            if resumo in antigos or resumo in self.resumos:
                self.apagar_resumo("claim_evidence", i, "trecho_sha256")

    def textos(self) -> None:
        """Todo o resto: só o contato vira o marcador."""
        for nome, tabela in self.tabelas.items():
            if nome.startswith(_HISTORICO):
                continue
            for i, linha in enumerate(tabela.linhas):
                for coluna, valor in linha.items():
                    if (
                        not isinstance(valor, str)
                        or (nome, coluna) in _VALORES
                        or (nome, coluna) == ("claim_evidence", "trecho")
                        or not _texto_livre(nome, coluna)
                        or not self.detector.tem(valor)
                    ):
                        continue
                    novo = self._sem_contato(nome, coluna, valor)
                    if coluna in tabela.chaves:
                        novo = self._renomear(valor, novo)
                    self.trocar(nome, i, coluna, novo)
                    if coluna not in _AUTORIA:
                        self.com_contato.add((nome, i))
        for i, _ in self.linhas("registro_legado"):
            if ("registro_legado", i) in self.trocas:
                self.apagar_resumo("registro_legado", i, "sha256")

    def marcas(self, alvos: frozenset[Alvo]) -> None:
        """Os resumos que os gates e as análises fizeram dos valores.

        Dos alvos, saem todos. De quem só cita ou usa um trecho que ganhou resumo novo, saem os que
        juntam o antigo: a marca da citação, a chave daquela qualificação e as das análises.
        """
        trocadas = {
            self.tabelas[nome].linhas[i]["evidence_id"]
            for (nome, i), colunas in self.trocas.items()
            if nome == "claim_evidence" and "trecho_sha256" in colunas
        }
        usam = {a for e in trocadas for a in self.donos.evidencia.get(e, ())}
        citacoes = {
            linha["gate_result_id"]
            for _, linha in self.linhas("gate_result_evidencia")
            if linha["evidence_id"] in trocadas
        }
        citantes = {
            linha["qualification_id"]
            for _, linha in self.linhas("gate_result")
            if linha["gate_result_id"] in citacoes
        }
        for nome, coluna, de_quem in (
            ("gate_result_claim", "marca", alvos),
            ("gate_result_evidencia", "marca", alvos),
            ("qualification", "chave_da_entrada", alvos),
            ("oportunidade", "chave_de_entrada", alvos | usam),
            ("oportunidade_fit", "chave_do_fit", alvos | usam),
        ):
            for i, linha in self.linhas(nome):
                if (
                    self.donos.de(nome, linha) & de_quem
                    or linha.get("evidence_id") in trocadas
                    or linha.get("qualification_id") in citantes
                ):
                    self.apagar_resumo(nome, i, coluna)

    def _investigacoes(self, alvos: frozenset[Alvo], ocorrencias: set[str]) -> set[str]:
        """As investigações ligadas aos alvos ou às linhas trocadas."""
        runs = {
            self.tabelas[nome].linhas[i].get(coluna) or ""
            for nome, i in self.trocas
            for coluna in ("investigation_run_id", "execucao_id", "execucao")
        }
        runs.update(
            linha["investigation_run_id"]
            for _, linha in self.linhas("qualification_execucao")
            if self.donos.de("qualification_execucao", linha) & alvos
        )
        ids = [alvo_id for _, alvo_id in alvos]
        runs.update(
            linha["investigation_run_id"]
            for _, linha in self.linhas("work_item")
            for texto in [f"{linha['checkpoint']} {linha['resultado_parcial']}"]
            if any(alvo_id in texto for alvo_id in ids)
        )
        runs.update(
            linha["investigation_run_id"]
            for _, linha in self.linhas("investigation_run")
            if self.donos.legado.get((linha["origem"], linha["id_legado"]), set())
            & alvos
        )
        runs.update(
            linha["execucao"]
            for _, linha in self.linhas("source_occurrence")
            if linha["occurrence_id"] in ocorrencias
        )
        return runs - {""}

    def execucoes(self, alvos: frozenset[Alvo], ocorrencias: set[str]) -> None:
        """Nas investigações ligadas aos alvos, apaga o que resume um endereço ou trecho lido."""
        runs = self._investigacoes(alvos, ocorrencias)
        for nome, coluna_do_run in (
            ("grafo_descarte", "investigation_run_id"),
            ("grafo_aresta", "investigation_run_id"),
            ("grafo_acao", "investigation_run_id"),
            ("work_item", "investigation_run_id"),
            ("run_event", "execucao_id"),
        ):
            for i, linha in self.linhas(nome):
                if linha[coluna_do_run] in runs:
                    self._sem_resumo_de_endereco(nome, i, linha)

    def _sem_resumo_de_endereco(self, nome: str, i: int, linha: dict[str, Any]) -> None:
        if nome == "grafo_descarte":
            self.apagar_resumo(nome, i, "recurso_sha256")
        atual = {**linha, **self.trocas.get((nome, i), {})}
        for coluna, valor in atual.items():
            if isinstance(valor, str):
                novo = _DO_SITE.sub(self._novo_do_site, valor)
                self.trocar(nome, i, coluna, _RECURSO.sub(self._novo_recurso, novo))

    def _novo_recurso(self, achado: re.Match[str]) -> str:
        return achado[1] + self.resumo(achado[2])

    def _novo_do_site(self, achado: re.Match[str]) -> str:
        return self._renomear(achado[0], f"site:{MARCADOR}")


def planejar(
    tabelas: Tabelas, detector: Detector, alvo: Alvo, paginas: Collection[str]
) -> Plano:
    """As trocas para tirar o contato das linhas, sem gravar. `paginas`: hashes que o contêm."""
    montagem = _Montagem(tabelas, detector)
    montagem.valores(alvo)
    montagem.textos()
    donos = montagem.donos
    alvos = {alvo}
    # Só divide o contato quem o tinha nas próprias linhas; dividir a página não basta.
    for nome, i in montagem.com_contato:
        alvos |= donos.de(nome, tabelas[nome].linhas[i])
    ocorrencias = {
        s["occurrence_id"]
        for s in _linhas(tabelas, "snapshot")
        if s["sha256"] in paginas
    }
    montagem.marcas(frozenset(alvos))
    montagem.execucoes(frozenset(alvos), ocorrencias)
    observacoes = _linhas(tabelas, "field_observation")
    sem_alvo = sum(
        1
        for nome, i in montagem.trocas
        if nome == "field_observation"
        and observacoes[i]["observation_id"] in donos.do_lead
    )
    return Plano(montagem.trocas, frozenset(alvos), sem_alvo)


# ---------------------------------------------------------------------------- o que se sabe
def _contatos_do_registro(texto: str) -> Iterator[tuple[str, str]]:
    """(campo, valor) da lista `contatos` de um registro do Beta antigo."""
    try:
        registro = json.loads(texto)
    except ValueError:
        return
    contatos = registro.get("contatos") if isinstance(registro, dict) else None
    if not isinstance(contatos, dict):
        return
    for campo, lista, chaves in (
        ("telefone", contatos.get("telefones"), ("numero", "e164")),
        ("email", contatos.get("emails"), ("email",)),
    ):
        for item in lista if isinstance(lista, list) else []:
            for chave in chaves if isinstance(item, dict) else ():
                valor = item.get(chave)
                if isinstance(valor, str) and valor.strip() not in ("", MARCADOR):
                    yield campo, valor


def _contatos_das_linhas(
    tabelas: Tabelas, donos: _Donos, alvo: Alvo, campos: dict[str, str]
) -> Iterator[tuple[str, str]]:
    """Claims e observações de contato do alvo; anota em `campos` o campo de cada Claim."""
    for nome in ("claim", "field_observation"):
        for linha in _linhas(tabelas, nome):
            if linha["campo"] not in _CAMPOS_DE_CONTATO or alvo not in donos.de(
                nome, linha
            ):
                continue
            if nome == "claim":
                campos[linha["claim_id"]] = linha["campo"]
            if linha["valor"] != MARCADOR:
                yield linha["campo"], linha["valor"]


def _contatos_das_claims(
    tabelas: Tabelas, campos: dict[str, str]
) -> Iterator[tuple[str, str]]:
    """O valor corrigido e o evidenciado das Claims de contato anotadas em `campos`."""
    for nome, coluna in (
        ("claim_revision", "valor_corrigido"),
        ("claim_evidence_ref", "valor_evidenciado"),
    ):
        for linha in _linhas(tabelas, nome):
            campo = campos.get(linha["claim_id"])
            if campo and linha[coluna] not in (None, MARCADOR):
                yield campo, linha[coluna]


def valores_de_contato(tabelas: Tabelas, alvo: Alvo) -> Iterator[tuple[str, str]]:
    """(campo, valor) dos telefones e e-mails do alvo, com as revisões e os vínculos deles.

    Os de uma empresa do Beta antigo também saem do registro legado dela.
    """
    donos = _Donos(tabelas)
    campos: dict[str, str] = {}
    yield from _contatos_das_linhas(tabelas, donos, alvo, campos)
    for linha in _linhas(tabelas, "registro_legado"):
        if alvo in donos.de("registro_legado", linha):
            yield from _contatos_do_registro(linha["registro"])
    yield from _contatos_das_claims(tabelas, campos)


def textos_do_alvo(tabelas: Tabelas, alvo: Alvo) -> Iterator[str]:
    """Os textos livres das linhas do alvo, para achar o contato que só aparece neles."""
    donos = _Donos(tabelas)
    for nome, tabela in tabelas.items():
        for linha in tabela.linhas:
            if alvo not in donos.de(nome, linha):
                continue
            for coluna, valor in linha.items():
                if coluna in _AUTORIA or not _texto_livre(nome, coluna):
                    continue
                if isinstance(valor, str):
                    yield valor


def textos_do_historico(tabelas: Tabelas) -> Iterator[str]:
    """Os textos do histórico de vendas guardado: nada deles é trocado, só conferido."""
    for nome, tabela in tabelas.items():
        if not nome.startswith(_HISTORICO):
            continue
        for linha in tabela.linhas:
            for coluna, valor in linha.items():
                if isinstance(valor, str) and _texto_livre(nome, coluna):
                    yield valor


def paginas(snap: sqlite3.Connection, ws: str) -> Iterator[tuple[str, bytes]]:
    """(sha256, conteúdo) das páginas guardadas do Workspace, uma de cada vez na memória."""
    hashes = snap.execute(
        "SELECT sha256 FROM conteudo WHERE workspace_id = ? ORDER BY sha256", (ws,)
    ).fetchall()
    for (sha,) in hashes:
        tamanho, dados = snap.execute(
            "SELECT tamanho, dados FROM conteudo WHERE workspace_id = ? AND sha256 = ?",
            (ws, sha),
        ).fetchone()
        yield sha, descomprimir_pagina(sha, tamanho, dados)


# ---------------------------------------------------------------------------- gravação
def gravar(tx: sqlite3.Connection, ws: str, tabelas: Tabelas, trocas: Trocas) -> None:
    """Grava linha a linha pela chave primária, dentro da transação de quem chama."""
    tx.execute("PRAGMA defer_foreign_keys = ON")
    for (nome, i), colunas in trocas.items():
        tabela = tabelas[nome]
        linha = tabela.linhas[i]
        novas = ", ".join(f'"{c}" = ?' for c in colunas)
        onde = "".join(f' AND "{c}" = ?' for c in tabela.pk)
        try:
            cursor = tx.execute(
                f'UPDATE "{nome}" SET {novas} WHERE workspace_id = ?{onde}',  # noqa: S608 — nomes do próprio esquema.
                (*colunas.values(), ws, *(linha[c] for c in tabela.pk)),
            )
        except sqlite3.Error:
            raise ErroPersistencia(
                f"O banco recusou a troca em {nome} ({', '.join(colunas)}); nada mudou."
            ) from None
        if cursor.rowcount != 1:
            raise ErroPersistencia(f"Uma linha de {nome} não foi achada; nada mudou.")
