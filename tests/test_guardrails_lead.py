"""Testes dos guardrails de entrada de leads (etapa1_offline, decidir, processar)."""

import pytest

from raio_x import guardrails_lead
from raio_x.guardrails_lead import (
    TLDS_ESPERADOS,
    TLDS_INFORMATIVOS,
    TLDS_RISCO,
    decidir,
    etapa1_offline,
    processar,
)


@pytest.mark.parametrize(
    ("url", "dominio_esperado", "sufixo_esperado"),
    [
        ("https://minhaempresa.site/", "minhaempresa.site", ".site"),
        ("https://servicos.online/", "servicos.online", ".online"),
        ("https://instituto.org/", "instituto.org", ".org"),
        ("https://www.ongverde.org.br/", "ongverde.org.br", ".org.br"),
        ("https://portaltech.info/", "portaltech.info", ".info"),
    ],
)
def test_tlds_informativos_geram_info_g4b_e_decisao_aprovada(
    url, dominio_esperado, sufixo_esperado, monkeypatch, tmp_path
):
    assert {"site", "online", "org", "org.br", "info"} == TLDS_INFORMATIVOS
    assert TLDS_INFORMATIVOS.isdisjoint(TLDS_RISCO)

    r = etapa1_offline(url)
    assert r["dominio"] == dominio_esperado
    achados_g4b = [a for a in r["achados"] if a[1] == "G4b"]
    assert len(achados_g4b) == 1
    gravidade, guardrail, msg = achados_g4b[0]
    assert gravidade == "INFO"
    assert guardrail == "G4b"
    assert sufixo_esperado in msg

    d = decidir(dict(r))
    assert d["decisao"] == "APROVADA"
    assert d["motivos"] == ""
    assert sufixo_esperado in d["ajustes"]

    monkeypatch.setattr(
        guardrails_lead, "APROVACOES_ARQUIVO", str(tmp_path / "aprov.csv")
    )
    monkeypatch.setattr(
        guardrails_lead, "EVIDENCIAS_ARQUIVO", str(tmp_path / "evid.csv")
    )
    proc = processar([url], online=False)[0]
    assert proc["decisao"] == "APROVADA"
    assert proc["motivos"] == ""
    assert sufixo_esperado in proc["ajustes"]


@pytest.mark.parametrize(
    ("url", "dominio_esperado"),
    [
        ("https://startup.io/", "startup.io"),
        ("https://agente.ai/", "agente.ai"),
        ("https://produto.app/", "produto.app"),
        ("https://codigo.dev/", "codigo.dev"),
        ("https://www.clinica-exemplo.med.br/", "clinica-exemplo.med.br"),
        ("https://rede.net/", "rede.net"),
        ("https://empresa.co/", "empresa.co"),
        ("https://sistema.tech/", "sistema.tech"),
        ("https://loja.com.br/", "loja.com.br"),
        ("https://empresa.com/", "empresa.com"),
        ("https://provedor.net.br/", "provedor.net.br"),
        ("https://fabrica.ind.br/", "fabrica.ind.br"),
        ("https://galeria.art.br/", "galeria.art.br"),
        ("https://recicla.eco.br/", "recicla.eco.br"),
    ],
)
def test_tlds_esperados_ampliados_passam_sem_achado_g4b(url, dominio_esperado):
    assert {
        "com.br",
        "com",
        "net.br",
        "ind.br",
        "art.br",
        "eco.br",
        "io",
        "ai",
        "app",
        "dev",
        "med.br",
        "net",
        "co",
        "tech",
    } == TLDS_ESPERADOS
    r = etapa1_offline(url)
    assert r["dominio"] == dominio_esperado
    assert [a for a in r["achados"] if a[1] == "G4b"] == []
    d = decidir(dict(r))
    assert d["decisao"] == "APROVADA"
    assert d["motivos"] == ""
    assert d["ajustes"] == ""


@pytest.mark.parametrize(
    "url", ["https://marca.store/", "https://atelier.shop/", "https://consultor.me/"]
)
def test_tld_fora_padrao_gera_info_e_nao_hitl(url):
    r = etapa1_offline(url)
    achados_g4b = [a for a in r["achados"] if a[1] == "G4b"]
    assert len(achados_g4b) == 1
    assert achados_g4b[0][0] == "INFO"
    d = decidir(dict(r))
    assert d["decisao"] == "APROVADA"
    assert d["motivos"] == ""
    assert d["ajustes"]


