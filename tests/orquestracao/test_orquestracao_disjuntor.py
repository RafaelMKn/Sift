"""Disjuntor por fonte e failover (#216, parte 3b da #39), sobre o adaptador SQLite.

Relógio injetado e parado (só anda por `avancar`), sem rede e sem `sleep`. Só dados sintéticos.
"""

import json
import multiprocessing
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from duravel_sintetico import (
    LIMITE,
    WS,
    Ambiente,
    Relogio,
    abrir,
    ambiente,
)
from orquestracao_sinteticas import (
    ALVO,
    CAPACIDADES,
    FONTE_AGREGADOR,
    FONTE_RFB,
    FONTE_SITES,
    OUTRO_SITE,
    SITE,
    AdaptadorFalso,
    PoliticaSintetica,
    heuristica,
    objetivo_inalcancavel,
)

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_disjuntor import DisjuntorSqlite
from raio_x.erros import ExecucaoInvalida
from raio_x.orquestracao import (
    EVENTO_DE_ABERTURA,
    EVENTO_DE_ADIAMENTO,
    EVENTO_DE_FECHAMENTO,
    EVENTO_DE_TROCA,
    BudgetLedger,
    Calibracao,
    CalibracaoDoDisjuntor,
    CodigoDeParada,
    CodigoDoDisjuntor,
    ConfiguracaoInvalida,
    Dimensoes,
    Disjuntor,
    EstadoDoDisjuntor,
    MotivoDeParada,
    MotivoDoAdiamento,
    OrquestracaoInvalida,
    Orquestrador,
)
from raio_x.pistas import (
    Action,
    Manifesto,
    Node,
    PolicyGate,
    Result,
    ResultadoInvalido,
)

REGRAS = CalibracaoDoDisjuntor(3, 100.0, 30.0)
PAGINA = Node("url_canonica", "https://example.com/pagina-sintetica-216")


def manifesto(
    nome: str,
    custo: int,
    politica: str = FONTE_SITES,
    accepts: str = "dominio",
) -> Manifesto:
    return Manifesto(nome, (accepts,), ("cnpj",), ("ler_site",), custo, 10, politica)


def adaptador(nome: str, custo: int, **extras: str) -> AdaptadorFalso:
    return AdaptadorFalso(manifesto(nome, custo, **extras))


class Instavel(AdaptadorFalso):
    def executar(self, acao: Action) -> Result:
        self.chamadas.append(acao)
        raise RuntimeError("falha sintética da fonte")


def instavel(nome: str = "primaria", custo: int = 1, **extras: str) -> Instavel:
    return Instavel(manifesto(nome, custo, **extras))


@pytest.fixture
def arm(tmp_path: Path) -> Iterator[ArmazenamentoSqlite]:
    armazenamento = abrir(tmp_path / "dados")
    yield armazenamento
    armazenamento.fechar()


@pytest.fixture
def relogio() -> Relogio:
    return Relogio(passo=timedelta(0))


def disjuntor(
    arm: ArmazenamentoSqlite, relogio: Relogio, ws: str = WS, regras: Any = REGRAS
) -> Disjuntor:
    return Disjuntor(DisjuntorSqlite(arm, workspace_id=ws, relogio=relogio), regras)


def falhar(d: Disjuntor, fonte: str = FONTE_SITES, vezes: int = 1) -> list[Any]:
    codigos = []
    for _ in range(vezes):
        passagem = d.admitir(fonte)
        assert passagem is not None
        codigos.append(d.falha(passagem))
    return codigos


def linha(arm: ArmazenamentoSqlite) -> list[tuple[Any, ...]]:
    return arm.tx.execute(
        "SELECT workspace_id, fonte, falhas, aberto_ate_us, sonda_ate_us"
        " FROM disjuntor_fonte ORDER BY 1, 2"
    ).fetchall()


