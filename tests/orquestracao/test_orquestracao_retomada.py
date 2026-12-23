"""Retomada e um só orquestrador por execução (#257, parte 3c da #39). Só dados sintéticos."""

import hashlib
import multiprocessing
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from duravel_sintetico import (
    WS,
    Ambiente,
    Relogio,
    abrir,
    ambiente,
    calibracao,
)
from orquestracao_sinteticas import (
    ALVO,
    FONTE_RFB,
    FONTE_SITES,
    OUTRO_SITE,
    SITE,
    AdaptadorFalso,
    PoliticaSintetica,
    gerador,
    objetivo_inalcancavel,
)

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_disjuntor import DisjuntorSqlite
from raio_x.db.sqlite_posse import PosseSqlite
from raio_x.erros import ErroPersistencia, ExecucaoInvalida, LeaseInvalido
from raio_x.orquestracao import (
    EVENTO_DE_ADIAMENTO,
    AguardandoVez,
    CalibracaoDoDisjuntor,
    CalibracaoDuravel,
    CodigoDeParada,
    ConfiguracaoInvalida,
    Disjuntor,
    ExecucaoComOrquestrador,
    MotivoDeParada,
    OrquestracaoInvalida,
    PosseDoOrquestradorPerdida,
    ReservaInvalida,
    RetomadaDivergente,
)
from raio_x.pistas import Action, Manifesto, Node, Result
from raio_x.site.transporte import Limites

CADEIA = Node("perfil_plataforma", "cadeia/n0")
RUN = "run-1"
PRAZO_S = 420
JANELA_S = 100
REGRAS = CalibracaoDoDisjuntor(3, float(JANELA_S), 30.0)


class Queda(BaseException):
    """A morte do processo no meio da ação: nada do laço a trata."""


@pytest.fixture
def arm(tmp_path: Path) -> Iterator[ArmazenamentoSqlite]:
    armazenamento = abrir(tmp_path / "dados")
    yield armazenamento
    armazenamento.fechar()


@pytest.fixture
def relogio() -> Relogio:
    return Relogio()


@pytest.fixture
def amb(arm: ArmazenamentoSqlite, relogio: Relogio) -> Ambiente:
    amb = ambiente(arm, relogio)
    amb.criar_run(RUN)
    return amb


class ComEfeito(AdaptadorFalso):
    """O adaptador dado, que roda `efeito` na chamada de número `em`."""

    def __init__(
        self, base: AdaptadorFalso, em: int, efeito: Callable[[], object]
    ) -> None:
        super().__init__(base.manifesto, base._roteiro)
        self._em, self._efeito = em, efeito

    def executar(self, acao: Action) -> Result:
        resultado = super().executar(acao)
        if len(self.chamadas) == self._em:
            self._efeito()
        return resultado


def cair() -> None:
    raise Queda


def indices(adaptador: AdaptadorFalso) -> list[str]:
    return [a.recurso.valor for a in adaptador.chamadas]


def foto(arm: ArmazenamentoSqlite) -> list[str]:
    return list(arm.tx.iterdump())


def orquestrar(amb: Ambiente, adaptadores: list[AdaptadorFalso], **extras: Any) -> Any:
    extras.setdefault("objetivo", objetivo_inalcancavel())
    extras.setdefault("limite_de_passos", 3)
    return amb.orquestrador(RUN, adaptadores, **extras)


def disjuntor(amb: Ambiente) -> Disjuntor:
    estado = DisjuntorSqlite(amb.arm, workspace_id=WS, relogio=amb.relogio)
    return Disjuntor(estado, REGRAS)


def abrir_fonte(amb: Ambiente, fonte: str = FONTE_SITES) -> None:
    d = disjuntor(amb)
    for _ in range(REGRAS.limiar_de_falhas):
        passagem = d.admitir(fonte)
        assert passagem is not None
        d.falha(passagem)


def cobrancas(amb: Ambiente) -> list[str]:
    livro = amb.armazenamento_do_orcamento()
    return [g["work_item_id"] for g in livro.listar_gastos()]


def itens(amb: Ambiente) -> list[tuple[str, int]]:
    return [(i["estado"], i["tentativas"]) for i in amb.itens(RUN)]


