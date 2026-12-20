"""Adaptador SQLite dos lotes e do lote ativo (#195, migração 0006).

Só dados sintéticos: ids, nomes e domínios reservados (RFC 2606).
"""

import sqlite3

import pytest
from sinteticos import WS_A, WS_B

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.erros import ErroPersistencia

AGORA = "2026-12-01T12:00:00+00:00"
DEPOIS = "2026-12-01T12:05:00+00:00"


def _lote(lote_id, estado="na_fila", **campos):
    base = {
        "lote_id": lote_id,
        "arquivo_original": "contatos.csv",
        "criado_em": AGORA,
        "terminado_em": None,
        "total_urls": 3,
        "ignoradas": 1,
        "coluna_url": "website",
        "estado": estado,
        "erro": None,
        "tarefa_id": None,
        "pasta": f"lotes/{lote_id}",
    }
    return {**base, **campos}


@pytest.fixture
def arm(tmp_path):
    armazenamento = ArmazenamentoSqlite.abrir(tmp_path)
    yield armazenamento
    armazenamento.fechar()


@pytest.fixture
def lotes(arm):
    """O adaptador com o Workspace A já importado (vazio, sem ativo)."""
    assert arm.execucao.importar_lotes(WS_A, [], None, AGORA) == 0
    return arm.execucao


def test_a_importacao_acontece_uma_vez_e_depois_o_arquivo_nao_volta(arm):
    execucao = arm.execucao
    assert execucao.lotes_importados(WS_A) is False
    antigos = [_lote("L1", "concluido"), _lote("L2", "falhou", erro="x")]
    assert execucao.importar_lotes(WS_A, antigos, "L1", AGORA) == 2
    assert execucao.lotes_importados(WS_A) is True
    assert execucao.lote_ativo(WS_A) == "L1"
    # Uma segunda importação (outro processo que chegou depois) não muda nada.
    assert execucao.importar_lotes(WS_A, [_lote("L3")], "L3", DEPOIS) == 0
    assert [x["lote_id"] for x in execucao.listar_lotes(WS_A)] == ["L1", "L2"]
    assert execucao.lote_ativo(WS_A) == "L1"


def test_importacao_com_lote_invalido_nao_deixa_nada(arm):
    execucao = arm.execucao
    with pytest.raises(ErroPersistencia):
        execucao.importar_lotes(
            WS_A, [_lote("L1"), _lote("L2", estado="inventado")], None, AGORA
        )
    assert execucao.lotes_importados(WS_A) is False
    assert execucao.listar_lotes(WS_A) == []


def test_sem_importacao_nenhuma_escrita_vale(arm):
    execucao = arm.execucao
    with pytest.raises(ErroPersistencia, match="importado"):
        execucao.registrar_lote(WS_A, _lote("L1"))
    with pytest.raises(ErroPersistencia, match="importado"):
        execucao.concluir_lote(WS_A, "L1", DEPOIS)
    with pytest.raises(ErroPersistencia, match="importado"):
        execucao.ativar_lote(WS_A, "L1")


def test_registrar_recusa_lote_repetido_e_lote_fora_do_formato(lotes):
    lotes.registrar_lote(WS_A, _lote("L1"))
    with pytest.raises(ErroPersistencia):
        lotes.registrar_lote(WS_A, _lote("L1"))
    with pytest.raises(ErroPersistencia):  # a pasta é sempre `lotes/<id>`
        lotes.registrar_lote(WS_A, _lote("L2", pasta="lotes/outro"))
    assert [x["lote_id"] for x in lotes.listar_lotes(WS_A)] == ["L1"]


def test_concluir_e_idempotente_e_nao_toma_o_ponteiro_de_volta(lotes):
    lotes.registrar_lote(WS_A, _lote("L1"))
    lotes.registrar_lote(WS_A, _lote("L2"))
    assert lotes.concluir_lote(WS_A, "L1", DEPOIS) is True
    assert lotes.lote_ativo(WS_A) == "L1"
    assert lotes.concluir_lote(WS_A, "L2", DEPOIS) is True
    assert lotes.lote_ativo(WS_A) == "L2"
    assert lotes.ativar_lote(WS_A, "L1") == "ok"  # a ativação manual no meio da corrida
    assert lotes.concluir_lote(WS_A, "L2", "2026-12-01T13:00:00+00:00") is False
    assert lotes.lote_ativo(WS_A) == "L1"
    assert lotes.obter_lote(WS_A, "L2")["terminado_em"] == DEPOIS  # nem o instante muda
    assert lotes.concluir_lote(WS_A, "inexistente", DEPOIS) is False


