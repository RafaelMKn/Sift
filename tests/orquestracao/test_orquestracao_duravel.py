"""Orquestrador durável (#215): o laço da parte 1 sobre a fila, o grafo, os eventos e o orçamento.

Prova os critérios 2 a 5 da issue no orquestrador: justiça entre duas execuções, cancelamento e
pausa, meta atingida e falta de pistas como parada (não falha), erro com o estado anterior preservado
e o `orquestracao_parada` gravado na mesma transação da última transição. Só dados sintéticos.
"""

import threading
from collections.abc import Iterator
from dataclasses import replace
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
    compartilhamento,
)
from orquestracao_sinteticas import (
    MANIFESTO_SITE,
    SITE,
    AdaptadorFalso,
    gerador,
    leitor_site,
    objetivo_inalcancavel,
)

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.erros import LeaseInvalido
from raio_x.orquestracao import (
    EVENTO_DE_PARADA,
    Calibracao,
    CalibracaoDuravel,
    CodigoDeParada,
    Dimensoes,
    MotivoDeParada,
    OrquestracaoInvalida,
    ReservaInvalida,
)
from raio_x.orquestracao.duravel import codigo_da_parada
from raio_x.pistas import Action, Node, Result

CADEIA = Node("perfil_plataforma", "cadeia/n0")
RUN = "run-1"


@pytest.fixture
def arm(tmp_path: Path) -> Iterator[ArmazenamentoSqlite]:
    armazenamento = abrir(tmp_path / "dados")
    yield armazenamento
    armazenamento.fechar()


@pytest.fixture
def amb(arm: ArmazenamentoSqlite) -> Ambiente:
    amb = ambiente(arm)
    amb.criar_run(RUN)
    return amb


def orcamento(amb: Ambiente) -> dict[str, Any]:
    return amb.armazenamento_do_orcamento().estado()


def nomes(amb: Ambiente, run_id: str = RUN) -> list[str]:
    return [e["evento"] for e in amb.eventos_da_run(run_id)]


class AdaptadorQueFaz(AdaptadorFalso):
    """Roda `efeito` na chamada de número `em` (1, 2, ...) e devolve o roteiro do adaptador dado."""

    def __init__(self, base: AdaptadorFalso, em: int, efeito: Any) -> None:
        super().__init__(base.manifesto, base._roteiro)
        self._em = em
        self._efeito = efeito

    def executar(self, acao: Action) -> Result:
        resultado = super().executar(acao)
        if len(self.chamadas) == self._em:
            self._efeito()
        return resultado


class AdaptadorQueTrabalha(AdaptadorFalso):
    """Leva 20 ms por Action, como um adaptador de verdade: a trava do banco fica livre nesse tempo.

    A trava do SQLite não tem fila: um processo que ainda não pediu a vez pode esperar por ela. O
    rodízio vale a partir do primeiro pedido registrado, então o teste mede os intervalos entre duas
    admissões da mesma execução (o primeiro pedido é provado no teste do armazenamento).
    """

    def __init__(self, base: AdaptadorFalso) -> None:
        super().__init__(base.manifesto, base._roteiro)

    def executar(self, acao: Action) -> Result:
        threading.Event().wait(0.02)
        return super().executar(acao)


def falhar_sempre() -> None:
    raise RuntimeError("falha sintética do adaptador")


# ---------------------------------------------------------------- critério 5: paradas normais
def test_meta_atingida_conclui_a_execucao_e_registra_a_parada(amb: Ambiente) -> None:
    orq = amb.orquestrador(RUN, [leitor_site()])
    retrato = orq.executar([SITE])
    assert retrato.motivo is MotivoDeParada.META_ATINGIDA
    assert orq.codigo is CodigoDeParada.META_ATINGIDA
    assert amb.estado(RUN) == "concluida"
    assert amb.paradas(RUN) == [
        {"codigo": "meta_atingida", "estado_final": "concluida", "passos": 1}
    ]
    assert [(i["estado"], i["tentativas"]) for i in amb.itens(RUN)] == [
        ("concluido", 1)
    ]
    assert nomes(amb)[-3:] == ["item_concluido", "execucao_concluida", EVENTO_DE_PARADA]
    estado = orcamento(amb)
    assert estado["confirmado"]["acoes"] == 1 and estado["reservas"] == 0
    assert [
        g["work_item_id"] for g in amb.armazenamento_do_orcamento().listar_gastos()
    ] == [amb.itens(RUN)[0]["work_item_id"]]


