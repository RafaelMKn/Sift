"""Transporte HTTP do site (#169, parte 1 da #38): busca páginas públicas, sem login e sem navegador.

Cada pedido passa pelo Policy Gate (`raio_x.pistas.politica.PolicyGate`): `avaliar` na URL
pedida, `avaliar_redirect` a cada redirect e `avaliar_subrecurso` em cada sub-recurso e no
robots.txt. Negado não busca. Depois do Gate vêm o robots.txt (RFC 9309) com o `Crawl-delay`, o
ritmo de 1 pedido por segundo por domínio (ou o `Crawl-delay`, se maior) e os limites de páginas,
bytes e tempo. Ao bater num limite o transporte para e conta o motivo; ele nunca levanta exceção
por causa do site, devolve uma `Pagina` com o `Motivo`.

Nada aqui escreve URL, cabeçalho ou corpo em log, em exceção ou no `repr` do resultado: o corpo
e a URL final ficam só nos campos de `Pagina`, fora do `repr`. Contrato completo e limites do que
o transporte não faz: `docs/engenharia/site.md`, seção Transporte.
"""

import math
import re
import time
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol, Self
from urllib.parse import unquote, urljoin, urlsplit

import httpcore
import httpx

from raio_x.empresas import IdentidadeInvalida, normalizar_recurso
from raio_x.pistas import Action, Clue, Decisao, Manifesto, Node, PistaInvalida
from raio_x.pistas.tipos import ESCOPO_PADRAO
from raio_x.site.corpo import ACEITAS, CorpoIlegivel, codificacao, expandir
from raio_x.site.rede import DestinoNaoPublico, Prazo, Resolvedor, cliente_publico
from raio_x.site.ritmo import Ritmo
from raio_x.site.robots import CrawlDelayInvalido, Robots

AGENTE = "sift"  # token de produto procurado nos grupos `User-agent` do robots.txt.
USER_AGENT = "Sift/0.1"
ACAO = "buscar_pagina"
STATUS_REDIRECT = frozenset({301, 302, 303, 307, 308})
STATUS_BLOQUEIO = frozenset(
    {403, 407, 451}
)  # 401 é `exige_login`; 429 tem regra própria.
LIMITE_ROBOTS_BYTES = 500 * 1024  # a RFC 9309 manda ler ao menos 500 KiB.
MARCADORES_DESAFIO = (
    b"captcha",
    b"cf-turnstile",
    b"cf-challenge",
    b"cf-chl",
    b"just a moment...",
)
LIMITE_PAGINA_DESAFIO = 16 * 1024
ERROS_DE_URL = (PistaInvalida, IdentidadeInvalida, ValueError, httpx.InvalidURL)
_TIPO_MAXIMO = 200
_HOST = re.compile(
    r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?"
)  # nome DNS em ASCII ou IPv4; sem IPv6.
_MOTIVO_SEGURO = re.compile(r"[a-z0-9_]{1,64}")
# Caminho que parece tela de login (só o caminho; query e fragmento não contam). Palavra inteira
# entre `/`, `.`, `_` e `-`; `conta/acesso` é o único caso com dois segmentos.
_LOGIN = re.compile(
    r"(?:^|[/._-])(?:login|logon|signin|sign[-_]in|entrar|acessar|autenticar|auth|sso"
    r"|conta/acesso)(?:[/._-]|$)"
)


class TransporteInvalido(ValueError):
    """Configuração ou entrada do transporte inválida. A mensagem nunca repete o valor."""


class Motivo(StrEnum):
    """Por que uma busca não entregou a página. O valor é o código estável (contagem e log)."""

    URL_INVALIDA = "url_invalida"
    NEGADO_PELO_GATE = "negado_pelo_gate"  # `detalhe` traz o `MotivoNegacao` do Gate.
    ROBOTS_PROIBE = "robots_proibe"
    ROBOTS_INACESSIVEL = (
        "robots_inacessivel"  # 5xx, erro ou redirect sem saída: RFC 9309.
    )
    CRAWL_DELAY_INVALIDO = "crawl_delay_invalido"
    CRAWL_DELAY_ACIMA_DO_TETO = "crawl_delay_acima_do_teto"
    EXIGE_LOGIN = "exige_login"  # 401 ou redirect para tela de login.
    BLOQUEIO = "bloqueio"  # 403, 407 ou 451: encerra o domínio.
    DESAFIO = "desafio"  # captcha ou página de desafio: encerra o domínio.
    RETRY_AFTER_INVALIDO = "retry_after_invalido"
    RETRY_AFTER_ACIMA_DO_TETO = "retry_after_acima_do_teto"
    LIMITE_429 = "limite_429"  # novo 429 depois de esperar o Retry-After.
    DOMINIO_ENCERRADO = "dominio_encerrado"  # `detalhe` traz o motivo que o encerrou.
    REDIRECTS_DEMAIS = "redirects_demais"
    REDIRECT_INVALIDO = "redirect_invalido"
    DESTINO_NAO_PUBLICO = "destino_nao_publico"
    ERRO_DE_REDE = "erro_de_rede"
    CORPO_ILEGIVEL = (
        "corpo_ilegivel"  # codificação que não se limita, ou fluxo corrompido.
    )
    LIMITE_PAGINAS_HOST = "limite_paginas_host"
    LIMITE_SUBRECURSOS_HOST = "limite_subrecursos_host"
    LIMITE_BYTES_PAGINA = "limite_bytes_pagina"
    LIMITE_TEMPO_PAGINA = "limite_tempo_pagina"
    LIMITE_PAGINAS_EXECUCAO = "limite_paginas_execucao"
    LIMITE_BYTES_EXECUCAO = "limite_bytes_execucao"
    LIMITE_TEMPO_EXECUCAO = "limite_tempo_execucao"