def test_falhar_solta_o_ponteiro_so_se_o_lote_era_o_ativo(lotes):
    lotes.registrar_lote(WS_A, _lote("L1"))
    lotes.registrar_lote(WS_A, _lote("L2"))
    lotes.concluir_lote(WS_A, "L1", DEPOIS)
    assert lotes.falhar_lote(WS_A, "L2", "Tarefa cancelada", DEPOIS) is True
    assert lotes.lote_ativo(WS_A) == "L1"  # L2 não era o ativo
    assert lotes.falhar_lote(WS_A, "L1", "caiu", DEPOIS) is True
    assert lotes.lote_ativo(WS_A) is None
    assert lotes.obter_lote(WS_A, "L1")["ativo"] is False
    assert lotes.obter_lote(WS_A, "L2")["erro"] == "Tarefa cancelada"
    assert lotes.falhar_lote(WS_A, "inexistente", "x", DEPOIS) is False


def test_ativar_so_aceita_lote_concluido_no_banco(lotes):
    lotes.registrar_lote(WS_A, _lote("L1"))
    assert lotes.ativar_lote(WS_A, "L1") == "nao_concluido"
    assert lotes.ativar_lote(WS_A, "inexistente") == "inexistente"
    assert lotes.lote_ativo(WS_A) is None
    lotes.concluir_lote(WS_A, "L1", DEPOIS)
    lotes.registrar_lote(WS_A, _lote("L2"))
    assert lotes.ativar_lote(WS_A, "L2") == "nao_concluido"
    assert lotes.lote_ativo(WS_A) == "L1"
    lotes.falhar_lote(WS_A, "L1", "x", DEPOIS)
    assert lotes.ativar_lote(WS_A, "L1") == "nao_concluido"  # `falhou` nunca é ativável


def test_iniciar_nao_desfaz_lote_concluido_nem_que_falhou(lotes):
    lotes.registrar_lote(WS_A, _lote("L1"))
    lotes.registrar_lote(WS_A, _lote("L2"))
    assert lotes.iniciar_lote(WS_A, "L1") is True
    assert lotes.obter_lote(WS_A, "L1")["estado"] == "rodando"
    lotes.concluir_lote(WS_A, "L1", DEPOIS)
    assert lotes.iniciar_lote(WS_A, "L1") is False
    lotes.falhar_lote(WS_A, "L2", "x", DEPOIS)
    assert lotes.iniciar_lote(WS_A, "L2") is False
    assert [lotes.obter_lote(WS_A, i)["estado"] for i in ("L1", "L2")] == [
        "concluido",
        "falhou",
    ]


def test_atualizar_so_muda_os_campos_permitidos(lotes):
    lotes.registrar_lote(WS_A, _lote("L1"))
    assert lotes.atualizar_lote(WS_A, "L1", {"tarefa_id": "t-1"}) is True
    assert lotes.obter_lote(WS_A, "L1")["tarefa_id"] == "t-1"
    assert lotes.atualizar_lote(WS_A, "inexistente", {"erro": "x"}) is False
    with pytest.raises(ValueError, match="não permitidos"):
        lotes.atualizar_lote(WS_A, "L1", {"pasta": "lotes/outro"})
    with pytest.raises(ValueError, match="não permitidos"):
        lotes.atualizar_lote(WS_A, "L1", {})


def test_a_ordem_e_a_da_entrada_no_banco_e_os_workspaces_nao_se_misturam(arm):
    execucao = arm.execucao
    execucao.importar_lotes(WS_A, [], None, AGORA)
    execucao.importar_lotes(WS_B, [], None, AGORA)
    for i in ("L3", "L1", "L2"):
        execucao.registrar_lote(WS_A, _lote(i))
    execucao.registrar_lote(WS_B, _lote("L1"))  # o mesmo id em outro Workspace
    execucao.concluir_lote(WS_B, "L1", DEPOIS)
    assert [x["lote_id"] for x in execucao.listar_lotes(WS_A)] == ["L3", "L1", "L2"]
    assert execucao.lote_ativo(WS_A) is None and execucao.lote_ativo(WS_B) == "L1"
    assert execucao.obter_lote(WS_A, "L1")["estado"] == "na_fila"
    assert execucao.ativar_lote(WS_A, "L1") == "nao_concluido"


