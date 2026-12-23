"""Parada longa no vínculo e retomada sem item gravado (#309).

Só dados sintéticos: nós `example.com`, DNS falso, relógio injetado e duas conexões. Sem rede.
"""

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import duravel_sintetico
import pytest
from duravel_sintetico import WS, Ambiente, Relogio, abrir, ambiente
from orquestracao_sinteticas import (
    OUTRO_SITE,
    SITE,
    AdaptadorFalso,
    consulta_rfb,
    leitor_site,
    objetivo_inalcancavel,
)
from planejador_sinteticas import PlanejadorFalso, escolher

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_posse import PosseSqlite
from raio_x.erros import BancoOcupado
from raio_x.orquestracao import (
    CodigoDeParada,
    ExecucaoComOrquestrador,
    PosseDoOrquestradorPerdida,
    ReservaInvalida,
    RetomadaDivergente,
)
from raio_x.pistas import Action, Direitos, PolicyGate, Result

RUN = "run-1"
PUBLICO = "93.184.216.34"
PRAZO_S = 420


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


def politica(dns: Dns, **extras: Any) -> PolicyGate:
    return PolicyGate(
        resolvedor=dns, guardrail_url=lambda _: {"decisao": "APROVADA"}, **extras
    )


def cadeia() -> list[AdaptadorFalso]:
    """O site declara o CNPJ: três itens (os dois sites e o CNPJ)."""
    return [leitor_site(), consulta_rfb()]


def orquestrador(amb: Ambiente, adaptadores: list[AdaptadorFalso], **extras: Any):
    extras.setdefault("objetivo", objetivo_inalcancavel())
    return amb.orquestrador(RUN, adaptadores, **extras)


def itens(amb: Ambiente) -> list[tuple[str, int]]:
    return [(i["estado"], i["tentativas"]) for i in amb.itens(RUN)]


def cobrados(amb: Ambiente) -> list[str]:
    livro = amb.armazenamento_do_orcamento()
    return sorted(g["work_item_id"] for g in livro.listar_gastos())


def conferir_concluida_sem_repeticao(amb: Ambiente, quantos: int = 3) -> None:
    assert amb.estado(RUN) == "concluida"
    assert itens(amb) == [("concluido", 1)] * quantos
    assert cobrados(amb) == sorted(i["work_item_id"] for i in amb.itens(RUN))
    assert amb.livro(RUN).reservado.acoes == 0


def uma_vez(objeto: Any, nome: str, antes: Callable[[], None]) -> None:
    """Roda `antes` na primeira chamada do método e segue com o original."""
    original = getattr(objeto, nome)

    def chamar(*args: Any, **kwargs: Any) -> Any:
        setattr(objeto, nome, original)
        antes()
        return original(*args, **kwargs)

    setattr(objeto, nome, chamar)


def contar(objeto: Any, nome: str) -> list[int]:
    original = getattr(objeto, nome)
    chamadas: list[int] = []

    def chamar(*args: Any, **kwargs: Any) -> Any:
        chamadas.append(1)
        return original(*args, **kwargs)

    setattr(objeto, nome, chamar)
    return chamadas


class PosseVigiada(PosseSqlite):
    """Roda `ao_renovar` uma vez, na primeira renovação fora de transação depois de armada."""

    ao_renovar: Callable[[], None] | None = None

    def renovar(
        self, investigation_run_id: str, geracao: int, validade_s: float
    ) -> bool:
        if self.ao_renovar is not None and not self._c.tx.in_transaction:
            gancho, self.ao_renovar = self.ao_renovar, None
            gancho()
        return super().renovar(investigation_run_id, geracao, validade_s)