def pausar_no_primeiro_item(amb: Ambiente) -> AdaptadorFalso:
    adaptador = ComEfeito(gerador(), 1, lambda: amb.ciclo.pedir_pausa(WS, RUN))
    orquestrar(amb, [adaptador]).executar([CADEIA])
    assert amb.estado(RUN) == "pausada" and itens(amb) == [("concluido", 1)]
    return adaptador


def cair_no_primeiro_item(amb: Ambiente, base: AdaptadorFalso | None = None) -> None:
    orq = orquestrar(amb, [ComEfeito(base or gerador(), 1, cair)])
    with pytest.raises(Queda):
        orq.executar([CADEIA])
    assert itens(amb) == [("em_execucao", 1)]


# ---------------------------------------------------------------- critério 1: pausa
def test_issue_257_pausa_apos_um_item_e_retomada_cobra_uma_vez_cada(
    amb: Ambiente,
) -> None:
    antes = pausar_no_primeiro_item(amb)
    amb.ciclo.retomar(WS, RUN)
    depois = gerador()
    orq = orquestrar(amb, [depois])
    retrato = orq.executar([CADEIA])
    assert indices(antes) == ["cadeia/n0"]
    assert indices(depois) == ["cadeia/n1", "cadeia/n2"]
    assert retrato.motivo is MotivoDeParada.LIMITE_DE_PASSOS
    assert [a.recurso.valor for a in retrato.acoes_executadas] == [
        "cadeia/n0",
        "cadeia/n1",
        "cadeia/n2",
    ]
    assert retrato.gasto.acoes == 3
    assert amb.estado(RUN) == "concluida"
    assert itens(amb) == [("concluido", 1)] * 3
    assert cobrancas(amb) == [i["work_item_id"] for i in amb.itens(RUN)]


def test_issue_257_item_gravado_e_nao_tomado_na_pausa_roda_primeiro(
    amb: Ambiente,
) -> None:
    tomar = amb.fila.tomar

    def pausar(*args: Any, **kwargs: Any) -> Any:
        amb.ciclo.pedir_pausa(WS, RUN)
        amb.fila.tomar = tomar  # type: ignore[method-assign]
        return tomar(*args, **kwargs)

    amb.fila.tomar = pausar  # type: ignore[method-assign]
    orquestrar(amb, [gerador()]).executar([CADEIA])
    assert itens(amb) == [("pendente", 0)] and amb.estado(RUN) == "pausada"
    amb.ciclo.retomar(WS, RUN)
    adaptador = gerador()
    orquestrar(amb, [adaptador], limite_de_passos=1).executar([CADEIA])
    assert indices(adaptador) == ["cadeia/n0"] and itens(amb) == [("concluido", 1)]


# ---------------------------------------------------------------- critério 2: queda
def test_issue_257_queda_no_meio_da_acao_o_item_volta_uma_vez(
    amb: Ambiente, relogio: Relogio
) -> None:
    cair_no_primeiro_item(amb)
    # par oposto: com o lease ainda válido ninguém assume, e nada é gravado.
    antes = foto(amb.arm)
    cedo = gerador()
    with pytest.raises(ExecucaoComOrquestrador):
        orquestrar(amb, [cedo]).executar([CADEIA])
    assert cedo.chamadas == [] and foto(amb.arm) == antes

    relogio.avancar(seconds=PRAZO_S)
    adaptador = gerador()
    orquestrar(amb, [adaptador], limite_de_passos=2).executar([CADEIA])
    assert indices(adaptador) == ["cadeia/n0", "cadeia/n1"]
    assert itens(amb) == [("concluido", 2), ("concluido", 1)]
    assert cobrancas(amb) == [i["work_item_id"] for i in amb.itens(RUN)]
    estado = amb.armazenamento_do_orcamento().estado()
    assert estado["confirmado"]["acoes"] == 2 and estado["reservas"] == 0


