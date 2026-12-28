"""Tipos do histórico de ganhos e perdidos guardado (#543).

Puro: a borda HTTP importa daqui sem levar banco nem catálogo. A ordem dos campos é a ordem do
JSON das rotas. Contrato: `docs/engenharia/icp-historico.md`.
"""

from dataclasses import dataclass
from typing import Literal, Protocol

from raio_x.erros import ErroSift
from raio_x.execucao.proposta_icp_modelo import PropostaPedida, SituacaoDaProposta

MotivoSemRanking = Literal[
    "sem_oferta",
    "oferta_fora_do_portfolio",
    "sem_ranking",
    "ranking_de_outra_versao",
]


class RecusaDoHistorico(ErroSift, ValueError):
    """Pedido recusado. Leva o código e, no CSV, a linha; nunca o valor recebido."""

    def __init__(self, codigo: str, linha: int | None = None) -> None:
        super().__init__(codigo)
        self.codigo = codigo
        self.linha = linha


@dataclass(frozen=True, slots=True)
class OfertaDoHistorico:
    oferta: str | None
    ganhos: int
    perdidos: int
    aviso: Literal["insuficiente"] | None


@dataclass(frozen=True, slots=True)
class DescarteAgrupado:
    codigo: str
    quantidade: int
    linhas: tuple[int, ...]
    """Os primeiros números de linha, até 50."""


@dataclass(frozen=True, slots=True)
class HistoricoGuardado:
    id: str
    criado_em: str
    total: int
    aceitos: int
    ofertas: tuple[OfertaDoHistorico, ...]
    descartes: tuple[DescarteAgrupado, ...]


@dataclass(frozen=True, slots=True)
class ParametrosDaTela:
    versao: str
    hipotese: bool
    minimo_amostra: int
    topo: int
    maximo_de_linhas: int
    limite_de_tokens: int


@dataclass(frozen=True, slots=True)
class SituacaoDoHistorico:
    historico: HistoricoGuardado | None
    parametros: ParametrosDaTela
    catalogo_ligado: bool
    ia_configurada: bool


@dataclass(frozen=True, slots=True)
class GrupoDoTeste:
    total: int
    passam: int
    barrados: int
    sem_dado: int
    com_posicao: int | None
    no_topo: int | None


@dataclass(frozen=True, slots=True)
class RankingDoTeste:
    id: str
    criado_em: str
    pesos_versao: int


@dataclass(frozen=True, slots=True)
class TesteDoHistorico:
    historico_id: str
    oferta: str | None
    icp_versao: int
    parametros_versao: str
    versao_catalogo: str | None
    ranking: RankingDoTeste | None
    motivo_sem_ranking: MotivoSemRanking | None
    topo: int
    aviso: Literal["insuficiente"] | None
    ganhos: GrupoDoTeste
    perdidos: GrupoDoTeste


class ServicoDoHistorico(Protocol):
    def ler(self) -> SituacaoDoHistorico: ...

    def enviar(self, conteudo: bytes, substitui: str | None) -> SituacaoDoHistorico: ...

    def remover(self, historico_id: str) -> None: ...

    def testar(self, versao: int, oferta: str | None) -> TesteDoHistorico: ...

    def ler_proposta(self, oferta: str | None) -> SituacaoDaProposta: ...

    def propor(self, oferta: str | None, limite_de_tokens: int) -> PropostaPedida: ...