# ---------------------------------------------------------------- critério 1: parada longa
@pytest.mark.parametrize("segundos", [61, 421])
@pytest.mark.parametrize("ponto", ["antes_de_tomar", "antes_de_vincular"])
def test_issue_309_parada_longa_desfaz_o_passo_e_termina_sem_repetir(
    amb: Ambiente, relogio: Relogio, segundos: int, ponto: str
) -> None:
    livro = amb.livro(RUN)
    objeto, nome = (
        (amb.fila, "tomar") if ponto == "antes_de_tomar" else (livro, "vincular")
    )
    uma_vez(objeto, nome, lambda: relogio.avancar(seconds=segundos))
    reservas = contar(livro, "reservar")
    adaptadores = cadeia()
    orq = orquestrador(amb, adaptadores, orcamento=livro)

    orq.executar([SITE, OUTRO_SITE])

    conferir_concluida_sem_repeticao(amb)
    assert sum(len(a.chamadas) for a in adaptadores) == 3
    assert len(reservas) == 4  # a vencida e uma por item
    assert len(amb.paradas(RUN)) == 1 and orq.codigo is CodigoDeParada.SEM_PISTAS


@pytest.mark.parametrize("segundos", [61, 421])
@pytest.mark.parametrize("ponto", ["antes_de_tomar", "antes_de_vincular"])
def test_issue_309_termina_por_quem_ficou_com_a_posse(
    amb: Ambiente, relogio: Relogio, tmp_path: Path, segundos: int, ponto: str
) -> None:
    """O sucessor tenta durante a parada (trava do banco) e logo depois do passo desfeito."""
    outra = abrir(tmp_path / "dados")
    outra.tx.execute("PRAGMA busy_timeout = 50")
    segundo = ambiente(outra, relogio, "p2")
    do_sucessor = cadeia()
    do_primeiro = cadeia()
    recusas: list[type[BaseException]] = []
    posse = PosseVigiada(amb.arm, workspace_id=WS, relogio=relogio)

    def sucessor() -> None:
        try:
            orquestrador(segundo, do_sucessor, consumidor="p2").executar(
                [SITE, OUTRO_SITE]
            )
        except (BancoOcupado, ExecucaoComOrquestrador) as erro:
            recusas.append(type(erro))

    def parar() -> None:
        relogio.avancar(seconds=segundos)
        sucessor()
        posse.ao_renovar = sucessor

    livro = amb.livro(RUN)
    objeto, nome = (
        (amb.fila, "tomar") if ponto == "antes_de_tomar" else (livro, "vincular")
    )
    uma_vez(objeto, nome, parar)
    orq = orquestrador(amb, do_primeiro, consumidor="p1", orcamento=livro, posse=posse)
    try:
        if segundos > PRAZO_S:
            with pytest.raises(PosseDoOrquestradorPerdida):
                orq.executar([SITE, OUTRO_SITE])
            assert recusas == [BancoOcupado]
            quem, outro = do_sucessor, do_primeiro
        else:
            orq.executar([SITE, OUTRO_SITE])
            assert recusas == [BancoOcupado, ExecucaoComOrquestrador]
            quem, outro = do_primeiro, do_sucessor
    finally:
        outra.fechar()

    conferir_concluida_sem_repeticao(amb)
    assert sum(len(a.chamadas) for a in quem) == 3
    assert [a.chamadas for a in outro] == [[], []]
    assert len(amb.paradas(RUN)) == 1


def test_issue_309_sem_parada_o_caminho_e_o_mesmo(amb: Ambiente) -> None:
    livro = amb.livro(RUN)
    reservas, vinculos = contar(livro, "reservar"), contar(livro, "vincular")
    tomadas = contar(amb.fila, "tomar")
    orq = orquestrador(amb, cadeia(), orcamento=livro)

    retrato = orq.executar([SITE, OUTRO_SITE])

    conferir_concluida_sem_repeticao(amb)
    assert (len(reservas), len(vinculos), len(tomadas)) == (3, 3, 3)
    assert len(retrato.passos) == 3 and orq.codigo is CodigoDeParada.SEM_PISTAS


