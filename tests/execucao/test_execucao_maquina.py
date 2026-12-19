"""Máquina de estados da execução (#145): só as transições do contrato, em todos os pares.

O modelo puro e o gatilho do banco (migração 0003) dizem o mesmo, par a par.
"""

import itertools

import pytest
from execucao_sintetica import AGORA, DEPOIS, WS_A, levar_a

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.erros import ErroSift, TransicaoInvalida
from raio_x.execucao import modelo

PARES = list(itertools.product(modelo.ESTADOS, repeat=2))
PERMITIDOS = {
    ("na_fila", "rodando"),
    ("na_fila", "pausada"),
    ("na_fila", "cancelada"),
    ("rodando", "pausando"),
    ("rodando", "cancelando"),
    ("rodando", "concluida"),
    ("rodando", "falhou"),
    ("pausando", "pausada"),
    ("pausando", "cancelando"),
    ("pausando", "concluida"),
    ("pausando", "falhou"),
    ("pausada", "na_fila"),
    ("pausada", "cancelada"),
    ("cancelando", "cancelada"),
}


def test_o_contrato_tem_oito_estados_e_catorze_transicoes():
    assert len(modelo.ESTADOS) == 8
    assert len(PARES) == 64
    assert {
        (de, para) for de, para in PARES if modelo.transicao_permitida(de, para)
    } == PERMITIDOS


@pytest.mark.parametrize(("de", "para"), PARES)
def test_modelo_puro_aceita_so_o_contrato(de, para):
    if (de, para) in PERMITIDOS:
        modelo.validar_transicao(de, para)
        assert modelo.transicao_permitida(de, para)
        assert para in modelo.proximos_estados(de)
    else:
        with pytest.raises(TransicaoInvalida) as erro:
            modelo.validar_transicao(de, para)
        assert f"{de} -> {para}" in str(erro.value)
        assert not modelo.transicao_permitida(de, para)


def test_estado_terminal_nao_tem_saida_e_estado_desconhecido_e_recusado():
    for terminal in modelo.ESTADOS_TERMINAIS:
        assert modelo.proximos_estados(terminal) == frozenset()
    assert {"cancelada", "concluida", "falhou"} == modelo.ESTADOS_TERMINAIS
    for desconhecido in ("", "NA_FILA", "pausado", "xyz"):
        assert not modelo.transicao_permitida(desconhecido, "rodando")
        assert not modelo.transicao_permitida("na_fila", desconhecido)
        with pytest.raises(TransicaoInvalida, match="desconhecido"):
            modelo.validar_transicao(desconhecido, "rodando")
        with pytest.raises(TransicaoInvalida, match="desconhecido"):
            modelo.validar_transicao("na_fila", desconhecido)
        with pytest.raises(TransicaoInvalida, match="desconhecido"):
            modelo.proximos_estados(desconhecido)
    assert issubclass(TransicaoInvalida, ErroSift)
    assert issubclass(TransicaoInvalida, ValueError)


@pytest.fixture(scope="module")
def banco_dos_pares(tmp_path_factory):
    armazenamento = ArmazenamentoSqlite.abrir(tmp_path_factory.mktemp("pares") / "d")
    yield armazenamento
    armazenamento.fechar()


@pytest.mark.parametrize(("de", "para"), PARES)
def test_banco_aceita_so_o_contrato_e_a_recusa_nao_grava(banco_dos_pares, de, para):
    arm = banco_dos_pares
    run_id = f"run-{de}-{para}"
    levar_a(arm, WS_A, run_id, de)
    antes = arm.execucao.obter_execucao(WS_A, run_id)
    assert antes is not None and antes["estado"] == de
    motivo = "falha sintetica" if para == "falhou" else None
    if (de, para) in PERMITIDOS:
        nova = arm.execucao.transicionar_execucao(
            WS_A, run_id, estado_anterior=de, estado_novo=para, em=DEPOIS, motivo=motivo
        )
        assert nova["estado"] == para
        assert (nova["terminada_em"] is not None) == (para in modelo.ESTADOS_TERMINAIS)
    else:
        with pytest.raises(TransicaoInvalida):
            arm.execucao.transicionar_execucao(
                WS_A,
                run_id,
                estado_anterior=de,
                estado_novo=para,
                em=DEPOIS,
                motivo=motivo,
            )
        assert arm.execucao.obter_execucao(WS_A, run_id) == antes


def test_estado_novo_desconhecido_e_recusado_pelo_banco_sem_gravar(arm):
    levar_a(arm, WS_A, "run-1", "na_fila")
    antes = arm.execucao.obter_execucao(WS_A, "run-1")
    for desconhecido in ("xyz", "", "NA_FILA", "concluido"):
        with pytest.raises(TransicaoInvalida):
            arm.execucao.transicionar_execucao(
                WS_A,
                "run-1",
                estado_anterior="na_fila",
                estado_novo=desconhecido,
                em=DEPOIS,
            )
    assert arm.execucao.obter_execucao(WS_A, "run-1") == antes


def test_update_direto_no_banco_tambem_so_segue_o_contrato(arm):
    levar_a(arm, WS_A, "run-1", "concluida")
    with pytest.raises(Exception, match="transicao_invalida"):
        arm.tx.execute(
            "UPDATE investigation_run SET estado = 'rodando' WHERE investigation_run_id = 'run-1'"
        )
    with pytest.raises(
        Exception, match="transicao_invalida"
    ):  # nem para o mesmo estado
        arm.tx.execute(
            "UPDATE investigation_run SET estado = 'concluida' WHERE investigation_run_id = 'run-1'"
        )
    assert arm.execucao.obter_execucao(WS_A, "run-1")["estado"] == "concluida"


def test_a_execucao_migrada_nasce_concluida_e_nao_sai_do_estado(tmp_path):
    arm = ArmazenamentoSqlite.abrir(tmp_path / "d")
    try:
        arm.empresas.inserir_company(WS_A, "c-1", "Empresa Exemplo", None, AGORA)
        arm.migracao.inserir_lead(
            WS_A, "raiz", "1", "raiz", None, "c-1", None, None, AGORA
        )
        assert arm.migracao.inserir_execucao(
            WS_A, "run-m", "raiz", "1", None, None, None, AGORA
        )
        linha = arm.execucao.obter_execucao(WS_A, "run-m")
        assert (linha["estado"], linha["tipo_origem"], linha["criada_em"]) == (
            "concluida",
            "migrada",
            AGORA,
        )
        for para in modelo.ESTADOS:
            with pytest.raises(TransicaoInvalida):
                arm.execucao.transicionar_execucao(
                    WS_A,
                    "run-m",
                    estado_anterior="concluida",
                    estado_novo=para,
                    em=DEPOIS,
                    motivo="x" if para == "falhou" else None,
                )
        assert arm.execucao.obter_execucao(WS_A, "run-m") == linha
    finally:
        arm.fechar()