def test_sem_pistas_para_com_codigo_sem_pistas_e_nao_falha(amb: Ambiente) -> None:
    orq = amb.orquestrador(RUN, [leitor_site(())], objetivo=objetivo_inalcancavel())
    retrato = orq.executar([SITE])
    assert retrato.motivo is MotivoDeParada.PISTAS_ESGOTADAS
    assert orq.codigo is CodigoDeParada.SEM_PISTAS
    assert amb.estado(RUN) == "concluida"
    assert amb.paradas(RUN)[0]["codigo"] == "sem_pistas"
    assert "execucao_falhou" not in nomes(amb)


def test_orcamento_esgotado_para_com_codigo_orcamento(amb: Ambiente) -> None:
    livro = amb.livro(RUN, Dimensoes(acoes=3, ms=10**6, bytes=10**6))
    orq = amb.orquestrador(
        RUN, [gerador()], orcamento=livro, objetivo=objetivo_inalcancavel()
    )
    retrato = orq.executar([CADEIA])
    assert retrato.motivo is MotivoDeParada.ORCAMENTO_ESGOTADO
    assert len(retrato.passos) == 3  # o limite exato: as três couberam, a quarta não
    assert amb.paradas(RUN)[0] == {
        "codigo": "orcamento",
        "estado_final": "concluida",
        "passos": 3,
    }
    assert orcamento(amb)["confirmado"]["acoes"] == 3


def test_limite_de_passos_para_com_o_codigo_dele(amb: Ambiente) -> None:
    orq = amb.orquestrador(
        RUN, [gerador()], objetivo=objetivo_inalcancavel(), limite_de_passos=2
    )
    orq.executar([CADEIA])
    assert orq.codigo is CodigoDeParada.LIMITE_DE_PASSOS
    assert [i["estado"] for i in amb.itens(RUN)] == ["concluido", "concluido"]


def test_cada_motivo_da_parte_1_tem_um_codigo_fixo() -> None:
    assert {codigo_da_parada(m) for m in MotivoDeParada} <= set(CodigoDeParada)
    assert (
        codigo_da_parada(MotivoDeParada.PISTAS_ESGOTADAS) is CodigoDeParada.SEM_PISTAS
    )
    assert codigo_da_parada(MotivoDeParada.CANCELADA) is CodigoDeParada.CANCELADA


# ---------------------------------------------------------------- critério 4: cancelamento
def test_cancelamento_durante_a_acao_nao_admite_acao_nova_e_libera_a_reserva(
    amb: Ambiente,
) -> None:
    cancelar = lambda: amb.ciclo.pedir_cancelamento(WS, RUN)  # noqa: E731
    adaptador = AdaptadorQueFaz(gerador(), 2, cancelar)
    orq = amb.orquestrador(RUN, [adaptador], objetivo=objetivo_inalcancavel())
    retrato = orq.executar([CADEIA])
    assert retrato.motivo is MotivoDeParada.CANCELADA
    assert (
        len(adaptador.chamadas) == 2
    )  # a ação em curso terminou; nenhuma nova começou
    assert amb.estado(RUN) == "cancelada"
    assert amb.paradas(RUN) == [
        {"codigo": "cancelada", "estado_final": "cancelada", "passos": 2}
    ]
    assert [i["estado"] for i in amb.itens(RUN)] == ["concluido", "concluido"]
    estado = orcamento(amb)
    assert estado["reservas"] == 0 and estado["reservado"]["acoes"] == 0
    assert estado["confirmado"]["acoes"] == 2  # a ação que rodou é cobrada, uma vez


