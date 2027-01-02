"""Entrada da análise de uma oferta: validação e chave de entrada. Sem IA, banco, rede nem relógio."""

import hashlib
import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from typing import get_args

from raio_x.empresas import Alvo, IdentidadeInvalida, alvo_valido
from raio_x.evidencias import (
    Claim,
    Dimensao,
    EstadoClaim,
    Evidence,
    EvidenceRef,
    EvidenciaDoClaim,
    Metodo,
    Natureza,
    SituacaoDoClaim,
    TipoEvidencia,
    Veredito,
)
from raio_x.nota_do_fit import MAX_CRITERIOS, SituacaoDoCriterio, nota_do_fit
from raio_x.oportunidades.erros import CodigoDeRecusa, OportunidadeRecusada
from raio_x.portfolio import PAR_ANTIGO

# Versão das regras de estado e de sinal. Entra na chave: mudou a regra, a oportunidade vence.
VERSAO_REGRAS = "1"

MAXIMO_DE_TEXTO = 20_000
MAXIMO_DE_CRITERIO = 2_000
# A escala anterior à nota pela soma: só o registro antigo, sem critérios, a usa.
_NOTAS_SEM_CRITERIOS = (1, 3, 7, 10)
_UTILIZAVEIS = (EstadoClaim.OBSERVADO, EstadoClaim.ESTIMADO)


@dataclass(frozen=True, slots=True)
class OfertaAnalisada:
    """Os campos de uma oferta do Portfólio que a análise usa. Só `categoria` pode ser vazia."""

    workspace_id: str
    oferta_id: str
    nome: str
    categoria: str
    descricao: str
    criterios: tuple[str, ...]
    versao_matriz: str


def identidade_da_oferta(oferta: OfertaAnalisada) -> dict[str, object]:
    """A oferta como entra nas impressões: com 2 critérios, no formato do par antigo.

    A análise gravada antes da lista de critérios continua sendo reconhecida.
    """
    dados = asdict(oferta)
    if len(oferta.criterios) == 2:
        dados.update(zip(PAR_ANTIGO, dados.pop("criterios"), strict=True))
    return dados


@dataclass(frozen=True, slots=True)
class ResultadoDoCriterio:
    """Um critério da oferta e o que se sabe dele; só o que teve resposta aponta evidência."""

    texto: str
    situacao: SituacaoDoCriterio
    evidence_id: str | None = None


@dataclass(frozen=True, slots=True)
class FitDaOferta:
    """Fit já calculado: nota de 0 a 10, ou nula, e o resultado de cada critério."""

    workspace_id: str
    alvo: Alvo
    oferta_id: str
    estado: str
    nota: int | None
    criterios: tuple[ResultadoDoCriterio, ...] = ()


@dataclass(frozen=True, slots=True)
class RegistroDoFit:
    """De onde veio o Fit da entrada: chave do cálculo, evidências e código do resultado."""

    chave_do_fit: str
    codigo: str
    evidence_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class EntradaDaAnalise:
    """Uma oferta, o Fit dela e os Claims de um só alvo de um só Workspace."""

    workspace_id: str
    alvo: Alvo
    oferta: OfertaAnalisada
    fit: FitDaOferta
    claims: tuple[SituacaoDoClaim, ...]
    registro_do_fit: RegistroDoFit | None = None


def recusar(codigo: CodigoDeRecusa) -> OportunidadeRecusada:
    return OportunidadeRecusada(codigo)


def texto(valor: object, maximo: int = MAXIMO_DE_TEXTO) -> str:
    """Texto não vazio, dentro do limite e codificável em UTF-8."""
    if not isinstance(valor, str) or not valor.strip() or len(valor) > maximo:
        raise recusar(CodigoDeRecusa.TEXTO_INVALIDO)
    try:
        valor.encode("utf-8")
    except UnicodeEncodeError:
        raise recusar(CodigoDeRecusa.TEXTO_INVALIDO) from None
    return valor


def instante(valor: object) -> str:
    """Data com fuso, em ISO 8601."""
    if not isinstance(valor, datetime) or valor.utcoffset() is None:
        raise recusar(CodigoDeRecusa.DATA_INVALIDA)
    return valor.isoformat()


def conferir_alvo(alvo: object) -> Alvo:
    if not isinstance(alvo, Alvo) or not isinstance(alvo.tipo, str):
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    try:
        alvo_valido(alvo)
    except IdentidadeInvalida:
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA) from None
    texto(alvo.id)
    return alvo


def _conferir_oferta(oferta: object) -> OfertaAnalisada:
    if not isinstance(oferta, OfertaAnalisada):
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    for nome, valor in asdict(oferta).items():
        if nome != "criterios" and (nome != "categoria" or valor != ""):
            texto(valor)
    criterios = oferta.criterios
    if not isinstance(criterios, tuple) or not 1 <= len(criterios) <= MAX_CRITERIOS:
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    for criterio in criterios:
        texto(criterio, MAXIMO_DE_CRITERIO)
    return oferta