# Quem bate num destes para a execução inteira: o transporte não faz mais nenhum pedido.
MOTIVOS_DA_EXECUCAO = frozenset(
    {
        Motivo.LIMITE_PAGINAS_EXECUCAO,
        Motivo.LIMITE_BYTES_EXECUCAO,
        Motivo.LIMITE_TEMPO_EXECUCAO,
    }
)


class Papel(StrEnum):
    PAGINA = "pagina"
    SUBRECURSO = "subrecurso"


def _inteiro(nome: str, valor: object, minimo: int) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < minimo:
        raise TransporteInvalido(
            f"{nome} deve ser um inteiro maior ou igual a {minimo}."
        )
    return valor


def _segundos(nome: str, valor: object) -> float:
    if (
        isinstance(valor, bool)
        or not isinstance(valor, int | float)
        or not math.isfinite(valor)
        or valor <= 0
    ):
        raise TransporteInvalido(f"{nome} deve ser um número de segundos maior que 0.")
    return float(valor)


@dataclass(frozen=True, slots=True)
class Limites:
    """Limites de uma execução. Todo campo é validado na criação; o padrão é conservador."""

    max_paginas_por_host: int = 10
    max_subrecursos_por_host: int = 20
    max_paginas_por_execucao: int = 100
    max_bytes_por_pagina: int = 2 * 1024 * 1024
    max_bytes_por_execucao: int = 50 * 1024 * 1024
    tempo_por_pagina_s: float = 10.0
    tempo_por_execucao_s: float = 300.0
    max_redirects: int = 5
    crawl_delay_max_s: float = 30.0
    retry_after_max_s: float = 30.0

    def __post_init__(self) -> None:
        for nome in (
            "max_paginas_por_host",
            "max_subrecursos_por_host",
            "max_paginas_por_execucao",
            "max_bytes_por_pagina",
            "max_bytes_por_execucao",
        ):
            _inteiro(nome, getattr(self, nome), 1)
        _inteiro("max_redirects", self.max_redirects, 0)
        for nome in (
            "tempo_por_pagina_s",
            "tempo_por_execucao_s",
            "crawl_delay_max_s",
            "retry_after_max_s",
        ):
            object.__setattr__(self, nome, _segundos(nome, getattr(self, nome)))


@dataclass(frozen=True, slots=True)
class Pagina:
    """Resultado de uma busca. `motivo` vazio quer dizer que houve uma resposta entregue.

    `status` é o HTTP da resposta final (`None` se não houve). `corpo` só vem em resposta 2xx e
    não aparece no `repr`, nem a URL final: nada disto vai a log. `detalhe` é um código estável
    (motivo do Gate, motivo que encerrou o domínio), nunca texto do site.
    """

    url_final: str = field(repr=False)
    status: int | None
    tipo_conteudo: str | None
    bytes_lidos: int
    motivo: Motivo | None
    papel: Papel = Papel.PAGINA
    detalhe: str | None = None
    corpo: bytes = field(default=b"", repr=False, compare=False)
    # Em DOMINIO_ENCERRADO, o status que encerrou o domínio não é uma nova resposta.
    status_do_encerramento: int | None = None

    @property
    def tipo_midia(self) -> str | None:
        """Só o tipo de mídia (antes do `;`), em minúsculas."""
        if self.tipo_conteudo is None:
            return None
        return self.tipo_conteudo.split(";", 1)[0].strip().lower() or None


@dataclass(frozen=True, slots=True)
class Resumo:
    """O que a execução fez até agora. Os mapas com nomes de domínio ficam fora do `repr`."""

    paginas: int
    pedidos: int
    bytes_lidos: int
    parada: Motivo | None
    motivos: Mapping[str, int]
    dominios_encerrados: Mapping[str, Motivo] = field(repr=False)
    resultados: tuple[Pagina, ...] = field(repr=False)


class Politica(Protocol):
    """O que o transporte usa do Policy Gate (`PolicyGate` cumpre este contrato)."""

    def avaliar(self, acao: Action, manifesto: Manifesto, pista: Clue) -> Decisao: ...

    def avaliar_redirect(self, de: str, para: str) -> Decisao: ...

    def avaliar_subrecurso(self, pagina: str, subrecurso: str) -> Decisao: ...


Consulta = Callable[[], Decisao]  # uma consulta ao Policy Gate, que se pode repetir.


def _sem_consulta() -> (
    Decisao
):  # só vale antes de `_autorizar`; nenhum pedido sai sem ela.
    return Decisao(False, "sem_autorizacao")


