"""Nomes, isolamento e troca de posição na prévia da estratégia (#486). Só dados sintéticos."""

from dataclasses import replace
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from qualificacao_gravada_suporte import OFERTA, VIZINHA, WS_A, WS_B, Banco
from test_ranking_gravacao import candidato

from raio_x import cli
from raio_x.oportunidades.entrada import OfertaAnalisada
from raio_x.ranking import HistoricoDeRankings
from raio_x.web.app import criar_app
from raio_x.web.estrategia import completar_previa

pytestmark = pytest.mark.integracao

PREVIA = "/api/estrategia/pesos/previa"


def ofertas(ws):
    nome = f"Oferta sintética de {ws}"
    return (OfertaAnalisada(ws, OFERTA, nome, "servico", "c3", ("c7", "v1"), "v1"),)


def ordenar(banco: Banco, ws: str) -> None:
    """Dois Leads ordenados: a vizinha em 1º pelo Fit, a outra em 1º pela cobertura."""
    candidatos, qualificacoes = [], {}
    notas = {
        banco.alvo(ws): {"fit": 40, "cobertura": 100},
        VIZINHA: {"fit": 100, "cobertura": 0},
    }
    for alvo, nota in notas.items():
        registro = banco.qualificar(banco.entrada(ws, alvo=alvo))
        qualificacoes[alvo] = registro.qualificacao.qualification_id
        base = candidato(alvo, ws, fit=nota["fit"])
        cobertura = replace(base.cobertura, valor=Decimal(nota["cobertura"]))
        candidatos.append(replace(base, cobertura=cobertura))
    HistoricoDeRankings(banco.arm.rankings, agora=lambda: banco.agora).gravar(
        ws, OFERTA, candidatos, qualificacoes=qualificacoes
    )


@pytest.fixture
def clientes(banco, monkeypatch):
    monkeypatch.setattr(cli, "_ofertas_do_portfolio", lambda _, ws: lambda: ofertas(ws))
    saida = banco.pasta.parent

    def de(ws):
        base = cli.ligar_estrategia(saida, ws)
        return TestClient(criar_app(saida, dist=saida / "dist", estrategia=base))

    for ws in (WS_A, WS_B):
        ordenar(banco, ws)
    return de(WS_A), de(WS_B)


def rascunhar(cliente, **pesos):
    corpo = {"fit": 0, "icp_opcional": 0, "forca_da_oportunidade": 0, "cobertura": 0}
    resposta = cliente.post("/api/estrategia/pesos/rascunho", json=corpo | pesos)
    return resposta.json()["versao"]


def por_alvo(cliente, versao):
    resposta = cliente.get(PREVIA, params={"versao": versao})
    assert resposta.status_code == 200, resposta.text
    return {p["alvo_id"]: p for p in resposta.json()["posicoes"]}


def test_issue_486_previa_dos_pesos_mostra_a_troca_de_posicao(clientes):
    cliente, _ = clientes
    so_fit = por_alvo(cliente, rascunhar(cliente, fit=100))
    so_cobertura = por_alvo(cliente, rascunhar(cliente, cobertura=100))
    for alvo, posicao in (("empresa-ws-a", 1), (VIZINHA.id, 2)):
        assert so_cobertura[alvo]["posicao_nova"] == posicao
        assert so_fit[alvo]["posicao_nova"] == 3 - posicao
    atuais = [p["posicao_atual"] for p in so_fit.values()]
    assert sorted(atuais) == [1, 2]
    assert any(p["posicao_atual"] != p["posicao_nova"] for p in so_fit.values()) or any(
        p["posicao_atual"] != p["posicao_nova"] for p in so_cobertura.values()
    )
    assert {p["nome_da_empresa"] for p in so_fit.values()} == {"Empresa Sintética"}
    assert {p["nome_da_oferta"] for p in so_fit.values()} == {
        "Oferta sintética de ws-a"
    }


def test_issue_486_previa_e_pesos_de_um_workspace_nao_chegam_ao_outro(clientes):
    cliente_a, cliente_b = clientes
    do_b = [rascunhar(cliente_b, fit=100), rascunhar(cliente_b, cobertura=100)]
    # A versão que só existe no outro Workspace não existe aqui.
    alheia = cliente_a.get(PREVIA, params={"versao": do_b[-1]})
    assert alheia.status_code == 404
    assert cliente_a.get("/api/estrategia").json()["pesos"]["rascunhos"] == []

    vistos_a = por_alvo(cliente_a, rascunhar(cliente_a, fit=100))
    vistos_b = por_alvo(cliente_b, do_b[0])
    assert set(vistos_a) == {"empresa-ws-a", VIZINHA.id}
    assert set(vistos_b) == {"empresa-ws-b", VIZINHA.id}
    for ws, vistos in ((WS_A, vistos_a), (WS_B, vistos_b)):
        assert {p["nome_da_oferta"] for p in vistos.values()} == {
            f"Oferta sintética de {ws}"
        }


def _consultas(banco: Banco, quantos: int) -> tuple[int, list]:
    par = {"alvo_tipo": "company", "oferta_id": OFERTA}
    previa = {
        "estados": [{**par, "alvo_id": f"lote-{n}"} for n in range(quantos)],
        "posicoes": [],
        "rankings": [],
    }
    lidas: list[str] = []
    banco.arm.tx.set_trace_callback(lidas.append)
    try:
        completa = completar_previa(
            banco.arm,
            WS_A,
            previa,
            ofertas=ofertas(WS_A),
            agora=banco.agora,
        )
    finally:
        banco.arm.tx.set_trace_callback(None)
    return len(lidas), completa["estados"]


def test_issue_486_leitura_dos_nomes_tem_o_mesmo_numero_de_consultas(banco):
    for n in range(50):
        banco.arm.empresas.inserir_company(
            WS_A, f"lote-{n}", f"Lote {n}", None, banco.agora.isoformat()
        )
    com_dois, _ = _consultas(banco, 2)
    com_cinquenta, estados = _consultas(banco, 50)
    assert [e["nome_da_empresa"] for e in estados] == [f"Lote {n}" for n in range(50)]
    assert com_cinquenta == com_dois > 0


def test_issue_486_alvo_de_outro_workspace_e_oferta_que_saiu_ficam_sem_nome(banco):
    par = {"alvo_tipo": "company", "alvo_id": "empresa-ws-b", "oferta_id": "saiu"}
    completa = completar_previa(
        banco.arm,
        WS_A,
        {"estados": [par], "posicoes": [], "rankings": [{"oferta_id": "saiu"}]},
        ofertas=ofertas(WS_A),
        agora=banco.agora,
    )
    [lido] = completa["estados"]
    assert (lido["nome_da_empresa"], lido["nome_da_oferta"]) == (None, None)
    assert completa["rankings"][0]["nome_da_oferta"] is None
