#!/usr/bin/env python3
"""Baseline de latência (p50/p95 por etapa) do Sift com fixtures sintéticas (#9).

Roda o pipeline real (guardrails de URL, coleta, verificação, liberação e análise) e
a API em processo sobre `tests/fixtures/sinteticas/`, sem rede e sem IA real:

- o buscador devolve as páginas HTML locais descritas em `sites.toml`;
- o provedor de IA é falso (`executar_estruturado` substituído), mas as travas de
  evidência literal, de segmento/porte e de Fit continuam as reais.

Mede o custo do próprio Sift. A latência de rede (inclusive a leitura real dos sites) e do provedor de IA
real fica fora (veja `docs/engenharia/baseline.md`).

Uso (na raiz):
    .venv/bin/python scripts/medir-baseline.py --repeticoes 100 --saida saida/qualidade/baseline
"""

import argparse
import json
import math
import os
import platform
import subprocess
import sys
import tempfile
import tomllib
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from html.parser import HTMLParser
from pathlib import Path
from time import perf_counter
from typing import Any

RAIZ = Path(__file__).resolve().parents[1]
FIXTURES = RAIZ / "tests" / "fixtures" / "sinteticas"
VERSAO = 1
PROVEDOR = "openai"
MODELO_FALSO = "modelo-falso-baseline"
# Etapas medidas pelo próprio Sift (`raio_x.observabilidade.etapa`, soma por rodada)
# e pelo script (uma amostra por repetição).
ETAPAS_SIFT = ("guardrails_url", "coleta", "verificacao", "analise")
ETAPAS_SCRIPT = (
    "planilha_leitura",
    "portfolio_importacao",
    "rodada_completa",
    "api_fila",
    "api_raio_x",
    "api_exportar_csv",
)


# ----------------------------------------------------------------- fixtures
class _Texto(HTMLParser):
    """Extrai o texto visível, um bloco por linha (aproxima o markdown do crawler)."""

    BLOCOS = {"p", "h1", "h2", "h3", "li", "title", "div", "br"}

    def __init__(self) -> None:
        super().__init__()
        self.partes: list[str] = []
        self._ignorar = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in ("script", "style", "head"):
            self._ignorar += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "head"):
            self._ignorar -= 1
        elif tag in self.BLOCOS:
            self.partes.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._ignorar and data.strip():
            self.partes.append(data.strip())


def texto_html(html: str) -> str:
    parser = _Texto()
    parser.feed(html)
    linhas = "".join(p if p == "\n" else f"{p} " for p in parser.partes).splitlines()
    return "\n".join(linha.strip() for linha in linhas if linha.strip())


def carregar_manifesto(pasta: Path = FIXTURES) -> dict[str, Any]:
    with (pasta / "sites.toml").open("rb") as arquivo:
        return tomllib.load(arquivo)


def buscador(pasta: Path = FIXTURES) -> Callable[[str], dict[str, Any]]:
    """Buscador local: só responde às URLs do manifesto; nunca acessa a rede."""
    manifesto = carregar_manifesto(pasta)
    textos = {
        nome: texto_html((pasta / "sites" / nome).read_text(encoding="utf-8"))
        for nome in {
            r["pagina"] for r in manifesto["respostas"].values() if r["pagina"]
        }
    }

    def buscar(url: str) -> dict[str, Any]:
        resposta = manifesto["respostas"].get(url)
        if resposta is None:
            raise LookupError(f"URL fora do manifesto sintético: {url}")
        pagina = resposta["pagina"]
        return {
            "status": resposta["status"],
            "url_final": resposta.get("url_final", url),
            "evidencia_loja": resposta["status"] == 200 and bool(pagina),
            "markdown": textos[pagina] if pagina else "",
            "erro": "" if resposta["status"] == 200 else f"HTTP {resposta['status']}",
        }

    return buscar


def _pagina_do_prompt(ia: dict[str, Any], user: str) -> dict[str, Any]:
    for dados in ia.values():
        if dados["comercial"] in user:
            return dict(dados)
    raise ValueError("O provedor falso não reconheceu a página sintética")


def _veredito(dados: dict[str, Any]) -> dict[str, Any]:
    aprovada = {
        "comercial": dados["comercial"],
        "suporte": dados["suporte"],
    }
    return {
        "tipo_negocio": dados["tipo_negocio"],
        "identidade": {"e_loja_do_lead": True, "motivo": "Página sintética"},
        "conteudo_hostil": {"detectado": False},
        "consistencia": {},
        "dimensoes": {
            d: (
                {
                    "aprovada": True,
                    "evidencias": [{"trecho": aprovada[d], "tipo": "observado"}],
                }
                if d in aprovada
                else {"aprovada": False, "motivo": "Não avaliada na fixture"}
            )
            for d in ("comercial", "cs", "suporte", "risco")
        },
    }


