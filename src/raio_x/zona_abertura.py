"""
zona_abertura.py — Zona de abertura (teste ao vivo) do Sift.

Recebe até 3 sites NOVOS, que nunca foram validados pelo time, e decide na hora:
    ABRE      -> passou em todos os guardrails e o site foi lido corretamente;
                 o link fica clicável e o pacote segue para o agente de IA.
    NAO_ABRE  -> algum guardrail falhou; o link NÃO fica clicável.
                 Bloqueio fica registrado; falha de leitura vira solicitação para o analista (HITL).

Regra da zona: site novo não tem histórico, então é modo estrito:
  - nenhuma aprovação anterior é usada (aprovacoes_hitl.csv é ignorado);
  - as checagens online são obrigatórias (DNS, certificado, site abre, idade do domínio);
  - o conteúdo da página é lido e passa por G19 (erro/captcha), G20 (instrução para IA) e G21 (CNPJ);
  - qualquer checagem que não conseguir rodar conta como falha: na dúvida, não abre.

Uso no terminal:
    python -m raio_x.zona_abertura https://site1.com.br site2.com.br site3.com
    python -m raio_x.zona_abertura --cnpj 11222333000181 https://site1.com.br     (CNPJ opcional, só com 1 site)
Uso com página no navegador (para a apresentação):
    python -m raio_x.zona_abertura --web          -> abre em http://localhost:8360
Saída: imprime o resultado e grava zona_abertura_resultado.json
"""

import datetime as dt
import html
import json
import os
import re
import sys
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

from raio_x import guardrails_lead as pg
from raio_x import guardrails_crawl as cg

MAX_SITES = 3
ARQUIVO_SAIDA = "zona_abertura_resultado.json"
with open(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "analise.md"),
    encoding="utf-8",
) as _f:
    INSTRUCOES_AGENTE = _f.read()


