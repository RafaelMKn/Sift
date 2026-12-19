"""Coleta de um candidato aplicando a regra do manifesto (decisão 1 de politicas-fontes.md).

Respeita robots.txt (RFC 9309), 1 req/s por domínio ou o Crawl-delay, se maior, e não
contorna login, captcha nem bloqueio: o candidato vira `nao_testavel` com o motivo.

Antes de baixar qualquer conteúdo de um site, o coletor reconfere o site na hora: busca de
novo o robots.txt (nunca do cache em disco) e, se a entrada traz a URL, a página de termos.
As duas buscas passam pelo mesmo limite por domínio das páginas.
"""

import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

import httpcore
import httpx

from .amostra import Candidato
from .cache import Cache, CacheInvalido, Resposta
from .campos import ExtracaoFalhou, comparar
from .limite import LimitadorPorDominio
from .robots import CrawlDelayInvalido, Robots, permite_tudo
from .termos import PADROES_PADRAO, PadroesTermos, classificar_termos, texto_visivel
from .transporte import (
    BackendPublico,
    DestinoNaoPublico,
    Resolvedor,
    TransportePublico,
    resolver_sistema,
)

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
# Caminho que parece tela de login, no destino de um redirecionamento ou na URL final de uma
# página que respondeu 200 (só o caminho: query e fragmento não contam). Palavra inteira entre
# `/`, `.`, `_` e `-`; `conta/acesso` é o único caso com dois segmentos.
_LOGIN = re.compile(
    r"(?:^|[/._-])(?:login|logon|signin|sign[-_]in|entrar|acessar|autenticar|auth|sso"
    r"|conta/acesso)(?:[/._-]|$)"
)

Extrator = Callable[[bytes, str | None, str], dict[str, list[str]]]


class Recusa(Exception):  # noqa: N818 — o nome descreve o resultado, não um erro.
    """Candidato não testável pela regra de coleta.

    `motivo` é o código agregado no relatório; `detalhe`, mais fino, só vai ao resultado por site.
    """

    def __init__(self, motivo: str, detalhe: str | None = None) -> None:
        super().__init__(motivo)
        self.motivo = motivo
        self.detalhe = detalhe


class Falha(Exception):  # noqa: N818
    """Falha técnica (rede, HTTP, conteúdo); não é decisão da regra."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


def motivo_de_bloqueio(status: int) -> str:
    """401 pede credencial (`exige_login`); os demais bloqueios (403, 429...) são `bloqueio`."""
    return "exige_login" if status == 401 else "bloqueio"


def parece_login(url: str) -> bool:
    return bool(_LOGIN.search(unquote(urlsplit(url).path or "/").lower()))


class _CampoSenha(HTMLParser):
    """Acha `<input type=password>`: qualquer caixa, aspas simples, duplas ou nenhuma, qualquer ordem."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.achou = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "input":
            tipo = next((v for k, v in attrs if k == "type"), None)
            if (tipo or "").strip().lower() == "password":
                self.achou = True


def tem_campo_de_senha(corpo: bytes) -> bool:
    """A página traz um campo de senha (`input type=password`), dentro de formulário ou não."""
    analisador = _CampoSenha()
    analisador.feed(corpo.decode("utf-8", "replace"))
    analisador.close()
    return analisador.achou


def _destino(url: str, location: str) -> str:
    """Destino de um redirecionamento; um `Location` malformado é falha técnica, não exceção."""
    try:
        destino = urljoin(url, location)
        urlsplit(destino).port  # noqa: B018 — porta inválida também levanta ValueError.
    except ValueError as erro:
        raise Falha("redirecionamento_invalido") from erro
    return destino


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
    termos: str | None = None  # proibem, bloqueados, verificados ou nao_localizados.


@dataclass
class _Dominio:
    trava_robots: threading.Lock = field(default_factory=threading.Lock)
    # Por origem: as regras ou o par (motivo, detalhe) de quem não pode ser coletado.
    robots: dict[str, Robots | tuple[str, str]] = field(default_factory=dict)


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
    papel: str = "titular"
    termos: str | None = None
    detalhe: str | None = None