def _criterios(user: str) -> dict[str, list[int]]:
    """Os números dos critérios de cada oferta, como o pedido os traz."""
    contexto, _ = json.JSONDecoder().raw_decode(user, user.index("{"))
    return {
        p["nome"]: [c["numero"] for c in p["criterios"]] for p in contexto["produtos"]
    }


def _analise(
    dados: dict[str, Any], criterios: dict[str, list[int]]
) -> dict[str, Any]:
    return {
        "tipo_negocio": dados["tipo_negocio"],
        "potencial": {"nota": 60, "justificativa": "Fixture sintética"},
        "segmento_porte": {
            "segmento": dados["segmento"],
            "porte": dados["porte"],
            "justificativa": "Fixture sintética",
            "trecho": dados["trecho_segmento"],
        },
        "fit": [
            {
                "produto": produto,
                "elegibilidade": "avaliado",
                # A nota é a parte dos critérios atendidos; quem a calcula é o código.
                "criterios": [
                    {
                        "numero": n,
                        "situacao": "atende"
                        if i < round(nota * len(criterios[produto]) / 10)
                        else "nao_atende",
                        "trecho": trecho,
                        "motivo": "Fixture sintética",
                    }
                    for i, n in enumerate(criterios[produto])
                ],
            }
            for produto, (nota, trecho) in dados["fit"].items()
        ],
    }


@contextmanager
def ia_falsa(pasta: Path = FIXTURES) -> Iterator[None]:
    """Substitui só a chamada ao provedor; validação Pydantic e travas seguem reais."""
    from raio_x import analise, verificacao_evidencia

    ia = carregar_manifesto(pasta)["ia"]

    def verificar(_system: str, user: str, schema: Any, *_a: Any, **_k: Any) -> Any:
        return schema.model_validate(_veredito(_pagina_do_prompt(ia, user)))

    def analisar(_system: str, user: str, schema: Any, *_a: Any, **_k: Any) -> Any:
        return schema.model_validate(
            _analise(_pagina_do_prompt(ia, user), _criterios(user))
        )

    originais = (
        verificacao_evidencia.executar_estruturado,
        analise.executar_estruturado,
    )
    verificacao_evidencia.executar_estruturado = verificar  # type: ignore[assignment]
    analise.executar_estruturado = analisar  # type: ignore[assignment]
    try:
        yield
    finally:
        (
            verificacao_evidencia.executar_estruturado,
            analise.executar_estruturado,
        ) = originais


def funcoes_ia() -> tuple[Callable[[dict], dict], Callable[[dict], dict]]:
    """`verificar_fn` e `analisar_fn` reais, apontando para o provedor falso."""
    from raio_x.analise import analisar
    from raio_x.verificacao_evidencia import verificar

    opcoes = {"provedor": PROVEDOR, "modelo": MODELO_FALSO, "host": None}
    return partial(verificar, **opcoes), partial(analisar, **opcoes)


# ----------------------------------------------------------------- medição
@contextmanager
def _cronometro(amostras: dict[str, list[float]], nome: str) -> Iterator[None]:
    inicio = perf_counter()
    yield
    amostras.setdefault(nome, []).append((perf_counter() - inicio) * 1000)


def lotes(pasta: Path = FIXTURES) -> list[Path]:
    """Planilhas sintéticas em ordem. Há mais de uma porque G1-G6 tratam como duplicata
    todo lead do mesmo domínio registrável: com `example.com`, `.org` e `.net`, um lote
    comporta no máximo três leads coletáveis."""
    return sorted((pasta / "lotes").glob("lote-*.csv"))


def _processar_lote(
    csv: Path, saida: Path, pasta: Path, portfolio: str
) -> tuple[int, list[dict], dict[str, Any]]:
    from raio_x.lotes import ler_csv_leads
    from raio_x.observabilidade import ler_metricas
    from raio_x.pipeline import coletar_csv, verificar_pasta
    from raio_x.portfolio import Portfolio

    Portfolio(saida).importar_csv(portfolio)
    verificar_fn, analisar_fn = funcoes_ia()
    total = len(ler_csv_leads(csv.read_bytes()).itens)
    coletar_csv(csv, saida, buscador(pasta))
    registros = verificar_pasta(saida, verificar_fn, analisar_fn)
    return total, registros, ler_metricas(saida) or {}


