"""Duas gerações de CSV ao mesmo tempo, sobre uma lista que veio da jornada pela API (#516)."""

import sqlite3
import threading
from contextlib import closing
from pathlib import Path

import jornada_completa_suporte as suporte
import pytest

from raio_x.db.sqlite import ARQUIVO_TRANSACIONAL, ArmazenamentoSqlite, pasta_do_banco

pytestmark = [pytest.mark.integracao, pytest.mark.enable_socket]


@pytest.fixture(scope="module")
def com_lista(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """A pasta de saída com a lista criada e nada exportado, e o catálogo dela."""
    pasta = tmp_path_factory.mktemp("lista")
    saida = pasta / "saida"
    saida.mkdir()
    with suporte.mundo(pasta) as fora, suporte.app(fora, saida) as c:
        suporte.configurar(c)
        p = suporte.prospectar(c)
        suporte.selecionar(c, p)
        suporte.confirmar_investigacao(c, p)
        suporte.esperar_investigacoes(c, fora, p)
        suporte.criar_lista(c, p)
    return saida, fora.catalogo


def test_issue_516_duas_geracoes_marcam_cada_entrega_uma_vez(
    com_lista: tuple[Path, Path], tmp_path: Path
):
    origem, catalogo = com_lista
    saida = suporte.copiar(origem, tmp_path / "saida")
    with suporte.mundo(tmp_path, catalogo) as fora, suporte.app(fora, saida) as c:
        corpo = suporte.pedido_de_exportacao(suporte.previa(c))
        largada = threading.Barrier(2)
        respostas = []

        def gerar():
            largada.wait(timeout=30)
            respostas.append(c.post("/api/exportacoes", json=corpo))

        fios = [threading.Thread(target=gerar) for _ in range(2)]
        for fio in fios:
            fio.start()
        for fio in fios:
            fio.join(timeout=60)

        assert [r.status_code for r in respostas] == [200, 200]
        primeira, segunda = (r.json() for r in respostas)
        registros = [
            suporte.pedir(c, "GET", f"/api/exportacoes/{x['exportacao']['export_id']}")
            for x in (primeira, segunda)
        ]
        historico = suporte.pedir(c, "GET", "/api/exportacoes")["itens"]
        entregues = [a["ja_entregue"] for a in suporte.acionaveis(c)["acionaveis"]]

    assert primeira["exportacao"]["export_id"] != segunda["exportacao"]["export_id"]
    assert primeira["arquivo"]["conteudo"] == segunda["arquivo"]["conteudo"]
    # As duas terminam sem falha na entrega; o histórico, abaixo, tem uma linha por Lead.
    sem_falha = {"pedida": True, "marcados": 2, "falha": None}
    assert [primeira["entrega"], segunda["entrega"]] == [sem_falha, sem_falha]
    proprios = ("export_id", "criado_em")
    iguais = [{k: v for k, v in r.items() if k not in proprios} for r in registros]
    assert iguais[0] == iguais[1]
    assert [x["incluidos"] for x in historico] == [2, 2]
    assert entregues == [True, True]
    contagens = suporte.contagens(saida)
    assert contagens["sift.delivery_history"] == 2
    assert contagens["sift.export_run"] == 2
    # Cada registro leva os dois Leads incluídos.
    assert contagens["sift.export_member"] == 4


def test_issue_516_banco_ocupado_responde_sem_registro_pela_metade(
    com_lista: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    origem, catalogo = com_lista
    saida = suporte.copiar(origem, tmp_path / "saida")
    # A espera do SQLite encurta: o que importa é a resposta quando ela acaba.
    padroes = ArmazenamentoSqlite.abrir.__func__.__kwdefaults__
    monkeypatch.setitem(padroes, "busy_timeout_ms", 100)
    banco = Path(pasta_do_banco(saida)) / ARQUIVO_TRANSACIONAL
    with suporte.mundo(tmp_path, catalogo) as fora, suporte.app(fora, saida) as c:
        corpo = suporte.pedido_de_exportacao(suporte.previa(c))
        antes = suporte.contagens(saida)
        with closing(sqlite3.connect(banco, isolation_level=None)) as outro:
            outro.execute("BEGIN IMMEDIATE")  # outra escrita em andamento
            ocupado = c.post("/api/exportacoes", json=corpo)
            outro.execute("ROLLBACK")
        depois = suporte.contagens(saida)
        repetida = suporte.pedir(c, "POST", "/api/exportacoes", json=corpo)

    assert ocupado.status_code == 503
    assert ocupado.json()["detail"]["codigo"] == "banco_ocupado"
    assert depois == antes
    assert repetida["entrega"] == {"pedida": True, "marcados": 2, "falha": None}
