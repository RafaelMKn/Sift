"""#470: as grafias novas de CPF ocultam o endereço na página e no dossiê. Só dado sintético."""

import pytest
from base_sintetica import WS
from dossie_sintetico import Dossie
from test_empresas_endereco_claim import (
    afirmar_razao,
    cliente,
    conferir_oculto,
    ler_site,
    preparar,
    vedadas,
)

__all__ = ["cliente", "vedadas"]

pytestmark = pytest.mark.integracao

GRAFIAS = ["***.000.111-**", "xxx000111xx", "••• 000 111 ••"]


@pytest.mark.parametrize("grafia", GRAFIAS)
def test_issue_470_leitura_de_site_oculta_o_endereco(tmp_path, cliente, grafia):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    ler_site(saida, alvos["company"], f"Exemplo {grafia}")
    conferir_oculto(cliente, ids)


@pytest.mark.parametrize("grafia", GRAFIAS)
def test_issue_470_valor_original_oculta_o_endereco(tmp_path, cliente, grafia):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    afirmar_razao(
        saida, alvos["company"], valor=f"Exemplo {grafia}", sem_evidencia=True
    )
    conferir_oculto(cliente, ids)


@pytest.mark.parametrize("grafia", GRAFIAS)
def test_issue_470_correcao_oculta_o_endereco(tmp_path, cliente, grafia):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    claim = afirmar_razao(saida, alvos["company"], sem_evidencia=True)
    d = Dossie(saida, prefixo="v")
    try:
        d.evidencias.registrar_revisao(
            WS,
            claim,
            revisor="revisor sintetico",
            motivo="correcao sintetica",
            valor_corrigido=f"Exemplo {grafia}",
        )
    finally:
        d.fechar()
    conferir_oculto(cliente, ids)
