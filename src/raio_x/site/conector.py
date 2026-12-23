"""Conector de site no contrato de pistas (#171, parte 3 da #38). Substituiu o Crawl4AI, retirado na parte 5.

Junta o transporte (`raio_x.site.transporte`, #169) e a extração (`raio_x.site.extracao`, #170):

- `ConectorSite` é o adaptador do grafo de pistas (`MANIFESTO`, `executar`): lê as páginas
  prioritárias de um domínio e devolve, como arestas `declara`, os CNPJs que o próprio site mostra.
  Com vínculo explícito, também relata o link observado para a página de agregador do alvo.
  `resolver_dominio_oficial` escolhe o domínio oficial por evidência e, na dúvida, manda para a
  revisão humana, sem escolher sozinho.
- `BuscadorSite` é o buscador do caminho padrão da análise: um `Callable[[str], dict]` com o formato
  que o Crawl4AI entregava (`status`, `url_final`, `evidencia_loja`, `markdown`, `erro`), então
  `coleta.coletar_linha` e o resto da análise não mudam.

O Policy Gate é montado aqui, com o resolvedor de DNS sob o prazo da execução (`ResolvedorNoPrazo`).
Não há navegador nem IA: página que depende de JavaScript é marcada `renderizacao_necessaria`.
Contrato completo: `docs/engenharia/site.md`, seção Conector.
"""

import codecs
import hashlib
import logging
import math
import re
import time
import unicodedata
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import partial
from types import TracebackType
from typing import Any, Final, Self
from urllib.parse import urlsplit

import httpcore
import httpx

from raio_x.empresas import IdentidadeInvalida, normalizar_cnpj, normalizar_recurso
from raio_x.erros import ErroSift
from raio_x.guardrails_url import avaliar_url
from raio_x.observabilidade import NOME_LOGGER
from raio_x.pistas import (
    ESCOPO_PADRAO,
    Action,
    Edge,
    EvidenciaRef,
    FalhaDaFonte,
    MotivoNegacao,
    Node,
    Origem,
    PistaInvalida,
    PolicyGate,
    Relacao,
    Result,
    ResultadoInvalido,
)
from raio_x.site.extracao import Campo, DadosDoSite, ExtracaoInvalida, extrair
from raio_x.site.manifesto import (
    ACAO_LER,
    ADAPTADOR,
    FONTE_SITES,
    MANIFESTO,
    PAGINAS_PRIORITARIAS,
)
from raio_x.site.rede import Resolvedor, resolver_no_prazo, resolver_sistema
from raio_x.site.texto import Link, PaginaLida, TextoInvalido, ler_pagina
from raio_x.site.transporte import (
    EstadoPorDominio,
    Limites,
    Motivo,
    Pagina,
    Transporte,
)

_LOG = logging.getLogger(f"{NOME_LOGGER}.coleta")

# Sinais de página bloqueada ou vazia (WAF, captcha, exige JS) e tamanho mínimo do texto para
# `evidencia_loja`. Moram aqui (antes em `coleta.py`) porque `coleta` chama o conector, e não o
# contrário; os valores são os mesmos de antes.
MARCAS_DE_BLOQUEIO: Final = re.compile(
    r"access denied|captcha|just a moment|attention required|403 forbidden|"
    r"verify you are human|enable javascript|request blocked",
    re.I,
)
MIN_CARACTERES_EVIDENCIA: Final = 300

PORTA_DO_GATE: Final = (
    443  # o Gate só quer os endereços do nome; a porta não muda a resposta.
)
RENDERIZACAO_NECESSARIA: Final = "renderizacao_necessaria"
TIPOS_HTML: Final = frozenset({"text/html", "application/xhtml+xml"})
LIMITE_DE_CANDIDATOS: Final = 5
_CATEGORIAS: Final = {
    "sobre": {
        "sobre",
        "sobre nos",
        "quem somos",
        "institucional",
        "a empresa",
        "empresa",
    },
    "servicos": {
        "servicos",
        "nossos servicos",
        "solucoes",
        "nossas solucoes",
        "especialidades",
        "areas de atuacao",
    },
    "contato": {"contato", "contatos", "fale conosco", "onde estamos"},
    "agendamento": {
        "agendamento",
        "agendar",
        "agende",
        "agende sua consulta",
        "agendar consulta",
        "marcar consulta",
        "marque sua consulta",
        "reservas",
        "reservar",
    },
}