def test_issue_309_lease_menor_que_a_reserva_tambem_tenta_de_novo(
    amb: Ambiente, relogio: Relogio, monkeypatch: pytest.MonkeyPatch
) -> None:
    padrao = duravel_sintetico.calibracao()
    monkeypatch.setattr(
        duravel_sintetico,
        "calibracao",
        lambda: replace(padrao, duracao_do_lease_s=10.0),
    )
    livro = amb.livro(RUN)
    vinculos = contar(livro, "vincular")
    uma_vez(livro, "vincular", lambda: relogio.avancar(seconds=11))

    orquestrador(amb, cadeia(), orcamento=livro).executar([SITE, OUTRO_SITE])

    conferir_concluida_sem_repeticao(amb)
    assert len(vinculos) == 4


def test_issue_309_recusa_dentro_do_prazo_continua_em_falhou(amb: Ambiente) -> None:
    """Par oposto: recusa que não é de prazo não é repetida."""
    livro = amb.livro(RUN)
    chamadas: list[int] = []

    def recusar(*_: Any, **__: Any) -> None:
        chamadas.append(1)
        raise ReservaInvalida("recusa sintética")

    livro.vincular = recusar  # type: ignore[method-assign]
    with pytest.raises(ReservaInvalida):
        orquestrador(amb, cadeia(), orcamento=livro).executar([SITE])
    assert amb.estado(RUN) == "falhou" and len(chamadas) == 1
    assert itens(amb) == [("pendente", 1)] and cobrados(amb) == []
    assert amb.livro(RUN).reservado.acoes == 0


def test_issue_309_item_ja_gravado_sobrevive_a_parada_longa(
    amb: Ambiente, relogio: Relogio
) -> None:
    uma_vez(amb.fila, "tomar", lambda: amb.ciclo.pedir_pausa(WS, RUN))
    orquestrador(amb, cadeia()).executar([SITE])
    assert itens(amb) == [("pendente", 0)]
    amb.ciclo.retomar(WS, RUN)
    uma_vez(amb.fila, "tomar", lambda: relogio.avancar(seconds=61))

    orquestrador(amb, cadeia()).executar([SITE])

    conferir_concluida_sem_repeticao(amb, 2)


# ---------------------------------------------------------------- critério 3: limite
def vencer_nas_chamadas(livro: Any, relogio: Relogio, vencidas: set[int]) -> list[int]:
    """Cada chamada de `vincular` cujo número está em `vencidas` vem depois de 61 s."""
    original = livro.vincular
    chamadas: list[int] = []

    def chamar(*args: Any, **kwargs: Any) -> Any:
        chamadas.append(1)
        if len(chamadas) in vencidas:
            relogio.avancar(seconds=61)
        return original(*args, **kwargs)

    livro.vincular = chamar
    return chamadas


def test_issue_309_no_limite_pausa_sem_gravar_e_a_retomada_conclui(
    amb: Ambiente, relogio: Relogio
) -> None:
    livro = amb.livro(RUN)
    vinculos = vencer_nas_chamadas(livro, relogio, {1, 2, 3})
    adaptadores = cadeia()
    orq = orquestrador(amb, adaptadores, orcamento=livro)

    orq.executar([SITE, OUTRO_SITE])

    assert len(vinculos) == 3 and orq.codigo is CodigoDeParada.RESERVA_EXPIRADA
    assert amb.estado(RUN) == "pausada"
    assert amb.paradas(RUN)[-1] == {
        "codigo": "reserva_expirada",
        "estado_final": "pausada",
        "passos": 0,
    }
    assert amb.itens(RUN) == [] and amb.grafo.ler(RUN).acoes == ()
    assert cobrados(amb) == [] and amb.livro(RUN).reservado.acoes == 0
    assert [a.chamadas for a in adaptadores] == [[], []]

    amb.ciclo.retomar(WS, RUN)
    orquestrador(amb, cadeia()).executar([SITE, OUTRO_SITE])
    conferir_concluida_sem_repeticao(amb)


