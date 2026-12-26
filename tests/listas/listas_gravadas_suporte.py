"""Banco SQLite sintético para os testes de gravação das listas (#320). Nenhum dado real."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path

from raio_x.db.sqlite import ARQUIVO_TRANSACIONAL, ArmazenamentoSqlite
from raio_x.empresas import Alvo
from raio_x.listas import Chave, ContatosDoAlvo, LeadList, MotivoDoHistorico
from raio_x.listas.servico import ListasGravadas

WS_A, WS_B = "ws-a", "ws-b"
INICIO = datetime(2026, 1, 15, 12, tzinfo=UTC)
OFERTA, ESCOPO, LISTA = "oferta-1", "geral", "lista-1"
TELEFONE, TELEFONE_GRAVADO = "(11) 5555-0101", "+551155550101"
EMAIL = "contato@example.com"
INVALIDO = "555-marcador-sintetico"
TABELAS = (
    "lead_list",
    "list_membership",
    "list_membership_evento",
    "delivery_history",
    "contact_block",
)


def alvo(numero: int = 1, ws: str = WS_A) -> Alvo:
    return Alvo("company", f"empresa-{numero}-{ws}")


def chave(numero: int = 1, ws: str = WS_A) -> Chave:
    return Chave(alvo(numero, ws), OFERTA, ESCOPO)


@dataclass
class Situacao:
    estado: str


def semear(pasta: Path) -> None:
    """Três Companies e a mesma lista em cada Workspace."""
    banco = Banco(pasta)
    for ws in (WS_A, WS_B):
        for numero in (1, 2, 3):
            banco.empresa(ws, alvo(numero, ws).id)
        banco.listas.gravar_lista(LeadList(ws, LISTA, OFERTA, "Lista", INICIO))
    banco.arm.fechar()


class Banco:
    """Uma conexão ao banco da pasta, com relógio, qualificação e contatos de mentira."""

    def __init__(self, pasta: Path, prefixo: str = "id") -> None:
        self.pasta = pasta
        self.arm = ArmazenamentoSqlite.abrir(pasta)
        self.agora = INICIO
        self.estados: dict[str, str] = {}
        self.contatos: dict[str, ContatosDoAlvo] = {}
        ids = count(1)
        self.listas = ListasGravadas(
            self.arm.listas,
            vigente=self.vigente,
            contatos=self.contatos_de,
            agora=self.relogio,
            novo_id=lambda: f"{prefixo}-{next(ids)}",
        )

    def relogio(self) -> datetime:
        self.agora += timedelta(seconds=1)
        return self.agora

    def vigente(self, ws: str, do: Alvo, oferta_id: str) -> Situacao | None:
        return Situacao(self.estados.get(do.id, "actionable"))

    def contatos_de(self, ws: str, do: Alvo) -> tuple[str | None, ContatosDoAlvo]:
        return None, self.contatos.get(do.id, ContatosDoAlvo())

    def empresa(self, ws: str, company_id: str) -> None:
        self.arm.empresas.inserir_company(
            ws, company_id, "Empresa Sintética", None, INICIO.isoformat()
        )

    def incluir(self, numero: int = 1, ws: str = WS_A, lista: str = LISTA):
        return self.listas.incluir(
            ws, lista, chave(numero, ws), motivo=MotivoDoHistorico.SELECAO
        )

    def acionaveis(self, ws: str = WS_A) -> list[str]:
        projecao = self.listas.projetar(ws, LISTA)
        return [lead.vinculo.chave.alvo.id for lead in projecao.acionaveis]

    def contar(self, tabela: str) -> int:
        return int(
            self.arm.tx.execute(f"SELECT count(*) FROM {tabela}").fetchone()[0]  # noqa: S608 — nome fixo do teste.
        )


@contextmanager
def sql_cru(pasta: Path, *, pragmas: bool) -> Iterator[sqlite3.Connection]:
    """Conexão de fora do Sift, com ou sem os PRAGMA que ele liga."""
    conexao = sqlite3.connect(pasta / ARQUIVO_TRANSACIONAL, isolation_level=None)
    try:
        for nome in ("foreign_keys", "recursive_triggers"):
            conexao.execute(f"PRAGMA {nome} = {'ON' if pragmas else 'OFF'}")
        yield conexao
    finally:
        conexao.close()
