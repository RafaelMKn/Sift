"""Servidor do staging local: FastAPI real, só em loopback, IA simulada e dados sintéticos.

Roda com o `.venv`, o `src/`, o `web/dist` e as páginas sintéticas de uma versão implantada por
`scripts/implantar.sh`, indicada por SIFT_STAGING_VERSAO (padrão: o checkout deste arquivo). O
próprio arquivo pode vir de outro checkout: uma main sem os scripts do staging também sobe.
Diferenças para `raio-x web`, todas de segurança:

- escuta somente em 127.0.0.1 (não existe opção de host);
- o provedor de IA é um substituto local: nenhuma chamada externa e nenhuma chave real. Chave de
  IA que não seja fictícia (prefixo `ficticia`) aborta a subida;
- a coleta lê só as páginas sintéticas de `tests/e2e/sites/`; qualquer outra URL é recusada;
- conexões de saída para fora de loopback e resolução de nomes externos levantam erro.

Uso: staging-servidor.py --saida PASTA --porta PORTA [--dist web/dist]
"""

import argparse
import json
import os
import socket
import sys
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import uvicorn
from bs4 import BeautifulSoup

RAIZ_VERSAO = Path(
    os.environ.get("SIFT_STAGING_VERSAO") or Path(__file__).resolve().parents[1]
).resolve()
sys.path.insert(0, str(RAIZ_VERSAO / "src"))

from raio_x import analise, verificacao_evidencia  # noqa: E402
from raio_x.provedores_ia import ConfigIA  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402

HOST = "127.0.0.1"
SITES = RAIZ_VERSAO / "tests" / "e2e" / "sites"
PAGINAS = {
    "https://consulta-sift.example.com/": "aurora.html",
    "https://lote-sift.example.org/": "brisa.html",
}
TRECHOS = ("Camiseta Aurora por R$ 59,90.", "Boné Brisa por R$ 39,90.")
PREFIXO_CHAVE_FICTICIA = "ficticia"
_LOCAIS = {"127.0.0.1", "localhost", "::1"}


def exigir_chaves_ficticias(ambiente: dict[str, str]) -> None:
    """Recusa subir se alguma chave de IA do ambiente parecer real."""
    for nome in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY"):
        valor = ambiente.get(nome, "").strip()
        if valor and not valor.startswith(PREFIXO_CHAVE_FICTICIA):
            raise SystemExit(f"{nome} não é fictícia: o staging só usa IA simulada.")
    if ambiente.get("SIFT_ALLOW_LOCAL_CLI", "").strip() == "1":
        raise SystemExit("SIFT_ALLOW_LOCAL_CLI=1 é proibido no staging (ADR 0004).")


def bloquear_saida_externa() -> None:
    """Qualquer conexão fora de loopback/unix ou resolução de nome externo vira erro."""
    connect_original: Callable[..., Any] = socket.socket.connect
    getaddrinfo_original: Callable[..., Any] = socket.getaddrinfo

    def connect(self: socket.socket, endereco: Any) -> Any:
        if isinstance(endereco, tuple) and str(endereco[0]) not in _LOCAIS:
            raise OSError(f"staging: conexão externa bloqueada ({endereco[0]})")
        return connect_original(self, endereco)

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host is not None and str(host) not in _LOCAIS:
            raise OSError(f"staging: resolução externa bloqueada ({host})")
        return getaddrinfo_original(host, *args, **kwargs)

    socket.socket.connect = connect  # type: ignore[method-assign,assignment]
    socket.getaddrinfo = getaddrinfo  # type: ignore[assignment]


def buscar_sintetico(url: str) -> dict[str, Any]:
    """Devolve a página sintética da URL conhecida; não resolve domínio nem abre rede."""
    arquivo = PAGINAS.get(url)
    if arquivo is None:
        raise ValueError("Staging só coleta as URLs sintéticas documentadas no runbook")
    html = (SITES / arquivo).read_text(encoding="utf-8")
    texto = BeautifulSoup(html, "html.parser").get_text("\n", strip=True)
    return {"status": 200, "url_final": url, "evidencia_loja": True, "markdown": texto}


def _trecho(prompt: str) -> str:
    for trecho in TRECHOS:
        if trecho in prompt:
            return trecho
    raise ValueError("O provedor simulado não recebeu conteúdo das páginas sintéticas")


