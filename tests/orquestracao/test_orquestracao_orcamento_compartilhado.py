"""Orçamento compartilhado entre processos (#215): o `BudgetLedger` sobre o adaptador SQLite.

Prova os critérios 1 e 2 da issue: duas conexões (e dois processos) disputando o mesmo orçamento
nunca confirmam acima do limite em nenhuma dimensão; lease vencido ou item falho libera a reserva; o
reprocesso cobra uma vez só. Só dados sintéticos; relógio injetado, sem rede e sem `sleep`.
"""

import sqlite3
import threading
from collections.abc import Iterator, Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from duravel_sintetico import (
    ESTIMATIVA_DA_DISPUTA,
    LIMITE,
    LIMITE_DA_DISPUTA,
    ORCAMENTO,
    WS,
    Ambiente,
    Relogio,
    abrir,
    ambiente,
    compartilhamento,
    disputar,
    disputar_em_processos,
)

from raio_x.db import sqlite_orcamento
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_orcamento import OrcamentoSqlite
from raio_x.erros import (
    ConflitoDeIdentidade,
    ErroPersistencia,
    ExecucaoInvalida,
    ReferenciaInexistente,
)
from raio_x.orquestracao import (
    AdmissaoFechada,
    AguardandoVez,
    BudgetLedger,
    Compartilhamento,
    Dimensoes,
    OrcamentoExcedido,
    OrquestracaoInvalida,
    ReservaInvalida,
)
from raio_x.orquestracao.orcamento import DIMENSOES

UMA = Dimensoes(acoes=1)
RODADAS = 25


@pytest.fixture
def arm(tmp_path: Path) -> Iterator[ArmazenamentoSqlite]:
    armazenamento = abrir(tmp_path / "dados")
    yield armazenamento
    armazenamento.fechar()


@pytest.fixture
def amb(arm: ArmazenamentoSqlite) -> Ambiente:
    return ambiente(arm, Relogio(passo=timedelta(0)))


def tomar_item(amb: Ambiente, run_id: str, consumidor: str = "proc-1") -> Any:
    """Cria a execução (se preciso) com um WorkItem e toma o lease dele pela fila."""
    if amb.arm.execucao.obter_execucao(WS, run_id) is None:
        amb.criar_run(run_id)
        amb.ciclo.iniciar(WS, run_id)
    numero = len(amb.itens(run_id)) + 1
    amb.arm.execucao.inserir_work_item(
        WS,
        f"{run_id}-i{numero}",
        run_id,
        "coletar",
        f"recurso-{numero}",
        "home",
        3,
        "2026-12-01T11:00:00+00:00",
    )
    item = amb.fila.tomar(consumidor, duracao_lease_s=30, investigation_run_id=run_id)
    assert item is not None
    return item


def vincular(
    livro: BudgetLedger, reserva: Any, item: Any, consumidor: str = "proc-1"
) -> None:
    livro.vincular(
        reserva,
        work_item_id=item.work_item_id,
        dono_do_lease=consumidor,
        tentativa=item.tentativas,
    )


def gastos(amb: Ambiente) -> list[dict[str, Any]]:
    return amb.armazenamento_do_orcamento().listar_gastos()


