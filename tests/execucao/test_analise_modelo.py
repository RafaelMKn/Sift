"""Leitura pública dos resultados da #374."""

import json

import pytest

from raio_x.evidencias import SituacaoDoSite
from raio_x.execucao.analise_modelo import (
    Analise,
    CodigoDaAnalise,
    Passo,
    ResultadoDaOferta,
    ResultadoDoPasso,
    id_da_analise,
)
from raio_x.oportunidades import EstadoDaOportunidade, MotivoDoEstado

pytestmark = pytest.mark.contrato


def test_identidade_e_leitura_da_analise():
    chave = id_da_analise("ws", "origem")
    assert chave.startswith("ana-") and len(chave) == 68
    assert chave == id_da_analise("ws", "origem")
    assert chave != id_da_analise("outro", "origem")
    assert chave != id_da_analise("ws", "outra")
    with pytest.raises(ValueError, match="investigação"):
        id_da_analise("ws", " ")
    oferta = ResultadoDaOferta(
        "ativa",
        EstadoDaOportunidade.PENDENTE,
        (MotivoDoEstado.SEM_HIPOTESE,),
        CodigoDaAnalise.SEM_IA,
    )
    dados = Analise(
        chave,
        "concluida",
        "resolvido",
        SituacaoDoSite.SEM_CNPJ,
        (ResultadoDoPasso(Passo.FIT),),
        (oferta,),
    )
    assert json.loads(json.dumps(dados.como_dict())) == {
        "investigation_run_id": chave,
        "estado": "concluida",
        "situacao_do_alvo": "resolvido",
        "situacao_do_site": "sem_cnpj",
        "passos": [{"passo": "avaliar_fit", "estado": "concluido", "codigo": None}],
        "ofertas": [
            {
                "oferta_id": "ativa",
                "estado": "pendente",
                "motivos": ["sem_hipotese"],
                "codigo_da_ia": "ia_nao_configurada",
            }
        ],
    }


@pytest.mark.parametrize("passo", list(Passo))
def test_destino_da_falha(passo):
    falha = ResultadoDoPasso.falha(passo)
    assert falha.estado == "falhou" and falha.codigo == f"{passo}_falhou"
    assert falha.encerra == (passo in (Passo.PREPARAR, Passo.OPORTUNIDADE))
    assert not ResultadoDoPasso(passo).encerra
