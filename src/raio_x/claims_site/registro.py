"""Registro das propostas como Claim, Evidence e vínculo, para um Snapshot já gravado (#283).

O valor proposto é canônico (CNPJ com 14 dígitos, telefone em E.164, `instagram/nome`) e quase
nunca aparece assim no trecho. Por isso cada proposta vira também uma FieldObservation, e a
Evidence aponta para ela: a relevância sai pelo método `campo`. A FieldObservation fica sem alvo
(ADR 0010, regra 3); o alvo recebido é só o do Claim.

Os ids são derivados do conteúdo, então repetir o mesmo Snapshot não cria registro novo, e uma
execução interrompida se completa na seguinte. Com telefone ou e-mail, o id novo é calculado com a
chave do alvo (#477), e um alvo com o contato apagado não aceita registro.
"""

import hashlib
import html
import json
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import unquote

from raio_x.claims_site.proposta import (
    Descarte,
    MotivoDoDescarte,
    Proposta,
    descartes,
    propor,
)
from raio_x.empresas import Alvo, ResourceIdentity, ServicoEmpresas, validar_workspace
from raio_x.erros import ContatoApagado, ReferenciaInexistente
from raio_x.evidencias import (
    ConteudoDivergente,
    EvidenciaInvalida,
    ServicoEvidencias,
    TipoEvidencia,
)
from raio_x.evidencias.relevancia import normalizar
from raio_x.evidencias.servico import (
    FONTES_SITE,
    MIN_TRECHO,
    VERSAO_SITE,
    recortes_do_site,
)
from raio_x.observacoes import ServicoObservacoes, Snapshot, SourceOccurrence
from raio_x.site.extracao import DadosDoSite


VERSAO_EXTRACAO = VERSAO_SITE

# Na dúvida, é contato (#477): e-mail, também por extenso, link de conversa ou oito dígitos ou
# mais ligados como num telefone. Chavear um id a mais não custa; a menos, custa.
_CONTATO = re.compile(
    r"@|arroba|wa\.me|whatsapp|mailto:|tel:"
    r"|[0-9](?:[\s.()+_/*\u00b7\u2022\u2013\u2014\u2212-]{0,3}[0-9]){7,}",
    re.IGNORECASE,
)
_CNPJ_ESCRITO = re.compile(
    r"(?<![0-9])[0-9]{2}\.?[0-9]{3}\.?[0-9]{3}/?[0-9]{4}-?[0-9]{2}(?![0-9])"
)


def tem_contato(campo: str, textos: Iterable[str]) -> bool:
    """O campo é telefone ou e-mail, ou algum dos textos parece trazer um (#477)."""
    if campo in ("telefone", "email"):
        return True
    for texto in textos:
        lido = unicodedata.normalize("NFKC", html.unescape(unquote(texto)))
        if _CONTATO.search(_CNPJ_ESCRITO.sub("|", lido)):
            return True
    return False


def ler_origem(versao_extracao: str) -> str | None:
    """Versões antigas ou desconhecidas não provam procedência."""
    for via in ("organizacao", "texto", "link"):
        if versao_extracao == f"{VERSAO_EXTRACAO}/{via}":
            return via
    return None


@dataclass(frozen=True, slots=True)
class Registrada:
    """`criada` é verdadeiro quando o Claim, a Evidence ou o vínculo foi criado agora."""

    campo: str
    claim_id: str
    evidence_id: str
    criada: bool
    origem: str


@dataclass(frozen=True, slots=True)
class ResultadoDoRegistro:
    registradas: tuple[Registrada, ...] = ()
    descartadas: tuple[Descarte, ...] = ()


@dataclass(frozen=True, slots=True)
class _Origem:
    workspace_id: str
    snapshot: Snapshot
    ocorrencia: SourceOccurrence
    recurso: ResourceIdentity


def _id(*partes: str) -> str:
    return "site-" + hashlib.sha256(json.dumps(partes).encode()).hexdigest()


def _id_do_registro(
    evidencias: ServicoEvidencias,
    origem: _Origem,
    alvo: Alvo,
    campo: str,
    textos: tuple[str, ...],
    partes: tuple[str, ...],
    gravado: Callable[[str], bool],
) -> str:
    """Com telefone ou e-mail, o id é calculado com a chave do alvo (#477).

    O registro sem chave que já existe com o mesmo conteúdo continua valendo, para a repetição
    não criar outro.
    """
    sem_chave = _id(*partes)
    if not tem_contato(campo, textos) or gravado(sem_chave):
        return sem_chave
    ws = origem.workspace_id
    return "site-" + evidencias.resumo_com_chave(ws, alvo, partes)