def test_issue_257_item_sem_tentativas_nao_roda_de_novo(
    amb: Ambiente, relogio: Relogio
) -> None:
    for _ in range(3):
        adaptador = ComEfeito(gerador(), 1, cair)
        with pytest.raises(Queda):
            orquestrar(amb, [adaptador]).executar([CADEIA])
        relogio.avancar(seconds=PRAZO_S)
    ultimo = gerador()
    retrato = orquestrar(amb, [ultimo]).executar([CADEIA])
    assert ultimo.chamadas == [] and itens(amb) == [("falhou", 3)]
    assert [a.recurso for a in retrato.nao_executadas] == [CADEIA]
    assert amb.estado(RUN) == "concluida" and cobrancas(amb) == []
    # o item que a fila deu por `falhou` ao vencer o lease deixa o RunEvent do término.
    (item,) = amb.itens(RUN)
    assert [
        e["carga"].get("estado")
        for e in amb.eventos_da_run(RUN)
        if e["carga"].get("work_item_id") == item["work_item_id"]
    ].count("falhou") == 1


def test_issue_257_politica_que_passou_a_negar_para_sem_rodar(amb: Ambiente) -> None:
    pausar_no_primeiro_item(amb)
    amb.ciclo.retomar(WS, RUN)
    adaptador = gerador()
    orq = orquestrar(amb, [adaptador], politica=PoliticaSintetica(negar=[FONTE_SITES]))
    with pytest.raises(RetomadaDivergente):
        orq.executar([CADEIA])
    assert adaptador.chamadas == [] and amb.estado(RUN) == "falhou"
    assert len(cobrancas(amb)) == 1


def test_issue_257_item_concluido_sem_gasto_gravado_nao_retoma(amb: Ambiente) -> None:
    pausar_no_primeiro_item(amb)
    amb.ciclo.retomar(WS, RUN)
    amb.arm.tx.execute("UPDATE work_item SET resultado_parcial = '{}'")
    adaptador = gerador()
    with pytest.raises(RetomadaDivergente):
        orquestrar(amb, [adaptador]).executar([CADEIA])
    assert adaptador.chamadas == []


# ---------------------------------------------------------------- critério 3: um orquestrador
def _primeiro(pasta: str, entrou: Any, liberar: Any, saida: Any) -> None:
    arm = abrir(Path(pasta))
    try:
        amb = ambiente(arm, Relogio(), "p1")

        def esperar() -> None:
            entrou.set()
            assert liberar.wait(timeout=60)

        adaptador = ComEfeito(gerador(), 1, esperar)
        orq = orquestrar(amb, [adaptador], limite_de_passos=1, consumidor="p1")
        orq.executar([CADEIA])
        saida.put((len(adaptador.chamadas), orq.codigo.value))
    finally:
        arm.fechar()


def em_outro_processo(tmp_path: Path) -> tuple[Any, Any, Any, Any]:
    contexto = multiprocessing.get_context("spawn")
    entrou, liberar, saida = contexto.Event(), contexto.Event(), contexto.Queue()
    processo = contexto.Process(
        target=_primeiro, args=(str(tmp_path / "dados"), entrou, liberar, saida)
    )
    processo.start()
    assert entrou.wait(timeout=60)
    return processo, liberar, saida, contexto


def test_issue_257_segundo_processo_e_recusado_sem_gravar(
    amb: Ambiente, tmp_path: Path
) -> None:
    processo, liberar, saida, _ = em_outro_processo(tmp_path)
    try:
        antes = foto(amb.arm)
        adaptador = gerador()
        with pytest.raises(ExecucaoComOrquestrador) as recusa:
            orquestrar(amb, [adaptador], consumidor="p2").executar([CADEIA])
        assert recusa.value.codigo == "execucao_com_orquestrador"
        assert adaptador.chamadas == [] and foto(amb.arm) == antes
    finally:
        liberar.set()
    assert saida.get(timeout=60) == (1, "limite_de_passos")
    processo.join(timeout=60)
    assert processo.exitcode == 0 and len(cobrancas(amb)) == 1


