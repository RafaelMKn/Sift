"""Medição da leitura com mil alvos sintéticos (#471). Só roda quando pedida.

`SIFT_MEDIR_ALVOS=1000 uv run pytest -n0 -s tests/investigacao/test_issue_471_medicao.py`
"""

import os
import time

import pytest
from duravel_sintetico import WS
from test_acionaveis_api import cliente_com_varios, lidos, ofertas_do_cenario  # noqa: F401
from test_investigacao_servico import P
from test_issue_471_leitura_em_lote import muitos

from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.execucao.investigacao import ServicoInvestigacao

ALVOS = int(os.environ.get("SIFT_MEDIR_ALVOS", "0"))
pytestmark = [
    pytest.mark.integracao,
    pytest.mark.skipif(not ALVOS, reason="medição sob pedido (SIFT_MEDIR_ALVOS)"),
]


def medir(nome, operacao):
    relogio, cpu = time.perf_counter(), time.process_time()
    resultado = operacao()
    print(
        f"MEDIDA {nome}: {time.perf_counter() - relogio:.2f}s,"
        f" CPU {time.process_time() - cpu:.2f}s, carga {os.getloadavg()[0]:.2f}"
    )
    return resultado


def test_issue_471_medicao_da_meta_da_listagem_e_dos_acionaveis(
    tmp_path,
    monkeypatch,
    ofertas_do_cenario,  # noqa: F811
):
    saida = tmp_path / "saida"
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        c = muitos(arm, monkeypatch, ofertas_do_cenario, ALVOS)
        servico = ServicoInvestigacao(arm, WS, analise=c.analisador(), agora=c.agora)
        for _ in range(3):
            medir("meta", lambda: c.servico.acionaveis(P))
            medir("listagem", lambda: servico.listar(P, depois=None, limite=1000))
        # A lista aceita até 500 Leads por pedido.
        cliente = cliente_com_varios(saida, c, alvos=c.alvos[:500])
        medir("acionaveis_api", lambda: lidos(cliente, limite=1))
