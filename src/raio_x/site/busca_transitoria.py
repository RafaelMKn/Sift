"""Busca transitória (#230). Só o leitor de site pode fornecer a URL de confirmação.

Os adaptadores são injetados, sem transporte padrão. A consulta devolve apenas URLs
em memória. O leitor recebe só o domínio registrável e devolve uma página elegível
completa ou None. Cabe a ele respeitar os controles do conector a cada requisição.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from itertools import islice
from urllib.parse import urlsplit

from raio_x.discovery import Candidato
from raio_x.discovery import Origem as OrigemCandidato
from raio_x.empresas import IdentidadeInvalida, normalizar_cnpj
from raio_x.pistas import (
    DIREITOS_PADRAO,
    Action,
    Clue,
    Direitos,
    Edge,
    EvidenciaRef,
    Manifesto,
    Node,
    Origem,
    PolicyGate,
    Relacao,
)
from raio_x.pistas.politica import GuardrailUrl, Resolvedor
from raio_x.pistas.tipos import RELACOES_QUE_AMPLIAM
from raio_x.site.conector import (
    LIMITE_DE_CANDIDATOS,
    Indicio,
    Situacao,
    decidir_dominio_oficial,
)
from raio_x.site.extracao import LIMITE_URL, Campo, DadosDoSite
from raio_x.site.manifesto import FONTE_SITES, MANIFESTO

_BUSCA = Manifesto(
    nome="busca_transitoria",
    accepts=("cnpj",),
    emits=("url_canonica",),
    capabilities=("buscar",),
    custo=1,
    limite=1,
    politica="Busca web",
)
# A URL completa passa pelo Gate antes de reduzi-la ao domínio que o leitor aceita.
_URL = replace(MANIFESTO, accepts=("url_canonica",))


@dataclass(frozen=True, slots=True)
class Desconhecido:
    motivo: str


@dataclass(frozen=True, slots=True)
class Confirmacao:
    dominio: str
    url: str
    origem: str = FONTE_SITES


@dataclass(frozen=True, slots=True)
class ConfirmacaoComPerfis:
    """Declarações da inicial confirmada, sem afirmar titularidade dos perfis."""

    confirmacao: Confirmacao
    perfis_declarados: tuple[Campo, ...]


def _recusa(gate: PolicyGate, manifesto: Manifesto, pista: Clue) -> Desconhecido | None:
    acao = Action(
        manifesto.capabilities[0], pista.recurso, pista.escopo, manifesto.nome
    )
    decisao = gate.avaliar(acao, manifesto, pista)
    return None if decisao.aprovada else Desconhecido(decisao.motivo)


def _pista(no: Node, alvo: Node) -> Clue:
    # Só para a avaliação local de direitos. Nunca entregar a pista ao roteador.
    origem = Origem(_BUSCA.nome, _BUSCA.politica, alvo)
    aresta = Edge(Relacao.LINKS_TO, alvo, no, origem, EvidenciaRef("transitoria"))
    return Clue(no, "confirmacao", aresta)


def _url(valor: str) -> Node:
    if (
        not isinstance(valor, str)
        or len(valor) > LIMITE_URL
        or any(ord(c) <= 32 or ord(c) == 127 for c in valor)
    ):
        raise IdentidadeInvalida("URL inválida.")
    return Node("url_canonica", valor)


def _dominios(
    gate: PolicyGate, alvo: Node, urls: Iterable[str]
) -> list[Node] | Desconhecido:
    candidatos = list(islice(urls, LIMITE_DE_CANDIDATOS + 1))
    if len(candidatos) > LIMITE_DE_CANDIDATOS:
        return Desconhecido("limite_de_candidatos")
    unicos: dict[Node, None] = {}
    for valor in candidatos:
        url = _url(valor)
        if recusa := _recusa(gate, _URL, _pista(url, alvo)):
            return recusa
        dominio = Node("dominio", urlsplit(url.valor).hostname or "")
        unicos[dominio] = None
    return list(unicos)


def _decidir(
    paginas: dict[str, list[DadosDoSite]], cnpj: str
) -> tuple[Confirmacao, DadosDoSite] | Desconhecido:
    resultado = decidir_dominio_oficial(paginas, cnpj=cnpj)
    dominio = resultado.dominio
    if resultado.situacao != Situacao.OFICIAL or dominio is None:
        return Desconhecido(resultado.motivo)
    if Indicio.CNPJ_NA_PAGINA not in resultado.indicios[dominio]:
        return Desconhecido("sem_cnpj_confirmado")
    pagina = paginas[dominio][0]
    # O resolvedor aceita a presença do alvo entre outros CNPJs. Aqui a
    # publicação deve identificar uma única empresa, na própria página.
    campos = [
        *pagina.cnpjs,
        *(c for c in pagina.json_ld if c.rotulo.endswith(".taxID")),
    ]
    for campo in campos:
        if campo.origem.url != pagina.url or normalizar_cnpj(campo.valor) != cnpj:
            return Desconhecido("cnpj_ambiguo")
    return Confirmacao(dominio, pagina.url), pagina


def _ler(
    gate: PolicyGate,
    alvo: Node,
    dominios: list[Node],
    ler_site: Callable[[str], DadosDoSite | None],
) -> tuple[Confirmacao, DadosDoSite] | Desconhecido:
    paginas: dict[str, list[DadosDoSite]] = {}
    for dominio in dominios:
        if recusa := _recusa(gate, MANIFESTO, _pista(dominio, alvo)):
            return recusa
        pagina = ler_site(dominio.valor)
        if pagina is None:
            return Desconhecido("site_indisponivel")
        if (
            not isinstance(pagina, DadosDoSite)
            or pagina.identidade_completa is not True
        ):
            return Desconhecido("identidade_incompleta")
        final = _url(pagina.url)
        decisao = gate.avaliar_redirect(f"https://{dominio.valor}/", final.valor)
        if not decisao.aprovada:
            return Desconhecido(decisao.motivo)
        paginas[dominio.valor] = [pagina]
    return _decidir(paginas, alvo.valor)


def _buscar(
    alvo: Clue,
    *,
    consultar: Callable[[str], Iterable[str]],
    ler_site: Callable[[str], DadosDoSite | None],
    resolvedor: Resolvedor,
    guardrail_url: GuardrailUrl,
    direitos: Mapping[str, Direitos],
) -> tuple[Confirmacao, DadosDoSite] | Desconhecido:
    try:
        if alvo.recurso.tipo != "cnpj" or (
            alvo.aresta and alvo.aresta.para != alvo.recurso
        ):
            return Desconhecido("alvo_invalido")
        cnpj = normalizar_cnpj(alvo.recurso.valor)
        tabela = dict(direitos)
        gate = PolicyGate(
            resolvedor=resolvedor, guardrail_url=guardrail_url, direitos=tabela
        )
        if recusa := _recusa(gate, _BUSCA, alvo):
            return recusa
        # O Gate só avalia repasse ao receber a próxima pista. Antecipar
        # a recusa para nem iniciar uma busca cujo resultado não pode sair.
        if not tabela[_BUSCA.politica].repassar:
            return Desconhecido("origem_sem_direito")
        dominios = _dominios(gate, alvo.recurso, consultar(cnpj))
        if isinstance(dominios, Desconhecido):
            return dominios
        return _ler(gate, alvo.recurso, dominios, ler_site)
    except IdentidadeInvalida:
        return Desconhecido("identidade_invalida")
    except Exception:  # noqa: BLE001 — falha do adaptador invalida a prova e pode expor a busca.
        return Desconhecido("falha_na_verificacao")


def buscar_dominio(
    alvo: Clue,
    *,
    consultar: Callable[[str], Iterable[str]],
    ler_site: Callable[[str], DadosDoSite | None],
    resolvedor: Resolvedor,
    guardrail_url: GuardrailUrl,
    direitos: Mapping[str, Direitos] = DIREITOS_PADRAO,
) -> Confirmacao | Desconhecido:
    """Recebe o CNPJ como pista, preservando a origem quando não for semente.

    Uma tentativa por operação. Qualquer falha invalida o conjunto, sem propagar
    mensagens dos adaptadores, que podem conter a resposta da busca.
    """
    resultado = _buscar(
        alvo,
        consultar=consultar,
        ler_site=ler_site,
        resolvedor=resolvedor,
        guardrail_url=guardrail_url,
        direitos=direitos,
    )
    return resultado if isinstance(resultado, Desconhecido) else resultado[0]


def buscar_dominio_com_perfis(
    alvo: Clue,
    *,
    consultar: Callable[[str], Iterable[str]],
    ler_site: Callable[[str], DadosDoSite | None],
    resolvedor: Resolvedor,
    guardrail_url: GuardrailUrl,
    direitos: Mapping[str, Direitos] = DIREITOS_PADRAO,
) -> ConfirmacaoComPerfis | Desconhecido:
    """Seleciona os perfis da mesma leitura, depois de decidir o domínio pelo CNPJ."""
    resultado = _buscar(
        alvo,
        consultar=consultar,
        ler_site=ler_site,
        resolvedor=resolvedor,
        guardrail_url=guardrail_url,
        direitos=direitos,
    )
    if isinstance(resultado, Desconhecido):
        return resultado
    confirmacao, pagina = resultado
    perfis = tuple(
        campo
        for campo in pagina.perfis_declarados
        if campo.origem.url == confirmacao.url
    )
    return ConfirmacaoComPerfis(confirmacao, perfis)


@dataclass(frozen=True, slots=True, repr=False)
class ConsultaCandidato:
    """Dados mínimos para o simulador, sem a linha do catálogo nem a pista."""

    nome: str
    cnpj: str
    municipio_nome: str


def _pista_rfb(alvo: Clue) -> bool:
    aresta = alvo.aresta
    return (
        aresta is not None
        and aresta.origem.fonte == "Dados abertos RFB/CNPJ"
        and aresta.relacao in RELACOES_QUE_AMPLIAM
        and aresta.escopo == alvo.escopo
        and aresta.para == alvo.recurso
        and alvo.recurso.tipo == "cnpj"
    )


def buscar_dominio_do_candidato(
    candidato: Candidato,
    alvo: Clue,
    *,
    consultar: Callable[[ConsultaCandidato], Iterable[str]],
    ler_site: Callable[[str], DadosDoSite | None],
    resolvedor: Resolvedor,
    guardrail_url: GuardrailUrl,
    direitos: Mapping[str, Direitos] = DIREITOS_PADRAO,
) -> ConfirmacaoComPerfis | Desconhecido:
    """Usa uma linha RFB e sua pista original em uma consulta simulada em memória."""
    if not isinstance(alvo, Clue) or not _pista_rfb(alvo):
        return Desconhecido("pista_rfb_invalida")
    if not isinstance(candidato, Candidato) or (
        candidato.fonte != "rfb"
        or candidato.origens != (OrigemCandidato("rfb", candidato.chave),)
        or candidato.chave != candidato.cnpj
        or candidato.cnpj != alvo.recurso.valor
    ):
        return Desconhecido("candidato_invalido")
    nome, municipio = candidato.nome, candidato.municipio_nome
    if not nome or not municipio:
        return Desconhecido("candidato_incompleto")

    # A consulta só é montada quando a busca autoriza o repasse da pista.
    return buscar_dominio_com_perfis(
        alvo,
        consultar=lambda cnpj: consultar(ConsultaCandidato(nome, cnpj, municipio)),
        ler_site=ler_site,
        resolvedor=resolvedor,
        guardrail_url=guardrail_url,
        direitos=direitos,
    )
