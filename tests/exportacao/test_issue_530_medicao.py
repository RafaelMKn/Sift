"""Medição de `GET /api/fila` com 100 bloqueios ativos (#530). Só roda quando pedida.

`SIFT_MEDIR_LOJAS=100 uv run pytest -n0 -s tests/exportacao/test_issue_530_medicao.py`

`SIFT_MEDIR_EMPRESAS` diz quantas empresas com site lido a base tem (100 sem ela). As lojas e os
textos são sintéticos: cada loja, já verificada, tem 4 dimensões, 8 trechos e 4 notas de fit. Mede o
pedido inteiro e, à parte, a leitura dos bloqueios com a ligação entre site e empresa. Vale o menor
tempo de CPU de três rodadas. O teto de 2 s vale até 100 lojas; acima disso, o número só é
registrado. As 10 primeiras lojas são de empresa bloqueada, e a medição confere que só nelas o
contato escrito na pendência saiu.
"""

import os
import random
import time

import pytest
from exportacao_suporte import WS_A, Banco
from test_bloqueio_dominio_do_site import empresa, ler_site
from test_issue_530_fila_e_loja import bloquear, cliente, gravar

from raio_x.cli import _bloqueados_das_lojas
from raio_x.db.sqlite import pasta_do_banco
from raio_x.web.empresas_contatos import TEXTO_BLOQUEADO

LOJAS = int(os.environ.get("SIFT_MEDIR_LOJAS", "0"))
EMPRESAS = int(os.environ.get("SIFT_MEDIR_EMPRESAS", "100"))
pytestmark = [
    pytest.mark.integracao,
    pytest.mark.serie,
    pytest.mark.skipif(not LOJAS, reason="medição sob pedido (SIFT_MEDIR_LOJAS)"),
]

_CONTATO_LIVRE = "Vendas: (11) 5555-0101."
_PALAVRAS = (  # noqa: SIM905
    "atendimento loja cliente site entrega produto política troca devolução prazo frete "
    "catálogo equipe suporte comercial canal pedido compra pagamento garantia segurança "
    "privacidade serviço empresa marca qualidade oferta vitrine promoção"
).split()


def _texto(sorte: random.Random, chars: int) -> str:
    """Frases sorteadas, com um preço e um ano de vez em quando."""
    partes: list[str] = []
    while sum(map(len, partes)) < chars:
        palavras = [sorte.choice(_PALAVRAS) for _ in range(sorte.randrange(8, 16))]
        if sorte.random() < 0.15:
            palavras.append(f"R$ {sorte.randrange(10, 999)},90")
        if sorte.random() < 0.1:
            palavras.append(str(sorte.randrange(2001, 2026)))
        partes.append(" ".join(palavras).capitalize() + ".")
    return " ".join(partes)[:chars]


def _registro(sorte: random.Random, i: int) -> dict:
    url = f"https://loja{i}example.com.br/"
    dimensoes = ("comercial", "cs", "suporte", "risco")
    return {
        "id": str(i),
        "url_bruta": url,
        "contatos": None,
        "coleta": {
            "status_coleta": "ok",
            "url_limpa": url,
            "evidencia": {"fonte": url},
        },
        "verificacao": {
            "identidade": {"e_loja_do_lead": True},
            "dimensoes": {
                d: {
                    "aprovada": True,
                    "motivo": _texto(sorte, 80),
                    "evidencias": [
                        {"trecho": _texto(sorte, 160), "tipo": "observado"}
                        for _ in range(2)
                    ],
                }
                for d in dimensoes
            },
        },
        "liberacao": {"liberadas": list(dimensoes)},
        "pendencias": [
            {"dimensao": "risco", "motivo": f"{_CONTATO_LIVRE} {_texto(sorte, 80)}"}
        ],
        "analise": {
            "potencial": {"nota": 6, "justificativa": _texto(sorte, 250)},
            "segmento_porte": {
                "segmento": "varejo",
                "porte": "pequeno",
                "justificativa": _texto(sorte, 200),
                "trecho": _texto(sorte, 150),
            },
        },
        "fit": [
            {
                "produto": f"Oferta {letra}",
                "estado": "avaliado",
                "nota": 7,
                "criterio_alcancado": _texto(sorte, 60),
                "por_que": _texto(sorte, 180),
                "por_que_nao": _texto(sorte, 150),
                "o_que_falta": _texto(sorte, 100),
                "evidencias": [{"trecho": _texto(sorte, 120), "fonte": url}],
            }
            for letra in "ABCD"
        ],
    }


def _preparar(saida):
    """As lojas, a base com um site lido por empresa e 100 bloqueios ativos de vários tipos."""
    sorte = random.Random(530)  # noqa: S311 — dados sintéticos com semente fixa.
    gravar(saida, [_registro(sorte, i) for i in range(LOJAS)])
    banco = Banco(saida / "banco")
    for i in range(EMPRESAS):
        ler_site(banco, empresa(banco, f"emp-{i}"), f"loja{i}example.com.br")
    banco.arm.fechar()
    for i in range(40):
        bloquear(saida, "telefone", f"(11) 4{i:03d}-{1000 + i}")
    for i in range(30):
        bloquear(saida, "email", f"bloqueado{i}@example.com")
    for i in range(20):
        bloquear(saida, "dominio", f"blq{i}example.com.br")
    for i in range(10):
        bloquear(saida, "company", f"emp-{i}")


def _medir(nome, operacao):
    relogios, cpus = [], []
    for _ in range(3):
        relogio, cpu = time.perf_counter(), time.process_time()
        resultado = operacao()
        relogios.append(time.perf_counter() - relogio)
        cpus.append(time.process_time() - cpu)
    print(
        f"MEDIDA {nome} ({LOJAS} lojas, {EMPRESAS} empresas): CPU {min(cpus):.2f}s,"
        f" relógio {' '.join(f'{t:.2f}s' for t in relogios)},"
        f" carga {os.getloadavg()[0]:.2f}"
    )
    return resultado, min(cpus)


def test_issue_530_tempo_da_fila_com_100_bloqueios(tmp_path):
    saida = tmp_path / "saida"
    _preparar(saida)
    ler = _bloqueados_das_lojas(pasta_do_banco(saida.resolve()), WS_A)
    assert _medir("leitura dos bloqueios", ler)[0] is not None
    with cliente(saida) as c:
        c.get("/api/fila")  # aquece as importações
        resposta, cpu = _medir("GET /api/fila", lambda: c.get("/api/fila"))
    assert resposta.status_code == 200
    lojas = resposta.json()["lojas"]
    assert len(lojas) == LOJAS
    # O tempo vale para lojas já verificadas, o estado com mais texto a conferir.
    completas = [
        x
        for x in lojas
        if len(x["fit"]) == 4
        and sum(len(d["evidencias"]) for d in x["dimensoes"].values()) == 8
    ]
    assert len(completas) == LOJAS
    ocultas = {
        int(x["id"]) for x in lojas if x["pendencias"][0]["motivo"] == TEXTO_BLOQUEADO
    }
    assert ocultas == set(range(min(10, LOJAS, EMPRESAS)))
    if LOJAS <= 100:
        assert cpu <= 2.0