def _texto_do_snapshot(
    observacoes: ServicoObservacoes, ws: str, snapshot: Snapshot
) -> str:
    conteudo = observacoes.ler_conteudo(ws, snapshot.snapshot_id)
    if conteudo is None:
        raise ReferenciaInexistente(
            "O Snapshot não existe neste Workspace; nada foi gravado."
        )
    if hashlib.sha256(conteudo).hexdigest() != snapshot.sha256:
        raise ConteudoDivergente(
            "O conteúdo do Snapshot não confere com o SHA-256 registrado; nada foi gravado."
        )
    return conteudo.decode("utf-8", errors="replace")


def _origem_gravada(
    ws: str,
    observacoes: ServicoObservacoes,
    snapshot: Snapshot,
    ocorrencia: SourceOccurrence,
    recurso: ResourceIdentity,
    url: str,
) -> _Origem:
    gravado = observacoes.obter_snapshot(ws, snapshot.snapshot_id)
    fonte = observacoes.obter_ocorrencia(ws, ocorrencia.occurrence_id)
    if (
        not gravado
        or not fonte
        or (
            gravado.occurrence_id != fonte.occurrence_id
            or fonte.fonte not in FONTES_SITE
            or fonte.referencia_de_origem != url
            or (fonte.recurso_tipo, fonte.recurso_valor)
            != (recurso.tipo, recurso.valor_canonico)
        )
    ):
        raise ReferenciaInexistente(
            "A origem informada não corresponde à página gravada."
        )
    if gravado.sha256 != snapshot.sha256:
        raise ConteudoDivergente("O SHA-256 informado diverge do Snapshot gravado.")
    return _Origem(ws, gravado, fonte, recurso)


def _restrita(fonte_restrita: Callable[[str], bool], politica: str) -> bool:
    restrita = fonte_restrita(politica)
    if not isinstance(restrita, bool):
        raise EvidenciaInvalida(
            "A política de fonte restrita precisa responder verdadeiro ou falso."
        )
    return restrita


def _conferir_alvo(empresas: ServicoEmpresas, ws: str, alvo: Alvo) -> None:
    obter = (
        empresas.obter_company
        if alvo.tipo == "company"
        else empresas.obter_estabelecimento
    )
    if obter(ws, alvo.id) is None:
        raise ReferenciaInexistente(
            "O alvo não existe neste Workspace; nada foi gravado."
        )


def _gravar(
    proposta: Proposta,
    recorte: str,
    origem: _Origem,
    evidencias: ServicoEvidencias,
    observacoes: ServicoObservacoes,
) -> Registrada:
    ws, alvo, snapshot = origem.workspace_id, proposta.alvo, origem.snapshot
    valor, sha = proposta.valor.strip(), hashlib.sha256(recorte.encode()).hexdigest()

    def observado(oid: str) -> bool:
        gravada = observacoes.obter_observacao(ws, oid)
        return gravada is not None and gravada.valor == valor

    def afirmado(cid: str) -> bool:
        gravado = evidencias.obter_claim(ws, cid)
        return gravado is not None and gravado.valor == valor

    def citado(eid: str) -> bool:
        gravada = evidencias.obter_evidencia(ws, eid)
        return gravada is not None and gravada.trecho_sha256 == sha

    versao = f"{VERSAO_EXTRACAO}/{proposta.origem}"
    oid = _id_do_registro(
        evidencias,
        origem,
        alvo,
        proposta.campo,
        (proposta.valor,),
        ("observacao", snapshot.snapshot_id, proposta.campo, proposta.valor, versao),
        observado,
    )
    # Primeiro a observação: ela confere a coerência da origem antes de qualquer outro registro.
    observacoes.registrar_observacao(
        ws,
        snapshot=snapshot,
        ocorrencia=origem.ocorrencia,
        recurso=origem.recurso,
        campo=proposta.campo,
        valor=proposta.valor,
        versao_extracao=versao,
        lido_em=datetime.fromisoformat(snapshot.capturado_em),
        alvo=None,
        observation_id=oid,
    )
    claim = evidencias.registrar_claim(
        ws,
        alvo=alvo,
        campo=proposta.campo,
        valor=proposta.valor,
        dimensao=proposta.dimensao,
        natureza=proposta.natureza,
        claim_id=_id_do_registro(
            evidencias,
            origem,
            alvo,
            proposta.campo,
            (proposta.valor,),
            (
                "claim",
                alvo.tipo,
                alvo.id,
                proposta.campo,
                proposta.valor,
                proposta.dimensao.value,
            ),
            afirmado,
        ),
    )
    evidencia = evidencias.registrar_evidencia(
        ws,
        snapshot_id=snapshot.snapshot_id,
        trecho=recorte,
        url_origem=proposta.url,
        tipo=TipoEvidencia.OBSERVADO,
        observation_id=oid,
        evidence_id=_id_do_registro(
            evidencias,
            origem,
            alvo,
            proposta.campo,
            (proposta.valor, recorte, proposta.url),
            ("evidencia", oid, proposta.url, recorte),
            citado,
        ),
    )
    cid, eid = claim.entidade.claim_id, evidencia.entidade.evidence_id
    vinculo = evidencias.vincular(ws, cid, eid)
    criada = claim.criada or evidencia.criada or vinculo.criada
    return Registrada(proposta.campo, cid, eid, criada, proposta.origem)


