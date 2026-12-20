"""Rodada 2 do PR #167: estado e evento atômicos, log só depois do commit real e motivo seguro.

Cada teste relê o banco depois do commit (ou do rollback) da transação externa. Sem rede, sem
`sleep`; o relógio e os ids são injetados. O marcador sensível é montado em tempo de teste, para
que o arquivo não traga literal com formato de credencial (L-038).
"""

import json

import pytest
from ciclo_sintetico import CapturaLog, Ids, Relogio, eventos, nomes, sequencias
from execucao_sintetica import WS_A

from raio_x.erros import ErroPersistencia
from raio_x.execucao.ciclo import MOTIVO_NAO_CLASSIFICADO, MOTIVOS_DE_FALHA, Ciclo
from raio_x.observabilidade import contexto_log


class Quebra(RuntimeError):
    """Falha sintética do gerador de ids, no meio da operação."""


class IdsQuebrados(Ids):
    """Ids que passam a falhar quando `quebrar` é ligado (depois do UPDATE, ao gravar o evento)."""

    def __init__(self) -> None:
        super().__init__("q")
        self.quebrar = False

    def __call__(self) -> str:
        if self.quebrar:
            raise Quebra("falha sintética ao gerar o id do evento")
        return super().__call__()


def _montar(arm):
    ids = IdsQuebrados()
    ciclo = Ciclo(arm.execucao, agora=Relogio(), gerar_id=ids)
    ciclo.criar_avulsa(WS_A, investigation_run_id="run-1")
    return ciclo, ids


def _estado(arm, run_id="run-1"):
    return arm.execucao.obter_execucao(WS_A, run_id)["estado"]


def _externa(arm, ciclo, forma):
    """As duas formas de abrir a transação externa: a do Eventos e a pública do adaptador."""
    return ciclo.eventos.transacao() if forma == "eventos" else arm.execucao.transacao()


FORMAS = ("eventos", "adaptador")


# ---------------------------------------------------------------- achado 1: atômico (L-011)
@pytest.mark.parametrize("forma", FORMAS)
def test_falha_do_evento_tratada_na_transacao_externa_nao_deixa_transicao_sem_evento(
    arm, forma
):
    ciclo, ids = _montar(arm)
    with _externa(arm, ciclo, forma):
        ids.quebrar = True
        with pytest.raises(Quebra):
            ciclo.iniciar(WS_A, "run-1")  # o UPDATE já rodou quando o evento falha
        ids.quebrar = False
    # Depois do commit externo: o estado voltou junto com o evento que não existiu.
    assert _estado(arm) == "na_fila"
    assert nomes(arm, "run-1") == ["execucao_criada"]
    assert sequencias(arm, "run-1") == [1]
    assert arm.execucao.obter_execucao(WS_A, "run-1")["iniciada_em"] is None


@pytest.mark.parametrize("forma", FORMAS)
def test_depois_da_falha_tratada_a_mesma_transacao_externa_ainda_grava_a_proxima_operacao(
    arm, forma
):
    ciclo, ids = _montar(arm)
    with _externa(arm, ciclo, forma):
        ids.quebrar = True
        with pytest.raises(Quebra):
            ciclo.iniciar(WS_A, "run-1")
        ids.quebrar = False
        ciclo.iniciar(WS_A, "run-1")  # a falha desfeita não envenena a transação
    assert _estado(arm) == "rodando"
    assert nomes(arm, "run-1") == ["execucao_criada", "execucao_iniciada"]
    assert sequencias(arm, "run-1") == [1, 2]


@pytest.mark.parametrize("forma", FORMAS)
def test_so_a_operacao_que_falhou_e_desfeita_a_anterior_do_mesmo_bloco_continua(
    arm, forma
):
    ciclo, ids = _montar(arm)
    with _externa(arm, ciclo, forma):
        ciclo.iniciar(WS_A, "run-1")
        ids.quebrar = True
        with pytest.raises(Quebra):
            ciclo.pedir_pausa(WS_A, "run-1")
        ids.quebrar = False
    assert _estado(arm) == "rodando"
    assert nomes(arm, "run-1") == ["execucao_criada", "execucao_iniciada"]
    assert sequencias(arm, "run-1") == [1, 2]


def test_a_falha_sem_tratamento_continua_desfazendo_tudo_na_transacao_externa(arm):
    ciclo, ids = _montar(arm)
    with pytest.raises(Quebra), ciclo.eventos.transacao():
        ciclo.iniciar(WS_A, "run-1")
        ids.quebrar = True
        ciclo.pedir_pausa(WS_A, "run-1")
    assert _estado(arm) == "na_fila"
    assert sequencias(arm, "run-1") == [1]


