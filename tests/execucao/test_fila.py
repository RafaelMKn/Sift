"""Fila durável (#146): enfileirar sem repetir, tomar com lease, checkpoint, retry e lease vencido.

Relógio injetado (`Relogio`): nenhum teste dorme. Só dados sintéticos.
"""

import dataclasses
import inspect
import math
from datetime import UTC, datetime, timedelta, timezone

import pytest
from execucao_sintetica import AGORA, WS_A, WS_B, levar_a

from raio_x.db import sqlite_execucao
from raio_x.erros import (
    ConflitoDeIdentidade,
    ExecucaoInvalida,
    LeaseInvalido,
    ReferenciaInexistente,
)
from raio_x.execucao import fila as modulo_fila
from raio_x.execucao.fila import (
    DURACAO_MAXIMA_LEASE_S,
    Fila,
)
from raio_x.execucao.modelo import ESTADOS_DO_ITEM, WorkItem

INICIO = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)


class Relogio:
    """Relógio de teste: só anda quando o teste manda."""

    def __init__(self, agora: datetime = INICIO) -> None:
        self.agora = agora

    def __call__(self) -> datetime:
        return self.agora

    def avancar(self, segundos: float) -> None:
        self.agora += timedelta(seconds=segundos)


class Ids:
    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return f"item-{self.n}"


@pytest.fixture
def relogio():
    return Relogio()


@pytest.fixture
def fila(arm, relogio):
    levar_a(arm, WS_A, "run-1", "rodando")
    return Fila(arm.execucao, WS_A, relogio=relogio, gerar_id=Ids())


def _enfileirar(fila, n=1, run="run-1", limite=3):
    return [
        fila.enfileirar(
            run, "coletar", f"dominio:{k}.example", "home", limite_tentativas=limite
        )[0]
        for k in range(n)
    ]


def _foto(arm):
    """Tudo o que a fila pode alterar, para provar que uma recusa não gravou nada."""
    return (
        arm.tx.execute("SELECT * FROM work_item ORDER BY rowid").fetchall(),
        arm.tx.execute("SELECT * FROM investigation_run ORDER BY rowid").fetchall(),
        arm.tx.execute("SELECT count(*) FROM run_event").fetchone()[0],
    )


# ------------------------------------------------------------ a porta e o adaptador dizem o mesmo
def test_o_adaptador_cumpre_a_porta_da_fila(arm):
    nomes = [
        nome
        for nome, _ in inspect.getmembers(
            modulo_fila.ArmazenamentoFila, inspect.isfunction
        )
        if not nome.startswith("_")
    ]
    for nome in (
        "tomar_work_item",
        "renovar_lease",
        "gravar_checkpoint",
        "concluir_work_item",
        "falhar_work_item",
        "liberar_leases_vencidos",
    ):
        assert nome in nomes
    for nome in nomes:
        porta = inspect.signature(getattr(modulo_fila.ArmazenamentoFila, nome))
        real = inspect.signature(getattr(type(arm.execucao), nome))
        assert list(porta.parameters) == list(real.parameters), nome


def test_os_estados_do_item_que_a_fila_usa_sao_os_do_modelo():
    assert set(modulo_fila.ESTADOS_QUE_A_FILA_USA) <= set(ESTADOS_DO_ITEM)
    assert (
        sqlite_execucao.ExecucaoSqlite._ESTADOS_DE_EXECUCAO_DA_FILA
        == modulo_fila.EXECUCAO_QUE_ENTREGA_ITENS
    )


# ------------------------------------------------------------ enfileirar (idempotência)
def test_enfileirar_cria_item_pendente_e_repetir_nao_cria_outro(fila, arm):
    item, criado = fila.enfileirar("run-1", "coletar", "dominio:a.example", "home")
    assert criado is True
    assert (item.estado, item.tentativas, item.dono, item.lease_expira_em) == (
        "pendente",
        0,
        None,
        None,
    )
    assert item.limite_tentativas == modulo_fila.LIMITE_TENTATIVAS_PADRAO
    antes = _foto(arm)
    de_novo, criado = fila.enfileirar(
        "run-1", "coletar", "dominio:a.example", "home", limite_tentativas=9
    )
    assert criado is False
    assert de_novo == item  # o mesmo id e o limite da primeira vez
    assert _foto(arm) == antes
    assert len(arm.execucao.listar_work_items(WS_A, "run-1")) == 1


def test_reenfileirar_item_concluido_nao_repete_o_trabalho(fila, arm):
    (item,) = _enfileirar(fila)
    tomado = fila.tomar("w1", duracao_lease_s=60)
    fila.concluir(tomado, resultado={"ok": True})
    concluido = arm.execucao.obter_work_item(WS_A, item.work_item_id)
    assert concluido["estado"] == "concluido"
    antes = _foto(arm)
    de_novo, criado = fila.enfileirar("run-1", "coletar", "dominio:0.example", "home")
    assert criado is False and de_novo.estado == "concluido"
    assert fila.tomar("w2", duracao_lease_s=60) is None
    assert _foto(arm) == antes


def test_reenfileirar_item_que_falhou_tambem_nao_o_reabre(fila, arm):
    _enfileirar(fila, limite=1)
    fila.falhar(fila.tomar("w1", duracao_lease_s=60))
    antes = _foto(arm)
    de_novo, criado = fila.enfileirar("run-1", "coletar", "dominio:0.example", "home")
    assert (criado, de_novo.estado) == (False, "falhou")
    assert _foto(arm) == antes