# ------------------------------------------------------------------ máquina de estados
def test_issue_216_limiar_menos_um_nao_abre_e_o_limiar_abre(arm, relogio) -> None:
    d = disjuntor(arm, relogio)
    assert falhar(d, vezes=2) == [None, None]
    assert d.estado(FONTE_SITES) is EstadoDoDisjuntor.FECHADO
    assert falhar(d) == [CodigoDoDisjuntor.LIMIAR_DE_FALHAS]
    assert d.estado(FONTE_SITES) is EstadoDoDisjuntor.ABERTO
    assert d.admitir(FONTE_SITES) is None


def test_issue_216_sucesso_no_meio_zera_a_contagem(arm, relogio) -> None:
    d = disjuntor(arm, relogio)
    falhar(d, vezes=2)
    passagem = d.admitir(FONTE_SITES)
    assert passagem is not None and d.sucesso(passagem) is False
    assert falhar(d, vezes=2) == [None, None]
    assert d.estado(FONTE_SITES) is EstadoDoDisjuntor.FECHADO


def test_issue_216_janela_termina_no_instante_exato_e_passa_uma_sonda(
    arm, relogio
) -> None:
    d = disjuntor(arm, relogio)
    falhar(d, vezes=3)
    relogio.avancar(seconds=100, microseconds=-1)
    assert d.admitir(FONTE_SITES) is None
    relogio.avancar(microseconds=1)
    assert d.estado(FONTE_SITES) is EstadoDoDisjuntor.MEIO_ABERTO
    assert not d.bloqueada(FONTE_SITES)
    sonda = d.admitir(FONTE_SITES)
    assert sonda is not None and sonda.sonda
    assert d.bloqueada(FONTE_SITES) and d.admitir(FONTE_SITES) is None


def meio_aberto(arm: ArmazenamentoSqlite, relogio: Relogio) -> Disjuntor:
    d = disjuntor(arm, relogio)
    falhar(d, vezes=3)
    relogio.avancar(seconds=100)
    return d


def test_issue_216_sonda_que_responde_fecha(arm, relogio) -> None:
    d = meio_aberto(arm, relogio)
    sonda = d.admitir(FONTE_SITES)
    assert sonda is not None and d.sucesso(sonda) is True
    assert d.estado(FONTE_SITES) is EstadoDoDisjuntor.FECHADO
    assert falhar(d, vezes=2) == [None, None]


def test_issue_216_sonda_que_falha_reabre_por_uma_janela_nova(arm, relogio) -> None:
    d = meio_aberto(arm, relogio)
    assert falhar(d) == [CodigoDoDisjuntor.SONDA_FALHOU]
    relogio.avancar(seconds=100, microseconds=-1)
    assert d.admitir(FONTE_SITES) is None
    relogio.avancar(microseconds=1)
    assert d.admitir(FONTE_SITES) is not None


def test_issue_216_sonda_devolvida_ou_vencida_libera_a_vez(arm, relogio) -> None:
    d = meio_aberto(arm, relogio)
    primeira = d.admitir(FONTE_SITES)
    assert primeira is not None
    d.devolver(primeira)
    segunda = d.admitir(FONTE_SITES)
    assert segunda is not None
    relogio.avancar(seconds=30)  # o processo da sonda sumiu
    terceira = d.admitir(FONTE_SITES)
    assert terceira is not None
    assert d.sucesso(segunda) is False and d.falha(segunda) is None
    d.devolver(segunda)
    assert d.bloqueada(FONTE_SITES)  # a passagem velha não mexe na nova


def test_issue_216_resultado_atrasado_de_antes_da_abertura_nao_mexe(
    arm, relogio
) -> None:
    d = disjuntor(arm, relogio)
    velha = d.admitir(FONTE_SITES)
    assert velha is not None
    falhar(d, vezes=3)
    antes = linha(arm)
    assert d.sucesso(velha) is False and d.falha(velha) is None
    assert linha(arm) == antes


