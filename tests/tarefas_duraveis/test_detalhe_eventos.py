"""Critério 1 da #211: `GET /api/tarefas/{id}/eventos`, em ordem, paginado e com a carga filtrada."""

import re
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from apoio import (  # noqa: E402
    URL_A,
    URL_B,
    URL_C,
    WS,
    Buscador,
    esperar,
    eventos_do_banco,
    ligar,
)
from apoio_detalhe import portas, semear  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.execucao.eventos import Eventos  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402
from raio_x.web.tarefas_detalhe import CARGA_PERMITIDA, carga_permitida  # noqa: E402

from test_pipeline import VerificadorFalso  # noqa: E402

CSV = f"id,url\n1,{URL_A}\n2,{URL_B}\n3,{URL_C}\n".encode()
DOC = Path(__file__).resolve().parents[2] / "docs" / "engenharia" / "observabilidade.md"
MARCADOR_EXTRA = "valor-sintetico-fora-da-lista"


def _montar(tmp_path, buscador=None):
    tarefas = Tarefas(
        tmp_path / "saida",
        fabrica_buscador=buscador or Buscador(),
        verificar_fn=VerificadorFalso(),
        execucao=ligar(tmp_path),
    )
    return criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)


@pytest.fixture
def cliente(tmp_path):
    with TestClient(_montar(tmp_path)) as c:
        yield c


def _lote_concluido(cliente):
    tarefa = cliente.post(
        "/api/tarefas/lote/upload", files={"arquivo": ("leads.csv", CSV)}
    ).json()
    esperar(
        lambda: (
            cliente.get(f"/api/tarefas/{tarefa['id']}").json()["estado_execucao"]
            == "concluida"
        )
    )
    return tarefa["id"]


def _paginas(cliente, id_, limite):
    """Percorre as páginas pelo cursor `proximo` e devolve a lista de respostas."""
    paginas, depois = [], 0
    while True:
        r = cliente.get(
            f"/api/tarefas/{id_}/eventos", params={"depois": depois, "limite": limite}
        )
        assert r.status_code == 200, r.text
        paginas.append(r.json())
        depois = r.json()["proximo"]
        if depois is None:
            return paginas


def test_eventos_em_ordem_de_sequencia_com_os_quatro_campos(cliente, tmp_path):
    id_ = _lote_concluido(cliente)
    resposta = cliente.get(f"/api/tarefas/{id_}/eventos")
    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    banco = eventos_do_banco(tmp_path, id_)
    assert [e["sequencia"] for e in corpo["eventos"]] == list(range(1, len(banco) + 1))
    assert all(
        set(e) == {"sequencia", "evento", "ts", "carga"} for e in corpo["eventos"]
    )
    assert [(e["sequencia"], e["evento"], e["ts"]) for e in corpo["eventos"]] == [
        (b["sequencia"], b["evento"], b["ts"]) for b in banco
    ]
    assert corpo["eventos"][0]["evento"] == "execucao_criada"
    assert corpo["eventos"][-1]["evento"] == "execucao_concluida"
    assert corpo["proximo"] is None  # cabem todos no limite padrão de 100


def test_paginas_por_sequencia_juntas_sao_a_lista_inteira_sem_repetir(
    cliente, tmp_path
):
    id_ = _lote_concluido(cliente)
    todos = cliente.get(f"/api/tarefas/{id_}/eventos").json()["eventos"]
    for limite in (1, 3, len(todos) - 1):
        paginas = _paginas(cliente, id_, limite)
        juntos = [e for p in paginas for e in p["eventos"]]
        assert juntos == todos, limite
        assert all(len(p["eventos"]) <= limite for p in paginas)
        # O cursor é a `sequencia` do último evento da página, e só a última página não tem.
        assert [p["proximo"] for p in paginas[:-1]] == [
            p["eventos"][-1]["sequencia"] for p in paginas[:-1]
        ]
        assert paginas[-1]["proximo"] is None