@pytest.mark.parametrize(
    "mudanca",
    [{"acao": "extrair"}, {"recurso": "dominio:b.example"}, {"escopo": "contato"}],
)
def test_outra_acao_recurso_ou_escopo_e_outro_item(fila, mudanca):
    (primeiro,) = _enfileirar(fila)
    chave = {"acao": "coletar", "recurso": "dominio:0.example", "escopo": "home"}
    chave.update(mudanca)
    segundo, criado = fila.enfileirar(
        "run-1", chave["acao"], chave["recurso"], chave["escopo"]
    )
    assert criado is True and segundo.work_item_id != primeiro.work_item_id


def test_a_mesma_chave_em_outra_execucao_ou_workspace_e_outro_item(arm, relogio):
    levar_a(arm, WS_A, "run-1", "rodando")
    levar_a(arm, WS_A, "run-2", "rodando")
    levar_a(arm, WS_B, "run-1", "rodando")
    ids = Ids()
    a = Fila(arm.execucao, WS_A, relogio=relogio, gerar_id=ids)
    b = Fila(arm.execucao, WS_B, relogio=relogio, gerar_id=ids)
    itens = [
        a.enfileirar("run-1", "coletar", "r", "e")[0],
        a.enfileirar("run-2", "coletar", "r", "e")[0],
        b.enfileirar("run-1", "coletar", "r", "e")[0],
    ]
    assert len({i.work_item_id for i in itens}) == 3


def test_enfileirar_em_execucao_inexistente_e_recusado_sem_gravar(fila, arm):
    antes = _foto(arm)
    with pytest.raises(ReferenciaInexistente):
        fila.enfileirar("nao-existe", "coletar", "r", "e")
    assert _foto(arm) == antes


@pytest.mark.parametrize("estado", ["cancelando", "cancelada", "concluida", "falhou"])
def test_execucao_que_terminou_nao_aceita_item_novo(fila, arm, estado):
    levar_a(arm, WS_A, f"run-{estado}", estado)
    antes = _foto(arm)
    with pytest.raises(ExecucaoInvalida, match="nenhum item novo"):
        fila.enfileirar(f"run-{estado}", "coletar", "r", "e")
    assert _foto(arm) == antes


@pytest.mark.parametrize("estado", ["na_fila", "pausando", "pausada"])
def test_execucao_ainda_viva_aceita_item_novo(fila, arm, estado):
    levar_a(arm, WS_A, f"run-{estado}", estado)
    assert fila.enfileirar(f"run-{estado}", "coletar", "r", "e")[1] is True


def test_item_ja_existente_de_execucao_terminada_e_devolvido_sem_efeito(fila, arm):
    _enfileirar(fila)
    fila.concluir(fila.tomar("w1", duracao_lease_s=60), resultado=None)
    arm.execucao.transicionar_execucao(
        WS_A,
        "run-1",
        estado_anterior="rodando",
        estado_novo="concluida",
        em=AGORA,
    )
    antes = _foto(arm)
    item, criado = fila.enfileirar("run-1", "coletar", "dominio:0.example", "home")
    assert (criado, item.estado) == (False, "concluido")
    assert _foto(arm) == antes


@pytest.mark.parametrize(
    "argumentos",
    [
        {"limite_tentativas": 0},
        {"limite_tentativas": -1},
        {"limite_tentativas": True},
        {"limite_tentativas": 1.5},
        {"limite_tentativas": "3"},
        {"limite_tentativas": None},
        {"acao": ""},
        {"recurso": ""},
        {"escopo": ""},
        {"acao": None},
        {"work_item_id": ""},
    ],
)
def test_enfileirar_com_entrada_invalida_e_recusado_sem_gravar(fila, arm, argumentos):
    pedido = {"acao": "coletar", "recurso": "r", "escopo": "e"}
    pedido.update(argumentos)
    antes = _foto(arm)
    with pytest.raises(ExecucaoInvalida):
        fila.enfileirar("run-1", **pedido)
    assert _foto(arm) == antes


def test_id_explicito_ja_usado_por_outro_trabalho_e_conflito_sem_efeito(fila, arm):
    fila.enfileirar("run-1", "coletar", "a", "e", work_item_id="fixo")
    antes = _foto(arm)
    with pytest.raises(ConflitoDeIdentidade):
        fila.enfileirar("run-1", "coletar", "b", "e", work_item_id="fixo")
    assert _foto(arm) == antes


# ------------------------------------------------------------ tomar
def test_tomar_da_o_item_mais_antigo_com_dono_validade_e_tentativa(fila, relogio):
    primeiro, segundo = _enfileirar(fila, 2)
    relogio.avancar(5)
    tomado = fila.tomar("w1", duracao_lease_s=30)
    assert tomado.work_item_id == primeiro.work_item_id
    assert (tomado.estado, tomado.dono, tomado.tentativas) == ("em_execucao", "w1", 1)
    assert tomado.lease_expira_em == "2026-12-01T12:00:35.000000+00:00"
    assert tomado.atualizado_em == "2026-12-01T12:00:05.000000+00:00"
    outro = fila.tomar("w2", duracao_lease_s=30)
    assert outro.work_item_id == segundo.work_item_id
    assert fila.tomar("w3", duracao_lease_s=30) is None


