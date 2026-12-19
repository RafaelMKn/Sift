"""Policy Gate (#151, parte 2 da #37): direitos de fonte e proteção de rede para as pistas.

Implementa `AvaliadorPolitica` da parte 1 sem mudar o Protocol: `avaliar(acao, manifesto,
pista)` só aprova uma Action quando (1) a fonte de origem da pista permite repassar o dado,
(2) a fonte de destino permite a ação, ambas conforme `docs/coleta/politicas-fontes.md`, e
(3) o recurso, se for domínio ou URL, passa pela proteção de rede. Fonte sem entrada na tabela
de direitos é negada.

O módulo não toca a rede: o DNS (`resolvedor`) e o guardrail de URL (`guardrail_url`, na
prática `raio_x.guardrails_url.avaliar_url`) entram por injeção. Assim o pacote continua sem
importar `guardrails_*` (camada acima) nem `socket`, e os testes usam um DNS falso. Toda negação
devolve um `MotivoNegacao` estável e só ele: o texto não repete URL, host nem endereço.
Contrato completo: `docs/engenharia/pistas.md`.
"""

import ipaddress
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any
from urllib.parse import urlsplit

from raio_x.empresas import IdentidadeInvalida, normalizar_recurso
from raio_x.pistas.erros import PistaInvalida
from raio_x.pistas.manifesto import Manifesto
from raio_x.pistas.roteador import Decisao
from raio_x.pistas.tipos import Action, Clue, Node

Endereco = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolvedor = Callable[[str], Iterable[str]]
GuardrailUrl = Callable[[str], Mapping[str, Any]]

# Os quatro status de `docs/coleta/politicas-fontes.md` ("Regras de leitura"); "desligada" é o
# da BrasilAPI de CEP, que o documento descreve sem um dos três valores acima.
STATUS_DE_FONTE = ("permitido", "só com API/contrato", "proibido", "desligada")
ESQUEMAS = ("http", "https")


class MotivoNegacao(StrEnum):
    """Por que o Policy Gate negou. O valor é o código estável de log e RunEvent."""

    ORIGEM_DESCONHECIDA = "origem_desconhecida"
    ORIGEM_SEM_DIREITO = "origem_sem_direito"
    DESTINO_DESCONHECIDO = "destino_desconhecido"
    DESTINO_SEM_DIREITO = "destino_sem_direito"
    ESQUEMA_NAO_PERMITIDO = "esquema_nao_permitido"
    URL_INVALIDA = "url_invalida"
    HOST_PRIVADO = "host_privado_ou_reservado"
    URL_BLOQUEADA = "url_bloqueada_pelo_guardrail"
    URL_EXIGE_REVISAO = "url_exige_revisao"
    DNS_NAO_RESOLVEU = "dns_nao_resolveu"
    DNS_INTERNO = "dns_resolve_para_interno"
    ESQUEMA_REBAIXADO = "esquema_rebaixado"
    REDIRECT_PARA_FORA = "redirect_para_fora"
    SUBRECURSO_FORA_DO_DOMINIO = "subrecurso_fora_do_dominio"


# ---------------------------------------------------------------------- direitos
@dataclass(frozen=True, slots=True)
class Direitos:
    """O que uma fonte permite. `executar`: o Sift pode agir sobre ela (destino).

    `repassar`: o dado que ela devolveu pode alimentar uma pista para outra fonte (origem).
    """

    status: str
    executar: bool
    repassar: bool

    def __post_init__(self) -> None:
        if self.status not in STATUS_DE_FONTE:
            raise PistaInvalida(
                f"status inválido; use um de: {', '.join(STATUS_DE_FONTE)}."
            )
        if not isinstance(self.executar, bool) or not isinstance(self.repassar, bool):
            raise PistaInvalida("executar e repassar devem ser verdadeiro ou falso.")


def _pelo_status(status: str) -> Direitos:
    liberada = status == "permitido"
    return Direitos(status, executar=liberada, repassar=liberada)


