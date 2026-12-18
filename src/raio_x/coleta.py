"""
coleta.py (antigo coleta_urls.py) — Coleta com Crawl4AI protegida pelos guardrails G1-G6 (guardrails_url.py).

Fluxo por linha da planilha:
    G1-G6 (guardrails_url.avaliar_lote) -> só APROVADA é acessada automaticamente
    -> Crawl4AI -> verifica redirecionamento para outro domínio (G3/G4 no destino)
    -> se 404 em página interna, recuperar_404 (uma tentativa na raiz, mesmas verificações)

Regras do spec (.scratch/coleta-de-urls/spec.md):
  - BLOQUEADA nunca é acessada; REVISAR espera uma pessoa (HIL) antes de ser acessada.
  - 200 sozinho não é evidência: precisa de conteúdo de loja e de domínio final igual ao original.
  - Redes sociais e marketplaces: a raiz identifica a plataforma, então não se tenta a raiz.
  - Nada aqui chama IA. A decisão de liberação por dimensão é outra etapa.

Uso:
    python -m raio_x.coleta entrada.csv pasta_saida     (coluna: url_bruta)

`resultado.json` é gravado no envelope de esquema vigente (`raio_x.arquivos`), de forma
atômica. Se a pasta já tem um `resultado.json` de versão mais nova, a coleta recusa antes
de abrir o navegador e não altera nada; o arquivo legado (sem envelope) é substituído.
"""

import asyncio
import csv
import importlib
import os
import re
import sys
from collections.abc import Iterator, Mapping, MutableMapping
from contextlib import contextmanager
from datetime import datetime, UTC
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

from raio_x.arquivos import (
    VersaoEsquemaNaoSuportada,
    conferir_resultado_gravavel,
    gravar_json_resultado,
)
from raio_x.guardrails_url import (
    DOMINIOS_SOCIAIS,
    _dominio_registravel,
    avaliar_lote,
    avaliar_url,
)
from raio_x.observabilidade import etapa_medida, registrar_pagina

# Marketplaces: a raiz identifica a plataforma, não o vendedor.
MARKETPLACES = {
    "mercadolivre.com.br",
    "mercadolibre.com",
    "shopee.com.br",
    "amazon.com.br",
    "amazon.com",
    "olx.com.br",
    "aliexpress.com",
    "elo7.com.br",
    "enjoei.com.br",
    "shein.com",
    "magazinevoce.com.br",
}

# Sinais de página bloqueada/vazia (WAF, captcha, exige JS).
MARCAS_DE_BLOQUEIO = re.compile(
    r"access denied|captcha|just a moment|attention required|403 forbidden|"
    r"verify you are human|enable javascript|request blocked",
    re.I,
)
MIN_CARACTERES_EVIDENCIA = 300