def test_issue_216_estado_vale_entre_instancias_e_separa_workspace_e_fonte(
    arm, relogio, tmp_path
) -> None:
    falhar(disjuntor(arm, relogio), vezes=3)
    outra = abrir(tmp_path / "dados")
    try:
        assert disjuntor(outra, relogio).admitir(FONTE_SITES) is None
        assert disjuntor(outra, relogio, ws="ws-outro").admitir(FONTE_SITES)
        assert disjuntor(outra, relogio).admitir(FONTE_RFB)
    finally:
        outra.fechar()


@pytest.mark.parametrize("fonte", ["", "f" * 201, None])
def test_issue_216_adaptador_recusa_fonte_invalida(arm, relogio, fonte) -> None:
    with pytest.raises(ExecucaoInvalida):
        disjuntor(arm, relogio).admitir(fonte)
    assert linha(arm) == []


def test_issue_216_adaptador_recusa_relogio_sem_fuso(arm) -> None:
    ingenuo = Relogio().agora.replace(tzinfo=None)
    with pytest.raises(ExecucaoInvalida):
        disjuntor(arm, lambda: ingenuo).admitir(FONTE_SITES)  # type: ignore[arg-type]


# ------------------------------------------------------------------ dois processos
def _disputar(pasta: str, rodadas: int, barreira: Any, saida: Any) -> None:
    arm = ArmazenamentoSqlite.abrir(Path(pasta))
    try:
        d = Disjuntor(
            DisjuntorSqlite(arm, workspace_id=WS),
            CalibracaoDoDisjuntor(1000, 0.000001, 600.0),
        )
        contando = CalibracaoDoDisjuntor(10**6, 1.0, 1.0)
        contador = Disjuntor(DisjuntorSqlite(arm, workspace_id=WS), contando)
        ganhas = []
        for rodada in range(rodadas):
            barreira.wait(timeout=60)
            ganhas.append(d.admitir(f"sonda-{rodada}") is not None)
            barreira.wait(timeout=60)
            for _ in range(5):
                passagem = contador.admitir("contada")
                assert passagem is not None
                contador.falha(passagem)
        saida.put(ganhas)
    finally:
        arm.fechar()


def test_issue_216_dois_processos_uma_sonda_por_vez_e_nenhuma_falha_perdida(
    tmp_path: Path,
) -> None:
    rodadas = 25
    pasta = tmp_path / "dados"
    arm = abrir(pasta)
    for rodada in range(rodadas):  # abertas há muito tempo: já meio-abertas
        arm.tx.execute(
            "INSERT INTO disjuntor_fonte VALUES (?, ?, 1000, 1, 1, NULL)",
            (WS, f"sonda-{rodada}"),
        )
    contexto = multiprocessing.get_context("spawn")
    barreira, saida = contexto.Barrier(2), contexto.Queue()
    processos = [
        contexto.Process(target=_disputar, args=(str(pasta), rodadas, barreira, saida))
        for _ in range(2)
    ]
    for processo in processos:
        processo.start()
    a, b = (saida.get(timeout=300) for _ in processos)
    for processo in processos:
        processo.join(timeout=60)
    try:
        assert [x + y for x, y in zip(a, b, strict=True)] == [1] * rodadas
        assert arm.tx.execute(
            "SELECT falhas FROM disjuntor_fonte WHERE fonte = 'contada'"
        ).fetchone() == (2 * 5 * rodadas,)
    finally:
        arm.fechar()


# ------------------------------------------------------------------ laço em memória
def orquestrar(
    adaptadores: list[AdaptadorFalso],
    d: Disjuntor,
    *,
    politica: Any = None,
    sementes: tuple[Node, ...] = (SITE,),
    **extras: Any,
) -> Any:
    livro = BudgetLedger(LIMITE)
    orquestrador = Orquestrador(
        alvo=ALVO,
        adaptadores=adaptadores,
        avaliador_de_politica=politica or PoliticaSintetica(),
        limite_de_acoes=10,
        objetivo=objetivo_inalcancavel(),
        heuristica=heuristica(),
        capacidades=CAPACIDADES,
        orcamento=livro,
        limite_de_passos=10,
        disjuntor=d,
        **extras,
    )
    return orquestrador.executar(sementes)