# ------------------------------------------------------------------------------ Policy Gate
class ResolvedorNoPrazo:
    """Resolvedor de DNS do Policy Gate que nunca espera além do prazo da execução (#171).

    A resolução roda no mesmo mecanismo do transporte (`rede.resolver_no_prazo`): num fio `daemon`
    à parte, contada no limite compartilhado de resoluções pendentes do processo. Passado o prazo,
    a espera acaba e o Gate recebe `OSError` (o nome não resolveu: `dns_nao_resolveu`); quem
    conta o prazo da execução (`Transporte`) trata a decisão como `limite_tempo_execucao`.
    """

    def __init__(
        self,
        restante: Callable[[], float],
        resolvedor: Resolvedor = resolver_sistema,
    ) -> None:
        if not callable(restante) or not callable(resolvedor):
            raise TypeError("restante e resolvedor devem ser chamáveis.")
        self._restante = restante
        self._resolvedor = resolvedor

    def __call__(self, host: str) -> list[str]:
        restante = self._restante()
        if restante <= 0:
            raise OSError("prazo da execução esgotado")
        try:
            return resolver_no_prazo(self._resolvedor, host, PORTA_DO_GATE, restante)
        except httpcore.ConnectTimeout:
            raise OSError("resolução de DNS fora do prazo da execução") from None


def abrir_transporte(
    limites: Limites | None = None,
    *,
    cliente: httpx.Client | None = None,
    relogio: Callable[[], float] = time.monotonic,
    dormir: Callable[[float], None] = time.sleep,
    resolvedor_dns: Resolvedor | None = None,
    guardrail_url: Callable[[str], dict[str, Any]] = avaliar_url,
    rede: httpcore.NetworkBackend | None = None,
    estado: EstadoPorDominio | None = None,
) -> Transporte:
    """Transporte de uma execução, com o Policy Gate já montado sob o prazo dela.

    `estado` é o ritmo, o robots.txt e os domínios encerrados que o coletor guarda entre
    transportes (veja `BuscadorSite`); sem ele, cada transporte começa do zero.
    """
    criado: list[Transporte] = []

    def restante() -> float:
        return criado[0].restante_da_execucao() if criado else math.inf

    dns = resolvedor_dns or resolver_sistema
    gate = PolicyGate(
        resolvedor=ResolvedorNoPrazo(restante, dns), guardrail_url=guardrail_url
    )
    transporte = Transporte(
        gate,
        MANIFESTO,
        limites=limites,
        cliente=cliente,
        relogio=relogio,
        dormir=dormir,
        resolvedor=dns,
        rede=rede,
        estado=estado,
    )
    criado.append(transporte)
    return transporte


# ------------------------------------------------------------------------- ler um site
@dataclass(frozen=True, slots=True)
class PaginaDoSite:
    """Uma página buscada: o resultado do transporte e, em 2xx de HTML, o texto e os campos."""

    pagina: Pagina
    lida: PaginaLida | None = None
    dados: DadosDoSite | None = None
    erro: str = ""


@dataclass(frozen=True, slots=True)
class LeituraDoSite:
    """As páginas lidas de um site, a inicial primeiro e depois as prioritárias, em ordem."""

    paginas: tuple[PaginaDoSite, ...]

    @property
    def inicial(self) -> PaginaDoSite:
        return self.paginas[0]


def _sem_acento(texto: str) -> str:
    base = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in base if not unicodedata.combining(c))


