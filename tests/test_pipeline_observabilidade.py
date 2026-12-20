"""EF.16: uma rodada sobre fixture (coleta fixture + provedor falso) deixa rastro JSON e métricas.

Costuras: pipeline (coletar_csv -> verificar_pasta com a API da Anthropic falsa) e
GET /api/status via TestClient. Os valores esperados de custo vêm da conta feita à mão
sobre a tabela de preços do teste, não de uma recomputação do código.
"""

import io
import json
import logging
import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from raio_x.arquivos import ler_json_resultado
from raio_x.pipeline import coletar_csv, verificar_pasta
from raio_x.observabilidade import configurar_logging, rodada_medida
from raio_x.provedores_ia import executar_estruturado
from raio_x.web.app import criar_app

from test_analise import resposta_llm
from test_pipeline import TEXTO_LOJA, buscador, escrever_csv, ok, veredito

CHAVE = "sk-ant-ficticia-observabilidade-0001"
URL = "https://example.com.br/"
ETAPAS = {"guardrails_url", "coleta", "verificacao", "analise"}
NUCLEO_VEREDITO = (
    "tipo_negocio",
    "identidade",
    "conteudo_hostil",
    "consistencia",
    "dimensoes",
)


class AnthropicFalso:
    """Substitui `anthropic.Anthropic`: 1ª chamada = verificação, 2ª = análise."""

    uso: list[SimpleNamespace | None] = []
    chamadas = 0

    def __init__(self, **_: object) -> None:
        pass

    def __enter__(self) -> "AnthropicFalso":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    @property
    def messages(self) -> SimpleNamespace:
        return SimpleNamespace(create=self._criar)

    def _criar(self, **_: object) -> SimpleNamespace:
        n = type(self).chamadas
        type(self).chamadas += 1
        v = veredito()
        corpo = {k: v[k] for k in NUCLEO_VEREDITO} if n == 0 else resposta_llm()
        return SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text=json.dumps(corpo))],
            usage=type(self).uso[n],
        )


def _uso(entrada: int, saida: int) -> SimpleNamespace:
    return SimpleNamespace(input_tokens=entrada, output_tokens=saida)


@pytest.fixture
def ambiente(monkeypatch, tmp_path):
    monkeypatch.setattr("raio_x.provedores_ia.load_dotenv", lambda: None)
    monkeypatch.setattr("raio_x.provedores_ia.Anthropic", AnthropicFalso)
    monkeypatch.setenv("ANTHROPIC_API_KEY", CHAVE)
    monkeypatch.delenv("SIFT_PRECOS_IA_ARQUIVO", raising=False)
    monkeypatch.delenv("SIFT_LOG_NIVEL", raising=False)
    AnthropicFalso.chamadas = 0
    AnthropicFalso.uso = [_uso(1000, 200), _uso(2000, 300)]
    fluxo = io.StringIO()
    logger = configurar_logging(fluxo=fluxo)
    yield SimpleNamespace(tmp=tmp_path, log=fluxo, saida=tmp_path / "saida")
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
    logger.setLevel(logging.NOTSET)