def test_o_ponteiro_so_aponta_para_lote_do_mesmo_workspace(arm):
    execucao = arm.execucao
    execucao.importar_lotes(WS_A, [], None, AGORA)
    execucao.importar_lotes(WS_B, [_lote("L1", "concluido")], "L1", AGORA)
    with pytest.raises(sqlite3.IntegrityError):
        arm.tx.execute(
            "UPDATE lote_ativo SET lote_id = 'L1' WHERE workspace_id = ?", (WS_A,)
        )


def test_transacao_da_execucao_desfaz_lote_e_ponteiro_juntos(lotes):
    lotes.registrar_lote(WS_A, _lote("L1"))
    with pytest.raises(RuntimeError, match="falha"), lotes.transacao():
        lotes.concluir_lote(WS_A, "L1", DEPOIS)
        raise RuntimeError("falha simulada")
    assert lotes.obter_lote(WS_A, "L1")["estado"] == "na_fila"
    assert lotes.lote_ativo(WS_A) is None
    with lotes.transacao():
        lotes.concluir_lote(WS_A, "L1", DEPOIS)
    assert lotes.lote_ativo(WS_A) == "L1"


# ---------------------------------------------------------------- rodada 2: herança do histórico em JSON
def test_importar_aceita_tarefa_id_vazio_e_registrar_continua_recusando(arm):
    execucao = arm.execucao
    herdado = _lote("L1", estado="concluido", tarefa_id="", terminado_em=DEPOIS)
    assert execucao.importar_lotes(WS_A, [herdado], "L1", AGORA) == 1
    # Os onze campos saem como entraram, sem a marca da importação.
    assert execucao.obter_lote(WS_A, "L1") == {**herdado, "ativo": True}
    assert "importado" not in execucao.listar_lotes(WS_A)[0]
    # A garantia da 0006 para lote novo segue de pé: `''` não entra por `registrar_lote`.
    with pytest.raises(ErroPersistencia):
        execucao.registrar_lote(WS_A, _lote("L2", tarefa_id=""))
    assert execucao.obter_lote(WS_A, "L2") is None
    # Nem uma atualização de lote registrado depois (`importado = 0`) grava `''`.
    execucao.registrar_lote(WS_A, _lote("L3", tarefa_id="exec-1"))
    with pytest.raises(ErroPersistencia):
        execucao.atualizar_lote(WS_A, "L3", {"tarefa_id": ""})
    assert execucao.obter_lote(WS_A, "L3")["tarefa_id"] == "exec-1"


def test_ativar_lote_concluido_com_execucao_nao_terminada_e_nao_concluido(arm):
    execucao = arm.execucao
    execucao.importar_lotes(WS_A, [], None, AGORA)
    execucao.registrar_lote(WS_A, _lote("L1", estado="na_fila", tarefa_id="run-1"))
    execucao.inserir_execucao(WS_A, "run-1", "avulsa", None, AGORA)
    # Lote concluído (como o JSON herdado diz) e execução ainda `na_fila`: não é ativável.
    arm.tx.execute("UPDATE lote SET estado = 'concluido' WHERE lote_id = 'L1'")
    assert execucao.ativar_lote(WS_A, "L1") == "nao_concluido"
    assert execucao.lote_ativo(WS_A) is None
    # A execução de OUTRO Workspace com o mesmo id não conta.
    execucao.importar_lotes(WS_B, [], None, AGORA)
    execucao.registrar_lote(WS_B, _lote("L1", estado="concluido", tarefa_id="run-1"))
    assert execucao.ativar_lote(WS_B, "L1") == "ok"
    # Execução concluída (ou sem execução no banco): o estado do lote decide.
    for antes, depois in (("na_fila", "rodando"), ("rodando", "concluida")):
        execucao.transicionar_execucao(
            WS_A, "run-1", estado_anterior=antes, estado_novo=depois, em=DEPOIS
        )
    assert execucao.ativar_lote(WS_A, "L1") == "ok"
    assert execucao.lote_ativo(WS_A) == "L1"