def test_tomar_sem_item_pronto_devolve_none_e_nao_grava(fila, arm):
    antes = _foto(arm)
    assert fila.tomar("w1", duracao_lease_s=30) is None
    assert _foto(arm) == antes


def test_item_com_lease_valido_nao_e_tomado_de_novo(fila, relogio):
    _enfileirar(fila)
    fila.tomar("w1", duracao_lease_s=30)
    relogio.avancar(29.999999)
    assert fila.tomar("w2", duracao_lease_s=30) is None


def test_lease_vencido_e_exatamente_na_validade(fila, relogio):
    _enfileirar(fila)
    fila.tomar("w1", duracao_lease_s=30)
    relogio.avancar(30)
    novo = fila.tomar("w2", duracao_lease_s=30)
    assert novo is not None and (novo.dono, novo.tentativas) == ("w2", 2)


def test_so_toma_item_de_execucao_rodando(fila, arm):
    for estado in ("na_fila", "pausando", "pausada"):
        levar_a(arm, WS_A, f"run-{estado}", estado)
        fila.enfileirar(f"run-{estado}", "coletar", "r", "e")
    assert fila.tomar("w1", duracao_lease_s=30) is None
    (item,) = _enfileirar(fila)
    assert fila.tomar("w1", duracao_lease_s=30).work_item_id == item.work_item_id


def test_pausar_a_execucao_interrompe_a_entrega_de_itens(fila, arm):
    _enfileirar(fila, 2)
    assert fila.tomar("w1", duracao_lease_s=30) is not None
    arm.execucao.transicionar_execucao(
        WS_A, "run-1", estado_anterior="rodando", estado_novo="pausando", em=AGORA
    )
    assert fila.tomar("w1", duracao_lease_s=30) is None


def test_tomar_filtra_pela_execucao_pedida(fila, arm):
    levar_a(arm, WS_A, "run-2", "rodando")
    _enfileirar(fila, 1, run="run-1")
    (do_2,) = _enfileirar(fila, 1, run="run-2")
    tomado = fila.tomar("w1", duracao_lease_s=30, investigation_run_id="run-2")
    assert tomado.work_item_id == do_2.work_item_id
    assert fila.tomar("w1", duracao_lease_s=30, investigation_run_id="run-2") is None


def test_tomar_nao_atravessa_workspaces(arm, relogio):
    levar_a(arm, WS_A, "run-1", "rodando")
    levar_a(arm, WS_B, "run-1", "rodando")
    a = Fila(arm.execucao, WS_A, relogio=relogio, gerar_id=Ids())
    b = Fila(arm.execucao, WS_B, relogio=relogio, gerar_id=Ids())
    a.enfileirar("run-1", "coletar", "r", "e")
    assert b.tomar("w1", duracao_lease_s=30) is None
    assert a.tomar("w1", duracao_lease_s=30) is not None


@pytest.mark.parametrize(
    "argumentos",
    [
        {"consumidor": ""},
        {"consumidor": None},
        {"consumidor": 7},
        {"consumidor": "x" * 201},
        {"duracao_lease_s": 0},
        {"duracao_lease_s": -1},
        {"duracao_lease_s": math.nan},
        {"duracao_lease_s": math.inf},
        {"duracao_lease_s": True},
        {"duracao_lease_s": "30"},
        {"duracao_lease_s": None},
        {"duracao_lease_s": DURACAO_MAXIMA_LEASE_S + 1},
        {"investigation_run_id": ""},
    ],
)
def test_tomar_com_entrada_invalida_e_recusado_sem_gravar(fila, arm, argumentos):
    _enfileirar(fila)
    pedido = {"consumidor": "w1", "duracao_lease_s": 30}
    pedido.update(argumentos)
    antes = _foto(arm)
    with pytest.raises(ExecucaoInvalida):
        fila.tomar(**pedido)
    assert _foto(arm) == antes


def test_relogio_sem_fuso_e_recusado(arm):
    levar_a(arm, WS_A, "run-1", "rodando")
    ingenuo = Fila(arm.execucao, WS_A, relogio=lambda: datetime(2026, 12, 1, 12, 0, 0))
    antes = _foto(arm)
    with pytest.raises(ExecucaoInvalida, match="fuso"):
        ingenuo.tomar("w1", duracao_lease_s=30)
    assert _foto(arm) == antes


def test_relogio_em_outro_fuso_e_normalizado_para_utc(arm):
    levar_a(arm, WS_A, "run-1", "rodando")
    menos_tres = timezone(timedelta(hours=-3))
    local = datetime(2026, 12, 1, 6, 0, 0, tzinfo=menos_tres)  # 09:00 UTC
    f = Fila(arm.execucao, WS_A, relogio=lambda: local, gerar_id=Ids())
    f.enfileirar("run-1", "coletar", "r", "e")
    tomado = f.tomar("w1", duracao_lease_s=10)
    assert tomado.lease_expira_em == "2026-12-01T09:00:10.000000+00:00"