@pytest.mark.parametrize(
    "url",
    [
        "https://fveap.org/",
        "https://qvxzk.org.br/",
        "https://qzx.site/",
        "https://fveap.store/",
        "https://fveap.com.br/",
    ],
)
def test_nome_aleatorio_sem_tld_risco_gera_hitl_nao_bloqueia(url):
    r = etapa1_offline(url)
    d = decidir(dict(r))
    assert d["decisao"] == "HITL"
    assert "[G4b]" in d["motivos"]


@pytest.mark.parametrize(
    "url",
    [
        "https://fveap.xyz/",
        "https://fveap.tk/",
        "https://qzx.top/",
        "https://vwp.icu/",
    ],
)
def test_nome_aleatorio_com_tld_risco_gera_bloqueio(url):
    r = etapa1_offline(url)
    d = decidir(dict(r))
    assert d["decisao"] == "BLOQUEADA"
    assert "[G4b]" in d["motivos"]


@pytest.mark.parametrize(
    "url",
    [
        "https://empresa.xyz/",
        "https://loja.tk/",
        "https://promocao.top/",
        "https://portal.icu/",
        "https://ofertas.click/",
        "https://marca.buzz/",
        "https://canal.live/",
        "https://loja.cfd/",
        "https://site.sbs/",
        "https://bistro.rest/",
        "https://marca.monster/",
        "https://instituto.ong/",
        "https://projeto.ngo/",
    ],
)
def test_tlds_risco_remanescentes_geram_hitl(url):
    r = etapa1_offline(url)
    d = decidir(dict(r))
    assert d["decisao"] == "HITL"
    assert "[G4b]" in d["motivos"]


@pytest.mark.parametrize(
    "entrada",
    [
        "   ",
        "contato@empresa.example",
        "@minhaempresa",
        "ftp://empresa.com.br/",
        "https://banco:123@empresa.example/",
        "https://empresa.com.br:8080/",
        "https://192.168.0.1/",
        "https://localhost/",
        "https://loja.example/",
        "https://loja.invalid/",
        "https://loja.test/",
        "https://loja.localhost/",
        "https://loja.local/",
        "https://www.123importados.com/",
        "https://www.instagram.com/minhaempresa",
    ],
)
def test_bloqueios_estritos_permanecem_bloqueados(entrada):
    r = etapa1_offline(entrada)
    d = decidir(dict(r))
    assert d["decisao"] == "BLOQUEADA"


@pytest.mark.parametrize(
    "url",
    [
        "https://xn--clinica-9qa.med.br/",
        "https://login-empresa.site/",
        "https://123clinica.med.br/",
    ],
)
def test_alertas_phishing_punycode_digitos_permanecem_hitl(url):
    r = etapa1_offline(url)
    d = decidir(dict(r))
    assert d["decisao"] == "HITL"


def test_processar_deduplica_dominios_compostos_e_limpa_g5(monkeypatch, tmp_path):
    monkeypatch.setattr(
        guardrails_lead, "APROVACOES_ARQUIVO", str(tmp_path / "aprov.csv")
    )
    monkeypatch.setattr(
        guardrails_lead, "EVIDENCIAS_ARQUIVO", str(tmp_path / "evid.csv")
    )
    res = processar(
        [
            "https://www.ongverde.org.br/projetos?utm_source=x",
            "https://ongverde.org.br/",
            "https://www.clinica1.med.br/",
            "https://www.clinica2.med.br/",
        ],
        online=False,
    )
    assert [r["decisao"] for r in res] == [
        "APROVADA",
        "DUPLICADA",
        "APROVADA",
        "APROVADA",
    ]
    assert res[0]["url_limpa"] == "https://www.ongverde.org.br/"
    assert "projetos" in res[0]["ajustes"]
    assert res[2]["dominio"] == "clinica1.med.br"
    assert res[3]["dominio"] == "clinica2.med.br"


@pytest.mark.parametrize("url", ["https://empresa.xyz/", "https://fveap.xyz/"])
def test_mensagens_g4b_usam_terminologia_multi_nicho_para_tlds_de_risco(url):
    r = etapa1_offline(url)
    msgs_g4b = [msg for _, g, msg in r["achados"] if g == "G4b"]
    assert msgs_g4b
    assert all("incompatível com loja" not in m for m in msgs_g4b)
    assert any("suspeita para site do lead" in m for m in msgs_g4b)