def test_issue_216_n_falhas_em_execucoes_seguidas_abrem_e_a_acao_vai_para_outra(
    arm, relogio
) -> None:
    d = disjuntor(arm, relogio)
    ruim = instavel()
    reserva = adaptador("reserva", 2, politica=FONTE_RFB)
    for _ in range(3):
        with pytest.raises(RuntimeError):
            orquestrar([ruim, reserva], d)
    retrato = orquestrar([ruim, reserva], d)
    assert len(ruim.chamadas) == 3
    assert [p.acao.adaptador for p in retrato.passos] == ["reserva"]
    assert retrato.gasto == Dimensoes(acoes=1)
    assert retrato.adiadas == () and retrato.nao_executadas == ()


def test_issue_216_fonte_aberta_derruba_todos_os_adaptadores_dela(arm, relogio) -> None:
    d = disjuntor(arm, relogio)
    falhar(d, vezes=3)
    a, b = adaptador("a_site", 1), adaptador("b_site", 2)
    c = adaptador("c_rfb", 9, politica=FONTE_RFB)
    retrato = orquestrar([a, b, c], d)
    assert [p.acao.adaptador for p in retrato.passos] == ["c_rfb"]
    assert a.chamadas == b.chamadas == []


def test_issue_216_sem_elegivel_a_pista_fica_adiada_sem_falha_nem_reprovacao(
    arm, relogio
) -> None:
    d = disjuntor(arm, relogio)
    falhar(d, vezes=3)
    a = adaptador("primaria", 1)
    retrato = orquestrar([a], d)
    assert a.chamadas == [] and retrato.passos == ()
    assert retrato.motivo is MotivoDeParada.PISTAS_ESGOTADAS
    assert not retrato.reprovado and retrato.gates_reprovados == ()
    assert [x.motivo for x in retrato.adiadas] == [MotivoDoAdiamento.FONTE_INDISPONIVEL]
    assert retrato.nao_executadas == (retrato.adiadas[0].acao,)
    assert retrato.gasto == Dimensoes()


def test_issue_216_fonte_condicional_ou_vedada_pelos_termos_nunca_e_escolhida(
    arm, relogio
) -> None:
    d = disjuntor(arm, relogio)
    falhar(d, FONTE_RFB, vezes=3)
    gate = PolicyGate(resolvedor=lambda _h: [], guardrail_url=lambda _u: {})
    primaria = adaptador("primaria", 1, politica=FONTE_RFB, accepts="cnpj")
    condicional = adaptador(
        "condicional", 2, politica="BrasilAPI: CNPJ", accepts="cnpj"
    )
    termos = adaptador("termos", 3, politica="Instagram", accepts="cnpj")
    retrato = orquestrar(
        [primaria, condicional, termos],
        d,
        politica=gate,
        sementes=(Node("cnpj", "11222333000181"),),
    )
    assert primaria.chamadas == condicional.chamadas == termos.chamadas == []
    assert len(retrato.adiadas) == 1
    assert sorted(x.detalhe for x in retrato.descartes) == [
        "destino_sem_direito",
        "fonte_condicional_sem_contexto",
    ]


def test_issue_216_fonte_negada_pela_politica_ou_sem_manifesto_compativel(
    arm, relogio
) -> None:
    """A negação sintética faz o papel do robots, que é o conector quem aplica."""
    d = disjuntor(arm, relogio)
    falhar(d, vezes=3)
    negada = adaptador("negada", 2, politica=FONTE_AGREGADOR)
    fora = adaptador("outro_tipo", 3, politica=FONTE_RFB, accepts="cnpj")
    retrato = orquestrar(
        [adaptador("primaria", 1), negada, fora],
        d,
        politica=PoliticaSintetica(negar=(FONTE_AGREGADOR,)),
    )
    assert negada.chamadas == fora.chamadas == [] and len(retrato.adiadas) == 1