def test_cancelamento_antes_de_comecar_nao_roda_nada(amb: Ambiente) -> None:
    amb.ciclo.iniciar(WS, RUN)
    amb.ciclo.pedir_cancelamento(WS, RUN)
    adaptador = gerador()
    orq = amb.orquestrador(RUN, [adaptador], objetivo=objetivo_inalcancavel())
    retrato = orq.executar([CADEIA])
    assert retrato.motivo is MotivoDeParada.CANCELADA
    assert adaptador.chamadas == [] and amb.itens(RUN) == []
    assert amb.estado(RUN) == "cancelada"
    assert amb.paradas(RUN)[0]["codigo"] == "cancelada"
    assert orcamento(amb)["admissoes"] == 0


def test_cancelamento_enquanto_espera_a_vez_para_sem_reservar(amb: Ambiente) -> None:
    n = compartilhamento().max_passos_sem_admissao
    outro = amb.livro("run-outra")
    with pytest.raises(Exception, match="Orçamento|orçamento"):
        outro.reservar(Dimensoes(acoes=11))  # a demanda da outra fica viva
    esperas: list[int] = []

    def esperar() -> None:
        esperas.append(1)
        amb.ciclo.pedir_cancelamento(WS, RUN)

    adaptador = gerador()
    orq = amb.orquestrador(
        RUN, [adaptador], objetivo=objetivo_inalcancavel(), esperar=esperar
    )
    retrato = orq.executar([CADEIA])
    assert retrato.motivo is MotivoDeParada.CANCELADA
    assert len(adaptador.chamadas) == n and esperas == [1]
    assert amb.paradas(RUN)[0] == {
        "codigo": "cancelada",
        "estado_final": "cancelada",
        "passos": n,
    }
    estado = orcamento(amb)
    assert estado["admissoes"] == n and estado["reservas"] == 0
    # ao parar, a execução sai do rodízio: a outra não espera por ela.
    assert amb.arm.tx.execute(
        "SELECT dono FROM orcamento_vez ORDER BY dono"
    ).fetchall() == [("run-outra",)]


def test_cancelamento_entre_a_reserva_e_o_item_devolve_a_reserva(amb: Ambiente) -> None:
    orq = amb.orquestrador(RUN, [gerador()], objetivo=objetivo_inalcancavel())
    original = orq._fora_de_rodando
    leituras: list[bool] = []

    def cancelar_ao_tomar() -> bool:
        # o laço lê o sinal pelo `cancelada` da parte 1; aqui só chega a leitura de `_tomar`.
        if not leituras:
            assert amb.arm.tx.in_transaction
            amb.ciclo.pedir_cancelamento(WS, RUN)
        leituras.append(True)
        return original()

    orq._fora_de_rodando = cancelar_ao_tomar  # type: ignore[method-assign]
    retrato = orq.executar([CADEIA])
    assert retrato.motivo is MotivoDeParada.CANCELADA
    assert retrato.passos == ()
    assert amb.itens(RUN) == []
    assert [a.recurso for a in retrato.nao_executadas] == [CADEIA]
    estado = orcamento(amb)
    assert estado["reservas"] == 0 and estado["confirmado"]["acoes"] == 0


def test_pausa_durante_a_acao_fecha_em_pausada(amb: Ambiente) -> None:
    pausar = lambda: amb.ciclo.pedir_pausa(WS, RUN)  # noqa: E731
    orq = amb.orquestrador(
        RUN, [AdaptadorQueFaz(gerador(), 1, pausar)], objetivo=objetivo_inalcancavel()
    )
    retrato = orq.executar([CADEIA])
    assert retrato.motivo is MotivoDeParada.CANCELADA
    assert orq.codigo is CodigoDeParada.PAUSADA
    assert amb.estado(RUN) == "pausada"
    assert amb.paradas(RUN)[0]["estado_final"] == "pausada"