def test_limite_exato_nao_inventa_pagina_a_mais(cliente):
    id_ = _lote_concluido(cliente)
    total = len(cliente.get(f"/api/tarefas/{id_}/eventos").json()["eventos"])
    cheia = cliente.get(f"/api/tarefas/{id_}/eventos", params={"limite": total}).json()
    assert len(cheia["eventos"]) == total and cheia["proximo"] is None
    quase = cliente.get(
        f"/api/tarefas/{id_}/eventos", params={"limite": total - 1}
    ).json()
    assert len(quase["eventos"]) == total - 1 and quase["proximo"] == total - 1
    resto = cliente.get(
        f"/api/tarefas/{id_}/eventos", params={"depois": quase["proximo"]}
    ).json()
    assert [e["sequencia"] for e in resto["eventos"]] == [total] and resto[
        "proximo"
    ] is None


def test_depois_alem_do_fim_devolve_lista_vazia(cliente):
    id_ = _lote_concluido(cliente)
    for depois in (10_000, 2**63 - 1):
        r = cliente.get(f"/api/tarefas/{id_}/eventos", params={"depois": depois})
        assert r.status_code == 200 and r.json() == {"eventos": [], "proximo": None}


@pytest.mark.parametrize(
    "params",
    [
        {"limite": 0},
        {"limite": 501},
        {"limite": -1},
        {"limite": "muitos"},
        {"depois": -1},
        {"depois": "ontem"},
        {"depois": 2**63},
    ],
)
def test_parametro_fora_da_faixa_e_422(cliente, params):
    id_ = _lote_concluido(cliente)
    resposta = cliente.get(f"/api/tarefas/{id_}/eventos", params=params)
    assert resposta.status_code == 422, resposta.text
    assert "detail" in resposta.json()


@pytest.mark.parametrize("limite", [1, 100, 500])
def test_limites_aceitos_incluem_os_dois_extremos_e_o_padrao(cliente, tmp_path, limite):
    id_ = _lote_concluido(cliente)
    resposta = cliente.get(f"/api/tarefas/{id_}/eventos", params={"limite": limite})
    assert resposta.status_code == 200
    assert len(resposta.json()["eventos"]) == min(
        limite, len(eventos_do_banco(tmp_path, id_))
    )


def test_limite_padrao_e_100(tmp_path):
    with TestClient(_montar(tmp_path)) as cliente:
        semear(tmp_path, "run-longa", [])
        with portas(tmp_path) as (arm, _, _):
            eventos = Eventos(arm)
            for n in range(120):
                eventos.registrar(WS, "run-longa", "item_concluido", {"tentativas": n})
        pagina = cliente.get("/api/tarefas/run-longa/eventos").json()
        assert len(pagina["eventos"]) == 100
        assert pagina["proximo"] == pagina["eventos"][-1]["sequencia"]
        assert (
            len(
                cliente.get("/api/tarefas/run-longa/eventos?limite=500").json()[
                    "eventos"
                ]
            )
            == 122
        )


def test_carga_so_com_chaves_da_lista_de_permissao(tmp_path):
    with TestClient(_montar(tmp_path)) as cliente:
        semear(tmp_path, "run-filtro", [])
        with portas(tmp_path) as (arm, _, _):
            eventos = Eventos(arm)
            eventos.registrar(
                WS,
                "run-filtro",
                "item_concluido",
                {
                    "work_item_id": "i-1",
                    "acao": "coletar",
                    "estado": "concluido",
                    "tentativas": 1,
                    "recurso": "https://example-a.com.br/",
                    "checkpoint": {"passo": MARCADOR_EXTRA},
                    "resultado_parcial": MARCADOR_EXTRA,
                    "dono": MARCADOR_EXTRA,
                    "extra": MARCADOR_EXTRA,
                },
            )
            eventos.registrar(
                WS, "run-filtro", "evento_que_nao_esta_na_lista", {"a": 1}
            )
            eventos.registrar(WS, "run-filtro", "execucao_falhou", {"motivo": {"a": 1}})
        resposta = cliente.get("/api/tarefas/run-filtro/eventos")
        assert MARCADOR_EXTRA not in resposta.text
        assert "https://example-a" not in resposta.text
        por_evento = {e["evento"]: e["carga"] for e in resposta.json()["eventos"]}
        assert por_evento["item_concluido"] == {
            "work_item_id": "i-1",
            "acao": "coletar",
            "estado": "concluido",
            "tentativas": 1,
        }
        assert (
            por_evento["evento_que_nao_esta_na_lista"] == {}
        )  # tipo fora da tabela: sem carga
        assert (
            por_evento["execucao_falhou"] == {}
        )  # chave permitida, valor que não é escalar


