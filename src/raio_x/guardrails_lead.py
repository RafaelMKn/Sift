"""
guardrails_lead.py — Guardrails de entrada de leads do Sift

ETAPA 1  Porta de entrada   (síncrona, segundos)  -> o agente de IA valida URL e domínio
         e libera ou não o primeiro contato.
ETAPA 2  Reputação / due diligence (assíncrona)   -> Procon-SP, Reclame Aqui, CNPJ,
         idade do domínio, listas de phishing.
ETAPA 3  Roteamento
         SE todos os guardrails passaram  -> lead categorizado + raio-x (4 lentes) -> time
         SE algum guardrail falhou        -> Human in the loop (HITL) com a evidência

Uso offline (só regras, sem internet):
    python -m raio_x.guardrails_lead entrada.csv saida.csv
Uso completo (com checagens online da etapa 1 e 2):
    python -m raio_x.guardrails_lead entrada.csv saida.csv --online
    (opcional) export SAFE_BROWSING_KEY=...  para Google Safe Browsing

Decisões:
    APROVADA   -> segue para categorização / raio-x
    HITL       -> abre uma solicitação para analista humano (com motivo e prova);
                  a aprovação dele vai para aprovacoes_hitl.csv e vale só para aquele guardrail, com prazo
    BLOQUEADA  -> não é contatado, nunca vira link clicável
    DUPLICADA  -> mesmo domínio de um lead anterior; descartada
"""

import csv
import datetime as dt
import ipaddress
import json
import os
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from raio_x.empresas import IdentidadeInvalida
from raio_x.guardrails_url import (
    MOTIVO_URL_ILEGIVEL,
    interpretar_url,
    url_para_registro,
)
from raio_x.site.consulta_brasilapi import SITUACOES, consultar_situacao

# =========================================================== CONFIGURAÇÃO
# Lista "Evite esses Sites" do Procon-SP (atualizar pela fonte oficial:
# https://sistemas.procon.sp.gov.br/evitesite/list/evitesites.php)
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

# Aprovações de analista (saída do HITL). NÃO é passe livre:
#  - todo lead novo passa de novo pelas etapas 1 e 2, inclusive do mesmo domínio;
#  - a aprovação só libera o guardrail que o analista conferiu (ex.: G4b), naquele domínio;
#  - vence depois de `validade_dias`; vencida, o lead volta para a fila humana;
#  - nunca libera um BLOQUEIO (Procon, CNPJ inativo, domínio reservado...).
# Colunas: dominio,guardrail,analista,data,validade_dias,evidencia
_DADOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "data")
APROVACOES_ARQUIVO = os.environ.get(
    "APROVACOES", os.path.join(_DADOS, "aprovacoes_hitl.csv")
)
# Falhas observadas por pessoas (site não abre, erro, certificado) -> sempre HITL.
# Colunas: dominio,guardrail,evidencia,data,fonte
EVIDENCIAS_ARQUIVO = os.environ.get(
    "EVIDENCIAS", os.path.join(_DADOS, "evidencias_hitl.csv")
)

TLDS_RESERVADOS = {"example", "invalid", "test", "localhost", "local"}
# Terminações esperadas (e-commerce, corporativo, SaaS, clínicas).
TLDS_ESPERADOS = {
    "com.br",
    "com",
    "net.br",
    "ind.br",
    "art.br",
    "eco.br",
    "io",
    "ai",
    "app",
    "dev",
    "med.br",
    "net",
    "co",
    "tech",
}
# Terminações informativas comuns fora de e-commerce (SaaS, serviços, ONGs, portais).
TLDS_INFORMATIVOS = {"site", "online", "org", "org.br", "info"}
# Terminações suspeitas para site do lead ou muito usadas em golpes.
TLDS_RISCO = {
    "ong",
    "ngo",
    "xyz",
    "top",
    "icu",
    "click",
    "buzz",
    "live",
    "cfd",
    "sbs",
    "rest",
    "monster",
    "tk",
}

DOMINIOS_SOCIAIS = {
    "instagram.com",
    "facebook.com",
    "tiktok.com",
    "x.com",
    "twitter.com",
    "linktr.ee",
    "wa.me",
    "whatsapp.com",
    "youtube.com",
}