def _categoria(link: Link) -> str | None:
    """Categoria prioritária de um link (`sobre`, `servicos`, ...) pelo texto ou pelo caminho."""
    caminho = [
        _sem_acento(s).replace("-", " ") for s in urlsplit(link.url).path.split("/")
    ]
    nomes = {_sem_acento(link.texto).strip(" :"), *caminho}
    for categoria in PAGINAS_PRIORITARIAS:
        if nomes & _CATEGORIAS[categoria]:
            return categoria
    return None


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def _prioritarias(inicial: PaginaDoSite) -> list[str]:
    """Uma URL por categoria (sobre, serviços, contato, agendamento), do mesmo site."""
    if inicial.lida is None:
        return []
    base = inicial.pagina.url_final
    escolhidas: dict[str, str] = {}
    for link in inicial.lida.links:
        categoria = _categoria(link)
        if categoria is None or categoria in escolhidas:
            continue
        if _host(link.url) == _host(base) and link.url != base:
            escolhidas[categoria] = link.url
    return [escolhidas[c] for c in PAGINAS_PRIORITARIAS if c in escolhidas]


# Codecs de texto do Python que não são codificação de página. `punycode` às vezes decodifica sem
# erro e corta o texto no último hífen; os outros dois sempre falham.
_CODECS_SEM_PAGINA: Final = frozenset({"idna", "punycode", "undefined"})


def _html_de(pagina: Pagina) -> str:
    """Texto do corpo, no `charset` do cabeçalho; byte inválido vira `�`.

    Sem charset, ou com um desconhecido ou que não é de texto (`hex`, `zlib`), vale UTF-8: quem
    escolhe o cabeçalho é o site, e um valor errado nele não derruba a leitura.
    """
    charset = "utf-8"
    for parte in (pagina.tipo_conteudo or "").split(";")[1:]:
        chave, _, valor = parte.partition("=")
        if chave.strip().lower() == "charset":
            charset = valor.strip().strip("\"'") or charset
    try:
        if codecs.lookup(charset).name in _CODECS_SEM_PAGINA:
            charset = "utf-8"
        return pagina.corpo.decode(charset, errors="replace")
    except (LookupError, ValueError):
        return pagina.corpo.decode("utf-8", errors="replace")


def pagina_do_site(pagina: Pagina) -> PaginaDoSite:
    """O texto e os campos de uma página já recebida. Não busca nada."""
    if pagina.motivo is not None or not pagina.corpo:
        return PaginaDoSite(pagina)
    if pagina.tipo_midia not in TIPOS_HTML:
        return PaginaDoSite(pagina, erro="conteudo_nao_html")
    html = _html_de(pagina)
    try:
        lida = ler_pagina(pagina.url_final, html)
        dados = extrair(pagina.url_final, html)
    except (TextoInvalido, ExtracaoInvalida):
        return PaginaDoSite(pagina, erro="html_ilegivel")
    return PaginaDoSite(pagina, lida, dados)


def _buscar_e_ler(transporte: Transporte, url: str) -> PaginaDoSite:
    return pagina_do_site(transporte.buscar(url))


def ler_site(transporte: Transporte, url: str) -> LeituraDoSite:
    """Busca a página inicial e, se ela veio, as prioritárias que ela mesma linka.

    Tudo passa pelo transporte (Policy Gate, robots.txt, ritmo e limites). Uma página prioritária
    que falha não derruba a leitura: fica na lista, com o motivo do transporte.
    """
    inicial = _buscar_e_ler(transporte, url)
    paginas = [inicial]
    if inicial.lida is not None and not inicial.lida.precisa_renderizar:
        paginas += [_buscar_e_ler(transporte, alvo) for alvo in _prioritarias(inicial)]
    return LeituraDoSite(tuple(paginas))


