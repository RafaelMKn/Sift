"""Registro das propostas como Claim, Evidence e vínculo, para um Snapshot já gravado (#283).

O valor proposto é canônico (CNPJ com 14 dígitos, telefone em E.164, `instagram/nome`) e quase
nunca aparece assim no trecho. Por isso cada proposta vira também uma FieldObservation, e a
Evidence aponta para ela: a relevância sai pelo método `campo`. A FieldObservation fica sem alvo
(ADR 0010, regra 3); o alvo recebido é só o do Claim.

Os ids são derivados do conteúdo, então repetir o mesmo Snapshot não cria registro novo, e uma
execução interrompida se completa na seguinte.
"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from raio_x.claims_site.proposta import Proposta, de_tipo_desconhecido, propor
from raio_x.empresas import Alvo, ResourceIdentity, ServicoEmpresas, validar_workspace
from raio_x.erros import ReferenciaInexistente
from raio_x.evidencias import (
    ConteudoDivergente,
    EvidenciaInvalida,
    ServicoEvidencias,
    TipoEvidencia,
)
from raio_x.evidencias.relevancia import normalizar
from raio_x.evidencias.servico import MIN_TRECHO
from raio_x.observacoes import ServicoObservacoes, Snapshot, SourceOccurrence
from raio_x.site.extracao import DadosDoSite
from raio_x.verificacao_evidencia import _textos_pagina, trecho_na_pagina

VERSAO_EXTRACAO = "site-1"


class MotivoDoDescarte(StrEnum):
    TRECHO_NAO_LITERAL = "trecho_nao_literal"
    FONTE_RESTRITA = "fonte_restrita"
    TIPO_DESCONHECIDO = "tipo_desconhecido"


@dataclass(frozen=True, slots=True)
class Descarte:
    """Proposta que não foi registrada. Só o campo e o código: nunca o valor."""

    campo: str
    motivo: MotivoDoDescarte


@dataclass(frozen=True, slots=True)
class Registrada:
    """`criada` é verdadeiro quando o Claim, a Evidence ou o vínculo foi criado agora."""

    campo: str
    claim_id: str
    evidence_id: str
    criada: bool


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


def _texto_do_snapshot(
    observacoes: ServicoObservacoes, ws: str, snapshot: Snapshot
) -> tuple[str, str]:
    conteudo = observacoes.ler_conteudo(ws, snapshot.snapshot_id)
    if conteudo is None:
        raise ReferenciaInexistente(
            "O Snapshot não existe neste Workspace; nada foi gravado."
        )
    if hashlib.sha256(conteudo).hexdigest() != snapshot.sha256:
        raise ConteudoDivergente(
            "O conteúdo do Snapshot não confere com o SHA-256 registrado; nada foi gravado."
        )
    return _textos_pagina(conteudo.decode("utf-8", errors="replace"))


def _literal(trecho: str, textos: tuple[str, str]) -> bool:
    """A mesma regra do serviço, conferida antes para nada ficar gravado sem trecho."""
    return len(normalizar(trecho)) >= MIN_TRECHO and trecho_na_pagina(trecho, textos)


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
    origem: _Origem,
    evidencias: ServicoEvidencias,
    observacoes: ServicoObservacoes,
) -> Registrada:
    ws, alvo, snapshot = origem.workspace_id, proposta.alvo, origem.snapshot
    chave = (alvo.tipo, alvo.id, proposta.campo, proposta.valor)
    oid = _id("observacao", snapshot.snapshot_id, proposta.campo, proposta.valor)
    # Primeiro a observação: ela confere a coerência da origem antes de qualquer outro registro.
    observacoes.registrar_observacao(
        ws,
        snapshot=snapshot,
        ocorrencia=origem.ocorrencia,
        recurso=origem.recurso,
        campo=proposta.campo,
        valor=proposta.valor,
        versao_extracao=VERSAO_EXTRACAO,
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
        claim_id=_id("claim", *chave),
    )
    evidencia = evidencias.registrar_evidencia(
        ws,
        snapshot_id=snapshot.snapshot_id,
        trecho=proposta.trecho,
        url_origem=proposta.url,
        tipo=TipoEvidencia.OBSERVADO,
        observation_id=oid,
        evidence_id=_id("evidencia", oid, proposta.url, proposta.trecho),
    )
    cid, eid = claim.entidade.claim_id, evidencia.entidade.evidence_id
    vinculo = evidencias.vincular(ws, cid, eid)
    criada = claim.criada or evidencia.criada or vinculo.criada
    return Registrada(proposta.campo, cid, eid, criada)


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
    fora_da_lista = tuple(
        Descarte(campo, MotivoDoDescarte.TIPO_DESCONHECIDO)
        for campo in de_tipo_desconhecido(dados)
    )
    textos = _texto_do_snapshot(observacoes, ws, snapshot)
    if _restrita(fonte_restrita, ocorrencia.politica_fonte):
        return ResultadoDoRegistro(
            descartadas=(
                *(
                    Descarte(p.campo, MotivoDoDescarte.FONTE_RESTRITA)
                    for p in propostas
                ),
                *fora_da_lista,
            )
        )
    origem = _Origem(ws, snapshot, ocorrencia, recurso)
    registradas: list[Registrada] = []
    descartadas = list(fora_da_lista)
    for proposta in propostas:
        if _literal(proposta.trecho, textos):
            registradas.append(_gravar(proposta, origem, evidencias, observacoes))
        else:
            descartadas.append(
                Descarte(proposta.campo, MotivoDoDescarte.TRECHO_NAO_LITERAL)
            )
    return ResultadoDoRegistro(tuple(registradas), tuple(descartadas))
