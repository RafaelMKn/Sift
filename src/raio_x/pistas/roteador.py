"""Roteador determinístico de pistas (#150, parte 1 da #37).

O roteador é o único que decide a próxima Action. Adaptadores só recebem uma Action e
devolvem um Result; nenhum chama outro adaptador. A política entra por injeção
(`AvaliadorPolitica`): o roteador só emite Action aprovada. Sem rede, sem banco e sem
relógio, e a mesma entrada dá o mesmo grafo e a mesma ordem.
"""

from collections import Counter, deque
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from raio_x.empresas import IdentidadeInvalida, normalizar_cnpj
from raio_x.pistas.erros import ManifestoInvalido, PistaInvalida, ResultadoInvalido
from raio_x.pistas.manifesto import Manifesto
from raio_x.pistas.tipos import (
    ESCOPO_PADRAO,
    RELACOES_QUE_AMPLIAM,
    Action,
    Clue,
    Edge,
    Node,
    Origem,
    Result,
)


class Motivo(StrEnum):
    """Por que uma pista ou aresta não virou Action (ou não entrou no grafo)."""

    SEM_VINCULO = "sem_vinculo_com_alvo"
    IDENTIDADE_AMBIGUA = "identidade_ambigua"
    CNPJ_INVALIDO = "cnpj_invalido"
    DUPLICADA = "duplicada"
    SEM_ADAPTADOR = "sem_adaptador"
    POLITICA_NEGADA = "politica_negada"
    LIMITE_DO_ADAPTADOR = "limite_do_adaptador"
    LIMITE_DE_PASSOS = "limite_de_passos"


@dataclass(frozen=True, slots=True)
class Descarte:
    motivo: Motivo
    recurso: Node
    detalhe: str = ""


@dataclass(frozen=True, slots=True)
class Decisao:
    """Resposta do avaliador de política a uma Action candidata."""

    aprovada: bool
    motivo: str = ""


class AvaliadorPolitica(Protocol):
    """Ponto de extensão da política. O Policy Gate real é a #151; os testes usam um sintético.

    Recebe a Action candidata, o manifesto do adaptador de destino e a pista que a originou:
    `pista.semente` distingue o recurso informado com o alvo da pista descoberta, e
    `pista.origem` diz de qual adaptador, fonte e recurso a aresta saiu.
    """

    def avaliar(self, acao: Action, manifesto: Manifesto, pista: Clue) -> Decisao: ...


class Adaptador(Protocol):
    """Adaptador de fonte. Recebe só a Action: não enxerga o roteador nem outro adaptador."""

    @property
    def manifesto(self) -> Manifesto: ...

    def executar(self, acao: Action) -> Result: ...


@dataclass(frozen=True, slots=True)
class Roteamento:
    """Retrato da investigação. Tudo em ordem determinística (ver `docs/engenharia/pistas.md`)."""

    acoes: tuple[Action, ...]
    resultados: tuple[Result, ...]
    nos: tuple[Node, ...]
    arestas: tuple[Edge, ...]
    descartes: tuple[Descarte, ...]
    custo_total: int
    completo: bool


_LIMITES = (Motivo.LIMITE_DE_PASSOS, Motivo.LIMITE_DO_ADAPTADOR)


