"""Orçamento por dimensão com reserva que falha fechado (#196, parte 1 da #39).

Quatro dimensões: ações, tempo em milissegundos, bytes e tokens. O tempo e o volume entram
como valores medidos por quem chama; este módulo não lê relógio. O orçamento fica em memória e
é protegido por uma trava, então reservas concorrentes de várias threads nunca somam acima do
limite. Contrato completo: `docs/engenharia/orquestracao.md`.
"""

import threading
from dataclasses import dataclass, field

from raio_x.orquestracao.erros import (
    AdmissaoFechada,
    OrcamentoExcedido,
    OrquestracaoInvalida,
    ReservaInvalida,
)

DIMENSOES = ("acoes", "ms", "bytes", "tokens")


@dataclass(frozen=True, slots=True)
class Dimensoes:
    """Quantidade por dimensão: um limite, uma estimativa, um gasto ou um saldo."""

    acoes: int = 0
    ms: int = 0
    bytes: int = 0
    tokens: int = 0

    def __post_init__(self) -> None:
        for nome in DIMENSOES:
            valor = getattr(self, nome)
            if isinstance(valor, bool) or not isinstance(valor, int) or valor < 0:
                raise OrquestracaoInvalida(
                    f"{nome} deve ser um inteiro maior ou igual a 0."
                )

    def somar(self, outra: "Dimensoes") -> "Dimensoes":
        return Dimensoes(**{n: getattr(self, n) + getattr(outra, n) for n in DIMENSOES})

    def acima_de(self, limite: "Dimensoes") -> tuple[str, ...]:
        """Nomes das dimensões em que esta quantidade passa do limite."""
        return tuple(n for n in DIMENSOES if getattr(self, n) > getattr(limite, n))


@dataclass(frozen=True, slots=True)
class Violacao:
    """Gasto acima do reservado numa dimensão. Fecha a admissão de trabalho novo."""

    dimensao: str
    reservado: int
    gasto: int


@dataclass(frozen=True, slots=True)
class Reserva:
    """Direito de gastar até `estimativa`. Vale uma vez: confirmar ou liberar a consome."""

    numero: int
    estimativa: Dimensoes
    _dono: object = field(repr=False, compare=False)


class BudgetLedger:
    """Livro de orçamento. A soma do confirmado com o reservado não passa do limite.

    `reservar` recusa (falha fechado) quando alguma dimensão passaria do limite ou quando a
    admissão está fechada. Se um adaptador gasta mais do que reservou, `confirmar` registra a
    `Violacao` e fecha a admissão: o gasto real é contabilizado como foi, e nenhuma reserva nova
    é aceita.
    """

    def __init__(self, limites: Dimensoes) -> None:
        if not isinstance(limites, Dimensoes):
            raise OrquestracaoInvalida("limites deve ser um Dimensoes.")
        self._limites = limites
        self._trava = threading.Lock()
        self._confirmado = Dimensoes()
        self._reservado = Dimensoes()
        self._ativas: dict[int, Reserva] = {}
        self._violacoes: list[Violacao] = []
        self._proximo = 1

    # ------------------------------------------------------------------ leitura
    @property
    def limites(self) -> Dimensoes:
        return self._limites

    @property
    def confirmado(self) -> Dimensoes:
        with self._trava:
            return self._confirmado

    @property
    def reservado(self) -> Dimensoes:
        with self._trava:
            return self._reservado

    @property
    def violacoes(self) -> tuple[Violacao, ...]:
        with self._trava:
            return tuple(self._violacoes)

    @property
    def fechado(self) -> bool:
        """Verdadeiro depois de uma violação: não entra mais trabalho novo."""
        with self._trava:
            return bool(self._violacoes)

    # ------------------------------------------------------------------ operações
    def reservar(self, estimativa: Dimensoes) -> Reserva:
        """Reserva `estimativa` ou levanta `OrcamentoExcedido` / `AdmissaoFechada`."""
        if not isinstance(estimativa, Dimensoes):
            raise OrquestracaoInvalida("estimativa deve ser um Dimensoes.")
        with self._trava:
            if self._violacoes:
                raise AdmissaoFechada
            faltam = self._confirmado.somar(self._reservado).somar(estimativa)
            excedidas = faltam.acima_de(self._limites)
            if excedidas:
                raise OrcamentoExcedido(excedidas)
            reserva = Reserva(self._proximo, estimativa, self)
            self._proximo += 1
            self._ativas[reserva.numero] = reserva
            self._reservado = self._reservado.somar(estimativa)
            return reserva

    def confirmar(self, reserva: Reserva, gasto: Dimensoes) -> None:
        """Troca a reserva pelo gasto real. Gasto acima do reservado vira `Violacao`."""
        if not isinstance(gasto, Dimensoes):
            raise OrquestracaoInvalida("gasto deve ser um Dimensoes.")
        with self._trava:
            self._consumir(reserva)
            self._confirmado = self._confirmado.somar(gasto)
            for nome in gasto.acima_de(reserva.estimativa):
                self._violacoes.append(
                    Violacao(
                        nome,
                        getattr(reserva.estimativa, nome),
                        getattr(gasto, nome),
                    )
                )

    def liberar(self, reserva: Reserva) -> None:
        """Devolve a reserva sem gasto (a Action não chegou a rodar)."""
        with self._trava:
            self._consumir(reserva)

    def cabe(self, estimativa: Dimensoes) -> bool:
        """Diz se uma reserva de `estimativa` seria aceita agora, sem reservar."""
        with self._trava:
            if self._violacoes:
                return False
            total = self._confirmado.somar(self._reservado).somar(estimativa)
            return not total.acima_de(self._limites)

    # ------------------------------------------------------------------ interno
    def _consumir(self, reserva: Reserva) -> None:
        if (
            not isinstance(reserva, Reserva)
            or reserva._dono is not self
            or self._ativas.get(reserva.numero) is not reserva
        ):
            raise ReservaInvalida(
                "A reserva não é deste orçamento ou já foi confirmada ou liberada."
            )
        del self._ativas[reserva.numero]
        self._reservado = Dimensoes(
            **{
                n: getattr(self._reservado, n) - getattr(reserva.estimativa, n)
                for n in DIMENSOES
            }
        )