def test_execucao_terminada_nao_roda_e_nao_grava(amb: Ambiente) -> None:
    amb.orquestrador(RUN, [leitor_site()]).executar([SITE])
    antes = nomes(amb)
    orq = amb.orquestrador(RUN, [leitor_site()])
    with pytest.raises(OrquestracaoInvalida):
        orq.executar([SITE])  # duas chamadas seguidas: a segunda não refaz nada
    assert nomes(amb) == antes and orq.codigo is None


def test_execucao_inexistente_e_recusada(amb: Ambiente) -> None:
    orq = amb.orquestrador(
        "run-nao-existe", [leitor_site()], orcamento=amb.livro("run-nao-existe")
    )
    with pytest.raises(OrquestracaoInvalida):
        orq.executar([SITE])


# ---------------------------------------------------------------- erro, com o estado preservado
def test_erro_do_adaptador_devolve_o_item_libera_a_reserva_e_falha_a_execucao(
    amb: Ambiente,
) -> None:
    adaptador = AdaptadorQueFaz(gerador(), 1, falhar_sempre)
    orq = amb.orquestrador(RUN, [adaptador], objetivo=objetivo_inalcancavel())
    with pytest.raises(RuntimeError):
        orq.executar([CADEIA])
    assert orq.codigo is CodigoDeParada.ERRO
    assert amb.estado(RUN) == "falhou"
    assert amb.paradas(RUN) == [
        {"codigo": "erro", "estado_final": "falhou", "passos": 0}
    ]
    assert [(i["estado"], i["tentativas"]) for i in amb.itens(RUN)] == [("pendente", 1)]
    estado = orcamento(amb)
    assert estado["reservas"] == 0 and estado["confirmado"]["acoes"] == 0
    execucao = amb.arm.execucao.obter_execucao(WS, RUN)
    assert execucao is not None and "erro_interno" in str(execucao)


class GrafoQueFalha:
    """`ServicoGrafo` que falha na gravação de número `em` (a do fim do passo é a 2ª)."""

    def __init__(self, grafo: Any, em: int) -> None:
        self._grafo = grafo
        self._em = em
        self.gravacoes = 0

    def gravar(self, *args: Any, **kwargs: Any) -> Any:
        self.gravacoes += 1
        if self.gravacoes == self._em:
            raise RuntimeError("falha sintética no meio da conclusão")
        return self._grafo.gravar(*args, **kwargs)


def test_falha_no_meio_da_conclusao_nao_cobra_nem_conclui(amb: Ambiente) -> None:
    amb.grafo = GrafoQueFalha(amb.grafo, 2)  # type: ignore[assignment]
    orq = amb.orquestrador(RUN, [gerador()], objetivo=objetivo_inalcancavel())
    with pytest.raises(RuntimeError):
        orq.executar([CADEIA])
    # o gasto, o grafo, a conclusão do item e o RunEvent voltaram juntos.
    assert amb.armazenamento_do_orcamento().listar_gastos() == []
    assert "item_concluido" not in nomes(amb)
    assert [i["estado"] for i in amb.itens(RUN)] == ["pendente"]
    estado = orcamento(amb)
    assert estado["confirmado"]["acoes"] == 0 and estado["reservas"] == 0
    assert amb.paradas(RUN)[0]["codigo"] == "erro"


class EventosQueFalhamNaParada:
    def __init__(self, eventos: Any) -> None:
        self._eventos = eventos

    def transacao(self) -> Any:
        return self._eventos.transacao()

    def registrar(
        self, ws: str, run: str, evento: str, *args: Any, **kwargs: Any
    ) -> Any:
        if evento == EVENTO_DE_PARADA:
            raise RuntimeError("falha sintética ao registrar a parada")
        return self._eventos.registrar(ws, run, evento, *args, **kwargs)

    def registrar_termino_item(self, *args: Any) -> Any:
        return self._eventos.registrar_termino_item(*args)