def rodar_uma(
    trabalho: Path,
    amostras: dict[str, list[float]],
    pasta: Path = FIXTURES,
    execucoes: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Uma repetição: todos os lotes sintéticos e as leituras da API do primeiro lote.

    As etapas do Sift vêm de `metricas_rodada.json` (EF.16), somadas entre os lotes.
    Devolve o resumo para conferência.
    """
    from fastapi.testclient import TestClient

    from raio_x.lotes import ler_csv_leads
    from raio_x.portfolio import Portfolio
    from raio_x.web.app import criar_app

    execucoes = {} if execucoes is None else execucoes
    planilhas = lotes(pasta)
    portfolio = (pasta / "portfolio.csv").read_text(encoding="utf-8")
    primeira = trabalho / planilhas[0].stem
    with _cronometro(amostras, "planilha_leitura"):
        ler_csv_leads(planilhas[0].read_bytes())
    with _cronometro(amostras, "portfolio_importacao"):
        Portfolio(primeira).importar_csv(portfolio)
    urls, registros = 0, []
    soma: dict[str, float] = defaultdict(float)
    contagem: dict[str, int] = defaultdict(int)
    with _cronometro(amostras, "rodada_completa"):
        for csv in planilhas:
            total, regs, metricas = _processar_lote(
                csv, trabalho / csv.stem, pasta, portfolio
            )
            urls += total
            registros += regs
            etapas = metricas.get("etapas") or {}
            faltando = [
                n for n in ETAPAS_SIFT if not (etapas.get(n) or {}).get("execucoes")
            ]
            if faltando:
                raise RuntimeError(
                    f"{csv.name}: etapa sem métrica em metricas_rodada.json: "
                    + ", ".join(faltando)
                )
            for nome, etapa in etapas.items():
                soma[nome] += etapa["duracao_s"] * 1000
                contagem[nome] += etapa["execucoes"]
    for nome, valor in soma.items():
        amostras.setdefault(nome, []).append(valor)
        execucoes[nome] = contagem[nome]
    cliente = TestClient(criar_app(primeira, dist=trabalho / "sem-dist"))
    with _cronometro(amostras, "api_fila"):
        fila = cliente.get("/api/fila")
    with _cronometro(amostras, "api_raio_x"):
        loja = cliente.get("/api/lojas/1")
    with _cronometro(amostras, "api_exportar_csv"):
        exportado = cliente.get("/api/fila/exportar.csv")
    for resposta in (fila, loja, exportado):
        if resposta.status_code != 200:
            raise RuntimeError(f"{resposta.url}: HTTP {resposta.status_code}")
    return {
        "urls_planilhas": urls,
        "registros": registros,
        "fila": fila.json(),
        "loja": loja.json(),
        "csv": exportado.text,
    }


def percentil(valores: list[float], p: float) -> float:
    """Percentil pelo método nearest-rank: o menor valor com pelo menos p% das amostras."""
    if not valores:
        raise ValueError("sem amostras")
    ordenados = sorted(valores)
    posicao = max(1, math.ceil(p / 100 * len(ordenados)))
    return ordenados[posicao - 1]


def _commit() -> str | None:
    if os.environ.get("GITHUB_SHA"):
        return os.environ["GITHUB_SHA"]
    try:
        return subprocess.check_output(  # noqa: S603 — Git local, sem shell.
            ["git", "rev-parse", "HEAD"],  # noqa: S607 — Git do PATH, como nos outros scripts.
            cwd=RAIZ,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def ambiente() -> dict[str, Any]:
    return {
        "python": platform.python_version(),
        "plataforma": platform.platform(),
        "maquina": platform.machine(),
        "cpus": os.cpu_count(),
        "ci": os.environ.get("GITHUB_ACTIONS") == "true",
        "runner": os.environ.get("RUNNER_NAME") or None,
    }


def medir(
    repeticoes: int, aquecimento: int = 1, pasta: Path = FIXTURES
) -> dict[str, Any]:
    if repeticoes < 1 or aquecimento < 0:
        raise ValueError("repetições >= 1 e aquecimento >= 0")
    os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")
    amostras: dict[str, list[float]] = defaultdict(list)
    # Toda rodada (aquecimento incluído) precisa ter as mesmas execuções por etapa
    # da primeira; uma métrica parcial não pode entrar na amostra.
    execucoes: dict[str, int] = {}
    rodadas = [
        (f"aquecimento-{i}", f"aquecimento {i}", defaultdict(list))
        for i in range(aquecimento)
    ] + [(f"rep-{i}", f"repetição {i}", amostras) for i in range(repeticoes)]
    with tempfile.TemporaryDirectory(prefix="sift-baseline-") as tmp, ia_falsa(pasta):
        for pasta_rodada, rotulo, destino in rodadas:
            atual: dict[str, int] = {}
            rodar_uma(Path(tmp) / pasta_rodada, destino, pasta, atual)
            divergentes = sorted(
                n
                for n in execucoes.keys() | atual.keys()
                if execucoes and execucoes.get(n) != atual.get(n)
            )
            if divergentes:
                raise RuntimeError(
                    f"Execuções divergentes na {rotulo}: "
                    + ", ".join(
                        f"{n} {atual.get(n, 0)} (esperado {execucoes.get(n, 0)})"
                        for n in divergentes
                    )
                )
            execucoes = execucoes or atual
    etapas = {}
    for nome in (*ETAPAS_SIFT, *ETAPAS_SCRIPT):
        valores = amostras.get(nome, [])
        if len(valores) != repeticoes:
            raise RuntimeError(
                f"Etapa com {len(valores)} amostras em {repeticoes} repetições: {nome}"
            )
        etapas[nome] = {
            "amostras": len(valores),
            "execucoes_por_rodada": execucoes.get(nome, 1),
            "p50_ms": round(percentil(valores, 50), 3),
            "p95_ms": round(percentil(valores, 95), 3),
            "max_ms": round(max(valores), 3),
        }
    return {
        "versao": VERSAO,
        "commit": _commit(),
        "ambiente": ambiente(),
        "repeticoes": repeticoes,
        "aquecimento": aquecimento,
        "lotes_por_repeticao": len(lotes(pasta)),
        "leads_por_repeticao": sum(
            len(csv.read_text(encoding="utf-8").splitlines()[1:])
            for csv in lotes(pasta)
        ),
        "metodo_percentil": "nearest-rank",
        "etapas": etapas,
    }


def tabela_markdown(resultado: dict[str, Any]) -> str:
    amb = resultado["ambiente"]
    linhas = [
        "## Baseline de latência do Sift (#9)",
        "",
        f"Commit `{resultado['commit']}` · Python {amb['python']} · {amb['plataforma']} · "
        f"{amb['cpus']} CPUs · {resultado['repeticoes']} repetições "
        f"({resultado['lotes_por_repeticao']} lotes e {resultado['leads_por_repeticao']} leads cada, "
        f"{resultado['aquecimento']} de aquecimento descartada) · "
        "IA falsa, sem rede.",
        "",
        "Tempo por repetição. Etapas do Sift: soma das execuções nos lotes; "
        "`planilha_leitura`, `portfolio_importacao` e `api_*`: primeiro lote.",
        "",
        "| Etapa | Execuções/rodada | Amostras | p50 (ms) | p95 (ms) | máx. (ms) |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for nome, e in resultado["etapas"].items():
        linhas.append(
            f"| `{nome}` | {e['execucoes_por_rodada']} | {e['amostras']} | "
            f"{e['p50_ms']:.2f} | {e['p95_ms']:.2f} | {e['max_ms']:.2f} |"
        )
    return "\n".join(linhas) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repeticoes", type=int, default=100)
    parser.add_argument("--aquecimento", type=int, default=1)
    parser.add_argument(
        "--saida", type=Path, help="pasta para latencia.json e latencia.md"
    )
    parser.add_argument(
        "--anexar-markdown",
        type=Path,
        help="anexa a tabela a um arquivo (ex.: $GITHUB_STEP_SUMMARY)",
    )
    args = parser.parse_args(argv)
    if args.repeticoes < 1 or args.aquecimento < 0:
        parser.error("use --repeticoes >= 1 e --aquecimento >= 0")
    resultado = medir(args.repeticoes, args.aquecimento)
    tabela = tabela_markdown(resultado)
    if args.saida:
        args.saida.mkdir(parents=True, exist_ok=True)
        (args.saida / "latencia.json").write_text(
            json.dumps(resultado, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (args.saida / "latencia.md").write_text(tabela, encoding="utf-8")
    if args.anexar_markdown:
        with args.anexar_markdown.open("a", encoding="utf-8") as arquivo:
            arquivo.write(tabela)
    sys.stdout.write(tabela)
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(RAIZ / "src"))
    raise SystemExit(main())
