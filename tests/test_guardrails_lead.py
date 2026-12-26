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
        ("https://example.site/", "example.site", ".site"),
        ("https://example.online/", "example.online", ".online"),
        ("https://example.org/", "example.org", ".org"),
        ("https://www.example.org.br/", "example.org.br", ".org.br"),
        ("https://example.info/", "example.info", ".info"),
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
        ("https://example.io/", "example.io"),
        ("https://example.ai/", "example.ai"),
        ("https://example.app/", "example.app"),
        ("https://example.dev/", "example.dev"),
        ("https://www.example.med.br/", "example.med.br"),
        ("https://example.net/", "example.net"),
        ("https://example.co/", "example.co"),
        ("https://example.tech/", "example.tech"),
        ("https://example.com.br/", "example.com.br"),
        ("https://example.com/", "example.com"),
        ("https://example.net.br/", "example.net.br"),
        ("https://example.ind.br/", "example.ind.br"),
        ("https://example.art.br/", "example.art.br"),
        ("https://example.eco.br/", "example.eco.br"),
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
    "url", ["https://example.store/", "https://example.shop/", "https://example.me/"]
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


@pytest.fixture
def rotulo_aleatorio(monkeypatch):
    """Faz `nome_aleatorio` reprovar rótulos `example-*`, sem usar domínio registrado.

    A heurística em si (rótulos como `fveap`) é testada abaixo, direto sobre o nome; os
    testes de G4b só precisam do efeito combinado com o sufixo, e um host com nome sem
    sentido de verdade seria um domínio registrado. O rótulo `example-*` é o fictício
    aceito pela checagem de `tests/engenharia/test_dominios_reservados.py`.
    """
    original = guardrails_lead.nome_aleatorio
    monkeypatch.setattr(
        guardrails_lead,
        "nome_aleatorio",
        lambda nome: (
            "nome sintético sem sentido"
            if nome.startswith("example-")
            else original(nome)
        ),
    )


@pytest.mark.parametrize(
    ("nome", "aleatorio"),
    [
        ("fveap", True),
        ("qvxzk", True),
        ("qzx", True),
        ("vwp", True),
        ("example", False),
        ("loja", False),
    ],
)
def test_nome_aleatorio_reconhece_rotulos_sem_sentido(nome, aleatorio):
    assert bool(guardrails_lead.nome_aleatorio(nome)) is aleatorio


@pytest.mark.parametrize(
    ("rotulo", "sufixo"),
    [
        ("example-fveap", "org"),
        ("example-qvxzk", "org.br"),
        ("example-qzx", "site"),
        ("example-fveap", "store"),
        ("example-fveap", "com.br"),
    ],
)
def test_nome_aleatorio_sem_tld_risco_gera_hitl_nao_bloqueia(
    rotulo, sufixo, rotulo_aleatorio
):
    r = etapa1_offline(f"https://{rotulo}.{sufixo}/")
    d = decidir(dict(r))
    assert d["decisao"] == "HITL"
    assert "[G4b]" in d["motivos"]


@pytest.mark.parametrize(
    ("rotulo", "sufixo"),
    [
        ("example-fveap", "xyz"),
        ("example-fveap", "tk"),
        ("example-qzx", "top"),
        ("example-vwp", "icu"),
    ],
)
def test_nome_aleatorio_com_tld_risco_gera_bloqueio(rotulo, sufixo, rotulo_aleatorio):
    r = etapa1_offline(f"https://{rotulo}.{sufixo}/")
    d = decidir(dict(r))
    assert d["decisao"] == "BLOQUEADA"
    assert "[G4b]" in d["motivos"]


@pytest.mark.parametrize(
    "url",
    [
        "https://example.xyz/",
        "https://example.tk/",
        "https://example.top/",
        "https://example.icu/",
        "https://example.click/",
        "https://example.buzz/",
        "https://example.live/",
        "https://example.cfd/",
        "https://example.sbs/",
        "https://example.rest/",
        "https://example.monster/",
        "https://example.ong/",
        "https://example.ngo/",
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
        "ftp://example.com.br/",
        "https://banco:123@empresa.example/",
        "https://example.com.br:8080/",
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
        "https://xn--example-9qa.med.br/",
        "https://example-login.site/",
        "https://123example.med.br/",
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
            "https://www.example.org.br/projetos?utm_source=x",
            "https://example.org.br/",
            "https://www.example-1.med.br/",
            "https://www.example-2.med.br/",
        ],
        online=False,
    )
    assert [r["decisao"] for r in res] == [
        "APROVADA",
        "DUPLICADA",
        "APROVADA",
        "APROVADA",
    ]
    assert res[0]["url_limpa"] == "https://www.example.org.br/"
    assert "projetos" in res[0]["ajustes"]
    assert res[2]["dominio"] == "example-1.med.br"
    assert res[3]["dominio"] == "example-2.med.br"


@pytest.mark.parametrize("rotulo", ["example", "example-fveap"])
def test_mensagens_g4b_usam_terminologia_multi_nicho_para_tlds_de_risco(
    rotulo, rotulo_aleatorio
):
    r = etapa1_offline(f"https://{rotulo}.xyz/")
    msgs_g4b = [msg for _, g, msg in r["achados"] if g == "G4b"]
    assert msgs_g4b
    assert all("incompatível com loja" not in m for m in msgs_g4b)
    assert any("suspeita para site do lead" in m for m in msgs_g4b)


@pytest.mark.parametrize(
    "ruim",
    [
        "https://[marcador/",
        "marcador.example.com:abc",
        "https://marcador.example.com:65536",
        "https://marcador\u2100.example.com/",
        "https://example.com/?q=marcador\ud800",
    ],
    ids=["colchete", "porta", "limite", "normalizacao", "unicode"],
)
def test_issue_290_lote_preserva_os_outros_leads(ruim, monkeypatch, tmp_path):
    monkeypatch.setattr(guardrails_lead, "APROVACOES_ARQUIVO", tmp_path / "aprov.csv")
    monkeypatch.setattr(guardrails_lead, "EVIDENCIAS_ARQUIVO", tmp_path / "evid.csv")
    primeira, ultima = "https://example.com/", "https://example.org:443/"
    controle = processar([primeira, ultima])
    antes, recusada, depois = processar([primeira, ruim, ultima])
    assert [antes, depois] == controle
    assert antes["decisao"] == depois["decisao"] == "APROVADA"
    assert recusada["decisao"] == "BLOQUEADA"
    assert recusada["motivos"] == "[G2] URL malformada: não foi possível interpretar"
    assert recusada["dominio"] == recusada["url_limpa"] == ""
    if "\ud800" in ruim:
        assert recusada["url_bruta"] == "[URL omitida]"
