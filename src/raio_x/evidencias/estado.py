"""Estado de um Claim, derivado das evidências que o sustentam (#200).

Funções puras, comuns ao prazo único e à política por campo e fonte.

Evidências substituídas ficam no histórico. Se eram os únicos apoios, o Claim fica
`desatualizado`. Nos demais casos, só os vínculos não substituídos entram na decisão:

1. `desconhecido`: nenhuma evidência sustenta o Claim. Uma evidência que diverge do valor do
   Claim (`nao_sustenta` pelo método `campo`) não sustenta: ela fica consultável, mas sozinha
   deixa o Claim `desconhecido` (L-107).
2. `conflitante`: duas ou mais evidências **distintas** (`evidence_id` diferentes), que
   sustentam ou que divergem pelo método `campo`, mostram valores distintos para o mesmo alvo
   e campo, e o Claim tem ao menos uma evidência que sustenta. O valor registrado no próprio
   Claim não conta: a afirmação não é evidência (L-104). Uma só evidência, mesmo com valor
   diferente do Claim, não é conflito, e a mesma Evidence ligada a Claims irmãos com valores
   diferentes também não: cada vínculo não é uma evidência nova. Todas ficam preservadas e
   consultáveis. Os campos de `CAMPOS_MULTIVALORADOS` aceitam vários valores e nunca ficam
   `conflitante` (#264).
3. `restrito`: toda evidência que sustenta é de fonte restrita (sem trecho guardado).
4. `desatualizado`: todas as evidências que sustentam passaram dos respectivos prazos.
5. `observado`: há evidência do tipo `observado` que sustenta.
6. `estimado`: só há evidência do tipo `estimado`.

A natureza (fato, relato de terceiro ou hipótese) e as revisões humanas não mudam o estado.
"""

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta

from raio_x.evidencias.relevancia import normalizar
from raio_x.evidencias.tipos import (
    EstadoClaim,
    Evidence,
    EvidenciaDoClaim,
    TipoEvidencia,
    Veredito,
)


# Campos em que valores distintos coexistem (#264). Conjunto fechado, com os nomes usados pelas
# rubricas; campo fora dele, inclusive desconhecido, é de valor único. Mudou a lista, suba a versão.
VERSAO_CAMPOS_MULTIVALORADOS = "2"
CAMPOS_MULTIVALORADOS = frozenset(
    {
        "canal_de_atendimento",
        "cliente_citado",
        "email",
        "meio_de_pagamento",
        "perfil_social",
        "planos_publicados",
        "telefone",
    }
)


def aceita_varios_valores(campo: str) -> bool:
    """O nome do campo, normalizado como na relevância, está no conjunto de vários valores."""
    return normalizar(campo) in CAMPOS_MULTIVALORADOS


def sustentam(evidencias: Iterable[EvidenciaDoClaim]) -> tuple[EvidenciaDoClaim, ...]:
    """As evidências cuja relevância para o Claim é `sustenta`."""
    return tuple(e for e in evidencias if e.ref.relevancia is Veredito.SUSTENTA)


def evidencias_substituidas(
    observadas: Iterable[Evidence], *, agora: datetime
) -> set[str]:
    """Recebe evidências com observação de um mesmo alvo e Workspace, de todos os campos."""
    coletas: dict[str, tuple[str, datetime]] = {}
    ultimas: dict[str, datetime] = {}
    for e in observadas:
        try:
            instante = datetime.fromisoformat(e.coletada_em)
            if instante.tzinfo is None or instante > agora:
                continue
        except (TypeError, ValueError):
            # Na dúvida não substitui. A política ainda valida cada apoio do Claim.
            continue
        url = e.url_origem
        coletas[e.evidence_id] = (url, instante)
        ultimas[url] = max(ultimas.get(url, instante), instante)
    return {eid for eid, (url, em) in coletas.items() if em < ultimas[url]}


def em_conflito(pares: Iterable[tuple[str, str]]) -> bool:
    """Há duas evidências diferentes que mostram valores distintos (normalizados).

    Cada par é `(evidence_id, valor)`. O serviço passa os hashes dos valores normalizados
    (`EvidenceRef.valor_sha256`), para que uma fonte restrita entre na conta sem guardar o valor.
    A mesma Evidence com dois valores (ligada a Claims irmãos) não é conflito: só contam
    pares com `evidence_id` diferentes (L-104).
    """
    unicos = {(evidencia, normalizar(valor)) for evidencia, valor in pares}
    return any(
        id_a != id_b and valor_a != valor_b
        for id_a, valor_a in unicos
        for id_b, valor_b in unicos
    )


def derivar_estado(
    sustentam_o_claim: Sequence[EvidenciaDoClaim],
    *,
    conflito: bool,
    agora: datetime,
    prazo: timedelta,
    houve_apoio: bool = False,
) -> EstadoClaim:
    previo = estado_antes_do_frescor(
        sustentam_o_claim, conflito=conflito, houve_apoio=houve_apoio
    )
    if previo is not None:
        return previo
    recente = max(
        datetime.fromisoformat(e.evidencia.coletada_em) for e in sustentam_o_claim
    )
    return estado_com_frescor(sustentam_o_claim, vencido=agora - recente > prazo)


def estado_antes_do_frescor(
    sustentam_o_claim: Sequence[EvidenciaDoClaim],
    *,
    conflito: bool,
    houve_apoio: bool = False,
) -> EstadoClaim | None:
    if not sustentam_o_claim:
        return EstadoClaim.DESATUALIZADO if houve_apoio else EstadoClaim.DESCONHECIDO
    if conflito:
        return EstadoClaim.CONFLITANTE
    if all(e.evidencia.restrita for e in sustentam_o_claim):
        return EstadoClaim.RESTRITO
    return None


def estado_com_frescor(
    sustentam_o_claim: Sequence[EvidenciaDoClaim], *, vencido: bool
) -> EstadoClaim:
    if vencido:
        return EstadoClaim.DESATUALIZADO
    if any(e.evidencia.tipo is TipoEvidencia.OBSERVADO for e in sustentam_o_claim):
        return EstadoClaim.OBSERVADO
    return EstadoClaim.ESTIMADO
