"""Adaptador sintético de agregadores. Sem transporte ou ativação padrão."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import ClassVar

from raio_x.pistas import (
    ESCOPO_PADRAO,
    Action,
    Edge,
    EvidenciaRef,
    Manifesto,
    Node,
    Origem,
    PistaInvalida,
    Relacao,
    Result,
    ResultadoInvalido,
)


@dataclass(frozen=True, slots=True)
class Agregador:
    """Uma página vinculada ao alvo. O roteador autoriza a Action antes da leitura.

    O leitor entrega os destinos declarados. Uma fonte confiável separada fornece
    a referência permitida para o par exato de origem e destino institucional.
    """

    pagina: Node
    ler: Callable[[Node], Iterable[Node]]
    evidencia_permitida: Callable[[Origem, Node], EvidenciaRef | None]

    manifesto: ClassVar[Manifesto] = Manifesto(
        nome="leitor_agregador",
        accepts=("url_canonica",),
        emits=("dominio", "perfil_plataforma"),
        capabilities=("ler_links",),
        custo=1,
        limite=1,
        politica="Agregadores de links",
    )

    def __post_init__(self) -> None:
        if (
            not isinstance(self.pagina, Node)
            or self.pagina.tipo not in self.manifesto.accepts
        ):
            raise PistaInvalida("Página de agregador inválida.")
        if not callable(self.ler) or not callable(self.evidencia_permitida):
            raise PistaInvalida("Leitor e verificador de evidência são obrigatórios.")

    def executar(self, acao: Action) -> Result:
        if (
            not isinstance(acao, Action)
            or acao.adaptador != self.manifesto.nome
            or acao.acao not in self.manifesto.capabilities
            or acao.escopo != ESCOPO_PADRAO
            or acao.recurso != self.pagina
        ):
            raise PistaInvalida("Ação incompatível com a página vinculada.")

        origem = Origem(acao.adaptador, self.manifesto.politica, acao.recurso)
        try:
            arestas = self._ler_arestas(origem)
        except Exception:  # noqa: BLE001 — o erro do leitor pode conter a resposta bruta.
            arestas = None
        if arestas is None:
            # Fora do except para não anexar a resposta como contexto.
            raise ResultadoInvalido("Leitura de links inválida ou interrompida.")
        return Result(acao, arestas)

    def _ler_arestas(self, origem: Origem) -> tuple[Edge, ...]:
        arestas: set[Edge] = set()
        destinos = self.ler(self.pagina)
        if isinstance(destinos, (str, bytes, dict)):
            raise ResultadoInvalido("Sequência de links inválida.")
        for destino in destinos:
            if (
                not isinstance(destino, Node)
                or destino.tipo not in self.manifesto.emits
            ):
                raise ResultadoInvalido("Destino inválido.")
            referencia = self.evidencia_permitida(origem, destino)
            if referencia is None:
                raise ResultadoInvalido("Link sem evidência permitida.")
            arestas.add(
                Edge(Relacao.LINKS_TO, self.pagina, destino, origem, referencia)
            )
        return tuple(sorted(arestas))
