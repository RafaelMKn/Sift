"""A porta `colocacoes` sobre o ranking gravado (#433)."""

from collections.abc import Callable, Mapping

from raio_x.empresas import Alvo
from raio_x.exportar.modelo import Colocacao
from raio_x.ranking import HistoricoDeRankings


def colocacoes_do_ranking(
    historico: HistoricoDeRankings,
) -> Callable[[str, str], Mapping[Alvo, Colocacao]]:
    """As posições do ranking vigente da oferta, com a qualificação em que cada uma se baseou.

    Incompleto não tem posição e fica fora. `versao` é a dos pesos.
    """

    def ler(workspace_id: str, oferta_id: str) -> Mapping[Alvo, Colocacao]:
        ranking = historico.vigente(workspace_id, oferta_id)
        if ranking is None:
            return {}
        return {
            x.unidade.alvo: Colocacao(
                ranking.ranking_id,
                x.posicao,
                ranking.resultado.politica.versao,
                ranking.qualificacoes[x.unidade.alvo],
            )
            for x in ranking.resultado.ordem
        }

    return ler