class _Parar(Exception):  # noqa: N818 — controle de fluxo interno, nunca sai do módulo.
    """Interrompe uma busca. Não carrega URL nem texto do site."""

    def __init__(
        self,
        motivo: Motivo,
        *,
        detalhe: str | None = None,
        encerra: bool = False,
        status: int | None = None,
        tipo: str | None = None,
        bytes_lidos: int = 0,
    ) -> None:
        super().__init__(motivo.value)
        self.motivo = motivo
        self.detalhe = detalhe
        self.encerra = encerra
        self.status = status
        self.tipo = tipo
        self.bytes_lidos = bytes_lidos


@dataclass(frozen=True, slots=True)
class _Resposta:
    status: int
    tipo: str | None
    location: str | None
    retry_after: str | None
    corpo: bytes


@dataclass(frozen=True, slots=True)
class _Teto:
    bytes: int
    motivo: Motivo


@dataclass
class _Contador:
    """Bytes que vieram pela rede numa resposta (antes de descomprimir)."""

    valor: int = 0


@dataclass
class _Percurso:
    """Estado de uma busca: o que foi pedido, onde ela está e a quem ela pertence."""

    pedida: str
    papel: Papel
    pai: str | None
    atual: str = ""
    dominio: str = ""
    contada: bool = False
    consulta: Consulta = _sem_consulta  # a autorização do pedido em curso (L-076).

    def __post_init__(self) -> None:
        self.atual = self.pedida


# ------------------------------------------------------------------------------ funções puras
def parece_login(url: str) -> bool:
    return bool(_LOGIN.search(unquote(urlsplit(url).path or "/").lower()))


def _dominio_de(url: str) -> str:
    """Domínio registrável da URL; um IP público ou nome sem sufixo conhecido vale por si."""
    host = (urlsplit(url).hostname or "").lower()
    try:
        return normalizar_recurso("dominio", host)
    except IdentidadeInvalida:
        return host


def _origem(url: str) -> str:
    partes = urlsplit(url)
    return f"{partes.scheme}://{partes.netloc.lower()}"


def _caminho(url: str) -> str:
    partes = urlsplit(url)
    return (partes.path or "/") + (f"?{partes.query}" if partes.query else "")


def _canonica(url: str) -> str:
    """URL canônica do Sift que o httpx também aceita, com host em formato de nome DNS ou IPv4; o que não serve levanta `ERROS_DE_URL`."""
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url.strip()):
        raise ValueError("espaço ou caractere de controle dentro da URL.")
    canonica = Node("url_canonica", url).valor
    httpx.URL(canonica)
    if not _HOST.fullmatch(urlsplit(canonica).hostname or ""):
        raise ValueError("host fora do formato de nome DNS ou IPv4.")
    return canonica


def _motivo_do_gate(decisao: object) -> str:
    """Código do Gate para `detalhe`; o que não parece um código estável não é repetido."""
    motivo = getattr(decisao, "motivo", None)
    if isinstance(motivo, str) and _MOTIVO_SEGURO.fullmatch(motivo):
        return motivo
    return "motivo_invalido"


def _tamanho_declarado(cabecalhos: httpx.Headers) -> int | None:
    valor = cabecalhos.get("content-length", "").strip()
    return (
        int(valor) if valor.isascii() and valor.isdigit() and len(valor) < 16 else None
    )


def _e_desafio(resposta: _Resposta) -> bool:
    """Marcador de captcha ou desafio no corpo de uma página de bloqueio ou pequena."""
    tipo = (resposta.tipo or "").lower()
    if tipo and "html" not in tipo:
        return False
    corpo = resposta.corpo.lower()
    if not any(marca in corpo for marca in MARCADORES_DESAFIO):
        return False
    return resposta.status != 200 or len(corpo) < LIMITE_PAGINA_DESAFIO


def _encerrar(resposta: _Resposta, motivo: Motivo) -> _Parar:
    return _Parar(
        motivo,
        encerra=True,
        status=resposta.status,
        tipo=resposta.tipo,
        bytes_lidos=len(resposta.corpo),
    )


def _agora_utc() -> datetime:
    return datetime.now(UTC)


def _conferir_dependencias(
    politica: object,
    manifesto: object,
    limites: object,
    cliente: object,
    chamaveis: Mapping[str, object],
) -> None:
    metodos = ("avaliar", "avaliar_redirect", "avaliar_subrecurso")
    if not all(callable(getattr(politica, m, None)) for m in metodos):
        raise TransporteInvalido(
            "politica deve ter avaliar, avaliar_redirect e avaliar_subrecurso."
        )
    if not isinstance(manifesto, Manifesto):
        raise TransporteInvalido("manifesto deve ser um Manifesto.")
    if not isinstance(limites, Limites):
        raise TransporteInvalido("limites deve ser um Limites.")
    if cliente is not None and not isinstance(cliente, httpx.Client):
        raise TransporteInvalido("cliente deve ser um httpx.Client.")
    if isinstance(cliente, httpx.Client) and cliente.follow_redirects:
        # Um redirect seguido pelo httpx não passaria pelo Policy Gate.
        raise TransporteInvalido("cliente não pode seguir redirects sozinho.")
    for nome, valor in chamaveis.items():
        if not callable(valor):
            raise TransporteInvalido(f"{nome} deve ser chamável.")