def test_a_lista_de_permissao_nao_esconde_o_que_o_ciclo_grava(cliente, tmp_path):
    """Cada chave que o produto grava nos eventos de uma tarefa sai; nenhuma delas é descartada."""
    id_ = _lote_concluido(cliente)
    exposto = {
        e["sequencia"]: e
        for e in cliente.get(f"/api/tarefas/{id_}/eventos").json()["eventos"]
    }
    for gravado in eventos_do_banco(tmp_path, id_):
        assert gravado["evento"] in CARGA_PERMITIDA
        assert exposto[gravado["sequencia"]]["carga"] == gravado["carga"], gravado[
            "evento"
        ]
    # A correlação da requisição que criou a tarefa vai junto, como está no banco.
    assert "request_id" in exposto[1]["carga"]


def test_carga_dos_pedidos_e_do_cancelamento_sai_inteira(tmp_path):
    buscador = Buscador(parar_na=1)
    with TestClient(_montar(tmp_path, buscador)) as cliente:
        id_ = cliente.post(
            "/api/tarefas/lote/upload", files={"arquivo": ("leads.csv", CSV)}
        ).json()["id"]
        assert buscador.chegou.wait(10)
        assert cliente.post(f"/api/tarefas/{id_}/cancelar").status_code == 200
        buscador.liberar.set()
        esperar(
            lambda: (
                cliente.get(f"/api/tarefas/{id_}").json()["estado_execucao"]
                == "cancelada"
            )
        )
        exposto = cliente.get(f"/api/tarefas/{id_}/eventos").json()["eventos"]
    nomes = [e["evento"] for e in exposto]
    assert "execucao_cancelamento_pedido" in nomes and nomes[-1] == "execucao_cancelada"
    for gravado, saiu in zip(eventos_do_banco(tmp_path, id_), exposto, strict=True):
        assert saiu["carga"] == gravado["carga"], gravado["evento"]


def test_carga_permitida_so_deixa_escalares_das_chaves_da_lista():
    assert carga_permitida("item_falhou", {"tentativas": 2, "acao": ["a"], "x": 1}) == {
        "tentativas": 2
    }
    assert carga_permitida("tipo-novo", {"tentativas": 2}) == {}
    assert carga_permitida("execucao_criada", {"duplicada_de": None}) == {
        "duplicada_de": None
    }


def _tabela_da_doc() -> dict[str, set[str]]:
    """A tabela "Carga que a API de tarefas expõe" de observabilidade.md: evento -> chaves."""
    texto = DOC.read_text(encoding="utf-8")
    bloco = texto[texto.index("## Carga que a API de tarefas expõe") :]
    bloco = bloco.split("\n## ", 2)[0] if bloco.count("\n## ") else bloco
    tabela = {}
    for linha in bloco.splitlines():
        achou = re.match(r"\|\s*`([a-z_]+)`\s*\|\s*(.+?)\s*\|\s*$", linha)
        if achou:
            tabela[achou.group(1)] = set(re.findall(r"`([a-z_]+)`", achou.group(2)))
    return tabela


def test_a_documentacao_traz_a_mesma_lista_de_permissao_do_codigo():
    assert _tabela_da_doc() == {e: set(c) for e, c in CARGA_PERMITIDA.items()}
