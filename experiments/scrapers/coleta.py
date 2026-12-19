"""Coleta de um candidato aplicando a regra do manifesto (decisão 1 de politicas-fontes.md).

Respeita robots.txt (RFC 9309), 1 req/s por domínio ou o Crawl-delay, se maior, e não
contorna captcha nem bloqueio: o candidato vira `nao_testavel` com o motivo.
"""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

import httpx

from .amostra import Candidato
from .cache import Cache, CacheInvalido, Resposta
from .campos import ExtracaoFalhou, comparar
from .limite import LimitadorPorDominio
from .robots import CrawlDelayInvalido, Robots, permite_tudo

AGENTE = "siftbenchmark"
USER_AGENT = "SiftBenchmark/0.1"
MAX_CORPO = 2 * 1024 * 1024
MAX_REDIRECIONAMENTOS = 3
CRAWL_DELAY_MAX_S = 30.0
TIMEOUT_S = 10.0
STATUS_BLOQUEIO = frozenset({401, 403, 407, 429, 451})
MARCADORES_DESAFIO = (
    b"captcha",
    b"cf-turnstile",
    b"cf-challenge",
    b"cf-chl",
    b"just a moment...",
)
LIMITE_PAGINA_DESAFIO = 16 * 1024

Extrator = Callable[[bytes, str | None, str], dict[str, list[str]]]


class Recusa(Exception):  # noqa: N818 — o nome descreve o resultado, não um erro.
    """Candidato não testável pela regra de coleta; `motivo` é o código registrado."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


class Falha(Exception):  # noqa: N818
    """Falha técnica (rede, HTTP, conteúdo); não é decisão da regra."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