def _retry_after(valor: str | None, agora: datetime) -> float | None:
    """Segundos do `Retry-After` (inteiro ou data HTTP); `None` se faltar ou não se ler."""
    if valor is None:
        return None
    texto = valor.strip()
    if texto.isascii() and texto.isdigit() and len(texto) < 10:
        return float(int(texto))
    try:
        data = parsedate_to_datetime(texto)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if data.tzinfo is None:
        data = data.replace(tzinfo=UTC)
    return max((data - agora).total_seconds(), 0.0)


# ------------------------------------------------------------------------------- transporte
class EstadoPorDominio:
    """O que um coletor que troca de transporte precisa guardar por domínio (#171).

    Ritmo (com o Crawl-delay), robots.txt já lidos e domínios encerrados. Cada `Transporte` cria o
    seu, mas um coletor que reabre transportes (um por site, para renovar prazo e limites de
    páginas) passa o mesmo `EstadoPorDominio` a todos, com o mesmo `relogio` e `dormir`: voltar a
    um domínio não zera o intervalo nem reabre o que foi encerrado.
    """

    def __init__(
        self, relogio: Callable[[], float], dormir: Callable[[float], None]
    ) -> None:
        self.ritmo = Ritmo(relogio, dormir)
        self.robots: dict[str, Robots] = {}
        self.encerrados: dict[str, Motivo] = {}
        self.status_do_encerramento: dict[str, int | None] = {}


