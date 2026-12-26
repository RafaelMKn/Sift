"""Site fora do ar no orquestrador (#275): chave do disjuntor por domínio e destino da Action.

Relógio injetado, sem rede e sem `sleep`. Só domínios reservados e dados sintéticos.
"""

import hashlib
import json
import threading
from collections.abc import Iterator, Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from duravel_sintetico import LIMITE, WS, Ambiente, Relogio, abrir, ambiente
from orquestracao_sinteticas import (
    CNPJ,
    FONTE_RFB,
    FONTE_SITES,
    AdaptadorFalso,
    aresta,
    montar,
    objetivo_inalcancavel,
)

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_disjuntor import DisjuntorSqlite
from raio_x.orquestracao import (
    EVENTO_DE_ABERTURA,
    EVENTO_DE_ADIAMENTO,
    EVENTO_DE_FECHAMENTO,
    EVENTO_DE_TROCA,
    BudgetLedger,
    CalibracaoDoDisjuntor,
    CodigoDeParada,
    Dimensoes,
    Disjuntor,
    EstadoDoDisjuntor,
    MotivoDeParada,
    OrquestracaoInvalida,
    RetomadaDivergente,
    chave_da_fonte,
)
from raio_x.pistas import (
    Action,
    FalhaDaFonte,
    Manifesto,
    Node,
    Relacao,
    Result,
    ResultadoInvalido,
)

A = Node("dominio", "example.com")
B = Node("dominio", "example.org")
C = Node("dominio", "example.net")
FORA = FalhaDaFonte.ERRO_DO_SERVIDOR
REGRAS = CalibracaoDoDisjuntor(3, 100.0, 30.0)


def manifesto(
    nome: str = "leitor_site",
    custo: int = 1,
    politica: str = FONTE_SITES,
    *,
    capacidades: tuple[str, ...] = ("ler_site",),
    aceita: tuple[str, ...] = ("dominio",),
    por_recurso: bool = True,
) -> Manifesto:
    return Manifesto(
        nome, aceita, ("cnpj",), capacidades, custo, 50, politica, por_recurso
    )


class Sites(AdaptadorFalso):
    """Leitor de site falso: `fora` diz quais sites não respondem; os `com_cnpj` declaram o CNPJ."""

    def __init__(
        self,
        fora: Mapping[Node, FalhaDaFonte] | None = None,
        com_cnpj: tuple[Node, ...] = (),
        m: Manifesto | None = None,
    ) -> None:
        super().__init__(m or manifesto())
        self.fora, self.com_cnpj = dict(fora or {}), com_cnpj

    def executar(self, acao: Action) -> Result:
        self.chamadas.append(acao)
        if acao.recurso in self.fora:
            return Result(acao, (), self.fora[acao.recurso])
        if acao.recurso not in self.com_cnpj:
            return Result(acao)
        de = acao.recurso
        return Result(acao, (aresta(acao, self.manifesto, Relacao.DECLARA, de, CNPJ),))


@pytest.fixture
def arm(tmp_path: Path) -> Iterator[ArmazenamentoSqlite]:
    armazenamento = abrir(tmp_path / "dados")
    yield armazenamento
    armazenamento.fechar()


@pytest.fixture
def relogio() -> Relogio:
    return Relogio(passo=timedelta(0))


def disjuntor(
    arm: ArmazenamentoSqlite, relogio: Any, regras: Any = REGRAS
) -> Disjuntor:
    return Disjuntor(DisjuntorSqlite(arm, workspace_id=WS, relogio=relogio), regras)


def chave(no: Node) -> str:
    return chave_da_fonte(manifesto(), no)


def contagens(arm: ArmazenamentoSqlite) -> dict[str, int]:
    return dict(arm.tx.execute("SELECT fonte, falhas FROM disjuntor_fonte").fetchall())


def rodar(
    d: Disjuntor | None, *adaptadores: AdaptadorFalso, sementes: tuple[Node, ...] = (A,)
) -> Any:
    return montar(
        adaptadores,
        objetivo=objetivo_inalcancavel(),
        orcamento=BudgetLedger(LIMITE),
        disjuntor=d,
    ).executar(sementes)