def ler_pagina(url, timeout=10):
    """Baixa a página inicial e devolve só o texto visível (sem scripts e estilos)."""
    req = urllib.request.Request(  # noqa: S310 — o fluxo de abertura só passa url_limpa após os guardrails.
        url, headers={"User-Agent": "Mozilla/5.0 (Sift-Guardrail)"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — usa a URL triada no fluxo de abertura.
        bruto = resp.read(2_000_000).decode(
            resp.headers.get_content_charset() or "utf-8", errors="replace"
        )
    bruto = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", bruto)
    texto = html.unescape(re.sub(r"(?s)<[^>]+>", " ", bruto))
    return re.sub(r"\s+", " ", texto).strip()


def validar_site(entrada, cnpj=None, online=True, exibir=None):
    """Roda todos os guardrails em modo estrito para um site novo."""
    r = pg.etapa1_offline(entrada)

    if online and r["dominio"] and not any(s == "BLOQUEIO" for s, *_ in r["achados"]):
        try:
            pg.etapa1_online(r)
        except Exception as e:  # noqa: BLE001 — não abre o site sem confirmação técnica.
            r["achados"].append(
                (
                    "HITL",
                    "G9-G11",
                    f"Checagem técnica não rodou ({e.__class__.__name__})",
                )
            )
        try:
            pg.etapa2_reputacao(r, cnpj, exibir)
        except Exception as e:  # noqa: BLE001 — não abre o site com a reputação inconclusiva.
            r["achados"].append(
                (
                    "HITL",
                    "G12-G15",
                    f"Checagem de reputação não rodou ({e.__class__.__name__})",
                )
            )
        # Sem CNPJ informado na zona ao vivo: vira alerta para a lente de Risco, não impede a abertura.
        if not cnpj:
            r["achados"] = [
                ("INFO", g, m) if g == "G13" and "sem CNPJ" in m else (s, g, m)
                for s, g, m in r["achados"]
            ]
    elif not online and r["dominio"]:
        r["achados"].append(
            (
                "HITL",
                "G9-G11",
                "Modo offline: não foi possível confirmar que o site abre",
            )
        )

    texto = None
    if r["dominio"] and not any(s in ("BLOQUEIO", "HITL") for s, *_ in r["achados"]):
        try:
            texto = ler_pagina(r["url_limpa"])
        except Exception as e:  # noqa: BLE001 — sem conteúdo da página, exige revisão humana.
            r["achados"].append(
                (
                    "HITL",
                    "G19",
                    f"Não foi possível ler a página ({e.__class__.__name__})",
                )
            )

    pg.decidir(r)
    lead = {
        "lead_id": "AO-VIVO",
        "url_bruta": entrada,
        "url_limpa": r["url_limpa"],
        "dominio": r["dominio"],
        "decisao": r["decisao"],
        "motivos": r["motivos"],
        "ajustes": r["ajustes"],
    }
    if texto is not None:
        sai = cg.montar_lead(lead, "leitura-ao-vivo", texto, cnpj)
    else:
        sai = cg.montar_lead(lead, None, None, cnpj)
        if sai["decisao_final"] == "AGUARDANDO_CONTEUDO":
            sai["decisao_final"] = "HITL"
    sai["provas"] = r.get("provas", {})

    abre = sai["decisao_final"] == "LIBERADO_PARA_AGENTE"
    sai["zona_abertura"] = {
        "resultado": "ABRE" if abre else "NAO_ABRE",
        "link_clicavel": r["url_limpa"] if abre else None,
        "motivo": "Passou em todos os guardrails e o site foi lido corretamente"
        if abre
        else (
            sai["guardrails_entrada"]["motivos"]
            or "; ".join(
                f"[{g['guardrail']}] {g['mensagem']}"
                for g in sai["guardrails_crawl"]
                if g["gravidade"] != "INFO"
            )
            or "Leitura do site não confirmada"
        ),
        "proximo_passo": "Enviar pacote_agente ao agente de IA (prompts/analise.md)"
        if abre
        else (
            "Bloqueado: não contatar"
            if sai["decisao_final"] == "BLOQUEADA"
            else "Abrir solicitação para analista humano (HITL)"
        ),
        "validado_em": dt.datetime.now().isoformat(timespec="seconds"),
    }
    if abre:
        sai["pacote_agente"]["instrucoes_agente"] = "prompts/analise.md"
    return sai


def rodar(entradas, cnpj=None, online=True, exibir=None):
    entradas = [e.strip() for e in entradas if e and e.strip()][:MAX_SITES]
    vistos, res = set(), []
    for e in entradas:
        s = validar_site(e, cnpj if len(entradas) == 1 else None, online, exibir)
        if s["dominio"] and s["dominio"] in vistos:
            s["decisao_final"] = "DUPLICADA"
            s["zona_abertura"].update(
                resultado="NAO_ABRE",
                link_clicavel=None,
                motivo="Site repetido na mesma rodada",
            )
        vistos.add(s["dominio"])
        res.append(s)
    doc = {
        "zona": "abertura-ao-vivo",
        "gerado_em": dt.datetime.now().isoformat(timespec="seconds"),
        "sites": res,
    }
    with open(ARQUIVO_SAIDA, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    return doc


# ------------------------------------------------------------------ página web
PAGINA = """<!doctype html><html lang="pt-br"><head><meta charset="utf-8"><title>Zona de abertura · Sift</title>
<style>body{{font-family:Arial,sans-serif;max-width:860px;margin:40px auto;padding:0 16px;color:#1a1a2e}}
h1{{font-size:24px}}input{{width:100%;padding:10px;margin:6px 0;font-size:15px;box-sizing:border-box}}
button{{padding:10px 22px;font-size:15px;background:#6c4dda;color:#fff;border:0;border-radius:6px;cursor:pointer}}
.card{{border:1px solid #ddd;border-radius:10px;padding:14px 18px;margin:14px 0}}
.abre{{border-left:6px solid #2e9e5b}}.nao{{border-left:6px solid #c0392b}}
.tag{{font-weight:bold}}.abre .tag{{color:#2e9e5b}}.nao .tag{{color:#c0392b}}
.bloq{{color:#888;text-decoration:line-through}}small{{color:#666}}</style></head><body>
<h1>Zona de abertura · validação ao vivo</h1>
<p>Digite até 3 sites que ainda não foram validados. O link só fica clicável se o site passar em todos os guardrails e for lido corretamente.</p>
<form method="post"><input name="s1" placeholder="Site 1" value="{v1}"><input name="s2" placeholder="Site 2" value="{v2}">
<input name="s3" placeholder="Site 3" value="{v3}"><button>Validar</button></form>{res}</body></html>"""


def render_resultado(doc):
    if not doc:
        return ""
    out = []
    for s in doc["sites"]:
        z = s["zona_abertura"]
        ok = z["resultado"] == "ABRE"
        url = html.escape(s["url_limpa"] or s["url_bruta"])
        link = (
            f'<a href="{url}" target="_blank" rel="noopener noreferrer">{url}</a>'
            if ok
            else f'<span class="bloq">{url}</span>'
        )
        out.append(
            f'<div class="card {"abre" if ok else "nao"}"><div class="tag">{"ABRE" if ok else "NÃO ABRE"}</div>'
            f"<p>{link}</p><p>{html.escape(z['motivo'])}</p><small>{html.escape(z['proximo_passo'])}</small></div>"
        )
    return "".join(out)


class Handler(BaseHTTPRequestHandler):
    def _enviar(self, corpo):
        b = corpo.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self._enviar(PAGINA.format(v1="", v2="", v3="", res=""))

    def do_POST(self):
        dados = parse_qs(
            self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8")
        )
        v = [dados.get(k, [""])[0] for k in ("s1", "s2", "s3")]
        doc = rodar(v)
        self._enviar(
            PAGINA.format(
                v1=html.escape(v[0]),
                v2=html.escape(v[1]),
                v3=html.escape(v[2]),
                res=render_resultado(doc),
            )
        )

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--web" in args:
        porta = int(os.environ.get("PORTA", "8360"))
        print(f"Zona de abertura em http://localhost:{porta}")
        HTTPServer(("127.0.0.1", porta), Handler).serve_forever()
    cnpj = None
    if "--cnpj" in args:
        i = args.index("--cnpj")
        cnpj = args[i + 1]
        del args[i : i + 2]
    online = "--offline" not in args
    args = [a for a in args if a != "--offline"]
    if not args:
        print(__doc__)
        sys.exit(1)
    doc = rodar(args, cnpj, online, exibir=print)
    for s in doc["sites"]:
        z = s["zona_abertura"]
        print(
            f"{z['resultado']:9} {s['url_limpa'] or s['url_bruta']}\n          {z['motivo']}"
        )
    print(f"\nResultado completo em {ARQUIVO_SAIDA}")
