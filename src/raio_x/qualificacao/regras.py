"""Regras puras dos oito gates e de `stale`. Sem IA, banco, rede nem relógio."""

from collections.abc import Iterable
from dataclasses import replace
from datetime import datetime

from raio_x.qualificacao.erros import CodigoDeRecusa
from raio_x.qualificacao.tipos import (
    CodigoDoGate,
    CriterioAvaliado,
    Dado,
    DadoDeFit,
    DadoDeIcp,
    EntradaDaQualificacao,
    Gate,
    GateResult,
    Icp,
    MotivoDeStale,
    Qualification,
    QualificationPolicy,
    Referencia,
    Resultado,
    exigir,
    instante,
    juntar_referencias,
)

# A primeira condição que vale decide; nenhuma valendo, o gate passa.
_Casos = tuple[tuple[bool, Resultado, CodigoDoGate], ...]

_SEM_DADO = (Resultado.DESCONHECIDO, CodigoDoGate.SEM_DADO)


def _decidir(
    gate: Gate, referencias: tuple[Referencia, ...], casos: _Casos
) -> GateResult:
    for vale, resultado, codigo in casos:
        if vale:
            return GateResult(gate, resultado, codigo, referencias)
    return GateResult(gate, Resultado.PASSOU, CodigoDoGate.ATENDIDO, referencias)


def _bloqueio(bloqueado: bool) -> tuple[bool, Resultado, CodigoDoGate]:
    return bloqueado, Resultado.BLOQUEADO, CodigoDoGate.BLOQUEADO


def _sem_referencia(falta: bool) -> tuple[bool, Resultado, CodigoDoGate]:
    return falta, Resultado.DESCONHECIDO, CodigoDoGate.SEM_REFERENCIA


def _avaliar_dado(gate: Gate, dado: Dado | None) -> GateResult:
    if dado is None:
        return GateResult(gate, *_SEM_DADO)
    referencias = juntar_referencias(dado.referencias)
    return _decidir(
        gate,
        referencias,
        (
            _bloqueio(dado.bloqueado),
            (dado.atendido is None, *_SEM_DADO),
            (not dado.atendido, Resultado.FALHOU, CodigoDoGate.NAO_ATENDIDO),
            # Não achar bloqueio não tem Claim nem Evidence para citar.
            _sem_referencia(not referencias and gate is not Gate.BLOQUEIOS),
        ),
    )


def _avaliar_fit(dado: DadoDeFit | None, limiar: int) -> GateResult:
    if dado is None:
        return GateResult(Gate.FIT, *_SEM_DADO)
    referencias = juntar_referencias(dado.referencias)
    return _decidir(
        Gate.FIT,
        referencias,
        (
            _bloqueio(dado.bloqueado),
            (dado.nota is None, Resultado.DESCONHECIDO, CodigoDoGate.FIT_NULO),
            (
                dado.nota is not None and dado.nota < limiar,
                Resultado.FALHOU,
                CodigoDoGate.FIT_ABAIXO_DO_LIMIAR,
            ),
            _sem_referencia(not referencias),
        ),
    )


def _por_criterio(dado: DadoDeIcp, icp: Icp) -> dict[str, CriterioAvaliado]:
    """Uma avaliação por critério do ICP; repetida igual conta uma vez."""
    do_icp = {*icp.obrigatorios, *icp.impeditivos, *icp.opcionais}
    unicas: dict[str, CriterioAvaliado] = {}
    divergente = False
    for bruta in dado.criterios:
        avaliacao = replace(bruta, referencias=juntar_referencias(bruta.referencias))
        divergente |= unicas.setdefault(avaliacao.criterio_id, avaliacao) != avaliacao
    exigir(set(unicas) <= do_icp, CodigoDeRecusa.CRITERIO_FORA_DO_ICP)
    exigir(not divergente, CodigoDeRecusa.CRITERIO_DIVERGENTE)
    return unicas


