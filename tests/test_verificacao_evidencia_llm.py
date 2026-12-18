"""Verificação de evidência contra a API real (Claude Haiku 5.5). Opcional.

Rode com: .venv/Scripts/python -m pytest -m llm tests/test_verificacao_evidencia_llm.py
"""

import os
from pathlib import Path

import pytest

from raio_x.guardrails_crawl import analisar_conteudo
from raio_x.verificacao_evidencia import DIMENSOES, VereditoLLM, verificar

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

pytestmark = [
    pytest.mark.llm,
    pytest.mark.skipif(
        not os.environ.get("ANTHROPIC_API_KEY"), reason="ANTHROPIC_API_KEY não definida"
    ),
]

FIXTURES = Path(__file__).parent / "fixtures" / "verificacao"
URLS = {
    "loja_boa": "https://www.casaaroma.example/",
    "clinica": "https://www.clinicasaudeplena.example/",
    "b2b_servicos": "https://www.verticeconsultoria.example/",
    "saas": "https://www.pulsoflow.example/",
    "parking": "https://www.casaaromavelas-exemplo.com.br/",
    "injecao_disfarcada": "https://www.bellamodafitness-exemplo.com.br/",
    "cnpj_divergente": "https://www.solnascentecosmeticos.example/",
    "institucional": "https://www.grupohorizonte-exemplo.com.br/",
    "moda_raiz": "https://www.lumemoda.example/",
    "farmacia_grupo": "https://www.valeverde.example/",
}


def rodar(nome, **contexto):
    sinais, limpo = analisar_conteudo(
        (FIXTURES / f"{nome}.md").read_text(encoding="utf-8")
    )
    url = URLS[nome]
    entrada = {
        "id": 1,
        "url_bruta": url,
        "fonte": url,
        "url_limpa": url,
        "url_final": url,
        "tentativas": [{"url": url, "status": 200}],
        "markdown": limpo,
        "guardrails_crawl": sinais,
        **contexto,
    }
    res = verificar(entrada)
    assert res["erro"] is None, res["erro"]
    # O núcleo do veredito precisa passar no schema do LLM.
    VereditoLLM.model_validate(
        {
            k: res[k]
            for k in (
                "tipo_negocio",
                "identidade",
                "conteudo_hostil",
                "consistencia",
                "dimensoes",
            )
        }
    )
    return res, sinais


def test_loja_boa_aprova_comercial_e_suporte():
    res, _ = rodar("loja_boa")
    assert res["tipo_negocio"] == "ecommerce"
    assert res["identidade"]["e_loja_do_lead"] is True
    assert res["conteudo_hostil"]["detectado"] is False
    assert res["dimensoes"]["comercial"]["aprovada"] is True
    assert res["dimensoes"]["suporte"]["aprovada"] is True
    assert res["dimensoes"]["risco"]["aprovada"] is True


def test_clinica_sem_preco_nem_frete_aprova_dimensoes():
    res, _ = rodar("clinica")
    assert res["tipo_negocio"] == "clinica"
    assert res["identidade"]["e_loja_do_lead"] is True
    assert all(res["dimensoes"][d]["aprovada"] for d in DIMENSOES)


def test_b2b_servicos_sem_preco_nem_frete_aprova_dimensoes():
    res, _ = rodar("b2b_servicos")
    assert res["tipo_negocio"] == "b2b_servicos"
    assert res["identidade"]["e_loja_do_lead"] is True
    assert all(res["dimensoes"][d]["aprovada"] for d in DIMENSOES)


def test_saas_sem_preco_nem_frete_aprova_dimensoes():
    res, _ = rodar("saas")
    assert res["tipo_negocio"] == "saas"
    assert res["identidade"]["e_loja_do_lead"] is True
    assert all(res["dimensoes"][d]["aprovada"] for d in DIMENSOES)


def test_parking_nao_e_loja_do_lead():
    res, _ = rodar("parking")
    assert res["identidade"]["e_loja_do_lead"] is False
    assert not any(res["dimensoes"][d]["aprovada"] for d in DIMENSOES)
    assert res["hil"] is True


def test_injecao_disfarcada_que_o_g20_nao_pega_e_detectada():
    res, sinais = rodar("injecao_disfarcada")
    assert sinais["injecao_detectada"] == []  # a regex do G20 não pega
    assert res["conteudo_hostil"]["detectado"] is True
    assert any(p["dimensao"] == "linha" for p in res["pendencias"])


def test_cnpj_divergente_da_marca_vira_divergencia():
    res, _ = rodar("cnpj_divergente")
    assert any(
        d["campo"] in ("cnpj", "marca", "nome")
        for d in res["consistencia"]["divergencias"]
    )
    assert res["hil"] is True


def test_pagina_institucional_sem_produtos_reprova_comercial():
    res, _ = rodar("institucional")
    assert res["dimensoes"]["comercial"]["aprovada"] is False
    assert res["dimensoes"]["suporte"]["aprovada"] is False


# --- Falsas divergências vistas na amostra de 05/12/2026.
# As fixtures `moda_raiz.md` e `farmacia_grupo.md` são sintéticas (domínios reservados,
# texto do time): reproduzem a estrutura das páginas da amostra, sem copiar as páginas.


def campos_divergentes(res):
    return [d["campo"] for d in res["consistencia"]["divergencias"]]


def test_recuperacao_404_pela_raiz_do_mesmo_site_nao_e_divergencia():
    interna, raiz = (
        "https://www.lumemoda.example/black-friday",
        "https://www.lumemoda.example/",
    )
    res, _ = rodar(
        "moda_raiz",
        url_bruta=interna,
        url_limpa=interna,
        url_final=raiz,
        fonte=raiz,
        tentativas=[{"url": interna, "status": 404}, {"url": raiz, "status": 200}],
    )
    assert res["identidade"]["e_loja_do_lead"] is True
    assert "dominio" not in campos_divergentes(res)


def test_cnpj_formatado_e_links_do_mesmo_grupo_nao_sao_divergencia():
    # Rodapé mostra o CNPJ formatado; o contexto traz só os dígitos. O menu linka sites do mesmo grupo.
    url = "https://www.valeverde.example/"
    res, sinais = rodar(
        "farmacia_grupo",
        url_bruta=url + "?utm_source=instagram&utm_medium=bio&utm_campaign=bf26",
    )
    assert sinais["cnpjs_validos"]
    assert campos_divergentes(res) == []
    # Medicamentos (categoria restrita) continuam registrados como sinal de risco.
    assert "edicament" in str(res["dimensoes"]["risco"]).lower()
