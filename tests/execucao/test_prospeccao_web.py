"""Rotas da ProspectingRun (#154): criar o plano, a prévia paginada e a seleção, por HTTP.

Banco SQLite e catálogo sintético reais; a `web` recebe só a fábrica da raiz de composição
(`ligar_prospeccao`). Cobre L-005 (matriz de erros), L-011 e L-012 (recusa sem efeito), L-041
(Workspace só do servidor), L-052 e L-068 (nenhum valor do pedido volta no erro).
"""

import json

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
WS = "beta"
CANDIDATOS = [identidade(n) for n in (1, 3, 4, 5, 6)]
SEGREDO = "valor-que-nao-pode-voltar-9f3a"


@pytest.fixture
def pastas(tmp_path):
    banco = tmp_path / "dados"
    catalogo = tmp_path / "catalogo"
    publicar_catalogo(catalogo)
    arm = ArmazenamentoSqlite.abrir(banco)
    preparar_workspace(arm, WS)
    arm.fechar()
    return banco, catalogo


@pytest.fixture
def cliente(tmp_path, pastas):
    banco, catalogo = pastas
    app = criar_app(
        tmp_path / "saida",
        dist=tmp_path / "sem-dist",
        prospeccao=ligar_prospeccao(banco, catalogo, WS),
    )
    with TestClient(app) as c:
        yield c


def _contagens(banco):
    arm = ArmazenamentoSqlite.abrir(banco)
    try:
        return {
            t: arm.tx.execute(f"SELECT count(*) FROM {t}").fetchone()[0]  # noqa: S608
            for t in (
                "prospecting_run",
                "prospecting_candidate",
                "investigation_run",
                "run_event",
            )
        }
    finally:
        arm.fechar()


def _criar(cliente, plano=None):
    r = cliente.post("/api/prospeccoes", json=PLANO if plano is None else plano)
    assert r.status_code == 201, r.text
    return r.json()


def _erro(r, status, codigo):
    assert r.status_code == status, r.text
    corpo = r.json()
    assert set(corpo) == {"detail"}
    assert corpo["detail"]["codigo"] == codigo
    assert corpo["detail"]["mensagem"]
    return corpo["detail"]


def test_criar_devolve_o_plano_congelado_e_o_hash(cliente):
    p = _criar(cliente)
    assert p["estado"] == "previa_pronta"
    assert p["plano"]["ufs"] == ["RJ"] and p["plano"]["meta"] == 10
    assert len(p["plano_sha256"]) == 64
    assert p["total"] == len(CANDIDATOS)
    assert p["total_ambiguos"] == 1
    assert "workspace_id" not in p
    assert cliente.get(f"/api/prospeccoes/{p['prospecting_run_id']}").json() == p


def test_o_plano_congelado_nao_muda_depois_de_criado(cliente):
    p = _criar(cliente)
    previa = cliente.get(f"/api/prospeccoes/{p['prospecting_run_id']}/previa").json()
    assert (
        cliente.get(f"/api/prospeccoes/{p['prospecting_run_id']}").json()["plano"]
        == p["plano"]
    )
    assert previa["plano_sha256"] == p["plano_sha256"]


def test_previa_paginada_e_idempotente(cliente):
    p = _criar(cliente)
    base = f"/api/prospeccoes/{p['prospecting_run_id']}/previa"
    vistos, apos = [], None
    while True:
        r = cliente.get(base, params={"tamanho": 2, **({"apos": apos} if apos else {})})
        assert r.status_code == 200
        pagina = r.json()
        assert (
            cliente.get(
                base, params={"tamanho": 2, **({"apos": apos} if apos else {})}
            ).json()
            == pagina
        )
        assert pagina["total"] == len(CANDIDATOS)
        vistos += [i["identidade"] for i in pagina["itens"]]
        apos = pagina["proximo"]
        if apos is None:
            break
    assert sorted(vistos) == sorted(CANDIDATOS) and len(set(vistos)) == len(vistos)


def test_selecao_persiste_e_cria_as_execucoes(cliente, pastas):
    p = _criar(cliente)
    antes = _contagens(pastas[0])
    r = cliente.post(
        f"/api/prospeccoes/{p['prospecting_run_id']}/selecao",
        json={
            "modo": "manual",
            "identidades": CANDIDATOS[:2],
            "confirmacao_orcamento": CONFIRMACAO,
        },
    )
    assert r.status_code == 201, r.text
    corpo = r.json()
    assert (
        sorted(corpo["identidades"]) == sorted(CANDIDATOS[:2])
        and corpo["criada"] is True
    )
    depois = _contagens(pastas[0])
    assert depois["investigation_run"] == antes["investigation_run"] + 2
    previa = cliente.get(
        f"/api/prospeccoes/{p['prospecting_run_id']}/previa", params={"tamanho": 10}
    ).json()
    assert previa["estado"] == "selecionada"
    marcados = {
        i["identidade"]: i["investigation_run_id"]
        for i in previa["itens"]
        if i["selecionado"]
    }
    assert marcados == {
        e["identidade"]: e["investigation_run_id"] for e in corpo["execucoes"]
    }
    # repetir o mesmo pedido: 200, nada novo
    r2 = cliente.post(
        f"/api/prospeccoes/{p['prospecting_run_id']}/selecao",
        json={
            "modo": "manual",
            "identidades": CANDIDATOS[:2],
            "confirmacao_orcamento": CONFIRMACAO,
        },
    )
    assert r2.status_code == 200 and r2.json()["criada"] is False
    assert _contagens(pastas[0]) == depois