@pytest.mark.parametrize(
    "vencidas",
    [{1, 2}, {1, 2, 4, 5}],
    ids=["um_abaixo_do_limite", "o_vinculo_aceito_zera_a_contagem"],
)
def test_issue_309_abaixo_do_limite_conclui(
    amb: Ambiente, relogio: Relogio, vencidas: set[int]
) -> None:
    livro = amb.livro(RUN)
    vinculos = vencer_nas_chamadas(livro, relogio, vencidas)

    orquestrador(amb, cadeia(), orcamento=livro).executar([SITE, OUTRO_SITE])

    conferir_concluida_sem_repeticao(amb)
    assert len(vinculos) == 3 + len(vencidas)


def test_issue_309_cancelamento_pedido_entre_as_tentativas_vence(
    amb: Ambiente, relogio: Relogio
) -> None:
    posse = PosseVigiada(amb.arm, workspace_id=WS, relogio=relogio)

    def parar() -> None:
        relogio.avancar(seconds=61)
        posse.ao_renovar = lambda: amb.ciclo.pedir_cancelamento(WS, RUN)

    livro = amb.livro(RUN)
    uma_vez(livro, "vincular", parar)
    orq = orquestrador(amb, cadeia(), orcamento=livro, posse=posse)
    orq.executar([SITE])

    assert orq.codigo is CodigoDeParada.CANCELADA and amb.estado(RUN) == "cancelada"
    assert amb.itens(RUN) == [] and cobrados(amb) == []


def test_issue_309_passo_desfeito_nao_duplica_a_consulta_ao_planejador(
    amb: Ambiente, relogio: Relogio
) -> None:
    livro = amb.livro(RUN)
    uma_vez(livro, "vincular", lambda: relogio.avancar(seconds=61))
    orq = orquestrador(
        amb, cadeia(), orcamento=livro, planejador=PlanejadorFalso(escolher(0))
    )

    retrato = orq.executar([SITE, OUTRO_SITE])

    assert [p.passo for p in retrato.planejamento] == [0, 1, 2]


# ---------------------------------------------------------------- critério 4: nada gravado
def pausar_antes_do_primeiro_item(amb: Ambiente, dns: Dns, como: str) -> None:
    if como == "na_fila":  # nenhum orquestrador chegou a conduzir
        amb.ciclo.pedir_pausa(WS, RUN)
    else:
        livro = amb.livro(RUN)
        uma_vez(livro, "reservar", lambda: amb.ciclo.pedir_pausa(WS, RUN))
        orquestrador(amb, cadeia(), politica=politica(dns), orcamento=livro).executar(
            [SITE]
        )
    assert amb.estado(RUN) == "pausada" and amb.itens(RUN) == []
    amb.ciclo.retomar(WS, RUN)


@pytest.mark.parametrize("como", ["na_fila", "durante_a_reserva"])
def test_issue_309_retomada_sem_item_e_nome_que_falha_pausa(
    amb: Ambiente, como: str
) -> None:
    dns = Dns()
    pausar_antes_do_primeiro_item(amb, dns, como)
    dns.falhas["example.com"] = 1
    adaptadores = cadeia()
    orq = orquestrador(amb, adaptadores, politica=politica(dns))

    orq.executar([SITE])

    assert orq.codigo is CodigoDeParada.NOME_NAO_RESOLVIDO
    assert amb.estado(RUN) == "pausada" and amb.itens(RUN) == []
    assert [a.chamadas for a in adaptadores] == [[], []]

    amb.ciclo.retomar(WS, RUN)
    orquestrador(amb, cadeia(), politica=politica(dns)).executar([SITE])
    conferir_concluida_sem_repeticao(amb, 2)


