"""Recuperação após reinício (#147): nada fica preso em `rodando`, nenhum item terminado é refeito.

O reinício é simulado fechando o armazenamento e abrindo outro sobre a mesma pasta, com um
processo "novo" (outro `Ciclo`, outro relógio). Os leases dos itens são datas fixas do relógio
injetado: nada dorme.
"""

from datetime import timedelta

import pytest
from ciclo_sintetico import (
    INICIO,
    Ids,
    Relogio,
    criar_itens,
    eventos,
    executar,
    montar,
    nomes,
    sequencias,
    tomar,
    terminar,
)
from execucao_sintetica import WS_A, WS_B

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.erros import ExecucaoInvalida
from raio_x.execucao.ciclo import Ciclo

LEASE_VENCIDO = "2026-12-01T12:00:30+00:00"  # antes de INICIO + 1 h
LEASE_VALIDO = "2026-12-01T14:00:00+00:00"  # depois de INICIO + 1 h


def _estado(arm, run_id, ws=WS_A):
    return arm.execucao.obter_execucao(ws, run_id)["estado"]


def _levar(ciclo, ws, run_id, estado):
    ciclo.criar_avulsa(ws, investigation_run_id=run_id)
    passos = {
        "na_fila": [],
        "rodando": [ciclo.iniciar],
        "pausando": [ciclo.iniciar, ciclo.pedir_pausa],
        "cancelando": [ciclo.iniciar, ciclo.pedir_cancelamento],
        "pausada": [ciclo.pedir_pausa],
        "concluida": [ciclo.iniciar, ciclo.concluir],
    }[estado]
    for passo in passos:
        passo(ws, run_id)


def _reiniciar(pasta, arm_antigo):
    """Fecha o armazenamento e abre outro, com ciclo e relógio novos, uma hora depois."""
    arm_antigo.fechar()
    novo = ArmazenamentoSqlite.abrir(pasta)
    relogio = Relogio(INICIO + timedelta(hours=1))
    return novo, Ciclo(novo.execucao, agora=relogio, gerar_id=Ids("pos")), relogio


@pytest.fixture
def pasta(tmp_path):
    return tmp_path / "dados"


def test_reinicio_simulado_nao_deixa_execucao_presa_e_nao_repete_item(pasta):
    arm = ArmazenamentoSqlite.abrir(pasta)
    try:
        ciclo, _ = montar(arm)
        # A: rodando com 4 itens; o 1º terminou, o 2º estava em execução quando o processo caiu.
        _levar(ciclo, WS_A, "run-a", "na_fila")
        itens = criar_itens(arm, "run-a", 4)
        ciclo.iniciar(WS_A, "run-a")
        tomar(arm, itens[0], LEASE_VALIDO)
        terminar(arm, ciclo, itens[0], resultado={"achado": "parcial"})
        tomar(arm, itens[1], LEASE_VENCIDO)
        # B: pausa pedida e C: cancelamento pedido, ambos sem ninguém para fechar.
        _levar(ciclo, WS_A, "run-b", "pausando")
        _levar(ciclo, WS_A, "run-c", "cancelando")
        # Quem não está em estado a recuperar não muda.
        _levar(ciclo, WS_A, "run-d", "pausada")
        _levar(ciclo, WS_A, "run-e", "concluida")
        _levar(ciclo, WS_A, "run-f", "na_fila")
        # Outro Workspace.
        _levar(ciclo, WS_B, "run-g", "rodando")
        arm, ciclo, relogio = _reiniciar(pasta, arm)

        relatorio = ciclo.recuperar_apos_reinicio()

        assert {
            (r.workspace_id, r.investigation_run_id): (
                r.estado_anterior,
                r.estado_final,
            )
            for r in relatorio.recuperadas
        } == {
            (WS_A, "run-a"): ("rodando", "na_fila"),
            (WS_A, "run-b"): ("pausando", "pausada"),
            (WS_A, "run-c"): ("cancelando", "cancelada"),
            (WS_B, "run-g"): ("rodando", "na_fila"),
        }
        assert relatorio.mantidas == ()
        assert [_estado(arm, r) for r in ("run-a", "run-b", "run-c", "run-d", "run-e", "run-f")] == [
            "na_fila", "pausada", "cancelada", "pausada", "concluida", "na_fila",
        ]  # fmt: skip
        assert _estado(arm, "run-g", WS_B) == "na_fila"
        for run, ws in (
            ("run-a", WS_A),
            ("run-b", WS_A),
            ("run-c", WS_A),
            ("run-g", WS_B),
        ):
            assert _estado(arm, run, ws) not in {"rodando", "pausando", "cancelando"}
        assert arm.execucao.obter_execucao(WS_A, "run-c")["terminada_em"] is not None

        # O item terminado continua terminado, com o resultado parcial; o em execução com lease
        # vencido é da fila (#146) liberar, o que se simula aqui por SQL.
        primeiro = arm.execucao.obter_work_item(WS_A, itens[0])
        assert (primeiro["estado"], primeiro["resultado_parcial"]) == (
            "concluido",
            {"achado": "parcial"},
        )
        arm.tx.execute(
            "UPDATE work_item SET estado = 'pendente', dono = NULL, lease_expira_em = NULL WHERE work_item_id = ?",
            (itens[1],),
        )

        # A execução volta à fila, é iniciada de novo e termina: só os 3 itens que faltavam rodam.
        ciclo.iniciar(WS_A, "run-a")
        assert executar(arm, ciclo, "run-a") == itens[1:]
        assert _estado(arm, "run-a") == "concluida"
        assert (
            arm.execucao.obter_work_item(WS_A, itens[0])["tentativas"] == 1
        )  # nunca repetido
        assert [i["estado"] for i in arm.execucao.listar_work_items(WS_A, "run-a")] == [
            "concluido"
        ] * 4
    finally:
        arm.fechar()