# ------------------------------------------------------------------ a chave
def test_issue_275_chave_de_um_servico_so_continua_a_politica() -> None:
    assert chave_da_fonte(manifesto(por_recurso=False), A) == FONTE_SITES


def test_issue_275_chave_de_site_e_a_politica_e_o_resumo_do_dominio() -> None:
    resumo = hashlib.sha256(b"example.com").hexdigest()[:32]
    assert chave(A) == f"{FONTE_SITES}:{resumo}"
    assert "example" not in chave(A) and len(chave(A)) <= 200
    assert len({chave(A), chave(B), chave(C)}) == 3


def test_issue_275_chave_e_a_mesma_para_o_dominio_e_as_urls_dele() -> None:
    m = manifesto(aceita=("dominio", "url_canonica"))
    urls = (
        "https://example.com/",
        "http://loja.example.com:8080/a",
        "https://www.example.com/b",
    )
    assert {chave_da_fonte(m, Node("url_canonica", u)) for u in urls} == {chave(A)}
    assert chave_da_fonte(m, Node("url_canonica", "https://example.org/")) == chave(B)


def test_issue_275_chave_recusa_recurso_que_nao_e_servidor() -> None:
    with pytest.raises(OrquestracaoInvalida, match="não é um servidor"):
        chave_da_fonte(manifesto(), CNPJ)


# ------------------------------------------------------------------ contagem
@pytest.mark.parametrize("falha", list(FalhaDaFonte))
def test_issue_275_n_falhas_de_transporte_abrem_o_disjuntor_do_site(
    arm: ArmazenamentoSqlite, relogio: Relogio, falha: FalhaDaFonte
) -> None:
    d, sites = disjuntor(arm, relogio), Sites({A: falha})
    for _ in range(REGRAS.limiar_de_falhas - 1):
        rodar(d, sites)
    assert d.estado(chave(A)) is EstadoDoDisjuntor.FECHADO
    rodar(d, sites)
    assert d.estado(chave(A)) is EstadoDoDisjuntor.ABERTO
    retrato = rodar(d, sites)
    assert len(sites.chamadas) == REGRAS.limiar_de_falhas
    assert [x.acao.recurso for x in retrato.adiadas] == [A]


def test_issue_275_pagina_sem_pista_nao_abre_nem_grava_linha(
    arm: ArmazenamentoSqlite, relogio: Relogio
) -> None:
    d, sites = disjuntor(arm, relogio), Sites()
    for _ in range(REGRAS.limiar_de_falhas + 1):
        retrato = rodar(d, sites)
        assert retrato.adiadas == () and retrato.passos[0].falha is None
    assert len(sites.chamadas) == REGRAS.limiar_de_falhas + 1
    assert contagens(arm) == {}


def test_issue_275_site_que_responde_zera_so_a_propria_contagem(
    arm: ArmazenamentoSqlite, relogio: Relogio
) -> None:
    d = disjuntor(arm, relogio)
    for _ in range(2):
        rodar(d, Sites({A: FORA, B: FORA}), sementes=(A, B))
    assert contagens(arm) == {chave(A): 2, chave(B): 2}
    rodar(d, Sites(), sementes=(B, C))  # página sem pista em B e C
    assert contagens(arm) == {chave(A): 2, chave(B): 0}
    rodar(d, Sites({A: FORA, B: FORA}), sementes=(A, B))
    assert d.estado(chave(A)) is EstadoDoDisjuntor.ABERTO
    assert d.estado(chave(B)) is EstadoDoDisjuntor.FECHADO


def test_issue_275_n_sites_fora_do_ar_nao_somam_entre_si(
    arm: ArmazenamentoSqlite, relogio: Relogio
) -> None:
    d = disjuntor(arm, relogio)
    rodar(d, Sites({A: FORA, B: FORA, C: FORA}), sementes=(A, B, C))
    assert contagens(arm) == {chave(A): 1, chave(B): 1, chave(C): 1}
    # par oposto: um serviço só, com as mesmas três falhas, abre para todos.
    um_so = Sites({A: FORA, B: FORA, C: FORA}, m=manifesto(por_recurso=False))
    rodar(d, um_so, sementes=(A, B, C))
    assert d.estado(FONTE_SITES) is EstadoDoDisjuntor.ABERTO


