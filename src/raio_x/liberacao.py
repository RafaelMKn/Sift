"""liberacao.py — Liberação por dimensão: decide o que segue para a IA e o que vai para HIL.

Recebe a avaliação por dimensão (hoje produzida pela verificação de evidência, ADR 0001)
e aplica as regras do spec (.scratch/coleta-de-urls/spec.md):
  - só dimensões aprovadas seguem para a IA; nenhuma aprovada -> não chama a IA;
  - dimensões pendentes vão para HIL com dimensão e motivo, e a linha recebe a tag
    "não foi possível validar", sem encerrar o caso;
  - id, url_bruta e as quatro dimensões são preservados;
  - revisão humana e conteúdo coletado não liberam nada por si só: a decisão lê apenas
    `dimensoes[d].aprovada`.
"""

from typing import Any

DIMENSOES = ("comercial", "cs", "suporte", "risco")
TAG_PENDENTE = "não foi possível validar"


def decidir_liberacao(entrada: dict[str, Any]) -> dict[str, Any]:
    dimensoes = entrada.get("dimensoes") or {}
    liberadas, pendencias = [], []
    for d in DIMENSOES:
        av = dimensoes.get(d) or {}
        if av.get("aprovada") is True:
            liberadas.append(d)
        else:
            pendencias.append(
                {"dimensao": d, "motivo": av.get("motivo") or "dimensão sem avaliação"}
            )

    hil = bool(pendencias)
    return {
        "id": entrada.get("id"),
        "url_bruta": entrada.get("url_bruta"),
        "dimensoes": {
            d: dimensoes.get(d)
            or {"aprovada": False, "motivo": "dimensão sem avaliação"}
            for d in DIMENSOES
        },
        "liberadas": liberadas,
        "chamar_ia": bool(liberadas),
        "pendencias": pendencias,
        "hil": hil,
        "tag": TAG_PENDENTE if hil else None,
        "encerrada": False,
    }
