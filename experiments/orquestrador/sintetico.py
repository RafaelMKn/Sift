"""Amostra sintética de quatro nichos: candidatos, sites em memória e gabarito (#51).

Tudo sai da semente. Os domínios são subdomínios de `example.com` e `example.org`, reservados, os
nomes e os CNPJs são inventados e nenhuma requisição sai da memória do processo. O tamanho
das páginas de cada nicho é uma escolha deste experimento, não uma medida de sites reais.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass

import httpx

NICHOS = ("ecommerce", "b2b_servicos", "clinica", "saas")
# O que o site do candidato mostra, e portanto o que cada política consegue achar.
PERFIS = (
    "principal",  # o CNPJ certo está no site principal
    "secundario",  # só o segundo domínio traz o CNPJ certo
    "terceiro_no_principal",  # o principal traz o CNPJ de outra empresa; o segundo, o certo
    "ausente",  # nenhum dos dois traz CNPJ
    "principal_indisponivel",  # o principal responde 503; o segundo traz o certo
)
# Bytes de enchimento por página, (mínimo, máximo).
_ENCHIMENTO = {
    "ecommerce": (20_000, 60_000),
    "b2b_servicos": (4_000, 12_000),
    "clinica": (2_000, 8_000),
    "saas": (10_000, 30_000),
}
_PESOS_1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
_PESOS_2 = (6, *_PESOS_1)


def cnpj_ficticio(n: int) -> str:
    """CNPJ de dígitos verificadores válidos sobre uma raiz inventada a partir de `n`."""
    base = f"{n:08d}0001"
    for pesos in (_PESOS_1, _PESOS_2):
        resto = sum(int(d) * p for d, p in zip(base, pesos, strict=True)) % 11
        base += str(0 if resto < 2 else 11 - resto)
    return base


def _formatado(cnpj: str) -> str:
    return f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}"


@dataclass(frozen=True)
class Candidato:
    numero: int
    nicho: str
    perfil: str
    dominios: tuple[str, str]
    cnpj: str  # o gabarito; o candidato entra na prospecção sem CNPJ

    @property
    def identidade(self) -> str:
        return f"osm:node:{self.numero}"


@dataclass(frozen=True)
class Amostra:
    semente: int
    candidatos: tuple[Candidato, ...]
    paginas: dict[str, dict[str, bytes | None]]  # host -> caminho -> corpo (None: 503)


def _html(texto: str, enchimento: int, links: tuple[str, ...] = ()) -> bytes:
    ancoras = "".join(f'<a href="/{c}">{c}</a>' for c in links)
    recheio = ("conteudo sintetico " * (enchimento // 19 + 1))[:enchimento]
    return (
        f'<html><head><meta charset="utf-8"></head><body>{ancoras}<p>{texto}</p>'
        f"<p>{recheio}</p></body></html>"
    ).encode()


def _site(sorteio: random.Random, nicho: str, texto: str) -> dict[str, bytes | None]:
    links = ("contato", "sobre")[: sorteio.randint(0, 2)]
    tamanho = _ENCHIMENTO[nicho]
    site: dict[str, bytes | None] = {
        "/": _html(texto, sorteio.randint(*tamanho), links)
    }
    for caminho in links:
        site[f"/{caminho}"] = _html("Pagina interna", sorteio.randint(*tamanho))
    return site


def gerar(semente: int, por_perfil: int = 2) -> Amostra:
    """`por_perfil` candidatos de cada perfil em cada nicho, em ordem embaralhada pela semente."""
    if por_perfil < 1:
        raise ValueError("por_perfil deve ser pelo menos 1")
    sorteio = random.Random(semente)  # noqa: S311 — amostra reproduzível, não é segredo.
    casos = [(n, p) for n in NICHOS for p in PERFIS for _ in range(por_perfil)]
    sorteio.shuffle(casos)
    candidatos: list[Candidato] = []
    paginas: dict[str, dict[str, bytes | None]] = {}
    for numero, (nicho, perfil) in enumerate(casos, start=1):
        principal, segundo = f"c{numero}.example.com", f"c{numero}.example.org"
        certo = cnpj_ficticio(10_000 + numero)
        outro = cnpj_ficticio(90_000 + numero)
        com_certo = f"Empresa ficticia CNPJ {_formatado(certo)}"
        sem = "Empresa ficticia"
        textos = {
            "principal": (com_certo, sem),
            "secundario": (sem, com_certo),
            "terceiro_no_principal": (
                f"Site feito por outra CNPJ {_formatado(outro)}",
                com_certo,
            ),
            "ausente": (sem, sem),
            "principal_indisponivel": (None, com_certo),
        }[perfil]
        for host, texto in zip((principal, segundo), textos, strict=True):
            paginas[host] = (
                {"/": None} if texto is None else _site(sorteio, nicho, texto)
            )
        candidatos.append(Candidato(numero, nicho, perfil, (principal, segundo), certo))
    return Amostra(semente, tuple(candidatos), paginas)


class Servidor:
    """Responde da memória. `latencia_s` é uma espera real e inventada por requisição."""

    def __init__(self, amostra: Amostra, latencia_s: float = 0.0) -> None:
        self._paginas = amostra.paginas
        self._latencia = latencia_s
        self.requisicoes = 0

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        self.requisicoes += 1
        if self._latencia:
            time.sleep(self._latencia)
        if pedido.url.path == "/robots.txt":
            return httpx.Response(404)
        site = self._paginas.get(pedido.url.host, {})
        if pedido.url.path not in site:
            return httpx.Response(404)
        corpo = site[pedido.url.path]
        if corpo is None:
            return httpx.Response(503)
        return httpx.Response(
            200, headers={"content-type": "text/html; charset=utf-8"}, content=corpo
        )