@pytest.mark.parametrize(("fora", "codigo"), [(True, False), (False, True)])
def test_issue_275_sonda_reabre_com_falha_e_fecha_com_pagina_sem_pista(
    arm: ArmazenamentoSqlite, relogio: Relogio, fora: bool, codigo: bool
) -> None:
    d = disjuntor(arm, relogio)
    for _ in range(3):
        rodar(d, Sites({A: FORA}))
    relogio.avancar(seconds=100)
    sites = Sites({A: FORA} if fora else {})
    rodar(d, sites)
    assert len(sites.chamadas) == 1
    assert (d.estado(chave(A)) is EstadoDoDisjuntor.FECHADO) is codigo


# ------------------------------------------------------------------ um site não fecha outro
def aberto(arm: ArmazenamentoSqlite, relogio: Relogio, fonte: str) -> Disjuntor:
    d = disjuntor(arm, relogio)
    for _ in range(3):
        passagem = d.admitir(fonte)
        assert passagem is not None
        d.falha(passagem)
    return d


def test_issue_275_site_fora_do_ar_nao_impede_a_leitura_de_outro(
    arm: ArmazenamentoSqlite, relogio: Relogio
) -> None:
    sites = Sites()
    retrato = rodar(aberto(arm, relogio, chave(A)), sites, sementes=(A, B))
    assert [a.recurso for a in sites.chamadas] == [B]
    assert [x.acao.recurso for x in retrato.adiadas] == [A]
    # par oposto: com a chave da política, aberta para um, ela fecha os dois.
    um_so = Sites(m=manifesto(por_recurso=False))
    retrato = rodar(aberto(arm, relogio, FONTE_SITES), um_so, sementes=(A, B))
    assert um_so.chamadas == [] and len(retrato.adiadas) == 2


def test_issue_275_a_troca_de_fonte_vale_so_para_o_site_bloqueado(
    arm: ArmazenamentoSqlite, relogio: Relogio
) -> None:
    d = aberto(arm, relogio, chave(A))
    irmao = AdaptadorFalso(manifesto("irmao", 2))  # mesma política: mesma chave
    outra = AdaptadorFalso(manifesto("reserva", 3, FONTE_RFB, por_recurso=False))
    so_cnpj = AdaptadorFalso(
        manifesto("so_cnpj", 2, FONTE_RFB, aceita=("cnpj",), por_recurso=False)
    )
    retrato = rodar(d, Sites(), irmao, outra, so_cnpj, sementes=(A, B))
    assert {(p.acao.recurso, p.acao.adaptador) for p in retrato.passos} == {
        (A, "reserva"),
        (B, "leitor_site"),
    }
    assert retrato.adiadas == () and irmao.chamadas == so_cnpj.chamadas == []


# ------------------------------------------------------------------ destino da Action
def test_issue_275_o_laco_segue_cobra_uma_vez_e_o_passo_leva_o_codigo() -> None:
    sites = Sites({A: FalhaDaFonte.TEMPO_ESGOTADO}, com_cnpj=(B,))
    retrato = rodar(None, sites, sementes=(A, B))
    assert {p.acao.recurso: p.falha for p in retrato.passos} == {
        A: FalhaDaFonte.TEMPO_ESGOTADO,
        B: None,
    }
    assert retrato.gasto == Dimensoes(acoes=2)
    assert retrato.motivo is MotivoDeParada.PISTAS_ESGOTADAS and not retrato.reprovado
    assert retrato.campos_conhecidos == ("cnpj", "dominio")


# ------------------------------------------------------------------ execução durável
def duravel(
    amb: Ambiente,
    run: str,
    *adaptadores: AdaptadorFalso,
    sementes: tuple[Node, ...] = (A, B),
    regras: Any = REGRAS,
) -> tuple[Any, Any]:
    orquestrador = amb.orquestrador(
        run,
        adaptadores,
        objetivo=objetivo_inalcancavel(),
        disjuntor=disjuntor(amb.arm, amb.relogio, regras),
    )
    return orquestrador, orquestrador.executar(sementes)


def resultados(amb: Ambiente, run: str) -> list[Any]:
    return [i["resultado_parcial"] for i in amb.itens(run)]


def do_disjuntor(amb: Ambiente, run: str) -> list[str]:
    nomes = [e["evento"] for e in amb.eventos_da_run(run)]
    return [n for n in nomes if n.startswith("disjuntor_")]


