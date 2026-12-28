"""Medição da base de empresas com um bloqueio ativo (#529). Só roda quando pedida.

`SIFT_MEDIR_EMPRESAS=1000 uv run pytest -n0 -s tests/empresas_web/test_issue_529_medicao.py`

Cada empresa tem 10 leituras de um site em domínio reservado; a base guarda o mesmo domínio
registrável para todas, e cada uma tem o seu vínculo com ele. Mede o pedido inteiro da lista e da
página de uma empresa, sem bloqueio e com um bloqueio de telefone que esconde um nome. Vale o menor
tempo de CPU de três rodadas. Com até 1.000 empresas, o teto da lista com o bloqueio é de 1 s;
acima disso, o teste só mostra o tempo.
"""

import os
import time
from datetime import timedelta

import pytest
from base_sintetica import AGORA, Base, company
from fastapi.testclient import TestClient

from raio_x import cli
from raio_x.web import empresas as rotas
from raio_x.web.app import criar_app
from raio_x.web.empresas_contatos import TEXTO_BLOQUEADO

EMPRESAS = int(os.environ.get("SIFT_MEDIR_EMPRESAS", "0"))
EMPRESAS_DO_TETO, TETO_DE_CPU = 1_000, 1.0
pytestmark = [
    pytest.mark.integracao,
    pytest.mark.serie,
    pytest.mark.skipif(not EMPRESAS, reason="medição sob pedido (SIFT_MEDIR_EMPRESAS)"),
]

TELEFONE = "(11) 5555-0529"
LISTA, PAGINA = "/api/empresas", "/api/empresas/emp-00008"


def _preparar(saida) -> None:
    with Base(saida) as base:
        for i in range(EMPRESAS):
            nome = f"Oficina {TELEFONE}" if i == 7 else f"Empresa Sintética {i:05d}"
            dona = base.empresa(nome, id_=f"emp-{i:05d}")
            base.ler(
                company(dona),
                dominio=f"e{i}.example.com",
                nome=nome,
                razao_social=f"Comércio Sintético {i:05d} Ltda",
                nome_fantasia=nome,
                cnpj=f"{i:014d}",
                endereco=f"Rua Sintética, {i}",
                cnae_principal="4712100",
                uf="SP",
                municipio_nome="Marcador",
                telefone=f"(11) 4444-{i % 10000:04d}",
                email=f"contato{i}@example.com",
            )


def _medir(nome, cliente, caminho):
    relogios, cpus = [], []
    for _ in range(3):
        relogio, cpu = time.perf_counter(), time.process_time()
        resposta = cliente.get(caminho)
        relogios.append(time.perf_counter() - relogio)
        cpus.append(time.process_time() - cpu)
    print(
        f"MEDIDA {nome} ({EMPRESAS} empresas): CPU {min(cpus):.3f}s,"
        f" relógio {' '.join(f'{t:.3f}s' for t in relogios)},"
        f" carga {os.getloadavg()[0]:.2f}"
    )
    assert resposta.status_code == 200, resposta.text
    return resposta.json(), min(cpus)


def test_issue_529_tempo_da_base_com_um_bloqueio(tmp_path, monkeypatch):
    saida = tmp_path / "saida"
    monkeypatch.setattr(rotas, "_agora", lambda: AGORA + timedelta(hours=1))
    _preparar(saida)
    app = criar_app(
        saida,
        dist=tmp_path / "sem-dist",
        empresas=cli.ligar_empresas(saida, fonte_restrita=lambda _: False),
        listas=cli.ligar_listas(saida),
    )
    with TestClient(app) as cliente:
        cliente.get(LISTA)  # aquece as importações
        cliente.get(PAGINA)
        sem, _ = _medir("lista sem bloqueio", cliente, LISTA)
        _medir("página sem bloqueio", cliente, PAGINA)
        pedido = {"tipo": "telefone", "valor": TELEFONE, "motivo": "pedido_do_contato"}
        assert cliente.post("/api/bloqueios", json=pedido).status_code == 200
        com, cpu = _medir("lista com um bloqueio", cliente, LISTA)
        _medir("página com um bloqueio", cliente, PAGINA)
        oculto = cliente.get(LISTA, params={"q": "texto oculto"}).json()
    assert sem["total"] == com["total"] == EMPRESAS
    assert oculto["total"] == 1
    assert oculto["itens"][0]["nome"]["valor"] == TEXTO_BLOQUEADO
    if EMPRESAS <= EMPRESAS_DO_TETO:
        assert cpu <= TETO_DE_CPU
