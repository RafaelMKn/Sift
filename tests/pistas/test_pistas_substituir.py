"""`Roteador.substituir` (#216): a troca do adaptador de uma Action pendente. Só dados sintéticos."""

from collections.abc import Iterable

import pytest

from raio_x.pistas import (
    Action,
    Clue,
    Decisao,
    Edge,
    EvidenciaRef,
    Manifesto,
    Node,
    Origem,
    PistaInvalida,
    Relacao,
    Result,
    ResultadoInvalido,
    Roteador,
)
from raio_x.pistas.roteador import Motivo

SITE = Node("dominio", "example.com")
FONTE = "Sites das empresas (HTTPX + lxml, Extruct)"


class Adaptador:
    def __init__(
        self, nome: str, custo: int, limite: int = 5, accepts: str = "dominio",
        capacidade: str = "ler_site",
    ) -> None:  # fmt: skip
        self.manifesto = Manifesto(
            nome, (accepts,), ("cnpj",), (capacidade,), custo, limite, FONTE
        )

    def executar(self, acao: Action) -> Result:
        return Result(acao, ())


class Politica:
    def __init__(self, negar: Iterable[str] = ()) -> None:
        self.negar = frozenset(negar)
        self.consultas: list[tuple[str, Clue]] = []

    def avaliar(self, acao: Action, manifesto: Manifesto, pista: Clue) -> Decisao:
        self.consultas.append((manifesto.nome, pista))
        if manifesto.nome in self.negar:
            return Decisao(False, "destino_sem_direito")
        return Decisao(True)


def montar(
    *adaptadores: Adaptador, negar: Iterable[str] = (), limite_de_acoes: int = 5
) -> tuple[Roteador, Politica, Action]:
    politica = Politica(negar)
    roteador = Roteador(
        alvo="alvo-1",
        adaptadores=adaptadores,
        avaliador=politica,
        limite_de_acoes=limite_de_acoes,
    )
    (acao,) = [a for a in roteador.iniciar([SITE]) if a.acao == "ler_site"]
    return roteador, politica, acao


def test_issue_216_troca_ocupa_o_lugar_e_move_custo_e_contagem() -> None:
    roteador, politica, acao = montar(
        Adaptador("primaria", 1), Adaptador("reserva", 4), limite_de_acoes=1
    )
    antes = roteador.instantaneo()
    nova = roteador.substituir(acao, indisponiveis=())
    assert nova is not None and nova.adaptador == "reserva"
    assert nova.chave == acao.chave
    depois = roteador.instantaneo()
    assert depois.acoes == (nova,)  # mesma posição, sem consumir o limite de ações
    assert (antes.custo_total, depois.custo_total) == (1, 4)
    assert depois.descartes == () and depois.completo
    assert politica.consultas[-1] == ("reserva", politica.consultas[0][1])
    assert dict(roteador._contagem) == {"primaria": 0, "reserva": 1}
    with pytest.raises(ResultadoInvalido):
        roteador.receber(Result(acao, ()))
    aresta = Edge(
        Relacao.DECLARA,
        SITE,
        Node("cnpj", "11222333000181"),
        Origem("reserva", FONTE, SITE),
        EvidenciaRef("ev-1"),
    )
    roteador.receber(Result(nova, (aresta,)))
    assert roteador.instantaneo().arestas == (aresta,)


def test_issue_216_a_vaga_volta_para_o_adaptador_antigo() -> None:
    politica = Politica()
    roteador = Roteador(
        alvo="alvo-1",
        adaptadores=[Adaptador("primaria", 1, limite=1), Adaptador("reserva", 2)],
        avaliador=politica,
        limite_de_acoes=5,
    )
    (acao,) = [a for a in roteador.iniciar([SITE]) if a.acao == "ler_site"]
    assert roteador.substituir(acao, indisponiveis=()) is not None
    aresta_nova = roteador._rotear(Clue(Node("dominio", "example.com.br"), "home"))
    assert [a.adaptador for a in aresta_nova] == ["primaria"]