def tentativas(amb: Ambiente, run: str) -> list[tuple[str, int]]:
    return [(i["estado"], i["tentativas"]) for i in amb.itens(run)]


def cobrancas(amb: Ambiente) -> list[str]:
    gastos = amb.armazenamento_do_orcamento().listar_gastos()
    return [g["work_item_id"] for g in gastos]


def confirmado(amb: Ambiente) -> tuple[int, int]:
    estado = amb.armazenamento_do_orcamento().estado()
    return estado["confirmado"]["acoes"], estado["reservas"]


def test_issue_275_duravel_conclui_o_item_cobra_uma_vez_e_le_o_outro_site(
    arm: ArmazenamentoSqlite, relogio: Relogio
) -> None:
    amb = ambiente(arm, relogio)
    amb.criar_run("run-1")
    sites = Sites({A: FORA}, com_cnpj=(B,))
    orquestrador, retrato = duravel(amb, "run-1", sites)
    assert [a.recurso for a in sites.chamadas] == [A, B]
    assert [i["estado"] for i in amb.itens("run-1")] == ["concluido", "concluido"]
    gasto = {"acoes": 1, "ms": 0, "bytes": 0, "tokens": 0}
    assert resultados(amb, "run-1") == [
        {"arestas": 0, "gasto": gasto, "falha": "erro_do_servidor"},
        {"arestas": 1, "gasto": gasto},
    ]
    assert confirmado(amb) == (2, 0)
    assert [p.falha for p in retrato.passos] == [FORA, None]
    assert amb.estado("run-1") == "concluida"
    assert orquestrador.codigo is CodigoDeParada.SEM_PISTAS
    assert contagens(arm) == {chave(A): 1}
    assert [a.para for a in amb.grafo.ler("run-1").arestas] == [CNPJ]


class Quebrado(Sites):
    """No site A, o adaptador levanta ou devolve um `Result` que o roteador recusa."""

    def __init__(self, erro: type[Exception]) -> None:
        super().__init__()
        self._erro = erro

    def executar(self, acao: Action) -> Result:
        self.chamadas.append(acao)
        if acao.recurso != A:
            return Result(acao)
        if self._erro is ResultadoInvalido:
            nunca_emitida = Node("dominio", "example.com.br")
            return Result(Action(acao.acao, nunca_emitida, acao.escopo, acao.adaptador))
        raise self._erro("falha sintética do adaptador")


def test_issue_275_com_o_primeiro_de_tres_sites_fora_os_outros_dois_sao_lidos(
    arm: ArmazenamentoSqlite, relogio: Relogio
) -> None:
    amb = ambiente(arm, relogio)
    amb.criar_run("run-1")
    sites = Sites({A: FORA}, com_cnpj=(C,))
    _, retrato = duravel(amb, "run-1", sites, sementes=(A, C, B))
    assert [a.recurso for a in sites.chamadas] == [A, C, B]
    assert [p.falha for p in retrato.passos] == [FORA, None, None]
    assert amb.estado("run-1") == "concluida"
    assert [p["codigo"] for p in amb.paradas("run-1")] == ["sem_pistas"]
    assert confirmado(amb) == (3, 0)


@pytest.mark.parametrize("erro", [RuntimeError, ResultadoInvalido])
def test_issue_275_excecao_e_result_recusado_continuam_encerrando_com_erro(
    arm: ArmazenamentoSqlite, relogio: Relogio, erro: type[Exception]
) -> None:
    amb = ambiente(arm, relogio)
    amb.criar_run("run-1")
    sites = Quebrado(erro)
    with pytest.raises(erro):
        duravel(amb, "run-1", sites, sementes=(A, C, B))
    assert [a.recurso for a in sites.chamadas] == [A]
    assert amb.estado("run-1") == "falhou"
    assert [p["codigo"] for p in amb.paradas("run-1")] == ["erro"]
    assert confirmado(amb) == (0, 0) and contagens(arm) == {chave(A): 1}


