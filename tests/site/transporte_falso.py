"""Apoio dos testes do transporte do site (#169): relógio falso, servidor falso e Gate sintético.

Só dados sintéticos: domínios reservados (`example.com`, `example.org`, `example.net`). Nada aqui
abre rede nem dorme: o relógio é uma variável, o servidor é um `httpx.MockTransport` e o Gate é
uma tabela em memória.
"""

from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx

from raio_x.pistas import Action, Clue, Decisao, Manifesto
from raio_x.site.transporte import Limites, Transporte

SITE = "https://example.com"
OUTRO = "https://example.org"
FONTE_SITES = "Sites das empresas (HTTPX + lxml, Extruct)"
HTML = {"content-type": "text/html; charset=utf-8"}
PAGINA_HTML = b"<html><body><h1>Ola</h1></body></html>"


class Relogio:
    """Relógio monotônico falso: `dormir` só avança o ponteiro e guarda a espera."""

    def __init__(self, inicio: float = 1000.0) -> None:
        self.t = inicio
        self.dormidas: list[float] = []

    def agora(self) -> float:
        return self.t

    def dormir(self, segundos: float) -> None:
        self.dormidas.append(segundos)
        self.t += segundos

    def utc(self) -> datetime:
        return datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC) + timedelta(
            seconds=self.t - 1000.0
        )


class FluxoLento(httpx.SyncByteStream):
    """Corpo que chega em pedaços e gasta `por_pedaco` segundos de relógio em cada um."""

    def __init__(
        self, relogio: Relogio, pedacos: list[bytes], por_pedaco: float = 0.0
    ) -> None:
        self._relogio = relogio
        self._pedacos = pedacos
        self._por_pedaco = por_pedaco
        self.entregues = 0

    def __iter__(self) -> Iterator[bytes]:
        for pedaco in self._pedacos:
            self._relogio.t += self._por_pedaco
            self.entregues += 1
            yield pedaco


class FluxoQuebrado(httpx.SyncByteStream):
    """Corpo que entrega `pedacos` e depois falha com `erro` (conexão que cai no meio)."""

    def __init__(self, pedacos: list[bytes], erro: Exception) -> None:
        self._pedacos = pedacos
        self._erro = erro

    def __iter__(self) -> Iterator[bytes]:
        yield from self._pedacos
        raise self._erro


Rota = httpx.Response | Callable[[httpx.Request], httpx.Response]


def pagina(corpo: bytes = PAGINA_HTML, **cabecalhos: str) -> httpx.Response:
    return httpx.Response(200, headers={**HTML, **cabecalhos}, content=corpo)


def redirect(destino: str, status: int = 302) -> httpx.Response:
    return httpx.Response(status, headers={"location": destino})


@dataclass
class Servidor:
    """Site falso: `rotas` por URL completa; o que não está nelas responde 404.

    `pedidos` guarda `(instante, url)` de cada GET, na ordem; `cabecalhos` guarda os do pedido.
    Sem `robots.txt` na tabela, o robots.txt responde 404 (sem regras).
    """

    relogio: Relogio
    rotas: dict[str, Rota] = field(default_factory=dict)
    pedidos: list[tuple[float, str]] = field(default_factory=list)
    cabecalhos: list[Mapping[str, str]] = field(default_factory=list)

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        url = str(pedido.url)
        self.pedidos.append((self.relogio.t, url))
        self.cabecalhos.append(dict(pedido.headers))
        rota = self.rotas.get(url)
        if rota is None:
            return httpx.Response(404, headers=HTML, content=b"nada")
        return rota(pedido) if callable(rota) else rota

    def urls(self) -> list[str]:
        return [url for _, url in self.pedidos]

    def instantes(self, so: str | None = None) -> list[float]:
        return [t for t, url in self.pedidos if so is None or url.endswith(so)]

    def cliente(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self), follow_redirects=False)


class GateSintetico:
    """Gate de mentira: nega o que estiver em `negados`, aprova o resto e anota cada chamada.

    `negados` mapeia a URL (a pedida, o destino do redirect ou o sub-recurso) ao motivo.
    `negar_depois` mapeia a URL a `(n, motivo)`: as `n` primeiras consultas dessa URL são
    aprovadas e as seguintes negadas (a autorização que deixa de valer entre duas tentativas).
    `consultas` conta as consultas por URL e `instantes` guarda o instante de cada uma no relógio
    falso (o `montar` liga o relógio). `demoras` mapeia `(URL, n)` ao tempo que a `n`-ésima
    consulta dessa URL gasta, como um Gate que resolve o nome e demora.
    """

    def __init__(
        self,
        negados: Mapping[str, str] | None = None,
        negar_depois: Mapping[str, tuple[int, str]] | None = None,
        demoras: Mapping[tuple[str, int], float] | None = None,
    ) -> None:
        self.negados = dict(negados or {})
        self.negar_depois = dict(negar_depois or {})
        self.demoras = dict(demoras or {})
        self.relogio: Relogio | None = None
        self.chamadas: list[tuple[str, ...]] = []
        self.consultas: Counter[str] = Counter()
        self.instantes: dict[str, list[float]] = {}

    def _decidir(self, url: str) -> Decisao:
        self.consultas[url] += 1
        if self.relogio is not None:
            self.instantes.setdefault(url, []).append(self.relogio.t)
            self.relogio.t += self.demoras.get((url, self.consultas[url]), 0.0)
        motivo = self.negados.get(url)
        depois = self.negar_depois.get(url)
        if motivo is None and depois is not None and self.consultas[url] > depois[0]:
            motivo = depois[1]
        return Decisao(True) if motivo is None else Decisao(False, motivo)

    def avaliar(self, acao: Action, manifesto: Manifesto, pista: Clue) -> Decisao:
        self.chamadas.append(("avaliar", acao.recurso.valor))
        return self._decidir(acao.recurso.valor)

    def avaliar_redirect(self, de: str, para: str) -> Decisao:
        self.chamadas.append(("redirect", de, para))
        return self._decidir(para)

    def avaliar_subrecurso(self, pagina: str, subrecurso: str) -> Decisao:
        self.chamadas.append(("subrecurso", pagina, subrecurso))
        return self._decidir(subrecurso)

    def tipos(self) -> list[str]:
        return [c[0] for c in self.chamadas]


def manifesto(politica: str = FONTE_SITES) -> Manifesto:
    return Manifesto(
        nome="leitor_site",
        accepts=("dominio", "url_canonica"),
        emits=("dominio", "url_canonica"),
        capabilities=("buscar_pagina",),
        custo=1,
        limite=50,
        politica=politica,
    )


@dataclass
class Montagem:
    """O que um teste precisa: transporte, relógio, servidor e gate."""

    transporte: Transporte
    relogio: Relogio
    servidor: Servidor
    gate: GateSintetico


def montar(
    rotas: Mapping[str, Rota] | None = None,
    *,
    limites: Limites | None = None,
    gate: GateSintetico | None = None,
) -> Montagem:
    relogio = Relogio()
    servidor = Servidor(relogio, dict(rotas or {}))
    gate = gate or GateSintetico()
    gate.relogio = relogio
    transporte = Transporte(
        gate,
        manifesto(),
        limites=limites,
        cliente=servidor.cliente(),
        relogio=relogio.agora,
        dormir=relogio.dormir,
        agora_utc=relogio.utc,
    )
    return Montagem(transporte, relogio, servidor, gate)
