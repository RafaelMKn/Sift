"""A prospecção analisa ofertas de 1, 2 e 10 critérios pela ponte até a #587 (#585).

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

UM, DOIS = "Critério sintético 1", "Critério sintético 2"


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
    assert [(o.oferta_id, o.criterio_3, o.criterio_7) for o in ofertas] == [
        (ids[0], UM, UM),
        (ids[1], UM, DOIS),
        (ids[2], UM, DOIS),
    ]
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
                        "estado": "pontuado",
                        "nota": 7,
                        "evidencias": [{"trecho": TRECHO}] * 2,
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
    assert [(e["criterio_3"], e["criterio_7"]) for e in enviados] == [
        (UM, UM),
        (UM, DOIS),
        (UM, DOIS),
    ]
    fits = [item.conteudo.entrada.fit for item in itens[-3:]]
    assert [(f.oferta_id, f.nota) for f in fits] == [(oid, 7) for oid in ids]
