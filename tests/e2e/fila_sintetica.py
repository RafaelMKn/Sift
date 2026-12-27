"""Um Lead qualificado e ordenado pelo worker, para a prévia da estratégia ter o que mostrar (#486).

Só dados sintéticos, sem rede nem IA real. Roda dentro do servidor de teste, que não herda o
pythonpath do pytest.
"""

import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

TESTES = Path(__file__).resolve().parents[1]


def semear(saida: Path):
    """Semeia o banco do servidor e devolve o Workspace e as ofertas que a prévia lê."""
    pastas = (p.parent for p in TESTES.rglob("*.py"))
    sys.path[:0] = sorted({str(p) for p in pastas if p.name != "e2e"})
    import test_qualificacao_servico as cenario
    from duravel_sintetico import WS, Relogio
    from test_analise_duravel import OFERTAS

    from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco

    # A tela usa o relógio de verdade: com o do teste, a qualificação nasceria vencida.
    cenario.relogio = lambda: Relogio(datetime.now(UTC), passo=timedelta())

    pasta = pasta_do_banco(saida)
    pasta.mkdir(parents=True, exist_ok=True)
    armazenamento = ArmazenamentoSqlite.abrir(pasta)
    try:
        cenario.Cenario(
            armazenamento,
            icp_antes=True,
            fonte=f"{datetime.now(UTC):%Y-%m}",
        )
        armazenamento.tx.execute(
            "UPDATE company SET nome = 'Aurora Sintética' WHERE workspace_id = ?", (WS,)
        )
    finally:
        armazenamento.fechar()
    # O nome muda só na leitura: a IA simulada reconhece a oferta pelo nome original.
    return WS, (replace(OFERTAS[0], nome="Consultoria Sintética"),)