# Status de cada fonte em `docs/coleta/politicas-fontes.md`; um teste compara os dois.
# Só `permitido` executa e repassa: `só com API/contrato` não vale sem contrato (nenhum foi
# feito), `proibido` e `desligada` não valem nunca.
DIREITOS_PADRAO: Mapping[str, Direitos] = MappingProxyType(
    {
        fonte: _pelo_status(status)
        for fonte, status in {
            "Dados abertos RFB/CNPJ": "permitido",
            "OpenStreetMap (Geofabrik + Pyosmium)": "permitido",
            "Sites das empresas (HTTPX + lxml, Extruct)": "permitido",
            "Busca web": "só com API/contrato",
            "Agregadores de links": "proibido",
            "Google Maps": "só com API/contrato",
            "Instagram": "proibido",
            "LinkedIn": "proibido",
            "Reclame Aqui": "proibido",
            "BrasilAPI: CNPJ": "permitido",
            "BrasilAPI: CEP e geocodificação": "desligada",
        }.items()
    }
)


def _tabela(direitos: object) -> Mapping[str, Direitos]:
    if (
        not isinstance(direitos, Mapping)
        or not direitos
        or not all(isinstance(f, str) and f.strip() for f in direitos)
        or not all(isinstance(d, Direitos) for d in direitos.values())
    ):
        raise PistaInvalida(
            "direitos deve ser um mapa não vazio de fonte para Direitos."
        )
    return MappingProxyType(dict(direitos))


# ------------------------------------------------------------------------- rede
# Redes que `ipaddress` não trata como não globais (ou trata de forma que muda entre versões do
# Python) e que não pertencem à internet pública. Mesma lista do transporte de coleta dos
# experimentos (`experiments/scrapers/transporte.py`), que não pode ser importado de `src`.
_REDES_NEGADAS = tuple(
    ipaddress.ip_network(rede)
    for rede in (
        "0.0.0.0/8",  # "esta rede".
        "100.64.0.0/10",  # compartilhado (CGNAT).
        "192.0.0.0/24",  # protocolo IETF.
        "192.88.99.0/24",  # relé 6to4 (obsoleto).
        "198.18.0.0/15",  # teste de desempenho.
        "240.0.0.0/4",  # reservado.
    )
)
_UNICAST_GLOBAL_V6 = ipaddress.ip_network("2000::/3")
_TEREDO = ipaddress.ip_network("2001::/32")
_SEIS_PARA_QUATRO = ipaddress.ip_network("2002::/16")
# Nomes que só existem dentro de uma rede (RFC 6761, RFC 8375 e usos comuns de rede local).
_SUFIXOS_INTERNOS = (
    "localhost",
    "local",
    "internal",
    "lan",
    "intranet",
    "corp",
    "home",
    "private",
    "localdomain",
    "home.arpa",
)


def endereco_publico(endereco: Endereco) -> bool:
    """`True` só para unicast global da internet (IPv4 e IPv6, inclusive IPv4 embutido em IPv6)."""
    if isinstance(endereco, ipaddress.IPv6Address):
        if endereco.ipv4_mapped is not None:  # ::ffff:a.b.c.d vale o IPv4 que carrega.
            return endereco_publico(endereco.ipv4_mapped)
        if endereco not in _UNICAST_GLOBAL_V6 or endereco in _TEREDO:
            return False
        # 2002:AABB:CCDD::/48 carrega o IPv4 AABB:CCDD.
        if endereco in _SEIS_PARA_QUATRO:
            ipv4 = ipaddress.IPv4Address((int(endereco) >> 80) & 0xFFFFFFFF)
            return endereco_publico(ipv4)
    elif any(endereco in rede for rede in _REDES_NEGADAS):
        return False
    return not (
        endereco.is_multicast
        or endereco.is_reserved
        or endereco.is_loopback
        or endereco.is_link_local
        or endereco.is_unspecified
        or endereco.is_private
        or not endereco.is_global
    )


def _endereco(texto: object) -> Endereco | None:
    if not isinstance(texto, str):
        return None
    try:
        return ipaddress.ip_address(texto.strip().strip("[]").split("%", 1)[0])
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class _Url:
    esquema: str
    host: str