def test_issue_257_com_o_primeiro_processo_morto_o_segundo_assume_apos_o_prazo(
    amb: Ambiente, relogio: Relogio, tmp_path: Path
) -> None:
    processo, _, _, _ = em_outro_processo(tmp_path)
    processo.kill()
    processo.join(timeout=60)
    with pytest.raises(ExecucaoComOrquestrador):
        orquestrar(amb, [gerador()], consumidor="p2").executar([CADEIA])
    relogio.avancar(seconds=PRAZO_S + 1)
    adaptador = gerador()
    orquestrar(amb, [adaptador], consumidor="p2", limite_de_passos=1).executar([CADEIA])
    assert indices(adaptador) == ["cadeia/n0"] and itens(amb) == [("concluido", 2)]
    assert len(cobrancas(amb)) == 1


def test_issue_257_quem_perdeu_o_prazo_nao_grava_mais(
    amb: Ambiente, relogio: Relogio, tmp_path: Path
) -> None:
    outra = abrir(tmp_path / "dados")
    segundo = ambiente(outra, relogio, "p2")
    depois: list[list[str]] = []

    def assumir() -> None:
        relogio.avancar(seconds=PRAZO_S + 1)
        orquestrar(segundo, [gerador()], consumidor="p2", limite_de_passos=1).executar(
            [CADEIA]
        )
        depois.append(foto(outra))

    try:
        orq = orquestrar(amb, [ComEfeito(gerador(), 1, assumir)], consumidor="p1")
        with pytest.raises(PosseDoOrquestradorPerdida):
            orq.executar([CADEIA])
        assert foto(outra) == depois[0]
    finally:
        outra.fechar()
    assert amb.estado(RUN) == "concluida" and len(cobrancas(amb)) == 1


def test_issue_257_lease_valido_segura_mesmo_com_a_posse_vencida(
    amb: Ambiente,
) -> None:
    cair_no_primeiro_item(amb)
    amb.arm.tx.execute("UPDATE posse_orquestrador SET expira_us = 0")
    antes = foto(amb.arm)
    with pytest.raises(ExecucaoComOrquestrador):
        orquestrar(amb, [gerador()]).executar([CADEIA])
    assert foto(amb.arm) == antes


# ---------------------------------------------------------------- critério 4: disjuntor aberto
def test_issue_257_fonte_aberta_segundo_nao_conclui_com_acao_em_curso(
    amb: Ambiente,
) -> None:
    def tentar_o_segundo() -> None:
        abrir_fonte(amb)
        antes = foto(amb.arm)
        with pytest.raises(ExecucaoComOrquestrador):
            orquestrar(amb, [gerador()], disjuntor=disjuntor(amb)).executar([CADEIA])
        assert foto(amb.arm) == antes and amb.estado(RUN) == "rodando"

    adaptador = ComEfeito(gerador(), 1, tentar_o_segundo)
    orquestrar(amb, [adaptador], disjuntor=disjuntor(amb), limite_de_passos=1).executar(
        [CADEIA]
    )
    assert len(cobrancas(amb)) == 1


def test_issue_257_pista_adiada_e_identificada_e_volta_depois_da_janela(
    amb: Ambiente, relogio: Relogio
) -> None:
    pausar_no_primeiro_item(amb)
    abrir_fonte(amb)
    for _ in range(2):  # antes da janela continua adiada, sem concluir
        amb.ciclo.retomar(WS, RUN)
        cedo = gerador()
        orq = orquestrar(amb, [cedo], disjuntor=disjuntor(amb))
        retrato = orq.executar([CADEIA])
        assert cedo.chamadas == [] and len(retrato.adiadas) == 1
        assert orq.codigo is CodigoDeParada.FONTE_INDISPONIVEL
        assert amb.estado(RUN) == "pausada"
    carga = [
        e["carga"]
        for e in amb.eventos_da_run(RUN)
        if e["evento"] == EVENTO_DE_ADIAMENTO
    ][-1]
    assert carga["acao"] == "expandir" and carga["recurso_tipo"] == "perfil_plataforma"
    assert (
        carga["recurso_sha256"]
        == hashlib.sha256(b"perfil_plataforma:cadeia/n1").hexdigest()
    )

    relogio.avancar(seconds=JANELA_S)
    amb.ciclo.retomar(WS, RUN)
    adaptador = gerador()
    orquestrar(amb, [adaptador], disjuntor=disjuntor(amb)).executar([CADEIA])
    assert indices(adaptador) == ["cadeia/n1", "cadeia/n2"]
    assert amb.estado(RUN) == "concluida" and len(cobrancas(amb)) == 3