def test_a_parada_e_a_ultima_transicao_confirmam_juntas(amb: Ambiente) -> None:
    amb.eventos = EventosQueFalhamNaParada(amb.eventos)  # type: ignore[assignment]
    orq = amb.orquestrador(RUN, [leitor_site()])
    with pytest.raises(RuntimeError):
        orq.executar([SITE])
    # sem o evento, a transição para `concluida` também não ficou.
    assert amb.estado(RUN) == "rodando"
    assert EVENTO_DE_PARADA not in nomes(amb)
    assert "execucao_concluida" not in nomes(amb)


class FilaTrocada:
    """Fila que entrega o que o teste mandar no `tomar`; o resto vai para a fila de verdade."""

    def __init__(self, fila: Any, tomar: Any) -> None:
        self._fila = fila
        self._tomar = tomar

    def tomar(self, *args: Any, **kwargs: Any) -> Any:
        return self._tomar(self._fila, *args, **kwargs)

    def __getattr__(self, nome: str) -> Any:
        return getattr(self._fila, nome)


@pytest.mark.parametrize(
    "tomar",
    [
        lambda fila, *a, **k: None,
        lambda fila, *a, **k: replace(fila.tomar(*a, **k), tentativas=9),
    ],
    ids=["nenhum_item", "outra_tentativa"],
)
def test_item_fora_do_esperado_para_com_erro_sem_rodar_nada(
    amb: Ambiente, tomar: Any
) -> None:
    amb.fila = FilaTrocada(amb.fila, tomar)  # type: ignore[assignment]
    adaptador = gerador()
    orq = amb.orquestrador(RUN, [adaptador], objetivo=objetivo_inalcancavel())
    with pytest.raises((OrquestracaoInvalida, ReservaInvalida)):
        orq.executar([CADEIA])
    assert adaptador.chamadas == []
    assert amb.estado(RUN) == "falhou" and orq.codigo is CodigoDeParada.ERRO
    assert orcamento(amb)["reservas"] == 0


def test_item_antigo_da_execucao_na_fila_e_devolvido_e_nada_roda(amb: Ambiente) -> None:
    amb.arm.execucao.inserir_work_item(
        WS,
        "item-antigo",
        RUN,
        "coletar",
        "recurso-antigo",
        "home",
        3,
        "2026-12-01T11:00:00+00:00",
    )
    adaptador = gerador()
    orq = amb.orquestrador(RUN, [adaptador], objetivo=objetivo_inalcancavel())
    with pytest.raises(OrquestracaoInvalida, match="outro item"):
        orq.executar([CADEIA])
    assert adaptador.chamadas == []
    antigo = amb.arm.execucao.obter_work_item(WS, "item-antigo")
    assert antigo is not None and antigo["estado"] == "pendente"
    assert antigo["tentativas"] == 1 and antigo["dono"] is None
    assert amb.estado(RUN) == "falhou" and orcamento(amb)["reservas"] == 0


def test_item_ja_trabalhado_nao_roda(amb: Ambiente) -> None:
    class GravacaoAntiga:
        def __init__(self, grafo: Any) -> None:
            self._grafo = grafo

        def gravar(self, *args: Any, **kwargs: Any) -> Any:
            gravacao = self._grafo.gravar(*args, **kwargs)
            return replace(
                gravacao,
                itens=tuple(replace(i, estado="concluido") for i in gravacao.itens),
            )

    amb.grafo = GravacaoAntiga(amb.grafo)  # type: ignore[assignment]
    adaptador = gerador()
    orq = amb.orquestrador(RUN, [adaptador], objetivo=objetivo_inalcancavel())
    with pytest.raises(OrquestracaoInvalida, match="já foi trabalhado"):
        orq.executar([CADEIA])
    assert adaptador.chamadas == [] and orcamento(amb)["reservas"] == 0