# ---------------------------------------------------------------------- falha da fonte (#275)
_FALHA_DO_MOTIVO: Final = {
    Motivo.LIMITE_TEMPO_PAGINA: FalhaDaFonte.TEMPO_ESGOTADO,
    Motivo.ERRO_DE_REDE: FalhaDaFonte.CONEXAO_RECUSADA,
    Motivo.LIMITE_429: FalhaDaFonte.LIMITE_DE_REQUISICOES,
    Motivo.RETRY_AFTER_INVALIDO: FalhaDaFonte.LIMITE_DE_REQUISICOES,
    Motivo.RETRY_AFTER_ACIMA_DO_TETO: FalhaDaFonte.LIMITE_DE_REQUISICOES,
}
# Motivo que encerrou o domínio, quando a falha dele vale para o pedido que nem saiu. O transporte
# não guarda o status do robots.txt inacessível, que quase sempre é 5xx.
_FALHA_DO_ENCERRADO: Final = {
    **{motivo.value: falha for motivo, falha in _FALHA_DO_MOTIVO.items()},
    Motivo.ROBOTS_INACESSIVEL.value: FalhaDaFonte.ERRO_DO_SERVIDOR,
}


def _falha_da_pagina(pagina: Pagina) -> FalhaDaFonte | None:
    if pagina.motivo is Motivo.DESAFIO:  # o site respondeu: recusou o robô.
        return None
    if pagina.status is not None and 500 <= pagina.status <= 599:
        return FalhaDaFonte.ERRO_DO_SERVIDOR
    if pagina.motivo is Motivo.NEGADO_PELO_GATE:
        sem_nome = pagina.detalhe == MotivoNegacao.DNS_NAO_RESOLVEU.value
        return FalhaDaFonte.NOME_NAO_RESOLVIDO if sem_nome else None
    if pagina.motivo is Motivo.DOMINIO_ENCERRADO:
        return _FALHA_DO_ENCERRADO.get(pagina.detalhe or "")
    return None if pagina.motivo is None else _FALHA_DO_MOTIVO.get(pagina.motivo)


def falha_da_leitura(leitura: LeituraDoSite) -> FalhaDaFonte | None:
    """Por que o site não respondeu, para o `Result`; `None` se ao menos uma página respondeu.

    Tabela completa em `docs/engenharia/site.md`, "Falha da fonte". 404, robots.txt que proíbe,
    recusa por política e limite do próprio Sift não são falha do site.
    """
    falhas = [_falha_da_pagina(p.pagina) for p in leitura.paginas]
    return None if None in falhas else falhas[0]


# ------------------------------------------------------------------------ domínio oficial
class Situacao(StrEnum):
    OFICIAL = "oficial"
    REVISAO_HUMANA = "revisao_humana"
    SEM_EVIDENCIA = "sem_evidencia"


class Indicio(StrEnum):
    """O que sustenta (ou contradiz) um domínio. Só `CNPJ_NA_PAGINA` é prova de identidade."""

    CATALOGO = "catalogo"
    JSON_LD = "json_ld"
    CNPJ_NA_PAGINA = "cnpj_na_pagina"
    CNPJ_DIVERGENTE = "cnpj_divergente"


@dataclass(frozen=True, slots=True)
class DominioOficial:
    """Resultado da resolução. `dominio` só existe quando `situacao` é `oficial`."""

    situacao: Situacao
    dominio: str | None
    motivo: str
    indicios: Mapping[str, tuple[Indicio, ...]]


def _cnpj_de(valor: str) -> str | None:
    try:
        return normalizar_cnpj(valor)
    except IdentidadeInvalida:
        return None


def _cnpjs_da_pagina(dados: DadosDoSite) -> set[str]:
    """CNPJs que a página mostra (texto ou `taxID` do JSON-LD), só os de dígitos conferidos."""
    achados = {c for c in (_cnpj_de(campo.valor) for campo in dados.cnpjs) if c}
    return achados | {
        c
        for campo in dados.json_ld
        if campo.rotulo.endswith(".taxID") and (c := _cnpj_de(campo.valor)) is not None
    }


def _json_ld_do_dominio(dominio: str, dados: DadosDoSite) -> bool:
    """O JSON-LD da página declara, como `url`, o próprio domínio."""
    return any(
        campo.rotulo.endswith(".url") and _dominio_de(campo.valor) == dominio
        for campo in dados.json_ld
    )


def _dominio_de(url: str) -> str:
    """Domínio registrável de uma URL ou de um nome de host (`www.empresa.example`)."""
    host = (urlsplit(url if "//" in url else f"//{url}").hostname or "").lower()
    try:
        return normalizar_recurso("dominio", host)
    except IdentidadeInvalida:
        return host


