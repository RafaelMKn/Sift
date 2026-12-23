"""G13 da zona de abertura segue as regras da consulta avulsa da BrasilAPI (#271).

Nenhum teste usa rede: as respostas são sintéticas e entram no lugar do `urllib`.
"""

import io
import json
import logging
import runpy
import sys
import urllib.error
import urllib.request
import urllib.response
from email.message import Message

import pytest
from catalogo_sintetico import cnpj_sintetico

from raio_x import guardrails_lead as pg
from raio_x.site import consulta_brasilapi as consulta

CNPJ = cnpj_sintetico(271)
URL_CNPJ = "https://brasilapi.com.br/api/cnpj/v1/" + CNPJ
NOME = "Pessoa Sintetica"
CPF = "00000000000"


def resposta(**sobre):
    corpo = {
        "cnpj": CNPJ,
        "razao_social": f"{NOME} {CPF}",
        "nome_fantasia": NOME,
        "descricao_situacao_cadastral": "ATIVA",
        "data_inicio_atividade": "2020-01-02",
        "cnae_fiscal": 4711302,
        "cnae_fiscal_descricao": NOME,
        "qsa": [{"nome_socio": NOME, "cnpj_cpf_do_socio": CPF}],
        "email": "contato@empresa.example",
    }
    corpo.update(sobre)
    return json.dumps(corpo).encode()


class Rede:
    """No lugar do `urllib`: guarda as URLs pedidas e responde sem rede."""

    def __init__(self):
        self.pedidos = []
        self.status = 200
        self.corpo = resposta()
        self.erro = None
        self.agora = 100.0
        self.inicios = []

    def abrir(self, req, data=None, timeout=None):
        url = getattr(req, "full_url", req)
        self.pedidos.append(url)
        if "brasilapi" not in url:
            corpo = {
                "events": [{"eventAction": "registration", "eventDate": "2000-01-01"}]
            }
            return _http(url, 200, json.dumps(corpo).encode())
        self.inicios.append(self.agora)
        if self.erro is not None:
            raise self.erro
        if self.status != 200:
            raise urllib.error.HTTPError(url, self.status, "x", Message(), io.BytesIO())
        return _http(url, 200, self.corpo)

    def cnpj(self):
        return [u for u in self.pedidos if "brasilapi" in u]

    def relogio(self):
        return self.agora

    def dormir(self, segundos):
        self.agora += segundos


def _http(url, status, corpo, cabecalhos=None):
    res = urllib.response.addinfourl(
        io.BytesIO(corpo), cabecalhos or Message(), url, status
    )
    res.msg = "x"
    return res


@pytest.fixture(autouse=True)
def rede(monkeypatch):
    rede = Rede()
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", rede.abrir)
    monkeypatch.setattr(consulta, "_RITMO", consulta._RitmoDoProcesso())
    monkeypatch.delenv("SAFE_BROWSING_KEY", raising=False)
    return rede


def avaliar(rede, cnpj=CNPJ):
    lead = pg.etapa1_offline("https://example.com.br/")
    pg.etapa2_reputacao(lead, cnpj)
    return lead


def g13(lead):
    return [(s, m) for s, g, m in lead["achados"] if g == "G13"]


def test_issue_271_razao_social_de_mei_nao_sai_na_zona(
    rede, monkeypatch, tmp_path, capsys, caplog
):
    caplog.set_level(logging.DEBUG)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pg, "etapa1_online", lambda r: r)
    monkeypatch.setattr(
        sys, "argv", ["zona", "--cnpj", CNPJ, "https://example.com.br/"]
    )
    monkeypatch.delitem(sys.modules, "raio_x.zona_abertura", raising=False)
    runpy.run_module("raio_x.zona_abertura", run_name="__main__")

    saida = capsys.readouterr()
    gravado = (tmp_path / "zona_abertura_resultado.json").read_text(encoding="utf-8")
    for onde in (gravado, saida.out, saida.err, caplog.text):
        assert NOME not in onde
        assert CPF not in onde
    assert rede.cnpj() == [URL_CNPJ]
    provas = json.loads(gravado)["sites"][0]["provas"]
    assert provas["cnpj"] == "situação ATIVA · aberto em 2020-01-02 · CNAE 4711302"


def test_issue_271_duas_consultas_respeitam_o_intervalo(rede, monkeypatch):
    monkeypatch.setattr(pg.time, "monotonic", rede.relogio)
    monkeypatch.setattr(pg.time, "sleep", rede.dormir)
    avaliar(rede)
    avaliar(rede)
    primeiro, segundo = rede.inicios
    assert segundo - primeiro >= 1.0