# ---------------------------------------------------------------- achado 2: log pós-commit (L-011)
@pytest.mark.parametrize("forma", FORMAS)
def test_rollback_externo_nao_deixa_linha_de_log_da_transicao_desfeita(arm, forma):
    ciclo, _ = _montar(arm)
    with CapturaLog() as log, pytest.raises(Quebra), _externa(arm, ciclo, forma):
        ciclo.iniciar(WS_A, "run-1")
        assert log.linhas == []  # nem com a transação ainda aberta
        raise Quebra("desfaz a transação externa")
    assert log.linhas == []
    assert _estado(arm) == "na_fila"
    assert sequencias(arm, "run-1") == [1]


@pytest.mark.parametrize("forma", FORMAS)
def test_o_log_so_sai_depois_do_commit_real_da_transacao_externa(arm, forma):
    ciclo, _ = _montar(arm)
    with CapturaLog() as log:
        with _externa(arm, ciclo, forma):
            ciclo.iniciar(WS_A, "run-1")
            ciclo.pedir_pausa(WS_A, "run-1")
            assert log.linhas == []
        assert [(linha["evento"], linha["sequencia"]) for linha in log.linhas] == [
            ("execucao_iniciada", 2),
            ("execucao_pausa_pedida", 3),
        ]
    assert sequencias(arm, "run-1") == [1, 2, 3]


@pytest.mark.parametrize("forma", FORMAS)
def test_log_da_operacao_desfeita_dentro_do_bloco_nao_sai_e_o_das_confirmadas_sim(
    arm, forma
):
    ciclo, ids = _montar(arm)
    with CapturaLog() as log, _externa(arm, ciclo, forma):
        ciclo.iniciar(WS_A, "run-1")
        ids.quebrar = True
        with pytest.raises(Quebra):
            ciclo.pedir_pausa(WS_A, "run-1")
        ids.quebrar = False
    assert [linha["evento"] for linha in log.linhas] == ["execucao_iniciada"]


def test_fora_de_qualquer_transacao_o_log_sai_logo_depois_da_gravacao(arm):
    ciclo, _ = _montar(arm)
    with CapturaLog() as log:
        ciclo.iniciar(WS_A, "run-1")
    assert [linha["evento"] for linha in log.linhas] == ["execucao_iniciada"]


def test_a_linha_de_log_mantem_a_correlacao_do_contexto_na_transacao_externa(arm):
    ciclo, _ = _montar(arm)
    with (
        CapturaLog() as log,
        contexto_log(request_id="req-1", rodada_id="rod-1"),
        arm.execucao.transacao(),
    ):
        ciclo.iniciar(WS_A, "run-1")
    linha = log.linhas[0]
    assert (linha["request_id"], linha["rodada_id"]) == ("req-1", "rod-1")


# ---------------------------------------------------------------- achado 3: motivo seguro (L-067)
def _marcador() -> str:
    # Formato de chave que o redator conhece, montado aqui para não deixar literal no arquivo.
    return "Bear" + "er " + "abcdefgh" + "ijklmnop123456"


def _tudo_o_que_ficou(arm, log):
    execucao = arm.execucao.obter_execucao(WS_A, "run-1")
    return json.dumps([execucao, eventos(arm, "run-1"), log.linhas], default=str)


@pytest.mark.parametrize(
    "texto",
    [
        "falhou com {m}",
        "conteudo coletado: pagina de cliente exemplo com dado interno",
        "erro em https://empresa.example/area?pagina=trecho-sintetico-123",
    ],
)
def test_motivo_livre_nao_chega_a_execucao_nem_ao_evento_nem_ao_log(arm, texto):
    ciclo, _ = _montar(arm)
    ciclo.iniciar(WS_A, "run-1")
    motivo = texto.format(m=_marcador())
    with CapturaLog() as log:
        execucao = ciclo.falhar(WS_A, "run-1", motivo)
    gravado = _tudo_o_que_ficou(arm, log)
    for trecho in (_marcador(), "coletado", "empresa.example", "trecho-sintetico"):
        assert trecho not in gravado
    # O diagnóstico seguro continua disponível, igual nos três lugares.
    assert execucao.estado == "falhou" and execucao.motivo == MOTIVO_NAO_CLASSIFICADO
    assert (
        arm.execucao.obter_execucao(WS_A, "run-1")["motivo"] == MOTIVO_NAO_CLASSIFICADO
    )
    assert eventos(arm, "run-1")[-1]["carga"]["motivo"] == MOTIVO_NAO_CLASSIFICADO
    assert log.linhas[-1]["carga"]["motivo"] == MOTIVO_NAO_CLASSIFICADO