def _indicios(
    dominio: str,
    paginas: Sequence[DadosDoSite],
    cnpj: str | None,
    catalogo: Collection[str],
) -> tuple[Indicio, ...]:
    achados: list[Indicio] = []
    if dominio in catalogo:
        achados.append(Indicio.CATALOGO)
    if any(_json_ld_do_dominio(dominio, d) for d in paginas):
        achados.append(Indicio.JSON_LD)
    vistos = set().union(*(_cnpjs_da_pagina(d) for d in paginas)) if paginas else set()
    if cnpj is not None and cnpj in vistos:
        achados.append(Indicio.CNPJ_NA_PAGINA)
    elif cnpj is not None and any(v[:8] != cnpj[:8] for v in vistos):
        achados.append(Indicio.CNPJ_DIVERGENTE)
    return tuple(achados)


def _revisao(
    motivo: str, indicios: Mapping[str, tuple[Indicio, ...]]
) -> DominioOficial:
    return DominioOficial(Situacao.REVISAO_HUMANA, None, motivo, indicios)


def _oficial(
    dominio: str, motivo: str, indicios: Mapping[str, tuple[Indicio, ...]]
) -> DominioOficial:
    return DominioOficial(Situacao.OFICIAL, dominio, motivo, indicios)


def decidir_dominio_oficial(
    paginas_por_dominio: Mapping[str, Sequence[DadosDoSite]],
    *,
    cnpj: str | None = None,
    dominios_do_catalogo: Collection[str] = (),
) -> DominioOficial:
    """Escolhe o domínio oficial entre candidatos, só quando a evidência é inequívoca.

    Regras (`docs/engenharia/site.md`, "Domínio oficial"): um único domínio que mostra o CNPJ do
    alvo é o oficial, desde que o catálogo não aponte outro; mais de um domínio com o CNPJ, ou
    evidências que apontam para domínios diferentes, vão para a revisão humana. Sem CNPJ do alvo,
    vale o único candidato declarado pelo catálogo ou pelo JSON-LD do próprio site. Domínio cuja
    página mostra o CNPJ de outra empresa é descartado. Nunca escolhe entre iguais.
    """
    alvo = None if cnpj is None else _cnpj_de(cnpj)
    catalogo = {_dominio_de(d) for d in dominios_do_catalogo}
    indicios = {
        _dominio_de(d): _indicios(_dominio_de(d), paginas, alvo, catalogo)
        for d, paginas in paginas_por_dominio.items()
    }
    validos = {d: i for d, i in indicios.items() if Indicio.CNPJ_DIVERGENTE not in i}
    if not indicios:
        return DominioOficial(Situacao.SEM_EVIDENCIA, None, "sem_candidato", indicios)
    if not validos:
        return _revisao("cnpj_divergente", indicios)
    fortes = [d for d, i in validos.items() if Indicio.CNPJ_NA_PAGINA in i]
    if len(fortes) > 1:
        return _revisao("mais_de_um_dominio_com_o_cnpj", indicios)
    if fortes:
        outros = [
            d for d, i in validos.items() if d != fortes[0] and Indicio.CATALOGO in i
        ]
        if outros:
            return _revisao("evidencias_apontam_dominios_diferentes", indicios)
        return _oficial(fortes[0], "cnpj_na_pagina", indicios)
    return _sem_cnpj(validos, indicios)


def _sem_cnpj(
    validos: Mapping[str, tuple[Indicio, ...]],
    indicios: Mapping[str, tuple[Indicio, ...]],
) -> DominioOficial:
    declarados = [d for d, i in validos.items() if i]
    if len(validos) > 1 and declarados:
        return _revisao("candidatos_ambiguos", indicios)
    if len(validos) > 1:
        return _revisao("candidatos_sem_evidencia", indicios)
    if declarados:
        return _oficial(declarados[0], "unico_candidato_declarado", indicios)
    return DominioOficial(Situacao.SEM_EVIDENCIA, None, "sem_evidencia", indicios)


