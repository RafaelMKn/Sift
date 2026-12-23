"""Dados sintéticos para os testes da qualificação."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from raio_x.empresas import Alvo
from raio_x.qualificacao import (
    CriterioAvaliado,
    Dado,
    DadoDeFit,
    DadoDeIcp,
    EntradaDaQualificacao,
    Gate,
    Icp,
    QualificationPolicy,
    Referencia,
    TipoDeReferencia,
    qualificar,
)

WS = "ws-sintetico"
OFERTA = "oferta-a"
EM = datetime(2026, 1, 10, tzinfo=UTC)
VENCE = EM + timedelta(days=30)
ALVO = Alvo("company", "empresa-1")
ICP = Icp(WS, "icp-1", 1, ("obrigatorio-1", "obrigatorio-2"), ("impede",), ("extra",))
POLITICA = QualificationPolicy(WS, "politica-1", 1, 7)


def ref(nome: str, marca: str = "m1") -> Referencia:
    return Referencia(TipoDeReferencia.CLAIM, f"claim-{nome}", marca)


def criterio(nome: str, atendido: bool | None) -> CriterioAvaliado:
    return CriterioAvaliado(nome, atendido, (ref(nome),) if atendido else ())


CRITERIOS = (
    criterio("obrigatorio-1", True),
    criterio("obrigatorio-2", True),
    criterio("impede", False),
)


def entrada(**trocas: object) -> EntradaDaQualificacao:
    """Entrada em que os oito gates passam, com as trocas pedidas."""
    dados: dict[str, object] = {
        g.value: Dado(OFERTA, True, (ref(g.value),)) for g in Gate
    }
    dados["icp"] = DadoDeIcp(OFERTA, CRITERIOS)
    dados["fit"] = DadoDeFit(OFERTA, 7, (ref("fit"),))
    dados["bloqueios"] = Dado(OFERTA, True)
    dados |= trocas
    return EntradaDaQualificacao(workspace_id=WS, alvo=ALVO, oferta_id=OFERTA, **dados)


def avaliar(
    alvo_da_entrada: EntradaDaQualificacao | None = None,
    icp: Icp = ICP,
    politica: QualificationPolicy = POLITICA,
):
    return qualificar(
        alvo_da_entrada or entrada(),
        icp,
        politica,
        qualification_id="q-1",
        em=EM,
        valida_ate=VENCE,
    )


def ruim(gate: Gate, situacao: str) -> object:
    """O dado do gate trocado para falhar, ficar desconhecido ou bloqueado."""
    bom = getattr(entrada(), gate.value)
    if situacao == "bloqueado":
        return replace(bom, bloqueado=True)
    falhou = situacao == "falhou"
    if gate is Gate.FIT:
        return replace(bom, nota=3 if falhou else None)
    if gate is Gate.ICP:
        primeiro = criterio("obrigatorio-1", False if falhou else None)
        return replace(bom, criterios=(primeiro, *CRITERIOS[1:]))
    return replace(bom, atendido=False if falhou else None)