def test_issue_216_sem_orcamento_a_sonda_volta(arm, relogio) -> None:
    d = meio_aberto(arm, relogio)
    livro = BudgetLedger(Dimensoes())
    retrato = Orquestrador(
        alvo=ALVO,
        adaptadores=[adaptador("primaria", 1)],
        avaliador_de_politica=PoliticaSintetica(),
        limite_de_acoes=10,
        objetivo=objetivo_inalcancavel(),
        heuristica=heuristica(),
        capacidades=CAPACIDADES,
        orcamento=livro,
        limite_de_passos=10,
        disjuntor=d,
    ).executar([SITE])
    assert retrato.motivo is MotivoDeParada.ORCAMENTO_ESGOTADO
    assert not d.bloqueada(FONTE_SITES)


class PerdeACorrida(Disjuntor):
    """Outro processo pega a sonda entre a consulta e a reserva."""

    def bloqueada(self, fonte: str) -> bool:
        livre = super().bloqueada(fonte)
        if not livre and fonte == FONTE_SITES:
            super().admitir(fonte)
        return livre


def test_issue_216_quem_perde_a_sonda_vai_para_a_outra_fonte(arm, relogio) -> None:
    meio_aberto(arm, relogio)
    d = PerdeACorrida(DisjuntorSqlite(arm, workspace_id=WS, relogio=relogio), REGRAS)
    a = adaptador("primaria", 1)
    retrato = orquestrar([a, adaptador("reserva", 2, politica=FONTE_RFB)], d)
    assert a.chamadas == []
    assert [p.acao.adaptador for p in retrato.passos] == ["reserva"]


class ResultadoDeOutra(AdaptadorFalso):
    def executar(self, acao: Action) -> Result:
        return Result(Action(acao.acao, OUTRO_SITE, acao.escopo, acao.adaptador), ())


class MedidorQueQuebra:
    def medir(self, acao: Action, resultado: Result) -> Dimensoes:
        raise RuntimeError("falha sintética do medidor")


def test_issue_216_result_recusado_conta_como_falha_da_fonte(arm, relogio) -> None:
    d = disjuntor(arm, relogio)
    ruim = ResultadoDeOutra(manifesto("primaria", 1))
    for _ in range(3):
        with pytest.raises(ResultadoInvalido):
            orquestrar([ruim], d)
    assert d.estado(FONTE_SITES) is EstadoDoDisjuntor.ABERTO


def test_issue_216_falha_que_nao_e_da_fonte_nao_conta_e_devolve_a_sonda(
    arm, relogio
) -> None:
    d = disjuntor(arm, relogio)
    for _ in range(3):
        with pytest.raises(RuntimeError):
            orquestrar([adaptador("primaria", 1)], d, medidor=MedidorQueQuebra())
    assert d.estado(FONTE_SITES) is EstadoDoDisjuntor.FECHADO
    falhar(d, vezes=3)
    relogio.avancar(seconds=100)
    with pytest.raises(RuntimeError):
        orquestrar([adaptador("primaria", 1)], d, medidor=MedidorQueQuebra())
    assert not d.bloqueada(FONTE_SITES)
    with pytest.raises(RuntimeError):
        rodar(
            amb_de(arm, relogio),
            "run-medidor",
            [adaptador("primaria", 1)],
            medidor=MedidorQueQuebra(),
        )[1]()
    assert not d.bloqueada(FONTE_SITES)
    assert d.estado(FONTE_SITES) is EstadoDoDisjuntor.MEIO_ABERTO


# ------------------------------------------------------------------ execução durável
def amb_de(arm: ArmazenamentoSqlite, relogio: Relogio) -> Ambiente:
    return ambiente(arm, relogio)


