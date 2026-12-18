"""Carimbo de rodada no resultado.json (ADR 0003): o importador reconhece reimportações pelo rodada_id."""

import uuid

import raio_x
from raio_x.arquivos import ler_json_resultado
from raio_x.pipeline import verificar_pasta
from test_pipeline import VerificadorFalso, coletar_um


def _registros(saida):
    return ler_json_resultado(saida / "resultado.json")


def test_coleta_carimba_a_mesma_rodada_em_todos_os_registros(tmp_path):
    reg = _registros(coletar_um(tmp_path))[0]
    rodada = reg["rodada"]
    uuid.UUID(rodada["rodada_id"])
    assert rodada["iniciada_em"].endswith("+00:00")
    assert rodada["versao_codigo"] == raio_x.__version__


def test_verificacao_preserva_a_rodada_da_coleta_e_registra_o_modelo(tmp_path):
    saida = coletar_um(tmp_path)
    rodada_coleta = _registros(saida)[0]["rodada"]
    verificar_pasta(saida, VerificadorFalso())
    rodada = _registros(saida)[0]["rodada"]
    assert rodada["rodada_id"] == rodada_coleta["rodada_id"]
    assert rodada["modelo_verificacao"] == "claude-haiku-5-5"