def tipo_html(content_type: str | None) -> bool:
    """Só o tipo de mídia (antes do `;`) conta: `text/html` ou `application/xhtml+xml`, em
    qualquer caixa. Um parâmetro que cita HTML (`text/plain; name="a.html"`) não faz HTML."""
    midia = (content_type or "").split(";", 1)[0].strip().lower()
    return midia in ("text/html", "application/xhtml+xml")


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
        padroes_termos: PadroesTermos = PADROES_PADRAO,
        resolvedor: Resolvedor | None = None,
        rede: httpcore.NetworkBackend | None = None,
    ) -> None:
        """`resolvedor` e `rede` só trocam o DNS e o socket do modo externo (testes sem rede)."""
        self.conector, self.cache, self.limitador = conector, cache, limitador
        self.extrator = extrator
        self.padroes_termos = padroes_termos
        self._dominios: dict[str, _Dominio] = {}
        self._trava = threading.Lock()
        # Modo externo: o transporte só conecta a endereço público, conferido na conexão e para
        # cada requisição (robots, termos, página e cada redirecionamento). No modo loopback a
        # guarda de `rede.py` já recusa tudo que não é 127.0.0.0/8.
        transporte = None
        if conector.porta is None:
            transporte = TransportePublico(
                BackendPublico(resolvedor or resolver_sistema, rede)
            )
        self.cliente = httpx.Client(
            timeout=httpx.Timeout(TIMEOUT_S),
            follow_redirects=False,
            trust_env=False,
            transport=transporte,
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

    def _corpo(self, bruta: httpx.Response) -> bytes:
        """Corpo da resposta. Num status de recusa a decisão já está tomada e uma leitura que
        falha ou passa do limite não a muda: o corpo vira vazio (e o status segue)."""
        try:
            return self._ler(bruta)
        except (Falha, httpx.HTTPError):
            if bruta.status_code in STATUS_BLOQUEIO:
                return b""
            raise

    def _requisitar(self, url: str, conta: Contagem, fresco: bool = False) -> Resposta:
        """`fresco`: reconferência (robots.txt, termos). Nunca lê nem grava o cache em disco."""
        guardada = None if fresco else self.cache.obter(url)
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
                    self._corpo(bruta),
                )
        except httpx.HTTPError as erro:
            if isinstance(erro.__cause__, DestinoNaoPublico):
                conta.requisicoes -= 1  # nenhuma conexão foi aberta.
                raise Recusa("destino_nao_publico", "destino_nao_publico") from erro
            raise Falha(f"erro_de_rede_{type(erro).__name__}") from erro
        conta.bytes_rede += len(resposta.corpo)
        if not fresco:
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
        if isinstance(resultado, tuple):
            raise Recusa(*resultado)
        return resultado

    def _exigir_permissao(self, url: str, conta: Contagem) -> None:
        if not self._robots(url, conta).permitido(_caminho(url)):
            raise Recusa("robots_proibe", "robots_disallow")

    def _resposta_robots(
        self, origem: str, conta: Contagem
    ) -> Resposta | tuple[str, str]:
        """RFC 9309: erro de rede ou redirecionamento sem saída = robots.txt inacessível = proibido."""
        url = f"{origem}/robots.txt"
        for _ in range(MAX_REDIRECIONAMENTOS + 1):
            try:
                resposta = self._requisitar(url, conta, fresco=True)
                if not (300 <= resposta.status < 400 and resposta.location):
                    return resposta
                destino = _destino(url, resposta.location)
            except Falha as erro:
                return ("robots_proibe", f"robots_{erro.motivo}")
            except Recusa as erro:
                return (erro.motivo, f"robots_{erro.detalhe or erro.motivo}")
            if chave_dominio(destino) != chave_dominio(url):
                return ("robots_proibe", "robots_redirecionamento_externo")
            url = destino
        return ("robots_proibe", "robots_redirecionamentos_demais")

    def _baixar_robots(self, origem: str, conta: Contagem) -> Robots | tuple[str, str]:
        resposta = self._resposta_robots(origem, conta)
        if isinstance(resposta, tuple):
            return resposta
        if resposta.status in STATUS_BLOQUEIO:
            return (
                motivo_de_bloqueio(resposta.status),
                f"robots_http_{resposta.status}",
            )
        if 200 <= resposta.status < 300:
            return self._interpretar_robots(origem, resposta)
        if 400 <= resposta.status < 500:
            return permite_tudo(AGENTE)  # RFC 9309: 4xx = sem robots.txt.
        return ("robots_proibe", f"robots_http_{resposta.status}")  # 5xx: proibido.

    def _interpretar_robots(
        self, origem: str, resposta: Resposta
    ) -> Robots | tuple[str, str]:
        try:
            robots = Robots(resposta.corpo.decode("utf-8", "replace"), AGENTE)
        except CrawlDelayInvalido:
            return ("crawl_delay_invalido", "robots_crawl_delay")
        if robots.crawl_delay is not None:
            if robots.crawl_delay > CRAWL_DELAY_MAX_S:
                return ("crawl_delay_acima_do_limite", "robots_crawl_delay")
            self.limitador.registrar_atraso(chave_dominio(origem), robots.crawl_delay)
        return robots

    # ------------------------------------------------------------------ termos de uso
    def _termos(self, candidato: Candidato, conta: Contagem) -> None:
        """Sem URL de termos o site segue, marcado `nao_localizados`; termos ilegíveis o pulam."""
        if not candidato.termos_url:
            conta.termos = "nao_localizados"
            return
        try:
            conta.termos = self._ler_termos(candidato.termos_url, conta)
        except Recusa as erro:
            recusa = erro
            if not erro.motivo.startswith("termos_"):
                recusa = Recusa(
                    "termos_bloqueados", f"termos_{erro.detalhe or erro.motivo}"
                )
            conta.termos = recusa.motivo.removeprefix("termos_")
            raise recusa from erro
        except Falha as erro:
            conta.termos = "bloqueados"
            raise Recusa("termos_bloqueados", f"termos_{erro.motivo}") from erro

    def _ler_termos(self, url: str, conta: Contagem) -> str:
        for _ in range(MAX_REDIRECIONAMENTOS + 1):
            self._exigir_permissao(url, conta)
            resposta = self._requisitar(url, conta, fresco=True)
            if not (300 <= resposta.status < 400 and resposta.location):
                return self._avaliar_termos(resposta)
            destino = _destino(url, resposta.location)
            if parece_login(destino):
                raise Recusa("termos_bloqueados", "termos_login")
            if chave_dominio(destino) != chave_dominio(url):
                raise Recusa("termos_bloqueados", "termos_redirecionamento_externo")
            url = destino
        raise Recusa("termos_bloqueados", "termos_redirecionamentos_demais")

    def _avaliar_termos(self, resposta: Resposta) -> str:
        if resposta.status in (404, 410):
            return "nao_localizados"
        if pagina_e_desafio(resposta):
            raise Recusa("termos_bloqueados", "termos_desafio")
        if not 200 <= resposta.status < 300:
            raise Recusa("termos_bloqueados", f"termos_http_{resposta.status}")
        tipo = (resposta.content_type or "").lower()
        if tipo and "html" not in tipo and not tipo.startswith("text/"):
            raise Recusa("termos_bloqueados", "termos_conteudo_ilegivel")
        texto = texto_visivel(resposta.corpo, resposta.content_type)
        if not texto.strip():  # sucesso sem texto (corpo vazio, 204): nada foi lido.
            raise Recusa("termos_bloqueados", "termos_sem_texto")
        achado = classificar_termos(texto, self.padroes_termos)
        if achado is not None:
            motivo, padrao = achado
            raise Recusa(motivo, f"padrao:{padrao}")
        return "verificados"

    # ------------------------------------------------------------------ página
    def _buscar_pagina(self, url: str, conta: Contagem) -> tuple[Resposta, str]:
        for _ in range(MAX_REDIRECIONAMENTOS + 1):
            self._exigir_permissao(url, conta)
            resposta = self._requisitar(url, conta)
            conta.http_status = resposta.status
            if not (300 <= resposta.status < 400 and resposta.location):
                return resposta, url
            destino = _destino(url, resposta.location)
            if parece_login(destino):
                raise Recusa("exige_login", "redirecionamento_login")
            if urlsplit(destino).scheme not in ("http", "https") or (
                chave_dominio(destino) != chave_dominio(url)
            ):
                raise Recusa("redirecionamento_externo")
            url = destino
        raise Falha("redirecionamentos_demais")

    def _classificar(self, resposta: Resposta, url_final: str) -> None:
        # 401 pede credencial: o status decide antes de qualquer heurística de corpo.
        if resposta.status == 401:
            raise Recusa("exige_login", "http_401")
        sucesso = 200 <= resposta.status < 300
        if sucesso:
            self._exigir_sem_login(resposta, url_final)
        if pagina_e_desafio(resposta):
            raise Recusa("bloqueio", "desafio")
        if resposta.status in STATUS_BLOQUEIO:
            raise Recusa(motivo_de_bloqueio(resposta.status), f"http_{resposta.status}")
        if not sucesso:
            raise Falha(f"http_{resposta.status}")
        if not tipo_html(resposta.content_type):
            raise Falha("conteudo_nao_html")

    @staticmethod
    def _exigir_sem_login(resposta: Resposta, url_final: str) -> None:
        """Tela de login que responde 200: o motivo de login vale antes do de desafio.

        A URL final (depois dos redirecionamentos) vale em qualquer tipo declarado, inclusive sem
        `Content-Type`; o campo de senha só se procura em HTML. Não há nova tentativa.
        """
        if parece_login(url_final):
            raise Recusa("exige_login", "url_final_login")
        if tipo_html(resposta.content_type) and tem_campo_de_senha(resposta.corpo):
            raise Recusa("exige_login", "formulario_senha")

    def _executar(self, candidato: Candidato, conta: Contagem) -> dict[str, list[str]]:
        self._exigir_permissao(
            candidato.url, conta
        )  # robots.txt de novo, antes de tudo.
        self._termos(candidato, conta)
        resposta, url_final = self._buscar_pagina(candidato.url, conta)
        self._classificar(resposta, url_final)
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
        status, motivo, detalhe = "coletado", None, None
        try:
            extraido = self._executar(candidato, conta)
        except Recusa as erro:
            status, motivo, detalhe = "nao_testavel", erro.motivo, erro.detalhe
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
            papel=candidato.papel,
            termos=conta.termos,
            detalhe=detalhe,
        )
        if extraido is not None and gabarito:
            numeros = comparar(extraido, gabarito)
            (
                resultado.acertos,
                resultado.extraidos_no_gabarito,
                resultado.itens_gabarito,
            ) = numeros
        return resultado