def test_issue_275_duravel_eventos_sem_dominio_nem_resumo_dele(
    arm: ArmazenamentoSqlite, relogio: Relogio
) -> None:
    amb = ambiente(arm, relogio)
    reserva = AdaptadorFalso(manifesto("reserva", 9, FONTE_RFB, por_recurso=False))
    vistos: list[str] = []
    for numero in range(3):
        amb.criar_run(f"run-{numero}")
        duravel(amb, f"run-{numero}", Sites({A: FORA}))
        vistos += do_disjuntor(amb, f"run-{numero}")
    assert vistos == [EVENTO_DE_ABERTURA]
    amb.criar_run("run-adia")
    duravel(amb, "run-adia", Sites())
    amb.criar_run("run-troca")
    duravel(amb, "run-troca", Sites(), reserva)
    relogio.avancar(seconds=100)
    amb.criar_run("run-fecha")
    duravel(amb, "run-fecha", Sites())
    assert do_disjuntor(amb, "run-adia") == [EVENTO_DE_ADIAMENTO]
    assert do_disjuntor(amb, "run-troca") == [EVENTO_DE_TROCA]
    assert do_disjuntor(amb, "run-fecha") == [EVENTO_DE_FECHAMENTO]
    runs = ("run-0", "run-1", "run-2", "run-adia", "run-troca", "run-fecha")
    texto = json.dumps([amb.eventos_da_run(r) for r in runs])
    resumo = chave(A).rsplit(":", 1)[1]
    # O adiamento já levava o SHA-256 de `tipo:valor` (#216); o do domínio não aparece.
    assert "example" not in texto and resumo not in texto


def test_issue_275_duravel_conclusao_e_contagem_confirmam_juntas(
    arm: ArmazenamentoSqlite, relogio: Relogio
) -> None:
    aberto_menos_um = disjuntor(arm, relogio)
    for _ in range(2):
        passagem = aberto_menos_um.admitir(chave(A))
        assert passagem is not None
        aberto_menos_um.falha(passagem)
    amb = ambiente(arm, relogio)
    amb.criar_run("run-1")
    registrar = amb.eventos.registrar

    def quebrar(ws: str, run: str, nome: str, *args: Any, **kw: Any) -> Any:
        if nome == EVENTO_DE_ABERTURA:
            raise RuntimeError("falha sintética ao registrar o evento")
        return registrar(ws, run, nome, *args, **kw)

    amb.eventos.registrar = quebrar  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        duravel(amb, "run-1", Sites({A: FORA}), sementes=(A,))
    assert contagens(arm) == {chave(A): 2} and confirmado(amb) == (0, 0)
    assert resultados(amb, "run-1") == [None]
    assert aberto_menos_um.estado(chave(A)) is EstadoDoDisjuntor.FECHADO


# ------------------------------------------------------------------ retomada
class PausaEm(Sites):
    """Pede a pausa (ou o cancelamento) durante a leitura de número `em`."""

    def __init__(self, em: int, pedir: Any, *args: Any, **kw: Any) -> None:
        super().__init__(*args, **kw)
        self._em, self._pedir = em, pedir

    def executar(self, acao: Action) -> Result:
        resultado = super().executar(acao)
        if len(self.chamadas) == self._em:
            self._pedir()
        return resultado


def test_issue_275_retomada_nao_le_nem_cobra_de_novo_e_repoe_o_codigo(
    arm: ArmazenamentoSqlite, relogio: Relogio
) -> None:
    amb = ambiente(arm, relogio)
    amb.criar_run("run-1")
    duravel(
        amb, "run-1", PausaEm(1, lambda: amb.ciclo.pedir_pausa(WS, "run-1"), {A: FORA})
    )
    assert amb.estado("run-1") == "pausada" and confirmado(amb) == (1, 0)
    assert tentativas(amb, "run-1") == [("concluido", 1)]
    amb.ciclo.retomar(WS, "run-1")
    sites = Sites(com_cnpj=(A, B))
    _, retrato = duravel(amb, "run-1", sites)
    assert [a.recurso for a in sites.chamadas] == [B]
    assert tentativas(amb, "run-1") == [("concluido", 1), ("concluido", 1)]
    assert cobrancas(amb) == [i["work_item_id"] for i in amb.itens("run-1")]
    assert [(p.acao.recurso, p.falha) for p in retrato.passos] == [(A, FORA), (B, None)]
    assert confirmado(amb) == (2, 0) and retrato.gasto == Dimensoes(acoes=2)
    assert contagens(arm) == {chave(A): 1}
    assert amb.estado("run-1") == "concluida"


