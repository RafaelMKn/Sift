"""BudgetLedger: reserva por dimensão que falha fechado e é segura entre threads (#196)."""

import sys
import threading
from collections.abc import Iterator

import pytest

from raio_x.orquestracao import (
    AdmissaoFechada,
    BudgetLedger,
    Dimensoes,
    OrcamentoExcedido,
    OrcamentoRecusado,
    OrquestracaoInvalida,
    Reserva,
    ReservaInvalida,
)

LIMITES = Dimensoes(acoes=5, ms=1000, bytes=2000, tokens=100)


@pytest.fixture
def troca_de_thread_frequente() -> Iterator[None]:
    """Força o escalonador a alternar threads o tempo todo, para expor corrida na reserva."""
    anterior = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    yield
    sys.setswitchinterval(anterior)


def test_reserva_dentro_do_limite_e_soma_o_reservado() -> None:
    livro = BudgetLedger(LIMITES)
    reserva = livro.reservar(Dimensoes(acoes=1, ms=300, bytes=500, tokens=10))
    assert isinstance(reserva, Reserva)
    assert livro.reservado == Dimensoes(acoes=1, ms=300, bytes=500, tokens=10)
    assert livro.confirmado == Dimensoes()
    assert livro.limites == LIMITES


@pytest.mark.parametrize(
    ("estimativa", "dimensoes"),
    [
        (Dimensoes(acoes=6), ("acoes",)),
        (Dimensoes(ms=1001), ("ms",)),
        (Dimensoes(bytes=2001), ("bytes",)),
        (Dimensoes(tokens=101), ("tokens",)),
        (Dimensoes(acoes=6, tokens=101), ("acoes", "tokens")),
        (Dimensoes(acoes=1, ms=1, bytes=1, tokens=101), ("tokens",)),
    ],
)
def test_falha_fechado_em_qualquer_dimensao_e_nada_fica_reservado(
    estimativa: Dimensoes, dimensoes: tuple[str, ...]
) -> None:
    livro = BudgetLedger(LIMITES)
    with pytest.raises(OrcamentoExcedido) as erro:
        livro.reservar(estimativa)
    assert erro.value.dimensoes == dimensoes
    assert isinstance(erro.value, OrcamentoRecusado)
    assert livro.reservado == Dimensoes()


def test_o_limite_exato_cabe_e_uma_unidade_a_mais_nao() -> None:
    livro = BudgetLedger(LIMITES)
    livro.reservar(LIMITES)
    with pytest.raises(OrcamentoExcedido):
        livro.reservar(Dimensoes(acoes=1))
    assert not livro.cabe(Dimensoes(acoes=1))
    assert livro.cabe(Dimensoes())


def test_limite_zero_na_dimensao_recusa_qualquer_uso_dela() -> None:
    livro = BudgetLedger(Dimensoes(acoes=3, ms=3, bytes=3, tokens=0))
    livro.reservar(Dimensoes(acoes=1))
    with pytest.raises(OrcamentoExcedido) as erro:
        livro.reservar(Dimensoes(acoes=1, tokens=1))
    assert erro.value.dimensoes == ("tokens",)


def test_confirmar_troca_a_reserva_pelo_gasto_real() -> None:
    livro = BudgetLedger(LIMITES)
    reserva = livro.reservar(Dimensoes(acoes=1, ms=300))
    livro.confirmar(reserva, Dimensoes(acoes=1, ms=120))
    assert livro.reservado == Dimensoes()
    assert livro.confirmado == Dimensoes(acoes=1, ms=120)
    # O que sobrou da reserva volta ao saldo: 5 ações e 1000 ms menos o gasto.
    livro.reservar(Dimensoes(acoes=4, ms=880))
    with pytest.raises(OrcamentoExcedido):
        livro.reservar(Dimensoes(ms=1))


def test_liberar_devolve_tudo() -> None:
    livro = BudgetLedger(LIMITES)
    reserva = livro.reservar(LIMITES)
    livro.liberar(reserva)
    assert livro.reservado == Dimensoes()
    assert livro.confirmado == Dimensoes()
    livro.reservar(LIMITES)


def test_gasto_acima_do_reservado_vira_violacao_e_fecha_a_admissao() -> None:
    livro = BudgetLedger(LIMITES)
    reserva = livro.reservar(Dimensoes(acoes=1, ms=100))
    livro.confirmar(reserva, Dimensoes(acoes=1, ms=250, bytes=7))
    assert livro.fechado
    assert {(v.dimensao, v.reservado, v.gasto) for v in livro.violacoes} == {
        ("ms", 100, 250),
        ("bytes", 0, 7),
    }
    # O gasto real é contabilizado como foi e a admissão nova falha fechado.
    assert livro.confirmado == Dimensoes(acoes=1, ms=250, bytes=7)
    with pytest.raises(AdmissaoFechada):
        livro.reservar(Dimensoes())
    assert not livro.cabe(Dimensoes())


def test_gasto_igual_ou_menor_que_o_reservado_nao_e_violacao() -> None:
    livro = BudgetLedger(LIMITES)
    livro.confirmar(
        livro.reservar(Dimensoes(acoes=2, ms=50)), Dimensoes(acoes=2, ms=50)
    )
    livro.confirmar(livro.reservar(Dimensoes(acoes=2, ms=50)), Dimensoes())
    assert not livro.fechado
    assert livro.violacoes == ()