class Roteador:
    """Roteia as pistas de uma investigação do `alvo` (id opaco do alvo)."""

    def __init__(
        self,
        *,
        alvo: str,
        adaptadores: Iterable[Adaptador],
        avaliador: AvaliadorPolitica,
        limite_de_acoes: int,
    ) -> None:
        if not isinstance(alvo, str) or not alvo.strip():
            raise PistaInvalida("alvo é obrigatório.")
        if (
            isinstance(limite_de_acoes, bool)
            or not isinstance(limite_de_acoes, int)
            or limite_de_acoes < 1
        ):
            raise PistaInvalida(
                "limite_de_acoes deve ser um inteiro maior ou igual a 1."
            )
        self._alvo = alvo.strip()
        self._avaliador = avaliador
        self._limite = limite_de_acoes
        self._adaptadores = _indexar(adaptadores)
        self._por_tipo = _escolhas_por_tipo(
            [a.manifesto for a in self._adaptadores.values()]
        )
        self._iniciado = False
        self._nos: set[Node] = set()
        self._arestas: set[Edge] = set()
        self._acoes: list[Action] = []
        self._resultados: list[Result] = []
        self._descartes: list[Descarte] = []
        self._vistas: set[tuple[str, Node, str]] = set()  # tríades com Action aprovada
        self._negadas: set[tuple[tuple[str, Node, str], Origem | None]] = set()
        self._pendentes: dict[tuple[str, Node, str], Action] = {}
        self._pistas: dict[tuple[str, Node, str], Clue] = {}  # a que originou a Action
        self._negadas_na_troca: set[tuple[tuple[str, Node, str], str]] = set()
        self._contagem: Counter[str] = Counter()
        self._custo = 0

    # ------------------------------------------------------------------ interface
    def iniciar(self, sementes: Iterable[Node]) -> tuple[Action, ...]:
        """Registra os nós já ligados ao alvo e devolve as primeiras Actions aprovadas."""
        if self._iniciado:
            raise PistaInvalida("O roteador já foi iniciado.")
        nos = sorted({_no(s) for s in sementes})
        if not nos:
            raise PistaInvalida("Informe ao menos uma semente.")
        if not all(_cnpj_confere(no) for no in nos):
            raise PistaInvalida(
                "Semente cnpj com dígitos verificadores que não conferem."
            )
        self._iniciado = True
        self._nos.update(nos)
        novas: list[Action] = []
        for no in nos:
            novas.extend(self._rotear(Clue(no, ESCOPO_PADRAO)))
        return tuple(novas)

    def receber(self, resultado: Result) -> tuple[Action, ...]:
        """Absorve o Result de uma Action emitida e devolve as novas Actions aprovadas."""
        if not isinstance(resultado, Result):
            raise ResultadoInvalido("O adaptador devolveu algo que não é um Result.")
        acao = self._pendentes.get(resultado.acao.chave)
        if acao is None or acao != resultado.acao:
            raise ResultadoInvalido(
                "Result de uma Action que o roteador não emitiu ou que já foi respondida."
            )
        manifesto = self._adaptadores[acao.adaptador].manifesto
        for aresta in resultado.arestas:
            _conferir_aresta(aresta, acao, manifesto)
        del self._pendentes[acao.chave]
        arestas = tuple(sorted(resultado.arestas))
        self._resultados.append(Result(acao, arestas, resultado.falha))
        return tuple(self._absorver(resultado.arestas))

    def substituir(
        self, acao: Action, *, indisponiveis: Collection[str]
    ) -> Action | None:
        """Troca o adaptador de uma Action pendente por outro que a política também aprove.

        Candidatos: adaptadores fora de `indisponiveis` (nomes), que aceitam o tipo do recurso,
        declaram a capacidade e estão abaixo do próprio limite, em ordem de custo e nome; o atual
        nunca é candidato. Cada um passa pelo `AvaliadorPolitica` com a pista original. Devolve a
        Action nova, que ocupa o lugar da antiga, ou `None`, e então ela fica como estava.

        Só troque a Action que ainda não foi reservada no orçamento nem gravada no grafo: o
        roteador não enxerga nenhum dos dois.
        """
        if not isinstance(acao, Action) or self._pendentes.get(acao.chave) != acao:
            raise ResultadoInvalido(
                "Só uma Action pendente pode ter o adaptador trocado."
            )
        if isinstance(indisponiveis, str | bytes) or not (
            isinstance(indisponiveis, Collection)
            and all(isinstance(nome, str) for nome in indisponiveis)
        ):
            raise PistaInvalida("indisponiveis deve ser uma coleção de nomes.")
        chave = acao.chave
        pista = self._pistas[chave]
        atual = self._adaptadores[acao.adaptador].manifesto
        for manifesto in sorted(
            (a.manifesto for a in self._adaptadores.values()),
            key=lambda m: (m.custo, m.nome),
        ):
            nome = manifesto.nome
            if (
                nome == atual.nome
                or nome in indisponiveis
                or pista.recurso.tipo not in manifesto.accepts
                or acao.acao not in manifesto.capabilities
                # pulado sem `LIMITE_DO_ADAPTADOR`, que marcaria o roteamento como incompleto
                or self._contagem[nome] >= manifesto.limite
                or (chave, nome) in self._negadas_na_troca
            ):
                continue
            nova = Action(acao.acao, acao.recurso, acao.escopo, nome)
            decisao = self._avaliador.avaliar(nova, manifesto, pista)
            if not isinstance(decisao, Decisao):
                raise PistaInvalida(
                    "O avaliador de política deve devolver uma Decisao."
                )
            if not decisao.aprovada:
                self._negadas_na_troca.add((chave, nome))
                self._descartar(Motivo.POLITICA_NEGADA, pista.recurso, decisao.motivo)
                continue
            self._acoes[self._acoes.index(acao)] = nova
            self._pendentes[chave] = nova
            self._contagem[atual.nome] -= 1
            self._contagem[nome] += 1
            self._custo += manifesto.custo - atual.custo
            return nova
        return None

    def executar(self, sementes: Iterable[Node]) -> Roteamento:
        """Roda a investigação até a fila de Actions acabar ou um limite parar o roteamento."""
        fila = deque(self.iniciar(sementes))
        while fila:
            acao = fila.popleft()
            resultado = self._adaptadores[acao.adaptador].executar(acao)
            fila.extend(self.receber(resultado))
        return self.instantaneo()

    def instantaneo(self) -> Roteamento:
        return Roteamento(
            acoes=tuple(self._acoes),
            resultados=tuple(self._resultados),
            nos=tuple(sorted(self._nos)),
            arestas=tuple(sorted(self._arestas)),
            descartes=tuple(self._descartes),
            custo_total=self._custo,
            completo=not any(d.motivo in _LIMITES for d in self._descartes),
        )

    # ------------------------------------------------------------------ vínculo
    def _absorver(self, arestas: Iterable[Edge]) -> list[Action]:
        candidatas = [
            a
            for a in sorted(set(arestas))
            if not self._recusar_cnpj(a) and not self._recusar_identidade(a)
        ]
        novas: list[Action] = []
        while True:
            prontas = [a for a in candidatas if a.de in self._nos]
            if not prontas:
                break
            for aresta in prontas:
                candidatas.remove(aresta)
                novas.extend(self._aceitar(aresta))
        for aresta in candidatas:
            self._descartar(
                Motivo.SEM_VINCULO,
                aresta.para,
                "a origem da aresta não está no grafo do alvo",
            )
        return novas

    def _recusar_cnpj(self, aresta: Edge) -> bool:
        if _cnpj_confere(aresta.para):
            return False
        self._descartar(
            Motivo.CNPJ_INVALIDO,
            aresta.para,
            "os dígitos verificadores do CNPJ não conferem",
        )
        return True

    def _recusar_identidade(self, aresta: Edge) -> bool:
        if len(aresta.identidades) > 1:
            self._descartar(
                Motivo.IDENTIDADE_AMBIGUA, aresta.para, "resolve mais de um alvo"
            )
            return True
        if aresta.identidades and aresta.identidades[0] != self._alvo:
            self._descartar(Motivo.SEM_VINCULO, aresta.para, "resolve outro alvo")
            return True
        return False

    def _aceitar(self, aresta: Edge) -> list[Action]:
        self._arestas.add(aresta)
        self._nos.add(aresta.para)
        if aresta.relacao not in RELACOES_QUE_AMPLIAM:
            return []
        return self._rotear(Clue(aresta.para, aresta.escopo, aresta))

    # ------------------------------------------------------------------ roteamento
    def _rotear(self, pista: Clue) -> list[Action]:
        escolhas = self._por_tipo.get(pista.recurso.tipo, ())
        if not escolhas:
            self._descartar(Motivo.SEM_ADAPTADOR, pista.recurso, pista.recurso.tipo)
            return []
        emitidas = (self._tentar(c, m, pista) for c, m in escolhas)
        return [acao for acao in emitidas if acao is not None]

    def _tentar(
        self, capacidade: str, manifesto: Manifesto, pista: Clue
    ) -> Action | None:
        chave = (capacidade, pista.recurso, pista.escopo)
        motivo = self._barreira(chave, pista.origem, manifesto)
        if motivo is not None:
            self._descartar(motivo, pista.recurso, f"{capacidade}/{pista.escopo}")
            return None
        acao = Action(capacidade, pista.recurso, pista.escopo, manifesto.nome)
        decisao = self._avaliador.avaliar(acao, manifesto, pista)
        if not isinstance(decisao, Decisao):
            raise PistaInvalida("O avaliador de política deve devolver uma Decisao.")
        if not decisao.aprovada:
            self._negadas.add((chave, pista.origem))
            self._descartar(Motivo.POLITICA_NEGADA, pista.recurso, decisao.motivo)
            return None
        self._vistas.add(chave)
        self._acoes.append(acao)
        self._pendentes[chave] = acao
        self._pistas[chave] = pista
        self._contagem[manifesto.nome] += 1
        self._custo += manifesto.custo
        return acao

    def _barreira(
        self,
        chave: tuple[str, Node, str],
        origem: Origem | None,
        manifesto: Manifesto,
    ) -> Motivo | None:
        if chave in self._vistas or (chave, origem) in self._negadas:
            return Motivo.DUPLICADA
        if len(self._acoes) >= self._limite:
            return Motivo.LIMITE_DE_PASSOS
        if self._contagem[manifesto.nome] >= manifesto.limite:
            return Motivo.LIMITE_DO_ADAPTADOR
        return None

    def _descartar(self, motivo: Motivo, recurso: Node, detalhe: str = "") -> None:
        self._descartes.append(Descarte(motivo, recurso, detalhe))