# ------------------------------------------------------------ renovar, checkpoint, concluir, falhar
def test_renovar_estende_a_validade_e_mantem_o_dono(fila, relogio):
    _enfileirar(fila)
    tomado = fila.tomar("w1", duracao_lease_s=30)
    relogio.avancar(20)
    renovado = fila.renovar(tomado, duracao_lease_s=30)
    assert renovado.lease_expira_em == "2026-12-01T12:00:50.000000+00:00"
    assert (renovado.dono, renovado.tentativas) == ("w1", 1)
    relogio.avancar(25)  # passou da validade original, não da renovada
    assert fila.tomar("w2", duracao_lease_s=30) is None


def test_renovar_nao_encurta_a_validade(fila):
    _enfileirar(fila)
    tomado = fila.tomar("w1", duracao_lease_s=300)
    renovado = fila.renovar(tomado, duracao_lease_s=1)
    assert renovado.lease_expira_em == tomado.lease_expira_em


def test_checkpoint_e_resultado_parcial_substituem_os_anteriores(fila, arm):
    _enfileirar(fila)
    tomado = fila.tomar("w1", duracao_lease_s=30)
    um = fila.gravar_checkpoint(
        tomado, checkpoint={"passo": 1}, resultado_parcial={"achados": ["a"]}
    )
    assert (um.checkpoint, um.resultado_parcial) == (
        {"passo": 1},
        {"achados": ["a"]},
    )
    dois = fila.gravar_checkpoint(
        tomado, checkpoint={"passo": 2}, resultado_parcial={"achados": ["a", "b"]}
    )
    assert (dois.checkpoint, dois.resultado_parcial) == (
        {"passo": 2},
        {"achados": ["a", "b"]},
    )
    sem = fila.gravar_checkpoint(tomado, checkpoint=[3], resultado_parcial=None)
    assert (sem.checkpoint, sem.resultado_parcial) == ([3], None)
    lido = arm.execucao.obter_work_item(WS_A, tomado.work_item_id)
    assert (lido["checkpoint"], lido["resultado_parcial"], lido["estado"]) == (
        [3],
        None,
        "em_execucao",
    )


@pytest.mark.parametrize(
    "checkpoint",
    [None, {"x": math.nan}, {"x": object()}, {"x": "y" * 1_048_577}],
)
def test_checkpoint_invalido_e_recusado_sem_gravar(fila, arm, checkpoint):
    _enfileirar(fila)
    tomado = fila.tomar("w1", duracao_lease_s=30)
    antes = _foto(arm)
    with pytest.raises(ExecucaoInvalida):
        fila.gravar_checkpoint(tomado, checkpoint=checkpoint, resultado_parcial=None)
    assert _foto(arm) == antes


def test_resultado_parcial_invalido_e_recusado_sem_gravar(fila, arm):
    _enfileirar(fila)
    tomado = fila.tomar("w1", duracao_lease_s=30)
    antes = _foto(arm)
    with pytest.raises(ExecucaoInvalida):
        fila.gravar_checkpoint(
            tomado, checkpoint={"a": 1}, resultado_parcial={"x": object()}
        )
    with pytest.raises(ExecucaoInvalida):
        fila.concluir(tomado, resultado={"x": math.inf})
    assert _foto(arm) == antes


def test_concluir_grava_o_resultado_e_libera_o_dono(fila, arm):
    _enfileirar(fila)
    tomado = fila.tomar("w1", duracao_lease_s=30)
    fila.gravar_checkpoint(tomado, checkpoint={"p": 1}, resultado_parcial={"r": [1]})
    pronto = fila.concluir(tomado, resultado={"r": [1, 2]})
    assert (pronto.estado, pronto.dono, pronto.lease_expira_em) == (
        "concluido",
        None,
        None,
    )
    assert pronto.resultado_parcial == {
        "r": [1, 2]
    }  # um só valor: substituiu o parcial
    assert pronto.checkpoint == {"p": 1}
    assert pronto.tentativas == 1
    assert fila.tomar("w2", duracao_lease_s=30) is None


def test_falhar_antes_do_limite_devolve_o_item_a_fila_com_o_checkpoint(fila):
    _enfileirar(fila, limite=3)
    tomado = fila.tomar("w1", duracao_lease_s=30)
    fila.gravar_checkpoint(tomado, checkpoint={"p": 1}, resultado_parcial={"r": 1})
    devolvido = fila.falhar(tomado)
    assert (devolvido.estado, devolvido.dono, devolvido.lease_expira_em) == (
        "pendente",
        None,
        None,
    )
    assert (devolvido.tentativas, devolvido.checkpoint) == (1, {"p": 1})
    de_novo = fila.tomar("w2", duracao_lease_s=30)
    assert (de_novo.tentativas, de_novo.checkpoint, de_novo.resultado_parcial) == (
        2,
        {"p": 1},
        {"r": 1},
    )


# ------------------------------------------------------------ recusa de quem não é o dono vigente
def _preparar_tomado(fila):
    _enfileirar(fila)
    return fila.tomar("w1", duracao_lease_s=30)


OPERACOES = {
    "renovar": lambda f, i: f.renovar(i, duracao_lease_s=30),
    "checkpoint": lambda f, i: f.gravar_checkpoint(
        i, checkpoint={"p": 9}, resultado_parcial=None
    ),
    "concluir": lambda f, i: f.concluir(i, resultado={"r": 9}),
    "falhar": lambda f, i: f.falhar(i),
}