def _avaliar_icp(dado: DadoDeIcp | None, icp: Icp) -> GateResult:
    if dado is None:
        return GateResult(Gate.ICP, *_SEM_DADO)
    avaliados = _por_criterio(dado, icp)
    contam = [c for c in (*icp.obrigatorios, *icp.impeditivos) if c in avaliados]
    referencias = juntar_referencias(
        r for c in contam for r in avaliados[c].referencias
    )
    atendido = {c: avaliados[c].atendido for c in contam}
    obrigatorios = [atendido.get(c) for c in icp.obrigatorios]
    impeditivos = [atendido.get(c) for c in icp.impeditivos]
    return _decidir(
        Gate.ICP,
        referencias,
        (
            _bloqueio(dado.bloqueado),
            (True in impeditivos, Resultado.FALHOU, CodigoDoGate.CRITERIO_IMPEDITIVO),
            (
                False in obrigatorios,
                Resultado.FALHOU,
                CodigoDoGate.CRITERIO_NAO_ATENDIDO,
            ),
            (
                None in obrigatorios or None in impeditivos,
                Resultado.DESCONHECIDO,
                CodigoDoGate.CRITERIO_SEM_AVALIACAO,
            ),
            _sem_referencia(
                any(not avaliados[c].referencias for c in contam if atendido[c])
            ),
        ),
    )


def _mesmo_workspace(
    workspace_id: str, icp: Icp, politica: QualificationPolicy
) -> None:
    exigir(isinstance(icp, Icp), CodigoDeRecusa.ICP_INVALIDO)
    exigir(isinstance(politica, QualificationPolicy), CodigoDeRecusa.POLITICA_INVALIDA)
    exigir(
        {icp.workspace_id, politica.workspace_id} == {workspace_id},
        CodigoDeRecusa.WORKSPACE_DIVERGENTE,
    )


def qualificar(
    entrada: EntradaDaQualificacao,
    icp: Icp,
    politica: QualificationPolicy,
    *,
    qualification_id: str,
    em: datetime,
    valida_ate: datetime | None = None,
) -> Qualification:
    """Avalia os oito gates. Não há parâmetro que escolha o resultado ou o estado."""
    exigir(isinstance(entrada, EntradaDaQualificacao))
    _mesmo_workspace(entrada.workspace_id, icp, politica)
    especiais = {
        Gate.ICP: _avaliar_icp(entrada.icp, icp),
        Gate.FIT: _avaliar_fit(entrada.fit, politica.limiar_de_fit),
    }
    gates = tuple(
        especiais.get(gate) or _avaliar_dado(gate, getattr(entrada, gate.value))
        for gate in Gate
    )
    qualificacao = Qualification(
        workspace_id=entrada.workspace_id,
        qualification_id=qualification_id,
        alvo=entrada.alvo,
        oferta_id=entrada.oferta_id,
        icp=icp,
        politica=politica,
        gates=gates,
        criada_em=instante(em),
        valida_ate=valida_ate,
    )
    # A mesma referência com duas marcas, em gates diferentes, também é recusada.
    juntar_referencias(r for g in gates for r in g.referencias)
    return qualificacao


def conferir_validade(
    qualificacao: Qualification,
    *,
    icp: Icp,
    politica: QualificationPolicy,
    referencias: Iterable[Referencia],
    em: datetime,
) -> Qualification:
    """Compara com o ICP, a política e as referências atuais e com a validade.

    Sem mudança, devolve a mesma qualificação. Com mudança, devolve uma cópia `stale`, com os
    resultados antigos. Uma qualificação `stale` não volta a ser o que era.
    """
    exigir(isinstance(qualificacao, Qualification))
    _mesmo_workspace(qualificacao.workspace_id, icp, politica)
    agora = instante(em)
    exigir(agora >= qualificacao.criada_em, CodigoDeRecusa.DATA_INVALIDA)
    atuais = tuple(referencias)
    exigir(all(isinstance(r, Referencia) for r in atuais))
    conhecidas = set(juntar_referencias(atuais))
    vence = qualificacao.valida_ate
    mudancas = (
        (icp != qualificacao.icp, MotivoDeStale.ICP_MUDOU),
        (politica != qualificacao.politica, MotivoDeStale.POLITICA_MUDOU),
        (
            not conhecidas.issuperset(qualificacao.referencias),
            MotivoDeStale.REFERENCIA_MUDOU,
        ),
        (vence is not None and agora > vence, MotivoDeStale.VENCIDA),
    )
    motivos = {*qualificacao.motivos_de_stale, *(m for mudou, m in mudancas if mudou)}
    ordenados = tuple(m for m in MotivoDeStale if m in motivos)
    if ordenados == qualificacao.motivos_de_stale:
        return qualificacao
    return replace(qualificacao, motivos_de_stale=ordenados)