# ---------------------------------------------------------------- critério 5: fonte substituta
def leitor(nome: str, custo: int, politica: str) -> AdaptadorFalso:
    return AdaptadorFalso(
        Manifesto(nome, ("dominio",), ("cnpj",), ("ler_site",), custo, 10, politica)
    )


def par() -> tuple[AdaptadorFalso, AdaptadorFalso]:
    return leitor("primaria", 1, FONTE_SITES), leitor("reserva", 2, FONTE_RFB)


def adaptadores_do_grafo(amb: Ambiente) -> list[str]:
    return [a["adaptador"] for a in amb.arm.grafo.listar_acoes(WS, RUN)]


def test_issue_257_retomada_mantem_o_adaptador_gravado(
    amb: Ambiente, relogio: Relogio
) -> None:
    abrir_fonte(amb)  # a primeira ação sai pela reserva
    primaria, reserva = par()
    pausa = ComEfeito(reserva, 1, lambda: amb.ciclo.pedir_pausa(WS, RUN))
    orquestrar(amb, [primaria, pausa], disjuntor=disjuntor(amb)).executar(
        [SITE, OUTRO_SITE]
    )
    assert adaptadores_do_grafo(amb) == ["reserva"]
    relogio.avancar(seconds=JANELA_S)
    amb.ciclo.retomar(WS, RUN)
    primaria, reserva = par()
    orq = orquestrar(amb, [primaria, reserva], disjuntor=disjuntor(amb))
    retrato = orq.executar([SITE, OUTRO_SITE])
    assert [a.adaptador for a in retrato.acoes_executadas] == ["reserva", "primaria"]
    assert amb.estado(RUN) == "concluida" and reserva.chamadas == []


def test_issue_257_item_pendente_de_fonte_aberta_nao_troca_nem_falha(
    amb: Ambiente, relogio: Relogio
) -> None:
    primaria, reserva = par()
    orq = orquestrar(amb, [ComEfeito(primaria, 1, cair), reserva])
    with pytest.raises(Queda):
        orq.executar([SITE, OUTRO_SITE])
    relogio.avancar(seconds=PRAZO_S)
    abrir_fonte(amb)
    primaria, reserva = par()
    orq = orquestrar(amb, [primaria, reserva], disjuntor=disjuntor(amb))
    orq.executar([SITE, OUTRO_SITE])
    # nada passa à frente do item gravado: a fila entrega o mais antigo primeiro.
    assert primaria.chamadas == reserva.chamadas == []
    assert amb.estado(RUN) == "pausada" and adaptadores_do_grafo(amb) == ["primaria"]
    assert itens(amb) == [("pendente", 1)]
    relogio.avancar(seconds=JANELA_S)
    amb.ciclo.retomar(WS, RUN)
    primaria, reserva = par()
    orquestrar(amb, [primaria, reserva], disjuntor=disjuntor(amb)).executar(
        [SITE, OUTRO_SITE]
    )
    assert itens(amb)[0] == ("concluido", 2) and amb.estado(RUN) == "concluida"


def test_issue_257_adaptador_gravado_que_sumiu_para_sem_rodar(amb: Ambiente) -> None:
    primaria, reserva = par()
    pausa = ComEfeito(primaria, 1, lambda: amb.ciclo.pedir_pausa(WS, RUN))
    orquestrar(amb, [pausa, reserva]).executar([SITE, OUTRO_SITE])
    amb.ciclo.retomar(WS, RUN)
    _, reserva = par()
    with pytest.raises(RetomadaDivergente):
        orquestrar(amb, [reserva]).executar([SITE, OUTRO_SITE])
    assert reserva.chamadas == []


