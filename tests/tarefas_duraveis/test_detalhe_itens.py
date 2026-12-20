"""Critério 2 da #211: `GET /api/tarefas/{id}/itens`, paginado, sem `resultado_parcial`, com filtro de estado."""

import pytest

pytest.importorskip("fastapi")
from apoio import URL_A, WS, Buscador, ligar  # noqa: E402
from apoio_detalhe import MARCADOR, portas, semear, todos_os_estados  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.db.sqlite import ArmazenamentoSqlite  # noqa: E402
from raio_x.erros import ExecucaoInvalida  # noqa: E402
from raio_x.execucao.modelo import ESTADOS_DO_ITEM  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402
from raio_x.web.tarefas_detalhe import EstadoDoItem  # noqa: E402

from test_pipeline import VerificadorFalso  # noqa: E402

CAMPOS = {
    "acao",
    "recurso",
    "escopo",
    "estado",
    "tentativas",
    "limite_tentativas",
    "criado_em",
    "atualizado_em",
}


@pytest.fixture
def cliente(tmp_path):
    tarefas = Tarefas(
        tmp_path / "saida",
        fabrica_buscador=Buscador(),
        verificar_fn=VerificadorFalso(),
        execucao=ligar(tmp_path),
    )
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)
    with TestClient(app) as c:
        yield c


def _itens(cliente, id_, **params):
    return cliente.get(f"/api/tarefas/{id_}/itens", params=params)


def _todos(cliente, id_, limite, **params):
    """Todas as páginas, seguindo `proximo`; devolve a lista de itens e a de páginas."""
    itens, paginas, depois = [], [], 0
    while True:
        r = _itens(cliente, id_, depois=depois, limite=limite, **params)
        assert r.status_code == 200, r.text
        paginas.append(r.json())
        itens += r.json()["itens"]
        depois = r.json()["proximo"]
        if depois is None:
            return itens, paginas


def test_o_enum_do_estado_e_o_do_banco():
    assert set(EstadoDoItem.__value__.__args__) == set(ESTADOS_DO_ITEM)


def test_itens_so_com_os_campos_do_contrato_e_sem_resultado_parcial(cliente, tmp_path):
    semear(tmp_path, "run-a", todos_os_estados())
    resposta = _itens(cliente, "run-a")
    assert resposta.status_code == 200, resposta.text
    itens = resposta.json()["itens"]
    assert len(itens) == 8  # o preparar e os sete
    assert all(set(i) == CAMPOS for i in itens)
    assert MARCADOR not in resposta.text  # o resultado_parcial gravado nunca sai
    assert not {"dono", "lease_expira_em", "checkpoint", "resultado_parcial"} & set(
        itens[0]
    )
    assert itens[0]["acao"] == "preparar" and itens[0]["recurso"] == "lote"
    assert resposta.json()["proximo"] is None


def test_item_de_outra_execucao_nunca_aparece(cliente, tmp_path):
    semear(tmp_path, "run-a", todos_os_estados("https://example-a.com.br/"))
    semear(tmp_path, "run-b", todos_os_estados("https://example-b.com.br/")[:3])
    a = _itens(cliente, "run-a").json()["itens"]
    b = _itens(cliente, "run-b").json()["itens"]
    assert len(a) == 8 and len(b) == 4
    assert all("example-b" not in i["recurso"] for i in a)
    assert all("example-a" not in i["recurso"] for i in b)
    for estado in ESTADOS_DO_ITEM:
        filtrados = _itens(cliente, "run-b", estado=estado).json()["itens"]
        assert all(i["estado"] == estado for i in filtrados)
        assert all("example-a" not in i["recurso"] for i in filtrados)


@pytest.mark.parametrize("estado", ESTADOS_DO_ITEM)
def test_filtro_por_estado_devolve_so_aquele_estado_e_todos_eles(
    cliente, tmp_path, estado
):
    semear(tmp_path, "run-a", todos_os_estados())
    todos = _itens(cliente, "run-a").json()["itens"]
    esperados = [i for i in todos if i["estado"] == estado]
    assert esperados, "o cenário tem de ter itens nos cinco estados"
    resposta = _itens(cliente, "run-a", estado=estado)
    assert resposta.status_code == 200
    assert resposta.json()["itens"] == esperados


@pytest.mark.parametrize(
    "estado", ["abortado", "PENDENTE", "", " concluido", "pendente,falhou"]
)
def test_estado_fora_da_lista_e_422(cliente, tmp_path, estado):
    semear(tmp_path, "run-a", todos_os_estados())
    resposta = _itens(cliente, "run-a", estado=estado)
    assert resposta.status_code == 422, resposta.text
    assert "detail" in resposta.json()


def test_paginas_pelo_cursor_juntas_sao_a_lista_inteira_na_ordem_de_criacao(
    cliente, tmp_path
):
    semear(tmp_path, "run-a", todos_os_estados())
    todos = _itens(cliente, "run-a").json()["itens"]
    for limite in (1, 2, 3, 7):
        itens, paginas = _todos(cliente, "run-a", limite)
        assert itens == todos, limite
        assert all(len(p["itens"]) <= limite for p in paginas)
        assert paginas[-1]["proximo"] is None
        assert all(p["proximo"] is not None for p in paginas[:-1])
    # Ordem de criação: o preparar primeiro, depois as coletas e só então a verificação.
    assert [i["acao"] for i in todos] == ["preparar", *["coletar"] * 6, "verificar"]