# ---------------------------------------------------------------------------- adaptador
def _id_da_evidencia(campo: Campo) -> str:
    base = "|".join(
        (campo.valor, campo.origem.url, campo.origem.seletor, campo.origem.trecho)
    )
    return "site:" + hashlib.sha256(base.encode("utf-8")).hexdigest()[:24]


@dataclass(frozen=True, slots=True)
class VinculoAgregador:
    """Par já delimitado para uma investigação. Não concede direito de acesso."""

    dominio: Node
    pagina: Node
    evidencia_permitida: Callable[[Origem, Node], EvidenciaRef | None]

    def __post_init__(self) -> None:
        if not isinstance(self.dominio, Node) or self.dominio.tipo != "dominio":
            raise PistaInvalida("Domínio de origem inválido.")
        if not isinstance(self.pagina, Node) or self.pagina.tipo != "url_canonica":
            raise PistaInvalida("Página de agregador inválida.")
        if not callable(self.evidencia_permitida):
            raise PistaInvalida("Verificador de evidência obrigatório.")

    def _observado(self, pagina: PaginaDoSite) -> bool:
        dados = pagina.dados
        if (
            dados is None
            or pagina.lida is None
            or pagina.lida.precisa_renderizar
            or pagina.pagina.status != 200
            or _host(dados.url) != self.dominio.valor
        ):
            return False
        return any(
            campo.origem.url == dados.url and self._e_a_pagina(campo.valor)
            for campo in dados.links_agregadores
        )

    def _e_a_pagina(self, link: str) -> bool:
        # O extrator aceita hosts que o `Node` recusa: esse link não é o do alvo.
        try:
            return Node("url_canonica", link) == self.pagina
        except IdentidadeInvalida:
            return False

    def pista(self, acao: Action, leitura: LeituraDoSite) -> tuple[Edge, ...]:
        if acao.recurso != self.dominio or acao.escopo != ESCOPO_PADRAO:
            return ()
        if not any(self._observado(p) for p in leitura.paginas):
            return ()
        origem = Origem(ADAPTADOR, FONTE_SITES, self.dominio)
        referencia = self.evidencia_permitida(origem, self.pagina)
        if referencia is None:
            return ()
        return (Edge(Relacao.LINKS_TO, self.dominio, self.pagina, origem, referencia),)


class ConectorSite:
    """Adaptador de site no contrato de pistas: `manifesto` e `executar(acao) -> Result`.

    Uma instância serve a uma execução (um `Transporte`), num só fluxo. O adaptador só devolve
    arestas; escolher a próxima Action é do roteador.
    """

    manifesto = MANIFESTO

    def __init__(
        self, transporte: Transporte, *, agregador: VinculoAgregador | None = None
    ) -> None:
        if not isinstance(transporte, Transporte):
            raise TypeError("transporte deve ser um Transporte.")
        if agregador is not None:
            if not isinstance(agregador, VinculoAgregador):
                raise PistaInvalida("Vínculo de agregador inválido.")
            self.manifesto = replace(
                MANIFESTO, emits=(*MANIFESTO.emits, "url_canonica")
            )
        self._agregador = agregador
        self._transporte = transporte

    def executar(self, acao: Action) -> Result:
        """Devolve os CNPJs declarados e, se configurado e observado, o link do alvo.

        Site que não respondeu volta sem arestas e com `falha` (`falha_da_leitura`).
        """
        if (
            acao.acao != ACAO_LER
            or acao.adaptador != ADAPTADOR
            or acao.recurso.tipo != "dominio"
        ):
            raise PistaInvalida("Ação fora do que o conector de site executa.")
        url = f"https://{acao.recurso.valor}/"
        if self._agregador is None:
            leitura = ler_site(self._transporte, url)
            return Result(acao, _arestas(acao, leitura), falha_da_leitura(leitura))
        try:
            leitura = ler_site(self._transporte, url)
            pistas = _arestas(acao, leitura) + self._agregador.pista(acao, leitura)
        except Exception:  # noqa: BLE001 — leitor e verificador podem expor a resposta.
            pistas = None
        if pistas is None:
            # Fora do except para não reter o conteúdo da exceção original.
            raise ResultadoInvalido(
                "Leitura do site ou verificação de evidência inválida."
            )
        return Result(acao, pistas, falha_da_leitura(leitura))

    def resolver_dominio_oficial(
        self,
        candidatos: Sequence[str],
        *,
        cnpj: str | None = None,
        dominios_do_catalogo: Collection[str] = (),
    ) -> DominioOficial:
        """Lê a página inicial de cada candidato (no máximo `LIMITE_DE_CANDIDATOS`) e decide."""
        dominios = list(dict.fromkeys(_dominio_de(c) for c in candidatos))
        if len(dominios) > LIMITE_DE_CANDIDATOS:
            raise ValueError("candidatos acima do limite.")
        lidas = {
            d: [
                p.dados
                for p in ler_site(self._transporte, f"https://{d}/").paginas
                if p.dados is not None
            ]
            for d in dominios
        }
        return decidir_dominio_oficial(
            lidas, cnpj=cnpj, dominios_do_catalogo=dominios_do_catalogo
        )