# ---------------------------------------------------------------- critério 7: cancelamento
def test_issue_257_cancelar_com_acao_em_curso_nao_grava_estado_final(
    amb: Ambiente,
) -> None:
    def cancelar() -> None:
        amb.ciclo.pedir_cancelamento(WS, RUN)
        antes = foto(amb.arm)
        with pytest.raises(ExecucaoComOrquestrador):
            orquestrar(amb, [gerador()]).executar([CADEIA])
        assert foto(amb.arm) == antes and amb.estado(RUN) == "cancelando"

    orquestrar(amb, [ComEfeito(gerador(), 1, cancelar)]).executar([CADEIA])
    assert amb.estado(RUN) == "cancelada" and len(cobrancas(amb)) == 1


def test_issue_257_cancelar_depois_da_queda_espera_o_lease(
    amb: Ambiente, relogio: Relogio
) -> None:
    cair_no_primeiro_item(amb)
    amb.ciclo.pedir_cancelamento(WS, RUN)
    with pytest.raises(ExecucaoComOrquestrador):
        orquestrar(amb, [gerador()]).executar([CADEIA])
    assert amb.estado(RUN) == "cancelando"
    relogio.avancar(seconds=PRAZO_S)
    adaptador = gerador()
    orquestrar(amb, [adaptador]).executar([CADEIA])
    assert amb.estado(RUN) == "cancelada" and adaptador.chamadas == []
    assert cobrancas(amb) == []


def test_issue_257_parada_com_item_de_outro_sob_lease_nao_e_gravada(
    amb: Ambiente,
) -> None:
    def outro_toma_um_item() -> None:
        amb.fila.enfileirar(RUN, "coletar", "recurso-alheio", "home")
        assert amb.fila.tomar("alheio", investigation_run_id=RUN) is not None

    adaptador = ComEfeito(gerador(), 1, outro_toma_um_item)
    with pytest.raises(OrquestracaoInvalida, match="lease válido"):
        orquestrar(amb, [adaptador], limite_de_passos=1).executar([CADEIA])
    assert amb.estado(RUN) == "rodando" and amb.paradas(RUN) == []


# ---------------------------------------------------------------- critério 8: mesma conexão
@pytest.mark.parametrize("peca", ["disjuntor", "posse"])
@pytest.mark.parametrize("pasta", ["dados", "outros-dados"])
def test_issue_257_recusa_outra_conexao_em_transacao_propria(
    amb: Ambiente, tmp_path: Path, peca: str, pasta: str
) -> None:
    outra = abrir(tmp_path / pasta)
    try:
        outra.tx.execute("BEGIN")
        extra: Any = (
            Disjuntor(DisjuntorSqlite(outra, workspace_id=WS), REGRAS)
            if peca == "disjuntor"
            else PosseSqlite(outra, workspace_id=WS)
        )
        with pytest.raises(OrquestracaoInvalida, match="mesma conexão"):
            orquestrar(amb, [gerador()], **{peca: extra})
        assert outra.tx.in_transaction
        outra.tx.execute("ROLLBACK")
    finally:
        outra.fechar()
    assert amb.estado(RUN) == "na_fila"


def test_issue_257_mesma_conexao_em_transacao_de_quem_chama_e_aceita(
    amb: Ambiente,
) -> None:
    with amb.eventos.transacao():
        orquestrar(amb, [gerador()], disjuntor=disjuntor(amb))
        assert amb.arm.tx.in_transaction
    assert not amb.arm.tx.in_transaction


def test_issue_257_posse_de_outro_workspace_e_recusada(amb: Ambiente) -> None:
    with pytest.raises(OrquestracaoInvalida, match="outro Workspace"):
        orquestrar(
            amb, [gerador()], posse=PosseSqlite(amb.arm, workspace_id="ws-outro")
        )


# ---------------------------------------------------------------- posse e calibração
def test_issue_257_posse_no_limite_do_prazo(amb: Ambiente) -> None:
    relogio = Relogio(passo=timedelta(0))
    posse = PosseSqlite(amb.arm, workspace_id=WS, relogio=relogio)
    assert posse.assumir(RUN, 10) == 1
    relogio.avancar(seconds=9.999999)
    assert posse.assumir(RUN, 10) is None
    relogio.avancar(microseconds=1)
    assert posse.assumir(RUN, 10) == 2
    assert not posse.renovar(RUN, 1, 10) and posse.renovar(RUN, 2, 10)
    posse.soltar(RUN, 1)  # a geração antiga não solta a nova
    assert posse.assumir(RUN, 10) is None
    posse.soltar(RUN, 2)
    assert posse.assumir(RUN, 10) == 3