def test_lease_perdido_durante_a_acao_nao_cobra_e_falha(amb: Ambiente) -> None:
    avancar = lambda: amb.relogio.avancar(seconds=calibracao().duracao_do_lease_s)  # noqa: E731
    orq = amb.orquestrador(
        RUN, [AdaptadorQueFaz(gerador(), 1, avancar)], objetivo=objetivo_inalcancavel()
    )
    with pytest.raises(LeaseInvalido):
        orq.executar([CADEIA])
    estado = orcamento(amb)
    assert estado["confirmado"]["acoes"] == 0 and estado["reservas"] == 0
    assert amb.paradas(RUN)[0]["codigo"] == "erro"


# ---------------------------------------------------------------- critério 3: justiça
def test_duas_execucoes_se_revezam_sem_passar_de_n_admissoes(tmp_path: Path) -> None:
    pasta = tmp_path / "dados"
    relogio = Relogio()
    preparo = abrir(pasta)
    try:
        base = ambiente(preparo, relogio, "prep")
        for run in ("run-a", "run-b"):
            base.criar_run(run)
    finally:
        preparo.fechar()
    passos = 12
    n = Calibracao.ler().duravel.compartilhamento.max_passos_sem_admissao
    barreira = threading.Barrier(2)
    codigos: dict[str, CodigoDeParada | None] = {}

    def rodar(run: str) -> None:
        arm = abrir(pasta)
        try:
            amb = ambiente(arm, relogio, run)
            orq = amb.orquestrador(
                run,
                [AdaptadorQueTrabalha(gerador())],
                objetivo=objetivo_inalcancavel(),
                orcamento=amb.livro(run, Dimensoes(acoes=100, ms=10**6, bytes=10**6)),
                limite_de_passos=passos,
                esperar=lambda: threading.Event().wait(0.001),
            )
            barreira.wait(timeout=30)
            orq.executar([CADEIA])
            codigos[run] = orq.codigo
        finally:
            arm.fechar()

    threads = [threading.Thread(target=rodar, args=(r,)) for r in ("run-a", "run-b")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert codigos == {
        "run-a": CodigoDeParada.LIMITE_DE_PASSOS,
        "run-b": CodigoDeParada.LIMITE_DE_PASSOS,
    }
    arm = abrir(pasta)
    try:
        donos = [
            g["dono"]
            for g in ambiente(arm, relogio, "ler")
            .armazenamento_do_orcamento()
            .listar_gastos()
        ]
    finally:
        arm.fechar()
    assert sorted(donos) == ["run-a"] * passos + ["run-b"] * passos
    # as duas disputaram de fato: uma admitiu depois da primeira admissão da outra.
    primeira = {run: donos.index(run) for run in ("run-a", "run-b")}
    ultima = {
        run: len(donos) - 1 - donos[::-1].index(run) for run in ("run-a", "run-b")
    }
    assert min(ultima.values()) > max(primeira.values()), donos
    # entre duas admissões de uma execução, a outra teve no máximo N.
    for run in ("run-a", "run-b"):
        posicoes = [i for i, dono in enumerate(donos) if dono == run]
        for antes, depois in zip(posicoes, posicoes[1:], strict=False):
            assert depois - antes - 1 <= n, (run, donos)


# ---------------------------------------------------------------- entradas
def test_o_orcamento_precisa_ser_o_compartilhado_da_propria_execucao(
    amb: Ambiente,
) -> None:
    from raio_x.orquestracao import BudgetLedger

    with pytest.raises(OrquestracaoInvalida):
        amb.orquestrador(
            RUN, [leitor_site()], orcamento=BudgetLedger(Dimensoes(acoes=1))
        )
    with pytest.raises(OrquestracaoInvalida):
        amb.orquestrador(RUN, [leitor_site()], orcamento=amb.livro("run-outra"))


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("workspace_id", ""),
        ("consumidor", "x" * 201),
        ("calibracao", {"duracao_do_lease_s": 300}),
        ("esperar", "não é função"),
    ],
)
def test_parametros_invalidos_sao_recusados(
    amb: Ambiente, campo: str, valor: object
) -> None:
    from raio_x.orquestracao import OrquestradorDuravel

    argumentos: dict[str, Any] = {
        "workspace_id": WS,
        "investigation_run_id": RUN,
        "consumidor": "proc-1",
        "fila": amb.fila,
        "grafo": amb.grafo,
        "eventos": amb.eventos,
        "ciclo": amb.ciclo,
        "execucoes": amb.arm.execucao,
        "calibracao": calibracao(),
        "posse": amb.posse(),
        "esperar": lambda: None,
        "alvo": "alvo",
        "adaptadores": [AdaptadorFalso(MANIFESTO_SITE)],
        "avaliador_de_politica": object(),
        "limite_de_acoes": 1,
        "objetivo": objetivo_inalcancavel(),
        "heuristica": object(),
        "capacidades": object(),
        "orcamento": amb.livro(RUN),
        "limite_de_passos": 1,
    }
    argumentos[campo] = valor
    with pytest.raises(OrquestracaoInvalida):
        OrquestradorDuravel(**argumentos)


