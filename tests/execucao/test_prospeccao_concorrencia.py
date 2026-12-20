"""Concorrência da seleção (#154): duas conexões reais ao mesmo arquivo (L-041, L-047, L-052).

A ordem vem de barreiras e da trava de escrita do SQLite, não de `sleep`. A decisão (a prospecção
ainda está em `previa_pronta`?) e o efeito (as execuções e as marcas) ficam sob a mesma transação.
"""

import threading

import pytest
from execucao_sintetica import WS_A
from prospeccao_sintetica import (
    CONFIRMACAO,
    Contador,
    PLANO,
    identidade,
    novo_servico,
    preparar_workspace,
    publicar_catalogo,
)

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.erros import ErroSift

pytestmark = pytest.mark.integracao
CANDIDATOS = [identidade(n) for n in (1, 3, 4, 5, 6)]


@pytest.fixture
def mundo(tmp_path):
    pasta = tmp_path / "dados"
    catalogo = tmp_path / "catalogo"
    publicar_catalogo(catalogo)
    preparo = ArmazenamentoSqlite.abrir(pasta)
    preparar_workspace(preparo, WS_A)
    p = novo_servico(preparo, catalogo, WS_A).criar(PLANO)
    preparo.fechar()
    return pasta, catalogo, p.prospecting_run_id


def _contagens(pasta):
    arm = ArmazenamentoSqlite.abrir(pasta)
    try:
        return (
            arm.tx.execute("SELECT count(*) FROM investigation_run").fetchone()[0],
            arm.tx.execute(
                "SELECT count(*) FROM run_event WHERE tipo_execucao = 'investigation_run'"
            ).fetchone()[0],
            arm.tx.execute(
                "SELECT count(*) FROM run_event WHERE evento = 'prospeccao_selecionada'"
            ).fetchone()[0],
        )
    finally:
        arm.fechar()


def _disputar(mundo, pedidos):
    """Cada pedido numa thread e na sua conexão; todos largam juntos."""
    pasta, catalogo, run_id = mundo
    largada = threading.Barrier(len(pedidos))
    resultados: dict[int, object] = {}

    def correr(n: int, pedido: dict) -> None:
        arm = ArmazenamentoSqlite.abrir(pasta)  # a conexão do SQLite não cruza threads
        try:
            servico = novo_servico(arm, catalogo, WS_A, gerar_id=Contador(f"fio{n}"))
            largada.wait(timeout=10)
            try:
                resultados[n] = servico.selecionar(
                    run_id, confirmacao=CONFIRMACAO, **pedido
                )
            except ErroSift as erro:
                resultados[n] = erro
        finally:
            arm.fechar()

    fios = [threading.Thread(target=correr, args=(n, p)) for n, p in enumerate(pedidos)]
    for fio in fios:
        fio.start()
    for fio in fios:
        fio.join(timeout=60)
    assert not any(fio.is_alive() for fio in fios)
    return [resultados[n] for n in range(len(pedidos))]


def test_a_mesma_selecao_pedida_ao_mesmo_tempo_cria_cada_execucao_uma_so_vez(mundo):
    pedido = {"modo": "manual", "identidades": CANDIDATOS[:3]}
    resultados = _disputar(mundo, [pedido, pedido, pedido])
    assert all(not isinstance(r, Exception) for r in resultados), resultados
    assert sorted(r.criada for r in resultados) == [False, False, True]
    assert len({r.execucoes for r in resultados}) == 1  # todos veem as mesmas execuções
    assert _contagens(mundo[0]) == (3, 3, 1)


def test_selecoes_diferentes_ao_mesmo_tempo_tem_uma_vencedora_e_as_outras_sao_recusadas(
    mundo,
):
    resultados = _disputar(
        mundo,
        [
            {"modo": "manual", "identidades": CANDIDATOS[:2]},
            {"modo": "manual", "identidades": CANDIDATOS[2:]},
            {"modo": "automatica", "identidades": None},
        ],
    )
    vencedoras = [r for r in resultados if not isinstance(r, Exception)]
    recusadas = [r for r in resultados if isinstance(r, Exception)]
    assert len(vencedoras) == 1 and vencedoras[0].criada
    assert len(recusadas) == 2
    assert {type(r).__name__ for r in recusadas} == {"SelecaoJaFeita"}
    # Só a seleção vencedora deixou execuções e eventos: nada de meia seleção da perdedora.
    assert _contagens(mundo[0]) == (
        len(vencedoras[0].execucoes),
        len(vencedoras[0].execucoes),
        1,
    )


def test_a_segunda_conexao_decide_sobre_o_estado_atual_mesmo_com_a_primeira_so_no_wal(
    mundo,
):
    """L-052: o estado conferido é o da versão atual, que inclui o que ainda está no WAL."""
    pasta, catalogo, run_id = mundo
    a = ArmazenamentoSqlite.abrir(pasta)
    b = ArmazenamentoSqlite.abrir(pasta)
    try:
        sa = novo_servico(a, catalogo, WS_A, gerar_id=Contador("a"))
        sb = novo_servico(b, catalogo, WS_A, gerar_id=Contador("b"))
        assert sb.obter(run_id).estado == "previa_pronta"  # b leu antes de a selecionar
        sa.selecionar(
            run_id, modo="manual", identidades=CANDIDATOS[:1], confirmacao=CONFIRMACAO
        )
        antes = _contagens(pasta)
        with pytest.raises(ErroSift) as erro:
            sb.selecionar(
                run_id,
                modo="manual",
                identidades=CANDIDATOS[1:2],
                confirmacao=CONFIRMACAO,
            )
        assert type(erro.value).__name__ == "SelecaoJaFeita"
        assert _contagens(pasta) == antes == (1, 1, 1)
        assert not a.tx.in_transaction and not b.tx.in_transaction
    finally:
        a.fechar()
        b.fechar()
