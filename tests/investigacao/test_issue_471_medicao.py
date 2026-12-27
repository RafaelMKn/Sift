"""Medição da leitura com mil alvos sintéticos (#471). Só roda quando pedida.

`SIFT_MEDIR_ALVOS=1000 uv run pytest -n0 -s tests/investigacao/test_issue_471_medicao.py`

Com `SIFT_MEDIR_SEM_CNPJ=1`, nenhum site mostra o CNPJ: a listagem abre a página salva de cada um
para oferecer a confirmação (#372).

Mede a meta, a listagem com página de 50 (a da tela) e de 1000, o dossiê e os acionáveis com
até 500 Leads e um bloqueio criado no meio da leitura.
"""

import os
import time

import pytest
import test_acionaveis_api as acionaveis_api
from duravel_sintetico import WS
from fastapi.testclient import TestClient
from test_acionaveis_api import (
    app_ligada,
    cliente_com_varios,
    lidos,
    ofertas_do_cenario,  # noqa: F401 — fixture
)
from test_investigacao_servico import P
from test_issue_471_leitura_em_lote import muitos, telefone

from raio_x.cli import ligar_empresas
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.execucao.investigacao import ServicoInvestigacao
from raio_x.execucao.qualificacao import ServicoQualificacao
from raio_x.web.app import criar_app
from raio_x.web.empresas_dossie import _ENDERECO

ALVOS = int(os.environ.get("SIFT_MEDIR_ALVOS", "0"))
SEM_CNPJ = bool(os.environ.get("SIFT_MEDIR_SEM_CNPJ"))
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
    if SEM_CNPJ:
        com_cnpj = acionaveis_api.pagina
        monkeypatch.setattr(
            acionaveis_api,
            "pagina",
            lambda **campos: com_cnpj(**{**campos, "taxID": None}),
        )
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        c = muitos(arm, monkeypatch, ofertas_do_cenario, ALVOS)
        # Poucos acionáveis escondem o trabalho caro: o número é exato e fica no registro.
        acionaveis = c.servico.acionaveis(P).leads_acionaveis
        print(f"MEDIDA cenário: {acionaveis} acionáveis de {ALVOS} alvos")
        assert acionaveis == (0 if SEM_CNPJ else ALVOS)
        servico = ServicoInvestigacao(arm, WS, analise=c.analisador(), agora=c.agora)
        for _ in range(3):
            medir("meta", lambda: c.servico.acionaveis(P))
            for limite in (50, 1000):
                medir(
                    f"listagem de {limite}",
                    lambda n=limite: servico.listar(P, depois=None, limite=n),
                )
        medir_o_dossie(saida, arm)
        # A lista aceita até 500 Leads por pedido.
        cliente = cliente_com_varios(saida, c, alvos=c.alvos[:500])
        total = medir("acionaveis_api", lambda: lidos(cliente, limite=1))["total"]
        assert total == (0 if SEM_CNPJ else min(ALVOS, 500))
        # Sem CNPJ no site não há acionável, e não há leitura em que criar o bloqueio.
        if not SEM_CNPJ:
            bloquear_no_meio(saida, c, cliente, monkeypatch)


def medir_o_dossie(saida, arm):
    """Com três observações de endereço por alvo no Workspace, além das que já existem."""
    colunas = [x[1] for x in arm.tx.execute("PRAGMA table_info(field_observation)")]
    [modelo] = arm.tx.execute("SELECT * FROM field_observation LIMIT 1").fetchall()
    base = dict(zip(colunas, modelo, strict=True))
    alvos = arm.tx.execute(
        "SELECT DISTINCT alvo_tipo, alvo_id FROM claim WHERE workspace_id = ?", (WS,)
    ).fetchall()
    linhas = [
        base
        | {
            "observation_id": f"medicao-{n}-{vez}",
            "alvo_tipo": tipo,
            "alvo_id": id_,
            "campo": _ENDERECO,
            "valor": f"Rua Sintética {n}, {vez}",
        }
        for n, (tipo, id_) in enumerate(alvos)
        for vez in range(3)
    ]
    arm.tx.executemany(
        f"INSERT INTO field_observation ({', '.join(colunas)})"  # noqa: S608
        f" VALUES ({', '.join('?' * len(colunas))})",
        [tuple(x[k] for k in colunas) for x in linhas],
    )
    cliente = TestClient(
        criar_app(saida, dist=saida / "dist", empresas=ligar_empresas(saida, WS))
    )
    lista = cliente.get("/api/empresas")
    assert lista.status_code == 200, lista.text
    company_id = lista.json()["itens"][0]["company_id"]
    for _ in range(3):
        resposta = medir(
            f"dossie ({len(linhas)} observações de endereço)",
            lambda: cliente.get(f"/api/empresas/{company_id}/dossie"),
        )
        assert resposta.status_code == 200, resposta.text


def bloquear_no_meio(saida, c, cliente, monkeypatch):
    """Um bloqueio criado durante a leitura dos acionáveis responde 200."""
    outro = TestClient(app_ligada(saida, c))
    original, respostas = ServicoQualificacao._coletar, []

    def coletar(*args):
        if not respostas:
            respostas.append(None)
            bloqueio = {
                "tipo": "telefone",
                "valor": telefone(99),
                "motivo": "pedido_do_contato",
            }
            resposta = medir(
                "bloqueio no meio da leitura",
                lambda: outro.post("/api/bloqueios", json=bloqueio),
            )
            respostas[0] = resposta.status_code
        return original(*args)

    monkeypatch.setattr(ServicoQualificacao, "_coletar", coletar)
    lidos(cliente, limite=1)
    assert respostas == [200]