def _arestas(acao: Action, leitura: LeituraDoSite) -> tuple[Edge, ...]:
    origem = Origem(ADAPTADOR, FONTE_SITES, acao.recurso)
    vistos: dict[Node, Edge] = {}
    for pagina in leitura.paginas:
        for campo in pagina.dados.cnpjs if pagina.dados else ():
            destino = Node("cnpj", campo.valor)
            if destino not in vistos:
                vistos[destino] = Edge(
                    Relacao.DECLARA,
                    acao.recurso,
                    destino,
                    origem,
                    EvidenciaRef(_id_da_evidencia(campo)),
                )
    return tuple(vistos.values())


# ------------------------------------------------------------- buscador da análise atual
def _markdown(leitura: LeituraDoSite) -> str:
    """Texto da página inicial, a única que a análise consome como evidência.

    A `fonte` que a coleta guarda é a URL dela; texto de outra página não entra aqui, para não ser
    atribuído a uma URL que não o mostra. As prioritárias seguem em `paginas`, cada uma com o
    próprio texto, a própria URL e o próprio estado.
    """
    lida = leitura.inicial.lida
    return "" if lida is None else lida.markdown


def _motivo(pagina: Pagina) -> str:
    motivo = pagina.motivo.value if pagina.motivo else ""
    return f"{motivo}: {pagina.detalhe}" if pagina.detalhe else motivo


def _erro_de_renderizacao() -> str:
    return f"{RENDERIZACAO_NECESSARIA}: a página depende de JavaScript para mostrar o conteúdo"


def _entrada(pagina: PaginaDoSite) -> dict[str, Any]:
    """A página como `paginas` a entrega: URL, status, estado, e o texto dela, se foi lida."""
    lida = pagina.lida
    renderizar = lida is not None and lida.precisa_renderizar
    return {
        "url": pagina.pagina.url_final,
        "status": pagina.pagina.status or 0,
        "erro": _erro_de_renderizacao()
        if renderizar
        else _motivo(pagina.pagina) or pagina.erro,
        "renderizacao_necessaria": renderizar,
        "markdown": "" if lida is None or renderizar else lida.markdown,
    }