def test_a_calibracao_duravel_vem_do_arquivo() -> None:
    lida = Calibracao.ler().duravel
    assert isinstance(lida, CalibracaoDuravel)
    assert lida.duracao_do_lease_s == 300
    assert lida.compartilhamento.max_passos_sem_admissao == 4


def _calibracao_com(alterar: Any) -> dict[str, Any]:
    import json

    from raio_x.orquestracao import CAMINHO_PADRAO

    dados = json.loads(CAMINHO_PADRAO.read_text(encoding="utf-8"))
    alterar(dados["execucao_duravel"])
    return dados  # type: ignore[no-any-return]


@pytest.mark.parametrize(
    "alterar",
    [
        lambda d: d.pop("compartilhamento"),
        lambda d: d.update(extra=1),
        lambda d: d.update(duracao_do_lease_s=0),
        lambda d: d.update(duracao_do_lease_s=3601),
        lambda d: d.update(duracao_do_lease_s=True),
        lambda d: d.update(duracao_do_lease_s=float("inf")),
        lambda d: d["compartilhamento"].update(max_passos_sem_admissao=0),
        lambda d: d["compartilhamento"].update(max_passos_sem_admissao=1.5),
        lambda d: d["compartilhamento"].update(validade_da_vez_s=-1),
        lambda d: d["compartilhamento"].update(validade_da_reserva_s="60"),
        lambda d: d["compartilhamento"].pop("validade_da_vez_s"),
        lambda d: d.update(compartilhamento=[]),
    ],
)
def test_calibracao_duravel_invalida_e_recusada(alterar: Any) -> None:
    from raio_x.orquestracao import ConfiguracaoInvalida

    with pytest.raises(ConfiguracaoInvalida):
        Calibracao.carregar(_calibracao_com(alterar))


def test_calibracao_sem_a_secao_duravel_e_recusada() -> None:
    from raio_x.orquestracao import ConfiguracaoInvalida

    dados = _calibracao_com(lambda d: None)
    dados.pop("execucao_duravel")
    with pytest.raises(ConfiguracaoInvalida, match="execucao_duravel"):
        Calibracao.carregar(dados)


def test_calibracao_no_limite_exato_e_aceita() -> None:
    def no_limite(d: dict[str, Any]) -> None:
        d["duracao_do_lease_s"] = 3600
        d["compartilhamento"].update(
            max_passos_sem_admissao=1,
            validade_da_vez_s=3600,
            validade_da_reserva_s=0.001,
        )

    lida = Calibracao.carregar(_calibracao_com(no_limite)).duravel
    assert lida.duracao_do_lease_s == 3600
    assert lida.compartilhamento.max_passos_sem_admissao == 1