def test_selecao_diferente_da_feita_e_conflito_sem_efeito(cliente, pastas):
    p = _criar(cliente)
    url = f"/api/prospeccoes/{p['prospecting_run_id']}/selecao"
    cliente.post(url, json={"modo": "automatica", "confirmacao_orcamento": CONFIRMACAO})
    antes = _contagens(pastas[0])
    r = cliente.post(
        url,
        json={
            "modo": "manual",
            "identidades": CANDIDATOS[:1],
            "confirmacao_orcamento": CONFIRMACAO,
        },
    )
    _erro(r, 409, "selecao_ja_feita")
    assert _contagens(pastas[0]) == antes


def test_duplicar_cria_nova_prospeccao_do_mesmo_plano(cliente):
    p = _criar(cliente)
    r = cliente.post(f"/api/prospeccoes/{p['prospecting_run_id']}/duplicar")
    assert r.status_code == 201
    d = r.json()
    assert d["prospecting_run_id"] != p["prospecting_run_id"]
    assert d["duplicada_de"] == p["prospecting_run_id"]
    assert d["plano_sha256"] == p["plano_sha256"] and d["estado"] == "previa_pronta"


@pytest.mark.parametrize(
    ("metodo", "caminho", "corpo", "status", "codigo"),
    [
        (
            "post",
            "/api/prospeccoes",
            {"ufs": ["RJ"], "meta": 10},
            422,
            "plano_invalido",
        ),
        ("post", "/api/prospeccoes", {**PLANO, "ufs": ["R"]}, 422, "plano_invalido"),
        ("post", "/api/prospeccoes", [1, 2], 422, "corpo_invalido"),
        ("post", "/api/prospeccoes", "texto", 422, "corpo_invalido"),
        ("get", "/api/prospeccoes/inexistente", None, 404, "prospeccao_inexistente"),
        (
            "get",
            "/api/prospeccoes/inexistente/previa",
            None,
            404,
            "prospeccao_inexistente",
        ),
        (
            "post",
            "/api/prospeccoes/inexistente/duplicar",
            None,
            404,
            "prospeccao_inexistente",
        ),
        (
            "post",
            "/api/prospeccoes/inexistente/selecao",
            {"modo": "automatica", "confirmacao_orcamento": CONFIRMACAO},
            404,
            "prospeccao_inexistente",
        ),
    ],
)
def test_matriz_de_erros_do_pedido(cliente, metodo, caminho, corpo, status, codigo):
    r = getattr(cliente, metodo)(caminho, **({} if corpo is None else {"json": corpo}))
    _erro(r, status, codigo)


@pytest.mark.parametrize(
    ("corpo", "status", "codigo"),
    [
        ({"modo": "automatica"}, 422, "orcamento_nao_confirmado"),
        (
            {
                "modo": "automatica",
                "confirmacao_orcamento": {"meta": 11, "orcamento": 100},
            },
            422,
            "orcamento_nao_confirmado",
        ),
        ({"modo": "x", "confirmacao_orcamento": CONFIRMACAO}, 422, "selecao_invalida"),
        ({"confirmacao_orcamento": CONFIRMACAO}, 422, "selecao_invalida"),
        (
            {"modo": "manual", "identidades": [], "confirmacao_orcamento": CONFIRMACAO},
            422,
            "selecao_invalida",
        ),
        (
            {
                "modo": "manual",
                "identidades": [SEGREDO],
                "confirmacao_orcamento": CONFIRMACAO,
            },
            422,
            "selecao_invalida",
        ),
        (
            {
                "modo": "manual",
                "identidades": [1],
                "confirmacao_orcamento": CONFIRMACAO,
            },
            422,
            "selecao_invalida",
        ),
        ({"modo": "automatica", "extra": SEGREDO}, 422, "corpo_invalido"),
        ({"modo": 5}, 422, "corpo_invalido"),
    ],
)
def test_matriz_de_erros_da_selecao_sem_efeito_e_sem_eco(
    cliente, pastas, corpo, status, codigo
):
    p = _criar(cliente)
    antes = _contagens(pastas[0])
    r = cliente.post(f"/api/prospeccoes/{p['prospecting_run_id']}/selecao", json=corpo)
    _erro(r, status, codigo)
    assert SEGREDO not in r.text
    assert _contagens(pastas[0]) == antes
    assert (
        cliente.get(f"/api/prospeccoes/{p['prospecting_run_id']}").json()["estado"]
        == "previa_pronta"
    )


