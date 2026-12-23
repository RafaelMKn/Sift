"""Falha passageira na retomada, tomada atômica do item e recuperação com posse (#288).

Só dados sintéticos: nós `example.com`, DNS falso e relógio injetado. Sem rede.
"""

from collections.abc import Iterator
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
    compartilhamento,
)
from orquestracao_sinteticas import (
    OUTRO_SITE,
    SITE,
    AdaptadorFalso,
    consulta_rfb,
    leitor_site,
    objetivo_inalcancavel,
)

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_posse import PosseSqlite
from raio_x.erros import BancoOcupado, ExecucaoInvalida
from raio_x.execucao.ciclo import Ciclo
from raio_x.execucao.grafo import sha256_do_recurso
from raio_x.orquestracao import CodigoDeParada, RetomadaDivergente
from raio_x.pistas import Action, Direitos, PolicyGate, Result

RUN = "run-1"
PRAZO_S = 420
PUBLICO = "93.184.216.34"


class Queda(BaseException):
    """A morte do processo: nada do laço a trata."""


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


class Dns:
    """Resolvedor falso: falha nas próximas `n` consultas de um host, ou responde o que for dado."""

    def __init__(self) -> None:
        self.falhas: dict[str, int] = {}
        self.respostas: dict[str, str] = {}

    def __call__(self, host: str) -> list[str]:
        if self.falhas.get(host, 0):
            self.falhas[host] -= 1
            raise OSError("falha sintética de resolução")
        return [self.respostas.get(host, PUBLICO)]


def politica(dns: Dns) -> PolicyGate:
    return PolicyGate(resolvedor=dns, guardrail_url=lambda _: {"decisao": "APROVADA"})


class Pausando(AdaptadorFalso):
    """O adaptador dado, que pede a pausa na primeira chamada."""

    def __init__(self, base: AdaptadorFalso, amb: Ambiente) -> None:
        super().__init__(base.manifesto, base._roteiro)
        self._amb = amb

    def executar(self, acao: Action) -> Result:
        resultado = super().executar(acao)
        self._amb.ciclo.pedir_pausa(WS, RUN)
        return resultado


def rodar(amb: Ambiente, dns: Dns, adaptadores: list[AdaptadorFalso] | None = None):
    orq = amb.orquestrador(
        RUN,
        adaptadores or [leitor_site(), consulta_rfb()],
        politica=politica(dns),
        objetivo=objetivo_inalcancavel(),
    )
    orq.executar([SITE, OUTRO_SITE])
    return orq


def pausar_no_primeiro_item(amb: Ambiente, dns: Dns) -> None:
    rodar(amb, dns, [Pausando(leitor_site(), amb), consulta_rfb()])
    assert amb.estado(RUN) == "pausada" and len(amb.itens(RUN)) == 1
    amb.ciclo.retomar(WS, RUN)


def cobrados(amb: Ambiente) -> list[str]:
    livro = amb.armazenamento_do_orcamento()
    return [g["work_item_id"] for g in livro.listar_gastos()]


def itens(amb: Ambiente) -> list[tuple[str, int]]:
    return [(i["estado"], i["tentativas"]) for i in amb.itens(RUN)]


def foto(arm: ArmazenamentoSqlite) -> list[str]:
    return list(arm.tx.iterdump())


# ---------------------------------------------------------------- critério 1: resolução de nome
@pytest.mark.parametrize(
    "host",
    ["example.com", "example.com.br"],
    ids=["item_concluido", "acao_ainda_nao_gravada"],
)
def test_issue_288_nome_que_falha_uma_vez_pausa_e_a_retomada_seguinte_termina(
    amb: Ambiente, host: str
) -> None:
    dns = Dns()
    pausar_no_primeiro_item(amb, dns)
    antes = (itens(amb), cobrados(amb))
    dns.falhas[host] = 1
    adaptadores = [leitor_site(), consulta_rfb()]
    orq = rodar(amb, dns, adaptadores)
    assert orq.codigo is CodigoDeParada.NOME_NAO_RESOLVIDO
    assert amb.estado(RUN) == "pausada"
    assert amb.paradas(RUN)[-1]["codigo"] == "nome_nao_resolvido"
    assert [a.chamadas for a in adaptadores] == [[], []]
    assert (itens(amb), cobrados(amb)) == antes

    amb.ciclo.retomar(WS, RUN)
    rodar(amb, dns)
    assert amb.estado(RUN) == "concluida"
    assert itens(amb) == [("concluido", 1)] * 3  # os dois sites e o CNPJ
    assert sorted(cobrados(amb)) == sorted(i["work_item_id"] for i in amb.itens(RUN))