def _conferir_criterios(criterios: object) -> tuple[ResultadoDoCriterio, ...]:
    if not isinstance(criterios, tuple) or not all(
        isinstance(c, ResultadoDoCriterio) for c in criterios
    ):
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    if len(criterios) > MAX_CRITERIOS:
        raise recusar(CodigoDeRecusa.FIT_INVALIDO)
    for criterio in criterios:
        texto(criterio.texto, MAXIMO_DE_CRITERIO)
        if criterio.situacao not in get_args(SituacaoDoCriterio):
            raise recusar(CodigoDeRecusa.FIT_INVALIDO)
        sem_resposta = criterio.situacao == "sem_informacao"
        if sem_resposta is not (criterio.evidence_id is None):
            raise recusar(CodigoDeRecusa.FIT_INVALIDO)
        if not sem_resposta:
            texto(criterio.evidence_id)
    return criterios


def _fit_coerente(
    estado: object, nota: int | None, criterios: tuple[ResultadoDoCriterio, ...]
) -> bool:
    """O que cada estado aceita de nota e de critérios."""
    situacoes = [c.situacao for c in criterios]
    if estado == "pontuado":
        if not situacoes:
            return nota in _NOTAS_SEM_CRITERIOS
        return nota is not None and nota == nota_do_fit(situacoes)
    if estado == "sem_dados":
        return nota is None and all(s == "sem_informacao" for s in situacoes)
    if estado == "proibido":
        return nota == 0 and not situacoes
    return estado == "revisao" and nota is None and not situacoes


def _conferir_fit(fit: object) -> FitDaOferta:
    if not isinstance(fit, FitDaOferta):
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    # `7.0` e `True` são iguais a notas da escala, mas não são notas.
    if fit.nota is not None and type(fit.nota) is not int:
        raise recusar(CodigoDeRecusa.FIT_INVALIDO)
    if not _fit_coerente(fit.estado, fit.nota, _conferir_criterios(fit.criterios)):
        raise recusar(CodigoDeRecusa.FIT_INVALIDO)
    texto(fit.workspace_id)
    texto(fit.oferta_id)
    conferir_alvo(fit.alvo)
    return fit


def _conferir_claim(situacao: object) -> SituacaoDoClaim:
    """Tipos conferidos por classe: um texto igual a um membro do enum não passa."""
    if not (
        isinstance(situacao, SituacaoDoClaim)
        and isinstance(situacao.claim, Claim)
        and isinstance(situacao.claim.natureza, Natureza)
        and isinstance(situacao.claim.dimensao, Dimensao)
        and isinstance(situacao.estado, EstadoClaim)
        and isinstance(situacao.evidencias, tuple)
    ):
        raise recusar(CodigoDeRecusa.CLAIM_INVALIDO)
    claim = situacao.claim
    for valor in (
        claim.workspace_id,
        claim.claim_id,
        claim.campo,
        claim.valor,
        claim.criado_em,
        situacao.valor_vigente,
    ):
        texto(valor)
    conferir_alvo(claim.alvo)
    return situacao


def _conferir_vinculo(claim: Claim, vinculo: object) -> EvidenciaDoClaim:
    if not (
        isinstance(vinculo, EvidenciaDoClaim)
        and isinstance(vinculo.ref, EvidenceRef)
        and isinstance(vinculo.evidencia, Evidence)
        and isinstance(vinculo.ref.relevancia, Veredito)
        and isinstance(vinculo.ref.metodo, Metodo)
        and isinstance(vinculo.evidencia.tipo, TipoEvidencia)
    ):
        raise recusar(CodigoDeRecusa.CLAIM_INVALIDO)
    ref, evidencia = vinculo.ref, vinculo.evidencia
    for valor in (
        ref.workspace_id,
        ref.evidence_id,
        evidencia.workspace_id,
        evidencia.trecho_sha256,
        evidencia.coletada_em,
    ):
        texto(valor)
    if ref.claim_id != claim.claim_id or ref.evidence_id != evidencia.evidence_id:
        raise recusar(CodigoDeRecusa.CLAIM_INVALIDO)
    return vinculo


def sustentacao(situacao: SituacaoDoClaim) -> tuple[str, ...]:
    """Ids das evidências que sustentam o Claim, sem repetição e em ordem."""
    return tuple(
        sorted(
            {
                e.ref.evidence_id
                for e in situacao.evidencias
                if e.ref.relevancia is Veredito.SUSTENTA
            }
        )
    )


def _canonica(situacao: object, workspaces: set[str]) -> SituacaoDoClaim:
    conferida = _conferir_claim(situacao)
    workspaces.add(conferida.claim.workspace_id)
    for bruto in conferida.evidencias:
        vinculo = _conferir_vinculo(conferida.claim, bruto)
        workspaces.update((vinculo.ref.workspace_id, vinculo.evidencia.workspace_id))
    if conferida.estado in _UTILIZAVEIS and not sustentacao(conferida):
        raise recusar(CodigoDeRecusa.CLAIM_SEM_EVIDENCIA)
    unicas = {repr(e): e for e in conferida.evidencias}
    ordenadas = sorted(unicas.items(), key=lambda p: (p[1].ref.evidence_id, p[0]))
    return replace(conferida, evidencias=tuple(e for _, e in ordenadas))