# ------------------------------------------------------------------ 404
def _e_plataforma(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return _dominio_registravel(host) in (DOMINIOS_SOCIAIS | MARKETPLACES)


def _raiz(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}/"


def _mesmo_dominio(a: str, b: str) -> bool:
    ha, hb = (urlsplit(a).hostname or "").lower(), (urlsplit(b).hostname or "").lower()
    return bool(ha) and _dominio_registravel(ha) == _dominio_registravel(hb)


def recuperar_404(url: str, buscar) -> dict:
    """Recupera uma página interna que respondeu 404 tentando a raiz do mesmo site, uma vez.

    `buscar(url)` devolve {"status": int, "url_final": str, "evidencia_loja": bool}.
    A URL original já respondeu 404 e não é consultada de novo.
    """
    tentativas = [{"url": url, "status": 404}]
    r = {"tentativas": tentativas, "fonte": None, "inconclusiva": True, "motivo": ""}

    if _e_plataforma(url):
        r["motivo"] = (
            "Rede social/marketplace: a raiz identifica a plataforma, recuperação pulada"
        )
        return r

    raiz = _raiz(url)
    if raiz.rstrip("/") == url.rstrip("/"):
        r["motivo"] = "A própria raiz respondeu 404"
        return r

    # Mesmas verificações de destino: a raiz também passa pelos guardrails.
    g = avaliar_url(raiz)
    if g["decisao"] == "BLOQUEADA":
        r["motivo"] = f"Raiz bloqueada pelos guardrails: {g['motivos']}"
        return r

    resp = buscar(g["url_limpa"])
    tentativa = {"url": g["url_limpa"], "status": resp["status"]}
    final = resp.get("url_final") or g["url_limpa"]
    if final != g["url_limpa"]:
        tentativa["url_final"] = final
    tentativas.append(tentativa)

    if resp["status"] != 200:
        r["motivo"] = f"Raiz respondeu {resp['status']}"
    elif not _mesmo_dominio(g["url_limpa"], final):
        r["motivo"] = (
            f"Raiz redirecionou para outro domínio ({final}): não é evidência da loja"
        )
    elif avaliar_url(final)["decisao"] == "BLOQUEADA":
        r["motivo"] = "Destino do redirecionamento bloqueado pelos guardrails"
    elif not resp.get("evidencia_loja"):
        r["motivo"] = "Raiz respondeu 200 sem evidência de loja"
    else:
        r["fonte"], r["inconclusiva"], r["motivo"] = (
            final,
            False,
            "Raiz forneceu evidência da loja",
        )
        r["markdown"] = resp.get("markdown", "")
    return r


# ---------------------------------------------------- isolamento do Chromium
# Política em docs/engenharia/seguranca-infra.md: fora do CI o Chromium roda com sandbox,
# perfil efêmero e sem as credenciais do Sift no ambiente.
SANDBOX_CRAWL4AI = "CRAWL4AI_CHROMIUM_SANDBOX"
VARIAVEIS_SENSIVEIS = re.compile(
    r"API_?KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|PRIVATE_KEY|ACCESS_KEY|"
    r"^DATABASE_URL$|^SAFE_BROWSING_KEY$|^SSH_AUTH_SOCK$|^AWS_",
    re.I,
)


def _em_ci(env: MutableMapping[str, str]) -> bool:
    return any(env.get(v, "").lower() == "true" for v in ("CI", "GITHUB_ACTIONS"))


def config_do_navegador() -> dict:
    """Argumentos do BrowserConfig: sem perfil persistente, sem cookies, sem `--no-sandbox`."""
    return {
        "headless": True,
        "enable_stealth": True,
        "user_data_dir": None,  # o Playwright cria um perfil temporário e o apaga ao fechar.
        "use_persistent_context": False,
        "use_managed_browser": False,
        "storage_state": None,
        "cookies": [],
        "extra_args": [],
    }


def ambiente_sem_credenciais(env: Mapping[str, str]) -> dict[str, str]:
    """Cópia do ambiente sem as variáveis que guardam credenciais do Sift."""
    return {k: v for k, v in env.items() if not VARIAVEIS_SENSIVEIS.search(k)}


_LOCK_NAVEGADOR = Lock()
_USUARIOS_NAVEGADOR = 0


@contextmanager
def _configuracao_navegador() -> Iterator[None]:
    """Isola o Chromium que o Crawl4AI inicia dentro do bloco.

    - Sandbox: fora do CI, CRAWL4AI_CHROMIUM_SANDBOX=true faz o Crawl4AI tirar o `--no-sandbox`.
    - Credenciais: o Chromium herda o ambiente do driver do Playwright, que o Playwright monta em
      `get_driver_env()`. Trocar essa função só durante o bloco tira as credenciais do driver sem
      alterar `os.environ`, que outras threads do servidor web continuam lendo. Se a função não
      existir mais (Playwright mudou), falha em vez de iniciar o navegador sem o isolamento.
    """
    transporte = importlib.import_module("playwright._impl.transport")
    original = getattr(transporte, "get_driver_env", None)
    if original is None:
        raise RuntimeError(
            "Playwright sem get_driver_env: revise o isolamento do navegador em coleta.py"
        )
    sandbox_anterior = os.environ.get(SANDBOX_CRAWL4AI)
    if not _em_ci(os.environ):
        os.environ[SANDBOX_CRAWL4AI] = "true"
    transporte.get_driver_env = lambda: ambiente_sem_credenciais(original())
    try:
        yield
    finally:
        transporte.get_driver_env = original
        if sandbox_anterior is None:
            os.environ.pop(SANDBOX_CRAWL4AI, None)
        else:
            os.environ[SANDBOX_CRAWL4AI] = sandbox_anterior


_ISOLAMENTO_NAVEGADOR = None


@contextmanager
def navegador_isolado() -> Iterator[None]:
    """Mantém o ambiente isolado até a saída do último contexto ativo."""
    global _ISOLAMENTO_NAVEGADOR, _USUARIOS_NAVEGADOR
    with _LOCK_NAVEGADOR:
        if _USUARIOS_NAVEGADOR == 0:
            isolamento = _configuracao_navegador()
            isolamento.__enter__()
            _ISOLAMENTO_NAVEGADOR = isolamento
        _USUARIOS_NAVEGADOR += 1
    try:
        yield
    finally:
        with _LOCK_NAVEGADOR:
            _USUARIOS_NAVEGADOR -= 1
            if _USUARIOS_NAVEGADOR == 0 and _ISOLAMENTO_NAVEGADOR is not None:
                _ISOLAMENTO_NAVEGADOR.__exit__(None, None, None)
                _ISOLAMENTO_NAVEGADOR = None


# --------------------------------------------------------------- Crawl4AI
class Crawl4AIBuscador:
    """Wrapper síncrono: um único navegador Crawl4AI reaproveitado em todas as buscas."""

    def __init__(self, timeout_ms: int = 45000):
        self.timeout_ms = timeout_ms
        self._loop = asyncio.new_event_loop()
        self._crawler = None

    def __enter__(self):
        from crawl4ai import AsyncWebCrawler, BrowserConfig

        self._crawler = AsyncWebCrawler(config=BrowserConfig(**config_do_navegador()))
        # O driver do Playwright e o Chromium são iniciados aqui e herdam este ambiente.
        with navegador_isolado():
            self._loop.run_until_complete(self._crawler.start())
        return self

    def __exit__(self, *exc):
        self._loop.run_until_complete(self._crawler.close())
        self._loop.close()

    def __call__(self, url: str) -> dict:
        from crawl4ai import CacheMode, CrawlerRunConfig

        cfg = CrawlerRunConfig(
            cache_mode=CacheMode.BYPASS, page_timeout=self.timeout_ms
        )
        try:
            res = self._loop.run_until_complete(self._crawler.arun(url=url, config=cfg))
        except Exception as e:  # noqa: BLE001 — falha da coleta registra ausência de evidência sem abortar o lote.
            return {
                "status": 0,
                "url_final": url,
                "evidencia_loja": False,
                "markdown": "",
                "erro": str(e)[:300],
            }
        return resposta_crawl4ai(res, url)


def resposta_crawl4ai(res, url: str) -> dict:
    """Converte o resultado do Crawl4AI em {status, url_final, evidencia_loja, markdown, erro}.

    Em redirecionamentos (301/302) o Crawl4AI devolve em `status_code` o status da primeira
    resposta e em `redirected_status_code` o da página final. Vale o status final; o inicial
    fica em `status_inicial` para rastreio.
    """
    md = res.markdown
    texto = str(
        getattr(md, "fit_markdown", None)
        or getattr(md, "raw_markdown", None)
        or md
        or ""
    )
    inicial = res.status_code or 0
    final = getattr(res, "redirected_status_code", None)
    status = final if (final and 300 <= inicial < 400) else inicial
    r = {
        "status": status,
        "url_final": res.redirected_url or url,
        "evidencia_loja": (
            status == 200
            and len(texto) >= MIN_CARACTERES_EVIDENCIA
            and not MARCAS_DE_BLOQUEIO.search(texto[:3000])
        ),
        "markdown": texto,
        "erro": "" if res.success else (res.error_message or "")[:300],
    }
    if status != inicial:
        r["status_inicial"] = inicial
    return r


# -------------------------------------------------------------- pipeline
def _buscar_medido(buscar):
    """Conta cada resposta do buscador (inclusive as da recuperação de 404) como uma página."""

    def medido(url: str) -> dict:
        resp = buscar(url)
        registrar_pagina(len((resp.get("markdown") or "").encode("utf-8")))
        return resp

    return medido


@etapa_medida("coleta")
def coletar_linha(item: dict, buscar) -> dict:
    """Aplica a coleta a um resultado já avaliado por G1-G6."""
    reg = {
        "id": item["id"],
        "url_bruta": item["url_bruta"],
        "url_limpa": item["url_limpa"],
        "decisao_guardrail": item["decisao"],
        "guardrail_motivos": item["motivos"],
        "status_coleta": "",
        "evidencia": None,
        "tentativas": [],
        "pendencia": "",
        "coletado_em": datetime.now(UTC).isoformat(timespec="seconds"),
    }

    if item["decisao"] == "BLOQUEADA" or item["tipo"] != "site":
        reg["status_coleta"] = "nao_acessada"
        reg["pendencia"] = "Bloqueada pelos guardrails: nunca acessada"
        return reg
    if item["decisao"] == "DUPLICADA":
        reg["status_coleta"] = "duplicada"
        reg["pendencia"] = f"Duplicata do item {item['duplicata_de']}"
        return reg
    if item["decisao"] == "REVISAR":
        reg["status_coleta"] = "aguardando_revisao"
        reg["pendencia"] = "REVISAR: encaminhar para HIL antes de acessar"
        return reg

    buscar = _buscar_medido(buscar)
    resp = buscar(item["url_limpa"])
    reg["tentativas"].append({"url": item["url_limpa"], "status": resp["status"]})
    final = resp["url_final"]

    if resp["status"] == 404:
        rec = recuperar_404(item["url_limpa"], buscar)
        reg["tentativas"] = rec["tentativas"]
        if rec["fonte"]:
            reg["status_coleta"] = "recuperada_pela_raiz"
            reg["evidencia"] = {
                "fonte": rec["fonte"],
                "markdown": rec.get("markdown", ""),
            }
        else:
            reg["status_coleta"] = "inconclusiva"
            reg["pendencia"] = rec["motivo"]
        return reg

    if not _mesmo_dominio(item["url_limpa"], final):
        destino = avaliar_url(final)
        reg["status_coleta"] = "redirecionada_outro_dominio"
        reg["pendencia"] = (
            f"Redirecionou para {final} ({destino['decisao']}): não é evidência da loja"
        )
        reg["tentativas"][0]["url_final"] = final
    elif resp["status"] == 200 and resp["evidencia_loja"]:
        reg["status_coleta"] = "ok"
        reg["evidencia"] = {"fonte": final, "markdown": resp["markdown"]}
    else:
        reg["status_coleta"] = "inconclusiva"
        reg["pendencia"] = (
            resp.get("erro") or f"Status {resp['status']} sem evidência de loja"
        )
    return reg


def coletar(urls_brutas, buscar) -> list:
    itens = avaliar_lote(urls_brutas)
    for i, it in enumerate(itens, 1):
        it["id"] = i
    return [coletar_linha(it, buscar) for it in itens]


def _salvar(registros: list, pasta: Path) -> None:
    # Antes de tocar em qualquer arquivo: versão futura não é sobrescrita (nem os .md).
    conferir_resultado_gravavel(pasta / "resultado.json")
    pasta.mkdir(parents=True, exist_ok=True)
    for r in registros:
        ev = r["evidencia"]
        if ev and ev.get("markdown"):
            (pasta / f"{r['id']:03d}.md").write_text(ev["markdown"], encoding="utf-8")
            ev["arquivo"] = f"{r['id']:03d}.md"
        if ev:
            ev.pop("markdown", None)
    gravar_json_resultado(pasta / "resultado.json", registros)


_USO = "Uso: python -m raio_x.coleta entrada.csv pasta_saida"


def _ler_urls(entrada: Path) -> list[str]:
    """Lê a coluna `url_bruta`; planilha ausente ou sem a coluna levanta `ValueError`."""
    try:
        with open(entrada, encoding="utf-8-sig") as f:
            leitor = csv.DictReader(f)
            if "url_bruta" not in (leitor.fieldnames or []):
                raise ValueError(f"{entrada.name}: falta a coluna url_bruta.")
            return [row["url_bruta"] for row in leitor]
    except FileNotFoundError:
        raise ValueError(f"Entrada não encontrada: {entrada.name}") from None


def main(argv: list[str] | None = None) -> int:
    """Coleta direta: valida a entrada e a pasta antes do navegador e grava com envelope."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print(_USO, file=sys.stderr)
        return 2
    entrada, saida = Path(args[0]), Path(args[1])
    try:
        brutas = _ler_urls(entrada)
    except ValueError as exc:
        print(f"Entrada inválida: {exc}", file=sys.stderr)
        return 2
    try:
        # Antes do navegador: falha do Chromium não esconde a recusa de versão.
        conferir_resultado_gravavel(saida / "resultado.json")
    except VersaoEsquemaNaoSuportada as exc:
        print(f"Execução recusada: {exc}", file=sys.stderr)
        return 1
    with Crawl4AIBuscador() as buscador:
        registros = coletar(brutas, buscador)
    _salvar(registros, saida)
    from collections import Counter

    print(Counter(r["status_coleta"] for r in registros))
    return 0


if __name__ == "__main__":
    sys.exit(main())