# ---------------------------------------------------------------------- funções puras
def _no(valor: object) -> Node:
    if not isinstance(valor, Node):
        raise PistaInvalida("Toda semente deve ser um Node.")
    return valor


def _cnpj_confere(no: Node) -> bool:
    """Só o nó `cnpj` é conferido, pelos mesmos dígitos de `empresas.normalizar_cnpj`."""
    if no.tipo != "cnpj":
        return True
    try:
        normalizar_cnpj(no.valor)
    except IdentidadeInvalida:
        return False
    return True


def _indexar(adaptadores: Iterable[Adaptador]) -> dict[str, Adaptador]:
    indice: dict[str, Adaptador] = {}
    for adaptador in adaptadores:
        manifesto = adaptador.manifesto
        if not isinstance(manifesto, Manifesto):
            raise ManifestoInvalido("O adaptador não declara um Manifesto.")
        if manifesto.nome in indice:
            raise ManifestoInvalido("Dois adaptadores com o mesmo nome no manifesto.")
        indice[manifesto.nome] = adaptador
    if not indice:
        raise PistaInvalida("Informe ao menos um adaptador.")
    return indice


def _escolhas_por_tipo(
    manifestos: list[Manifesto],
) -> dict[str, tuple[tuple[str, Manifesto], ...]]:
    """Por tipo de nó, a melhor escolha por capacidade: menor custo, depois menor nome."""
    escolhas: dict[str, dict[str, Manifesto]] = {}
    for manifesto in sorted(manifestos, key=lambda m: (m.custo, m.nome)):
        for tipo in manifesto.accepts:
            por_capacidade = escolhas.setdefault(tipo, {})
            for capacidade in manifesto.capabilities:
                por_capacidade.setdefault(capacidade, manifesto)
    return {
        tipo: tuple(sorted(por_capacidade.items(), key=lambda par: par[0]))
        for tipo, por_capacidade in escolhas.items()
    }


def _conferir_aresta(aresta: Edge, acao: Action, manifesto: Manifesto) -> None:
    origem = aresta.origem
    if (origem.adaptador, origem.fonte, origem.recurso) != (
        acao.adaptador,
        manifesto.politica,
        acao.recurso,
    ):
        raise ResultadoInvalido(
            "A origem da aresta não é o adaptador, a fonte e o recurso da Action."
        )
    if aresta.para.tipo not in manifesto.emits:
        raise ResultadoInvalido(
            "A aresta emite um tipo de nó que o manifesto não declara."
        )
