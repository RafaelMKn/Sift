"""Apoio dos testes do alvo e do cadastro (#355): candidatos, linhas da RFB e processos.

Só dados sintéticos: os CNPJs saem de um contador, com dígitos verificadores calculados, e os
municípios são fictícios. O banco é um SQLite temporário e nada abre rede.
"""

import multiprocessing
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from catalogo_sintetico import MUNICIPIOS, _digito, estabelecimento

from raio_x.catalogo import Estabelecimento, fonte_rfb
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.discovery import Candidato, ResolvedorDeEmpresas
from raio_x.empresas import ServicoEmpresas
from raio_x.execucao.alvo import AlvoResolvido, resolver
from raio_x.execucao.cadastro import LerCadastro, LinhaDoCadastro

WS_A = "ws-a"
WS_B = "ws-b"
AGORA = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
VERSAO = "2026-12"
CODIGO, MUNICIPIO = MUNICIPIOS[0]
OUTRO_CODIGO, OUTRO_MUNICIPIO = MUNICIPIOS[1]
CPF_SINTETICO = "123.456.789-09"


def cnpj_de(n: int, ordem: int = 1) -> str:
    """CNPJ sintético da empresa `n`; `ordem` é o número da filial (a matriz é a 1)."""
    corpo = f"{9_000_0000 + n:08d}{ordem:04d}"
    corpo += _digito(corpo)
    return corpo + _digito(corpo)


def linha(n: int, ordem: int = 1, **sobre: Any) -> Estabelecimento:
    campos: dict[str, Any] = {
        "cnpj": cnpj_de(n, ordem),
        "situacao_cadastral": "ativa",
        "municipio_codigo": CODIGO,
        "municipio_nome": MUNICIPIO,
    }
    return Estabelecimento(**estabelecimento(n, **{**campos, **sobre}))


def leitura(*linhas: Estabelecimento, versao: str = VERSAO) -> LerCadastro:
    """A leitura injetada, sobre linhas em memória."""
    por_cnpj = {e.cnpj: e for e in linhas}

    def ler(cnpj: str) -> LinhaDoCadastro | None:
        achada = por_cnpj.get(cnpj)
        if achada is None:
            return None
        return LinhaDoCadastro(achada, fonte_rfb(versao).fonte, versao)

    return ler


def nao_ler(_cnpj: str) -> LinhaDoCadastro | None:
    raise AssertionError("o cadastro não devia ser lido")


def candidato_rfb(n: int, ordem: int = 1, **sobre: Any) -> Candidato:
    cnpj = cnpj_de(n, ordem)
    campos: dict[str, Any] = {
        "fonte": "rfb",
        "chave": cnpj,
        "cnpj": cnpj,
        "nome": f"Loja Sintética {n:04d}-{ordem}",
        "uf": "RJ",
        "municipio_codigo": CODIGO,
        "municipio_nome": MUNICIPIO,
    }
    return Candidato(**{**campos, **sobre})


def candidato_osm(n: int, **sobre: Any) -> Candidato:
    campos: dict[str, Any] = {
        "fonte": "osm",
        "chave": f"node:{5000 + n}",
        "nome": f"Ponto Sintético {n:04d}",
        "uf": "RJ",
        "municipio_nome": MUNICIPIO,
    }
    return Candidato(**{**campos, **sobre})


@dataclass(frozen=True)
class Contagem:
    companies: int
    unidades: int
    aliases: int


def contar(arm: ArmazenamentoSqlite, ws: str = WS_A) -> Contagem:
    def total(tabela: str) -> int:
        consulta = f"SELECT count(*) FROM {tabela} WHERE workspace_id = ?"  # noqa: S608
        return int(arm.tx.execute(consulta, (ws,)).fetchone()[0])

    return Contagem(total("company"), total("establishment"), total("alias"))


def resolver_em(
    arm: ArmazenamentoSqlite,
    candidato: Candidato,
    *,
    ws: str = WS_A,
    cnpjs_do_site: Iterable[str] = (),
    ler_cadastro: LerCadastro = nao_ler,
    **sobre: Any,
) -> AlvoResolvido:
    argumentos: dict[str, Any] = {
        "workspace_id": ws,
        "empresas": ServicoEmpresas(arm.empresas),
        "resolvedor": ResolvedorDeEmpresas(arm.empresas, ws),
        "cnpjs_do_site": cnpjs_do_site,
        "ler_cadastro": ler_cadastro,
        "transacao": arm.execucao.transacao_atomica,
    }
    return resolver(candidato, **{**argumentos, **sobre})


# ------------------------------------------------------------------ processos de verdade
def _trabalhador(pasta: str, candidatos: Any, barreira: Any, saida: Any) -> None:
    arm = ArmazenamentoSqlite.abrir(Path(pasta))
    try:
        achados = []
        for candidato in candidatos:
            barreira.wait(timeout=60)
            alvo = resolver_em(arm, candidato)
            assert alvo.alvo is not None
            achados.append((alvo.company_id, alvo.alvo.tipo, alvo.alvo.id))
        saida.put(achados)
    except BaseException as erro:
        # Solta o outro processo e avisa o pai na hora, em vez de deixar os dois esperando.
        barreira.abort()
        saida.put(type(erro).__name__)
        raise
    finally:
        arm.fechar()


def resolver_em_dois_processos(
    pasta: Path, primeiro: list[Candidato], segundo: list[Candidato]
) -> tuple[list[Any], list[Any]]:
    """Um processo por lista, cada um com a própria conexão; a barreira os alinha a cada candidato."""
    contexto = multiprocessing.get_context("spawn")
    barreira = contexto.Barrier(2)
    saidas = [contexto.Queue(), contexto.Queue()]
    processos = [
        contexto.Process(target=_trabalhador, args=(str(pasta), lista, barreira, saida))
        for lista, saida in zip((primeiro, segundo), saidas, strict=True)
    ]
    for processo in processos:
        processo.start()
    try:
        um, outro = (saida.get(timeout=120) for saida in saidas)
        assert isinstance(um, list) and isinstance(outro, list), (um, outro)
        for processo in processos:
            processo.join(timeout=60)
        assert [p.exitcode for p in processos] == [0, 0]
        return um, outro
    finally:
        for processo in processos:
            if processo.is_alive():
                processo.kill()
                processo.join()
