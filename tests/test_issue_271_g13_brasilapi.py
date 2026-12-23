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
URL_CNPJ = consulta.URL_BASE + CNPJ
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


def rodar_zona(monkeypatch, pasta):
    """A zona pela entrada real do comando, com `--cnpj`."""
    monkeypatch.chdir(pasta)
    monkeypatch.setattr(pg, "etapa1_online", lambda r: r)
    monkeypatch.setattr(
        sys, "argv", ["zona", "--cnpj", CNPJ, "https://example.com.br/"]
    )
    monkeypatch.delitem(sys.modules, "raio_x.zona_abertura", raising=False)
    runpy.run_module("raio_x.zona_abertura", run_name="__main__")


def test_issue_271_razao_social_de_mei_nao_sai_na_zona(
    rede, monkeypatch, tmp_path, capsys, caplog
):
    caplog.set_level(logging.DEBUG)
    rodar_zona(monkeypatch, tmp_path)

    saida = capsys.readouterr()
    gravado = (tmp_path / "zona_abertura_resultado.json").read_text(encoding="utf-8")
    for onde in (gravado, saida.out, saida.err, caplog.text):
        assert NOME not in onde
        assert CPF not in onde
    assert rede.cnpj() == [URL_CNPJ]
    assert json.loads(gravado)["sites"][0]["provas"]["cnpj"] == "ativo"


DATA_MARCADORA = "1987-06-05"
CNAE_MARCADOR = "9876501"
FANTASIA = "Fantasia Marcadora"


@pytest.mark.parametrize(
    ("situacao", "na_tela", "resultado"),
    [
        ("ATIVA", "situação ATIVA", "ativo"),
        ("BAIXADA", "situação BAIXADA", "não ativo"),
        ("SITUACAO_MARCADORA", "situação não reconhecida", "não ativo"),
    ],
)
def test_issue_271_dados_da_resposta_so_aparecem_na_tela(
    rede, monkeypatch, tmp_path, capsys, caplog, situacao, na_tela, resultado
):
    caplog.set_level(logging.DEBUG)
    rede.corpo = resposta(
        descricao_situacao_cadastral=situacao,
        data_inicio_atividade=DATA_MARCADORA,
        cnae_fiscal=int(CNAE_MARCADOR),
        nome_fantasia=FANTASIA,
    )
    rodar_zona(monkeypatch, tmp_path)

    saida = capsys.readouterr()
    arquivos = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert [p.name for p in arquivos] == ["zona_abertura_resultado.json"]
    gravado = arquivos[0].read_text(encoding="utf-8")
    for onde in (gravado, caplog.text):
        for marcador in (situacao, DATA_MARCADORA, CNAE_MARCADOR, NOME, FANTASIA):
            assert marcador not in onde
    tela = f"CNPJ: {na_tela} · aberto em {DATA_MARCADORA} · CNAE {CNAE_MARCADOR}"
    assert tela in saida.out
    assert NOME not in saida.out
    assert FANTASIA not in saida.out
    assert json.loads(gravado)["sites"][0]["provas"]["cnpj"] == resultado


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
            [("BLOQUEIO", "CNPJ não ativo")],
        ),
        (
            resposta(descricao_situacao_cadastral="SUSPENSA"),
            [("BLOQUEIO", "CNPJ não ativo")],
        ),
        (
            resposta(descricao_situacao_cadastral="INAPTA"),
            [("BLOQUEIO", "CNPJ não ativo")],
        ),
        (
            resposta(descricao_situacao_cadastral="NULA"),
            [("BLOQUEIO", "CNPJ não ativo")],
        ),
        (
            resposta(descricao_situacao_cadastral=NOME),
            [("BLOQUEIO", "CNPJ não ativo")],
        ),
        # Campo que não decide, fora do formato: a decisão não muda.
        (resposta(data_inicio_atividade=NOME, cnae_fiscal=NOME), []),
        (
            resposta(descricao_situacao_cadastral="BAIXADA", cnae_fiscal=[NOME]),
            [("BLOQUEIO", "CNPJ não ativo")],
        ),
    ],
)
def test_issue_271_situacao_decide_e_so_grava_valor_conhecido(rede, corpo, achado):
    rede.corpo = corpo
    lead = avaliar(rede)
    assert g13(lead) == achado
    assert lead["provas"]["cnpj"] == ("não ativo" if achado else "ativo")
    assert NOME not in json.dumps(lead, ensure_ascii=False)


def sem_campo(chave):
    corpo = json.loads(resposta())
    del corpo[chave]
    return json.dumps(corpo).encode()


@pytest.mark.parametrize(
    ("corpo", "motivo"),
    [
        (sem_campo("descricao_situacao_cadastral"), "situação não informada"),
        (resposta(descricao_situacao_cadastral=None), "situação não informada"),
        (resposta(descricao_situacao_cadastral=""), "situação não informada"),
        (resposta(descricao_situacao_cadastral="   "), "situação não informada"),
        (resposta(descricao_situacao_cadastral=2), "corpo_invalido"),
        (resposta(descricao_situacao_cadastral=["ATIVA"]), "corpo_invalido"),
        (resposta(descricao_situacao_cadastral={}), "corpo_invalido"),
        (resposta(descricao_situacao_cadastral=False), "corpo_invalido"),
    ],
)
def test_issue_271_sem_situacao_nao_vira_nao_ativo(rede, corpo, motivo):
    rede.corpo = corpo
    lead = avaliar(rede)
    assert lead["provas"]["cnpj"] == "não verificado"
    [(severidade, mensagem)] = g13(lead)
    assert severidade == "HITL" and motivo in mensagem


@pytest.mark.parametrize(
    "data", [f"texto livre de {NOME}", "02/01/2020", "2020-01-02 extra", 20200102]
)
def test_issue_271_data_fora_do_formato_nao_chega_a_tela(rede, data):
    rede.corpo = resposta(data_inicio_atividade=data)
    tela = []
    lead = pg.etapa1_offline("https://example.com.br/")
    pg.etapa2_reputacao(lead, CNPJ, tela.append)
    assert tela == ["CNPJ: situação ATIVA · aberto em não informado · CNAE 4711302"]
    assert lead["provas"]["cnpj"] == "ativo"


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
    assert lead["provas"]["cnpj"] == "não verificado"
    assert rede.cnpj() == [URL_CNPJ]


@pytest.mark.parametrize(
    "invalido", [CNPJ[:-1], CNPJ + "0", "0" * 14, f"{CNPJ},{CNPJ}", CNPJ + "?a=1", NOME]
)
def test_issue_271_cnpj_invalido_nao_gera_requisicao(rede, invalido):
    lead = avaliar(rede, invalido)
    assert g13(lead) == [("HITL", "CNPJ não consultado (CNPJ inválido)")]
    assert lead["provas"]["cnpj"] == "não verificado"
    assert rede.cnpj() == []


@pytest.mark.parametrize("ausente", [None, ""])
def test_issue_271_sem_cnpj_nenhuma_consulta_sai(rede, ausente):
    lead = avaliar(rede, ausente)
    assert g13(lead) == [("HITL", "Lead sem CNPJ informado")]
    assert "cnpj" not in lead["provas"]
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
