"""Heurística versionada e PriorityScheduler (#196, parte 1 da #39).

Cada Action aprovada e ainda não executada recebe uma pontuação: soma ponderada de quatro
componentes entre 0 e 1 (custo, novidade, utilidade e qualidade). Os pesos e os limites vêm de
`Heuristica.carregar(dados)`, nunca do código. A ordem é a pontuação, da maior para a menor, e o
desempate é a `Action.chave`: a mesma entrada dá sempre a mesma ordem. Sem relógio, sem sorteio
e sem rede.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from raio_x.orquestracao.configuracao import (
    conferir_campos,
    inteiro_positivo,
    nome_seguro,
    numero,
    secao,
)
from raio_x.orquestracao.erros import ConfiguracaoInvalida
from raio_x.orquestracao.lacunas import Capacidades, ClasseDeCampo, Lacuna
from raio_x.pistas import Action, Manifesto

_VERSAO = re.compile(r"[a-z0-9][a-z0-9._-]{0,31}")
_CASAS = 9
# Teto de cada peso e de cada ponto por classe. Com ele, a soma ponderada dos quatro componentes
# (cada um entre 0 e 1) e a soma dos pontos de todas as lacunas continuam finitas: sem estouro, sem
# infinito dividido por infinito e sem NaN que quebre o desempate pela chave.
MAXIMO_DE_PESO_OU_PONTO = 1_000_000.0


@dataclass(frozen=True, slots=True)
class Pesos:
    """Peso de cada componente da pontuação."""

    custo: float
    novidade: float
    utilidade: float
    qualidade: float

    def __post_init__(self) -> None:
        for nome in ("custo", "novidade", "utilidade", "qualidade"):
            numero(f"pesos.{nome}", getattr(self, nome), maximo=MAXIMO_DE_PESO_OU_PONTO)
        if not (self.custo or self.novidade or self.utilidade or self.qualidade):
            raise ConfiguracaoInvalida("pesos deve ter ao menos um peso maior que 0.")


@dataclass(frozen=True, slots=True)
class PontosPorClasse:
    """Quanto vale preencher uma lacuna de cada classe (base da utilidade)."""

    gate_impeditivo: float
    comercial: float
    opcional: float

    def __post_init__(self) -> None:
        for nome in ("gate_impeditivo", "comercial", "opcional"):
            numero(
                f"pontos_por_classe.{nome}",
                getattr(self, nome),
                maximo=MAXIMO_DE_PESO_OU_PONTO,
            )

    def de(self, classe: ClasseDeCampo) -> float:
        return {
            ClasseDeCampo.GATE_IMPEDITIVO: self.gate_impeditivo,
            ClasseDeCampo.COMERCIAL: self.comercial,
            ClasseDeCampo.OPCIONAL: self.opcional,
        }[classe]


@dataclass(frozen=True, slots=True)
class Heuristica:
    """Heurística versionada. `versao` aparece em todo retrato e em toda pontuação.

    - `custo_de_referencia`: custo do manifesto (inteiro) que zera o componente de custo.
    - `qualidade_padrao` e `qualidade_por_adaptador`: confiança de 0 a 1 em cada adaptador.
    """

    versao: str
    pesos: Pesos
    custo_de_referencia: int
    pontos: PontosPorClasse
    qualidade_padrao: float
    qualidade_por_adaptador: tuple[tuple[str, float], ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.versao, str) or not _VERSAO.fullmatch(self.versao):
            raise ConfiguracaoInvalida(
                "versao deve ter de 1 a 32 caracteres [a-z0-9._-], começando por letra ou número."
            )
        inteiro_positivo("limites.custo_de_referencia", self.custo_de_referencia)
        numero("qualidade.padrao", self.qualidade_padrao, maximo=1)
        pares = tuple(sorted(self.qualidade_por_adaptador))
        nomes = [n for n, _ in pares]
        if len(nomes) != len(set(nomes)) or not all(nome_seguro(n) for n in nomes):
            raise ConfiguracaoInvalida(
                "qualidade.por_adaptador tem adaptador repetido ou com nome inválido."
            )
        for nome, valor in pares:
            numero(f"qualidade.por_adaptador.{nome}", valor, maximo=1)
        object.__setattr__(self, "qualidade_por_adaptador", pares)

    @classmethod
    def carregar(cls, dados: Mapping[str, Any]) -> "Heuristica":
        """Carrega a heurística de um dicionário (por exemplo, lido de JSON).

        Campo ausente (inclusive `versao`), campo desconhecido, peso negativo ou fora de
        faixa levantam `ConfiguracaoInvalida`, com o nome do campo e sem o valor recebido.
        """
        dados = secao("heuristica", dados)
        conferir_campos(
            "heuristica",
            dados,
            ("versao", "pesos", "limites", "pontos_por_classe", "qualidade"),
        )
        pesos = secao("pesos", dados["pesos"])
        conferir_campos("pesos", pesos, ("custo", "novidade", "utilidade", "qualidade"))
        limites = secao("limites", dados["limites"])
        conferir_campos("limites", limites, ("custo_de_referencia",))
        pontos = secao("pontos_por_classe", dados["pontos_por_classe"])
        conferir_campos(
            "pontos_por_classe", pontos, ("gate_impeditivo", "comercial", "opcional")
        )
        qualidade = secao("qualidade", dados["qualidade"])
        conferir_campos("qualidade", qualidade, ("padrao", "por_adaptador"))
        por_adaptador = secao("qualidade.por_adaptador", qualidade["por_adaptador"])
        return cls(
            versao=dados["versao"],
            pesos=Pesos(
                **{
                    k: numero(f"pesos.{k}", v, maximo=MAXIMO_DE_PESO_OU_PONTO)
                    for k, v in pesos.items()
                },
            ),
            custo_de_referencia=limites["custo_de_referencia"],
            pontos=PontosPorClasse(
                **{
                    k: numero(
                        f"pontos_por_classe.{k}", v, maximo=MAXIMO_DE_PESO_OU_PONTO
                    )
                    for k, v in pontos.items()
                },
            ),
            qualidade_padrao=qualidade["padrao"],
            qualidade_por_adaptador=tuple(por_adaptador.items()),
        )

    def qualidade_de(self, adaptador: str) -> float:
        for nome, valor in self.qualidade_por_adaptador:
            if nome == adaptador:
                return valor
        return self.qualidade_padrao


@dataclass(frozen=True, slots=True)
class Pontuacao:
    """Pontuação de uma Action, com os quatro componentes e a versão da heurística."""

    acao: Action
    total: float
    custo: float
    novidade: float
    utilidade: float
    qualidade: float
    versao: str


class PriorityScheduler:
    """Ordena as Actions pendentes pela heurística; o desempate é `Action.chave`."""

    def __init__(self, heuristica: Heuristica, capacidades: Capacidades) -> None:
        self._heuristica = heuristica
        self._capacidades = capacidades

    @property
    def heuristica(self) -> Heuristica:
        return self._heuristica

    @property
    def versao(self) -> str:
        return self._heuristica.versao

    def pontuar(
        self,
        acao: Action,
        *,
        manifesto: Manifesto,
        lacunas: Iterable[Lacuna],
        usos: Mapping[str, int],
    ) -> Pontuacao:
        """Pontua uma Action. `usos` conta as Actions já executadas por adaptador."""
        h = self._heuristica
        custo = 1.0 - min(manifesto.custo / h.custo_de_referencia, 1.0)
        novidade = 1.0 / (1 + usos.get(acao.adaptador, 0))
        utilidade = self._utilidade(acao, tuple(lacunas))
        qualidade = h.qualidade_de(acao.adaptador)
        total = (
            h.pesos.custo * custo
            + h.pesos.novidade * novidade
            + h.pesos.utilidade * utilidade
            + h.pesos.qualidade * qualidade
        )
        return Pontuacao(
            acao,
            round(total, _CASAS),
            round(custo, _CASAS),
            round(novidade, _CASAS),
            round(utilidade, _CASAS),
            round(qualidade, _CASAS),
            h.versao,
        )

    def ordenar(
        self,
        acoes: Iterable[Action],
        *,
        manifestos: Mapping[str, Manifesto],
        lacunas: Iterable[Lacuna],
        usos: Mapping[str, int],
    ) -> tuple[Pontuacao, ...]:
        """Da maior pontuação para a menor; empate pela `Action.chave` crescente."""
        abertas = tuple(lacunas)
        pontuadas = [
            self.pontuar(
                a, manifesto=manifestos[a.adaptador], lacunas=abertas, usos=usos
            )
            for a in acoes
        ]
        return tuple(sorted(pontuadas, key=lambda p: (-p.total, p.acao.chave)))

    def _utilidade(self, acao: Action, lacunas: tuple[Lacuna, ...]) -> float:
        """Fração dos pontos das lacunas abertas que a capacidade da Action pode preencher."""
        pontos = self._heuristica.pontos
        total = sum(pontos.de(lacuna.classe) for lacuna in lacunas)
        if total <= 0:
            return 0.0
        preenche = self._capacidades.campos(acao.acao)
        ganho = sum(pontos.de(lac.classe) for lac in lacunas if lac.campo in preenche)
        return min(ganho / total, 1.0)
