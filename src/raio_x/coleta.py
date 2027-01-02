"""
coleta.py (antigo coleta_urls.py) — Coleta de sites por HTTP protegida pelos guardrails G1-G6 (guardrails_url.py).

Fluxo por linha da planilha:
    G1-G6 (guardrails_url.avaliar_lote) -> só APROVADA é acessada automaticamente
    -> buscador do conector de site (`raio_x.site.conector.BuscadorSite`, HTTP, sem navegador)
    -> verifica redirecionamento para outro domínio (G3/G4 no destino)
    -> se 404 em página interna, recuperar_404 (uma tentativa na raiz, mesmas verificações)
    -> páginas do site além da inicial que o buscador já trouxe: o texto é guardado em `md/`,
       sem contatos, para a análise (nenhuma busca a mais)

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
import hashlib
import logging
import os
import re
import sys
import zlib
from collections.abc import Callable, Iterable
from datetime import datetime, UTC
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit, urlunsplit

from raio_x.arquivos import (
    VersaoEsquemaNaoSuportada,
    conferir_resultado_gravavel,
    gravar_bytes_atomico,
    gravar_json_resultado,
)
from raio_x.guardrails_crawl import analisar_conteudo
from raio_x.guardrails_url import (
    DOMINIOS_SOCIAIS,
    _dominio_registravel,
    avaliar_lote,
    avaliar_url,
)
from raio_x.mascara_cpf import CPF_MASCARA, cortar_pagina, limpar_contatos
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

# Páginas do site além da inicial que o registro guarda, uma por categoria do conector.
MAX_PAGINAS_EXTRAS = 4
# O que a limpeza deixa no lugar do que tira: sozinhas, essas marcas não são texto da página.
_MARCAS = ("[contato]", "[número]", CPF_MASCARA, "[TRECHO REMOVIDO PELO GUARDRAIL]")
# Nome em `md/` do texto de uma página extra, e o do temporário dele: registro e endereço
# resumidos.
_NOME_EXTRA = re.compile(
    r"\.?pagina-([0-9a-f]{16})-[0-9a-f]{16}\.txt(?:\.[0-9a-f]{32}\.tmp)?"
)
# `%uXXXX`: o endereço como o `escape()` do JavaScript também escreve.
_PORCENTO_U = re.compile(r"%u([0-9a-fA-F]{4})")
# Codificações de endereço, uma dentro da outra, que são desfeitas e conferidas; o mesmo
# número de `execucao/exclusao_contato.py`.
_CAMADAS = 5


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
        r["paginas"] = resp.get("paginas") or []
    return r


# ---------------------------------------------------------- páginas além da inicial
def _endereco(url: str) -> str:
    """O endereço sem a âncora e a barra final: o que distingue uma página de outra."""
    return url.split("#", 1)[0].rstrip("/")


def _decodificado(texto: str) -> str:
    """O endereço decodificado, como a exclusão de contatos o lê."""
    texto = _PORCENTO_U.sub(lambda achado: chr(int(achado[1], 16)), texto)
    return unquote(texto).encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _decodificacoes(texto: str) -> list[str]:
    """O texto como está e a cada decodificação, até parar de mudar ou passar de `_CAMADAS`."""
    voltas = [texto]
    while len(voltas) <= _CAMADAS + 1:
        seguinte = _decodificado(voltas[-1])
        if seguinte == voltas[-1]:
            break
        voltas.append(seguinte)
    return voltas


def _subdominio(url: str) -> str:
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    return host.removesuffix(_dominio_registravel(host)).rstrip(".")


def _contato_no_endereco(url: str, inicial: str) -> bool:
    """A limpeza mudaria o endereço? Protocolo, `www.` e domínio não entram na conferência."""
    partes = urlsplit(url)
    # Usuário ou senha antes do domínio também deixa a página de fora.
    if "@" in partes.netloc:
        return True
    alheios = [urlunsplit(("", "", partes.path, partes.query, partes.fragment))]
    if _subdominio(url) != _subdominio(inicial):
        alheios.append(_subdominio(url))
    for parte in alheios:
        voltas = _decodificacoes(parte)
        # Ainda muda depois da última volta aceita: a página fica de fora.
        if len(voltas) > _CAMADAS + 1:
            return True
        if any(limpar_contatos(volta) != volta for volta in voltas):
            return True
    return False


def _texto_da_extra(bruto: str) -> str:
    """O texto de uma página extra pronto para guardar; "" deixa a página de fora."""
    # Nesta ordem: corte, conferência, limpeza dos contatos e só então o que sobrou.
    cortado = cortar_pagina(bruto)
    if not cortado.strip():
        return ""
    sinais, limpo = analisar_conteudo(cortado)
    if sinais["sinais_erro"]:
        return ""
    limpo = limpar_contatos(limpo)
    sobra = limpo
    for marca in _MARCAS:
        sobra = sobra.replace(marca, "")
    return limpo if any(c.isalnum() for c in sobra) else ""


def _paginas_extras(resp: dict, inicial: str) -> list[dict]:
    """As páginas da resposta além da inicial que o registro guarda, na ordem de leitura."""
    vistos = {_endereco(inicial)}
    extras: list[dict] = []
    for pagina in resp.get("paginas") or []:
        url, bruto = pagina["url"], pagina.get("markdown") or ""
        if pagina.get("erro") or pagina.get("status") != 200:
            continue
        # Sem texto não há o que guardar, e o endereço da página nem é conferido.
        if not bruto or bruto.isspace():
            continue
        if (
            _endereco(url) in vistos
            or not _mesmo_dominio(inicial, url)
            or _contato_no_endereco(url, inicial)
        ):
            continue
        texto = _texto_da_extra(bruto)
        if texto:
            vistos.add(_endereco(url))
            # Comprimido até ir para o arquivo: o lote mantém todos os registros na memória.
            extras.append(
                {"fonte": url, "markdown": zlib.compress(texto.encode("utf-8"), 1)}
            )
        if len(extras) == MAX_PAGINAS_EXTRAS:
            break
    return extras


def _evidencia(fonte: str, markdown: str, resp: dict) -> dict:
    """A evidência do registro; `paginas` só existe quando alguma página extra é guardada."""
    extras = _paginas_extras(resp, fonte)
    return {
        "fonte": fonte,
        "markdown": markdown,
        **({"paginas": extras} if extras else {}),
    }


def _resumo(valor: object) -> str:
    return hashlib.sha256(str(valor).encode("utf-8", "replace")).hexdigest()[:16]


def gravar_paginas_extras(pasta: Path, registro: dict) -> None:
    """Leva o texto das páginas extras para `md/`; no registro fica só o nome do arquivo."""
    for pagina in (registro.get("evidencia") or {}).get("paginas") or []:
        if "markdown" not in pagina:
            continue
        # `.txt`: não colide com o `.md` da página inicial de registro nenhum.
        nome = f"md/pagina-{_resumo(registro['id'])}-{_resumo(pagina['fonte'])}.txt"
        gravar_bytes_atomico(pasta / nome, zlib.decompress(pagina["markdown"]))
        del pagina["markdown"]
        pagina["arquivo"] = nome


def remover_paginas_antigas(pasta: Path, registros: Iterable[dict]) -> None:
    """Apaga, pelo nome, os extras de coletas anteriores destes registros (os não citados)."""
    registros = list(registros)
    donos = {_resumo(r["id"]) for r in registros}
    citados = {
        pagina.get("arquivo")
        for r in registros
        for pagina in (r.get("evidencia") or {}).get("paginas") or []
    }
    try:
        nomes = os.listdir(pasta / "md")
    except FileNotFoundError:
        return
    for nome in nomes:
        achado = _NOME_EXTRA.fullmatch(nome)
        if achado and achado[1] in donos and f"md/{nome}" not in citados:
            (pasta / "md" / nome).unlink(missing_ok=True)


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
            reg["evidencia"] = _evidencia(rec["fonte"], rec.get("markdown", ""), rec)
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
        reg["evidencia"] = _evidencia(final, resp["markdown"], resp)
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
        gravar_paginas_extras(pasta, r)
    gravar_json_resultado(pasta / "resultado.json", registros)
    remover_paginas_antigas(pasta, registros)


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
