"""Orçamento por dimensão com reserva que falha fechado (#196, parte 1 da #39; #215, parte 3a).

Quatro dimensões: ações, tempo em milissegundos, bytes e tokens. O tempo e o volume entram
como valores medidos por quem chama; este módulo não lê relógio. Sem armazenamento, o orçamento
fica em memória e é protegido por uma trava, então reservas concorrentes de várias threads nunca
somam acima do limite (parte 1, sem mudança). Com um `ArmazenamentoOrcamento` injetado (#215), o
estado fica no banco e cada operação é uma transação dele: processos diferentes compartilham o
mesmo orçamento, e a reserva pode ser vinculada ao lease de um WorkItem. Contrato completo:
`docs/engenharia/orquestracao.md`.
"""

import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from raio_x.orquestracao.configuracao import (
    conferir_campos,
    inteiro_positivo,
    numero,
    secao,
)
from raio_x.orquestracao.erros import (
    AdmissaoFechada,
    AguardandoVez,
    ConfiguracaoInvalida,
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


class ArmazenamentoOrcamento(Protocol):
    """A porta do orçamento persistido (#215); o adaptador SQLite é `raio_x.db.sqlite_orcamento`.

    Um armazenamento é de um orçamento (Workspace e id) e lê o relógio dele sob a trava de escrita.
    As dimensões vão como mapas com as quatro chaves de `DIMENSOES`. `reservar` decide e grava numa
    transação e devolve `situacao` (`reservada`, `sem_saldo`, `fechado` ou `aguardando_vez`),
    `reserva_id` e `dimensoes`. `vincular`, `confirmar` e `liberar` recusam, sem gravar nada, a reserva
    que já não vale (False ou None): confirmada, liberada, vencida ou com o lease perdido.
    """

    def abrir(self, limites: Mapping[str, int]) -> None: ...

    def reservar(
        self,
        dono: str,
        estimativa: Mapping[str, int],
        *,
        max_sem_admissao: int,
        validade_da_vez_s: float,
        validade_da_reserva_s: float,
    ) -> Mapping[str, Any]: ...

    def vincular(
        self,
        reserva_id: int,
        *,
        dono: str,
        work_item_id: str,
        dono_do_lease: str,
        tentativa: int,
    ) -> bool: ...

    def confirmar(
        self, reserva_id: int, *, dono: str, gasto: Mapping[str, int]
    ) -> Sequence[Mapping[str, Any]] | None: ...

    def liberar(self, reserva_id: int, *, dono: str) -> bool: ...

    def encerrar_vez(self, dono: str) -> None: ...

    def estado(self) -> Mapping[str, Any]: ...


@dataclass(frozen=True, slots=True)
class Compartilhamento:
    """Regras do orçamento compartilhado, de `calibracao.json` (`execucao_duravel.compartilhamento`).

    `max_passos_sem_admissao` é o N do rodízio: uma execução com demanda viva nunca espera mais que
    N admissões de outras. `validade_da_vez_s` é quanto vale a demanda sem ser renovada (um processo
    que morreu deixa de segurar a vez). `validade_da_reserva_s` é quanto vale a reserva antes de ser
    vinculada a um lease.
    """

    max_passos_sem_admissao: int
    validade_da_vez_s: float
    validade_da_reserva_s: float

    @classmethod
    def carregar(cls, dados: Mapping[str, Any]) -> "Compartilhamento":
        caminho = "compartilhamento"
        dados = secao(caminho, dados)
        campos = (
            "max_passos_sem_admissao",
            "validade_da_vez_s",
            "validade_da_reserva_s",
        )
        conferir_campos(caminho, dados, campos)
        return cls(
            inteiro_positivo(f"{caminho}.max_passos_sem_admissao", dados[campos[0]]),
            segundos(f"{caminho}.validade_da_vez_s", dados[campos[1]]),
            segundos(f"{caminho}.validade_da_reserva_s", dados[campos[2]]),
        )


LIMITE_DE_SEGUNDOS = 3600


def segundos(caminho: str, valor: object) -> float:
    """Segundos maiores que 0 e até `LIMITE_DE_SEGUNDOS` (o teto do lease da fila)."""
    convertido = numero(caminho, valor, maximo=LIMITE_DE_SEGUNDOS)
    if convertido <= 0:
        raise ConfiguracaoInvalida(
            f"{caminho} deve ser um número entre 0 e {LIMITE_DE_SEGUNDOS}, maior que 0."
        )
    return convertido


def _mapa(dimensoes: Dimensoes) -> dict[str, int]:
    return {n: getattr(dimensoes, n) for n in DIMENSOES}


def _dimensoes_lidas(valor: object) -> Dimensoes:
    """Dimensões que o armazenamento devolveu; fora do contrato é `OrquestracaoInvalida`."""
    if not isinstance(valor, Mapping) or set(valor) != set(DIMENSOES):
        raise OrquestracaoInvalida(
            "O armazenamento devolveu dimensões fora do contrato."
        )
    return Dimensoes(**{n: valor[n] for n in DIMENSOES})


def _numero_da_reserva(valor: object) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 1:
        raise OrquestracaoInvalida(
            "O armazenamento devolveu uma reserva sem número válido."
        )
    return valor


def _excedidas(valor: object) -> tuple[str, ...]:
    if (
        isinstance(valor, str)
        or not isinstance(valor, Sequence)
        or not valor
        or not all(nome in DIMENSOES for nome in valor)
    ):
        raise OrquestracaoInvalida(
            "O armazenamento devolveu dimensões fora do contrato."
        )
    return tuple(str(nome) for nome in valor)


class _LivroPersistido:
    """O lado persistido do `BudgetLedger`: traduz as respostas da porta em reservas e recusas."""

    def __init__(
        self,
        armazenamento: ArmazenamentoOrcamento,
        limites: Dimensoes,
        dono: object,
        compartilhamento: object,
    ) -> None:
        if not isinstance(dono, str) or not 1 <= len(dono) <= 200:
            raise OrquestracaoInvalida("dono deve ser um texto de 1 a 200 caracteres.")
        if not isinstance(compartilhamento, Compartilhamento):
            raise OrquestracaoInvalida("compartilhamento deve ser um Compartilhamento.")
        self.arm = armazenamento
        self.dono = dono
        self.regras = compartilhamento
        armazenamento.abrir(_mapa(limites))

    def reservar(self, estimativa: Dimensoes) -> int:
        resposta = self.arm.reservar(
            self.dono,
            _mapa(estimativa),
            max_sem_admissao=self.regras.max_passos_sem_admissao,
            validade_da_vez_s=self.regras.validade_da_vez_s,
            validade_da_reserva_s=self.regras.validade_da_reserva_s,
        )
        situacao = resposta.get("situacao") if isinstance(resposta, Mapping) else None
        if situacao == "reservada":
            return _numero_da_reserva(resposta.get("reserva_id"))
        if situacao == "aguardando_vez":
            raise AguardandoVez
        if situacao == "fechado":
            raise AdmissaoFechada
        if situacao == "sem_saldo":
            raise OrcamentoExcedido(_excedidas(resposta.get("dimensoes")))
        raise OrquestracaoInvalida(
            "O armazenamento devolveu uma situação desconhecida."
        )

    def estado(self) -> Mapping[str, Any]:
        lido = self.arm.estado()
        if not isinstance(lido, Mapping):
            raise OrquestracaoInvalida(
                "O armazenamento devolveu um estado fora do contrato."
            )
        return lido

    def violacoes(self) -> tuple[Violacao, ...]:
        lidas = self.estado().get("violacoes")
        if isinstance(lidas, str) or not isinstance(lidas, Sequence):
            raise OrquestracaoInvalida(
                "O armazenamento devolveu violações fora do contrato."
            )
        try:
            return tuple(
                Violacao(str(v["dimensao"]), int(v["reservado"]), int(v["gasto"]))
                for v in lidas
            )
        except (KeyError, TypeError, ValueError):
            raise OrquestracaoInvalida(
                "O armazenamento devolveu violações fora do contrato."
            ) from None


class BudgetLedger:
    """Livro de orçamento. A soma do confirmado com o reservado não passa do limite.

    `reservar` recusa (falha fechado) quando alguma dimensão passaria do limite ou quando a
    admissão está fechada. Se um adaptador gasta mais do que reservou, `confirmar` registra a
    `Violacao` e fecha a admissão: o gasto real é contabilizado como foi, e nenhuma reserva nova
    é aceita.

    Com `armazenamento` (#215), o livro é a visão de um `dono` (a InvestigationRun) sobre um
    orçamento compartilhado: o estado é o do banco, a reserva entra no rodízio entre donos
    (`AguardandoVez` quando outro dono espera há `max_passos_sem_admissao` admissões) e pode ser
    vinculada ao lease de um WorkItem (`vincular`). `dono` e `compartilhamento` só valem com
    `armazenamento` e, com ele, são obrigatórios.
    """

    def __init__(
        self,
        limites: Dimensoes,
        *,
        armazenamento: ArmazenamentoOrcamento | None = None,
        dono: str | None = None,
        compartilhamento: Compartilhamento | None = None,
    ) -> None:
        if not isinstance(limites, Dimensoes):
            raise OrquestracaoInvalida("limites deve ser um Dimensoes.")
        if armazenamento is None and (dono is not None or compartilhamento is not None):
            raise OrquestracaoInvalida(
                "dono e compartilhamento só valem com um armazenamento."
            )
        self._limites = limites
        self._trava = threading.Lock()
        self._confirmado = Dimensoes()
        self._reservado = Dimensoes()
        self._ativas: dict[int, Reserva] = {}
        self._violacoes: list[Violacao] = []
        self._proximo = 1
        self._livro = (
            None
            if armazenamento is None
            else _LivroPersistido(armazenamento, limites, dono, compartilhamento)
        )

    # ------------------------------------------------------------------ leitura
    @property
    def limites(self) -> Dimensoes:
        return self._limites

    @property
    def dono(self) -> str | None:
        """O dono no orçamento compartilhado; `None` no livro em memória."""
        return None if self._livro is None else self._livro.dono

    @property
    def confirmado(self) -> Dimensoes:
        if self._livro is not None:
            return _dimensoes_lidas(self._livro.estado().get("confirmado"))
        with self._trava:
            return self._confirmado

    @property
    def reservado(self) -> Dimensoes:
        if self._livro is not None:
            return _dimensoes_lidas(self._livro.estado().get("reservado"))
        with self._trava:
            return self._reservado

    @property
    def violacoes(self) -> tuple[Violacao, ...]:
        if self._livro is not None:
            return self._livro.violacoes()
        with self._trava:
            return tuple(self._violacoes)

    @property
    def fechado(self) -> bool:
        """Verdadeiro depois de uma violação: não entra mais trabalho novo."""
        if self._livro is not None:
            return bool(self._livro.violacoes())
        with self._trava:
            return bool(self._violacoes)

    # ------------------------------------------------------------------ operações
    def reservar(self, estimativa: Dimensoes) -> Reserva:
        """Reserva `estimativa` ou levanta `OrcamentoExcedido` / `AdmissaoFechada`.

        No livro compartilhado, também `AguardandoVez`: nada foi reservado e o pedido vale de novo
        depois.
        """
        if not isinstance(estimativa, Dimensoes):
            raise OrquestracaoInvalida("estimativa deve ser um Dimensoes.")
        if self._livro is not None:
            reserva = Reserva(self._livro.reservar(estimativa), estimativa, self)
            with self._trava:
                self._ativas[reserva.numero] = reserva
            return reserva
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
        if self._livro is not None:
            livro = self._livro
            self._persistir(
                reserva,
                lambda: (
                    livro.arm.confirmar(
                        reserva.numero, dono=livro.dono, gasto=_mapa(gasto)
                    )
                    is not None
                ),
            )
            return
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
        if self._livro is not None:
            livro = self._livro
            self._persistir(
                reserva, lambda: livro.arm.liberar(reserva.numero, dono=livro.dono)
            )
            return
        with self._trava:
            self._consumir(reserva)

    def vincular(
        self, reserva: Reserva, *, work_item_id: str, dono_do_lease: str, tentativa: int
    ) -> None:
        """Liga a reserva ao lease de um WorkItem da execução dona (só no livro compartilhado).

        Depois disso a reserva vale enquanto o lease vale: vencido o lease, ou falhado o item, ela
        deixa de contar e não pode mais ser confirmada. Reserva que já não vale, ou item que não é
        da execução ou não está com este lease, é `ReservaInvalida`, sem gravar nada.
        """
        livro = self._exigir_livro()
        with self._trava:
            self._conferir(reserva)
        if not livro.arm.vincular(
            reserva.numero,
            dono=livro.dono,
            work_item_id=work_item_id,
            dono_do_lease=dono_do_lease,
            tentativa=tentativa,
        ):
            raise ReservaInvalida(
                "A reserva não vale mais ou o item não está com este lease; nada foi gravado."
            )

    def encerrar(self) -> None:
        """Tira o dono do rodízio do orçamento compartilhado. No livro em memória, não faz nada."""
        if self._livro is not None:
            self._livro.arm.encerrar_vez(self._livro.dono)

    def cabe(self, estimativa: Dimensoes) -> bool:
        """Diz se uma reserva de `estimativa` seria aceita agora, sem reservar (nem pedir a vez)."""
        if self._livro is not None:
            if self.fechado:
                return False
            total = self.confirmado.somar(self.reservado).somar(estimativa)
            return not total.acima_de(self._limites)
        with self._trava:
            if self._violacoes:
                return False
            total = self._confirmado.somar(self._reservado).somar(estimativa)
            return not total.acima_de(self._limites)

    # ------------------------------------------------------------------ interno
    def _exigir_livro(self) -> _LivroPersistido:
        if self._livro is None:
            raise OrquestracaoInvalida("Só o orçamento compartilhado vincula reservas.")
        return self._livro

    def _persistir(self, reserva: Reserva, operacao: Callable[[], bool]) -> None:
        """Confirma ou libera no banco. A reserva sai do livro mesmo quando o banco já não a tinha."""
        with self._trava:
            self._conferir(reserva)
        aceita = operacao()
        with self._trava:
            self._ativas.pop(reserva.numero, None)
        if not aceita:
            raise ReservaInvalida(
                "A reserva não vale mais: o lease venceu, o item falhou ou ela já foi usada."
            )

    def _conferir(self, reserva: Reserva) -> None:
        if (
            not isinstance(reserva, Reserva)
            or reserva._dono is not self
            or self._ativas.get(reserva.numero) is not reserva
        ):
            raise ReservaInvalida(
                "A reserva não é deste orçamento ou já foi confirmada ou liberada."
            )

    def _consumir(self, reserva: Reserva) -> None:
        self._conferir(reserva)
        del self._ativas[reserva.numero]
        self._reservado = Dimensoes(
            **{
                n: getattr(self._reservado, n) - getattr(reserva.estimativa, n)
                for n in DIMENSOES
            }
        )
