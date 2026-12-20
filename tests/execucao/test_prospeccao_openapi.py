"""O OpenAPI das rotas de prospecção (#154) descreve as respostas que elas dão de verdade (L-095).

Cada resposta obtida por TestClient é confrontada com os códigos e o schema da operação em
`app.openapi()`: o código tem de estar declarado, o corpo tem de validar contra o schema, e todo
código declarado tem de ser exercitado (nada de código declarado que a rota nunca devolve).
"""

import jsonschema
import pytest
from fastapi.testclient import TestClient
from prospeccao_sintetica import (
    CONFIRMACAO,
    PLANO,
    identidade,
    preparar_workspace,
    publicar_catalogo,
)

from raio_x.cli import ligar_prospeccao
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao
CRIAR = {"plano": PLANO, "confirmacao_orcamento": CONFIRMACAO}
CANDIDATOS = [identidade(n) for n in (1, 3, 4, 5, 6)]
PREFIXO = "/api/prospeccoes"


class Observador:
    """Confere cada resposta contra o OpenAPI e guarda os códigos vistos por operação."""

    def __init__(self, spec: dict) -> None:
        self.spec = spec
        self.vistos: dict[tuple[str, str], set[str]] = {}

    def conferir(self, resposta, metodo: str, modelo: str):
        operacao = self.spec["paths"][modelo][metodo]
        codigo = str(resposta.status_code)
        assert codigo in operacao["responses"], (
            f"{metodo.upper()} {modelo} devolveu {codigo}, que o OpenAPI não declara: "
            f"{sorted(operacao['responses'])}"
        )
        conteudo = operacao["responses"][codigo].get("content", {})
        assert "application/json" in conteudo, (
            f"{metodo} {modelo} {codigo} sem corpo declarado"
        )
        esquema = {
            **conteudo["application/json"]["schema"],
            "components": self.spec["components"],
        }
        jsonschema.validate(resposta.json(), esquema)
        self.vistos.setdefault((metodo, modelo), set()).add(codigo)
        return resposta


@pytest.fixture
def mundo(tmp_path):
    banco = tmp_path / "dados"
    catalogo = tmp_path / "catalogo"
    publicar_catalogo(catalogo)
    arm = ArmazenamentoSqlite.abrir(banco)
    preparar_workspace(arm, "beta")
    arm.fechar()
    pronto = criar_app(
        tmp_path / "saida",
        dist=tmp_path / "sem-dist",
        prospeccao=ligar_prospeccao(banco, catalogo, "beta"),
    )
    sem_config = criar_app(tmp_path / "saida2", dist=tmp_path / "sem-dist")
    sem_catalogo = criar_app(
        tmp_path / "saida3",
        dist=tmp_path / "sem-dist",
        prospeccao=ligar_prospeccao(banco, tmp_path / "vazio", "beta"),
    )
    spec = pronto.openapi()
    with (
        TestClient(pronto) as c,
        TestClient(sem_config) as s,
        TestClient(sem_catalogo) as f,
    ):
        yield Observador(spec), c, s, f