def rodar(
    amb: Ambiente,
    run: str,
    adaptadores: list[AdaptadorFalso],
    sementes: Any = (SITE,),
    **extras: Any,
) -> Any:
    amb.criar_run(run)
    orquestrador = amb.orquestrador(
        run,
        adaptadores,
        objetivo=objetivo_inalcancavel(),
        disjuntor=disjuntor(amb.arm, amb.relogio),
        **extras,
    )
    return orquestrador, lambda: orquestrador.executar(sementes)


def do_disjuntor(amb: Ambiente, run: str) -> list[tuple[str, dict[str, Any]]]:
    return [
        (e["evento"], {k: v for k, v in e["carga"].items() if k != "request_id"})
        for e in amb.eventos_da_run(run)
        if e["evento"].startswith("disjuntor_")
    ]


def test_issue_216_duravel_abre_troca_cobra_uma_vez_fecha_e_nao_vaza_url(
    arm, relogio
) -> None:
    amb = amb_de(arm, relogio)
    ruim = instavel(accepts="url_canonica")
    reserva = adaptador("reserva", 2, politica=FONTE_RFB, accepts="url_canonica")
    for numero in range(3):  # falha de adaptador continua encerrando a execução
        _, executar = rodar(amb, f"run-{numero}", [ruim, reserva], (PAGINA,))
        with pytest.raises(RuntimeError):
            executar()
        assert amb.estado(f"run-{numero}") == "falhou"
    assert do_disjuntor(amb, "run-1") == []
    assert do_disjuntor(amb, "run-2") == [
        (EVENTO_DE_ABERTURA, {"codigo": "limiar_de_falhas", "adaptador": "primaria"})
    ]

    gasto_antes = amb.armazenamento_do_orcamento().estado()["confirmado"]["acoes"]
    orquestrador, executar = rodar(amb, "run-troca", [ruim, reserva], (PAGINA,))
    executar()
    estado = amb.armazenamento_do_orcamento().estado()
    assert estado["confirmado"]["acoes"] == gasto_antes + 1 and estado["reservas"] == 0
    assert orquestrador.codigo is CodigoDeParada.SEM_PISTAS
    assert amb.estado("run-troca") == "concluida"
    assert do_disjuntor(amb, "run-troca") == [
        (
            EVENTO_DE_TROCA,
            {"codigo": "fonte_indisponivel", "de": "primaria", "para": "reserva"},
        )
    ]
    assert [a["adaptador"] for a in amb.arm.grafo.listar_acoes(WS, "run-troca")] == [
        "reserva"
    ]

    relogio.avancar(seconds=100)
    boa = AdaptadorFalso(ruim.manifesto)
    _, executar = rodar(amb, "run-sonda", [boa, reserva], (PAGINA,))
    executar()
    assert do_disjuntor(amb, "run-sonda") == [
        (
            EVENTO_DE_FECHAMENTO,
            {"codigo": "sonda_bem_sucedida", "adaptador": "primaria"},
        )
    ]
    for run in ("run-2", "run-troca", "run-sonda"):
        texto = json.dumps(amb.eventos_da_run(run))
        assert "example.com" not in texto and "pagina-sintetica" not in texto


def test_issue_216_duravel_sem_elegivel_conclui_com_a_pista_adiada(
    arm, relogio
) -> None:
    amb = amb_de(arm, relogio)
    falhar(disjuntor(arm, relogio), vezes=3)
    a = adaptador("primaria", 1)
    orquestrador, executar = rodar(amb, "run-1", [a])
    retrato = executar()
    assert a.chamadas == [] and len(retrato.adiadas) == 1
    assert amb.estado("run-1") == "concluida"
    assert orquestrador.codigo is CodigoDeParada.SEM_PISTAS
    assert amb.itens("run-1") == []
    assert [e for e, _ in do_disjuntor(amb, "run-1")] == [EVENTO_DE_ADIAMENTO]
    assert [
        e["carga"]["codigo"]
        for e in amb.eventos_da_run("run-1")
        if e["evento"] == EVENTO_DE_ADIAMENTO
    ] == ["fonte_indisponivel"]
    assert amb.armazenamento_do_orcamento().estado()["reservas"] == 0


