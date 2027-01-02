"""O conector entrega à análise o formato de resposta da coleta (#171): nada a jusante muda.

O formato é o do Crawl4AI, retirado na parte 5 da #38: a referência abaixo o fixa em cinco campos.
"""

import httpx
import pytest
from site_conector import CNPJ, ambiente, html, site_completo
from transporte_falso import pagina

from raio_x.arquivos import ler_json_resultado
from raio_x.coleta import coletar_linha
from raio_x.contatos import extrair_contatos
from raio_x.pipeline import coletar_csv, verificar_pasta
from raio_x.site.conector import BuscadorSite

BASE = "https://example.com.br"
URL = f"{BASE}/"
CHAVES_DE_HOJE = {"status", "url_final", "evidencia_loja", "markdown", "erro"}


def item(url: str = URL) -> dict[str, object]:
    return {
        "id": 1,
        "url_bruta": url,
        "url_limpa": url,
        "decisao": "APROVADA",
        "motivos": "",
        "tipo": "site",
    }


def resposta_de_referencia(url: str, texto: str) -> dict[str, object]:
    """Resposta no formato fixado de hoje: os cinco campos, sem os extras do conector."""
    return {
        "status": 200,
        "url_final": url,
        "evidencia_loja": True,
        "markdown": texto,
        "erro": "",
    }


def formato(valor: object) -> object:
    """Chaves e tipos, em qualquer nível: o formato, sem os valores."""
    if isinstance(valor, dict):
        return {k: formato(v) for k, v in valor.items() if k != "coletado_em"}
    if isinstance(valor, list):
        return [formato(v) for v in valor]
    return type(valor).__name__


def test_a_resposta_tem_as_chaves_e_os_tipos_que_a_coleta_le_hoje():
    resposta = ambiente(site_completo(BASE)).buscador()(URL)
    referencia = resposta_de_referencia(URL, resposta["markdown"])

    assert set(resposta) >= CHAVES_DE_HOJE
    assert {k: type(resposta[k]) for k in referencia} == {
        k: type(v) for k, v in referencia.items()
    }
    assert resposta["status"] == 200 and resposta["url_final"] == URL
    assert resposta["evidencia_loja"] is True and resposta["erro"] == ""


def test_o_registro_da_coleta_tem_os_mesmos_campos_de_hoje():
    amb = ambiente(site_completo(BASE))
    pelo_site = coletar_linha(item(), amb.buscador())
    texto = pelo_site["evidencia"]["markdown"]
    pela_referencia = coletar_linha(
        item(), lambda url: resposta_de_referencia(url, texto)
    )

    assert pelo_site["status_coleta"] == pela_referencia["status_coleta"] == "ok"
    # O único campo a mais é o das páginas além da inicial (#586), que a referência
    # não traz.
    extras = pelo_site["evidencia"].pop("paginas")
    assert [p["fonte"] for p in extras] == [
        f"{BASE}/{p}" for p in ("sobre", "servicos", "contato", "agendamento")
    ]
    assert formato(pelo_site) == formato(pela_referencia)
    assert pelo_site["evidencia"]["fonte"] == URL


def test_o_markdown_e_o_da_inicial_e_as_prioritarias_ficam_em_paginas():
    resposta = ambiente(site_completo(BASE)).buscador()(URL)

    assert resposta["markdown"].splitlines()[0] == "# Clínica Teste"
    assert "Fonte:" not in resposta["markdown"]
    por_url = {p["url"]: p for p in resposta["paginas"]}
    assert list(por_url) == [URL] + [
        f"{BASE}/{p}" for p in ("sobre", "servicos", "contato", "agendamento")
    ]
    assert "- Fisioterapia" in por_url[f"{BASE}/servicos"]["markdown"]
    assert (
        "[contato@clinica.example](mailto:contato@clinica.example)"
        in por_url[f"{BASE}/contato"]["markdown"]
    )


def test_os_contatos_validos_saem_do_markdown_sem_ia():
    texto = ambiente(site_completo(BASE)).buscador()(f"{BASE}/contato")["markdown"]
    contatos = extrair_contatos(texto)

    assert [t["e164"] for t in contatos["telefones"]] == ["552133334444"]
    assert [e["email"] for e in contatos["emails"]] == ["contato@clinica.example"]


def test_pagina_inexistente_volta_404_e_a_coleta_recupera_pela_raiz():
    rotas = site_completo(BASE)
    amb = ambiente(rotas)
    registro = coletar_linha(item(f"{BASE}/pagina-que-nao-existe"), amb.buscador())

    assert registro["status_coleta"] == "recuperada_pela_raiz"
    assert [t["status"] for t in registro["tentativas"]] == [404, 200]
    assert registro["evidencia"]["fonte"] == URL


