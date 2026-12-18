"""As fixtures de verificação são sintéticas: domínios reservados e nenhuma página coletada.

Estas asserções rodam sem rede e sem IA. Os testes `llm` de
`test_verificacao_evidencia_llm.py` dependem das mesmas fixtures e só rodam manualmente.
"""

import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from raio_x.guardrails_crawl import analisar_conteudo

FIXTURES = Path(__file__).parent / "fixtures" / "verificacao"
ARQUIVOS = sorted(FIXTURES.glob("*.md"))
RESERVADO = re.compile(
    r"(^|\.)(example|test|invalid|localhost)$|(^|\.)example\.(com|org|net)$"
)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
URL = re.compile(r"https?://[^\s)\]>\"']+")
TAMANHO_MAXIMO = 20_000  # uma página coletada de verdade passa de dezenas de KB


def test_ha_fixtures():
    assert len(ARQUIVOS) >= 10


@pytest.mark.parametrize("arquivo", ARQUIVOS, ids=lambda a: a.name)
def test_fixture_so_usa_dominios_reservados(arquivo):
    texto = arquivo.read_text(encoding="utf-8")
    dominios = {m.group(1).lower() for m in EMAIL.finditer(texto)}
    dominios |= {(urlsplit(u).hostname or "").lower() for u in URL.findall(texto)}
    fora = sorted(d for d in dominios if not RESERVADO.search(d))
    assert fora == [], f"{arquivo.name}: domínios não reservados {fora}"


@pytest.mark.parametrize("arquivo", ARQUIVOS, ids=lambda a: a.name)
def test_fixture_e_pequena_e_nao_e_pagina_coletada(arquivo):
    assert not arquivo.name.startswith("real_")
    assert arquivo.stat().st_size < TAMANHO_MAXIMO


def test_moda_raiz_cobre_a_raiz_de_loja_apos_404():
    # Cobre o caso que a antiga fixture de página coletada da raiz de uma loja cobria: a raiz do mesmo site
    # recupera uma URL interna que deu 404 e se apresenta como loja (sinais de loja).
    texto = (FIXTURES / "moda_raiz.md").read_text(encoding="utf-8")
    sinais, limpo = analisar_conteudo(texto)
    assert "https://www.lumemoda.example/" in limpo
    assert sinais["cnpjs_validos"] == ["55666777000181"]
    assert "troca" in limpo.lower()
    assert "frete" in limpo.lower()


def test_farmacia_grupo_cobre_cnpj_formatado_e_links_do_grupo():
    # Cobre o caso que a antiga fixture de página coletada de uma farmácia cobria: CNPJ formatado no rodapé,
    # menu com sites do mesmo grupo e categoria restrita (medicamentos).
    texto = (FIXTURES / "farmacia_grupo.md").read_text(encoding="utf-8")
    sinais, limpo = analisar_conteudo(texto)
    assert sinais["cnpjs_validos"] == ["66777888024013"]
    assert sinais["cnpjs_invalidos"] == []
    assert "66.777.888/0240-13" in limpo
    assert "medicamentos" in limpo.lower()
    hosts = {(urlsplit(u).hostname or "") for u in URL.findall(limpo)}
    assert len({h for h in hosts if h != "www.valeverde.example"}) >= 2