def test_issue_309_primeira_rodada_com_nome_que_nao_resolve_segue_como_antes(
    amb: Ambiente,
) -> None:
    """Par oposto: sem retomada não há pausa."""
    dns = Dns()
    dns.falhas["example.com"] = 1
    orq = orquestrador(amb, cadeia(), politica=politica(dns))
    orq.executar([SITE])
    assert orq.codigo is CodigoDeParada.SEM_PISTAS
    assert amb.estado(RUN) == "concluida" and amb.itens(RUN) == []


# ---------------------------------------------------------------- critério 5: negativa vence
class PausaNoRecurso(AdaptadorFalso):
    """O adaptador dado, que pede a pausa quando roda o recurso indicado."""

    def __init__(self, base: AdaptadorFalso, amb: Ambiente, recurso: Any) -> None:
        super().__init__(base.manifesto, base._roteiro)
        self._amb, self._recurso = amb, recurso

    def executar(self, acao: Action) -> Result:
        resultado = super().executar(acao)
        if acao.recurso == self._recurso:
            self._amb.ciclo.pedir_pausa(WS, RUN)
        return resultado


def pausar_no_site_achado(amb: Ambiente, dns: Dns) -> None:
    """Três itens gravados: o site, o CNPJ dele e o site que a consulta do CNPJ achou."""
    adaptadores = [
        PausaNoRecurso(leitor_site(), amb, OUTRO_SITE),
        consulta_rfb([OUTRO_SITE]),
    ]
    orquestrador(amb, adaptadores, politica=politica(dns)).executar([SITE])
    assert amb.estado(RUN) == "pausada" and len(amb.itens(RUN)) == 3
    amb.ciclo.retomar(WS, RUN)


def retomar_cadeia(amb: Ambiente, gate: PolicyGate):
    orq = orquestrador(amb, [leitor_site(), consulta_rfb([OUTRO_SITE])], politica=gate)
    orq.executar([SITE])
    return orq


@pytest.mark.parametrize("negativa", ["endereco_interno", "guardrail"])
def test_issue_309_negativa_depois_do_nome_que_falha_termina_em_falhou(
    amb: Ambiente, negativa: str
) -> None:
    """O recurso negado vem depois do que falha: a reconstrução nem chega a emiti-lo."""
    dns = Dns()
    pausar_no_site_achado(amb, dns)
    antes = cobrados(amb)
    dns.falhas["example.com"] = 1
    if negativa == "endereco_interno":
        dns.respostas["example.com.br"] = "10.0.0.1"
        gate = politica(dns)
    else:
        gate = PolicyGate(
            resolvedor=dns,
            guardrail_url=lambda url: {
                "decisao": "BLOQUEADA" if "example.com.br" in url else "APROVADA"
            },
        )

    with pytest.raises(RetomadaDivergente):
        retomar_cadeia(amb, gate)

    assert amb.estado(RUN) == "falhou" and cobrados(amb) == antes
    assert amb.paradas(RUN)[-1]["codigo"] == "erro"


def test_issue_309_so_a_falha_de_nome_no_mesmo_ponto_pausa(amb: Ambiente) -> None:
    """Par oposto do caso acima."""
    dns = Dns()
    pausar_no_site_achado(amb, dns)
    antes = (itens(amb), cobrados(amb))
    dns.falhas["example.com"] = 1

    assert retomar_cadeia(amb, politica(dns)).codigo is (
        CodigoDeParada.NOME_NAO_RESOLVIDO
    )
    assert amb.estado(RUN) == "pausada" and (itens(amb), cobrados(amb)) == antes


def test_issue_309_direito_perdido_junto_com_a_falha_de_nome_termina_em_falhou(
    amb: Ambiente,
) -> None:
    dns = Dns()
    pausar_no_site_achado(amb, dns)
    dns.falhas["example.com"] = 1
    gate = politica(dns, direitos={"Fonte alheia": Direitos("permitido", True, True)})
    with pytest.raises(RetomadaDivergente):
        retomar_cadeia(amb, gate)
    assert amb.estado(RUN) == "falhou"


