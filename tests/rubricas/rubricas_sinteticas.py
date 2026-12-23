"""Situações sintéticas de Claim para os testes das rubricas."""

from typing import Any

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

WS = "ws-sintetico"
ALVO = Alvo("company", "empresa-sintetica")
QUANDO = "2026-01-02T00:00:00+00:00"


def vinculo(
    claim_id: str,
    evidence_id: str,
    ws: str = WS,
    relevancia: Veredito = Veredito.SUSTENTA,
) -> EvidenciaDoClaim:
    ref = EvidenceRef(
        ws, claim_id, evidence_id, relevancia, Metodo.CAMPO, None, None, QUANDO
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
    campo: str,
    estado: EstadoClaim = EstadoClaim.OBSERVADO,
    natureza: Natureza = Natureza.FATO,
    *,
    claim_id: str | None = None,
    ws: str = WS,
    alvo: Alvo = ALVO,
    evidencias: tuple[str, ...] | None = None,
) -> SituacaoDoClaim:
    cid = claim_id or f"claim-{campo}"
    claim = Claim(
        ws, cid, alvo, campo, "valor sintético", Dimensao.COMERCIAL, natureza, QUANDO
    )
    ids = (f"ev-{cid}",) if evidencias is None else evidencias
    return SituacaoDoClaim(
        claim, estado, claim.valor, tuple(vinculo(cid, e, ws) for e in ids)
    )


def eixo(resultado: Any, nome: str) -> Any:
    return next(e for g in resultado.grupos for e in g.eixos if e.nome == nome)


def grupo(resultado: Any, nome: str) -> Any:
    return next(g for g in resultado.grupos if g.nome == nome)


# Um conjunto de Claims por perfil de empresa, todos inventados.
FIXTURES = {
    "clinica": ("telefone", "responsavel_tecnico", "agendamento_online"),
    "ecommerce": (
        "telefone",
        "politica_de_trocas",
        "politica_de_devolucao",
        "plataforma_de_loja",
    ),
    "saas": ("email", "documentacao_do_produto", "planos_publicados"),
    "b2b_servicos": ("email", "cliente_citado", "formulario_de_contato"),
}