def test_limite_exato_nao_inventa_pagina_a_mais(cliente, tmp_path):
    semear(tmp_path, "run-a", todos_os_estados())
    total = len(_itens(cliente, "run-a").json()["itens"])
    cheia = _itens(cliente, "run-a", limite=total).json()
    assert len(cheia["itens"]) == total and cheia["proximo"] is None
    quase = _itens(cliente, "run-a", limite=total - 1).json()
    assert len(quase["itens"]) == total - 1 and quase["proximo"] is not None
    resto = _itens(cliente, "run-a", depois=quase["proximo"]).json()
    assert len(resto["itens"]) == 1 and resto["proximo"] is None


def test_paginas_do_filtro_tambem_percorrem_tudo(cliente, tmp_path):
    semear(tmp_path, "run-a", todos_os_estados())
    completo = _itens(cliente, "run-a", estado="pendente").json()["itens"]
    assert len(completo) == 2
    itens, paginas = _todos(cliente, "run-a", 1, estado="pendente")
    assert itens == completo and len(paginas) == 2


def test_cursor_estavel_quando_itens_mudam_de_estado_ou_entram_no_meio(
    cliente, tmp_path
):
    semear(tmp_path, "run-a", todos_os_estados())
    original = _itens(cliente, "run-a").json()["itens"]
    primeira = _itens(cliente, "run-a", limite=3).json()
    # Entre uma página e outra: um item já visto muda de estado, um ainda não visto também, e entra um novo.
    with portas(tmp_path) as (_, _, fila):
        fila.enfileirar("run-a", "verificar", URL_A, "99:L99", limite_tentativas=1)
        tomado = fila.tomar("outro", investigation_run_id="run-a")
        assert tomado is not None
        fila.concluir(tomado, resultado={})
    resto, depois = [], primeira["proximo"]
    while depois is not None:
        pagina = _itens(cliente, "run-a", depois=depois, limite=3).json()
        resto += pagina["itens"]
        depois = pagina["proximo"]
    visto = [(i["acao"], i["recurso"], i["escopo"]) for i in primeira["itens"] + resto]
    # Cada item de antes aparece uma vez só e na mesma posição; o novo vem no fim.
    assert visto[: len(original)] == [
        (i["acao"], i["recurso"], i["escopo"]) for i in original
    ]
    assert len(visto) == len(set(visto)) == len(original) + 1
    assert visto[-1] == ("verificar", URL_A, "99:L99")


def test_pagina_dos_itens_de_uma_tarefa_sem_itens_alem_do_preparo(cliente, tmp_path):
    semear(tmp_path, "run-vazia", [])
    resposta = _itens(cliente, "run-vazia")
    assert [i["acao"] for i in resposta.json()["itens"]] == ["preparar"]
    assert _itens(cliente, "run-vazia", estado="falhou").json() == {
        "itens": [],
        "proximo": None,
    }


@pytest.mark.parametrize(
    "params",
    [
        {"limite": 0},
        {"limite": 501},
        {"limite": -3},
        {"limite": "tudo"},
        {"depois": -1},
        {"depois": "abc"},
        {"depois": 2**63},
    ],
)
def test_parametro_fora_da_faixa_e_422(cliente, tmp_path, params):
    semear(tmp_path, "run-a", todos_os_estados())
    resposta = _itens(cliente, "run-a", **params)
    assert resposta.status_code == 422, resposta.text


@pytest.mark.parametrize("limite", [1, 500])
def test_os_dois_extremos_do_limite_valem(cliente, tmp_path, limite):
    semear(tmp_path, "run-a", todos_os_estados())
    resposta = _itens(cliente, "run-a", limite=limite)
    assert resposta.status_code == 200
    assert len(resposta.json()["itens"]) == min(limite, 8)


def test_limite_padrao_e_100_e_depois_alem_do_fim_e_vazio(cliente, tmp_path):
    lote = [
        ("coletar", f"https://example-a.com.br/{n}", f"{n}:L{n}", "pendente")
        for n in range(1, 121)
    ]
    semear(tmp_path, "run-grande", lote)
    pagina = _itens(cliente, "run-grande").json()
    assert len(pagina["itens"]) == 100 and pagina["proximo"] is not None
    assert len(_itens(cliente, "run-grande", limite=500).json()["itens"]) == 121
    assert _itens(cliente, "run-grande", depois=2**63 - 1).json() == {
        "itens": [],
        "proximo": None,
    }


# ----------------------------------------------------------------------- o adaptador, sem a API
def _adaptador(tmp_path):
    return ArmazenamentoSqlite.abrir(tmp_path / "saida" / "banco")


def test_adaptador_nao_traz_o_que_a_api_nao_expoe_e_isola_o_workspace(tmp_path):
    semear(tmp_path, "run-a", todos_os_estados())
    with _adaptador(tmp_path) as arm:
        linhas = arm.execucao.listar_work_items_pagina(WS, "run-a")
        assert set(linhas[0]) == CAMPOS | {"posicao"}
        posicoes = [linha["posicao"] for linha in linhas]
        assert posicoes == sorted(posicoes)
        assert arm.execucao.listar_work_items_pagina("outro-ws", "run-a") == []


@pytest.mark.parametrize(
    "opcoes",
    [
        {"estado": "abortado"},
        {"limite": 0},
        {"limite": 10_001},
        {"limite": True},
        {"limite": "5"},
        {"depois": -1},
        {"depois": 2**63},
        {"depois": 1.5},
    ],
)
def test_adaptador_recusa_parametro_invalido_com_o_motivo(tmp_path, opcoes):
    semear(tmp_path, "run-a", todos_os_estados())
    with _adaptador(tmp_path) as arm, pytest.raises(ExecucaoInvalida) as erro:
        arm.execucao.listar_work_items_pagina(WS, "run-a", **opcoes)
    assert str(erro.value)
