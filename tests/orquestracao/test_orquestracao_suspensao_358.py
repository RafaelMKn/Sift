"""Suspensão após o vínculo e retomada sem item (#358). SQLite real, relógio e fontes sintéticos."""

import multiprocessing
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from duravel_sintetico import WS, Ambiente, Relogio, abrir, ambiente
from orquestracao_sinteticas import (
    CNPJ,
    MANIFESTO_RFB,
    OUTRO_SITE,
    SITE,
    AdaptadorFalso,
    aresta,
    consulta_rfb,
    leitor_site,
    objetivo_inalcancavel,
)

from raio_x.execucao.investigacao_modelo import ParadaDaInvestigacao
from raio_x.orquestracao import (
    ExecucaoComOrquestrador,
    PosseDoOrquestradorPerdida,
    RetomadaDivergente,
)
from raio_x.pistas import Action, Clue, Decisao, Manifesto, PolicyGate, Relacao

RUN = "run-suspensao"


@pytest.fixture
def amb(tmp_path: Path) -> Iterator[Ambiente]:
    arm = abrir(tmp_path / "dados")
    try:
        a = ambiente(arm, Relogio(passo=timedelta(0)))
        a.criar_run(RUN)
        yield a
    finally:
        arm.fechar()


def verificar(amb: Ambiente, tentativas: list[int]) -> None:
    itens = amb.itens(RUN)
    ids = sorted(i["work_item_id"] for i in itens)
    assert amb.estado(RUN) == "concluida"
    assert [i["tentativas"] for i in itens] == tentativas
    assert all(i["estado"] == "concluido" and i["dono"] is None for i in itens)
    assert sorted(a.work_item_id for a in amb.grafo.ler(RUN).acoes) == ids
    assert (
        amb.arm.tx.execute("SELECT COUNT(*) FROM orcamento_reserva").fetchone()[0] == 0
    )
    gastos = amb.armazenamento_do_orcamento().listar_gastos()
    assert sorted(g["work_item_id"] for g in gastos) == ids


def antes(objeto: Any, metodo: str, parar: Callable[[], None], vez: int = 1) -> None:
    original = getattr(objeto, metodo)

    def chamar(*args: Any, **kwargs: Any) -> Any:
        nonlocal vez
        vez -= 1
        if vez == 0:
            parar()
        return original(*args, **kwargs)

    setattr(objeto, metodo, chamar)


@pytest.mark.parametrize("segundos", [61, 419, 420, 421])
@pytest.mark.parametrize("ponto", ["checkpoint", "acao", "confirmacao", "conclusao"])
def test_issue_358_so_refaz_o_item_interrompido(
    amb: Ambiente, ponto: str, segundos: int
) -> None:
    """O primeiro site já foi cobrado. No segundo, suspenda até no meio da gravação final."""
    sites = leitor_site([OUTRO_SITE])
    livro = amb.livro(RUN)
    orq = amb.orquestrador(RUN, [sites], orcamento=livro)
    objeto, metodo = {
        "checkpoint": (orq, "_rodar"),
        "acao": (sites, "executar"),
        "confirmacao": (livro, "confirmar"),
        "conclusao": (amb.fila, "concluir"),
    }[ponto]
    antes(objeto, metodo, lambda: amb.relogio.avancar(seconds=segundos), 2)
    sementes = [SITE, OUTRO_SITE]
    retrato = orq.executar(sementes)
    if segundos < 420:
        verificar(amb, [1, 1])
        assert len(sites.chamadas) == 2 and len(amb.paradas(RUN)) == 1
        return
    assert amb.estado(RUN) == "pausada"
    assert amb.paradas(RUN) == [
        {"codigo": "lease_expirado", "estado_final": "pausada", "passos": 1}
    ]
    assert ParadaDaInvestigacao(amb.paradas(RUN)[0]["codigo"]).como_dict() == {
        "codigo": "lease_expirado",
        "natureza": "precisa_de_acao",
    }
    primeiro, segundo = amb.itens(RUN)
    assert (primeiro["estado"], segundo["estado"]) == ("concluido", "pendente")
    assert len(retrato.passos) == len(retrato.nao_executadas) == 1
    assert len(retrato.roteamento.resultados) == 1
    assert (
        CNPJ not in retrato.roteamento.nos and "cnpj" not in retrato.campos_conhecidos
    )
    assert amb.armazenamento_do_orcamento().estado()["reservas"] == 0
    assert [
        g["work_item_id"] for g in amb.armazenamento_do_orcamento().listar_gastos()
    ] == [primeiro["work_item_id"]]
    amb.ciclo.retomar(WS, RUN)
    volta = leitor_site([OUTRO_SITE])
    amb.orquestrador(RUN, [volta]).executar(sementes)
    assert volta.chamadas == list(retrato.nao_executadas)
    assert amb.itens(RUN)[0] == primeiro
    verificar(amb, [1, 2])