def conferir_claims(
    situacoes: object, workspace_id: str, alvo: Alvo
) -> tuple[SituacaoDoClaim, ...]:
    """Um Claim por `claim_id`, em ordem, todos do Workspace e do alvo informados."""
    if not isinstance(situacoes, Iterable):
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    unicas: dict[str, SituacaoDoClaim] = {}
    workspaces = {workspace_id}
    alvos = {alvo}
    divergente = False
    for bruta in situacoes:
        situacao = _canonica(bruta, workspaces)
        alvos.add(situacao.claim.alvo)
        claim_id = situacao.claim.claim_id
        divergente |= unicas.setdefault(claim_id, situacao) != situacao
    # A mistura é decidida depois de ler tudo, para o erro não depender da ordem.
    if len(workspaces) > 1:
        raise recusar(CodigoDeRecusa.WORKSPACE_DIVERGENTE)
    if len(alvos) > 1:
        raise recusar(CodigoDeRecusa.ALVO_DIVERGENTE)
    if divergente:
        raise recusar(CodigoDeRecusa.CLAIM_DIVERGENTE)
    return tuple(unicas[claim_id] for claim_id in sorted(unicas))


def conferir_entrada(entrada: object) -> EntradaDaAnalise:
    """Valida tudo antes de decidir e devolve a entrada com os Claims em ordem estável."""
    if not isinstance(entrada, EntradaDaAnalise):
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    ws = texto(entrada.workspace_id)
    alvo = conferir_alvo(entrada.alvo)
    oferta = _conferir_oferta(entrada.oferta)
    fit = _conferir_fit(entrada.fit)
    if {oferta.workspace_id, fit.workspace_id} != {ws}:
        raise recusar(CodigoDeRecusa.WORKSPACE_DIVERGENTE)
    if fit.alvo != alvo:
        raise recusar(CodigoDeRecusa.ALVO_DIVERGENTE)
    if fit.oferta_id != oferta.oferta_id:
        raise recusar(CodigoDeRecusa.OFERTA_DIVERGENTE)
    return replace(entrada, claims=conferir_claims(entrada.claims, ws, alvo))


def _sha256(conteudo: object) -> str:
    canonico = json.dumps(
        conteudo, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonico.encode("utf-8")).hexdigest()


def marca_do_claim(situacao: SituacaoDoClaim) -> str:
    """Impressão do campo e do valor vigente, para o briefing não usar um Claim alterado."""
    return _sha256([situacao.claim.campo, situacao.valor_vigente])


def _dados_do_claim(situacao: SituacaoDoClaim) -> dict[str, object]:
    claim = situacao.claim
    return {
        "claim_id": claim.claim_id,
        "campo": claim.campo,
        "valor": claim.valor,
        "valor_vigente": situacao.valor_vigente,
        "dimensao": claim.dimensao.value,
        "natureza": claim.natureza.value,
        "estado": situacao.estado.value,
        "evidencias": sorted(
            [
                e.ref.evidence_id,
                e.ref.relevancia.value,
                e.ref.metodo.value,
                e.evidencia.tipo.value,
                e.evidencia.trecho_sha256,
                e.evidencia.coletada_em,
                bool(e.evidencia.restrita),
            ]
            for e in situacao.evidencias
        ),
    }


def _identidade_do_fit(entrada: EntradaDaAnalise) -> list[object]:
    """A avaliação pura pode vir sem histórico. O serviço sempre informa a origem.

    Os critérios só entram quando há algum, para a chave de quem não tem não mudar.
    """
    criterios = entrada.fit.criterios
    dados: list[object] = [entrada.fit.estado, entrada.fit.nota]
    registro = entrada.registro_do_fit
    if registro is not None:
        if not isinstance(registro, RegistroDoFit) or not isinstance(
            registro.evidence_ids, tuple
        ):
            raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
        ids = sorted({texto(v) for v in registro.evidence_ids})
        # A evidência de cada critério é uma das do próprio Fit.
        if any(c.evidence_id not in (None, *ids) for c in criterios):
            raise recusar(CodigoDeRecusa.FIT_INVALIDO)
        dados += [texto(registro.chave_do_fit), texto(registro.codigo), ids]
    if criterios:
        dados.append([[c.texto, c.situacao, c.evidence_id] for c in criterios])
    return dados


def chave_conferida(entrada: EntradaDaAnalise) -> str:
    """Chave de uma entrada que já passou por `conferir_entrada`."""
    return _sha256(
        {
            "versao_regras": VERSAO_REGRAS,
            "workspace_id": entrada.workspace_id,
            "alvo": [entrada.alvo.tipo, entrada.alvo.id],
            "oferta": identidade_da_oferta(entrada.oferta),
            "fit": _identidade_do_fit(entrada),
            "claims": [_dados_do_claim(s) for s in entrada.claims],
        }
    )


def chave_de_entrada(entrada: EntradaDaAnalise) -> str:
    """SHA-256 da oferta, do Fit, dos Claims e da versão das regras; a ordem não conta."""
    return chave_conferida(conferir_entrada(entrada))