def verificar_simulado(
    _system: str, user: str, schema: Any, *_a: Any, **_k: Any
) -> Any:
    return schema.model_validate(
        {
            "tipo_negocio": "ecommerce",
            "identidade": {"e_loja_do_lead": True, "motivo": "Catálogo sintético"},
            "conteudo_hostil": {"detectado": False},
            "consistencia": {},
            "dimensoes": {
                "comercial": {
                    "aprovada": True,
                    "evidencias": [{"trecho": _trecho(user), "tipo": "observado"}],
                },
                **{
                    d: {"aprovada": False, "motivo": "Não avaliada no staging"}
                    for d in ("cs", "suporte", "risco")
                },
            },
        }
    )


def analisar_simulado(_system: str, user: str, schema: Any, *_a: Any, **_k: Any) -> Any:
    return schema.model_validate(
        {
            "tipo_negocio": "ecommerce",
            "potencial": {"nota": 65, "justificativa": "Catálogo sintético"},
            "segmento_porte": {
                "segmento": "Moda",
                "porte": "pequeno",
                "justificativa": "Catálogo de roupas e acessórios",
                "trecho": _trecho(user),
            },
            "fit": [],
        }
    )


def _versao_implantada() -> dict[str, str]:
    registro = RAIZ_VERSAO / ".implantacao"
    campos: dict[str, str] = {}
    if registro.is_file():
        for linha in registro.read_text(encoding="utf-8").splitlines():
            chave, _, valor = linha.partition("=")
            campos[chave] = valor
    versao = {
        "tag": campos.get("tag", "desconhecida"),
        "commit": campos.get("commit", "desconhecido"),
        "ia": "simulada",
        "escuta": HOST,
    }
    if campos.get("arvore"):
        versao["arvore"] = campos["arvore"]
    return versao


def _execucao_da_aplicacao(saida: Path) -> dict[str, Any]:
    """Grava os lotes onde o `sift web` os lê: no banco de `<saida>/banco/` (#435).

    Só com o JSON, o lote não aparecia na aplicação quando o banco já existia. Versão anterior à
    execução durável não tem a ligação e lê o JSON: nada a passar.
    """
    from raio_x import cli
    from raio_x.erros import ErroSift

    ligar = getattr(cli, "ligar_execucao_web", None)
    if ligar is None:
        return {}
    try:
        return {"execucao": ligar(saida)}
    except ErroSift as exc:
        raise SystemExit(f"Servidor recusado: {exc}") from None


def criar_app_staging(saida: Path, dist: Path) -> Any:
    ambiente = {k: v for k, v in os.environ.items() if k.endswith("_API_KEY")}
    ambiente["SIFT_ALLOW_LOCAL_CLI"] = os.environ.get("SIFT_ALLOW_LOCAL_CLI", "")
    exigir_chaves_ficticias(ambiente)
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    os.environ["OPENAI_API_KEY"] = "ficticia-staging"
    verificacao_evidencia.executar_estruturado = verificar_simulado  # type: ignore[assignment]
    analise.executar_estruturado = analisar_simulado  # type: ignore[assignment]
    ConfigIA(saida).atualizar(provedor_ativo="openai")
    tarefas = Tarefas(
        saida,
        fabrica_buscador=lambda: nullcontext(buscar_sintetico),
        **_execucao_da_aplicacao(saida),
    )
    app = criar_app(saida, dist=dist, tarefas=tarefas)

    @app.middleware("http")
    async def versao(request: Any, call_next: Any) -> Any:
        if request.url.path == "/staging/versao":
            from fastapi.responses import Response

            corpo = json.dumps(_versao_implantada(), ensure_ascii=False)
            return Response(corpo, media_type="application/json")
        return await call_next(request)

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saida", type=Path, required=True)
    parser.add_argument("--porta", type=int, required=True)
    parser.add_argument("--dist", type=Path, default=RAIZ_VERSAO / "web" / "dist")
    args = parser.parse_args()
    exigir_chaves_ficticias(
        {k: v for k, v in os.environ.items() if k.endswith("_API_KEY")}
        | {"SIFT_ALLOW_LOCAL_CLI": os.environ.get("SIFT_ALLOW_LOCAL_CLI", "")}
    )
    if not (args.dist / "index.html").is_file():
        parser.error(f"{args.dist}/index.html ausente: a versão não tem web/dist")
    args.saida.mkdir(parents=True, exist_ok=True)
    app = criar_app_staging(args.saida, args.dist)
    bloquear_saida_externa()
    uvicorn.run(app, host=HOST, port=args.porta, log_level="warning", ws="none")


if __name__ == "__main__":
    main()