def _ler_url(texto: str) -> _Url | MotivoNegacao:
    """Esquema e host da URL, ou o motivo de ela não servir."""
    try:
        partes = urlsplit(texto.strip())
        host = partes.hostname
        _ = partes.port  # levanta ValueError se a porta não for um número válido.
    except ValueError:
        return MotivoNegacao.URL_INVALIDA
    esquema = partes.scheme.lower()
    if esquema not in ESQUEMAS:
        return MotivoNegacao.ESQUEMA_NAO_PERMITIDO
    if not host or partes.username or partes.password:
        return MotivoNegacao.URL_INVALIDA
    return _Url(esquema, host.lower().rstrip("."))


def _host_privado(host: str) -> bool:
    """IP fora da internet pública, nome que só existe numa rede ou IP escrito de outro jeito."""
    literal = _endereco(host)
    if literal is not None:
        return not endereco_publico(literal)
    rotulos = host.split(".")
    ultimo = rotulos[-1]
    # Sem ponto: nome interno, ou número inteiro ou hexadecimal lido como IP. Último rótulo
    # numérico: 127.1, 0x7f.0.0.1, 0177.0.0.1 (formas que o sistema lê como IP).
    if len(rotulos) < 2 or ultimo.isdigit() or ultimo.startswith("0x"):
        return True
    return any(host == s or host.endswith(f".{s}") for s in _SUFIXOS_INTERNOS)


def _publico(texto: object) -> bool:
    endereco = _endereco(texto)
    return endereco is not None and endereco_publico(endereco)


def _registravel(host: str) -> str | None:
    try:
        return normalizar_recurso("dominio", host)
    except IdentidadeInvalida:
        return None


def _texto(nome: str, valor: object) -> str:
    if not isinstance(valor, str):
        raise PistaInvalida(f"{nome} deve ser um texto.")
    return valor


def _decisao(motivo: MotivoNegacao | None) -> Decisao:
    return Decisao(True) if motivo is None else Decisao(False, motivo.value)


def _conferir_entrada(acao: object, manifesto: object, pista: object) -> None:
    if not (
        isinstance(acao, Action)
        and isinstance(manifesto, Manifesto)
        and isinstance(pista, Clue)
    ):
        raise PistaInvalida("Informe uma Action, um Manifesto e uma Clue.")
    if acao.recurso != pista.recurso or acao.adaptador != manifesto.nome:
        raise PistaInvalida("A Action não é a da pista nem a do manifesto.")