# ---------------------------------------------------------------- critério 6: defeitos plantados
def test_issue_309_quem_perdeu_a_posse_antes_do_passo_nao_grava(
    amb: Ambiente, relogio: Relogio, tmp_path: Path
) -> None:
    outra = abrir(tmp_path / "dados")
    segundo = ambiente(outra, relogio, "p2")

    def sucessor_assume() -> None:
        relogio.avancar(seconds=PRAZO_S + 1)

        def morrer(*_: Any, **__: Any) -> Any:
            raise Queda

        segundo.fila.tomar = morrer  # type: ignore[method-assign]
        with pytest.raises(Queda):
            orquestrador(segundo, cadeia(), consumidor="p2").executar([SITE])

    # a reserva tem de durar mais que a parada: senão o passo é desfeito por prazo, não pela posse.
    regras = replace(duravel_sintetico.compartilhamento(), validade_da_reserva_s=3600.0)
    livro = amb.livro(RUN, regras=regras)
    reservar = livro.reservar

    def reservar_e_perder(*args: Any, **kwargs: Any) -> Any:
        reserva = reservar(*args, **kwargs)
        sucessor_assume()
        return reserva

    livro.reservar = reservar_e_perder  # type: ignore[method-assign]
    adaptadores = cadeia()
    try:
        with pytest.raises(PosseDoOrquestradorPerdida):
            orquestrador(amb, adaptadores, orcamento=livro).executar([SITE])
    finally:
        outra.fechar()

    assert amb.estado(RUN) == "rodando" and amb.itens(RUN) == []
    assert [a.chamadas for a in adaptadores] == [[], []]
    assert amb.paradas(RUN) == [] and cobrados(amb) == []


def test_issue_309_recurso_gravado_e_ja_descartado_por_nome_pausa(
    amb: Ambiente,
) -> None:
    """A semente não resolveu; depois a consulta do CNPJ a achou e ela virou item."""
    dns = Dns()
    dns.falhas["example.com.br"] = 1
    adaptadores = [
        PausaNoRecurso(leitor_site(), amb, OUTRO_SITE),
        consulta_rfb([OUTRO_SITE]),
    ]
    orquestrador(amb, adaptadores, politica=politica(dns)).executar([SITE, OUTRO_SITE])
    assert amb.estado(RUN) == "pausada" and len(amb.itens(RUN)) == 3
    assert "dns_nao_resolveu" in {d.codigo for d in amb.grafo.ler(RUN).descartes}
    amb.ciclo.retomar(WS, RUN)
    dns.falhas["example.com.br"] = 2  # como semente e como achado do CNPJ

    orq = orquestrador(
        amb, [leitor_site(), consulta_rfb([OUTRO_SITE])], politica=politica(dns)
    )
    orq.executar([SITE, OUTRO_SITE])

    assert orq.codigo is CodigoDeParada.NOME_NAO_RESOLVIDO
    assert amb.estado(RUN) == "pausada"


def test_issue_309_recurso_antes_negado_por_outro_motivo_e_agora_sem_nome_pausa(
    amb: Ambiente,
) -> None:
    dns = Dns()
    dns.respostas["example.com.br"] = "10.0.0.1"
    uma_vez(amb.fila, "concluir", lambda: amb.ciclo.pedir_pausa(WS, RUN))
    orquestrador(amb, cadeia(), politica=politica(dns)).executar([SITE, OUTRO_SITE])
    assert amb.estado(RUN) == "pausada" and len(amb.itens(RUN)) == 1
    assert "dns_resolve_para_interno" in {
        d.codigo for d in amb.grafo.ler(RUN).descartes
    }
    amb.ciclo.retomar(WS, RUN)
    dns.falhas["example.com.br"] = 1

    orq = orquestrador(amb, cadeia(), politica=politica(dns))
    orq.executar([SITE, OUTRO_SITE])

    assert orq.codigo is CodigoDeParada.NOME_NAO_RESOLVIDO
    assert amb.estado(RUN) == "pausada"