class Queda(BaseException):
    """A morte do processo: nada do laço a trata."""


def cair(*_args: Any, **_kw: Any) -> None:
    raise Queda


@pytest.mark.parametrize("momento", ["antes", "dentro"])
@pytest.mark.parametrize("ainda_fora", [True, False])
def test_issue_275_queda_antes_de_confirmar_o_item_volta_e_e_cobrado_uma_vez(
    arm: ArmazenamentoSqlite,
    relogio: Relogio,
    monkeypatch: pytest.MonkeyPatch,
    momento: str,
    ainda_fora: bool,
) -> None:
    """O processo morre com a `falha` na mão: antes da transação do fim, ou no último passo dela."""
    amb = ambiente(arm, relogio)
    amb.criar_run("run-1")
    with monkeypatch.context() as m, pytest.raises(Queda):
        if momento == "dentro":
            m.setattr(Disjuntor, "falha", cair)
        pedir = cair if momento == "antes" else lambda: None
        duravel(amb, "run-1", PausaEm(1, pedir, {A: FORA}), sementes=(A,))
    assert tentativas(amb, "run-1") == [("em_execucao", 1)]
    assert resultados(amb, "run-1") == [None]
    assert cobrancas(amb) == [] and contagens(arm) == {}
    relogio.avancar(seconds=421)  # vencem o lease e a posse do processo morto
    sites = Sites({A: FORA} if ainda_fora else {})
    _, retrato = duravel(amb, "run-1", sites, sementes=(A,))
    assert [a.recurso for a in sites.chamadas] == [A]
    assert tentativas(amb, "run-1") == [("concluido", 2)]
    assert cobrancas(amb) == [i["work_item_id"] for i in amb.itens("run-1")]
    assert confirmado(amb) == (1, 0)
    assert [p.falha for p in retrato.passos] == [FORA if ainda_fora else None]
    assert contagens(arm) == ({chave(A): 1} if ainda_fora else {})


def test_issue_275_retomada_com_aresta_de_outra_acao_no_mesmo_site(
    arm: ArmazenamentoSqlite, relogio: Relogio
) -> None:
    """Duas ações no mesmo site: uma achou o CNPJ e a outra não teve resposta."""

    class UmaDeCada(PausaEm):
        def executar(self, acao: Action) -> Result:
            self.fora = {A: FORA} if acao.acao == "ler_site" else {}
            return super().executar(acao)

    m = manifesto(capacidades=("ler_contato", "ler_site"))
    amb = ambiente(arm, relogio)
    amb.criar_run("run-1")
    pausar = lambda: amb.ciclo.pedir_pausa(WS, "run-1")  # noqa: E731
    # Ordem: `ler_contato` em A e B, depois `ler_site` em A, que pausa.
    duravel(amb, "run-1", UmaDeCada(3, pausar, None, (A,), m), sementes=(A, B))
    assert [r.get("falha") for r in resultados(amb, "run-1")] == [None, None, FORA]
    amb.ciclo.retomar(WS, "run-1")
    sites = Sites(m=m)
    _, retrato = duravel(amb, "run-1", sites, sementes=(A, B))
    assert [(a.acao, a.recurso) for a in sites.chamadas] == [("ler_site", B)]
    por_acao = {p.acao.chave[:2]: p.falha for p in retrato.passos}
    assert por_acao[("ler_site", A)] is FORA and por_acao[("ler_contato", A)] is None
    assert retrato.roteamento.arestas[0].para == CNPJ


@pytest.mark.parametrize("codigo", ["outro", "", 503, ["erro_do_servidor"]])
def test_issue_275_codigo_de_falha_desconhecido_nao_retoma(
    arm: ArmazenamentoSqlite, relogio: Relogio, codigo: Any
) -> None:
    amb = ambiente(arm, relogio)
    amb.criar_run("run-1")
    duravel(
        amb, "run-1", PausaEm(1, lambda: amb.ciclo.pedir_pausa(WS, "run-1"), {A: FORA})
    )
    (gravado,) = resultados(amb, "run-1")
    arm.tx.execute(
        "UPDATE work_item SET resultado_parcial = ?",
        (json.dumps({**gravado, "falha": codigo}),),
    )
    amb.ciclo.retomar(WS, "run-1")
    sites = Sites()
    with pytest.raises(RetomadaDivergente, match="código de falha desconhecido"):
        duravel(amb, "run-1", sites)
    assert sites.chamadas == []