@pytest.mark.parametrize(
    "params",
    [
        {"tamanho": 0},
        {"tamanho": 1001},
        {"tamanho": "abc"},
        {"apos": SEGREDO},
        {"apos": "x.y.z"},
    ],
)
def test_previa_recusa_pagina_e_cursor_ruins_sem_eco(cliente, params):
    p = _criar(cliente)
    r = cliente.get(f"/api/prospeccoes/{p['prospecting_run_id']}/previa", params=params)
    assert r.status_code == 422
    assert r.json()["detail"]["codigo"] in {"cursor_invalido", "corpo_invalido"}
    assert SEGREDO not in r.text


def test_plano_recusado_nao_ecoa_o_valor_nem_grava(cliente, pastas):
    antes = _contagens(pastas[0])
    r = cliente.post("/api/prospeccoes", json={**PLANO, "ufs": [SEGREDO]})
    _erro(r, 422, "plano_invalido")
    assert SEGREDO not in r.text
    r = cliente.post(
        "/api/prospeccoes",
        content=b"{" + SEGREDO.encode(),
        headers={"content-type": "application/json"},
    )
    _erro(r, 422, "corpo_invalido")
    assert SEGREDO not in r.text
    assert _contagens(pastas[0]) == antes


def test_sem_catalogo_publicado_e_fonte_indisponivel_sem_gravar(tmp_path):
    banco = tmp_path / "dados"
    arm = ArmazenamentoSqlite.abrir(banco)
    preparar_workspace(arm, WS)
    arm.fechar()
    app = criar_app(
        tmp_path / "saida",
        dist=tmp_path / "sem-dist",
        prospeccao=ligar_prospeccao(banco, tmp_path / "vazio", WS),
    )
    with TestClient(app) as c:
        r = c.post("/api/prospeccoes", json=PLANO)
    _erro(r, 503, "fonte_indisponivel")
    assert _contagens(banco)["prospecting_run"] == 0


def test_sem_prospeccao_ligada_a_api_responde_503(tmp_path):
    with TestClient(criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist")) as c:
        for r in (
            c.post("/api/prospeccoes", json=PLANO),
            c.get("/api/prospeccoes/x"),
            c.get("/api/prospeccoes/x/previa"),
            c.post("/api/prospeccoes/x/selecao", json={"modo": "automatica"}),
            c.post("/api/prospeccoes/x/duplicar"),
        ):
            _erro(r, 503, "prospeccao_indisponivel")


def test_workspace_vem_do_servidor_e_o_outro_nao_ve_a_prospeccao(tmp_path, pastas):
    banco, catalogo = pastas
    arm = ArmazenamentoSqlite.abrir(banco)
    preparar_workspace(arm, "outro")
    arm.fechar()
    dist = tmp_path / "sem-dist"
    with (
        TestClient(
            criar_app(
                tmp_path / "s1",
                dist=dist,
                prospeccao=ligar_prospeccao(banco, catalogo, WS),
            )
        ) as a,
        TestClient(
            criar_app(
                tmp_path / "s2",
                dist=dist,
                prospeccao=ligar_prospeccao(banco, catalogo, "outro"),
            )
        ) as b,
    ):
        p = a.post(
            "/api/prospeccoes", json=PLANO, headers={"X-Workspace": "outro"}
        ).json()
        rid = p["prospecting_run_id"]
        _erro(b.get(f"/api/prospeccoes/{rid}"), 404, "prospeccao_inexistente")
        _erro(b.get(f"/api/prospeccoes/{rid}/previa"), 404, "prospeccao_inexistente")
        _erro(b.post(f"/api/prospeccoes/{rid}/duplicar"), 404, "prospeccao_inexistente")
        _erro(
            b.post(
                f"/api/prospeccoes/{rid}/selecao",
                json={"modo": "automatica", "confirmacao_orcamento": CONFIRMACAO},
            ),
            404,
            "prospeccao_inexistente",
        )
        assert a.get(f"/api/prospeccoes/{rid}").status_code == 200


def test_rotas_novas_estao_no_openapi_sem_tirar_as_antigas(tmp_path):
    with TestClient(criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist")) as c:
        caminhos = c.get("/api/openapi.json").json()["paths"]
    for novo in (
        "/api/prospeccoes",
        "/api/prospeccoes/{prospecting_run_id}",
        "/api/prospeccoes/{prospecting_run_id}/previa",
        "/api/prospeccoes/{prospecting_run_id}/selecao",
        "/api/prospeccoes/{prospecting_run_id}/duplicar",
    ):
        assert novo in caminhos
    assert "/api/fila" in caminhos and "/api/status" in caminhos


def test_a_resposta_e_json_puro_sem_workspace(cliente):
    p = _criar(cliente)
    texto = json.dumps(
        cliente.get(f"/api/prospeccoes/{p['prospecting_run_id']}/previa").json()
    )
    assert "workspace" not in texto


def test_fabrica_fecha_a_conexao_mesmo_com_erro(pastas):
    banco, catalogo = pastas
    fabrica = ligar_prospeccao(banco, catalogo, WS)
    with pytest.raises(RuntimeError), fabrica():
        raise RuntimeError("falha qualquer")
    with fabrica() as porta:
        assert porta is not None