def _precos(tmp_path, monkeypatch):
    arquivo = tmp_path / "precos.json"
    arquivo.write_text(
        json.dumps(
            {
                "anthropic/claude-haiku-5-5": {
                    "entrada_por_mtok_usd": 1.0,
                    "saida_por_mtok_usd": 5.0,
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("SIFT_PRECOS_IA_ARQUIVO", str(arquivo))


def _rodar(env):
    csv = escrever_csv(env.tmp, [(1, URL)])
    coletar_csv(csv, env.saida, buscador({URL: ok(URL)}))
    verificar_pasta(env.saida)
    registros = ler_json_resultado(env.saida / "resultado.json")
    return registros[0]["rodada"]["rodada_id"]


def _linhas(env):
    return [json.loads(x) for x in env.log.getvalue().splitlines() if x.strip()]


def _metricas(env):
    return json.loads((env.saida / "metricas_rodada.json").read_text(encoding="utf-8"))


def test_rodada_sobre_fixture_deixa_linhas_json_com_rodada_id_em_todas_as_etapas(
    ambiente,
):
    rodada_id = _rodar(ambiente)
    linhas = _linhas(ambiente)
    assert linhas
    assert {x["rodada_id"] for x in linhas} == {rodada_id}
    fins = {x["etapa"] for x in linhas if x["evento"] == "etapa_fim"}
    assert fins == ETAPAS
    assert {x["evento"] for x in linhas} >= {
        "rodada_inicio",
        "rodada_fim",
        "chamada_ia",
    }
    assert CHAVE not in ambiente.log.getvalue()


def test_chamadas_de_ia_registram_tokens_e_custo_pela_tabela_configurada(
    ambiente, monkeypatch
):
    _precos(ambiente.tmp, monkeypatch)
    _rodar(ambiente)
    chamadas = [x for x in _linhas(ambiente) if x["evento"] == "chamada_ia"]
    assert [(c["etapa"], c["tokens_entrada"], c["tokens_saida"]) for c in chamadas] == [
        ("verificacao", 1000, 200),
        ("analise", 2000, 300),
    ]
    assert [c["custo_estimado_usd"] for c in chamadas] == [
        pytest.approx(0.002),
        pytest.approx(0.0035),
    ]
    assert {(c["provedor"], c["modelo"], c["ok"]) for c in chamadas} == {
        ("anthropic", "claude-haiku-5-5", True)
    }


def test_metricas_da_rodada_somam_etapas_ia_paginas_bytes_e_rss(ambiente, monkeypatch):
    _precos(ambiente.tmp, monkeypatch)
    rodada_id = _rodar(ambiente)
    m = _metricas(ambiente)
    assert m["rodada_id"] == rodada_id
    assert set(m["etapas"]) == ETAPAS
    for etapa in m["etapas"].values():
        assert etapa["execucoes"] == 1
        assert isinstance(etapa["duracao_s"], float) and etapa["duracao_s"] >= 0
    assert m["ia"]["chamadas"] == 2
    assert (m["ia"]["tokens_entrada"], m["ia"]["tokens_saida"]) == (3000, 500)
    assert m["ia"]["custo_estimado_usd"] == pytest.approx(0.0055)
    assert m["coleta"] == {"paginas": 1, "bytes": len(TEXTO_LOJA.encode("utf-8"))}
    assert isinstance(m["rss_pico_kb"], int) and m["rss_pico_kb"] > 0


def test_sem_preco_configurado_o_custo_e_nulo_e_os_tokens_continuam(ambiente):
    _rodar(ambiente)
    ia = _metricas(ambiente)["ia"]
    assert ia["custo_estimado_usd"] is None
    assert ia["chamadas_sem_preco"] == 2
    assert (ia["tokens_entrada"], ia["tokens_saida"]) == (3000, 500)
    chamadas = [x for x in _linhas(ambiente) if x["evento"] == "chamada_ia"]
    assert [c["custo_estimado_usd"] for c in chamadas] == [None, None]


def test_resposta_sem_uso_nao_inventa_tokens_nem_custo(ambiente, monkeypatch):
    _precos(ambiente.tmp, monkeypatch)
    AnthropicFalso.uso = [None, None]
    _rodar(ambiente)
    ia = _metricas(ambiente)["ia"]
    assert ia["chamadas"] == 2
    assert ia["tokens_entrada"] is None and ia["tokens_saida"] is None
    assert ia["custo_estimado_usd"] is None
    assert ia["chamadas_sem_uso"] == 2


def test_status_expoe_as_metricas_da_ultima_rodada(ambiente, monkeypatch):
    _precos(ambiente.tmp, monkeypatch)
    cliente = TestClient(criar_app(ambiente.saida, dist=ambiente.tmp / "sem-dist"))
    assert "metricas_rodada" not in cliente.get("/api/status").json()
    rodada_id = _rodar(ambiente)
    status = cliente.get("/api/status").json()
    metricas = status["metricas_rodada"]
    assert metricas["rodada_id"] == rodada_id
    assert metricas["ia"]["tokens_entrada"] == 3000
    assert metricas["ia"]["custo_estimado_usd"] == pytest.approx(0.0055)
    assert metricas["coleta"]["paginas"] == 1
    assert "por_modelo" in metricas["ia"]


def test_requisicao_http_recebe_request_id_e_o_registra_no_log(ambiente):
    cliente = TestClient(criar_app(ambiente.saida, dist=ambiente.tmp / "sem-dist"))
    resposta = cliente.get("/api/status", headers={"X-Request-ID": "req-teste-1"})
    assert resposta.headers["X-Request-ID"] == "req-teste-1"
    gerada = cliente.get("/api/status").headers["X-Request-ID"]
    assert gerada and gerada != "req-teste-1"
    linhas = [x for x in _linhas(ambiente) if x["evento"] == "requisicao"]
    assert [x["request_id"] for x in linhas] == ["req-teste-1", gerada]
    assert linhas[0]["caminho"] == "/api/status" and linhas[0]["status"] == 200


def test_tarefa_da_web_herda_request_id_e_registra_a_rodada(ambiente, monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def buscador_falso():
        yield lambda url: ok(url)

    monkeypatch.setattr("raio_x.site.conector.BuscadorSite", buscador_falso)
    cliente = TestClient(criar_app(ambiente.saida, dist=ambiente.tmp / "sem-dist"))
    resposta = cliente.post(
        "/api/tarefas/consulta",
        json={"url": URL},
        headers={"X-Request-ID": "req-tarefa-1"},
    )
    assert resposta.status_code == 202
    for _ in range(300):
        tarefa = cliente.get(f"/api/tarefas/{resposta.json()['id']}").json()
        if tarefa["estado"] in ("concluida", "falhou"):
            break
        time.sleep(0.02)
    assert tarefa["estado"] == "concluida", tarefa
    do_pipeline = [x for x in _linhas(ambiente) if x["evento"] == "etapa_fim"]
    assert {x["etapa"] for x in do_pipeline} >= {"coleta", "verificacao"}
    assert {x["request_id"] for x in do_pipeline} == {"req-tarefa-1"}
    assert len({x["rodada_id"] for x in do_pipeline}) == 1
    assert None not in {x["rodada_id"] for x in do_pipeline}


@pytest.mark.parametrize("provedor", ["openai", "openrouter"])
def test_provedor_http_registra_tokens_e_custo(ambiente, monkeypatch, provedor):
    class Resposta(BaseModel):
        ok: bool

    monkeypatch.setenv(f"{provedor.upper()}_API_KEY", "chave-sintetica")
    precos = ambiente.tmp / "precos-http.json"
    precos.write_text(
        json.dumps(
            {
                f"{provedor}/modelo-teste": {
                    "entrada_por_mtok_usd": 2,
                    "saida_por_mtok_usd": 4,
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("SIFT_PRECOS_IA_ARQUIVO", str(precos))

    def responder(_requisicao):
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 250},
            },
        )

    with (
        httpx.Client(transport=httpx.MockTransport(responder), timeout=2) as cliente,
        rodada_medida(ambiente.saida, "rodada-http"),
    ):
        assert executar_estruturado(
            "sistema",
            "entrada",
            Resposta,
            "modelo-teste",
            provedor=provedor,
            http_client=cliente,
        ).ok
    (chamada,) = [
        linha for linha in _linhas(ambiente) if linha["evento"] == "chamada_ia"
    ]
    assert (chamada["tokens_entrada"], chamada["tokens_saida"]) == (1000, 250)
    assert chamada["custo_estimado_usd"] == pytest.approx(0.003)
    ia = _metricas(ambiente)["ia"]
    assert (ia["tokens_entrada"], ia["tokens_saida"]) == (1000, 250)
    assert ia["custo_estimado_usd"] == pytest.approx(0.003)


@pytest.mark.parametrize(
    "conteudo",
    [
        "não é JSON",
        "[]",
        '{"anthropic/claude-haiku-5-5": null}',
        '{"anthropic/claude-haiku-5-5": {"entrada_por_mtok_usd": true}}',
    ],
)
def test_precos_invalidos_nao_prejudicam_rodada_ou_inventam_custo(
    ambiente, monkeypatch, conteudo
):
    arquivo = ambiente.tmp / "precos.json"
    arquivo.write_text(conteudo, encoding="utf-8")
    monkeypatch.setenv("SIFT_PRECOS_IA_ARQUIVO", str(arquivo))
    _rodar(ambiente)
    ia = _metricas(ambiente)["ia"]
    assert (ia["tokens_entrada"], ia["tokens_saida"]) == (3000, 500)
    assert ia["custo_estimado_usd"] is None
    if conteudo == "não é JSON":
        assert "tabela_de_precos_ilegivel" in {
            linha["evento"] for linha in _linhas(ambiente)
        }