PALAVRAS_PHISHING = (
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
    "oficial-",
    "-oficial",
)

# Começos de sílaba que existem em português; "fv", "vx", "qz"... não existem.
ENCONTROS_PT = {
    "bl",
    "br",
    "cl",
    "cr",
    "dr",
    "fl",
    "fr",
    "gl",
    "gr",
    "pl",
    "pr",
    "tr",
    "vr",
    "ch",
    "lh",
    "nh",
    "ps",
    "pn",
    "gn",
    "sh",
    "th",
    "st",
    "sp",
    "sk",
    "sm",
}
VOGAIS = set("aeiouy")

RE_EMAIL = re.compile(r"^[^@\s/]+@[^@\s/]+\.[a-z]{2,}$", re.I)
RE_HANDLE = re.compile(r"^@[\w.]+$")
RE_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


# =========================================================== AUXILIARES
def carregar_aprovacoes(hoje=None):
    """Retorna {(dominio, guardrail): linha} só com aprovações dentro da validade."""
    hoje = hoje or dt.date.today()
    validas = {}
    try:
        with open(APROVACOES_ARQUIVO, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                data = dt.datetime.strptime(row["data"], "%d/%m/%Y").date()
                vence = data + dt.timedelta(days=int(row.get("validade_dias") or 90))
                if hoje <= vence:
                    row["vence"] = vence.strftime("%d/%m/%Y")
                    validas[(row["dominio"].lower(), row["guardrail"])] = row
    except FileNotFoundError:
        pass
    return validas


def aplicar_aprovacoes(r, aprovacoes):
    """Troca HITL por INFO só onde existe aprovação válida para aquele guardrail."""
    novos = []
    for sev, g, msg in r["achados"]:
        ap = aprovacoes.get((r["dominio"], g))
        if sev == "HITL" and ap:
            novos.append(
                (
                    "INFO",
                    g,
                    f"{msg} -> liberado por {ap['analista']} em {ap['data']} (vale até {ap['vence']})",
                )
            )
        else:
            novos.append((sev, g, msg))
    r["achados"] = novos


def carregar_evidencias():
    try:
        with open(EVIDENCIAS_ARQUIVO, encoding="utf-8") as f:
            ev = {}
            for row in csv.DictReader(f):
                ev.setdefault(row["dominio"].lower(), []).append(row)
            return ev
    except FileNotFoundError:
        return {}


def sufixo(host):
    p = host.split(".")
    if (
        len(p) >= 3
        and len(p[-1]) == 2
        and p[-2] in {"com", "net", "org", "ind", "art", "eco", "med", "gov", "edu"}
    ):
        return ".".join(p[-2:])
    return p[-1]


def dominio_registravel(host):
    suf = sufixo(host)
    resto = host[: -len(suf) - 1].split(".")
    return f"{resto[-1]}.{suf}" if resto and resto[-1] else host


def nome_aleatorio(nome):
    """Heurística para nomes sem sentido como 'fveap'. Retorna o motivo ou ''."""
    n = nome.replace("-", "")
    if not n.isalpha() or len(n) > 8:
        return ""
    vog = sum(c in VOGAIS for c in n) / len(n)
    if n[0] not in VOGAIS and n[1] not in VOGAIS and n[:2] not in ENCONTROS_PT:
        return f"nome começa com encontro de consoantes que não existe em português ('{n[:2]}')"
    if vog < 0.25:
        return f"nome quase sem vogais ('{n}')"
    return ""


# =========================================================== ETAPA 1 — PORTA DE ENTRADA
def etapa1_offline(bruta):
    """Regras que não precisam de internet. Retorna dict com url_limpa, dominio e achados."""
    achados = []  # (gravidade, guardrail, mensagem)  gravidade: BLOQUEIO | HITL | INFO
    r = {
        "url_bruta": url_para_registro((bruta or "").strip()),
        "url_limpa": "",
        "dominio": "",
        "achados": achados,
    }
    t = r["url_bruta"]

    # G1 — tipo de entrada: só URL de site
    if not t:
        achados.append(("BLOQUEIO", "G1", "Entrada vazia"))
        return r
    if RE_EMAIL.match(t):
        achados.append(("BLOQUEIO", "G1", "É um e-mail, não uma URL de site"))
        return r
    if RE_HANDLE.match(t):
        achados.append(("BLOQUEIO", "G1", f"É um @perfil ({t}), não uma URL de site"))
        return r

    # G2 — protocolo
    info = []
    interpretada = interpretar_url(t, info)
    if interpretada is None:
        achados.append(("BLOQUEIO", "G2", MOTIVO_URL_ILEGIVEL))
        return r
    p, porta = interpretada
    achados.extend(("INFO", "G2", ajuste) for ajuste in info)
    if p.scheme.lower() not in ("http", "https"):
        achados.append(("BLOQUEIO", "G2", f"Protocolo não permitido: {p.scheme}"))
        return r
    if p.scheme.lower() == "http":
        achados.append(("INFO", "G2", "Veio em http: forçado https"))

    # G3 — formato do domínio
    host = (p.hostname or "").rstrip(".").lower()
    if p.username or p.password:
        achados.append(
            ("BLOQUEIO", "G3", "Usuário/senha antes do domínio (técnica de phishing)")
        )
    if porta and porta != 443:
        achados.append(("BLOQUEIO", "G3", f"Porta incomum: {porta}"))
    try:
        ipaddress.ip_address(host)
        achados.append(("BLOQUEIO", "G3", "Domínio é um endereço IP"))
        return r
    except ValueError:
        pass
    rot = host.split(".")
    if len(rot) < 2 or not all(RE_LABEL.match(x) for x in rot):
        achados.append(("BLOQUEIO", "G3", "Domínio com formato inválido"))
        return r
    if rot[-1] in TLDS_RESERVADOS:
        achados.append(
            ("BLOQUEIO", "G3", f"Domínio reservado, não existe (.{rot[-1]})")
        )
    if "xn--" in host:
        achados.append(
            ("HITL", "G3", "Domínio em punycode (pode imitar letras de outra marca)")
        )

    dom = dominio_registravel(host)
    suf, nome = sufixo(host), dom.split(".")[0]
    r["dominio"] = dom

    # G4 — reputação local
    if dom in LISTA_NEGRA:
        achados.append(
            ("BLOQUEIO", "G4", "Consta na lista 'Evite esses Sites' do Procon-SP")
        )
    if dom in DOMINIOS_SOCIAIS:
        achados.append(
            ("BLOQUEIO", "G1", "Perfil de rede social, não é o site da loja")
        )
    if any(w in host for w in PALAVRAS_PHISHING):
        achados.append(("HITL", "G4", "Domínio contém palavra típica de phishing"))

    # G4b — padrão de domínio falso (ex.: fveap.org).
    if True:
        aleat = nome_aleatorio(nome)
        risco_tld = suf in TLDS_RISCO
        info_tld = suf in TLDS_INFORMATIVOS
        fora_padrao = suf not in TLDS_ESPERADOS and not risco_tld and not info_tld
        if nome[:1].isdigit():
            achados.append(
                (
                    "HITL",
                    "G4b",
                    "Nome começa com números (padrão comum em lojas falsas)",
                )
            )
        if aleat and risco_tld:
            achados.append(
                (
                    "BLOQUEIO",
                    "G4b",
                    f"Domínio com cara de falso: {aleat} + terminação .{suf} suspeita para site do lead",
                )
            )
        else:
            if aleat:
                achados.append(("HITL", "G4b", f"Nome suspeito: {aleat}"))
            if risco_tld:
                achados.append(
                    ("HITL", "G4b", f"Terminação .{suf} suspeita para site do lead")
                )
            elif info_tld:
                achados.append(
                    (
                        "INFO",
                        "G4b",
                        f"Terminação .{suf} informativa (comum fora de e-commerce)",
                    )
                )
            elif fora_padrao:
                achados.append(
                    ("INFO", "G4b", f"Terminação .{suf} fora dos padrões comuns")
                )

    # G5 — URL limpa = só a página inicial (sem promoção, categoria, produto ou rastreio)
    if p.path not in ("", "/") or p.query or p.fragment:
        partes = [x for x in (p.path.strip("/"), p.query, p.fragment) if x]
        achados.append(("INFO", "G5", "Removido: " + " | ".join(partes)))
    r["url_limpa"] = f"https://{host}/"
    return r


def etapa1_online(r, timeout=8):
    """DNS, HTTP e certificado. Precisa de internet. Qualquer falha -> HITL."""
    a = r["achados"]
    host = urlsplit(r["url_limpa"]).hostname
    # G9 — DNS
    try:
        socket.getaddrinfo(host, 443)
    except socket.gaierror:
        a.append(
            ("HITL", "G9", "Domínio não resolve no DNS (site não existe ou saiu do ar)")
        )
        return r
    # G10 — certificado TLS
    try:
        ctx = ssl.create_default_context()
        with (
            socket.create_connection((host, 443), timeout=timeout) as s,
            ctx.wrap_socket(s, server_hostname=host) as ss,
        ):
            cert = ss.getpeercert()
        vence = dt.datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z")
        if (vence - dt.datetime.utcnow()).days < 7:
            a.append(("HITL", "G10", f"Certificado vence em {vence:%d/%m/%Y}"))
    except ssl.SSLCertVerificationError as e:
        a.append(("HITL", "G10", f"Certificado inválido: {e.verify_message}"))
    except (TimeoutError, OSError) as e:
        a.append(
            ("HITL", "G10", f"Sem conexão segura na porta 443: {e.__class__.__name__}")
        )
    # G11 — resposta HTTP e redirecionamento
    try:
        req = urllib.request.Request(  # noqa: S310 — url_limpa vem da triagem de esquemas da etapa offline.
            r["url_limpa"], headers={"User-Agent": "Mozilla/5.0 (Sift-Guardrail)"}
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — usa a URL triada acima.
            final = urlsplit(resp.geturl()).hostname or ""
            corpo = resp.read(200_000)
            if dominio_registravel(final) != r["dominio"]:
                a.append(("HITL", "G11", f"Redireciona para outro domínio: {final}"))
            if len(corpo) < 500:
                a.append(
                    ("HITL", "G11", "Página praticamente vazia (não abre conteúdo)")
                )
    except urllib.error.HTTPError as e:
        a.append(("HITL", "G11", f"Site responde com erro HTTP {e.code}"))
    except Exception as e:  # noqa: BLE001 — resposta inconclusiva vira revisão humana, não aprovação.
        a.append(("HITL", "G11", f"Site não abre: {e.__class__.__name__}"))
    return r


# =========================================================== ETAPA 2 — REPUTAÇÃO
def _get_json(url, timeout=10, metodo="GET", corpo=None):
    req = urllib.request.Request(  # noqa: S310 — os chamadores internos montam URLs com bases HTTPS fixas.
        url,
        method=metodo,
        data=corpo,
        headers={"User-Agent": "Sift-Guardrail", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — usa a requisição HTTPS acima.
        return json.loads(resp.read())


class _SemRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _Corpo:
    def __init__(self, resposta):
        self._resposta = resposta

    def __iter__(self):
        return iter(lambda: self._resposta.read1(65536), b"")

    def close(self):
        self._resposta.close()


def transporte_brasilapi(url, prazo_s):
    """Transporte da consulta de CNPJ: um GET, sem seguir redirect e sem cache."""
    req = urllib.request.Request(  # noqa: S310 — host HTTPS fixo, montado pela consulta.
        url, headers={"User-Agent": "Sift-Guardrail"}
    )
    try:
        resposta = urllib.request.build_opener(_SemRedirect).open(req, timeout=prazo_s)
    except urllib.error.HTTPError as e:
        e.close()
        return e.code, ()
    except urllib.error.URLError as e:
        if isinstance(e.reason, TimeoutError):
            raise TimeoutError from None
        raise
    return resposta.status, _Corpo(resposta)


def _g13_cnpj(r, cnpj, exibir):
    """G13 — CNPJ, pela consulta avulsa da BrasilAPI (#271).

    A resposta não é guardada (P8): `provas` leva só o resultado da checagem. Situação, data
    de abertura e CNAE vão apenas para `exibir`, a tela de quem pediu a consulta.
    """
    a, prova = r["achados"], r["provas"]
    prova["cnpj"] = "não verificado"
    try:
        resultado = consultar_situacao(
            cnpj,
            transporte=transporte_brasilapi,
            relogio=time.monotonic,
            dormir=time.sleep,
            ativada=True,
        )
    except IdentidadeInvalida:
        a.append(("HITL", "G13", "CNPJ não consultado (CNPJ inválido)"))
        return
    c = resultado.dados
    if c is None:
        a.append(("HITL", "G13", f"CNPJ não consultado ({resultado.codigo})"))
        return
    if exibir is not None:
        if c.situacao is None:
            situacao = "não informada"
        else:
            situacao = c.situacao if c.situacao in SITUACOES else "não reconhecida"
        exibir(
            f"CNPJ: situação {situacao}"
            f" · aberto em {c.data_abertura or 'não informado'}"
            f" · CNAE {c.cnae_principal or 'não informado'}"
        )
    if c.situacao is None:
        # A fonte não disse que a empresa está inativa: não vira "não ativo".
        a.append(("HITL", "G13", "CNPJ não verificado (situação não informada)"))
        return
    if c.situacao == "ATIVA":
        prova["cnpj"] = "ativo"
        return
    prova["cnpj"] = "não ativo"
    a.append(("BLOQUEIO", "G13", "CNPJ não ativo"))


def etapa2_reputacao(r, cnpj=None, exibir=None):
    """Due diligence. Cada fonte que falhar vira HITL; nunca aprova sozinha."""
    a, dom = r["achados"], r["dominio"]
    prova = r.setdefault("provas", {})

    # G12 — idade do domínio (RDAP). .br usa o Registro.br; o resto, rdap.org
    base = (
        "https://rdap.registro.br/domain/"
        if dom.endswith(".br")
        else "https://rdap.org/domain/"
    )
    try:
        d = _get_json(base + dom)
        criado = next(
            e["eventDate"]
            for e in d.get("events", [])
            if e["eventAction"] == "registration"
        )
        idade = (
            dt.datetime.now(dt.UTC)
            - dt.datetime.fromisoformat(criado.replace("Z", "+00:00"))
        ).days
        prova["rdap"] = f"{base}{dom} · registrado em {criado[:10]} ({idade} dias)"
        if idade < 30:
            a.append(("BLOQUEIO", "G12", f"Domínio criado há {idade} dias"))
        elif idade < 180:
            a.append(("HITL", "G12", f"Domínio novo: {idade} dias"))
        # Em .br o RDAP traz o titular: confere com o CNPJ informado pelo lead
        if cnpj and dom.endswith(".br"):
            ids = json.dumps(d.get("entities", []))
            if re.sub(r"\D", "", cnpj) not in re.sub(r"\D", "", ids):
                a.append(
                    (
                        "HITL",
                        "G12",
                        "CNPJ do titular do domínio diferente do CNPJ do lead",
                    )
                )
    except Exception as e:  # noqa: BLE001 — RDAP inconclusivo exige revisão humana.
        a.append(
            (
                "HITL",
                "G12",
                f"Não foi possível consultar a idade do domínio ({e.__class__.__name__})",
            )
        )

    if cnpj:
        _g13_cnpj(r, cnpj, exibir)
    else:
        a.append(("HITL", "G13", "Lead sem CNPJ informado"))

    # G14 — listas de phishing/malware (Google Safe Browsing, se houver chave)
    chave = os.environ.get("SAFE_BROWSING_KEY")
    if chave:
        try:
            corpo = json.dumps(
                {
                    "client": {"clientId": "sift", "clientVersion": "1"},
                    "threatInfo": {
                        "threatTypes": [
                            "MALWARE",
                            "SOCIAL_ENGINEERING",
                            "UNWANTED_SOFTWARE",
                        ],
                        "platformTypes": ["ANY_PLATFORM"],
                        "threatEntryTypes": ["URL"],
                        "threatEntries": [{"url": r["url_limpa"]}],
                    },
                }
            ).encode()
            res = _get_json(
                f"https://safebrowsing.googleapis.com/v4/threatMatches:find?key={chave}",
                metodo="POST",
                corpo=corpo,
            )
            if res.get("matches"):
                a.append(("BLOQUEIO", "G14", "Marcado pelo Google Safe Browsing"))
        except Exception as e:  # noqa: BLE001 — indisponibilidade do Safe Browsing não libera o lead.
            a.append(
                ("HITL", "G14", f"Safe Browsing indisponível ({e.__class__.__name__})")
            )

    # G15 — Reclame Aqui: sem API pública oficial. Plugue aqui o conector/serviço contratado.
    # Regra sugerida: "Não recomendada" -> BLOQUEIO; "Ruim" ou índice de resposta < 50% -> HITL;
    # sem cadastro -> INFO (loja pequena), sempre guardando o link da página como prova.
    return r


# =========================================================== ETAPA 3 — ROTEAMENTO
def decidir(r):
    g = [x[0] for x in r["achados"]]
    r["decisao"] = (
        "BLOQUEADA" if "BLOQUEIO" in g else "HITL" if "HITL" in g else "APROVADA"
    )
    r["motivos"] = "; ".join(f"[{gr}] {m}" for s, gr, m in r["achados"] if s != "INFO")
    r["ajustes"] = "; ".join(m for s, gr, m in r["achados"] if s == "INFO")
    r["proximo_passo"] = {
        "APROVADA": "Categorizar e gerar raio-x (Comercial, CS, Suporte, Risco) -> time",
        "HITL": "Nova solicitação para analista: validar a prova; a aprovação libera só este guardrail e vence",
        "BLOQUEADA": "Não contatar; registrar motivo",
    }[r["decisao"]]
    return r


def processar(linhas, online=False, cnpjs=None):
    aprov, evid = carregar_aprovacoes(), carregar_evidencias()
    vistos, saida = {}, []
    for i, bruta in enumerate(linhas, 1):
        r = etapa1_offline(bruta)
        for e in evid.get(r["dominio"], []):
            r["achados"].append(
                (
                    "HITL",
                    e["guardrail"],
                    f"{e['evidencia']} (relatado em {e['data']} por {e['fonte']})",
                )
            )
        if (
            online
            and r["dominio"]
            and not any(s == "BLOQUEIO" for s, *_ in r["achados"])
        ):
            etapa1_online(r)
            etapa2_reputacao(r, (cnpjs or {}).get(i))
        aplicar_aprovacoes(r, aprov)
        decidir(r)
        if r["decisao"] == "HITL":
            r["solicitacao"] = f"HITL-{dt.date.today():%Y%m%d}-{i:04d}"
        # G6 — duplicatas: fica só a primeira ocorrência do domínio
        if r["dominio"] and r["decisao"] != "BLOQUEADA":
            if r["dominio"] in vistos:
                r["decisao"], r["proximo_passo"] = "DUPLICADA", "Descartar"
                r["motivos"] = f"Mesmo domínio do item {vistos[r['dominio']]}"
            else:
                vistos[r["dominio"]] = i
        r.pop("achados")
        r["provas"] = (
            json.dumps(r.get("provas", {}), ensure_ascii=False)
            if r.get("provas")
            else ""
        )
        saida.append(r)
    return saida


if __name__ == "__main__":
    ent, sai = sys.argv[1], sys.argv[2]
    with open(ent, encoding="utf-8") as f:
        brutas = [row["url_bruta"] for row in csv.DictReader(f)]
    res = processar(brutas, online="--online" in sys.argv)
    campos = [
        "url_bruta",
        "url_limpa",
        "dominio",
        "decisao",
        "solicitacao",
        "motivos",
        "ajustes",
        "proximo_passo",
        "provas",
    ]
    with open(sai, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore")
        w.writeheader()
        w.writerows(res)
    from collections import Counter

    print(Counter(r["decisao"] for r in res))