@pytest.mark.parametrize("run", ["", "x" * 201, "run-inexistente"])
def test_issue_257_posse_recusa_execucao_invalida(amb: Ambiente, run: str) -> None:
    antes = foto(amb.arm)
    with pytest.raises((ExecucaoInvalida, ErroPersistencia)):
        amb.posse().assumir(run, 10)
    assert foto(amb.arm) == antes


def test_issue_257_posse_recusa_relogio_sem_fuso(amb: Ambiente) -> None:
    ingenuo = Relogio().agora.replace(tzinfo=None)
    posse = PosseSqlite(amb.arm, workspace_id=WS, relogio=lambda: ingenuo)
    with pytest.raises(ExecucaoInvalida):
        posse.assumir(RUN, 10)


@pytest.mark.parametrize("valor", [None, 0, -1, True, 3600.5, "valor-recusado-257"])
def test_issue_257_calibracao_do_prazo_invalida(valor: object) -> None:
    dados: dict[str, Any] = {
        "duracao_do_lease_s": 300,
        "compartilhamento": {
            "max_passos_sem_admissao": 4,
            "validade_da_vez_s": 60,
            "validade_da_reserva_s": 60,
        },
        "validade_da_posse_s": valor,
    }
    with pytest.raises(ConfiguracaoInvalida) as erro:
        CalibracaoDuravel.carregar(dados)
    assert "validade_da_posse_s" in str(erro.value)
    assert "recusado" not in str(erro.value)
    del dados["validade_da_posse_s"]
    with pytest.raises(ConfiguracaoInvalida):
        CalibracaoDuravel.carregar(dados)


def test_issue_257_alvo_nao_aparece_na_recusa(amb: Ambiente) -> None:
    cair_no_primeiro_item(amb)
    with pytest.raises(ExecucaoComOrquestrador) as recusa:
        orquestrar(amb, [gerador()]).executar([CADEIA])
    assert ALVO not in str(recusa.value) and RUN not in str(recusa.value)


# ---------------------------------------------------------------- laudo do PR #284
def alheio_toma_o_item(
    amb: Ambiente, relogio: Relogio, pedido: str | None
) -> Callable[[], None]:
    """Com a ação em curso, o lease vence e outro consumidor da fila toma o item."""

    def agir() -> None:
        relogio.avancar(seconds=PRAZO_S + 1)
        assert amb.fila.tomar("alheio", investigation_run_id=RUN) is not None
        if pedido is not None:
            getattr(amb.ciclo, pedido)(WS, RUN)

    return agir


@pytest.mark.parametrize(
    ("pedido", "estado"),
    [
        ("pedir_cancelamento", "cancelando"),
        ("pedir_pausa", "pausando"),
        (None, "rodando"),
    ],
)
def test_issue_257_item_largado_e_tomado_por_outro_impede_o_estado_final(
    amb: Ambiente, relogio: Relogio, pedido: str | None, estado: str
) -> None:
    adaptador = ComEfeito(gerador(), 1, alheio_toma_o_item(amb, relogio, pedido))
    with pytest.raises(LeaseInvalido):
        orquestrar(amb, [adaptador], consumidor="p1").executar([CADEIA])
    (item,) = amb.itens(RUN)
    assert item["estado"] == "em_execucao" and item["dono"] == "alheio"
    assert amb.estado(RUN) == estado and amb.paradas(RUN) == []


def test_issue_257_item_largado_com_lease_proprio_nao_impede_o_estado_final(
    amb: Ambiente,
) -> None:
    tomar = amb.fila.tomar

    def outra_tentativa(*args: Any, **kwargs: Any) -> Any:
        item = tomar(*args, **kwargs)
        assert item is not None
        return replace(item, tentativas=9)

    amb.fila.tomar = outra_tentativa  # type: ignore[method-assign]
    with pytest.raises((OrquestracaoInvalida, ReservaInvalida)):
        orquestrar(amb, [gerador()], consumidor="p1").executar([CADEIA])
    (item,) = amb.itens(RUN)
    assert item["estado"] == "em_execucao" and item["dono"] == "p1"
    assert amb.estado(RUN) == "falhou"


