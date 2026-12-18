"""Entrypoint de teste: FastAPI real com coleta local e provedor de IA falso."""

import argparse
import socket
from contextlib import nullcontext
from http.client import HTTPConnection
from pathlib import Path

import pytest
import uvicorn
from bs4 import BeautifulSoup
from pytest_socket import socket_allow_hosts

from raio_x import analise, verificacao_evidencia
from raio_x.provedores_ia import ConfigIA
from raio_x.web.app import criar_app
from raio_x.web.tarefas import Tarefas

HOST = "127.0.0.1"
DIST = Path(__file__).resolve().parents[2] / "web" / "dist"
SITES = {
    "https://consulta-sift.example.com/": "/aurora.html",
    "https://lote-sift.example.org/": "/brisa.html",
}
TRECHOS = ("Camiseta Aurora por R$ 59,90.", "Boné Brisa por R$ 39,90.")


def buscador_fixture(porta: int):
    def buscar(url: str) -> dict:
        # Nunca resolva o domínio recebido nem siga redirecionamentos.
        caminho = SITES[url]
        conexao = HTTPConnection(HOST, porta, timeout=3)
        try:
            conexao.request("GET", caminho)
            resposta = conexao.getresponse()
            if resposta.status != 200:
                raise RuntimeError(f"Fixture {caminho}: HTTP {resposta.status}")
            texto = BeautifulSoup(resposta.read(), "html.parser").get_text(
                "\n", strip=True
            )
        finally:
            conexao.close()
        return {
            "status": 200,
            "url_final": url,
            "evidencia_loja": True,
            "markdown": texto,
        }

    return buscar


def trecho_fixture(prompt: str) -> str:
    for trecho in TRECHOS:
        if trecho in prompt:
            return trecho
    raise ValueError("O provedor falso não recebeu conteúdo dos sites fixture")


def verificar_falso(_system, user, schema, *_args, **_kwargs):
    return schema.model_validate(
        {
            "tipo_negocio": "ecommerce",
            "identidade": {"e_loja_do_lead": True, "motivo": "Catálogo sintético"},
            "conteudo_hostil": {"detectado": False},
            "consistencia": {},
            "dimensoes": {
                "comercial": {
                    "aprovada": True,
                    "evidencias": [
                        {"trecho": trecho_fixture(user), "tipo": "observado"}
                    ],
                },
                **{
                    d: {"aprovada": False, "motivo": "Não avaliada na fixture"}
                    for d in ("cs", "suporte", "risco")
                },
            },
        }
    )


def analisar_falso(_system, user, schema, *_args, **_kwargs):
    return schema.model_validate(
        {
            "tipo_negocio": "ecommerce",
            "potencial": {"nota": 65, "justificativa": "Catálogo sintético"},
            "segmento_porte": {
                "segmento": "Moda",
                "porte": "pequeno",
                "justificativa": "Catálogo de roupas e acessórios",
                "trecho": trecho_fixture(user),
            },
            "fit": [],
        }
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("porta_sites", type=int)
    args = parser.parse_args()
    if not (DIST / "index.html").is_file():
        parser.error("web/dist ausente: rode npm run build em web/")

    # O subprocesso não herda as restrições de socket do pytest.
    socket_allow_hosts([HOST, "localhost"], allow_unix_socket=True)
    saida = args.workspace / "saida"
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PYTHON_DOTENV_DISABLED", "1")
        patch.setenv("OPENAI_API_KEY", "ficticia-e2e")
        patch.setattr(verificacao_evidencia, "executar_estruturado", verificar_falso)
        patch.setattr(analise, "executar_estruturado", analisar_falso)
        ConfigIA(saida).atualizar(provedor_ativo="openai")
        buscar = buscador_fixture(args.porta_sites)
        tarefas = Tarefas(saida, fabrica_buscador=lambda: nullcontext(buscar))
        app = criar_app(saida, dist=DIST, tarefas=tarefas)
        servidor = uvicorn.Server(
            uvicorn.Config(app, ws="none", timeout_graceful_shutdown=3)
        )
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            porta = sock.getsockname()[1]
            (args.workspace / "porta-app").write_text(f"{porta}\n", encoding="utf-8")
            servidor.run(sockets=[sock])


if __name__ == "__main__":
    main()