def test_issue_216_duravel_action_ja_vinculada_a_work_item_nao_troca(
    arm, relogio
) -> None:
    """A execução sai de `rodando` entre gravar o item e tomá-lo; a fonte abre em seguida."""
    amb = amb_de(arm, relogio)
    a = adaptador("primaria", 1)
    reserva = adaptador("reserva", 2, politica=FONTE_RFB)
    orquestrador, executar = rodar(amb, "run-1", [a, reserva])
    abrir_depois = disjuntor(arm, relogio)
    tomar = amb.fila.tomar

    def cancelar_e_abrir(*args: Any, **kwargs: Any) -> Any:
        amb.ciclo.pedir_cancelamento(WS, "run-1")
        falhar(abrir_depois, vezes=3)
        return None

    amb.fila.tomar = cancelar_e_abrir  # type: ignore[method-assign]
    retrato = executar()
    amb.fila.tomar = tomar  # type: ignore[method-assign]
    assert a.chamadas == reserva.chamadas == []
    (pendente,) = retrato.nao_executadas
    assert pendente.adaptador == "primaria"
    assert pendente.chave in orquestrador._vinculadas
    orquestrador._desviar_das_fontes_bloqueadas()
    assert reserva.chamadas == [] and orquestrador._adiadas[0].acao == pendente


def sonda_presa(arm: ArmazenamentoSqlite) -> list[tuple[Any, ...]]:
    return arm.tx.execute(
        "SELECT sonda_ate_us FROM disjuntor_fonte WHERE sonda_ate_us IS NOT NULL"
    ).fetchall()


def quebrar_evento(amb: Ambiente, evento: str) -> None:
    registrar = amb.eventos.registrar

    def falha_no_evento(ws: str, run: str, nome: str, *args: Any, **kw: Any) -> Any:
        if nome == evento:
            raise RuntimeError("falha sintética ao registrar o evento")
        return registrar(ws, run, nome, *args, **kw)

    amb.eventos.registrar = falha_no_evento  # type: ignore[method-assign]


def test_issue_216_duravel_sucesso_confirma_junto_da_conclusao(arm, relogio) -> None:
    meio_aberto(arm, relogio)
    amb = amb_de(arm, relogio)
    quebrar_evento(amb, EVENTO_DE_FECHAMENTO)
    _, executar = rodar(amb, "run-1", [adaptador("primaria", 1)])
    with pytest.raises(RuntimeError):
        executar()
    estado = amb.armazenamento_do_orcamento().estado()
    assert estado["confirmado"]["acoes"] == 0 and estado["reservas"] == 0
    assert [i["estado"] for i in amb.itens("run-1")] != ["concluido"]
    assert disjuntor(arm, relogio).estado(FONTE_SITES) is EstadoDoDisjuntor.MEIO_ABERTO


def test_issue_216_duravel_abertura_confirma_junto_do_evento(arm, relogio) -> None:
    d = disjuntor(arm, relogio)
    falhar(d, vezes=2)
    amb = amb_de(arm, relogio)
    quebrar_evento(amb, EVENTO_DE_ABERTURA)
    _, executar = rodar(amb, "run-1", [instavel()])
    with pytest.raises(RuntimeError):
        executar()
    assert d.estado(FONTE_SITES) is EstadoDoDisjuntor.FECHADO
    assert linha(arm) == [(WS, FONTE_SITES, 2, None, None)]


def test_issue_216_duravel_cancelamento_devolve_a_sonda(arm, relogio) -> None:
    meio_aberto(arm, relogio)
    amb = amb_de(arm, relogio)
    a = adaptador("primaria", 1)
    _, executar = rodar(amb, "run-1", [a])

    def cancelar(*args: Any, **kwargs: Any) -> None:
        amb.ciclo.pedir_cancelamento(WS, "run-1")

    amb.fila.tomar = cancelar  # type: ignore[method-assign]
    executar()
    assert a.chamadas == [] and amb.estado("run-1") == "cancelada"
    assert sonda_presa(arm) == []