def test_issue_288_nome_que_falha_com_item_gravado_e_nao_tomado(
    amb: Ambiente,
) -> None:
    dns = Dns()
    tomar = amb.fila.tomar

    def pausar(*args: Any, **kwargs: Any) -> Any:
        amb.ciclo.pedir_pausa(WS, RUN)
        amb.fila.tomar = tomar  # type: ignore[method-assign]
        return tomar(*args, **kwargs)

    amb.fila.tomar = pausar  # type: ignore[method-assign]
    rodar(amb, dns)
    assert itens(amb) == [("pendente", 0)]
    amb.ciclo.retomar(WS, RUN)
    (gravada,) = amb.grafo.ler(RUN).acoes
    dns.falhas[gravada.acao.recurso.valor] = 1
    assert rodar(amb, dns).codigo is CodigoDeParada.NOME_NAO_RESOLVIDO
    assert amb.estado(RUN) == "pausada" and itens(amb) == [("pendente", 0)]


@pytest.mark.parametrize("negativa", ["endereco_interno", "fonte_sem_direito"])
def test_issue_288_politica_que_nega_continua_em_falhou(
    amb: Ambiente, negativa: str
) -> None:
    """Par oposto, na mesma retomada em que outra falha de nome pausaria."""
    dns = Dns()
    pausar_no_primeiro_item(amb, dns)
    pausa = amb.paradas(RUN)
    if negativa == "endereco_interno":
        dns.respostas["example.com"] = "10.0.0.1"
        gate = politica(dns)
    else:
        gate = PolicyGate(
            resolvedor=dns,
            guardrail_url=lambda _: {"decisao": "APROVADA"},
            direitos={"Fonte alheia": Direitos("permitido", True, True)},
        )
    orq = amb.orquestrador(
        RUN,
        [leitor_site(), consulta_rfb()],
        politica=gate,
        objetivo=objetivo_inalcancavel(),
    )
    with pytest.raises(RetomadaDivergente):
        orq.executar([SITE, OUTRO_SITE])
    assert amb.estado(RUN) == "falhou" and len(cobrados(amb)) == 1
    assert amb.paradas(RUN)[len(pausa) :][-1]["codigo"] == "erro"


def test_issue_288_nome_que_ja_nao_resolvia_nao_prende_a_execucao(
    amb: Ambiente,
) -> None:
    """O descarte gravado na primeira rodada não vira pausa a cada retomada."""
    dns = Dns()
    dns.falhas["example.com.br"] = 100
    pausar_no_primeiro_item(amb, dns)
    gravados = amb.grafo.ler(RUN).descartes
    assert ("dns_nao_resolveu", sha256_do_recurso(OUTRO_SITE)) in {
        (d.codigo, d.recurso_sha256) for d in gravados
    }
    orq = rodar(amb, dns)
    assert orq.codigo is CodigoDeParada.SEM_PISTAS
    assert amb.estado(RUN) == "concluida"


def test_issue_288_cancelamento_pedido_vence_a_falha_de_nome(amb: Ambiente) -> None:
    dns = Dns()
    pausar_no_primeiro_item(amb, dns)
    amb.ciclo.iniciar(WS, RUN)
    amb.ciclo.pedir_cancelamento(WS, RUN)
    dns.falhas["example.com"] = 1
    assert rodar(amb, dns).codigo is CodigoDeParada.CANCELADA
    assert amb.estado(RUN) == "cancelada"


# ---------------------------------------------------------------- critério 2: tomar e vincular
@pytest.mark.parametrize("com_sucessor", [True, False])
def test_issue_288_sucessor_nao_entra_entre_gravar_tomar_e_vincular(
    amb: Ambiente, relogio: Relogio, tmp_path: Path, com_sucessor: bool
) -> None:
    """O primeiro para por mais que o prazo antes de tomar; o sucessor usa outra conexão."""
    outra = abrir(tmp_path / "dados")
    outra.tx.execute("PRAGMA busy_timeout = 50")
    segundo = ambiente(outra, relogio, "p2")
    recusas: list[BaseException] = []
    tomar = amb.fila.tomar

    def parar_e_tomar(*args: Any, **kwargs: Any) -> Any:
        amb.fila.tomar = tomar  # type: ignore[method-assign]
        relogio.avancar(seconds=PRAZO_S + 1)
        if com_sucessor:

            def morrer(*_: Any, **__: Any) -> Any:
                raise Queda  # o sucessor grava o item dele e para antes de tomar

            segundo.fila.tomar = morrer  # type: ignore[method-assign]
            try:
                segundo.orquestrador(RUN, [leitor_site()]).executar([SITE])
            except (BancoOcupado, Queda) as erro:
                recusas.append(erro)
        return tomar(*args, **kwargs)

    amb.fila.tomar = parar_e_tomar  # type: ignore[method-assign]
    # a reserva do primeiro tem de durar mais que a parada, que é o que se testa aqui.
    regras = replace(compartilhamento(), validade_da_reserva_s=3600.0)
    livro = amb.livro(RUN, regras=regras)
    try:
        amb.orquestrador(
            RUN, [leitor_site()], consumidor="p1", orcamento=livro
        ).executar([SITE])
    finally:
        outra.fechar()
    assert [type(e) for e in recusas] == ([BancoOcupado] if com_sucessor else [])
    assert amb.estado(RUN) == "concluida" and itens(amb) == [("concluido", 1)]
    assert len(cobrados(amb)) == 1