def test_eventos_e_resultados_parciais_persistem_com_sequencia_continua_depois_do_reinicio(
    pasta,
):
    arm = ArmazenamentoSqlite.abrir(pasta)
    ciclo, _ = montar(arm)
    _levar(ciclo, WS_A, "run-a", "na_fila")
    itens = criar_itens(arm, "run-a", 3)
    ciclo.iniciar(WS_A, "run-a")
    executar(
        arm,
        ciclo,
        "run-a",
        durante=lambda item: (
            ciclo.pedir_pausa(WS_A, "run-a") if item == itens[0] else None
        ),
    )
    antes = eventos(
        arm, "run-a"
    )  # criada, iniciada, item, pausa pedida (no meio do item), item, pausada
    assert nomes(arm, "run-a")[-1] == "execucao_pausada"
    # Cai com a execução em `rodando` de outra, para a recuperação acrescentar eventos à de cima.
    _levar(ciclo, WS_A, "run-b", "rodando")
    arm, ciclo, _ = _reiniciar(pasta, arm)
    try:
        # A leitura depois do reinício vê o que foi gravado antes.
        assert eventos(arm, "run-a") == antes
        assert arm.execucao.obter_work_item(WS_A, itens[0])["resultado_parcial"] == {
            "item": itens[0]
        }
        ciclo.recuperar_apos_reinicio()
        ciclo.retomar(WS_A, "run-a")
        ciclo.iniciar(WS_A, "run-a")
        executar(arm, ciclo, "run-a")
        tudo = eventos(arm, "run-a")
        assert tudo[: len(antes)] == antes  # só de acréscimo
        assert [e["sequencia"] for e in tudo] == list(range(1, len(tudo) + 1))
        assert nomes(arm, "run-a")[-1] == "execucao_concluida"
        assert [
            i["resultado_parcial"]
            for i in arm.execucao.listar_work_items(WS_A, "run-a")
        ] == [{"item": i} for i in itens]
        # A execução que estava rodando ganhou a cadeia da recuperação, contínua e sem buraco.
        assert nomes(arm, "run-b") == [
            "execucao_criada",
            "execucao_iniciada",
            "execucao_pausa_pedida",
            "execucao_pausada",
            "execucao_retomada",
        ]
        assert sequencias(arm, "run-b") == [1, 2, 3, 4, 5]
        cadeia = [e["carga"] for e in eventos(arm, "run-b")[2:]]
        assert {c["origem"] for c in cadeia} == {"recuperacao"}
        assert [(c["estado_anterior"], c["estado_novo"]) for c in cadeia] == [
            ("rodando", "pausando"),
            ("pausando", "pausada"),
            ("pausada", "na_fila"),
        ]
    finally:
        arm.fechar()


def test_a_recuperacao_e_idempotente_e_nao_mexe_em_iniciada_em(pasta):
    arm = ArmazenamentoSqlite.abrir(pasta)
    ciclo, _ = montar(arm)
    _levar(ciclo, WS_A, "run-a", "rodando")
    iniciada = arm.execucao.obter_execucao(WS_A, "run-a")["iniciada_em"]
    arm, ciclo, _ = _reiniciar(pasta, arm)
    try:
        assert len(ciclo.recuperar_apos_reinicio().recuperadas) == 1
        antes = eventos(arm, "run-a")
        segunda = ciclo.recuperar_apos_reinicio()
        assert (segunda.recuperadas, segunda.mantidas) == ((), ())
        assert eventos(arm, "run-a") == antes
        assert arm.execucao.obter_execucao(WS_A, "run-a")["iniciada_em"] == iniciada
    finally:
        arm.fechar()


