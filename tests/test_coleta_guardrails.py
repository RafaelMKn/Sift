"""Integração coleta + guardrails G1-G6 com buscador falso (sem rede)."""

from raio_x import cli
from raio_x.arquivos import ler_json_resultado
from raio_x.coleta import coletar


class Busca:
    def __init__(self, respostas):
        self.respostas, self.chamadas = respostas, []

    def __call__(self, url):
        self.chamadas.append(url)
        r = {"status": 404, "url_final": url, "evidencia_loja": False, "markdown": ""}
        r.update(self.respostas.get(url, {}))
        return r


def test_bloqueada_e_revisar_nao_sao_acessadas():
    b = Busca({})
    res = coletar(
        [
            "contato@loja.example",
            "https://example-login.com.br/",
            "https://192.168.0.1/",
        ],
        b,
    )
    assert b.chamadas == []
    assert [r["status_coleta"] for r in res] == [
        "nao_acessada",
        "aguardando_revisao",
        "nao_acessada",
    ]


def test_duplicata_nao_e_acessada_de_novo():
    b = Busca(
        {
            "https://www.example-gamerloja.com.br/": {
                "status": 200,
                "evidencia_loja": True,
                "markdown": "x",
            }
        }
    )
    res = coletar(
        [
            "https://www.example-gamerloja.com.br/",
            "https://example-gamerloja.com.br/ofertas",
        ],
        b,
    )
    assert b.chamadas == ["https://www.example-gamerloja.com.br/"]
    assert res[1]["status_coleta"] == "duplicada"


def test_acessa_url_limpa_sem_rastreio():
    b = Busca(
        {
            "https://www.example-gamerloja.com.br/": {
                "status": 200,
                "evidencia_loja": True,
                "markdown": "x",
            }
        }
    )
    res = coletar(["HTTPS://WWW.EXAMPLE-GAMERLOJA.COM.BR/?utm_source=google"], b)
    assert b.chamadas == ["https://www.example-gamerloja.com.br/"]
    assert res[0]["status_coleta"] == "ok"
    assert (
        res[0]["url_bruta"] == "HTTPS://WWW.EXAMPLE-GAMERLOJA.COM.BR/?utm_source=google"
    )


def test_redirecionamento_para_outro_dominio_nao_e_evidencia():
    b = Busca(
        {
            "https://www.example-sapatos.com/": {
                "status": 200,
                "url_final": "https://www.example-outro.org/",
                "evidencia_loja": True,
                "markdown": "x",
            }
        }
    )
    res = coletar(["https://www.example-sapatos.com/"], b)
    assert res[0]["status_coleta"] == "redirecionada_outro_dominio"
    assert res[0]["evidencia"] is None


def test_404_interno_recupera_pela_raiz():
    b = Busca(
        {
            "https://www.example-modafarm.com.br/": {
                "status": 200,
                "evidencia_loja": True,
                "markdown": "loja",
            }
        }
    )
    res = coletar(["https://www.example-modafarm.com.br/black-friday"], b)
    assert res[0]["status_coleta"] == "recuperada_pela_raiz"
    assert res[0]["evidencia"]["fonte"] == "https://www.example-modafarm.com.br/"
    assert [t["status"] for t in res[0]["tentativas"]] == [404, 200]


def test_404_na_raiz_e_no_caminho_fica_inconclusiva():
    res = coletar(["https://www.example.com.br/x"], Busca({}))
    assert res[0]["status_coleta"] == "inconclusiva"
    assert len(res[0]["tentativas"]) == 2


def test_issue_280_comando_coletar_nao_para_na_linha_malformada(tmp_path, monkeypatch):
    primeira = "https://www.example-gamerloja.com.br/"
    terceira = "https://www.example-sapatos.com/"
    pagina = {"status": 200, "evidencia_loja": True, "markdown": "loja"}
    busca = Busca({primeira: pagina, terceira: pagina})

    class BuscadorFalso:
        def __enter__(self):
            return busca

        def __exit__(self, *args):
            return False

    monkeypatch.setattr("raio_x.site.conector.BuscadorSite", BuscadorFalso)
    entrada = tmp_path / "entrada.csv"
    entrada.write_text(
        f"id,url_bruta\n1,{primeira}\n2,https://[::1/x\n3,{terceira}\n",
        encoding="utf-8",
    )

    assert cli.main(["coletar", str(entrada), str(tmp_path / "saida")]) == 0

    registros = ler_json_resultado(tmp_path / "saida" / "resultado.json")
    assert [r["status_coleta"] for r in registros] == ["ok", "nao_acessada", "ok"]
    assert registros[1]["url_bruta"] == "https://[::1/x"
    assert busca.chamadas == [primeira, terceira]