@pytest.mark.parametrize("operacao", sorted(OPERACOES))
def test_quem_nao_e_o_dono_vigente_e_recusado_sem_gravar(fila, arm, operacao):
    tomado = _preparar_tomado(fila)
    antes = _foto(arm)
    with pytest.raises(LeaseInvalido, match="dono vigente"):
        OPERACOES[operacao](fila, dataclasses.replace(tomado, dono="w2"))
    assert _foto(arm) == antes


@pytest.mark.parametrize("operacao", sorted(OPERACOES))
def test_tentativa_antiga_do_mesmo_dono_e_recusada_sem_gravar(fila, arm, operacao):
    """Um consumidor com o mesmo nome, mas de uma tentativa anterior, não escreve."""
    antigo = _preparar_tomado(fila)
    fila.falhar(antigo)
    atual = fila.tomar("w1", duracao_lease_s=30)  # o mesmo nome, agora na 2ª tentativa
    assert (atual.dono, atual.tentativas) == (antigo.dono, 2)
    antes = _foto(arm)
    with pytest.raises(LeaseInvalido):
        OPERACOES[operacao](fila, antigo)
    assert _foto(arm) == antes


@pytest.mark.parametrize("operacao", sorted(OPERACOES))
def test_lease_vencido_recusa_mesmo_sem_outro_dono_ter_tomado(
    fila, arm, relogio, operacao
):
    tomado = _preparar_tomado(fila)
    relogio.avancar(30)
    antes = _foto(arm)
    with pytest.raises(LeaseInvalido):
        OPERACOES[operacao](fila, tomado)
    assert _foto(arm) == antes


@pytest.mark.parametrize("operacao", sorted(OPERACOES))
def test_dono_antigo_e_recusado_depois_que_outro_tomou_o_item(
    fila, arm, relogio, operacao
):
    tomado = _preparar_tomado(fila)
    relogio.avancar(31)
    novo = fila.tomar("w2", duracao_lease_s=30)
    assert novo.dono == "w2"
    antes = _foto(arm)
    with pytest.raises(LeaseInvalido):
        OPERACOES[operacao](fila, tomado)
    assert _foto(arm) == antes
    # o dono novo continua podendo agir
    assert OPERACOES["renovar"](fila, novo).dono == "w2"


@pytest.mark.parametrize("operacao", sorted(OPERACOES))
def test_item_que_nao_esta_em_execucao_e_recusado(fila, arm, operacao):
    tomado = _preparar_tomado(fila)
    fila.concluir(tomado, resultado={"r": 1})
    antes = _foto(arm)
    with pytest.raises(LeaseInvalido):
        OPERACOES[operacao](fila, tomado)
    assert _foto(arm) == antes


@pytest.mark.parametrize("operacao", sorted(OPERACOES))
def test_item_inexistente_ou_de_outro_workspace_e_recusado(
    fila, arm, relogio, operacao
):
    tomado = _preparar_tomado(fila)
    levar_a(arm, WS_B, "run-1", "rodando")
    fila_b = Fila(arm.execucao, WS_B, relogio=relogio, gerar_id=Ids())
    antes = _foto(arm)
    with pytest.raises(ReferenciaInexistente):
        OPERACOES[operacao](fila_b, tomado)
    with pytest.raises(ReferenciaInexistente):
        OPERACOES[operacao](
            fila, dataclasses.replace(tomado, work_item_id="nao-existe")
        )
    assert _foto(arm) == antes


def test_a_mensagem_de_recusa_nao_traz_dono_nem_id(fila):
    tomado = _preparar_tomado(fila)
    with pytest.raises(LeaseInvalido) as erro:
        fila.concluir(dataclasses.replace(tomado, dono="segredo-do-dono"), resultado=1)
    assert "segredo-do-dono" not in str(erro.value)
    assert tomado.work_item_id not in str(erro.value)


@pytest.mark.parametrize(
    "mudanca",
    [
        {"work_item_id": ""},
        {"dono": ""},
        {"dono": None},
        {"tentativas": 0},
        {"tentativas": -1},
        {"tentativas": True},
        {"tentativas": "1"},
    ],
)
def test_item_malformado_nas_operacoes_e_recusado_sem_gravar(fila, arm, mudanca):
    tomado = _preparar_tomado(fila)
    antes = _foto(arm)
    for operacao in OPERACOES.values():
        with pytest.raises((ExecucaoInvalida, LeaseInvalido)):
            operacao(fila, dataclasses.replace(tomado, **mudanca))
    assert _foto(arm) == antes


@pytest.mark.parametrize(
    "duracao",
    [0, -5, math.nan, math.inf, True, "30", None, DURACAO_MAXIMA_LEASE_S + 1],
)
def test_renovar_com_validade_invalida_e_recusado_sem_gravar(fila, arm, duracao):
    tomado = _preparar_tomado(fila)
    antes = _foto(arm)
    with pytest.raises(ExecucaoInvalida):
        fila.renovar(tomado, duracao_lease_s=duracao)
    assert _foto(arm) == antes