@pytest.mark.parametrize("segundos", [61, 420, 421])
def test_issue_358_timeout_so_pausa_com_lease_vencido(
    amb: Ambiente, segundos: int
) -> None:
    def expirar() -> None:
        amb.relogio.avancar(seconds=segundos)
        raise TimeoutError

    sites = leitor_site([])
    antes(sites, "executar", expirar)
    orq = amb.orquestrador(RUN, [sites])
    if segundos < 420:
        with pytest.raises(TimeoutError):
            orq.executar([SITE])
        estado, codigo = "falhou", "erro"
    else:
        orq.executar([SITE])
        estado, codigo = "pausada", "lease_expirado"
    assert amb.estado(RUN) == estado
    assert amb.paradas(RUN) == [{"codigo": codigo, "estado_final": estado, "passos": 0}]
    (item,) = amb.itens(RUN)
    assert item["estado"] == "pendente" and item["dono"] is None
    assert not amb.armazenamento_do_orcamento().listar_gastos()
    assert amb.armazenamento_do_orcamento().estado()["reservas"] == 0
    if estado == "pausada":
        amb.ciclo.retomar(WS, RUN)
        volta = leitor_site([])
        amb.orquestrador(RUN, [volta]).executar([SITE])
        assert len(volta.chamadas) == 1
        verificar(amb, [2])


def disputar(pasta: Path, instante: datetime, venceu: bool) -> None:
    arm = abrir(pasta)
    try:
        outro = ambiente(arm, Relogio(instante), "sucessor")
        sites = leitor_site([])
        orq = outro.orquestrador(RUN, [sites], consumidor="sucessor")
        if venceu:
            orq.executar([SITE])
            assert len(sites.chamadas) == 1
            verificar(outro, [2])
        else:
            with pytest.raises(ExecucaoComOrquestrador):
                orq.executar([SITE])
            assert not sites.chamadas
    finally:
        arm.fechar()


@pytest.mark.parametrize(
    ("segundos", "ponto"),
    [
        (61, "checkpoint"),
        (421, "checkpoint"),
        (61, "acao"),
        (421, "acao"),
        (421, "timeout"),
    ],
)
def test_issue_358_dois_processos_uma_cobranca(
    amb: Ambiente, tmp_path: Path, segundos: int, ponto: str
) -> None:
    sites = leitor_site([])
    orq = amb.orquestrador(RUN, [sites], consumidor="primeiro")
    venceu = segundos > 420

    def suspender() -> None:
        amb.relogio.avancar(seconds=segundos)
        processo = multiprocessing.get_context("spawn").Process(
            target=disputar, args=(tmp_path / "dados", amb.relogio.agora, venceu)
        )
        processo.start()
        try:
            processo.join(timeout=30)
            assert processo.exitcode == 0
        finally:
            if processo.is_alive():
                processo.kill()
                processo.join()
            processo.close()
        if ponto == "timeout":
            raise TimeoutError

    if ponto == "checkpoint":
        antes(orq, "_rodar", suspender)
    else:
        antes(sites, "executar", suspender)
    if venceu:
        with pytest.raises(PosseDoOrquestradorPerdida):
            orq.executar([SITE])
    else:
        orq.executar([SITE])
    verificar(amb, [2 if venceu else 1])
    assert len(amb.paradas(RUN)) == 1 and amb.paradas(RUN)[0]["codigo"] == "sem_pistas"


@pytest.mark.parametrize("pedido", ["pausa", "cancelamento"])
def test_issue_358_pedido_prevalece_sobre_o_vencimento(
    amb: Ambiente, pedido: str
) -> None:
    def parar() -> None:
        getattr(amb.ciclo, f"pedir_{pedido}")(WS, RUN)
        amb.relogio.avancar(seconds=421)

    sites = leitor_site()
    antes(sites, "executar", parar)
    amb.orquestrador(RUN, [sites]).executar([SITE])
    estado = "pausada" if pedido == "pausa" else "cancelada"
    assert amb.estado(RUN) == amb.paradas(RUN)[-1]["codigo"] == estado
    assert not amb.armazenamento_do_orcamento().listar_gastos()
    assert amb.armazenamento_do_orcamento().estado()["reservas"] == 0


def test_issue_358_suspensoes_repetidas_respeitam_limite_da_fila(amb: Ambiente) -> None:
    for tentativa in (1, 2, 3):
        sites = leitor_site([])
        antes(sites, "executar", lambda: amb.relogio.avancar(seconds=421))
        amb.orquestrador(RUN, [sites]).executar([SITE])
        (item,) = amb.itens(RUN)
        assert item["tentativas"] == tentativa
        assert item["estado"] == ("falhou" if tentativa == 3 else "pendente")
        assert amb.paradas(RUN)[-1]["codigo"] == "lease_expirado"
        amb.ciclo.retomar(WS, RUN)
    volta = leitor_site([])
    amb.orquestrador(RUN, [volta]).executar([SITE])
    assert not volta.chamadas and amb.estado(RUN) == "concluida"
    assert not amb.armazenamento_do_orcamento().listar_gastos()
    assert amb.armazenamento_do_orcamento().estado()["reservas"] == 0


