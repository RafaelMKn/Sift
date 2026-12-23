"""Entradas sintéticas para os testes de oportunidades."""

from dataclasses import replace
from datetime import UTC, datetime

from raio_x.empresas import Alvo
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
from raio_x.oportunidades import (
    EntradaDaAnalise,
    FitDaOferta,
    OfertaAnalisada,
    Proposicao,
    montar_oportunidade,
)

WS = "ws-sintetico"
ALVO = Alvo("company", "empresa-sintetica")
QUANDO = "2026-01-02T00:00:00+00:00"
AGORA = datetime(2026, 1, 3, tzinfo=UTC)
OFERTA = OfertaAnalisada(
    WS,
    "oferta-sintetica",
    "Oferta Sintética",
    "",
    "Descrição inventada.",
    "Critério três inventado.",
    "Critério sete inventado.",
    "v1",
)
PROPOSICAO = Proposicao(hipotese="Atendimento manual.", pergunta="Como atendem hoje?")


def vinculo(claim_id: str, evidence_id: str, ws: str = WS) -> EvidenciaDoClaim:
    ref = EvidenceRef(
        ws, claim_id, evidence_id, Veredito.SUSTENTA, Metodo.CAMPO, None, None, QUANDO
    )
    evidencia = Evidence(
        ws,
        evidence_id,
        "snapshot-sintetico",
        None,
        "https://empresa.example/",
        QUANDO,
        TipoEvidencia.OBSERVADO,
        "trecho sintético",
        "0" * 64,
        False,
        QUANDO,
    )
    return EvidenciaDoClaim(ref, evidencia)


def situacao(
    claim_id: str = "claim-a",
    estado: EstadoClaim = EstadoClaim.OBSERVADO,
    natureza: Natureza = Natureza.FATO,
    *,
    campo: str | None = None,
    valor: str = "valor sintético",
    ws: str = WS,
    alvo: Alvo = ALVO,
) -> SituacaoDoClaim:
    claim = Claim(
        ws,
        claim_id,
        alvo,
        campo or f"campo-{claim_id}",
        valor,
        Dimensao.COMERCIAL,
        natureza,
        QUANDO,
    )
    evidencias = (vinculo(claim_id, f"ev-{claim_id}", ws),)
    if estado is EstadoClaim.DESCONHECIDO:
        evidencias = ()
    return SituacaoDoClaim(claim, estado, valor, evidencias)


def fit(nota: int | None = 7, estado: str | None = None) -> FitDaOferta:
    if estado is None:
        estado = {None: "sem_dados", 0: "proibido"}.get(nota, "pontuado")
    return FitDaOferta(WS, ALVO, OFERTA.oferta_id, estado, nota)


def entrada(*claims: SituacaoDoClaim, nota: int | None = 7) -> EntradaDaAnalise:
    return EntradaDaAnalise(WS, ALVO, OFERTA, fit(nota), claims)


def com_valor(s: SituacaoDoClaim, valor: str) -> SituacaoDoClaim:
    return replace(s, valor_vigente=valor)


def oportunidade(dados: EntradaDaAnalise, proposicao: Proposicao | None = PROPOSICAO):
    return montar_oportunidade(
        dados, proposicao, oportunidade_id="op-sintetica", em=AGORA
    )