def registrar(
    workspace_id: str,
    dados: DadosDoSite,
    alvo: Alvo,
    *,
    snapshot: Snapshot,
    ocorrencia: SourceOccurrence,
    recurso: ResourceIdentity,
    evidencias: ServicoEvidencias,
    observacoes: ServicoObservacoes,
    empresas: ServicoEmpresas,
    fonte_restrita: Callable[[str], bool],
) -> ResultadoDoRegistro:
    """Registra o que tem trecho literal no Snapshot; o resto sai em `descartadas`.

    `fonte_restrita` é a mesma política dada ao `ServicoEvidencias`. Numa fonte restrita nada
    é registrado, porque o valor do Claim e o da FieldObservation guardariam conteúdo dela.
    """
    ws = validar_workspace(workspace_id)
    propostas = propor(dados, alvo)
    if not (
        isinstance(snapshot, Snapshot)
        and isinstance(ocorrencia, SourceOccurrence)
        and isinstance(recurso, ResourceIdentity)
    ):
        raise EvidenciaInvalida("Snapshot, ocorrência e recurso são obrigatórios.")
    if {snapshot.workspace_id, ocorrencia.workspace_id, recurso.workspace_id} != {ws}:
        raise ReferenciaInexistente(
            "A origem informada não pertence a este Workspace; nada foi gravado."
        )
    _conferir_alvo(empresas, ws, alvo)
    if evidencias.contato_apagado(ws, alvo):
        raise ContatoApagado(
            "O contato deste alvo foi apagado a pedido; nada foi gravado."
        )
    recusados = descartes(dados)
    origem = _origem_gravada(ws, observacoes, snapshot, ocorrencia, recurso, dados.url)
    if any(p.url != dados.url for p in propostas):
        raise ReferenciaInexistente(
            "A origem do campo não corresponde à página gravada."
        )
    if _restrita(fonte_restrita, origem.ocorrencia.politica_fonte):
        return ResultadoDoRegistro(
            descartadas=(
                *(
                    Descarte(p.campo, MotivoDoDescarte.FONTE_RESTRITA)
                    for p in propostas
                ),
                *recusados,
            )
        )
    recortes = recortes_do_site(
        dados.url, _texto_do_snapshot(observacoes, ws, origem.snapshot)
    )
    registradas: list[Registrada] = []
    descartadas = list(recusados)
    for proposta in propostas:
        chave = (
            proposta.campo,
            proposta.valor,
            f"{VERSAO_EXTRACAO}/{proposta.origem}",
            proposta.trecho,
        )
        recorte = recortes.get(chave)
        if recorte is None:
            descartadas.append(
                Descarte(proposta.campo, MotivoDoDescarte.TRECHO_NAO_LITERAL)
            )
        elif len(normalizar(recorte)) < MIN_TRECHO:
            descartadas.append(Descarte(proposta.campo, MotivoDoDescarte.VALOR_CURTO))
        else:
            registradas.append(
                _gravar(proposta, recorte, origem, evidencias, observacoes)
            )
    return ResultadoDoRegistro(tuple(registradas), tuple(descartadas))