@pytest.mark.parametrize("motivo", sorted(MOTIVOS_DE_FALHA))
def test_motivo_do_vocabulario_fechado_passa_igual_nos_tres_lugares(arm, motivo):
    ciclo, _ = _montar(arm)
    ciclo.iniciar(WS_A, "run-1")
    with CapturaLog() as log:
        ciclo.falhar(WS_A, "run-1", motivo)
    assert arm.execucao.obter_execucao(WS_A, "run-1")["motivo"] == motivo
    assert eventos(arm, "run-1")[-1]["carga"]["motivo"] == motivo
    assert log.linhas[-1]["carga"]["motivo"] == motivo


def test_o_registro_direto_de_transicao_tambem_nao_persiste_motivo_livre(arm):
    ciclo, _ = _montar(arm)
    with ciclo.eventos.transacao():
        evento = ciclo.eventos.registrar_transicao(
            WS_A,
            "run-1",
            estado_anterior="rodando",
            estado_novo="falhou",
            origem="executor",
            motivo=_marcador(),
        )
    assert evento.carga["motivo"] == MOTIVO_NAO_CLASSIFICADO
    assert _marcador() not in json.dumps(eventos(arm, "run-1"), default=str)


# ------------------------------------------------ rodada 3: correlação do log (L-077) e transacao_unica (L-011)
@pytest.mark.parametrize("forma", FORMAS)
def test_o_log_leva_os_ids_do_contexto_em_que_o_evento_foi_registrado(arm, forma):
    ciclo, _ = _montar(arm)
    with (
        CapturaLog() as log,
        contexto_log(request_id="req-externo", rodada_id="rod-externa"),
        _externa(arm, ciclo, forma),
    ):
        with contexto_log(
            request_id="req-interno", rodada_id="rod-interna", lote_id="lote-interno"
        ):
            ciclo.iniciar(WS_A, "run-1")
        assert (
            log.linhas == []
        )  # o contexto interno já fechou e a transação ainda não confirmou
    # A transação de fora confirmou com o contexto externo ainda aberto.
    [linha] = log.linhas
    gravado = eventos(arm, "run-1")[-1]
    esperado = ("req-interno", "rod-interna")
    assert (linha["request_id"], linha["rodada_id"]) == esperado
    assert (gravado["carga"]["request_id"], gravado["carga"]["rodada_id"]) == esperado
    assert linha["lote_id"] == "lote-interno"
    assert linha["carga"] == gravado["carga"]


@pytest.mark.parametrize("forma", FORMAS)
def test_evento_sem_contexto_nao_herda_os_ids_do_contexto_de_quem_confirma(arm, forma):
    ciclo, _ = _montar(arm)
    with (
        CapturaLog() as log,
        contexto_log(request_id="req-externo"),
        _externa(arm, ciclo, forma),
        contexto_log(request_id=None),
    ):  # o evento nasce sem identificador
        ciclo.iniciar(WS_A, "run-1")
    [linha] = log.linhas
    assert linha["request_id"] is None and linha["rodada_id"] is None
    assert "request_id" not in eventos(arm, "run-1")[-1]["carga"]


def _recusa_de_transacao_aberta_fora_do_adaptador():
    return pytest.raises(ErroPersistencia, match="transação")


def test_dentro_de_transacao_unica_a_operacao_e_recusada_antes_de_gravar(arm):
    ciclo, _ = _montar(arm)
    with CapturaLog() as log:
        with arm.transacao_unica():
            with _recusa_de_transacao_aberta_fora_do_adaptador():
                ciclo.iniciar(WS_A, "run-1")
            # Nada foi gravado, nem na própria transação ainda aberta.
            assert _estado(arm) == "na_fila"
            assert nomes(arm, "run-1") == ["execucao_criada"]
        assert log.linhas == []
    assert _estado(arm) == "na_fila"
    assert sequencias(arm, "run-1") == [1]


def test_o_rollback_da_transacao_unica_nao_deixa_linha_de_log(arm):
    ciclo, _ = _montar(arm)
    with CapturaLog() as log, pytest.raises(Quebra), arm.transacao_unica():
        with _recusa_de_transacao_aberta_fora_do_adaptador():
            ciclo.iniciar(WS_A, "run-1")
        raise Quebra("desfaz a transação única")
    assert log.linhas == []
    assert _estado(arm) == "na_fila" and sequencias(arm, "run-1") == [1]


