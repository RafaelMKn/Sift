"""Regra do spec: página interna com HTTP 404 (.scratch/coleta-de-urls/spec.md).

`buscar(url)` é injetado e devolve {"status": int, "url_final": str, "evidencia_loja": bool}.
"""

from raio_x.coleta import recuperar_404


class BuscaFalsa:
    def __init__(self, respostas):
        self.respostas = respostas
        self.chamadas = []

    def __call__(self, url):
        self.chamadas.append(url)
        r = {"status": 404, "url_final": url, "evidencia_loja": False}
        r.update(self.respostas.get(url, {}))
        return r


def test_404_em_loja_propria_tenta_a_raiz_uma_vez():
    buscar = BuscaFalsa(
        {
            "https://www.example-modafarm.com.br/": {
                "status": 200,
                "evidencia_loja": True,
            }
        }
    )
    r = recuperar_404("https://www.example-modafarm.com.br/black-friday", buscar)
    assert buscar.chamadas == ["https://www.example-modafarm.com.br/"]
    assert r["fonte"] == "https://www.example-modafarm.com.br/"
    assert r["inconclusiva"] is False


def test_raiz_com_200_sem_evidencia_de_loja_nao_basta():
    buscar = BuscaFalsa(
        {"https://www.example.com.br/": {"status": 200, "evidencia_loja": False}}
    )
    r = recuperar_404("https://www.example.com.br/x", buscar)
    assert r["fonte"] is None
    assert r["inconclusiva"] is True


def test_caminho_e_raiz_404_registra_os_dois_resultados_e_fica_inconclusiva():
    buscar = BuscaFalsa({})
    r = recuperar_404("https://www.example.com.br/x", buscar)
    assert r["tentativas"] == [
        {"url": "https://www.example.com.br/x", "status": 404},
        {"url": "https://www.example.com.br/", "status": 404},
    ]
    assert r["inconclusiva"] is True


def test_rede_social_nao_tenta_a_raiz():
    buscar = BuscaFalsa({})
    r = recuperar_404("https://www.instagram.com/loja/post-removido", buscar)
    assert buscar.chamadas == []
    assert r["tentativas"] == [
        {"url": "https://www.instagram.com/loja/post-removido", "status": 404}
    ]


def test_marketplace_nao_tenta_a_raiz():
    buscar = BuscaFalsa({})
    recuperar_404("https://www.mercadolivre.com.br/anuncio-removido", buscar)
    assert buscar.chamadas == []


def test_tentativa_da_raiz_aplica_verificacao_de_redirecionamento_para_outro_dominio():
    # Caso example-sapatos.com -> example-outro.org: redirecionar para outro domínio não é evidência da loja.
    buscar = BuscaFalsa(
        {
            "https://www.example-sapatos.com/": {
                "status": 200,
                "url_final": "https://www.example-outro.org/",
                "evidencia_loja": True,
            }
        }
    )
    r = recuperar_404("https://www.example-sapatos.com/x", buscar)
    assert r["fonte"] is None
    assert r["inconclusiva"] is True