@pytest.mark.parametrize("campo", ["duracao_do_lease_s", "validade_da_posse_s"])
def test_issue_257_lease_e_posse_passam_do_teto_da_acao_de_site(campo: str) -> None:
    assert getattr(calibracao(), campo) > Limites().tempo_por_execucao_s


def test_issue_257_relogio_que_volta_nao_encurta_a_posse(amb: Ambiente) -> None:
    relogio = Relogio(passo=timedelta(0))
    posse = PosseSqlite(amb.arm, workspace_id=WS, relogio=relogio)
    assert posse.assumir(RUN, 10) == 1
    relogio.avancar(seconds=-5)
    assert posse.renovar(RUN, 1, 10)
    relogio.avancar(seconds=14.999999)  # o prazo gravado segue o da posse assumida
    assert posse.assumir(RUN, 10) is None
    relogio.avancar(microseconds=1)
    assert posse.assumir(RUN, 10) == 2


def test_issue_257_espera_no_rodizio_renova_a_posse(
    amb: Ambiente, relogio: Relogio
) -> None:
    voltas: list[None] = []
    outro = amb.posse()

    def esperar() -> None:
        # cada volta dura quase o prazo inteiro: sem renovar, a posse venceria na segunda.
        assert outro.assumir(RUN, PRAZO_S) is None
        relogio.avancar(seconds=PRAZO_S - 1)
        voltas.append(None)

    livro = amb.livro(RUN)
    reservar = livro.reservar

    def esperar_duas_vezes(*args: Any, **kwargs: Any) -> Any:
        if len(voltas) < 3:
            raise AguardandoVez
        return reservar(*args, **kwargs)

    livro.reservar = esperar_duas_vezes  # type: ignore[method-assign]
    orquestrar(
        amb, [gerador()], orcamento=livro, esperar=esperar, limite_de_passos=1
    ).executar([CADEIA])
    assert len(voltas) == 3 and amb.estado(RUN) == "concluida"


@pytest.mark.parametrize("perder", [True, False])
def test_issue_257_quem_perdeu_a_posse_nao_sai_do_rodizio_por_outro(
    amb: Ambiente, relogio: Relogio, perder: bool
) -> None:
    saidas: list[None] = []
    livro = amb.livro(RUN)
    encerrar = livro.encerrar

    def contar() -> None:
        saidas.append(None)
        encerrar()

    livro.encerrar = contar  # type: ignore[method-assign]

    def outro_assume() -> None:
        if perder:
            relogio.avancar(seconds=PRAZO_S + 1)
            assert amb.posse().assumir(RUN, PRAZO_S) == 2

    orq = orquestrar(
        amb,
        [ComEfeito(gerador(), 1, outro_assume)],
        orcamento=livro,
        limite_de_passos=1,
    )
    if perder:
        with pytest.raises(PosseDoOrquestradorPerdida):
            orq.executar([CADEIA])
    else:
        orq.executar([CADEIA])
    assert len(saidas) == (0 if perder else 1)


def test_issue_257_retomada_pontua_e_segue_como_sem_pausa(
    amb: Ambiente,
) -> None:
    amb.criar_run("run-direta")
    direta = amb.orquestrador(
        "run-direta",
        [gerador()],
        objetivo=objetivo_inalcancavel(),
        limite_de_passos=4,
    ).executar([CADEIA])
    pausa = ComEfeito(gerador(), 2, lambda: amb.ciclo.pedir_pausa(WS, RUN))
    orquestrar(amb, [pausa], limite_de_passos=4).executar([CADEIA])
    amb.ciclo.retomar(WS, RUN)
    depois = gerador()
    retomada = orquestrar(amb, [depois], limite_de_passos=4).executar([CADEIA])
    assert indices(depois) == ["cadeia/n2", "cadeia/n3"]
    assert [p.pontuacao for p in retomada.passos] == [
        p.pontuacao for p in direta.passos
    ]
