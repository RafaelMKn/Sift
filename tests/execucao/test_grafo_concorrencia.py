"""Dois processos gravando a mesma investigação no mesmo SQLite (#152, critério 2; L-041, L-047, L-052).

Processos de verdade (`spawn`), cada um com a sua conexão ao mesmo arquivo; a ordem vem de uma
barreira e da trava de escrita do SQLite, não de `sleep`. A fila prevê vários consumidores, então o
grafo, os WorkItems e os RunEvents têm de sair uma única vez.
"""

import pytest
from execucao_sintetica import WS_A, WS_B
from grafo_sintetico import contar, criar_run, gravar_em_processos, rotear

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.execucao.fila import Fila

pytestmark = pytest.mark.integracao
RUN = "run-1"


@pytest.fixture
def pasta(tmp_path):
    pasta = tmp_path / "dados"
    arm = ArmazenamentoSqlite.abrir(pasta)
    criar_run(arm, WS_A)
    criar_run(arm, WS_B)
    arm.fechar()
    return pasta


def _estado(pasta, ws=WS_A):
    arm = ArmazenamentoSqlite.abrir(pasta)
    try:
        ids_de_item = sorted(
            i["work_item_id"] for i in arm.execucao.listar_work_items(ws, RUN)
        )
        sequencias = [
            e["sequencia"]
            for e in arm.execucao.listar_eventos(ws, "investigation_run", RUN)
        ]
        ligadas = sorted(a["work_item_id"] for a in arm.grafo.listar_acoes(ws, RUN))
        return contar(arm, ws), ids_de_item, sequencias, ligadas
    finally:
        arm.fechar()


def test_dois_processos_na_mesma_investigacao_nao_duplicam_nos_arestas_nem_workitems(
    pasta,
):
    roteamento = rotear()
    resultados = gravar_em_processos(pasta, WS_A, RUN, 2)

    # Cada nó, aresta, Action e decisão foi criado por um processo só: a soma é o total.
    somas = [sum(r[campo] for r in resultados) for campo in range(1, 7)]
    esperado_negadas = sum(
        1 for d in roteamento.descartes if d.motivo.value == "politica_negada"
    )
    assert somas[:4] == [len(roteamento.nos), len(roteamento.arestas), 3, 3]
    assert somas[5] == esperado_negadas == 1
    contagens, ids_de_item, sequencias, ligadas = _estado(pasta)
    assert contagens.nos == len(roteamento.nos)
    assert contagens.arestas == len(roteamento.arestas)
    assert contagens.acoes == contagens.itens == 3
    assert len(set(ids_de_item)) == 3
    assert ids_de_item == ligadas  # cada Action ligada ao único item da chave
    # Os RunEvents não repetem nem têm buraco na sequência.
    assert sequencias == list(range(1, len(sequencias) + 1))
    assert contagens.eventos == len(sequencias)


def test_tres_processos_e_o_estado_final_e_o_mesmo_de_um_so(pasta, tmp_path):
    gravar_em_processos(pasta, WS_A, RUN, 3)
    com_tres = _estado(pasta)

    sozinho = tmp_path / "sozinho"
    arm = ArmazenamentoSqlite.abrir(sozinho)
    criar_run(arm, WS_A)
    arm.fechar()
    gravar_em_processos(sozinho, WS_A, RUN, 1)
    com_um = _estado(sozinho)
    assert com_tres[0] == com_um[0]
    assert len(com_tres[1]) == len(com_um[1]) == 3


def test_dois_processos_em_workspaces_diferentes_nao_se_atrapalham(pasta):
    # Um processo por Workspace, mesmo id de execução e mesmo grafo.
    import multiprocessing

    from grafo_sintetico import _trabalhador

    contexto = multiprocessing.get_context("spawn")
    barreira = contexto.Barrier(2)
    saida = contexto.Queue()
    processos = [
        contexto.Process(
            target=_trabalhador, args=(str(pasta), ws, RUN, n, barreira, saida)
        )
        for n, ws in enumerate((WS_A, WS_B))
    ]
    for p in processos:
        p.start()
    resultados = [saida.get(timeout=120) for _ in processos]
    for p in processos:
        p.join(timeout=60)
    assert all(p.exitcode == 0 for p in processos)
    assert {r[3] for r in resultados} == {
        3
    }  # cada um criou as 3 Actions no seu Workspace
    assert _estado(pasta, WS_A)[0] == _estado(pasta, WS_B)[0]


def test_outro_consumidor_toma_o_item_do_grafo_pela_fila_sem_duplicar(pasta):
    gravar_em_processos(pasta, WS_A, RUN, 2)
    arm = ArmazenamentoSqlite.abrir(pasta)
    try:
        arm.execucao.transicionar_execucao(
            WS_A,
            RUN,
            estado_anterior="na_fila",
            estado_novo="rodando",
            em="2026-12-01T12:00:00+00:00",
        )
        fila = Fila(arm.execucao, WS_A)
        tomados = [fila.tomar(f"consumidor-{n}") for n in range(4)]
        assert [t is not None for t in tomados] == [True, True, True, False]
        assert len({t.work_item_id for t in tomados if t}) == 3
    finally:
        arm.fechar()