# ---------------------------------------------------------------- critério 1: disputa
def test_duas_conexoes_em_paralelo_nunca_confirmam_acima_do_limite_25_rodadas(
    tmp_path: Path,
) -> None:
    pasta = tmp_path / "dados"
    abrir(pasta).fechar()
    for rodada in range(RODADAS):
        barreira = threading.Barrier(2)
        confirmadas: dict[str, int] = {}

        def disputa(
            dono: str,
            rodada: int = rodada,
            barreira: Any = barreira,
            confirmadas: dict[str, int] = confirmadas,
        ) -> None:
            arm = abrir(pasta)
            try:
                livro = BudgetLedger(
                    LIMITE_DA_DISPUTA,
                    armazenamento=OrcamentoSqlite(
                        arm, workspace_id=WS, orcamento_id=f"t-{rodada}"
                    ),
                    dono=dono,
                    compartilhamento=compartilhamento(),
                )
                barreira.wait(timeout=30)
                confirmadas[dono] = disputar(livro, rodada)
            finally:
                arm.fechar()

        threads = [
            threading.Thread(target=disputa, args=(d,)) for d in ("run-a", "run-b")
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
        assert set(confirmadas) == {"run-a", "run-b"}
        arm = abrir(pasta)
        try:
            estado = OrcamentoSqlite(
                arm, workspace_id=WS, orcamento_id=f"t-{rodada}"
            ).estado()
        finally:
            arm.fechar()
        for nome in DIMENSOES:
            assert estado["confirmado"][nome] <= estado["limites"][nome], (rodada, nome)
        # ms é a dimensão que esgota primeiro: 8 x 3 = 24 de 25; nada sobra reservado.
        total = sum(confirmadas.values())
        assert total == 8
        assert estado["confirmado"] == {"acoes": 8, "ms": 24, "bytes": 56, "tokens": 0}
        assert estado["reservas"] == 0
        assert estado["violacoes"] == []


def test_dois_processos_em_paralelo_nunca_confirmam_acima_do_limite_25_rodadas(
    tmp_path: Path,
) -> None:
    pasta = tmp_path / "dados"
    abrir(pasta).fechar()
    resultados = disputar_em_processos(pasta, RODADAS)
    arm = abrir(pasta)
    try:
        for rodada in range(RODADAS):
            estado = OrcamentoSqlite(
                arm, workspace_id=WS, orcamento_id=f"disputa-{rodada}"
            ).estado()
            assert estado["confirmado"] == {
                "acoes": 8,
                "ms": 24,
                "bytes": 56,
                "tokens": 0,
            }
            assert resultados["run-p1"][rodada] + resultados["run-p2"][rodada] == 8
            assert estado["reservas"] == 0
    finally:
        arm.fechar()
    assert LIMITE_DA_DISPUTA.ms == 25 and ESTIMATIVA_DA_DISPUTA.ms == 3


def test_orcamento_exatamente_esgotado_aceita_a_ultima_e_recusa_a_seguinte(
    amb: Ambiente,
) -> None:
    a, b = amb.livro("run-a"), amb.livro("run-b")
    for _ in range(5):
        a.confirmar(a.reservar(UMA), UMA)
        b.confirmar(b.reservar(UMA), UMA)
    assert a.confirmado == Dimensoes(acoes=10)
    assert not b.cabe(UMA)
    with pytest.raises(OrcamentoExcedido) as erro:
        a.reservar(UMA)
    assert erro.value.dimensoes == ("acoes",)
    assert b.reservado == Dimensoes()


def test_reserva_do_tamanho_exato_do_saldo_cabe_e_um_a_mais_nao(amb: Ambiente) -> None:
    livro = amb.livro("run-a")
    livro.confirmar(
        livro.reservar(Dimensoes(acoes=3, ms=10)), Dimensoes(acoes=3, ms=10)
    )
    resto = Dimensoes(acoes=7, ms=10**6 - 10)
    assert livro.cabe(resto)
    with pytest.raises(OrcamentoExcedido) as erro:
        livro.reservar(Dimensoes(acoes=8, ms=10**6 - 9))
    assert erro.value.dimensoes == ("acoes", "ms")
    reserva = livro.reservar(resto)
    assert livro.reservado == resto
    livro.confirmar(reserva, resto)
    assert livro.confirmado.acoes == 10 and livro.confirmado.ms == 10**6
    assert livro.violacoes == ()


def test_o_gatilho_do_banco_recusa_a_reserva_acima_do_limite_mesmo_por_sql(
    amb: Ambiente,
) -> None:
    amb.livro("run-a")
    with pytest.raises(sqlite3.IntegrityError, match="orcamento_excedido"):
        amb.arm.tx.execute(
            "INSERT INTO orcamento_reserva (workspace_id, orcamento_id, reserva_id, dono,"
            " estimativa_acoes, estimativa_ms, estimativa_bytes, estimativa_tokens, expira_em,"
            " criada_em) VALUES (?, ?, 1, 'run-a', 11, 0, 0, 0, ?, ?)",
            (WS, ORCAMENTO, "2026-12-01T13:00:00+00:00", "2026-12-01T12:00:00+00:00"),
        )


# ---------------------------------------------------------------- critério 2: lease e reprocesso
def test_lease_vencido_libera_a_reserva_e_o_reprocesso_cobra_uma_vez(
    amb: Ambiente,
) -> None:
    livro = amb.livro("run-1")
    reserva = livro.reservar(Dimensoes(acoes=4))
    item = tomar_item(amb, "run-1")
    vincular(livro, reserva, item)
    assert livro.reservado == Dimensoes(acoes=4)

    amb.relogio.avancar(seconds=30)  # o lease vence no instante exato
    assert livro.reservado == Dimensoes()
    with pytest.raises(ReservaInvalida):
        livro.confirmar(reserva, Dimensoes(acoes=4))
    assert livro.confirmado == Dimensoes()

    # a fila devolve o item e entrega de novo (tentativa 2): cobra-se uma vez só.
    retomado = amb.fila.tomar(
        "proc-2", duracao_lease_s=30, investigation_run_id="run-1"
    )
    assert retomado is not None and retomado.work_item_id == item.work_item_id
    assert retomado.tentativas == 2
    nova = livro.reservar(Dimensoes(acoes=4))
    vincular(livro, nova, retomado, "proc-2")
    livro.confirmar(nova, Dimensoes(acoes=3))
    assert livro.confirmado == Dimensoes(acoes=3)
    assert [g["work_item_id"] for g in gastos(amb)] == [item.work_item_id]

    # o mesmo item não é cobrado de novo, nem por outra reserva.
    outra = livro.reservar(UMA)
    with pytest.raises(ReservaInvalida):
        vincular(livro, outra, retomado, "proc-2")
    livro.liberar(outra)
    assert len(gastos(amb)) == 1


def test_lease_valido_um_instante_antes_do_fim_ainda_segura_a_reserva(
    amb: Ambiente,
) -> None:
    livro = amb.livro("run-1")
    reserva = livro.reservar(UMA)
    item = tomar_item(amb, "run-1")
    vincular(livro, reserva, item)
    amb.relogio.avancar(seconds=29.999999)
    assert livro.reservado == UMA
    livro.confirmar(reserva, UMA)
    assert livro.confirmado == UMA


def test_item_falho_libera_a_reserva(amb: Ambiente) -> None:
    livro = amb.livro("run-1")
    reserva = livro.reservar(Dimensoes(acoes=2))
    item = tomar_item(amb, "run-1")
    vincular(livro, reserva, item)
    amb.fila.falhar(item)
    assert livro.reservado == Dimensoes()
    with pytest.raises(ReservaInvalida):
        livro.confirmar(reserva, Dimensoes(acoes=2))
    assert livro.confirmado == Dimensoes()


def test_lease_tomado_por_outro_consumidor_nao_e_vinculado(amb: Ambiente) -> None:
    livro = amb.livro("run-1")
    reserva = livro.reservar(UMA)
    item = tomar_item(amb, "run-1", consumidor="proc-1")
    with pytest.raises(ReservaInvalida):
        vincular(livro, reserva, item, consumidor="proc-9")
    # a recusa não gravou nada: a reserva segue sem vínculo e ainda vale.
    vincular(livro, reserva, item, consumidor="proc-1")
    livro.confirmar(reserva, UMA)
    assert livro.confirmado == UMA


def test_item_de_outra_execucao_nao_e_vinculado(amb: Ambiente) -> None:
    livro = amb.livro("run-1")
    reserva = livro.reservar(UMA)
    item = tomar_item(amb, "run-2")
    with pytest.raises(ReservaInvalida):
        vincular(livro, reserva, item)
    with pytest.raises(sqlite3.IntegrityError, match="vinculo_incoerente"):
        amb.arm.tx.execute(
            "UPDATE orcamento_reserva SET work_item_id = ?, dono_do_lease = 'proc-1',"
            " tentativa = 1 WHERE workspace_id = ?",
            (item.work_item_id, WS),
        )


def test_reserva_sem_vinculo_vence_no_prazo_da_calibracao(amb: Ambiente) -> None:
    livro = amb.livro("run-1")
    reserva = livro.reservar(UMA)
    prazo = compartilhamento().validade_da_reserva_s
    amb.relogio.avancar(seconds=prazo - 0.000001)
    assert livro.reservado == UMA
    amb.relogio.avancar(seconds=0.000001)
    assert livro.reservado == Dimensoes()
    with pytest.raises(ReservaInvalida):
        livro.liberar(reserva)


def test_reserva_confirmada_ou_liberada_nao_vale_de_novo(amb: Ambiente) -> None:
    livro = amb.livro("run-1")
    reserva = livro.reservar(UMA)
    livro.confirmar(reserva, UMA)
    with pytest.raises(ReservaInvalida):
        livro.confirmar(reserva, UMA)
    with pytest.raises(ReservaInvalida):
        livro.liberar(reserva)
    outra = livro.reservar(UMA)
    livro.liberar(outra)
    with pytest.raises(ReservaInvalida):
        livro.liberar(outra)
    assert livro.confirmado == UMA and livro.reservado == Dimensoes()


def test_reserva_de_outro_dono_nao_e_confirmada_pelo_banco(amb: Ambiente) -> None:
    amb.livro("run-1").reservar(UMA)
    arm = amb.armazenamento_do_orcamento()
    assert arm.confirmar(1, dono="run-2", gasto={n: 1 for n in DIMENSOES}) is None
    assert arm.liberar(1, dono="run-2") is False
    assert arm.estado()["reservas"] == 1


# ---------------------------------------------------------------- violação
def test_gasto_acima_do_reservado_fecha_a_admissao_para_todos_os_donos(
    amb: Ambiente,
) -> None:
    a, b = amb.livro("run-a"), amb.livro("run-b")
    a.confirmar(a.reservar(UMA), UMA)  # gasto igual ao reservado: sem violação
    assert a.violacoes == ()
    a.confirmar(a.reservar(UMA), Dimensoes(acoes=2))
    assert b.fechado and not b.cabe(UMA)
    assert b.violacoes[0].dimensao == "acoes"
    with pytest.raises(AdmissaoFechada):
        b.reservar(UMA)
    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        amb.arm.tx.execute("DELETE FROM orcamento_violacao")


# ---------------------------------------------------------------- justiça (rodízio)
def test_quem_pede_cede_a_vez_a_quem_espera_ha_n_admissoes(amb: Ambiente) -> None:
    n = compartilhamento().max_passos_sem_admissao
    a, b = amb.livro("run-a"), amb.livro("run-b")
    # b pede algo que não cabe: a demanda dele fica registrada mesmo assim.
    with pytest.raises(OrcamentoExcedido):
        b.reservar(Dimensoes(acoes=11))
    for _ in range(n):
        a.confirmar(a.reservar(UMA), UMA)
    with pytest.raises(AguardandoVez):
        a.reservar(UMA)
    assert amb.armazenamento_do_orcamento().estado()["admissoes"] == n
    b.confirmar(b.reservar(UMA), UMA)
    a.confirmar(a.reservar(UMA), UMA)  # a vez voltou


def test_demanda_vencida_ou_encerrada_nao_segura_a_vez(amb: Ambiente) -> None:
    n = compartilhamento().max_passos_sem_admissao
    a, b = amb.livro("run-a"), amb.livro("run-b")
    with pytest.raises(OrcamentoExcedido):
        b.reservar(Dimensoes(acoes=11))
    for _ in range(n):
        a.confirmar(a.reservar(UMA), UMA)
    amb.relogio.avancar(seconds=compartilhamento().validade_da_vez_s)
    a.confirmar(a.reservar(UMA), UMA)  # a demanda de b venceu no instante exato

    with pytest.raises(OrcamentoExcedido):
        b.reservar(Dimensoes(acoes=11))
    b.encerrar()
    for _ in range(n + 1):
        a.liberar(a.reservar(UMA))


def test_aguardar_a_vez_nao_reserva_nem_conta_admissao(amb: Ambiente) -> None:
    regras = Compartilhamento(1, 60, 60)
    a, b = amb.livro("run-a", regras=regras), amb.livro("run-b", regras=regras)
    with pytest.raises(OrcamentoExcedido):
        b.reservar(Dimensoes(acoes=11))
    a.confirmar(a.reservar(UMA), UMA)
    for _ in range(2):  # duas chamadas seguidas: a mesma resposta, nada gravado
        with pytest.raises(AguardandoVez):
            a.reservar(UMA)
    estado = amb.armazenamento_do_orcamento().estado()
    assert estado["admissoes"] == 1 and estado["reservas"] == 0


# ---------------------------------------------------------------- falha no meio da transação
def test_falha_no_meio_da_reserva_desfaz_tudo(amb: Ambiente) -> None:
    a, b = amb.livro("run-a"), amb.livro("run-b")
    a.confirmar(a.reservar(UMA), UMA)
    antes = amb.armazenamento_do_orcamento().estado()
    vez_antes = amb.arm.tx.execute(
        "SELECT * FROM orcamento_vez ORDER BY dono"
    ).fetchall()
    amb.arm.tx.execute(
        "CREATE TEMP TRIGGER falha_sintetica BEFORE INSERT ON orcamento_reserva"
        " BEGIN SELECT RAISE(ABORT, 'falha_sintetica'); END"
    )
    with pytest.raises(ErroPersistencia):
        b.reservar(UMA)
    amb.arm.tx.execute("DROP TRIGGER falha_sintetica")
    assert amb.armazenamento_do_orcamento().estado() == antes
    assert (
        amb.arm.tx.execute("SELECT * FROM orcamento_vez ORDER BY dono").fetchall()
        == vez_antes
    )
    reserva = b.reservar(UMA)
    assert reserva.numero == 2  # o número da admissão desfeita não foi consumido


def test_falha_no_meio_da_confirmacao_preserva_a_reserva(amb: Ambiente) -> None:
    livro = amb.livro("run-a")
    reserva = livro.reservar(UMA)
    amb.arm.tx.execute(
        "CREATE TEMP TRIGGER falha_sintetica BEFORE DELETE ON orcamento_reserva"
        " BEGIN SELECT RAISE(ABORT, 'falha_sintetica'); END"
    )
    with pytest.raises(ErroPersistencia):
        livro.confirmar(reserva, UMA)
    amb.arm.tx.execute("DROP TRIGGER falha_sintetica")
    assert livro.confirmado == Dimensoes() and livro.reservado == UMA
    assert gastos(amb) == []
    livro.confirmar(reserva, UMA)  # a mesma reserva segue valendo
    assert livro.confirmado == UMA


def test_a_reserva_dentro_de_uma_transacao_desfeita_some_com_ela(amb: Ambiente) -> None:
    livro = amb.livro("run-a")
    with pytest.raises(RuntimeError), amb.eventos.transacao():
        livro.reservar(UMA)
        raise RuntimeError("falha sintética depois da reserva")
    estado = amb.armazenamento_do_orcamento().estado()
    assert estado["admissoes"] == 0 and estado["reservas"] == 0


# ---------------------------------------------------------------- abrir e entradas
def test_abrir_de_novo_com_os_mesmos_limites_e_idempotente_e_com_outros_e_conflito(
    amb: Ambiente,
) -> None:
    amb.livro("run-a")
    amb.livro("run-b")
    with pytest.raises(ConflitoDeIdentidade):
        amb.livro("run-c", Dimensoes(acoes=11, ms=10**6, bytes=10**6))
    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        amb.arm.tx.execute("UPDATE orcamento SET limite_acoes = 99")
    assert amb.armazenamento_do_orcamento().estado()["limites"]["acoes"] == 10


def test_orcamento_nao_aberto_e_referencia_inexistente(amb: Ambiente) -> None:
    arm = amb.armazenamento_do_orcamento("nunca-aberto")
    with pytest.raises(ReferenciaInexistente):
        arm.estado()


@pytest.mark.parametrize(
    "chamada",
    [
        lambda o: o.abrir({"acoes": 1}),
        lambda o: o.abrir({n: -1 for n in DIMENSOES}),
        lambda o: o.abrir({n: True for n in DIMENSOES}),
        lambda o: o.reservar(
            "",
            {n: 0 for n in DIMENSOES},
            max_sem_admissao=1,
            validade_da_vez_s=1,
            validade_da_reserva_s=1,
        ),
        lambda o: o.reservar(
            "r",
            {n: 0 for n in DIMENSOES},
            max_sem_admissao=0,
            validade_da_vez_s=1,
            validade_da_reserva_s=1,
        ),
        lambda o: o.reservar(
            "r",
            {n: 0 for n in DIMENSOES},
            max_sem_admissao=1,
            validade_da_vez_s=0,
            validade_da_reserva_s=1,
        ),
        lambda o: o.reservar(
            "r",
            {n: 0 for n in DIMENSOES},
            max_sem_admissao=1,
            validade_da_vez_s=float("nan"),
            validade_da_reserva_s=1,
        ),
        lambda o: o.reservar(
            "r",
            {n: 0 for n in DIMENSOES},
            max_sem_admissao=1,
            validade_da_vez_s=1,
            validade_da_reserva_s=3601,
        ),
        lambda o: o.reservar(
            "r",
            {n: 0 for n in DIMENSOES},
            max_sem_admissao=1,
            validade_da_vez_s=1,
            validade_da_reserva_s=1e-9,
        ),
        lambda o: o.reservar(
            "x" * 201,
            {n: 0 for n in DIMENSOES},
            max_sem_admissao=1,
            validade_da_vez_s=1,
            validade_da_reserva_s=1,
        ),
        lambda o: o.vincular(
            0, dono="r", work_item_id="w", dono_do_lease="p", tentativa=1
        ),
        lambda o: o.vincular(
            1, dono="r", work_item_id="w", dono_do_lease="p", tentativa=0
        ),
        lambda o: o.confirmar(1, dono="r", gasto={"acoes": 1}),
        lambda o: o.liberar(True, dono="r"),
        lambda o: o.encerrar_vez(""),
    ],
)
def test_entradas_invalidas_do_adaptador_sao_recusadas_sem_gravar(
    amb: Ambiente, chamada: Any
) -> None:
    arm = amb.armazenamento_do_orcamento()
    with pytest.raises(ExecucaoInvalida):
        chamada(arm)
    assert amb.arm.tx.execute("SELECT count(*) FROM orcamento").fetchone()[0] == 0


def test_relogio_sem_fuso_e_recusado(arm: ArmazenamentoSqlite) -> None:
    from datetime import datetime

    orcamento = OrcamentoSqlite(
        arm,
        workspace_id=WS,
        orcamento_id=ORCAMENTO,
        relogio=lambda: datetime(2026, 12, 1),
    )
    with pytest.raises(ExecucaoInvalida):
        orcamento.abrir({n: 1 for n in DIMENSOES})
    with pytest.raises(ExecucaoInvalida):
        OrcamentoSqlite(arm, workspace_id="", orcamento_id=ORCAMENTO)


def test_lease_ilegivel_conta_como_vencido(amb: Ambiente) -> None:
    livro = amb.livro("run-1")
    reserva = livro.reservar(UMA)
    item = tomar_item(amb, "run-1")
    vincular(livro, reserva, item)
    amb.arm.tx.execute(
        "UPDATE work_item SET lease_expira_em = '2026-12-01T13:00:00' WHERE work_item_id = ?",
        (item.work_item_id,),
    )
    assert livro.reservado == Dimensoes()


def test_as_dimensoes_do_adaptador_sao_as_do_dominio() -> None:
    assert sqlite_orcamento.DIMENSOES == DIMENSOES


# ---------------------------------------------------------------- o livro com uma porta falsa
class PortaFalsa:
    """Armazenamento que devolve o que o teste mandar; para provar a validação das respostas."""

    def __init__(self, resposta: object = None, estado: object = None) -> None:
        self.resposta = resposta
        self.estado_lido = estado
        self.encerrados: list[str] = []

    def abrir(self, limites: Mapping[str, int]) -> None:
        return None

    def reservar(self, dono: str, estimativa: Mapping[str, int], **_: Any) -> Any:
        return self.resposta

    def vincular(self, reserva_id: int, **_: Any) -> bool:
        return True

    def confirmar(self, reserva_id: int, **_: Any) -> Any:
        return []

    def liberar(self, reserva_id: int, **_: Any) -> bool:
        return True

    def encerrar_vez(self, dono: str) -> None:
        self.encerrados.append(dono)

    def estado(self) -> Any:
        return self.estado_lido


def livro_falso(porta: PortaFalsa) -> BudgetLedger:
    return BudgetLedger(
        LIMITE, armazenamento=porta, dono="run-1", compartilhamento=compartilhamento()
    )


@pytest.mark.parametrize(
    "resposta",
    [
        None,
        {"situacao": "outra"},
        {"situacao": "reservada", "reserva_id": 0},
        {"situacao": "reservada", "reserva_id": True},
        {"situacao": "sem_saldo", "dimensoes": "acoes"},
        {"situacao": "sem_saldo", "dimensoes": ()},
        {"situacao": "sem_saldo", "dimensoes": ("dias",)},
    ],
)
def test_resposta_fora_do_contrato_do_armazenamento_e_recusada(
    resposta: object,
) -> None:
    with pytest.raises(OrquestracaoInvalida):
        livro_falso(PortaFalsa(resposta)).reservar(UMA)


@pytest.mark.parametrize(
    ("estado", "leitura"),
    [
        (None, lambda livro: livro.confirmado),
        ({"confirmado": {"acoes": 1}}, lambda livro: livro.confirmado),
        ({"reservado": None}, lambda livro: livro.reservado),
        ({"violacoes": "x"}, lambda livro: livro.violacoes),
        ({"violacoes": [{"dimensao": "acoes"}]}, lambda livro: livro.fechado),
    ],
)
def test_estado_fora_do_contrato_do_armazenamento_e_recusado(
    estado: object, leitura: Any
) -> None:
    with pytest.raises(OrquestracaoInvalida):
        leitura(livro_falso(PortaFalsa(estado=estado)))


def test_o_livro_compartilhado_traduz_cada_situacao() -> None:
    porta = PortaFalsa({"situacao": "fechado"})
    livro = livro_falso(porta)
    with pytest.raises(AdmissaoFechada):
        livro.reservar(UMA)
    porta.resposta = {"situacao": "aguardando_vez"}
    with pytest.raises(AguardandoVez):
        livro.reservar(UMA)
    porta.resposta = {"situacao": "sem_saldo", "dimensoes": ["ms"]}
    with pytest.raises(OrcamentoExcedido) as erro:
        livro.reservar(UMA)
    assert erro.value.dimensoes == ("ms",)
    porta.resposta = {"situacao": "reservada", "reserva_id": 7}
    reserva = livro.reservar(UMA)
    assert reserva.numero == 7 and livro.dono == "run-1"
    livro.vincular(reserva, work_item_id="w", dono_do_lease="p", tentativa=1)
    livro.confirmar(reserva, UMA)
    livro.encerrar()
    assert porta.encerrados == ["run-1"]


@pytest.mark.parametrize(
    "extras",
    [
        {"dono": "run-1"},
        {"compartilhamento": Compartilhamento(1, 1, 1)},
    ],
)
def test_dono_e_compartilhamento_sem_armazenamento_sao_recusados(
    extras: dict[str, Any],
) -> None:
    with pytest.raises(OrquestracaoInvalida):
        BudgetLedger(LIMITE, **extras)


@pytest.mark.parametrize(
    "extras",
    [
        {"dono": None, "compartilhamento": Compartilhamento(1, 1, 1)},
        {"dono": "", "compartilhamento": Compartilhamento(1, 1, 1)},
        {"dono": "run-1", "compartilhamento": None},
    ],
)
def test_o_livro_compartilhado_exige_dono_e_compartilhamento(
    extras: dict[str, Any],
) -> None:
    with pytest.raises(OrquestracaoInvalida):
        BudgetLedger(LIMITE, armazenamento=PortaFalsa(), **extras)


def test_o_livro_em_memoria_nao_vincula_e_encerrar_nao_faz_nada() -> None:
    livro = BudgetLedger(LIMITE)
    reserva = livro.reservar(UMA)
    with pytest.raises(OrquestracaoInvalida):
        livro.vincular(reserva, work_item_id="w", dono_do_lease="p", tentativa=1)
    livro.encerrar()
    assert livro.dono is None and livro.reservado == UMA


def test_reserva_de_outro_livro_nao_e_aceita_no_compartilhado(amb: Ambiente) -> None:
    a, b = amb.livro("run-a"), amb.livro("run-b")
    reserva = a.reservar(UMA)
    with pytest.raises(ReservaInvalida):
        b.confirmar(reserva, UMA)
    with pytest.raises(ReservaInvalida):
        b.vincular(reserva, work_item_id="w", dono_do_lease="p", tentativa=1)
    assert a.reservado == UMA
