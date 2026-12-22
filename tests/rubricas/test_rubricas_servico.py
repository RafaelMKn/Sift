"""O motor sobre as situações que o serviço de evidências devolve de verdade (#252)."""

from datetime import UTC, datetime, timedelta

from raio_x.empresas import Alvo
from raio_x.evidencias import (
    ArmazenamentoEmMemoria,
    Dimensao,
    Natureza,
    ServicoEvidencias,
)
from raio_x.rubricas import MotivoSemCobertura, SituacaoDoEixo, avaliar_cobertura


class _SemObservacoes:
    def obter_observacao(self, workspace_id: str, observation_id: str) -> None:
        return None


def test_claim_sem_evidencia_no_servico_nao_cobre() -> None:
    servico = ServicoEvidencias(
        ArmazenamentoEmMemoria(),
        _SemObservacoes(),  # type: ignore[arg-type]
        fonte_restrita=lambda _: False,
        agora=lambda: datetime(2026, 1, 2, tzinfo=UTC),
    )
    claim = servico.registrar_claim(
        "ws-sintetico",
        alvo=Alvo("company", "empresa-sintetica"),
        campo="telefone",
        valor="+55 11 0000-0000",
        dimensao=Dimensao.COMERCIAL,
        natureza=Natureza.FATO,
    ).entidade
    situacao = servico.situacao(
        "ws-sintetico", claim.claim_id, prazo=timedelta(days=30)
    )
    resultado = avaliar_cobertura("outro", [situacao])
    canais = next(
        e for g in resultado.grupos for e in g.eixos if e.nome == "canais_de_contato"
    )
    assert canais.situacao is SituacaoDoEixo.DESCONHECIDO
    assert canais.claims[0].motivo is MotivoSemCobertura.DESCONHECIDO
