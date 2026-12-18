"""Compatibilidade das respostas de erro HTTP que já existiam antes do EF.12."""

import json
from pathlib import Path
from threading import Event
from typing import Any

import pytest
from fastapi.testclient import TestClient


from raio_x import provedores_ia
from raio_x.web import app
from raio_x.web.tarefas import Tarefas
from test_web import _esperar

SNAPSHOT = Path(__file__).with_name("snapshots") / "erros-http.json"


def _respostas(saida: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.setattr(app, "load_dotenv", lambda: None)
    monkeypatch.setattr(provedores_ia, "load_dotenv", lambda: None)
    monkeypatch.delenv("SIFT_ALLOW_LOCAL_CLI", raising=False)

    iniciou, liberar = Event(), Event()

    def coleta_interrompida():
        iniciou.set()
        if not liberar.wait(5):
            raise TimeoutError("O teste não liberou a coleta")
        raise RuntimeError("Fim da coleta fictícia")

    tarefas = Tarefas(saida, fabrica_buscador=coleta_interrompida)
    with TestClient(
        app.criar_app(saida, dist=saida / "sem-dist", tarefas=tarefas)
    ) as c:
        (saida / "resultado.json").write_text(
            '[{"id": "lead-teste"}]', encoding="utf-8"
        )
        oferta = {
            "nome": "Oferta teste",
            "descricao": "Descrição",
            "criterio_3": "Tem site",
            "criterio_7": "Tem equipe",
        }
        assert c.post("/api/portfolio", json=oferta).status_code == 201
        rota_ia = "/api/config/ia"
        rota_previa = "/api/tarefas/lote/previa"
        respostas = {
            "filtro-invalido": c.get(
                "/api/fila/exportar.csv", params={"filtro": "inexistente"}
            ),
            "lead-ausente": c.get("/api/lojas/ausente"),
            "markdown-ausente": c.get("/api/lojas/lead-teste/markdown"),
            "tarefa-ausente": c.get("/api/tarefas/ausente"),
            "consulta-vazia": c.post("/api/tarefas/consulta", json={"url": " "}),
            "consulta-sem-url": c.post("/api/tarefas/consulta", json={}),
            "csv-lote-ausente": c.post(
                "/api/tarefas/lote", json={"arquivo": "ausente-ef12.csv"}
            ),
            "csv-extensao-invalida": c.post(
                rota_previa, files={"arquivo": ("lead.txt", b"")}
            ),
            "csv-lote-invalido": c.post(
                rota_previa, files={"arquivo": ("lead.csv", b"nome\nExemplo\n")}
            ),
            "lote-ausente": c.post("/api/lotes/ausente/ativar"),
            "lote-ausente-na-fila": c.get("/api/fila", params={"lote_id": "ausente"}),
            "oferta-ausente": c.delete("/api/portfolio/ausente"),
            "oferta-invalida": c.post("/api/portfolio", json={**oferta, "nome": " "}),
            "nome-duplicado": c.put(
                "/api/portfolio/oferta-teste", json={"nome": "Integrações CRM/ERP"}
            ),
            "csv-portfolio-invalido": c.post(
                "/api/portfolio/importar-csv", content=b"\xff"
            ),
            "provedor-bloqueado": c.put(rota_ia, json={"provedor_ativo": "claude_cli"}),
            "config-ia-invalida": c.put(
                rota_ia, json={"provedor_ativo": "desconhecido"}
            ),
            "validacao-ia-sem-eco": c.put(
                rota_ia, json={"campo_extra": "valor fictício rejeitado"}
            ),
        }

        arquivos = {"arquivo": ("lead.csv", b"url\nhttps://example.test/\n")}
        iniciar = c.post("/api/tarefas/lote/upload", files=arquivos)
        assert iniciar.status_code == 202, iniciar.text
        tarefa = iniciar.json()
        try:
            assert iniciou.wait(5), "A coleta fictícia não iniciou"
            respostas["lote-em-andamento"] = c.post(
                "/api/tarefas/lote/upload", files=arquivos
            )
            respostas["lote-nao-ativavel"] = c.post(
                f"/api/lotes/{tarefa['lote_id']}/ativar"
            )
        finally:
            liberar.set()
            _esperar(c, tarefa["id"])

        (saida / "workspace" / "config_ia.json").write_text("{", encoding="utf-8")
        respostas["config-ia-corrompida"] = c.get(rota_ia)
        (saida / "workspace" / "portfolio.json").write_text("{", encoding="utf-8")
        respostas["portfolio-corrompido"] = c.get("/api/portfolio")
        (saida / "lotes" / "historico.json").write_text("{", encoding="utf-8")
        respostas["historico-corrompido"] = c.get("/api/lotes")
        observado = {
            caso: {"status": resposta.status_code, "corpo": resposta.json()}
            for caso, resposta in respostas.items()
        }
        # O identificador tem data e sufixo aleatório. Substitua só este valor.
        corpo = observado["lote-nao-ativavel"]["corpo"]
        if isinstance(corpo.get("detail"), str):
            corpo["detail"] = corpo["detail"].replace(tarefa["lote_id"], "<lote_id>")
        return observado


def test_snapshot_de_erros_http(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _respostas(tmp_path, monkeypatch) == json.loads(
        SNAPSHOT.read_text(encoding="utf-8")
    )