def test_issue_275_cancelada_durante_a_leitura_cobra_e_conta_a_falha(
    arm: ArmazenamentoSqlite, relogio: Relogio
) -> None:
    amb = ambiente(arm, relogio)
    amb.criar_run("run-1")
    cancelar = lambda: amb.ciclo.pedir_cancelamento(WS, "run-1")  # noqa: E731
    sites = PausaEm(1, cancelar, {A: FORA})
    duravel(amb, "run-1", sites)
    assert len(sites.chamadas) == 1 and amb.estado("run-1") == "cancelada"
    assert confirmado(amb) == (1, 0) and contagens(arm) == {chave(A): 1}


# ------------------------------------------------------------------ conexões separadas
def test_issue_275_duas_conexoes_somam_o_mesmo_site_e_nao_fecham_o_outro(
    tmp_path: Path,
) -> None:
    """Dois orquestradores ao mesmo tempo, cada um na própria conexão com o mesmo arquivo."""
    pasta, rodadas = tmp_path / "dados", 6
    abrir(pasta).fechar()
    contando = CalibracaoDoDisjuntor(10**6, 100.0, 30.0)
    barreira = threading.Barrier(2)
    erros: list[BaseException] = []
    lidos: dict[str, list[Node]] = {}

    def trabalhar(nome: str) -> None:
        arm = ArmazenamentoSqlite.abrir(pasta)
        try:
            amb = ambiente(arm, prefixo=nome)
            sites = Sites({A: FORA}, com_cnpj=(B,))
            for rodada in range(rodadas):
                run = f"run-{nome}-{rodada}"
                amb.criar_run(run)
                barreira.wait(timeout=60)
                livro = amb.livro(
                    run, armazenamento=amb.armazenamento_do_orcamento(run)
                )
                amb.orquestrador(
                    run,
                    [sites],
                    objetivo=objetivo_inalcancavel(),
                    orcamento=livro,
                    disjuntor=disjuntor(arm, amb.relogio, contando),
                ).executar((A, B))
            lidos[nome] = [a.recurso for a in sites.chamadas]
        except BaseException as erro:  # noqa: BLE001 — conferido na thread principal.
            erros.append(erro)
            barreira.abort()
        finally:
            arm.fechar()

    threads = [threading.Thread(target=trabalhar, args=(n,)) for n in ("p", "q")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    assert erros == [] and not any(t.is_alive() for t in threads)
    assert lidos == {"p": [A, B] * rodadas, "q": [A, B] * rodadas}
    arm = abrir(pasta)
    try:
        assert contagens(arm) == {chave(A): 2 * rodadas}  # nenhuma falha perdida
    finally:
        arm.fechar()


def test_issue_275_uma_conexao_abre_o_site_e_a_outra_adia_so_ele(
    tmp_path: Path, relogio: Relogio
) -> None:
    um, dois = abrir(tmp_path / "dados"), abrir(tmp_path / "dados")
    try:
        amb = ambiente(um, relogio, prefixo="um")
        for numero in range(3):
            amb.criar_run(f"run-{numero}")
            duravel(amb, f"run-{numero}", Sites({A: FORA}), sementes=(A,))
        outro = ambiente(dois, relogio, prefixo="dois")
        outro.criar_run("run-dois")
        sites = Sites()
        _, retrato = duravel(outro, "run-dois", sites)
        assert [a.recurso for a in sites.chamadas] == [B]
        assert [x.acao.recurso for x in retrato.adiadas] == [A]
        # Passada a janela, uma sonda por vez para o site, qualquer que seja a conexão.
        relogio.avancar(seconds=100)
        primeira = disjuntor(um, relogio).admitir(chave(A))
        assert primeira is not None and primeira.sonda
        assert disjuntor(dois, relogio).admitir(chave(A)) is None
        assert disjuntor(dois, relogio).admitir(chave(B)) is not None
    finally:
        um.fechar()
        dois.fechar()