def test_toda_resposta_das_rotas_de_prospeccao_esta_declarada_e_confere_com_o_schema(
    mundo,
):
    o, c, sem_config, sem_catalogo = mundo
    base, id_, previa, selecao, duplicar = (
        PREFIXO,
        PREFIXO + "/{prospecting_run_id}",
        PREFIXO + "/{prospecting_run_id}/previa",
        PREFIXO + "/{prospecting_run_id}/selecao",
        PREFIXO + "/{prospecting_run_id}/duplicar",
    )
    # criar: 201, e os 422 e 503 que a rota realmente dá
    p = o.conferir(c.post(PREFIXO, json=CRIAR), "post", base)
    assert p.status_code == 201
    run = p.json()["prospecting_run_id"]
    for corpo, codigo in (
        (
            {
                "plano": {"ufs": ["rj"], "meta": 10, "orcamento": 100},
                "confirmacao_orcamento": CONFIRMACAO,
            },
            "plano_invalido",
        ),
        ({"plano": PLANO}, "orcamento_nao_confirmado"),
        (
            {"plano": PLANO, "confirmacao_orcamento": CONFIRMACAO, "x": 1},
            "corpo_invalido",
        ),
    ):
        r = o.conferir(c.post(PREFIXO, json=corpo), "post", base)
        assert (r.status_code, r.json()["detail"]["codigo"]) == (422, codigo)
    r = o.conferir(sem_config.post(PREFIXO, json=CRIAR), "post", base)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (
        503,
        "prospeccao_indisponivel",
    )
    r = o.conferir(sem_catalogo.post(PREFIXO, json=CRIAR), "post", base)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (503, "fonte_indisponivel")

    # obter e prévia
    assert o.conferir(c.get(f"{PREFIXO}/{run}"), "get", id_).status_code == 200
    assert o.conferir(c.get(f"{PREFIXO}/nao-existe"), "get", id_).status_code == 404
    pg = o.conferir(
        c.get(f"{PREFIXO}/{run}/previa", params={"tamanho": 2}), "get", previa
    )
    assert pg.status_code == 200 and pg.json()["proximo"]
    r = o.conferir(
        c.get(f"{PREFIXO}/{run}/previa", params={"tamanho": 0}), "get", previa
    )
    assert (r.status_code, r.json()["detail"]["codigo"]) == (422, "cursor_invalido")
    r = o.conferir(
        c.get(f"{PREFIXO}/{run}/previa", params={"tamanho": "x"}), "get", previa
    )
    assert (r.status_code, r.json()["detail"]["codigo"]) == (422, "corpo_invalido")
    assert (
        o.conferir(c.get(f"{PREFIXO}/nao-existe/previa"), "get", previa).status_code
        == 404
    )

    # selecionar: 201 na primeira, 200 na repetição igual, 409 na diferente, 422 e 404
    url = f"{PREFIXO}/{run}/selecao"
    pedido = {"modo": "manual", "identidades": CANDIDATOS[:2]}
    r = o.conferir(
        c.post(url, json={"modo": "manual", "identidades": []}), "post", selecao
    )
    assert (r.status_code, r.json()["detail"]["codigo"]) == (422, "selecao_invalida")
    r = o.conferir(c.post(url, json={"modo": 1, "identidades": "x"}), "post", selecao)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (422, "corpo_invalido")
    primeira = o.conferir(c.post(url, json=pedido), "post", selecao)
    assert (primeira.status_code, primeira.json()["criada"]) == (201, True)
    repetida = o.conferir(c.post(url, json=pedido), "post", selecao)
    assert (repetida.status_code, repetida.json()["criada"]) == (200, False)
    r = o.conferir(c.post(url, json={"modo": "automatica"}), "post", selecao)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (409, "selecao_ja_feita")
    r = o.conferir(
        c.post(f"{PREFIXO}/nao-existe/selecao", json=pedido), "post", selecao
    )
    assert (r.status_code, r.json()["detail"]["codigo"]) == (
        404,
        "prospeccao_inexistente",
    )

    # duplicar
    url = f"{PREFIXO}/{run}/duplicar"
    r = o.conferir(
        c.post(url, json={"confirmacao_orcamento": CONFIRMACAO}), "post", duplicar
    )
    assert r.status_code == 201
    r = o.conferir(c.post(url), "post", duplicar)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (
        422,
        "orcamento_nao_confirmado",
    )
    r = o.conferir(
        c.post(
            f"{PREFIXO}/nao-existe/duplicar",
            json={"confirmacao_orcamento": CONFIRMACAO},
        ),
        "post",
        duplicar,
    )
    assert r.status_code == 404

    # sem catálogo configurado, cada rota responde o 503 que declara
    base_url = f"{PREFIXO}/qualquer"
    for metodo, caminho, modelo, corpo in [
        ("get", base_url, id_, None),
        ("get", f"{base_url}/previa", previa, None),
        ("post", f"{base_url}/selecao", selecao, pedido),
        (
            "post",
            f"{base_url}/duplicar",
            duplicar,
            {"confirmacao_orcamento": CONFIRMACAO},
        ),
    ]:
        r = o.conferir(
            getattr(sem_config, metodo)(caminho, **({"json": corpo} if corpo else {})),
            metodo,
            modelo,
        )
        assert (r.status_code, r.json()["detail"]["codigo"]) == (
            503,
            "prospeccao_indisponivel",
        )

    # o contrário também vale: nenhum código declarado fica sem ser exercitado
    for (metodo, modelo), vistos in o.vistos.items():
        declarados = set(o.spec["paths"][modelo][metodo]["responses"])
        assert declarados == vistos, (metodo, modelo, declarados ^ vistos)


def test_o_422_declarado_nao_e_a_lista_de_validacao_do_fastapi(mundo):
    o, *_ = mundo
    for modelo, caminhos in o.spec["paths"].items():
        if not modelo.startswith(PREFIXO):
            continue
        for metodo, operacao in caminhos.items():
            if (metodo, modelo) == ("get", f"{PREFIXO}/{{prospecting_run_id}}"):
                # a rota só responde 200, 404 e 503: não declara 422
                assert "422" not in operacao["responses"]
                continue
            esquema = operacao["responses"]["422"]["content"]["application/json"][
                "schema"
            ]
            assert "HTTPValidationError" not in str(esquema), (metodo, modelo)