def chave_dominio(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host.removeprefix("www.")


def _origem(url: str) -> str:
    partes = urlsplit(url)
    return f"{partes.scheme}://{partes.netloc.lower()}"


def _caminho(url: str) -> str:
    partes = urlsplit(url)
    return (partes.path or "/") + (f"?{partes.query}" if partes.query else "")


@dataclass
class Conector:
    """`porta=None`: rede externa. Com porta: tudo vai a 127.0.0.1:porta, com o Host lógico."""

    porta: int | None = None

    def preparar(self, url: str) -> tuple[str, dict[str, str]]:
        cabecalhos = {"User-Agent": USER_AGENT}
        if self.porta is None:
            return url, cabecalhos
        partes = urlsplit(url)
        cabecalhos["Host"] = partes.netloc
        real = f"http://127.0.0.1:{self.porta}{_caminho(url)}"
        return real, cabecalhos


@dataclass
class Contagem:
    requisicoes: int = 0
    bytes_rede: int = 0
    bytes_cache: int = 0
    espera_s: float = 0.0
    http_status: int | None = None


@dataclass
class _Dominio:
    trava_robots: threading.Lock = field(default_factory=threading.Lock)
    robots: dict[str, Robots | str] = field(default_factory=dict)


@dataclass
class ResultadoSite:
    perfil: str
    url: str
    status: str
    motivo: str | None
    http_status: int | None
    requisicoes: int
    bytes_rede: int
    bytes_cache: int
    espera_s: float
    latencia_s: float
    extraido: dict[str, list[str]] | None = None
    acertos: int | None = None
    extraidos_no_gabarito: int | None = None
    itens_gabarito: int | None = None


def pagina_e_desafio(resposta: Resposta) -> bool:
    """Heurística de captcha/desafio: marcador no corpo de uma página de bloqueio ou pequena."""
    tipo = (resposta.content_type or "").lower()
    if tipo and "html" not in tipo:
        return False
    corpo = resposta.corpo.lower()
    if not any(marca in corpo for marca in MARCADORES_DESAFIO):
        return False
    return resposta.status != 200 or len(corpo) < LIMITE_PAGINA_DESAFIO


class Coletor:
    def __init__(
        self,
        conector: Conector,
        cache: Cache,
        limitador: LimitadorPorDominio,
        extrator: Extrator,
    ) -> None:
        self.conector, self.cache, self.limitador = conector, cache, limitador
        self.extrator = extrator
        self._dominios: dict[str, _Dominio] = {}
        self._trava = threading.Lock()
        self.cliente = httpx.Client(
            timeout=httpx.Timeout(TIMEOUT_S), follow_redirects=False, trust_env=False
        )

    def __enter__(self) -> "Coletor":
        return self

    def __exit__(self, *_: object) -> None:
        self.cliente.close()

    # ------------------------------------------------------------------ rede + cache
    def _ler(self, resposta: httpx.Response) -> bytes:
        partes: list[bytes] = []
        total = 0
        for pedaco in resposta.iter_bytes():
            total += len(pedaco)
            if total > MAX_CORPO:
                raise Falha("corpo_acima_do_limite")
            partes.append(pedaco)
        return b"".join(partes)

    def _requisitar(self, url: str, conta: Contagem) -> Resposta:
        guardada = self.cache.obter(url)
        if guardada is not None:
            conta.bytes_cache += len(guardada.corpo)
            return guardada
        inicio = time.perf_counter()
        self.limitador.aguardar(chave_dominio(url))
        conta.espera_s += time.perf_counter() - inicio
        real, cabecalhos = self.conector.preparar(url)
        conta.requisicoes += 1
        try:
            with self.cliente.stream("GET", real, headers=cabecalhos) as bruta:
                resposta = Resposta(
                    bruta.status_code,
                    bruta.headers.get("location"),
                    bruta.headers.get("content-type"),
                    self._ler(bruta),
                )
        except httpx.HTTPError as erro:
            raise Falha(f"erro_de_rede_{type(erro).__name__}") from erro
        conta.bytes_rede += len(resposta.corpo)
        self.cache.gravar(url, resposta)
        return resposta

    # ------------------------------------------------------------------ robots.txt
    def _dominio(self, url: str) -> _Dominio:
        with self._trava:
            return self._dominios.setdefault(chave_dominio(url), _Dominio())

    def _robots(self, url: str, conta: Contagem) -> Robots:
        origem = _origem(url)
        dominio = self._dominio(url)
        with dominio.trava_robots:
            if origem not in dominio.robots:
                dominio.robots[origem] = self._baixar_robots(origem, conta)
            resultado = dominio.robots[origem]
        if isinstance(resultado, str):
            raise Recusa(resultado)
        return resultado

    def _resposta_robots(self, origem: str, conta: Contagem) -> Resposta | str:
        url = f"{origem}/robots.txt"
        for _ in range(MAX_REDIRECIONAMENTOS + 1):
            try:
                resposta = self._requisitar(url, conta)
            except Falha:
                return "robots_indisponivel"
            if not (300 <= resposta.status < 400 and resposta.location):
                return resposta
            destino = urljoin(url, resposta.location)
            if chave_dominio(destino) != chave_dominio(url):
                return "robots_redirecionamento_externo"
            url = destino
        return "robots_indisponivel"

    def _baixar_robots(self, origem: str, conta: Contagem) -> Robots | str:
        resposta = self._resposta_robots(origem, conta)
        if isinstance(resposta, str):
            return resposta
        if resposta.status in STATUS_BLOQUEIO:
            return "robots_bloqueado"
        if 200 <= resposta.status < 300:
            return self._interpretar_robots(origem, resposta)
        if 400 <= resposta.status < 500:
            return permite_tudo(AGENTE)  # RFC 9309: 4xx = sem robots.txt.
        return "robots_indisponivel"

    def _interpretar_robots(self, origem: str, resposta: Resposta) -> Robots | str:
        try:
            robots = Robots(resposta.corpo.decode("utf-8", "replace"), AGENTE)
        except CrawlDelayInvalido:
            return "crawl_delay_invalido"
        if robots.crawl_delay is not None:
            if robots.crawl_delay > CRAWL_DELAY_MAX_S:
                return "crawl_delay_acima_do_limite"
            self.limitador.registrar_atraso(chave_dominio(origem), robots.crawl_delay)
        return robots

    # ------------------------------------------------------------------ página
    def _buscar_pagina(self, url: str, conta: Contagem) -> tuple[Resposta, str]:
        for _ in range(MAX_REDIRECIONAMENTOS + 1):
            if not self._robots(url, conta).permitido(_caminho(url)):
                raise Recusa("robots_proibe")
            resposta = self._requisitar(url, conta)
            conta.http_status = resposta.status
            if not (300 <= resposta.status < 400 and resposta.location):
                return resposta, url
            destino = urljoin(url, resposta.location)
            if urlsplit(destino).scheme not in ("http", "https") or (
                chave_dominio(destino) != chave_dominio(url)
            ):
                raise Recusa("redirecionamento_externo")
            url = destino
        raise Falha("redirecionamentos_demais")

    def _classificar(self, resposta: Resposta) -> None:
        if pagina_e_desafio(resposta):
            raise Recusa("captcha")
        if resposta.status in STATUS_BLOQUEIO:
            raise Recusa(f"bloqueio_http_{resposta.status}")
        if not 200 <= resposta.status < 300:
            raise Falha(f"http_{resposta.status}")
        tipo = (resposta.content_type or "").lower()
        if "html" not in tipo:
            raise Falha("conteudo_nao_html")

    def _executar(self, candidato: Candidato, conta: Contagem) -> dict[str, list[str]]:
        resposta, url_final = self._buscar_pagina(candidato.url, conta)
        self._classificar(resposta)
        try:
            return self.extrator(resposta.corpo, resposta.content_type, url_final)
        except ExtracaoFalhou as erro:
            raise Falha("html_invalido") from erro

    def coletar(
        self, candidato: Candidato, gabarito: dict[str, list[str]] | None
    ) -> ResultadoSite:
        conta = Contagem()
        inicio = time.perf_counter()
        extraido = None
        status, motivo = "coletado", None
        try:
            extraido = self._executar(candidato, conta)
        except Recusa as erro:
            status, motivo = "nao_testavel", erro.motivo
        except Falha as erro:
            status, motivo = "falha", erro.motivo
        except CacheInvalido:
            status, motivo = "falha", "cache_invalido"
        latencia = max(0.0, time.perf_counter() - inicio - conta.espera_s)
        resultado = ResultadoSite(
            candidato.perfil,
            candidato.url,
            status,
            motivo,
            conta.http_status,
            conta.requisicoes,
            conta.bytes_rede,
            conta.bytes_cache,
            round(conta.espera_s, 4),
            round(latencia, 4),
            extraido,
        )
        if extraido is not None and gabarito:
            numeros = comparar(extraido, gabarito)
            (
                resultado.acertos,
                resultado.extraidos_no_gabarito,
                resultado.itens_gabarito,
            ) = numeros
        return resultado
