"""Apoio das rotas de detalhe da tarefa (#211): execuções sintéticas em todos os estados de item.

Só dados sintéticos (domínios reservados, `example`). O banco é o SQLite de verdade: cada execução
nasce pelo `Ciclo` e pela `Fila`, como no executor, mas fora da thread dele. Faça isto DEPOIS de o
app subir (`with TestClient(app)`): a subida só adota o que já estava no banco.
"""

import sqlite3
from contextlib import contextmanager

from apoio import INICIO, WS, Relogio

from raio_x.db.sqlite import ARQUIVO_TRANSACIONAL, ArmazenamentoSqlite
from raio_x.execucao.ciclo import Ciclo
from raio_x.execucao.fila import Fila

URL_A = "https://example.com/a/"
URL_B = "https://example.com/b/"
URL_C = "https://example.com/c/"

MARCADOR = "marcador-sintetico-de-resultado"


def banco(tmp_path):
    return tmp_path / "saida" / "banco"


@contextmanager
def portas(tmp_path, ws=WS, relogio=None):
    """`(armazenamento, ciclo, fila)` sobre o banco do teste, no Workspace pedido."""
    relogio = relogio or Relogio(INICIO)
    with ArmazenamentoSqlite.abrir(banco(tmp_path)) as arm:
        yield (
            arm.execucao,
            Ciclo(arm.execucao, agora=relogio),
            Fila(arm.execucao, ws, relogio=relogio),
        )


def semear(
    tmp_path,
    run_id,
    itens,
    *,
    ws=WS,
    tipo="lote",
    ref="L-sintetico",
    iniciar=True,
    limite_tentativas=1,
):
    """Cria a execução avulsa `run_id` com o item `preparar` e os `itens` `(acao, recurso, escopo, estado)`.

    Os que precisam ser tomados vêm antes dos pendentes (a fila entrega o mais antigo). `cancelado`
    nasce pendente e é ajustado direto no banco, porque nenhuma rota do produto o produz ainda.
    """
    with portas(tmp_path, ws) as (arm, ciclo, fila):
        ciclo.criar_avulsa(ws, investigation_run_id=run_id)
        if iniciar:
            ciclo.iniciar(ws, run_id)
        ordem = [("preparar", tipo, ref, "concluido"), *itens]
        if (
            not iniciar
        ):  # na fila ninguém tomou nada: todos os itens nascem pendentes, como no envio
            ordem = [(a, r, e, "pendente") for a, r, e, _ in ordem]
        ordem.sort(
            key=lambda i: i[3] in ("pendente", "cancelado")
        )  # estável: os tomados primeiro
        cancelados = []
        for acao, recurso, escopo, estado in ordem:
            item, _ = fila.enfileirar(
                run_id, acao, recurso, escopo, limite_tentativas=limite_tentativas
            )
            if estado == "cancelado":
                cancelados.append(item.work_item_id)
            elif estado != "pendente":
                tomado = fila.tomar("teste", investigation_run_id=run_id)
                assert tomado is not None and tomado.work_item_id == item.work_item_id
                if estado == "concluido":
                    fila.concluir(tomado, resultado={"marcador": MARCADOR})
                elif estado == "falhou":
                    assert fila.falhar(tomado).estado == "falhou"
    if cancelados:
        with sqlite3.connect(banco(tmp_path) / ARQUIVO_TRANSACIONAL) as conexao:
            for id_ in cancelados:
                conexao.execute(
                    "UPDATE work_item SET estado = 'cancelado' WHERE workspace_id = ? AND work_item_id = ?",
                    (ws, id_),
                )
    return run_id


def todos_os_estados(prefixo=URL_A):
    """Itens `coletar` e `verificar` nos cinco estados, com um repetido para o funil contar mais de um."""
    estados = [
        "concluido",
        "concluido",
        "falhou",
        "em_execucao",
        "cancelado",
        "pendente",
    ]
    return [
        ("coletar", f"{prefixo}{n}", f"{n}:L{n}", e) for n, e in enumerate(estados, 1)
    ] + [("verificar", f"{prefixo}1", "1:L1", "pendente")]


def linhas(tmp_path, sql, parametros=()):
    with sqlite3.connect(banco(tmp_path) / ARQUIVO_TRANSACIONAL) as conexao:
        return conexao.execute(sql, parametros).fetchall()


_CONTAGENS = (
    "SELECT COUNT(*) FROM investigation_run",
    "SELECT COUNT(*) FROM work_item",
    "SELECT COUNT(*) FROM run_event",
    "SELECT COUNT(*) FROM lote",
)


def contar_tabelas(tmp_path):
    """Quantas linhas há em execuções, itens, eventos e lotes: o que uma recusa não pode mexer."""
    return tuple(linhas(tmp_path, sql)[0][0] for sql in _CONTAGENS)
