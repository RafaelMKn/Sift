"""#475 pelo caminho da web: a afirmação gravada da razão social não guarda o trecho."""

import json

import pytest
from base_sintetica import AGORA, WS
from dossie_sintetico import Dossie
from test_catalogo_rfb_cpf_475 import LISTA
from test_empresas_endereco_claim import preparar

from raio_x.claims_site import registrar
from raio_x.site.extracao import extrair

pytestmark = pytest.mark.integracao

PAGINA = "https://example.com/quem-somos"


def _razoes_gravadas(saida, razao: str) -> list[str]:
    """Lê uma página pelo caminho do produto e devolve a razão social gravada."""
    no = {"@type": "Organization", "name": "Marca Exemplo", "legalName": razao}
    html = (
        "<html><head><title>Exemplo</title>"
        f'<script type="application/ld+json">{json.dumps(no)}</script></head>'
        "<body></body></html>"
    )
    _, alvos = preparar(saida)
    d = Dossie(saida, WS, prefixo="w475")
    try:
        recurso = d.empresas.registrar_recurso(WS, "dominio", "example.com").entidade
        ocorrencia = d.observacoes.registrar_ocorrencia(
            WS,
            recurso,
            fonte="site",
            referencia_de_origem=PAGINA,
            execucao=d.investigacao(),
            politica_fonte="politica-do-site",
        ).entidade
        snapshot = d.observacoes.registrar_snapshot(
            WS, ocorrencia, html.encode(), capturado_em=AGORA
        ).entidade
        resultado = registrar(
            WS,
            extrair(PAGINA, html),
            alvos["company"],
            snapshot=snapshot,
            ocorrencia=ocorrencia,
            recurso=recurso,
            evidencias=d.evidencias,
            observacoes=d.observacoes,
            empresas=d.empresas,
            fonte_restrita=lambda _: False,
        )
        return [
            d.evidencias.valor_vigente(WS, r.claim_id)
            for r in resultado.registradas
            if r.campo == "razao_social"
        ]
    finally:
        d.fechar()


# Valor com marcação HTML não vira afirmação: não há o que gravar.
SEM_MARCACAO = [par for par in LISTA if "<" not in par[0]]


@pytest.mark.parametrize(("entrada", "esperado"), SEM_MARCACAO)
def test_issue_475_afirmacao_gravada_sem_o_trecho(tmp_path, entrada, esperado):
    gravadas = _razoes_gravadas(tmp_path / "saida", f"Exemplo {entrada}")
    assert gravadas == [" ".join(f"Exemplo {esperado}".split())]


def test_issue_475_valor_com_marcacao_nao_vira_afirmacao(tmp_path):
    ((entrada, _),) = [par for par in LISTA if "<" in par[0]]
    assert _razoes_gravadas(tmp_path / "saida", f"Exemplo {entrada}") == []