class Transporte:
    """Uma execução de busca num só fluxo (não é seguro entre threads).

    `politica` é o Policy Gate; `manifesto`, o do adaptador que busca (a fonte dele em
    `docs/coleta/politicas-fontes.md` é a que o Gate confere). `cliente` troca o `httpx.Client`
    (testes com `httpx.MockTransport`); sem ele o transporte cria um que só conecta a endereço
    público (`raio_x.site.rede`). `relogio` (segundos monotônicos), `dormir` e `agora_utc` entram
    por injeção: os testes não dormem. `resolvedor` e `rede` só trocam o DNS e o socket do
    cliente próprio.
    """

    def __init__(
        self,
        politica: Politica,
        manifesto: Manifesto,
        *,
        limites: Limites | None = None,
        cliente: httpx.Client | None = None,
        relogio: Callable[[], float] = time.monotonic,
        dormir: Callable[[float], None] = time.sleep,
        agora_utc: Callable[[], datetime] = _agora_utc,
        resolvedor: Resolvedor | None = None,
        rede: httpcore.NetworkBackend | None = None,
        estado: EstadoPorDominio | None = None,
        agente: str = AGENTE,
        user_agent: str = USER_AGENT,
    ) -> None:
        limites = Limites() if limites is None else limites
        _conferir_dependencias(
            politica,
            manifesto,
            limites,
            cliente,
            {"relogio": relogio, "dormir": dormir, "agora_utc": agora_utc},
        )
        if not all(isinstance(t, str) and t.strip() for t in (agente, user_agent)):
            raise TransporteInvalido("agente e user_agent devem ser textos não vazios.")
        self._politica = politica
        self._manifesto = manifesto
        self._limites = limites
        self._relogio = relogio
        self._agora_utc = agora_utc
        estado = EstadoPorDominio(relogio, dormir) if estado is None else estado
        self._ritmo = estado.ritmo
        self._proprio = cliente is None
        self._prazo = Prazo(relogio)
        self._cliente = (
            cliente_publico(limites.tempo_por_pagina_s, resolvedor, rede, self._prazo)
            if cliente is None
            else cliente
        )
        self._agente = agente
        # Só gzip e deflate: são os que `raio_x.site.corpo` sabe expandir com saída limitada.
        self._cabecalhos = {"User-Agent": user_agent, "Accept-Encoding": ACEITAS}
        self._inicio = relogio()
        self._robots = estado.robots
        self._encerrados = estado.encerrados
        self._status_do_encerramento = estado.status_do_encerramento
        self._por_host: Counter[tuple[str, Papel]] = Counter()
        self._motivos: Counter[str] = Counter()
        self._resultados: list[Pagina] = []
        self._paginas = 0
        self._pedidos = 0
        self._bytes = 0
        self._parada: Motivo | None = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.fechar()

    def fechar(self) -> None:
        """Fecha o cliente que o transporte criou; o cliente injetado fica com quem o criou."""
        if self._proprio:
            self._cliente.close()

    # ---------------------------------------------------------------------------- interface
    def buscar(self, url: str) -> Pagina:
        """Busca uma página pública. Nunca levanta por causa do site: devolve o `Motivo`."""
        _texto("url", url)
        return self._percorrer(_Percurso(url, Papel.PAGINA, None))

    def buscar_subrecurso(self, pagina: str, url: str) -> Pagina:
        """Busca um sub-recurso (imagem, script, quadro) de `pagina`, só se o Gate deixar."""
        _texto("pagina", pagina)
        _texto("url", url)
        return self._percorrer(_Percurso(url, Papel.SUBRECURSO, pagina))

    def restante_da_execucao(self) -> float:
        """Segundos que faltam ao prazo da execução (zero ou negativo se ele passou)."""
        return self._limites.tempo_por_execucao_s - (self._relogio() - self._inicio)

    def resumo(self) -> Resumo:
        return Resumo(
            paginas=self._paginas,
            pedidos=self._pedidos,
            bytes_lidos=self._bytes,
            parada=self._parada,
            motivos=MappingProxyType(dict(self._motivos)),
            dominios_encerrados=MappingProxyType(dict(self._encerrados)),
            resultados=tuple(self._resultados),
        )

    # -------------------------------------------------------------------------- uma busca
    def _percorrer(self, p: _Percurso) -> Pagina:
        try:
            resultado = self._executar(p)
        except _Parar as parada:
            resultado = self._parado(p, parada)
        if resultado.motivo is not None:
            self._motivos[resultado.motivo.value] += 1
        self._resultados.append(replace(resultado, corpo=b""))
        return resultado

    def _executar(self, p: _Percurso) -> Pagina:
        self._conferir_execucao()
        self._canonizar(p)
        self._conferir_dominio(p)
        self._autorizar(p)
        return self._seguir(p)

    def _parado(self, p: _Percurso, parada: _Parar) -> Pagina:
        if parada.motivo in MOTIVOS_DA_EXECUCAO:
            self._parada = parada.motivo
        if parada.encerra and p.dominio:
            self._encerrados.setdefault(p.dominio, parada.motivo)
            self._status_do_encerramento.setdefault(p.dominio, parada.status)
        return Pagina(
            url_final=p.atual,
            status=parada.status,
            tipo_conteudo=parada.tipo,
            bytes_lidos=parada.bytes_lidos,
            motivo=parada.motivo,
            papel=p.papel,
            detalhe=parada.detalhe,
            status_do_encerramento=(
                self._status_do_encerramento.get(p.dominio)
                if parada.motivo is Motivo.DOMINIO_ENCERRADO
                else None
            ),
        )

    def _conferir_execucao(self) -> None:
        if self._parada is not None:
            raise _Parar(self._parada)
        if self._bytes >= self._limites.max_bytes_por_execucao:
            raise _Parar(Motivo.LIMITE_BYTES_EXECUCAO)
        self._conferir_tempo_da_execucao()

    def _conferir_tempo_da_execucao(self, adiante: float = 0.0) -> None:
        gasto = self._relogio() + adiante - self._inicio
        if gasto >= self._limites.tempo_por_execucao_s:
            raise _Parar(Motivo.LIMITE_TEMPO_EXECUCAO)

    def _canonizar(self, p: _Percurso) -> None:
        try:
            p.atual = _canonica(p.pedida)
        except ERROS_DE_URL:
            raise _Parar(Motivo.URL_INVALIDA) from None
        p.dominio = _dominio_de(p.atual)

    def _conferir_dominio(self, p: _Percurso) -> None:
        encerrado = self._encerrados.get(p.dominio)
        if encerrado is not None:
            raise _Parar(Motivo.DOMINIO_ENCERRADO, detalhe=encerrado.value)
        if p.papel is Papel.PAGINA:
            self._conferir_limites_de_paginas(p)
        elif (
            self._por_host[(p.dominio, p.papel)]
            >= self._limites.max_subrecursos_por_host
        ):
            raise _Parar(Motivo.LIMITE_SUBRECURSOS_HOST)

    def _conferir_limites_de_paginas(self, p: _Percurso) -> None:
        if self._paginas >= self._limites.max_paginas_por_execucao:
            raise _Parar(Motivo.LIMITE_PAGINAS_EXECUCAO)
        if self._por_host[(p.dominio, p.papel)] >= self._limites.max_paginas_por_host:
            raise _Parar(Motivo.LIMITE_PAGINAS_HOST)

    def _autorizar(self, p: _Percurso) -> None:
        """Policy Gate na primeira URL: `avaliar` na página e `avaliar_subrecurso` no resto."""
        if p.papel is Papel.PAGINA:
            node = Node("url_canonica", p.atual)
            acao = Action(ACAO, node, ESCOPO_PADRAO, self._manifesto.nome)
            pista = Clue(node, ESCOPO_PADRAO)
            p.consulta = lambda: self._politica.avaliar(acao, self._manifesto, pista)
        else:
            p.consulta = self._consulta_de_subrecurso(p.pai or "", p.atual)
        self._decidir(p.consulta)

    def _consulta_de_subrecurso(self, pagina: str, url: str) -> Consulta:
        return lambda: self._politica.avaliar_subrecurso(pagina, url)

    def _consulta_de_redirect(self, de: str, para: str) -> Consulta:
        return lambda: self._politica.avaliar_redirect(de, para)

    def _decidir(self, consulta: Consulta, *, encerra: bool = False) -> None:
        """Consulta o Gate e exige aprovação, conferindo antes o prazo da execução.

        A consulta pode demorar (o Gate resolve o nome por conta própria). Se o prazo da execução
        venceu enquanto ela corria, o motivo é o do prazo, aprovada ou negada a decisão (L-075).
        """
        decisao = consulta()
        self._conferir_tempo_da_execucao()
        self._exigir(decisao, encerra=encerra)

    @staticmethod
    def _exigir(decisao: Decisao, *, encerra: bool = False) -> None:
        # Qualquer resposta que não seja uma aprovação explícita é negação.
        if getattr(decisao, "aprovada", None) is not True:
            raise _Parar(
                Motivo.NEGADO_PELO_GATE,
                detalhe=_motivo_do_gate(decisao),
                encerra=encerra,
            )

    def _seguir(self, p: _Percurso) -> Pagina:
        teto = self._limites.max_bytes_por_pagina
        for _ in range(self._limites.max_redirects + 1):
            self._permitir(p)
            self._contar(p)
            resposta = self._trocar(p.atual, teto, p.consulta)
            destino = self._destino(p, resposta)
            if destino is None:
                return self._entregar(p, resposta)
            p.atual = destino
        raise _Parar(Motivo.REDIRECTS_DEMAIS)

    def _contar(self, p: _Percurso) -> None:
        """A busca conta uma vez, quando o primeiro pedido da página sai (não o robots.txt)."""
        if p.contada:
            return
        p.contada = True
        self._por_host[(p.dominio, p.papel)] += 1
        if p.papel is Papel.PAGINA:
            self._paginas += 1

    def _destino(self, p: _Percurso, resposta: _Resposta) -> str | None:
        """Destino do redirect, já aprovado pelo Gate; `None` se a resposta não é um redirect."""
        if resposta.status not in STATUS_REDIRECT or not resposta.location:
            return None
        try:
            destino = _canonica(urljoin(p.atual, resposta.location))
        except ERROS_DE_URL:
            raise _Parar(Motivo.REDIRECT_INVALIDO, status=resposta.status) from None
        if parece_login(destino):
            raise _Parar(
                Motivo.EXIGE_LOGIN, detalhe="redirect_login", status=resposta.status
            )
        p.consulta = self._consulta_de_redirect(p.atual, destino)
        self._decidir(p.consulta)
        return destino

    @staticmethod
    def _entregar(p: _Percurso, resposta: _Resposta) -> Pagina:
        sucesso = 200 <= resposta.status < 300
        return Pagina(
            url_final=p.atual,
            status=resposta.status,
            tipo_conteudo=resposta.tipo,
            bytes_lidos=len(resposta.corpo),
            motivo=None,
            papel=p.papel,
            corpo=resposta.corpo if sucesso else b"",
        )

    # ------------------------------------------------------------------------- robots.txt
    def _permitir(self, p: _Percurso) -> None:
        if not self._robots_de(p).permitido(_caminho(p.atual)):
            raise _Parar(Motivo.ROBOTS_PROIBE)

    def _robots_de(self, p: _Percurso) -> Robots:
        origem = _origem(p.atual)
        if origem not in self._robots:
            self._robots[origem] = self._baixar_robots(origem, p)
        return self._robots[origem]

    def _baixar_robots(self, origem: str, p: _Percurso) -> Robots:
        """RFC 9309: 2xx lê; 4xx (fora o bloqueio) é "sem robots.txt"; o resto é inacessível."""
        resposta = self._resposta_do_robots(origem, p)
        if 200 <= resposta.status < 300:
            return self._interpretar(origem, resposta)
        if 400 <= resposta.status < 500:
            return Robots("", self._agente)
        raise _Parar(Motivo.ROBOTS_INACESSIVEL, encerra=True, status=resposta.status)

    def _resposta_do_robots(self, origem: str, p: _Percurso) -> _Resposta:
        url = f"{origem}/robots.txt"
        teto = min(LIMITE_ROBOTS_BYTES, self._limites.max_bytes_por_pagina)
        consulta = self._consulta_de_subrecurso(p.atual, url)
        self._decidir(consulta, encerra=True)
        try:
            for _ in range(self._limites.max_redirects + 1):
                resposta = self._trocar(url, teto, consulta, encerra=True)
                if resposta.status not in STATUS_REDIRECT or not resposta.location:
                    return resposta
                destino = self._destino_do_robots(url, resposta)
                consulta = self._consulta_de_redirect(url, destino)
                self._decidir(consulta, encerra=True)
                url = destino
        except _Parar as parada:
            if parada.motivo is Motivo.REDIRECT_INVALIDO:
                raise _Parar(Motivo.ROBOTS_INACESSIVEL, encerra=True) from None
            raise
        raise _Parar(Motivo.ROBOTS_INACESSIVEL, encerra=True)

    @staticmethod
    def _destino_do_robots(url: str, resposta: _Resposta) -> str:
        try:
            return _canonica(urljoin(url, resposta.location or ""))
        except ERROS_DE_URL:
            raise _Parar(Motivo.ROBOTS_INACESSIVEL, encerra=True) from None

    def _interpretar(self, origem: str, resposta: _Resposta) -> Robots:
        try:
            robots = Robots(resposta.corpo.decode("utf-8", "replace"), self._agente)
        except CrawlDelayInvalido:
            raise _Parar(Motivo.CRAWL_DELAY_INVALIDO, encerra=True) from None
        atraso = robots.crawl_delay
        if atraso is not None:
            if atraso > self._limites.crawl_delay_max_s:
                raise _Parar(Motivo.CRAWL_DELAY_ACIMA_DO_TETO, encerra=True)
            self._ritmo.registrar_atraso(_dominio_de(origem), atraso)
        return robots

    # ------------------------------------------------------------------------------ pedido
    def _trocar(
        self, url: str, teto_pagina: int, consulta: Consulta, *, encerra: bool = False
    ) -> _Resposta:
        """Um pedido com ritmo; no 429 espera o Retry-After (com teto) e tenta uma vez mais.

        A nova tentativa espera primeiro, consulta o Policy Gate de novo depois da espera e só
        então envia: a autorização vale por pedido, não por busca, e uma decisão tomada antes da
        espera poderia já ter vencido quando o pedido sai (L-076).
        """
        dominio = _dominio_de(url)
        resposta = self._uma_troca(url, dominio, teto_pagina)
        if resposta.status == 429:
            self._adiar_por_429(dominio, resposta)
            resposta = self._uma_troca(
                url,
                dominio,
                teto_pagina,
                depois_da_espera=lambda: self._decidir(consulta, encerra=encerra),
            )
            if resposta.status == 429:
                raise _Parar(Motivo.LIMITE_429, encerra=True, status=429)
        self._classificar(resposta)
        return resposta

    def _uma_troca(
        self,
        url: str,
        dominio: str,
        teto_pagina: int,
        depois_da_espera: Callable[[], None] | None = None,
    ) -> _Resposta:
        """Ritmo do domínio, o que precisar decidir depois da espera, e só então o pedido."""
        self._conferir_execucao()
        self._conferir_tempo_da_execucao(self._ritmo.espera_necessaria(dominio))
        self._ritmo.aguardar(dominio)
        if depois_da_espera is not None:
            depois_da_espera()
            # O Gate pode ter demorado: o início do pedido, para o intervalo do próximo, é agora.
            self._ritmo.marcar(dominio)
        self._pedidos += 1
        return self._requisitar(url, teto_pagina)

    def _adiar_por_429(self, dominio: str, resposta: _Resposta) -> None:
        espera = _retry_after(resposta.retry_after, self._agora_utc())
        if espera is None:
            raise _Parar(Motivo.RETRY_AFTER_INVALIDO, encerra=True, status=429)
        if espera > self._limites.retry_after_max_s:
            raise _Parar(Motivo.RETRY_AFTER_ACIMA_DO_TETO, encerra=True, status=429)
        self._ritmo.adiar(dominio, espera)

    @staticmethod
    def _classificar(resposta: _Resposta) -> None:
        """Captcha ou página de desafio encerram o domínio (o status de recusa já foi tratado)."""
        if _e_desafio(resposta):
            raise _encerrar(resposta, Motivo.DESAFIO)

    @staticmethod
    def _recusar_pelo_status(status: int, tipo: str | None) -> None:
        """401, 403, 407 e 451 encerram o domínio só pelo status, sem ler o corpo (L-030).

        O corpo de uma recusa pode estourar o teto, cair no meio ou ter um marcador de desafio;
        nada disso muda o motivo nem deixa o domínio aberto.
        """
        if status == 401:
            raise _Parar(Motivo.EXIGE_LOGIN, encerra=True, status=status, tipo=tipo)
        if status in STATUS_BLOQUEIO:
            raise _Parar(Motivo.BLOQUEIO, encerra=True, status=status, tipo=tipo)

    def _requisitar(self, url: str, teto_pagina: int) -> _Resposta:
        inicio = self._relogio()
        fim = min(
            inicio + self._limites.tempo_por_pagina_s,
            self._inicio + self._limites.tempo_por_execucao_s,
        )
        if fim <= inicio:
            raise _Parar(self._motivo_de_tempo())
        # O que resta do prazo vai a cada etapa de rede: ao httpx, como `timeout` do pedido, e ao
        # `Prazo` do cliente próprio, que ainda limita DNS, fallback, TLS, leitura e escrita.
        self._prazo.definir(fim)
        try:
            with self._cliente.stream(
                "GET",
                url,
                headers=self._cabecalhos,
                follow_redirects=False,
                timeout=httpx.Timeout(fim - inicio),
            ) as bruta:
                return self._ler(bruta, inicio, teto_pagina)
        except (httpx.InvalidURL, UnicodeError):
            # O httpx monta o pedido do redirect mesmo sem segui-lo: `Location` malformado. O
            # nome internacional inválido (`xn--`) sai como `UnicodeError`, não como `InvalidURL`.
            raise _Parar(Motivo.REDIRECT_INVALIDO) from None
        except httpx.HTTPError as erro:
            raise self._parar_por_rede(erro) from None
        finally:
            self._prazo.definir(None)
            self._cliente.cookies.clear()  # sem sessão entre pedidos.

    def _motivo_de_tempo(self) -> Motivo:
        """Qual prazo acabou: o da execução, se ela já passou do limite; senão o da página."""
        if self._relogio() - self._inicio >= self._limites.tempo_por_execucao_s:
            return Motivo.LIMITE_TEMPO_EXECUCAO
        return Motivo.LIMITE_TEMPO_PAGINA

    def _parar_por_rede(self, erro: httpx.HTTPError) -> _Parar:
        """Falha de rede em motivo estável, sem repetir a mensagem (ela traz a URL)."""
        if isinstance(erro.__cause__, DestinoNaoPublico):
            return _Parar(Motivo.DESTINO_NAO_PUBLICO, encerra=True)
        if isinstance(erro, httpx.TimeoutException):
            return _Parar(self._motivo_de_tempo())
        return _Parar(Motivo.ERRO_DE_REDE)

    def _ler(self, bruta: httpx.Response, inicio: float, teto_pagina: int) -> _Resposta:
        tipo = (bruta.headers.get("content-type") or "")[:_TIPO_MAXIMO] or None
        location = bruta.headers.get("location")
        retry = bruta.headers.get("retry-after")
        status = bruta.status_code
        self._conferir_tempo(inicio, status, tipo, 0)
        if status == 429 or (status in STATUS_REDIRECT and location):
            return _Resposta(status, tipo, location, retry, b"")
        self._recusar_pelo_status(status, tipo)
        corpo = self._corpo(bruta, inicio, self._teto(teto_pagina), status, tipo)
        return _Resposta(status, tipo, location, retry, corpo)

    def _teto(self, teto_pagina: int) -> _Teto:
        restante = self._limites.max_bytes_por_execucao - self._bytes
        if teto_pagina <= restante:
            return _Teto(teto_pagina, Motivo.LIMITE_BYTES_PAGINA)
        return _Teto(restante, Motivo.LIMITE_BYTES_EXECUCAO)

    def _corpo(
        self,
        bruta: httpx.Response,
        inicio: float,
        teto: _Teto,
        status: int,
        tipo: str | None,
    ) -> bytes:
        """Lê o corpo contando os bytes transferidos e os expandidos, e para ao esgotar o saldo.

        O saldo da execução perde o maior dos dois totais, também numa leitura interrompida.
        """
        declarado = _tamanho_declarado(bruta.headers)
        if declarado is not None and declarado > teto.bytes:
            raise _Parar(teto.motivo, status=status, tipo=tipo)
        partes: list[bytes] = []
        total = 0
        transferidos = _Contador()
        antes = self._bytes
        try:
            for pedaco in self._pedacos(bruta, teto, status, tipo, transferidos):
                total += len(pedaco)
                self._bytes = antes + max(total, transferidos.valor)
                if total > teto.bytes:
                    raise _Parar(
                        teto.motivo, status=status, tipo=tipo, bytes_lidos=total
                    )
                self._conferir_tempo(inicio, status, tipo, total)
                partes.append(pedaco)
        except CorpoIlegivel:
            raise _Parar(
                Motivo.CORPO_ILEGIVEL, status=status, tipo=tipo, bytes_lidos=total
            ) from None
        finally:
            self._bytes = antes + max(total, transferidos.valor)
        return b"".join(partes)

    def _pedacos(
        self,
        bruta: httpx.Response,
        teto: _Teto,
        status: int,
        tipo: str | None,
        transferidos: _Contador,
    ) -> Iterator[bytes]:
        """Pedaços do corpo, expandidos aos poucos (`raio_x.site.corpo`), nunca de uma vez."""
        if bruta.is_stream_consumed:
            # Um transporte de teste já entregou a resposta lida e decodificada: nada a limitar.
            yield from bruta.iter_bytes()
            return
        yield from expandir(
            self._transferidos(bruta, teto, status, tipo, transferidos),
            codificacao(bruta.headers),
        )

    @staticmethod
    def _transferidos(
        bruta: httpx.Response,
        teto: _Teto,
        status: int,
        tipo: str | None,
        contador: _Contador,
    ) -> Iterator[bytes]:
        """Bytes que vieram pela rede, antes de descomprimir; o saldo vale para eles também."""
        for pedaco in bruta.iter_raw():
            contador.valor += len(pedaco)
            if contador.valor > teto.bytes:
                raise _Parar(
                    teto.motivo, status=status, tipo=tipo, bytes_lidos=contador.valor
                )
            yield pedaco

    def _conferir_tempo(
        self, inicio: float, status: int, tipo: str | None, lidos: int
    ) -> None:
        if self._relogio() - inicio > self._limites.tempo_por_pagina_s:
            raise _Parar(
                Motivo.LIMITE_TEMPO_PAGINA, status=status, tipo=tipo, bytes_lidos=lidos
            )
        try:
            self._conferir_tempo_da_execucao()
        except _Parar as parada:
            parada.status, parada.tipo, parada.bytes_lidos = status, tipo, lidos
            raise


def _texto(nome: str, valor: object) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise TransporteInvalido(f"{nome} deve ser um texto não vazio.")
    return valor
