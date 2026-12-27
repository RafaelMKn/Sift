"""
coleta.py (antigo coleta_urls.py) — Coleta de sites por HTTP protegida pelos guardrails G1-G6 (guardrails_url.py).

Fluxo por linha da planilha:
    G1-G6 (guardrails_url.avaliar_lote) -> só APROVADA é acessada automaticamente
    -> buscador do conector de site (`raio_x.site.conector.BuscadorSite`, HTTP, sem navegador)
    -> verifica redirecionamento para outro domínio (G3/G4 no destino)
    -> se 404 em página interna, recuperar_404 (uma tentativa na raiz, mesmas verificações)

Um erro inesperado num site vira falha daquele site (`ERRO_INESPERADO`) e o lote continua;
cancelamento e interrupção se propagam. `coletar_isolada` é o único ponto dessa regra, usado por
`coletar`, pelo comando `coletar` (`pipeline.coletar_csv`) e pela tarefa da web em memória.

O resumo do comando e a tarefa da web em memória dizem quantos sites acessados falharam por esse
erro (`contar_erros_inesperados`); se todos falharam, o lote é falha, com os arquivos gravados.

Regras do spec (.scratch/coleta-de-urls/spec.md):
  - BLOQUEADA nunca é acessada; REVISAR espera uma pessoa (HIL) antes de ser acessada.
  - 200 sozinho não é evidência: precisa de conteúdo de loja e de domínio final igual ao original.
  - Redes sociais e marketplaces: a raiz identifica a plataforma, então não se tenta a raiz.
  - Nada aqui chama IA. A decisão de liberação por dimensão é outra etapa.

Uso:
    python -m raio_x.coleta entrada.csv pasta_saida     (coluna: url_bruta)

`resultado.json` é gravado no envelope de esquema vigente (`raio_x.arquivos`), de forma
atômica. Se a pasta já tem um `resultado.json` de versão mais nova, a coleta recusa antes
de abrir o buscador e não altera nada; o arquivo legado (sem envelope) é substituído.
"""

import csv
import logging
import sys
from collections.abc import Callable
from datetime import datetime, UTC
from pathlib import Path
from typing import Any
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
from raio_x.observabilidade import (
    NOME_LOGGER,
    configurar_logging,
    etapa_medida,
    registrar_pagina,
)

_LOG = logging.getLogger(f"{NOME_LOGGER}.coleta")
# Código fixo da falha de um site: nada do que a página ou a exceção dizem entra no registro.
ERRO_INESPERADO = "erro_inesperado_no_site"

# Situações de linha que nunca chegam ao buscador: não contam como site acessado.
STATUS_SEM_ACESSO = frozenset({"nao_acessada", "duplicada", "aguardando_revisao"})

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

# Construtores de site: o domínio é do construtor, e cada cliente tem o seu subdomínio.
# Só o bloqueio do CSV lê este conjunto; a coleta e a extração não mudam (#489).
CONSTRUTORES_DE_SITE = {
    "negocio.site",
    "wordpress.com",
    "canva.site",
    "lojaintegrada.com.br",
}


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


# -------------------------------------------------------------- pipeline
def _buscar_medido(buscar):
    """Conta cada resposta do buscador (inclusive as da recuperação de 404) como uma página."""

    def medido(url: str) -> dict:
        resp = buscar(url)
        registrar_pagina(len((resp.get("markdown") or "").encode("utf-8")))
        return resp

    return medido


def _registro(item: dict) -> dict:
    return {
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


@etapa_medida("coleta")
def coletar_linha(item: dict, buscar) -> dict:
    """Aplica a coleta a um resultado já avaliado por G1-G6."""
    reg = _registro(item)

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


def coletar_isolada(
    item: dict[str, Any], buscar: Callable[[str], dict[str, Any]]
) -> dict[str, Any]:
    """Um erro inesperado vira falha só deste site; cancelamento e interrupção não são `Exception`."""
    try:
        return coletar_linha(item, buscar)
    except Exception as erro:  # noqa: BLE001 — a mensagem pode trazer conteúdo da página.
        _LOG.warning(
            ERRO_INESPERADO,
            extra={"item": item["id"], "tipo_erro": type(erro).__name__},
        )
        return {
            **_registro(item),
            "status_coleta": "inconclusiva",
            "pendencia": ERRO_INESPERADO,
        }


def contar_erros_inesperados(registros: list[dict[str, Any]]) -> tuple[int, int]:
    """`(falhas, acessados)`: sites acessados e, deles, os que caíram em `ERRO_INESPERADO`."""
    acessados = [r for r in registros if r["status_coleta"] not in STATUS_SEM_ACESSO]
    falhas = sum(r["pendencia"] == ERRO_INESPERADO for r in acessados)
    return falhas, len(acessados)


def texto_erros_inesperados(falhas: int, acessados: int) -> str:
    """A contagem em texto para quem usa, sem o código interno."""
    sites = "site acessado" if acessados == 1 else "sites acessados"
    verbo = "falhou" if falhas == 1 else "falharam"
    return f"{falhas} de {acessados} {sites} {verbo} por erro inesperado."


def coletar(urls_brutas, buscar) -> list:
    """Coleta o lote; a falha de um site não derruba os outros (`ERRO_INESPERADO`)."""
    itens = avaliar_lote(urls_brutas)
    for i, it in enumerate(itens, 1):
        it["id"] = i
    return [coletar_isolada(it, buscar) for it in itens]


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
    """Coleta direta: valida a entrada e a pasta antes do buscador e grava com envelope."""
    configurar_logging()  # sem isso o aviso de `ERRO_INESPERADO` não chega ao terminal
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
        # Antes do buscador: uma falha dele não esconde a recusa de versão.
        conferir_resultado_gravavel(saida / "resultado.json")
    except VersaoEsquemaNaoSuportada as exc:
        print(f"Execução recusada: {exc}", file=sys.stderr)
        return 1
    # Importado aqui: `site` fica acima de `coleta` nas camadas (ignore_imports no .importlinter).
    from raio_x.site.conector import BuscadorSite

    with BuscadorSite() as buscador:
        registros = coletar(brutas, buscador)
    _salvar(registros, saida)
    from collections import Counter

    print(Counter(r["status_coleta"] for r in registros))
    falhas, acessados = contar_erros_inesperados(registros)
    if falhas:
        print(texto_erros_inesperados(falhas, acessados))
    return 1 if falhas and falhas == acessados else 0


if __name__ == "__main__":
    sys.exit(main())
