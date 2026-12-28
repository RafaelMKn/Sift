"""Comparação de frequências entre ganhos e perdidos para uma oferta."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from raio_x.empresas import Alvo

from .leitura import ErroHistorico, Historico, Registro, Resultado

type Atributos = Mapping[Alvo, Mapping[str, bool | None]]


@dataclass(frozen=True, slots=True)
class Contagem:
    apoiadores: tuple[Alvo, ...] = field(repr=False)
    ausentes: int
    desconhecidos: int

    @property
    def presentes(self) -> int:
        return len(self.apoiadores)

    @property
    def conhecidos(self) -> int:
        return self.presentes + self.ausentes


@dataclass(frozen=True, slots=True)
class Avaliacao:
    criterio: str = field(repr=False)
    ganhos: Contagem
    perdidos: Contagem
    aviso: Literal["insuficiente"] | None

    @property
    def _diferenca(self) -> int:
        # Sinal da diferença das proporções, sem arredondamento.
        return (
            self.ganhos.presentes * self.perdidos.conhecidos
            - self.perdidos.presentes * self.ganhos.conhecidos
        )

    @property
    def pode_ser_obrigatorio(self) -> bool:
        return self.aviso is None and self._diferenca > 0

    @property
    def pode_ser_impeditivo(self) -> bool:
        return self.aviso is None and self._diferenca < 0


@dataclass(frozen=True, slots=True)
class Amostra:
    workspace_id: str = field(repr=False)
    oferta: str | None = field(repr=False)
    ganhos: int
    perdidos: int
    aviso: Literal["insuficiente"] | None
    criterios: tuple[Avaliacao, ...]


def _contar(registros: list[Registro], atributos: Atributos, criterio: str) -> Contagem:
    apoiadores = []
    ausentes = desconhecidos = 0
    for registro in registros:
        valor = atributos.get(registro.alvo, {}).get(criterio)
        if valor is True:
            apoiadores.append(registro.alvo)
        elif valor is False:
            ausentes += 1
        elif valor is None:
            desconhecidos += 1
        else:
            raise ErroHistorico("atributo_invalido")
    return Contagem(tuple(apoiadores), ausentes, desconhecidos)


def _validar(
    atributos: Atributos,
    criterios: tuple[str, ...],
    minimo_amostra: int,
) -> None:
    if type(minimo_amostra) is not int or minimo_amostra < 1:
        raise ErroHistorico("minimo_invalido")
    if (
        not isinstance(criterios, tuple)
        or not criterios
        or any(not isinstance(c, str) or not c.strip() for c in criterios)
        or len(set(criterios)) != len(criterios)
    ):
        raise ErroHistorico("criterios_invalidos")
    if not isinstance(atributos, Mapping) or any(
        not isinstance(e, Alvo) or not isinstance(dados, Mapping)
        for e, dados in atributos.items()
    ):
        raise ErroHistorico("atributos_invalidos")


def aviso_de_amostra(total: int, minimo_amostra: int) -> Literal["insuficiente"] | None:
    return "insuficiente" if total < minimo_amostra else None


def avaliar_criterios(
    historico: Historico,
    atributos: Atributos,
    criterios: tuple[str, ...],
    *,
    workspace_id: str,
    minimo_amostra: int,
    oferta: str | None = None,
) -> Amostra:
    """Avalia uma oferta por vez. None seleciona as linhas sem oferta."""
    if not isinstance(historico, Historico):
        raise ErroHistorico("historico_nao_resolvido")
    if workspace_id != historico.workspace_id:
        raise ErroHistorico("workspace_divergente")
    _validar(atributos, criterios, minimo_amostra)
    registros = [r for r in historico.registros if r.oferta == oferta]
    ganhos = [r for r in registros if r.resultado == Resultado.GANHO]
    perdidos = [r for r in registros if r.resultado == Resultado.PERDIDO]
    avaliacoes = []
    for criterio in criterios:
        g = _contar(ganhos, atributos, criterio)
        p = _contar(perdidos, atributos, criterio)
        insuficiente = g.conhecidos + p.conhecidos < minimo_amostra or not (
            g.conhecidos and p.conhecidos
        )
        avaliacoes.append(
            Avaliacao(criterio, g, p, "insuficiente" if insuficiente else None)
        )
    return Amostra(
        historico.workspace_id,
        oferta,
        len(ganhos),
        len(perdidos),
        aviso_de_amostra(len(registros), minimo_amostra),
        tuple(avaliacoes),
    )