# ------------------------------------------------------------ liberar vencidos
def test_liberar_vencidos_devolve_a_fila_e_falha_quem_gastou_as_tentativas(
    fila, arm, relogio
):
    a, b, c = _enfileirar(fila, 3, limite=1)
    b2 = fila.enfileirar("run-1", "coletar", "outro", "home", limite_tentativas=2)[0]
    t_a = fila.tomar("w1", duracao_lease_s=10)  # limite 1: gasta a única tentativa
    t_b = fila.tomar("w2", duracao_lease_s=100)  # lease longo: não vence
    t_c = fila.tomar("w3", duracao_lease_s=10)
    t_d = fila.tomar("w4", duracao_lease_s=10)  # limite 2: sobra uma tentativa
    assert {t_a.work_item_id, t_c.work_item_id} == {a.work_item_id, c.work_item_id}
    assert t_d.work_item_id == b2.work_item_id and t_b.work_item_id == b.work_item_id
    relogio.avancar(10)
    liberados = fila.liberar_vencidos()
    estados = {i.work_item_id: i.estado for i in liberados}
    assert estados == {
        a.work_item_id: "falhou",
        c.work_item_id: "falhou",
        b2.work_item_id: "pendente",
    }
    assert all(i.dono is None and i.lease_expira_em is None for i in liberados)
    assert arm.execucao.obter_work_item(WS_A, b.work_item_id)["estado"] == "em_execucao"
    assert fila.liberar_vencidos() == []  # idempotente


def test_liberar_vencidos_respeita_a_execucao_pedida(fila, arm, relogio):
    levar_a(arm, WS_A, "run-2", "rodando")
    _enfileirar(fila, 1, run="run-1")
    _enfileirar(fila, 1, run="run-2")
    fila.tomar("w1", duracao_lease_s=10, investigation_run_id="run-1")
    fila.tomar("w2", duracao_lease_s=10, investigation_run_id="run-2")
    relogio.avancar(10)
    liberados = fila.liberar_vencidos(investigation_run_id="run-2")
    assert [i.investigation_run_id for i in liberados] == ["run-2"]
    assert arm.execucao.listar_work_items(WS_A, "run-1")[0]["estado"] == "em_execucao"


def test_liberar_vencidos_nao_atravessa_workspaces(arm, relogio):
    levar_a(arm, WS_A, "run-1", "rodando")
    levar_a(arm, WS_B, "run-1", "rodando")
    a = Fila(arm.execucao, WS_A, relogio=relogio, gerar_id=Ids())
    b = Fila(arm.execucao, WS_B, relogio=relogio, gerar_id=Ids())
    a.enfileirar("run-1", "coletar", "r", "e")
    a.tomar("w1", duracao_lease_s=10)
    relogio.avancar(10)
    assert b.liberar_vencidos() == []
    assert len(a.liberar_vencidos()) == 1


def test_liberar_vencidos_sem_nada_vencido_nao_grava(fila, arm):
    _enfileirar(fila)
    fila.tomar("w1", duracao_lease_s=10)
    antes = _foto(arm)
    assert fila.liberar_vencidos() == []
    assert _foto(arm) == antes


def test_liberar_vencidos_com_execucao_invalida_e_recusado(fila):
    with pytest.raises(ExecucaoInvalida):
        fila.liberar_vencidos(investigation_run_id="")


# ------------------------------------------------------------ critério 2: consumidor morto no meio
PASSOS = ["coletar-a", "coletar-b", "coletar-c", "coletar-d", "coletar-e"]


def _consumir(fila, consumidor, feitos, *, morrer_depois_de=None):
    """Executa os passos que faltam a partir do checkpoint. Devolve o item, ou None se morreu."""
    item = fila.tomar(consumidor, duracao_lease_s=30)
    if item is None:
        return None
    ja = (item.checkpoint or {}).get("feitos", 0)
    resultado = item.resultado_parcial or {"achados": []}
    for numero in range(ja, len(PASSOS)):
        if morrer_depois_de is not None and numero == morrer_depois_de:
            return item  # o consumidor morre aqui: nada mais é gravado
        feitos.append((item.work_item_id, PASSOS[numero]))
        resultado = {"achados": [*resultado["achados"], PASSOS[numero]]}
        fila.gravar_checkpoint(
            item, checkpoint={"feitos": numero + 1}, resultado_parcial=resultado
        )
    return fila.concluir(item, resultado=resultado)


def test_consumidor_morto_no_meio_e_retomado_do_checkpoint_sem_repetir_passos(
    fila, arm, relogio
):
    (item,) = _enfileirar(fila, limite=3)
    feitos: list[tuple[str, str]] = []
    morto = _consumir(fila, "w1", feitos, morrer_depois_de=2)
    assert [p for _, p in feitos] == PASSOS[:2]
    # Enquanto o lease vale, ninguém mais pega o item.
    relogio.avancar(29)
    assert fila.tomar("w2", duracao_lease_s=30) is None
    relogio.avancar(1)
    pronto = _consumir(fila, "w2", feitos)
    assert pronto.estado == "concluido" and pronto.tentativas == 2
    # Cada passo foi feito exatamente uma vez, na ordem, e o resultado não tem duplicata.
    assert [p for _, p in feitos] == PASSOS
    assert pronto.resultado_parcial == {"achados": PASSOS}
    assert len(arm.execucao.listar_work_items(WS_A, "run-1")) == 1
    # O consumidor que morreu e voltou tarde não consegue mais escrever.
    antes = _foto(arm)
    with pytest.raises(LeaseInvalido):
        fila.concluir(morto, resultado={"achados": ["lixo"]})
    with pytest.raises(LeaseInvalido):
        fila.gravar_checkpoint(morto, checkpoint={"feitos": 99}, resultado_parcial=None)
    assert _foto(arm) == antes
    assert arm.execucao.obter_work_item(WS_A, item.work_item_id)["checkpoint"] == {
        "feitos": 5
    }