def test_registrar_direto_dentro_de_transacao_unica_e_recusado_antes_de_gravar(arm):
    ciclo, _ = _montar(arm)
    with CapturaLog() as log, arm.transacao_unica():
        with _recusa_de_transacao_aberta_fora_do_adaptador():
            ciclo.eventos.registrar(WS_A, "run-1", "evento_sintetico", {"ok": 1})
        assert sequencias(arm, "run-1") == [1]
    assert log.linhas == [] and sequencias(arm, "run-1") == [1]


def test_ao_confirmar_direto_dentro_de_transacao_unica_e_recusado_e_nao_roda_a_acao(
    arm,
):
    chamadas: list[str] = []
    with arm.transacao_unica(), _recusa_de_transacao_aberta_fora_do_adaptador():
        arm.execucao.ao_confirmar(lambda: chamadas.append("x"))
    assert chamadas == []


def test_depois_da_recusa_o_adaptador_volta_a_gravar_normalmente(arm):
    ciclo, _ = _montar(arm)
    with arm.transacao_unica(), _recusa_de_transacao_aberta_fora_do_adaptador():
        ciclo.iniciar(WS_A, "run-1")
    with CapturaLog() as log:
        ciclo.iniciar(WS_A, "run-1")
    assert _estado(arm) == "rodando"
    assert [linha["evento"] for linha in log.linhas] == ["execucao_iniciada"]


def test_eventos_transacao_dentro_de_transacao_unica_e_recusada(arm):
    ciclo, _ = _montar(arm)
    with (
        arm.transacao_unica(),
        _recusa_de_transacao_aberta_fora_do_adaptador(),
        ciclo.eventos.transacao(),
    ):
        pytest.fail("o bloco não pode abrir")


def test_begin_cru_na_conexao_tambem_e_recusado_antes_de_gravar(arm):
    ciclo, _ = _montar(arm)
    arm.tx.execute("BEGIN IMMEDIATE")
    try:
        with _recusa_de_transacao_aberta_fora_do_adaptador():
            ciclo.iniciar(WS_A, "run-1")
        assert nomes(arm, "run-1") == ["execucao_criada"]
        assert _estado(arm) == "na_fila"
    finally:
        arm.tx.execute("ROLLBACK")


# ------------------------------------------------ rodada 4: transacao() do adaptador dentro de transacao_unica (L-011)
def test_transacao_do_adaptador_dentro_de_transacao_unica_e_recusada_e_o_rollback_nao_deixa_log(
    arm,
):
    ciclo, _ = _montar(arm)
    with CapturaLog() as log, pytest.raises(Quebra), arm.transacao_unica():
        with _recusa_de_transacao_aberta_fora_do_adaptador(), arm.execucao.transacao():
            ciclo.iniciar(WS_A, "run-1")
        # A recusa veio antes de qualquer escrita: nem a transação ainda aberta viu a transição.
        assert _estado(arm) == "na_fila" and nomes(arm, "run-1") == ["execucao_criada"]
        raise Quebra("desfaz a transação única")
    assert log.linhas == []
    assert _estado(arm) == "na_fila" and nomes(arm, "run-1") == ["execucao_criada"]


def test_transacao_do_adaptador_recusada_dentro_de_transacao_unica_nao_deixa_nada_ao_confirmar(
    arm,
):
    ciclo, _ = _montar(arm)
    with CapturaLog() as log:
        with (
            arm.transacao_unica(),
            _recusa_de_transacao_aberta_fora_do_adaptador(),
            arm.execucao.transacao(),
        ):
            ciclo.iniciar(WS_A, "run-1")
        assert log.linhas == []  # nem depois do COMMIT de fora: nada foi registrado
    assert _estado(arm) == "na_fila" and sequencias(arm, "run-1") == [1]


def test_depois_da_recusa_da_transacao_o_adaptador_volta_a_gravar_com_um_so_log(arm):
    ciclo, _ = _montar(arm)
    with (
        arm.transacao_unica(),
        _recusa_de_transacao_aberta_fora_do_adaptador(),
        arm.execucao.transacao(),
    ):
        pytest.fail("o bloco não pode abrir")
    # Raiz de novo: o contador de blocos não ficou preso na recusa.
    with CapturaLog() as log:
        ciclo.iniciar(WS_A, "run-1")
    assert _estado(arm) == "rodando" and len(log.linhas) == 1