def test_lease_valido_mantem_a_execucao_e_lease_ilegivel_ou_sem_fuso_conta_como_vencido(
    pasta,
):
    arm = ArmazenamentoSqlite.abrir(pasta)
    ciclo, _ = montar(arm)
    for run, lease in (
        ("run-valido", LEASE_VALIDO),
        ("run-vencido", LEASE_VENCIDO),
        ("run-ilegivel", "isto nao e uma data"),
        ("run-sem-fuso", "2026-12-01T23:00:00"),
    ):
        _levar(ciclo, WS_A, run, "na_fila")
        [item] = criar_itens(arm, run, 1)
        ciclo.iniciar(WS_A, run)
        tomar(arm, item, lease)
    _levar(ciclo, WS_A, "run-sem-item", "rodando")
    arm, ciclo, _ = _reiniciar(pasta, arm)
    try:
        relatorio = ciclo.recuperar_apos_reinicio()
        assert relatorio.mantidas == ((WS_A, "run-valido"),)
        assert sorted(r.investigation_run_id for r in relatorio.recuperadas) == [
            "run-ilegivel", "run-sem-fuso", "run-sem-item", "run-vencido",
        ]  # fmt: skip
        assert _estado(arm, "run-valido") == "rodando"
        assert nomes(arm, "run-valido") == [
            "execucao_criada",
            "execucao_iniciada",
        ]  # a mantida não ganhou evento
    finally:
        arm.fechar()


def test_recuperar_so_os_workspaces_pedidos(pasta):
    arm = ArmazenamentoSqlite.abrir(pasta)
    ciclo, _ = montar(arm)
    _levar(ciclo, WS_A, "run-a", "rodando")
    _levar(ciclo, WS_B, "run-b", "rodando")
    arm, ciclo, _ = _reiniciar(pasta, arm)
    try:
        feitas = ciclo.recuperar_apos_reinicio([WS_B]).recuperadas
        assert [(r.workspace_id, r.investigation_run_id) for r in feitas] == [
            (WS_B, "run-b")
        ]
        assert _estado(arm, "run-a") == "rodando"
        with pytest.raises(ExecucaoInvalida):
            ciclo.recuperar_apos_reinicio([""])
        assert _estado(arm, "run-a") == "rodando"
    finally:
        arm.fechar()


def test_falha_no_meio_da_cadeia_desfaz_tudo_e_a_execucao_continua_a_recuperar(pasta):
    arm = ArmazenamentoSqlite.abrir(pasta)
    ciclo, _ = montar(arm)
    _levar(ciclo, WS_A, "run-a", "rodando")
    arm, _, relogio = _reiniciar(pasta, arm)
    try:
        chamadas = []

        def id_que_falha():
            chamadas.append(1)
            if len(chamadas) == 3:  # o evento da 3ª transição da cadeia
                raise RuntimeError("falha injetada")
            return f"ev-{len(chamadas)}"

        com_falha = Ciclo(arm.execucao, agora=relogio, gerar_id=id_que_falha)
        antes = (arm.execucao.obter_execucao(WS_A, "run-a"), eventos(arm, "run-a"))
        with pytest.raises(RuntimeError):
            com_falha.recuperar_apos_reinicio()
        assert (
            arm.execucao.obter_execucao(WS_A, "run-a"),
            eventos(arm, "run-a"),
        ) == antes
        assert not arm.tx.in_transaction
        # Sem a falha, a mesma execução se recupera.
        ok = Ciclo(arm.execucao, agora=relogio, gerar_id=Ids("ok"))
        assert [r.estado_final for r in ok.recuperar_apos_reinicio().recuperadas] == [
            "na_fila"
        ]
    finally:
        arm.fechar()


# ---------------------------------------------------------------- leituras que o adaptador ganhou (#147)
def test_as_leituras_do_adaptador_filtram_por_workspace_e_recusam_estado_invalido(arm):
    ciclo, _ = montar(arm)
    _levar(ciclo, WS_A, "run-a", "rodando")
    _levar(ciclo, WS_A, "run-b", "na_fila")
    _levar(ciclo, WS_B, "run-c", "pausando")
    execucao = arm.execucao
    assert [
        e["investigation_run_id"]
        for e in execucao.listar_execucoes_por_estado(WS_A, ("rodando", "pausando"))
    ] == ["run-a"]
    assert [
        e["investigation_run_id"]
        for e in execucao.listar_execucoes_por_estado(WS_A, ("na_fila", "rodando"))
    ] == ["run-a", "run-b"]
    assert execucao.listar_workspaces_com_execucao_em(("rodando", "pausando")) == [
        WS_A,
        WS_B,
    ]
    assert execucao.listar_workspaces_com_execucao_em(("na_fila",)) == [WS_A]
    for invalido in ((), ("rodando", "voando"), ("",)):
        with pytest.raises(ExecucaoInvalida):
            execucao.listar_execucoes_por_estado(WS_A, invalido)
        with pytest.raises(ExecucaoInvalida):
            execucao.listar_workspaces_com_execucao_em(invalido)


def test_os_estados_do_adaptador_sao_os_do_modelo(arm):
    from raio_x.execucao.modelo import ESTADOS

    assert tuple(type(arm.execucao)._ESTADOS_DA_EXECUCAO) == ESTADOS


def test_o_adaptador_cumpre_a_porta_do_ciclo(arm):
    import inspect

    from raio_x.execucao.ciclo import ArmazenamentoCiclo

    for nome, funcao in inspect.getmembers(ArmazenamentoCiclo, inspect.isfunction):
        if nome.startswith("_"):
            continue
        da_porta = list(inspect.signature(funcao).parameters)[1:]  # sem `self`
        assert da_porta == list(
            inspect.signature(getattr(arm.execucao, nome)).parameters
        ), nome