def resposta_do_site(leitura: LeituraDoSite) -> dict[str, Any]:
    """Converte a leitura no formato de resposta da coleta (o que o Crawl4AI entregava, hoje retirado).

    `status` e `url_final` são os da página inicial; `erro` leva o motivo de uma parada do
    transporte (`robots_proibe`, `bloqueio`, ...), `renderizacao_necessaria` ou o problema do
    conteúdo, e `coletar_linha` o grava como `pendencia`. `markdown` é o texto da página inicial.
    `paginas` e `renderizacao_necessaria` são extras que a análise atual ignora: `paginas` traz a
    inicial e cada prioritária com a própria URL, status, erro, marca de renderização e texto.
    """
    inicial = leitura.inicial
    pagina = inicial.pagina
    entradas = [_entrada(p) for p in leitura.paginas]
    resposta: dict[str, Any] = {
        "status": pagina.status or 0,
        "url_final": pagina.url_final,
        "evidencia_loja": False,
        "markdown": "",
        "erro": _motivo(pagina) or inicial.erro,
        "renderizacao_necessaria": entradas[0]["renderizacao_necessaria"],
        "paginas": entradas,
    }
    if inicial.lida is None:
        return resposta
    if resposta["renderizacao_necessaria"]:
        resposta["erro"] = entradas[0]["erro"]
        return resposta
    texto = _markdown(leitura)
    resposta["markdown"] = texto
    resposta["evidencia_loja"] = (
        pagina.status == 200
        and len(texto) >= MIN_CARACTERES_EVIDENCIA
        and not MARCAS_DE_BLOQUEIO.search(texto[:3000])
    )
    return resposta


class ColetaNaoIniciada(ErroSift):
    """O cliente HTTP não abriu. A mensagem é fixa: nunca repete o texto da causa."""

    def __init__(self) -> None:
        super().__init__(
            "A coleta não começou: confira a configuração de rede do computador onde "
            "o Sift roda e envie de novo."
        )


class BuscadorSite:
    """Buscador do caminho padrão da coleta (CLI `coletar`, `python -m raio_x.coleta` e web).

    Contexto síncrono e `Callable[[str], dict]`. Cada site (domínio registrável) tem o seu
    `Transporte`, fechado quando outro site chega: prazo e limites de páginas valem por site, e um
    lote longo não esgota os de uma execução única. O do primeiro site é aberto na entrada do
    contexto, para uma falha ao criar o cliente HTTP parar a execução antes de qualquer site. O
    ritmo (com o Crawl-delay), o robots.txt e os domínios encerrados ficam num `EstadoPorDominio`
    que dura tanto quanto o buscador: voltar a um site, ou recuperar um 404 pela raiz, não zera o
    intervalo nem reabre o que o transporte encerrou.
    """

    def __init__(
        self,
        limites: Limites | None = None,
        *,
        cliente: httpx.Client | None = None,
        relogio: Callable[[], float] = time.monotonic,
        dormir: Callable[[float], None] = time.sleep,
        resolvedor_dns: Resolvedor | None = None,
        guardrail_url: Callable[[str], dict[str, Any]] = avaliar_url,
        rede: httpcore.NetworkBackend | None = None,
    ) -> None:
        estado = EstadoPorDominio(relogio, dormir)
        self._abrir = partial(
            abrir_transporte,
            limites,
            cliente=cliente,
            relogio=relogio,
            dormir=dormir,
            resolvedor_dns=resolvedor_dns,
            guardrail_url=guardrail_url,
            rede=rede,
            estado=estado,
        )
        self._atual: tuple[str, Transporte] | None = None
        self._reserva: Transporte | None = None

    def __enter__(self) -> Self:
        try:
            self._reserva = self._abrir()
        except Exception as erro:  # noqa: BLE001 — a mensagem pode trazer valor da configuração.
            _LOG.warning(
                "cliente_http_nao_abriu", extra={"tipo_erro": type(erro).__name__}
            )
            raise ColetaNaoIniciada from None
        return self

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        valor: BaseException | None,
        rastro: TracebackType | None,
    ) -> None:
        self.fechar()

    def fechar(self) -> None:
        self._fechar_atual()
        if self._reserva is not None:
            self._reserva.fechar()
            self._reserva = None

    def _fechar_atual(self) -> None:
        if self._atual is not None:
            self._atual[1].fechar()
            self._atual = None

    def __call__(self, url: str) -> dict[str, Any]:
        return resposta_do_site(ler_site(self._transporte_de(url), url))

    def _transporte_de(self, url: str) -> Transporte:
        chave = _dominio_de(url)
        if self._atual is None or self._atual[0] != chave:
            self._fechar_atual()
            reserva, self._reserva = self._reserva, None
            self._atual = (chave, self._abrir() if reserva is None else reserva)
        return self._atual[1]