class PolicyGate:
    """Avaliador de política: direitos de fonte e proteção de rede.

    `resolvedor(host)` devolve os endereços IP (texto) do nome; levantar `OSError` quer dizer
    que o nome não resolve. `guardrail_url(url)` devolve um mapa com `decisao` (`APROVADA`,
    `REVISAR` ou `BLOQUEADA`), como `raio_x.guardrails_url.avaliar_url`. `direitos` é a tabela
    por fonte; o padrão é `DIREITOS_PADRAO`.
    """

    def __init__(
        self,
        *,
        resolvedor: Resolvedor,
        guardrail_url: GuardrailUrl,
        direitos: Mapping[str, Direitos] = DIREITOS_PADRAO,
    ) -> None:
        if not callable(resolvedor) or not callable(guardrail_url):
            raise PistaInvalida("resolvedor e guardrail_url devem ser chamáveis.")
        self._resolvedor = resolvedor
        self._guardrail = guardrail_url
        self._direitos = _tabela(direitos)

    # ------------------------------------------------------------ Protocol da parte 1
    def avaliar(self, acao: Action, manifesto: Manifesto, pista: Clue) -> Decisao:
        """Aprova a Action só se origem, destino e rede deixam; senão, nega com o motivo."""
        _conferir_entrada(acao, manifesto, pista)
        motivo = self._direitos_da(manifesto, pista)
        if motivo is None:
            motivo = self._rede_do(acao.recurso)
        return _decisao(motivo)

    # ---------------------------------------------- para o conector, a cada salto
    def avaliar_redirect(self, de: str, para: str) -> Decisao:
        """O conector chama a cada redirect: `de` é a URL atual e `para`, o destino pedido."""
        return self._seguir(de, para, MotivoNegacao.REDIRECT_PARA_FORA)

    def avaliar_subrecurso(self, pagina: str, subrecurso: str) -> Decisao:
        """O conector chama para cada sub-recurso (imagem, script, quadro) de uma página."""
        return self._seguir(
            pagina, subrecurso, MotivoNegacao.SUBRECURSO_FORA_DO_DOMINIO
        )

    # -------------------------------------------------------------------- direitos
    def _direitos_da(self, manifesto: Manifesto, pista: Clue) -> MotivoNegacao | None:
        origem = pista.origem  # a semente vem com o alvo e não tem origem a conferir.
        if origem is not None:
            da_origem = self._direitos.get(origem.fonte)
            if da_origem is None:
                return MotivoNegacao.ORIGEM_DESCONHECIDA
            if not da_origem.repassar:
                return MotivoNegacao.ORIGEM_SEM_DIREITO
        do_destino = self._direitos.get(manifesto.politica)
        if do_destino is None:
            return MotivoNegacao.DESTINO_DESCONHECIDO
        if not do_destino.executar:
            return MotivoNegacao.DESTINO_SEM_DIREITO
        return None

    # ------------------------------------------------------------------------ rede
    def _rede_do(self, recurso: Node) -> MotivoNegacao | None:
        if recurso.tipo == "dominio":
            lida = self._rede(f"https://{recurso.valor}/")
        elif recurso.tipo == "url_canonica":
            lida = self._rede(recurso.valor)
        else:  # perfil e CNPJ não são endereços de rede.
            return None
        return lida if isinstance(lida, MotivoNegacao) else None

    def _rede(self, url: str) -> _Url | MotivoNegacao:
        """Esquema, host, guardrail e DNS, nessa ordem; o DNS só é consultado no fim."""
        lida = _ler_url(url)
        if isinstance(lida, MotivoNegacao):
            return lida
        if _host_privado(lida.host):
            return MotivoNegacao.HOST_PRIVADO
        motivo = self._pelo_guardrail(url) or self._pelo_dns(lida.host)
        return lida if motivo is None else motivo

    def _pelo_guardrail(self, url: str) -> MotivoNegacao | None:
        resposta = self._guardrail(url)
        decisao = resposta.get("decisao") if isinstance(resposta, Mapping) else None
        if decisao == "APROVADA":
            return None
        if decisao == "REVISAR":
            return MotivoNegacao.URL_EXIGE_REVISAO
        # BLOQUEADA, ou qualquer resposta que não é uma decisão conhecida.
        return MotivoNegacao.URL_BLOQUEADA

    def _pelo_dns(self, host: str) -> MotivoNegacao | None:
        # IP público escrito na URL (o guardrail deixou passar): não há nome a resolver.
        if _endereco(host) is not None:
            return None
        try:
            bruto: object = self._resolvedor(host)
        except OSError:
            return MotivoNegacao.DNS_NAO_RESOLVEU
        if isinstance(bruto, str | bytes) or not isinstance(bruto, Iterable):
            raise PistaInvalida("O resolvedor deve devolver uma lista de endereços.")
        enderecos = list(bruto)
        if not enderecos:
            return MotivoNegacao.DNS_NAO_RESOLVEU
        # Um endereço interno recusa o nome inteiro: não há como saber qual será usado.
        if any(not _publico(e) for e in enderecos):
            return MotivoNegacao.DNS_INTERNO
        return None

    def _seguir(self, de: str, para: str, fora: MotivoNegacao) -> Decisao:
        anterior = _ler_url(_texto("A URL de origem", de))
        if isinstance(anterior, MotivoNegacao):
            return _decisao(anterior)
        destino = self._rede(_texto("A URL de destino", para))
        if isinstance(destino, MotivoNegacao):
            return _decisao(destino)
        if anterior.esquema == "https" and destino.esquema == "http":
            return _decisao(MotivoNegacao.ESQUEMA_REBAIXADO)
        raizes = (_registravel(anterior.host), _registravel(destino.host))
        if None in raizes:
            return _decisao(MotivoNegacao.URL_INVALIDA)
        return _decisao(None if raizes[0] == raizes[1] else fora)