def test_a_recuperacao_pela_raiz_respeita_o_ritmo_do_dominio():
    amb = ambiente(site_completo(BASE))
    coletar_linha(item(f"{BASE}/pagina-que-nao-existe"), amb.buscador())
    inicios = [t for t, u in amb.servidor.pedidos if not u.endswith("robots.txt")]
    assert all(b - a >= 1.0 for a, b in zip(inicios, inicios[1:], strict=False))


@pytest.mark.parametrize(
    ("status", "esperado"),
    [(403, "inconclusiva"), (500, "inconclusiva"), (404, "inconclusiva")],
)
def test_resposta_sem_conteudo_fica_inconclusiva_com_o_status(status, esperado):
    rotas = {URL: httpx.Response(status, content=b"")}
    registro = coletar_linha(item(), ambiente(rotas).buscador())
    assert registro["status_coleta"] == esperado
    assert registro["tentativas"][0]["status"] == status


def test_pagina_proibida_pelo_robots_vira_pendencia_com_o_motivo():
    rotas = site_completo(BASE) | {
        f"{BASE}/robots.txt": pagina(b"User-agent: *\nDisallow: /\n")
    }
    registro = coletar_linha(item(), ambiente(rotas).buscador())
    assert registro["status_coleta"] == "inconclusiva"
    assert registro["pendencia"].startswith("robots_proibe")


def test_pagina_pequena_demais_nao_vira_evidencia_de_loja():
    rotas = {URL: pagina(html("<h1>Em breve</h1>"))}
    resposta = ambiente(rotas).buscador()(URL)
    assert resposta["status"] == 200 and resposta["evidencia_loja"] is False


def test_pagina_de_bloqueio_nao_vira_evidencia_de_loja():
    rotas = {URL: pagina(html("<h1>Access denied</h1><p>" + "texto " * 80 + "</p>"))}
    assert ambiente(rotas).buscador()(URL)["evidencia_loja"] is False


def test_conteudo_que_nao_e_html_nao_vira_evidencia():
    rotas = {URL: pagina(b"%PDF-1.4", **{"content-type": "application/pdf"})}
    resposta = ambiente(rotas).buscador()(URL)
    assert (
        resposta["erro"] == "conteudo_nao_html" and resposta["evidencia_loja"] is False
    )


def test_html_em_latin1_e_lido_pelo_charset_do_cabecalho():
    corpo = html(
        "<h1>Atenção</h1><p>" + "frase longa com acentuação. " * 20 + "</p>"
    ).decode("utf-8")
    rotas = {
        URL: pagina(
            corpo.encode("latin-1"), **{"content-type": "text/html; charset=iso-8859-1"}
        )
    }
    assert "Atenção" in ambiente(rotas).buscador()(URL)["markdown"]


# ------------------------------------------------------------- pela pipeline inteira
def test_a_pipeline_coleta_e_verifica_com_o_conector(tmp_path):
    entrada = tmp_path / "entrada.csv"
    entrada.write_text(f"id,url_bruta\n7,{URL}\n", encoding="utf-8")
    saida = tmp_path / "saida"
    chamadas: list[dict[str, object]] = []

    def verificar(entrada_ia):
        chamadas.append(entrada_ia)
        return {
            "tipo_negocio": "clinica",
            "identidade": {"e_loja_do_lead": True, "motivo": "ok", "trechos": []},
            "conteudo_hostil": {"detectado": False, "trechos": []},
            "consistencia": {"divergencias": []},
            "dimensoes": {
                d: {"aprovada": False, "motivo": "teste", "evidencias": []}
                for d in ("comercial", "cs", "suporte", "risco")
            },
            "pendencias": [],
            "hil": False,
            "erro": None,
            "id": entrada_ia["id"],
            "url_bruta": entrada_ia["url_bruta"],
            "fonte": entrada_ia["fonte"],
        }

    with ambiente(site_completo(BASE)).buscador() as buscador:
        coletar_csv(entrada, saida, buscador)
    verificar_pasta(saida, verificar)

    registro = ler_json_resultado(saida / "resultado.json")[0]
    assert registro["coleta"]["status_coleta"] == "ok"
    assert registro["coleta"]["evidencia"]["arquivo"] == "md/007.md"
    (chamada,) = chamadas
    assert (
        "Fisioterapia" not in chamada["markdown"]
    )  # só existe em /servicos, outra fonte.
    assert chamada["fonte"] == URL
    assert chamada["guardrails_crawl"]["cnpjs_validos"] == [CNPJ]


def test_buscador_novo_site_fecha_o_transporte_do_anterior():
    rotas = site_completo(BASE) | site_completo("https://example.org")
    buscador = ambiente(rotas).buscador()
    assert isinstance(buscador, BuscadorSite)
    with buscador:
        buscador(URL)
        primeiro = buscador._atual
        buscador("https://example.org/")
        assert buscador._atual is not primeiro
    assert buscador._atual is None