class Queda(BaseException):
    """Interrompe o laço antes de criar o primeiro item."""


@pytest.mark.parametrize("como", ["fila", "reserva", "queda"])
def test_issue_358_outra_semente_segue_apos_pausa_ou_queda(
    amb: Ambiente, como: str
) -> None:
    def resolver(host: str) -> list[str]:
        if host == OUTRO_SITE.valor:
            raise OSError
        return ["93.184.216.34"]

    def interromper() -> None:
        if como == "queda":
            raise Queda
        amb.ciclo.pedir_pausa(WS, RUN)

    politica = PolicyGate(
        resolvedor=resolver, guardrail_url=lambda _: {"decisao": "APROVADA"}
    )
    sites = leitor_site()
    sementes = [OUTRO_SITE, SITE, SITE]
    livro = amb.livro(RUN)
    if como == "fila":
        interromper()
    else:
        antes(livro, "reservar", interromper)
        orq = amb.orquestrador(RUN, [sites], politica=politica, orcamento=livro)
        if como == "queda":
            with pytest.raises(Queda):
                orq.executar(sementes)
        else:
            orq.executar(sementes)
    assert not amb.itens(RUN) and not sites.chamadas
    if como != "queda":
        amb.ciclo.retomar(WS, RUN)
    amb.orquestrador(
        RUN,
        [sites, consulta_rfb()],
        politica=politica,
        objetivo=objetivo_inalcancavel(),
    ).executar(sementes)
    assert [a.recurso for a in sites.chamadas] == [SITE]
    verificar(amb, [1, 1])


def test_issue_358_passo_desfeito_remove_vinculo_em_memoria(amb: Ambiente) -> None:
    livro = amb.livro(RUN)
    orq = amb.orquestrador(RUN, [leitor_site()], orcamento=livro)
    antes(livro, "vincular", lambda: amb.relogio.avancar(seconds=61))
    antes(livro, "reservar", lambda: amb.ciclo.pedir_pausa(WS, RUN), 2)
    retrato = orq.executar([SITE])
    assert amb.estado(RUN) == "pausada" and not amb.itens(RUN)
    (pendente,) = retrato.nao_executadas
    assert pendente.chave not in orq._vinculadas


def test_issue_358_sem_item_endereco_interno_nao_pausa(amb: Ambiente) -> None:
    amb.ciclo.pedir_pausa(WS, RUN)
    amb.ciclo.retomar(WS, RUN)
    politica = PolicyGate(
        resolvedor=lambda _: ["10.0.0.1"],
        guardrail_url=lambda _: {"decisao": "APROVADA"},
    )
    orq = amb.orquestrador(RUN, [leitor_site()], politica=politica)
    retrato = orq.executar([SITE])
    assert retrato.descartes[0].detalhe == "dns_resolve_para_interno"
    assert amb.paradas(RUN)[0]["codigo"] == "sem_pistas"
    verificar(amb, [])


@pytest.mark.parametrize("permitida", ["semente", "link", "nenhuma"])
def test_issue_358_politica_confere_todas_as_pistas_da_acao_gravada(
    amb: Ambiente, permitida: str
) -> None:
    """O primeiro site perde DNS. O segundo é semente e destino de links_to."""

    class Politica:
        def avaliar(self, acao: Action, manifesto: Manifesto, pista: Clue) -> Decisao:
            if acao.recurso == SITE:
                return Decisao(False, "dns_nao_resolveu")
            if acao.recurso == OUTRO_SITE:
                origem = "semente" if pista.semente else "link"
                if origem != permitida:
                    return Decisao(False, "dns_resolve_para_interno")
            return Decisao(True)

    def links(acao: Action):
        yield aresta(acao, MANIFESTO_RFB, Relacao.LINKS_TO, CNPJ, OUTRO_SITE)

    sementes = [SITE, OUTRO_SITE, CNPJ]
    fontes = [leitor_site([]), AdaptadorFalso(MANIFESTO_RFB, links)]
    antes(amb.fila, "concluir", lambda: amb.ciclo.pedir_pausa(WS, RUN), 3)
    amb.orquestrador(RUN, fontes, objetivo=objetivo_inalcancavel()).executar(sementes)
    assert amb.estado(RUN) == "pausada" and len(amb.itens(RUN)) == 3
    gastos = amb.armazenamento_do_orcamento().listar_gastos()
    amb.ciclo.retomar(WS, RUN)
    orq = amb.orquestrador(
        RUN, fontes, politica=Politica(), objetivo=objetivo_inalcancavel()
    )
    if permitida == "nenhuma":
        with pytest.raises(RetomadaDivergente, match="política"):
            orq.executar(sementes)
        assert amb.estado(RUN) == "falhou"
    else:
        orq.executar(sementes)
        assert amb.estado(RUN) == "pausada"
        assert amb.paradas(RUN)[-1]["codigo"] == "nome_nao_resolvido"
    assert amb.armazenamento_do_orcamento().listar_gastos() == gastos