def test_consumidor_que_renova_nao_perde_o_item_enquanto_trabalha(fila, relogio):
    _enfileirar(fila)
    item = fila.tomar("w1", duracao_lease_s=30)
    for _ in range(5):
        relogio.avancar(20)
        item = fila.renovar(item, duracao_lease_s=30)
        assert fila.tomar("w2", duracao_lease_s=30) is None
    assert fila.concluir(item, resultado=1).estado == "concluido"


# ------------------------------------------------------------ critério 3: retry com limite
def test_retry_respeita_o_limite_e_nao_duplica_o_resultado(fila, arm):
    (item,) = _enfileirar(fila, limite=3)
    execucoes = 0
    estados = []
    while (tomado := fila.tomar("w1", duracao_lease_s=30)) is not None:
        execucoes += 1
        fila.gravar_checkpoint(
            tomado,
            checkpoint={"tentativa": execucoes},
            resultado_parcial={"saida": execucoes},
        )
        estados.append(fila.falhar(tomado).estado)  # falha forçada
    assert execucoes == 3  # exatamente o limite do item
    assert estados == ["pendente", "pendente", "falhou"]
    final = arm.execucao.obter_work_item(WS_A, item.work_item_id)
    assert (final["estado"], final["tentativas"], final["limite_tentativas"]) == (
        "falhou",
        3,
        3,
    )
    assert (final["dono"], final["lease_expira_em"]) == (None, None)
    # Um só item, um só resultado (o da última tentativa), e nada volta a ser entregue.
    assert len(arm.execucao.listar_work_items(WS_A, "run-1")) == 1
    assert final["resultado_parcial"] == {"saida": 3}
    assert fila.tomar("w2", duracao_lease_s=30) is None
    assert fila.liberar_vencidos() == []


def test_retry_depois_de_falha_seguida_de_sucesso_nao_repete_o_item(fila, arm):
    (item,) = _enfileirar(fila, limite=3)
    fila.falhar(fila.tomar("w1", duracao_lease_s=30))
    ok = fila.tomar("w1", duracao_lease_s=30)
    fila.concluir(ok, resultado={"r": 1})
    assert fila.tomar("w1", duracao_lease_s=30) is None
    final = arm.execucao.obter_work_item(WS_A, item.work_item_id)
    assert (final["estado"], final["tentativas"], final["resultado_parcial"]) == (
        "concluido",
        2,
        {"r": 1},
    )


def test_lease_vencido_tambem_gasta_tentativa_e_para_no_limite(fila, arm, relogio):
    (item,) = _enfileirar(fila, limite=2)
    fila.tomar("w1", duracao_lease_s=10)
    relogio.avancar(10)
    fila.tomar("w2", duracao_lease_s=10)  # 2ª e última tentativa
    relogio.avancar(10)
    assert fila.tomar("w3", duracao_lease_s=10) is None  # esgotado: vira `falhou`
    final = arm.execucao.obter_work_item(WS_A, item.work_item_id)
    assert (final["estado"], final["tentativas"]) == ("falhou", 2)


def test_toda_tentativa_cabe_no_limite_do_banco(fila, arm, relogio):
    """`tentativas <= limite_tentativas` é CHECK do banco: a fila nunca o viola."""
    (item,) = _enfileirar(fila, limite=1)
    fila.tomar("w1", duracao_lease_s=10)
    relogio.avancar(10)
    assert fila.tomar("w2", duracao_lease_s=10) is None
    assert arm.execucao.obter_work_item(WS_A, item.work_item_id)["tentativas"] == 1


# ------------------------------------------------------------ decisão e efeito sob a mesma transação
def test_a_fila_nao_deixa_transacao_aberta(fila, arm):
    _enfileirar(fila)
    tomado = fila.tomar("w1", duracao_lease_s=30)
    fila.renovar(tomado, duracao_lease_s=30)
    fila.gravar_checkpoint(tomado, checkpoint={"a": 1}, resultado_parcial=None)
    fila.falhar(tomado)
    fila.liberar_vencidos()
    assert not arm.tx.in_transaction


def test_dentro_de_transacao_do_chamador_a_fila_se_junta_a_ela(fila, arm):
    (item,) = _enfileirar(fila)
    with pytest.raises(RuntimeError, match="desfaz"), arm.execucao.transacao():
        fila.tomar("w1", duracao_lease_s=30)
        raise RuntimeError("desfaz tudo")
    assert arm.execucao.obter_work_item(WS_A, item.work_item_id)["estado"] == "pendente"


def test_item_devolvido_e_um_workitem_do_modelo(fila):
    (item,) = _enfileirar(fila)
    assert isinstance(item, WorkItem)
    assert isinstance(fila.tomar("w1", duracao_lease_s=30), WorkItem)


def test_o_relogio_padrao_e_o_utc_de_verdade(arm):
    levar_a(arm, WS_A, "run-1", "rodando")
    real = Fila(arm.execucao, WS_A)
    real.enfileirar("run-1", "coletar", "r", "e")
    tomado = real.tomar("w1", duracao_lease_s=60)
    assert tomado.lease_expira_em.endswith("+00:00")
    assert datetime.fromisoformat(tomado.lease_expira_em) > datetime.now(UTC)