@pytest.mark.parametrize("parada", [Queda, RuntimeError])
def test_issue_288_parada_entre_tomar_e_vincular_nao_grava_item(
    amb: Ambiente, parada: type[BaseException]
) -> None:
    livro = amb.livro(RUN)

    def parar(*_: Any, **__: Any) -> None:
        raise parada()

    livro.vincular = parar  # type: ignore[method-assign]
    orq = amb.orquestrador(RUN, [leitor_site()], orcamento=livro)
    with pytest.raises(parada):
        orq.executar([SITE])
    assert amb.itens(RUN) == [] and amb.grafo.ler(RUN).acoes == ()


# ---------------------------------------------------------------- critério 3: reinício
def ciclo_com_posse(amb: Ambiente) -> Ciclo:
    return Ciclo(
        amb.arm.execucao,
        agora=amb.relogio,
        eventos=amb.eventos,
        posse_de=lambda ws: PosseSqlite(amb.arm, workspace_id=ws, relogio=amb.relogio),
    )


@pytest.fixture
def parado() -> Relogio:
    return Relogio(passo=timedelta(0))


@pytest.mark.parametrize("estado", ["rodando", "pausando", "cancelando"])
@pytest.mark.parametrize(("antes_do_fim_us", "vale"), [(1, True), (0, False)])
def test_issue_288_reinicio_so_recupera_com_a_posse_vencida(
    arm: ArmazenamentoSqlite,
    parado: Relogio,
    estado: str,
    antes_do_fim_us: int,
    vale: bool,
) -> None:
    amb = ambiente(arm, parado)
    amb.criar_run(RUN)
    amb.ciclo.iniciar(WS, RUN)
    if estado == "pausando":
        amb.ciclo.pedir_pausa(WS, RUN)
    elif estado == "cancelando":
        amb.ciclo.pedir_cancelamento(WS, RUN)
    geracao = amb.posse().assumir(RUN, PRAZO_S)
    assert geracao == 1
    parado.avancar(seconds=PRAZO_S, microseconds=-antes_do_fim_us)
    antes = foto(arm)

    relatorio = ciclo_com_posse(amb).recuperar_apos_reinicio()

    if vale:
        assert relatorio.mantidas == ((WS, RUN),) and relatorio.recuperadas == ()
        assert foto(arm) == antes
        return
    finais = {"rodando": "na_fila", "pausando": "pausada", "cancelando": "cancelada"}
    assert amb.estado(RUN) == finais[estado] and relatorio.mantidas == ()
    assert not amb.posse().renovar(RUN, geracao, PRAZO_S)  # o dono antigo não grava
    assert amb.posse().assumir(RUN, PRAZO_S) == 3  # e a da recuperação foi solta


@pytest.mark.parametrize("defeito", ["outro_workspace", "outra_conexao"])
def test_issue_288_reinicio_recusa_posse_que_nao_e_a_da_execucao(
    amb: Ambiente, tmp_path: Path, defeito: str
) -> None:
    amb.ciclo.iniciar(WS, RUN)
    outra = abrir(tmp_path / "outros")
    fabrica = {
        "outro_workspace": lambda _: PosseSqlite(amb.arm, workspace_id="ws-outro"),
        "outra_conexao": lambda ws: PosseSqlite(outra, workspace_id=ws),
    }[defeito]
    antes = foto(amb.arm)
    try:
        ciclo = Ciclo(amb.arm.execucao, eventos=amb.eventos, posse_de=fabrica)
        with pytest.raises(ExecucaoInvalida):
            ciclo.recuperar_apos_reinicio()
    finally:
        outra.fechar()
    assert foto(amb.arm) == antes
