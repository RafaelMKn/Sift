"""
guardrails_url.py (antigo guardrile.py) — Guardrails de segurança para URLs extraídas de e-mails/planilhas.

Uso:
    from raio_x.guardrails_url import avaliar_url
    r = avaliar_url("HTTPS://WWW.GAMERLOJA-EXEMPLO.COM.BR/?utm_source=google")
    r["decisao"]   # "APROVADA" | "REVISAR" | "BLOQUEADA"
    r["url_limpa"] # https://www.gamerloja-exemplo.com.br/

Linha de comando:
    python -m raio_x.guardrails_url entrada.csv saida.csv           (relatório completo)
    python -m raio_x.guardrails_url entrada.csv saida.csv --final   (só URLs válidas, sem duplicatas)

Princípio: nada vira link clicável sem passar pelos guardrails.
  - BLOQUEADA -> nunca é clicável, nunca é acessada automaticamente.
  - REVISAR   -> clicável só depois de uma pessoa conferir.
  - APROVADA  -> pode ser clicável.
  - DUPLICADA -> mesmo domínio de um item anterior; não precisa de novo link.
"""

import csv
import ipaddress
import re
import sys
from collections.abc import Iterable
from typing import Any
from urllib.parse import SplitResult, urlsplit, urlunsplit, parse_qsl, urlencode

# ---------------------------------------------------------------- configuração
# Lista negra local. Fonte: lista "Evite esses Sites" do Procon-SP
# (https://sistemas.procon.sp.gov.br/evitesite/list/evitesites.php).
# Atualize periodicamente a partir da fonte oficial.
LISTA_NEGRA = {
    "123importados.com",
    "123multiofertas.com.br",
    "123multiofertas.net",
    "acessivelmodasbras.com.br",
    "agachecomercial.net",
    "cintosbyhi.com.br",
    "gelniche.com.br",
    "maximaeletrodomesticos.com.br",
}

# TLDs reservados (RFC 2606 / 6761): nunca são sites reais.
TLDS_RESERVADOS = {"example", "invalid", "test", "localhost", "local"}

# TLDs comuns fora de e-commerce: sinal informativo leve, sem bloqueio nem revisão.
TLDS_INFORMATIVOS = {"site", "online", "org", "org.br", "info"}

# Redes sociais: não são a loja; tratar como perfil, não como URL de compra.
DOMINIOS_SOCIAIS = {
    "instagram.com",
    "facebook.com",
    "tiktok.com",
    "x.com",
    "twitter.com",
    "linktr.ee",
    "wa.me",
    "whatsapp.com",
}

# Parâmetros de rastreamento a remover.
PARAMS_RASTREIO = re.compile(
    r"^(utm_[a-z]+|gclid|fbclid|msclkid|mc_eid|mc_cid|igshid|_ga)$", re.I
)

# Palavras típicas de phishing no host.
PALAVRAS_SUSPEITAS = (
    "login",
    "verifica",
    "verify",
    "secure",
    "seguro",
    "conta",
    "account",
    "update",
    "atualiza",
    "senha",
    "password",
    "pix",
    "premio",
    "gratis",
    "brinde",
)

# Caminhos que parecem placeholder/copiados de outro site.
CAMINHOS_SUSPEITOS = (
    re.compile(r"/produto/1234\d*"),
    re.compile(r"/feminino/novidades"),
)

RE_EMAIL = re.compile(r"^[^@\s/]+@[^@\s/]+\.[a-z]{2,}$", re.I)
RE_HANDLE = re.compile(r"^@[\w.]+$")
RE_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


_SLDS_COMPOSTOS = {"com", "net", "org", "ind", "art", "eco", "med", "gov", "edu"}


def _sufixo(host: str) -> str:
    partes = host.split(".")
    if len(partes) >= 3 and partes[-2] in _SLDS_COMPOSTOS and len(partes[-1]) == 2:
        return ".".join(partes[-2:])
    return partes[-1]


def _dominio_registravel(host: str) -> str:
    """Aproximação simples: últimos 3 rótulos para *.com.br e similares, senão 2."""
    partes = host.split(".")
    if len(partes) >= 3 and partes[-2] in _SLDS_COMPOSTOS and len(partes[-1]) == 2:
        return ".".join(partes[-3:])
    return ".".join(partes[-2:])


URL_OMITIDA = "[URL omitida]"
MOTIVO_URL_ILEGIVEL = "URL malformada: não foi possível interpretar"


def url_para_registro(texto: str) -> str:
    """Omite toda a entrada se ela não puder ser gravada em UTF-8."""
    try:
        texto.encode("utf-8")
    except UnicodeEncodeError:
        return URL_OMITIDA
    return texto


def interpretar_url(
    original: str, info: list[str]
) -> tuple[SplitResult, int | None] | None:
    """G2 — partes e porta da URL, ou None quando o texto não pode ser interpretado."""
    if original == URL_OMITIDA:
        return None
    texto = original
    if not re.match(r"^[a-z][a-z0-9+.-]*://", texto, re.I):
        texto = "https://" + texto
        info.append("Sem protocolo: assumido https")
    try:
        partes = urlsplit(texto)
        return partes, partes.port
    except ValueError:
        return None


