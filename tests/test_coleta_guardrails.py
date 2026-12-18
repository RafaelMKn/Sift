"""Integração coleta + guardrails G1-G6 com buscador falso (sem rede)."""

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
        ["contato@loja.example", "https://loja-login.com.br/", "https://192.168.0.1/"],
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
            "https://www.gamerloja-exemplo.com.br/": {
                "status": 200,
                "evidencia_loja": True,
                "markdown": "x",
            }
        }
    )
    res = coletar(
        [
            "https://www.gamerloja-exemplo.com.br/",
            "https://gamerloja-exemplo.com.br/ofertas",
        ],
        b,
    )
    assert b.chamadas == ["https://www.gamerloja-exemplo.com.br/"]
    assert res[1]["status_coleta"] == "duplicada"


def test_acessa_url_limpa_sem_rastreio():
    b = Busca(
        {
            "https://www.gamerloja-exemplo.com.br/": {
                "status": 200,
                "evidencia_loja": True,
                "markdown": "x",
            }
        }
    )
    res = coletar(["HTTPS://WWW.GAMERLOJA-EXEMPLO.COM.BR/?utm_source=google"], b)
    assert b.chamadas == ["https://www.gamerloja-exemplo.com.br/"]
    assert res[0]["status_coleta"] == "ok"
    assert (
        res[0]["url_bruta"] == "HTTPS://WWW.GAMERLOJA-EXEMPLO.COM.BR/?utm_source=google"
    )


def test_redirecionamento_para_outro_dominio_nao_e_evidencia():
    b = Busca(
        {
            "https://www.sapatos-exemplo.com/": {
                "status": 200,
                "url_final": "https://www.fveap.org/",
                "evidencia_loja": True,
                "markdown": "x",
            }
        }
    )
    res = coletar(["https://www.sapatos-exemplo.com/"], b)
    assert res[0]["status_coleta"] == "redirecionada_outro_dominio"
    assert res[0]["evidencia"] is None


def test_404_interno_recupera_pela_raiz():
    b = Busca(
        {
            "https://www.modafarm-exemplo.com.br/": {
                "status": 200,
                "evidencia_loja": True,
                "markdown": "loja",
            }
        }
    )
    res = coletar(["https://www.modafarm-exemplo.com.br/black-friday"], b)
    assert res[0]["status_coleta"] == "recuperada_pela_raiz"
    assert res[0]["evidencia"]["fonte"] == "https://www.modafarm-exemplo.com.br/"
    assert [t["status"] for t in res[0]["tentativas"]] == [404, 200]


def test_404_na_raiz_e_no_caminho_fica_inconclusiva():
    res = coletar(["https://www.loja.com.br/x"], Busca({}))
    assert res[0]["status_coleta"] == "inconclusiva"
    assert len(res[0]["tentativas"]) == 2