def test_issue_216_ordem_por_custo_e_nome_e_so_quem_aceita_e_tem_a_capacidade() -> None:
    roteador, _, acao = montar(
        Adaptador("primaria", 1),
        Adaptador("zz", 2),
        Adaptador("bb", 2),
        Adaptador("outro_tipo", 1, accepts="cnpj"),
        Adaptador("outra_capacidade", 5, capacidade="ler_perfil"),
    )
    nova = roteador.substituir(acao, indisponiveis=())
    assert nova is not None and nova.adaptador == "bb"


def test_issue_216_o_adaptador_atual_nunca_e_candidato_e_sem_outro_nada_muda() -> None:
    roteador, politica, acao = montar(Adaptador("primaria", 1))
    antes = roteador.instantaneo()
    assert roteador.substituir(acao, indisponiveis=()) is None
    assert roteador.instantaneo() == antes
    assert len(politica.consultas) == 1


def test_issue_216_negacao_descarta_uma_vez_por_candidato_sem_barrar_a_original() -> (
    None
):
    roteador, politica, acao = montar(
        Adaptador("primaria", 1),
        Adaptador("negada_a", 2),
        Adaptador("negada_b", 3),
        negar=("negada_a", "negada_b"),
    )
    for _ in range(2):
        assert roteador.substituir(acao, indisponiveis=()) is None
    retrato = roteador.instantaneo()
    assert [d.motivo for d in retrato.descartes] == [Motivo.POLITICA_NEGADA] * 2
    assert retrato.acoes == (acao,) and retrato.completo
    assert [nome for nome, _ in politica.consultas] == [
        "primaria",
        "negada_a",
        "negada_b",
    ]
    assert roteador._negadas == set()
    roteador.receber(Result(acao, ()))  # a original segue válida


def test_issue_216_candidato_no_limite_e_pulado_sem_descarte() -> None:
    politica = Politica()
    roteador = Roteador(
        alvo="alvo-1",
        adaptadores=[
            Adaptador("primaria", 1),
            Adaptador("cheia", 2, limite=1),
            Adaptador("livre", 3),
        ],
        avaliador=politica,
        limite_de_acoes=5,
    )
    a, b = roteador.iniciar([SITE, Node("dominio", "example.com.br")])
    assert roteador.substituir(a, indisponiveis=("livre",)) is not None  # enche a cheia
    nova = roteador.substituir(b, indisponiveis=())
    assert nova is not None and nova.adaptador == "livre"
    assert roteador.instantaneo().descartes == ()
    assert roteador.instantaneo().completo


@pytest.mark.parametrize("indisponiveis", ["reserva", b"reserva", None, 3, (1,)])
def test_issue_216_indisponiveis_invalido_e_recusado_sem_efeito(
    indisponiveis: object,
) -> None:
    roteador, _, acao = montar(Adaptador("primaria", 1), Adaptador("reserva", 2))
    antes = roteador.instantaneo()
    with pytest.raises(PistaInvalida):
        roteador.substituir(acao, indisponiveis=indisponiveis)  # type: ignore[arg-type]
    assert roteador.instantaneo() == antes


def test_issue_216_so_action_pendente_pode_ser_trocada() -> None:
    roteador, _, acao = montar(Adaptador("primaria", 1), Adaptador("reserva", 2))
    with pytest.raises(ResultadoInvalido):
        roteador.substituir(
            Action(acao.acao, acao.recurso, acao.escopo, "reserva"), indisponiveis=()
        )
    with pytest.raises(ResultadoInvalido):
        roteador.substituir("acao", indisponiveis=())  # type: ignore[arg-type]
    roteador.receber(Result(acao, ()))
    antes = roteador.instantaneo()
    with pytest.raises(ResultadoInvalido):
        roteador.substituir(acao, indisponiveis=())
    assert roteador.instantaneo() == antes