def avaliar_url(bruta: str) -> dict:
    alertas: list[str] = []
    bloqueios: list[str] = []
    info: list[str] = []
    original = url_para_registro((bruta or "").strip())
    r = {
        "url_bruta": original,
        "url_limpa": "",
        "dominio": "",
        "tipo": "",
        "decisao": "",
        "motivos": "",
    }

    # G1 — tipo de entrada
    if not original:
        bloqueios.append("Entrada vazia")
    elif RE_EMAIL.match(original):
        r["tipo"] = "e-mail"
        bloqueios.append("É um endereço de e-mail, não uma URL")
    elif RE_HANDLE.match(original):
        r["tipo"] = "perfil social"
        bloqueios.append(f"É um @perfil ({original}), não uma URL de site")
    if r["tipo"] or bloqueios:
        r["decisao"] = "BLOQUEADA" if bloqueios else "REVISAR"
        r["motivos"] = "; ".join(bloqueios + alertas)
        return r

    # G2 — normalização de esquema
    interpretada = interpretar_url(original, info)
    if interpretada is None:
        r["decisao"], r["motivos"] = "BLOQUEADA", MOTIVO_URL_ILEGIVEL
        return r
    partes, porta = interpretada
    esquema = partes.scheme.lower()
    if esquema not in ("http", "https"):
        bloqueios.append(f"Protocolo não permitido: {esquema}")
    elif esquema == "http":
        info.append("Veio em http (sem criptografia): forçado https")
    esquema = "https"

    # G3 — host
    if partes.username or partes.password:
        bloqueios.append(
            "URL contém usuário/senha antes do domínio (técnica de phishing)"
        )
    if porta and porta not in (443,):
        bloqueios.append(f"Porta incomum: {porta}")
    host = (partes.hostname or "").rstrip(".").lower()
    try:
        ipaddress.ip_address(host)
        bloqueios.append("Domínio é um endereço IP")
    except ValueError:
        pass
    if "xn--" in host:
        alertas.append(
            "Domínio em punycode (possível imitação com caracteres parecidos)"
        )
    rotulos = host.split(".")
    if (
        len(rotulos) < 2
        or not all(RE_LABEL.match(rotulo) for rotulo in rotulos)
        or len(host) > 253
    ):
        bloqueios.append("Domínio com formato inválido")
    elif rotulos[-1] in TLDS_RESERVADOS:
        bloqueios.append(f"Domínio reservado/inexistente (.{rotulos[-1]})")
    else:
        suf = _sufixo(host)
        if suf in TLDS_INFORMATIVOS:
            info.append(f"TLD informativo (.{suf}): comum fora de e-commerce")

    dominio = _dominio_registravel(host) if host else ""
    r["dominio"] = dominio

    # G4 — reputação
    if dominio in LISTA_NEGRA:
        bloqueios.append("Consta na lista 'Evite esses Sites' do Procon-SP")
    if dominio in DOMINIOS_SOCIAIS:
        r["tipo"] = "perfil social"
        bloqueios.append("É perfil de rede social, não o site da loja")
    if any(p in host for p in PALAVRAS_SUSPEITAS):
        alertas.append("Domínio contém palavra típica de phishing")
    if dominio and dominio.split(".")[0].startswith(tuple("0123456789")):
        alertas.append("Domínio começa com números (padrão comum em lojas falsas)")

    # G5 — limpeza de caminho/consulta
    caminho = partes.path or "/"
    if any(rx.search(caminho) for rx in CAMINHOS_SUSPEITOS):
        info.append(f"Caminho suspeito removido ({caminho}): usada a página inicial")
        caminho, partes = "/", partes._replace(query="")
    query = [
        (k, v)
        for k, v in parse_qsl(partes.query, keep_blank_values=True)
        if not PARAMS_RASTREIO.match(k)
    ]
    if len(query) != len(parse_qsl(partes.query, keep_blank_values=True)):
        alertas_rastreio = True
    else:
        alertas_rastreio = False
    if partes.fragment:
        pass  # âncoras (#home) são descartadas sem alerta

    netloc = host
    r["url_limpa"] = (
        urlunsplit((esquema, netloc, caminho, urlencode(query), "")) if host else ""
    )
    if not r["tipo"]:
        r["tipo"] = "site"

    if alertas_rastreio:
        info.append("Parâmetros de rastreio removidos")
    if bloqueios:
        r["decisao"] = "BLOQUEADA"
    elif alertas:
        r["decisao"] = "REVISAR"
    else:
        r["decisao"] = "APROVADA"
    r["motivos"] = "; ".join(bloqueios + alertas + info)
    return r


def avaliar_lote(linhas: Iterable[str]) -> list[dict[str, Any]]:
    """Avalia vários itens e marca duplicatas pelo domínio (G6)."""
    vistos: dict[str, int] = {}
    saida = []
    for i, bruta in enumerate(linhas, 1):
        r = avaliar_url(bruta)
        chave = r["dominio"]
        if chave and chave in vistos and r["tipo"] == "site":
            r["motivos"] = "; ".join(
                filter(None, [r["motivos"], f"Duplicata do item {vistos[chave]}"])
            )
            r["duplicata_de"] = vistos[chave]
            if r["decisao"] != "BLOQUEADA":
                r["decisao"] = "DUPLICADA"
        else:
            r["duplicata_de"] = ""
            if chave:
                vistos[chave] = i
        saida.append(r)
    return saida


def lista_final(linhas):
    """G8 — Só URLs de site, sem bloqueadas e sem duplicatas (fica a 1ª ocorrência)."""
    return [
        r
        for r in avaliar_lote(linhas)
        if r["decisao"] in ("APROVADA", "REVISAR") and r["tipo"] == "site"
    ]


if __name__ == "__main__":
    entrada, saida = sys.argv[1], sys.argv[2]
    with open(entrada, encoding="utf-8") as f:
        brutas = [row["url_bruta"] for row in csv.DictReader(f)]
    res = lista_final(brutas) if "--final" in sys.argv else avaliar_lote(brutas)
    with open(saida, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(res[0].keys()))
        w.writeheader()
        w.writerows(res)
    from collections import Counter

    print(Counter(r["decisao"] for r in res))
