"""A prospecção analisa ofertas de 1, 2 e 10 critérios critério por critério (#585, #587).

Portas em memória e IA simulada.
"""

import json
from dataclasses import replace

import pytest
from analise_sintetica import TRECHO, WS, criar, pagina

from raio_x import cli
from raio_x.execucao.analise_passos import IA
from raio_x.portfolio import Portfolio

pytestmark = pytest.mark.contrato


def _ofertas_de_1_2_e_10(saida):
    portfolio = Portfolio(saida)
    for oferta in portfolio.listar():
        portfolio.arquivar(oferta["id"])
    return [
        portfolio.criar(
            f"Oferta com {quantos}",
            "Descrição sintética",
            criterios=[f"Critério sintético {n}" for n in range(1, quantos + 1)],
        )["id"]
        for quantos in (1, 2, 10)
    ]


def test_prospeccao_analisa_ofertas_de_1_2_e_10_criterios(tmp_path):
    ids = _ofertas_de_1_2_e_10(tmp_path)
    ofertas = tuple(cli._ofertas_do_portfolio(tmp_path, WS)())
    esperados = [
        tuple(f"Critério sintético {n}" for n in range(1, quantos + 1))
        for quantos in (1, 2, 10)
    ]
    assert [(o.oferta_id, o.criterios) for o in ofertas] == list(
        zip(ids, esperados, strict=True)
    )
    enviados = []

    def fit(sistema, usuario):
        corpo = usuario.split("Contexto (gerado pelo sistema):\n", 1)[1]
        produtos = json.JSONDecoder().raw_decode(corpo)[0]["produtos"]
        enviados.extend(produtos)
        return json.dumps(
            {
                "tipo_negocio": "saas",
                "potencial": {"nota": 30, "justificativa": "Equipe sintética"},
                "segmento_porte": {
                    "segmento": "Teste",
                    "porte": "micro",
                    "justificativa": "Exemplo",
                    "trecho": TRECHO,
                },
                "fit": [
                    {
                        "produto": produto["nome"],
                        "elegibilidade": "avaliado",
                        "criterios": [
                            {
                                "numero": c["numero"],
                                "situacao": "atende",
                                "trecho": TRECHO,
                                "motivo": "Motivo sintético",
                            }
                            for c in produto["criterios"]
                        ],
                    }
                    for produto in produtos
                ],
            }
        )

    base = criar(pagina())
    base.arm.dados = replace(base.arm.dados, ofertas=ofertas)
    p = replace(base, ia=IA("anthropic", "simulado", fit, base.ia.executar))
    acoes = [
        p.preparar_analise,
        p.registrar_cadastro,
        *(lambda sid=sid: p.registrar_claims(sid) for sid in p.arm.dados.snapshot_ids),
        p.avaliar_cobertura,
        p.avaliar_fit,
        *(lambda oid=oid: p.montar_oportunidade(oid) for oid in ids),
    ]

    itens = [acao() for acao in acoes]

    assert [i.resultado.estado for i in itens] == ["concluido"] * len(itens)
    assert [tuple(c["texto"] for c in e["criterios"]) for e in enviados] == esperados
    fits = [item.conteudo.entrada.fit for item in itens[-3:]]
    assert [(f.oferta_id, f.nota) for f in fits] == [(oid, 10) for oid in ids]
    assert [tuple(c.texto for c in f.criterios) for f in fits] == esperados