def test_issue_216_duravel_erro_ao_tomar_o_item_devolve_a_sonda(arm, relogio) -> None:
    meio_aberto(arm, relogio)
    amb = amb_de(arm, relogio)
    a = adaptador("primaria", 1)
    _, executar = rodar(amb, "run-1", [a])

    def quebrar(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("falha sintética ao tomar o item")

    amb.fila.tomar = quebrar  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="ao tomar o item"):
        executar()
    assert a.chamadas == [] and sonda_presa(arm) == []


def test_issue_216_duravel_recusa_disjuntor_de_outro_workspace(arm, relogio) -> None:
    amb = amb_de(arm, relogio)
    amb.criar_run("run-1")
    with pytest.raises(OrquestracaoInvalida, match="outro Workspace"):
        amb.orquestrador(
            "run-1",
            [adaptador("primaria", 1)],
            disjuntor=disjuntor(arm, relogio, ws="ws-outro"),
        )
    assert amb.estado("run-1") == "na_fila" and linha(arm) == []


@pytest.mark.parametrize("mesmo_arquivo", [True, False])
def test_issue_216_duravel_recusa_disjuntor_em_outra_conexao(
    arm, relogio, tmp_path, mesmo_arquivo
) -> None:
    amb = amb_de(arm, relogio)
    amb.criar_run("run-1")
    outra = abrir(tmp_path / ("dados" if mesmo_arquivo else "outros-dados"))
    try:
        with pytest.raises(OrquestracaoInvalida, match="mesma conexão"):
            amb.orquestrador(
                "run-1",
                [adaptador("primaria", 1)],
                disjuntor=disjuntor(outra, relogio),
            )
    finally:
        outra.fechar()
    assert amb.estado("run-1") == "na_fila" and linha(arm) == []


# ------------------------------------------------------------------ calibração
def test_issue_216_calibracao_versionada_traz_o_disjuntor() -> None:
    assert Calibracao.ler().disjuntor == CalibracaoDoDisjuntor(3, 300.0, 300.0)


@pytest.mark.parametrize(
    "campo", ["limiar_de_falhas", "janela_de_espera_s", "validade_da_sonda_s"]
)
@pytest.mark.parametrize("valor", [None, 0, -1, True, "valor-recusado-216", -987654])
def test_issue_216_calibracao_invalida_nomeia_o_campo_sem_repetir_o_valor(
    campo: str, valor: object
) -> None:
    dados: dict[str, Any] = {
        "limiar_de_falhas": 3,
        "janela_de_espera_s": 300,
        "validade_da_sonda_s": 300,
    }
    dados[campo] = valor
    with pytest.raises(ConfiguracaoInvalida) as erro:
        CalibracaoDoDisjuntor.carregar(dados)
    assert f"disjuntor.{campo}" in str(erro.value)
    assert "recusado" not in str(erro.value) and "987654" not in str(erro.value)


@pytest.mark.parametrize("campo", ["janela_de_espera_s", "validade_da_sonda_s"])
def test_issue_216_calibracao_prazo_tem_teto_de_uma_hora(campo: str) -> None:
    dados = {
        "limiar_de_falhas": 1,
        "janela_de_espera_s": 3600,
        "validade_da_sonda_s": 3600,
    }
    CalibracaoDoDisjuntor.carregar(dados)
    with pytest.raises(ConfiguracaoInvalida):
        CalibracaoDoDisjuntor.carregar({**dados, campo: 3600.5})


@pytest.mark.parametrize("dados", [None, {}, {"limiar_de_falhas": 3, "outro": 1}])
def test_issue_216_calibracao_ausente_parcial_ou_com_campo_a_mais(dados) -> None:
    with pytest.raises(ConfiguracaoInvalida):
        CalibracaoDoDisjuntor.carregar(dados)