@pytest.mark.parametrize(
    ("corpo", "achado"),
    [
        (resposta(), []),
        (
            resposta(descricao_situacao_cadastral="BAIXADA"),
            [("BLOQUEIO", "CNPJ BAIXADA")],
        ),
        (
            resposta(descricao_situacao_cadastral="SUSPENSA"),
            [("BLOQUEIO", "CNPJ SUSPENSA")],
        ),
        (
            resposta(descricao_situacao_cadastral="INAPTA"),
            [("BLOQUEIO", "CNPJ INAPTA")],
        ),
        (resposta(descricao_situacao_cadastral="NULA"), [("BLOQUEIO", "CNPJ NULA")]),
        (
            resposta(descricao_situacao_cadastral=None),
            [("BLOQUEIO", "CNPJ sem situação cadastral")],
        ),
        (
            resposta(descricao_situacao_cadastral=NOME),
            [("BLOQUEIO", "CNPJ com situação não reconhecida")],
        ),
        # Campo que não decide, fora do formato: a decisão não muda.
        (resposta(data_inicio_atividade=NOME, cnae_fiscal=NOME), []),
        (
            resposta(descricao_situacao_cadastral="BAIXADA", cnae_fiscal=[NOME]),
            [("BLOQUEIO", "CNPJ BAIXADA")],
        ),
    ],
)
def test_issue_271_situacao_decide_e_so_grava_valor_conhecido(rede, corpo, achado):
    rede.corpo = corpo
    lead = avaliar(rede)
    assert g13(lead) == achado
    assert NOME not in json.dumps(lead, ensure_ascii=False)


@pytest.mark.parametrize(
    ("status", "erro", "corpo", "codigo"),
    [
        (404, None, None, "nao_encontrado"),
        (429, None, None, "limite_excedido"),
        (503, None, None, "servico_indisponivel"),
        (500, None, None, "status_inesperado"),
        (200, TimeoutError(), None, "tempo_esgotado"),
        (200, urllib.error.URLError(TimeoutError()), None, "tempo_esgotado"),
        (
            200,
            urllib.error.URLError(f"falha em {URL_CNPJ}"),
            None,
            "falha_no_transporte",
        ),
        (200, None, b"{" + NOME.encode(), "corpo_invalido"),
        (200, None, b"[]", "corpo_invalido"),
        (200, None, resposta(cnpj=cnpj_sintetico(272)), "cnpj_divergente"),
    ],
)
def test_issue_271_falha_exige_revisao_sem_eco(rede, status, erro, corpo, codigo):
    rede.status, rede.erro = status, erro
    rede.corpo = corpo or rede.corpo
    lead = avaliar(rede)
    assert g13(lead) == [("HITL", f"CNPJ não consultado ({codigo})")]
    assert "cnpj" not in lead["provas"]
    assert rede.cnpj() == [URL_CNPJ]


@pytest.mark.parametrize(
    "invalido", [CNPJ[:-1], CNPJ + "0", "0" * 14, f"{CNPJ},{CNPJ}", CNPJ + "?a=1", NOME]
)
def test_issue_271_cnpj_invalido_nao_gera_requisicao(rede, invalido):
    lead = avaliar(rede, invalido)
    assert g13(lead) == [("HITL", "CNPJ não consultado (CNPJ inválido)")]
    assert rede.cnpj() == []


@pytest.mark.parametrize("ausente", [None, ""])
def test_issue_271_sem_cnpj_nenhuma_consulta_sai(rede, ausente):
    assert g13(avaliar(rede, ausente)) == [("HITL", "Lead sem CNPJ informado")]
    assert rede.cnpj() == []


def test_issue_271_cnpj_formatado_vai_normalizado_ao_host_fixo(rede):
    formatado = f"{CNPJ[:2]}.{CNPJ[2:5]}.{CNPJ[5:8]}/{CNPJ[8:12]}-{CNPJ[12:]}"
    assert g13(avaliar(rede, formatado)) == []
    assert rede.cnpj() == [URL_CNPJ]


def test_issue_271_redirect_nao_e_seguido(monkeypatch):
    monkeypatch.undo()  # usa o `OpenerDirector` real; só a camada HTTPS é falsa.
    monkeypatch.setattr(consulta, "_RITMO", consulta._RitmoDoProcesso())
    pedidos = []

    def https_open(_self, req):
        pedidos.append(req.full_url)
        cabecalhos = Message()
        cabecalhos["Location"] = "https://outro.example/cnpj"
        return _http(
            req.full_url, 302 if len(pedidos) == 1 else 200, resposta(), cabecalhos
        )

    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", https_open)
    resultado = consulta.consultar_situacao(
        CNPJ,
        transporte=pg.transporte_brasilapi,
        relogio=lambda: 0.0,
        dormir=lambda _: None,
        ativada=True,
    )
    assert pedidos == [URL_CNPJ]
    assert str(resultado.codigo) == "status_inesperado"


def test_issue_271_porta_desligada_nao_consulta(rede):
    resultado = consulta.consultar_situacao(
        CNPJ,
        transporte=pg.transporte_brasilapi,
        relogio=rede.relogio,
        dormir=rede.dormir,
    )
    assert str(resultado.motivo) == "desligada"
    assert rede.pedidos == []