def test_chave_existente_com_id_de_outro_item_e_conflito_sem_efeito(fila, arm):
    fila.enfileirar("run-1", "coletar", "a", "e", work_item_id="id-a")
    fila.enfileirar("run-1", "coletar", "b", "e", work_item_id="id-b")
    antes = _foto(arm)
    with pytest.raises(ConflitoDeIdentidade):
        fila.enfileirar("run-1", "coletar", "a", "e", work_item_id="id-b")
    assert _foto(arm) == antes
    # o mesmo id, ou um id livre, é só a repetição do pedido
    assert (
        fila.enfileirar("run-1", "coletar", "a", "e", work_item_id="id-a")[1] is False
    )
    assert (
        fila.enfileirar("run-1", "coletar", "a", "e", work_item_id="livre")[1] is False
    )


def test_operacao_com_algo_que_nao_e_o_item_entregue_e_recusada(fila):
    for operacao in OPERACOES.values():
        with pytest.raises(ExecucaoInvalida, match="que a fila entregou"):
            operacao(fila, {"work_item_id": "x", "dono": "w1", "tentativas": 1})


# ------------------------------------------------------------ o adaptador recusa sozinho (sem passar pela Fila)
CANONICO = "2026-12-01T12:00:00.000000+00:00"
DEPOIS_CANONICO = "2026-12-01T12:01:00.000000+00:00"


@pytest.mark.parametrize(
    "instante",
    [
        "2026-12-01T12:00:00+00:00",  # sem microssegundos
        "2026-12-01T12:00:00.000000Z",
        "2026-12-01T09:00:00.000000-03:00",  # outro fuso
        "2026-13-01T12:00:00.000000+00:00",  # mês inexistente
        "2026-12-01 12:00:00.000000+00:00",
        "",
        None,
        20261201,
    ],
)
def test_adaptador_recusa_instante_fora_do_formato_canonico(arm, instante):
    levar_a(arm, WS_A, "run-1", "rodando")
    antes = _foto(arm)
    with pytest.raises(ExecucaoInvalida, match="canônico"):
        arm.execucao.tomar_work_item(
            WS_A, "w1", agora=instante, lease_expira_em=DEPOIS_CANONICO
        )
    with pytest.raises(ExecucaoInvalida, match="canônico"):
        arm.execucao.tomar_work_item(
            WS_A, "w1", agora=CANONICO, lease_expira_em=instante
        )
    with pytest.raises(ExecucaoInvalida, match="canônico"):
        arm.execucao.liberar_leases_vencidos(WS_A, agora=instante)
    assert _foto(arm) == antes


@pytest.mark.parametrize("fim", [CANONICO, "2026-12-01T11:59:59.999999+00:00"])
def test_adaptador_recusa_validade_que_nao_e_posterior_a_agora(arm, fim):
    levar_a(arm, WS_A, "run-1", "rodando")
    antes = _foto(arm)
    with pytest.raises(ExecucaoInvalida, match="posterior"):
        arm.execucao.tomar_work_item(WS_A, "w1", agora=CANONICO, lease_expira_em=fim)
    with pytest.raises(ExecucaoInvalida, match="posterior"):
        arm.execucao.renovar_lease(
            WS_A,
            "i",
            dono="w1",
            tentativa=1,
            agora=CANONICO,
            lease_expira_em=fim,
        )
    assert _foto(arm) == antes


@pytest.mark.parametrize(
    "mudanca",
    [
        {"dono": ""},
        {"dono": "x" * 201},
        {"dono": 3},
        {"tentativa": 0},
        {"tentativa": -2},
        {"tentativa": True},
        {"tentativa": 1.0},
        {"work_item_id": ""},
        {"agora": "ontem"},
    ],
)
def test_adaptador_recusa_posse_malformada_em_toda_operacao(arm, fila, mudanca):
    _enfileirar(fila)
    tomado = fila.tomar("w1", duracao_lease_s=60)
    base = {
        "work_item_id": tomado.work_item_id,
        "dono": "w1",
        "tentativa": 1,
        "agora": CANONICO,
    }
    base.update(mudanca)
    ident, comuns = base.pop("work_item_id"), base
    antes = _foto(arm)
    chamadas = [
        lambda: arm.execucao.renovar_lease(
            WS_A, ident, **comuns, lease_expira_em=DEPOIS_CANONICO
        ),
        lambda: arm.execucao.gravar_checkpoint(
            WS_A, ident, **comuns, checkpoint={"a": 1}, resultado_parcial=None
        ),
        lambda: arm.execucao.concluir_work_item(WS_A, ident, **comuns, resultado=None),
        lambda: arm.execucao.falhar_work_item(WS_A, ident, **comuns),
    ]
    for chamada in chamadas:
        with pytest.raises(ExecucaoInvalida):
            chamada()
    assert _foto(arm) == antes


def test_adaptador_exige_run_id_nao_vazio_ao_filtrar(arm):
    for chamada in (
        lambda: arm.execucao.tomar_work_item(
            WS_A,
            "w1",
            agora=CANONICO,
            lease_expira_em=DEPOIS_CANONICO,
            investigation_run_id="",
        ),
        lambda: arm.execucao.liberar_leases_vencidos(
            WS_A, agora=CANONICO, investigation_run_id=""
        ),
    ):
        with pytest.raises(ExecucaoInvalida):
            chamada()
