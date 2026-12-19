"""Logging JSON, contexto por contextvars e redação de segredos (EF.16, costura: logger/filtro)."""

import io
import json
import logging

import pytest

from raio_x.observabilidade import configurar_logging, contexto_log

CHAVE_ANTHROPIC = "sk-ant-ficticia-0123456789abcdef"
CHAVE_OPENAI = "sk-proj-ficticia-abcdef0123456789"
CHAVE_OPENROUTER = "sk-or-ficticia-9876543210fedcba"
CHAVE_OUTRA = "chave-ficticia-de-outro-provedor"
SEGREDOS = (CHAVE_ANTHROPIC, CHAVE_OPENAI, CHAVE_OPENROUTER, CHAVE_OUTRA)


@pytest.fixture
def saida_log(monkeypatch):
    """Instala o handler JSON em um buffer e remove ao final."""
    monkeypatch.delenv("SIFT_LOG_NIVEL", raising=False)
    fluxo = io.StringIO()
    logger = configurar_logging(fluxo=fluxo)
    yield fluxo
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
    logger.setLevel(logging.NOTSET)


def _linhas(fluxo: io.StringIO) -> list[dict]:
    return [json.loads(x) for x in fluxo.getvalue().splitlines() if x.strip()]


def test_linha_json_traz_ids_do_contexto_e_campos_extras(saida_log):
    log = logging.getLogger("sift.teste")
    with contexto_log(request_id="req-1", lote_id="lote-1", rodada_id="rod-1"):
        log.info("etapa_fim", extra={"etapa": "coleta", "duracao_s": 0.25})
    (linha,) = _linhas(saida_log)
    assert linha["evento"] == "etapa_fim"
    assert linha["nivel"] == "INFO"
    assert linha["logger"] == "sift.teste"
    assert linha["request_id"] == "req-1"
    assert linha["lote_id"] == "lote-1"
    assert linha["rodada_id"] == "rod-1"
    assert linha["etapa"] == "coleta"
    assert linha["duracao_s"] == 0.25
    assert linha["ts"].endswith("Z")


def test_ids_fora_do_contexto_saem_nulos_e_o_contexto_e_restaurado(saida_log):
    log = logging.getLogger("sift.teste")
    with contexto_log(rodada_id="rod-1"):
        with contexto_log(lote_id="lote-1"):
            log.info("interno")
        log.info("externo")
    log.info("fora")
    interno, externo, fora = _linhas(saida_log)
    assert (interno["rodada_id"], interno["lote_id"]) == ("rod-1", "lote-1")
    assert (externo["rodada_id"], externo["lote_id"]) == ("rod-1", None)
    assert (fora["rodada_id"], fora["lote_id"], fora["request_id"]) == (
        None,
        None,
        None,
    )


def test_nivel_vem_do_ambiente(monkeypatch):
    monkeypatch.setenv("SIFT_LOG_NIVEL", "WARNING")
    fluxo = io.StringIO()
    logger = configurar_logging(fluxo=fluxo)
    try:
        log = logging.getLogger("sift.teste")
        log.info("ignorado")
        log.warning("visivel")
    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
        logger.setLevel(logging.NOTSET)
    assert [x["evento"] for x in _linhas(fluxo)] == ["visivel"]


def test_configurar_duas_vezes_nao_duplica_linhas(saida_log):
    configurar_logging(fluxo=saida_log)
    logging.getLogger("sift.teste").info("uma_vez")
    assert len(_linhas(saida_log)) == 1


def test_segredos_do_ambiente_nunca_aparecem_no_log(saida_log, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", CHAVE_ANTHROPIC)
    monkeypatch.setenv("OPENAI_API_KEY", CHAVE_OPENAI)
    monkeypatch.setenv("OPENROUTER_API_KEY", CHAVE_OPENROUTER)
    monkeypatch.setenv("OUTRO_PROVEDOR_API_KEY", CHAVE_OUTRA)
    log = logging.getLogger("sift.teste")

    log.info(f"mensagem direta {CHAVE_ANTHROPIC}")
    log.info("com argumento %s e %s", CHAVE_OPENAI, {"k": CHAVE_OPENROUTER})
    log.info("campo extra", extra={"cabecalho": f"x-api-key: {CHAVE_OUTRA}"})
    try:
        raise RuntimeError(f"falha ao chamar com {CHAVE_ANTHROPIC}")
    except RuntimeError:
        log.exception("erro_provedor")

    bruto = saida_log.getvalue()
    assert len(_linhas(saida_log)) == 4
    for segredo in SEGREDOS:
        assert segredo not in bruto
    assert "RuntimeError" in bruto  # a exceção continua diagnosticável
    assert "[REDIGIDO]" in bruto


def test_formatos_de_chave_sao_redigidos_mesmo_sem_variavel_de_ambiente(saida_log):
    log = logging.getLogger("sift.teste")
    log.info("Authorization: Bearer abcdef0123456789tokenficticio")
    log.info("chave sk-ant-api03-ficticia-AAAAAAAAAAAAAAAA no texto")
    bruto = saida_log.getvalue()
    assert "abcdef0123456789tokenficticio" not in bruto
    assert "sk-ant-api03-ficticia-AAAAAAAAAAAAAAAA" not in bruto


def test_texto_comum_nao_e_alterado(saida_log, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", CHAVE_ANTHROPIC)
    logging.getLogger("sift.teste").info("coleta de https://example.com.br concluída")
    (linha,) = _linhas(saida_log)
    assert linha["evento"] == "coleta de https://example.com.br concluída"


@pytest.mark.parametrize("valor", ["xY4k9", "VALorInventado78"])
def test_redige_segredo_curto_ou_sem_formato_em_todos_os_campos(
    saida_log, monkeypatch, valor
):
    monkeypatch.setenv("OPENROUTER_API_KEY", valor)
    try:
        raise ValueError(f"falha {valor}")
    except ValueError:
        logging.getLogger("sift.teste").exception(
            "mensagem %s", valor, extra={"detalhe": valor}
        )
    (linha,) = _linhas(saida_log)
    assert linha["evento"] == "mensagem [REDIGIDO]"
    assert linha["detalhe"] == "[REDIGIDO]"
    assert "ValueError: falha [REDIGIDO]" in linha["excecao"]["traceback"]
    assert valor not in saida_log.getvalue()


def test_json_preserva_o_tipo_da_excecao_apos_redacao(saida_log):
    try:
        raise RuntimeError("falha")
    except RuntimeError:
        logging.getLogger("sift.teste").exception("erro")
    (linha,) = _linhas(saida_log)
    assert linha["excecao"]["tipo"] == "RuntimeError"
    assert "RuntimeError: falha" in linha["excecao"]["traceback"]


def test_redige_segredo_em_lista_e_em_chave_aninhada(saida_log, monkeypatch):
    valor = "vAl9tE"
    monkeypatch.setenv("OPENROUTER_API_KEY", valor)
    logging.getLogger("sift.teste").info("objeto", extra={"dados": [{valor: [valor]}]})
    (linha,) = _linhas(saida_log)
    assert linha["dados"] == [{"[REDIGIDO]": ["[REDIGIDO]"]}]