def test_reserva_so_vale_uma_vez() -> None:
    livro = BudgetLedger(LIMITES)
    reserva = livro.reservar(Dimensoes(acoes=1))
    livro.confirmar(reserva, Dimensoes(acoes=1))
    for operacao in (
        lambda: livro.confirmar(reserva, Dimensoes()),
        lambda: livro.liberar(reserva),
    ):
        with pytest.raises(ReservaInvalida):
            operacao()
    assert livro.confirmado == Dimensoes(acoes=1)


def test_reserva_de_outro_livro_ou_de_outro_tipo_e_recusada() -> None:
    livro, outro = BudgetLedger(LIMITES), BudgetLedger(LIMITES)
    do_outro = outro.reservar(Dimensoes(acoes=1))
    mesmo_numero = livro.reservar(Dimensoes(acoes=1))
    assert do_outro.numero == mesmo_numero.numero
    with pytest.raises(ReservaInvalida):
        livro.liberar(do_outro)
    with pytest.raises(ReservaInvalida):
        livro.confirmar(do_outro, Dimensoes())
    with pytest.raises(ReservaInvalida):
        livro.liberar("reserva")  # type: ignore[arg-type]
    assert livro.reservado == Dimensoes(acoes=1)
    assert outro.reservado == Dimensoes(acoes=1)


@pytest.mark.parametrize("valor", [-1, 1.5, "1", None, True])
@pytest.mark.parametrize("campo", ["acoes", "ms", "bytes", "tokens"])
def test_dimensoes_recusa_valor_invalido_sem_repetir_o_valor(
    campo: str, valor: object
) -> None:
    with pytest.raises(OrquestracaoInvalida) as erro:
        Dimensoes(**{campo: valor})  # type: ignore[arg-type]
    assert campo in str(erro.value)
    assert str(valor) not in str(erro.value)


def test_argumentos_de_tipo_errado_sao_recusados() -> None:
    with pytest.raises(OrquestracaoInvalida):
        BudgetLedger({"acoes": 1})  # type: ignore[arg-type]
    livro = BudgetLedger(LIMITES)
    with pytest.raises(OrquestracaoInvalida):
        livro.reservar(1)  # type: ignore[arg-type]
    reserva = livro.reservar(Dimensoes(acoes=1))
    with pytest.raises(OrquestracaoInvalida):
        livro.confirmar(reserva, 1)  # type: ignore[arg-type]
    assert livro.reservado == Dimensoes(acoes=1)


def test_oito_threads_reservando_ao_mesmo_tempo_nunca_passam_do_limite(
    troca_de_thread_frequente: None,
) -> None:
    limites = Dimensoes(acoes=50, ms=10_000, bytes=10**6, tokens=0)
    livro = BudgetLedger(limites)
    estimativa = Dimensoes(acoes=1, ms=150, bytes=1000)
    threads, tentativas = 8, 20
    largada = threading.Barrier(threads)
    aceitas: list[int] = []
    recusadas: list[int] = []
    medidas: list[Dimensoes] = []

    def trabalhar(indice: int) -> None:
        largada.wait()
        ok = ruim = 0
        for _ in range(tentativas):
            try:
                livro.reservar(estimativa)
                ok += 1
            except OrcamentoExcedido:
                ruim += 1
            # Toda leitura vista no meio da disputa respeita o limite.
            medidas.append(livro.confirmado.somar(livro.reservado))
        aceitas.append(ok)
        recusadas.append(ruim)

    lote = [threading.Thread(target=trabalhar, args=(i,)) for i in range(threads)]
    for thread in lote:
        thread.start()
    for thread in lote:
        thread.join()

    assert sum(aceitas) + sum(recusadas) == threads * tentativas
    # 8 × 20 = 160 tentativas disputam 50 ações: exatamente 50 passam, nenhuma a mais.
    assert sum(aceitas) == 50
    assert livro.reservado == Dimensoes(acoes=50, ms=7500, bytes=50_000)
    assert all(not total.acima_de(limites) for total in medidas)


def test_oito_threads_reservando_e_confirmando_mantem_a_soma_dentro_do_limite(
    troca_de_thread_frequente: None,
) -> None:
    limites = Dimensoes(acoes=30, ms=10**6, bytes=10**6, tokens=0)
    livro = BudgetLedger(limites)
    largada = threading.Barrier(8)
    sobras: list[Dimensoes] = []

    def trabalhar() -> None:
        largada.wait()
        for _ in range(10):
            try:
                reserva = livro.reservar(Dimensoes(acoes=1))
            except OrcamentoExcedido:
                continue
            livro.confirmar(reserva, Dimensoes(acoes=1))
            sobras.append(livro.confirmado.somar(livro.reservado))

    lote = [threading.Thread(target=trabalhar) for _ in range(8)]
    for thread in lote:
        thread.start()
    for thread in lote:
        thread.join()

    assert livro.confirmado == Dimensoes(acoes=30)
    assert livro.reservado == Dimensoes()
    assert not livro.fechado
    assert all(not total.acima_de(limites) for total in sobras)
