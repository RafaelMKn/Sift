"""dados.py — Lê o `resultado.json` do pipeline e monta a visão consumida pelo front.

Nada aqui inventa nota. Campos que dependem de frentes ainda em construção (potencial,
segmento/porte, fit por produto) saem como `None` até o registro trazê-los:

    reg["analise"] = {
        "tipo_negocio": "ecommerce|b2b_servicos|clinica|saas|outro" | None,
        "potencial": {"nota": 0-100, "escala": "0-100", "justificativa": str} | None,
        "segmento_porte": {
            "segmento": str,
            "porte": "micro|pequeno|medio|grande",
            "justificativa": str,
            "trecho": str,
        } | None,
        "segmento_porte_erro": str | None,
    }
    reg["fit"] = [{"produto": str, "estado": "pontuado|proibido|revisao|sem_dados", "nota": 0..10|None,
                   "criterios": [{"numero": int, "texto": str, "situacao": "atende|nao_atende|sem_informacao",
                                  "trecho": str|None, "fonte": str|None, "motivo": str|None}],
                   "criterio_alcancado": str, "por_que": str, "por_que_nao": str, "o_que_falta": str,
                   "evidencias": [{"trecho": str, "fonte": str}]}]

    reg["contatos"] = {"telefones": [{"numero": str, "e164": str, "whatsapp": str|None, "celular": bool}],
                       "emails": [{"email": str, "mailto": str}]}   # gravado por verificar_registro

`montar_loja` expõe `contatos`: o do registro; sem ele, extraído do markdown em `pasta` (quando
a rota informa a pasta); sem markdown, `None`.

A posição na fila usa um critério provisório (CRITERIO_FILA), porque a priorização
oficial ainda está em aberto (ver migração 0001, view `fila`).
"""

import re
from collections.abc import Sequence, Mapping
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlparse

from raio_x.arquivos import ler_json_resultado
from raio_x.contatos import extrair_contatos

DIMENSOES = ("comercial", "cs", "suporte", "risco")
STATUS_VERIFICAVEIS = {"ok", "recuperada_pela_raiz"}
STATUS_FALHA = {"nao_acessada", "inconclusiva", "redirecionada_outro_dominio"}
CRITERIO_FILA = (
    "provisório: liberadas antes de parciais; mais dimensões liberadas primeiro; "
    "depois potencial, quando existir; empate pelo id da planilha"
)
ORDEM_STATUS = {
    "liberada": 0,
    "parcial": 1,
    "aguardando_verificacao": 2,
    "revisao_humana": 3,
    "falhou": 4,
    "duplicada": 5,
}
RAIZ = Path(__file__).resolve().parents[3]
_IMG = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def limpar_trecho(t: str) -> str:
    """Tira a sintaxe de imagem e link do markdown para exibir; o original segue em `trecho_original`."""
    return " ".join(_LINK.sub(r"\1", _IMG.sub("", t or "")).split())


def ler_resultado(pasta: Path) -> list[dict[str, Any]]:
    arq = Path(pasta) / "resultado.json"
    if not arq.exists():
        return []
    return cast(list[dict[str, Any]], ler_json_resultado(arq))


def _id_ordem(id_: object) -> tuple[int, int, str]:
    s = str(id_)
    # Só dígitos ASCII viram número (#206); os demais ids ordenam como texto.
    return (0, int(s), s) if s.isascii() and s.isdigit() else (1, 0, s)


def _dominio(url: str | None) -> str | None:
    if not url:
        return None
    u = url if "://" in url else f"https://{url}"
    try:
        partes = urlparse(u)
        _ = partes.port  # porta inválida também é URL que não se interpreta
    except ValueError:
        return None
    host = (partes.hostname or "").lower()
    return host.removeprefix("www.") or None


def status_da_linha(reg: dict[str, Any]) -> tuple[str, str | None]:
    """(status, motivo) legível para o front a partir das etapas já executadas."""
    coleta = reg.get("coleta", reg)
    sc = coleta.get("status_coleta")
    if sc == "duplicada":
        return "duplicada", coleta.get("pendencia")
    if sc in STATUS_FALHA:
        return "falhou", coleta.get("pendencia") or sc
    if sc == "aguardando_revisao":
        return "revisao_humana", coleta.get("pendencia")
    lib = reg.get("liberacao")
    if lib is None:  # só a coleta rodou
        return "aguardando_verificacao", reg.get(
            "motivo_sem_verificacao"
        ) or "Verificação de evidência ainda não executada"
    if not lib.get("liberadas"):
        motivos = [p["motivo"] for p in reg.get("pendencias", [])]
        return "revisao_humana", motivos[0] if motivos else "Nenhuma dimensão liberada"
    if reg.get("hil"):
        return "parcial", f"{len(lib['liberadas'])} de 4 dimensões liberadas"
    return "liberada", None


def _dimensoes(reg: dict[str, Any]) -> dict[str, dict[str, Any]]:
    ver = reg.get("verificacao") or {}
    base = ver.get("dimensoes") or (reg.get("liberacao") or {}).get("dimensoes") or {}
    out: dict[str, dict[str, Any]] = {}
    for d in DIMENSOES:
        av = base.get(d)
        if av is None:
            out[d] = {"estado": "nao_avaliada", "motivo": None, "evidencias": []}
        else:
            out[d] = {
                "estado": "liberada" if av.get("aprovada") else "pendente",
                "motivo": av.get("motivo") or None,
                "evidencias": [
                    {
                        "trecho": limpar_trecho(e.get("trecho", ""))
                        or e.get("trecho", ""),
                        "trecho_original": e.get("trecho", ""),
                        "tipo": e.get("tipo", "observado"),
                    }
                    for e in av.get("evidencias", [])
                ],
            }
    return out


def _alertas(reg: dict[str, Any], fonte: str | None) -> list[dict[str, str | None]]:
    coleta = reg.get("coleta", reg)
    alertas = []

    def add(
        texto: str | None,
        origem: str,
        gravidade: str = "atencao",
        trecho: str | None = None,
    ) -> None:
        if texto:
            alertas.append(
                {
                    "texto": texto,
                    "origem": origem,
                    "gravidade": gravidade,
                    "fonte": fonte,
                    "trecho": trecho,
                }
            )

    for m in filter(None, (coleta.get("guardrail_motivos") or "").split("; ")):
        add(m, "guardrails de URL", "info")
    if coleta.get("pendencia"):
        add(
            coleta["pendencia"],
            "coleta",
            "bloqueio" if coleta.get("status_coleta") in STATUS_FALHA else "atencao",
        )
    sinais = reg.get("guardrails_crawl") or {}
    if sinais.get("sinais_erro"):
        add(
            f"Página de erro ou bloqueio: {', '.join(sinais['sinais_erro'])}",
            "G19",
            "bloqueio",
        )
    if sinais.get("injecao_detectada"):
        add(
            "Texto do site tenta dar instruções à IA",
            "G20",
            "bloqueio",
            "; ".join(map(str, sinais["injecao_detectada"][:3])),
        )
    if sinais.get("cnpjs_invalidos"):
        add(
            f"CNPJ inválido na página: {', '.join(sinais['cnpjs_invalidos'])}",
            "G21",
            "atencao",
        )
    ver = reg.get("verificacao") or {}
    if ver.get("erro"):
        add(ver["erro"], "verificação", "bloqueio")
    ident = ver.get("identidade") or {}
    if ident and not ident.get("e_loja_do_lead"):
        add(
            f"Página não é evidência da loja: {ident.get('motivo')}",
            "verificação",
            "bloqueio",
            "; ".join(ident.get("trechos", [])[:2]) or None,
        )
    if (ver.get("conteudo_hostil") or {}).get("detectado"):
        add(
            "Conteúdo hostil detectado",
            "verificação",
            "bloqueio",
            "; ".join(ver["conteudo_hostil"].get("trechos", [])[:2]) or None,
        )
    analise = reg.get("analise") or {}
    if analise.get("erro"):
        add(
            f"Análise de potencial, segmento, porte e fit falhou: {analise['erro']}",
            "análise",
            "atencao",
        )
    if analise.get("segmento_porte_erro"):
        add(analise["segmento_porte_erro"], "análise", "atencao")
    for div in (ver.get("consistencia") or {}).get("divergencias", []):
        add(
            f"Divergência de {div['campo']}: {div['descricao']}",
            "verificação",
            "atencao",
            "; ".join(div.get("trechos", [])[:2]) or None,
        )
    return alertas


def _contatos(reg: dict[str, Any], pasta: Path | None) -> dict[str, Any] | None:
    if reg.get("contatos") is not None:
        return cast(dict[str, Any], reg["contatos"])
    arq = ((reg.get("coleta", reg).get("evidencia")) or {}).get("arquivo")
    if pasta is None or not arq or not (Path(pasta) / arq).is_file():
        return None
    return extrair_contatos((Path(pasta) / arq).read_text(encoding="utf-8"))


def montar_loja(reg: dict[str, Any], pasta: Path | None = None) -> dict[str, Any]:
    coleta = reg.get("coleta", reg)
    ev = coleta.get("evidencia") or {}
    tentativas = coleta.get("tentativas") or []
    url_final = ev.get("fonte") or (
        tentativas[0].get("url_final") if tentativas else None
    )
    status, motivo = status_da_linha(reg)
    dims = _dimensoes(reg)
    ver = reg.get("verificacao") or {}
    analise = reg.get("analise") or {}
    pot, sp = analise.get("potencial") or {}, analise.get("segmento_porte") or {}
    ver_tipo = (
        ver.get("tipo_negocio")
        if (ver.get("identidade") or {}).get("e_loja_do_lead")
        else None
    )
    return {
        "id": str(reg.get("id", coleta.get("id"))),
        "url_bruta": reg.get("url_bruta", coleta.get("url_bruta")),
        "url_limpa": coleta.get("url_limpa"),
        "url_final": url_final,
        "dominio": _dominio(
            url_final or coleta.get("url_limpa") or coleta.get("url_bruta")
        ),
        "status": status,
        "motivo_status": motivo,
        "status_coleta": coleta.get("status_coleta"),
        "decisao_guardrail": coleta.get("decisao_guardrail"),
        "coletado_em": coleta.get("coletado_em"),
        "fonte": ev.get("fonte"),
        "tem_markdown": bool(ev.get("arquivo")),
        "contatos": _contatos(reg, pasta),
        "dimensoes": dims,
        "dimensoes_liberadas": sum(d["estado"] == "liberada" for d in dims.values()),
        "alertas": _alertas(reg, ev.get("fonte") or url_final),
        "pendencias": reg.get("pendencias", []),
        "hil": bool(reg.get("hil")) or status in ("revisao_humana",),
        "tipo_negocio": analise.get("tipo_negocio") or ver_tipo,
        "potencial": pot.get("nota"),
        "potencial_justificativa": pot.get("justificativa"),
        "segmento": sp.get("segmento"),
        "porte": sp.get("porte"),
        "segmento_porte_justificativa": sp.get("justificativa"),
        "segmento_porte_trecho": sp.get("trecho"),
        "fit": reg.get("fit"),
        "rodada": reg.get("rodada") or coleta.get("rodada"),
        "posicao": None,
    }


def montar_fila(registros: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lojas = [montar_loja(r) for r in registros]
    lojas.sort(
        key=lambda loja: (
            ORDEM_STATUS.get(loja["status"], 9),
            -loja["dimensoes_liberadas"],
            -(loja["potencial"] or 0),
            _id_ordem(loja["id"]),
        )
    )
    pos = 0
    for loja in lojas:
        if loja["status"] in ("liberada", "parcial"):
            pos += 1
            loja["posicao"] = pos
    return lojas


def resumo(lojas: list[dict[str, Any]]) -> dict[str, Any]:
    cont = {s: 0 for s in ORDEM_STATUS}
    for loja in lojas:
        cont[loja["status"]] = cont.get(loja["status"], 0) + 1
    rodadas = [loja["rodada"] for loja in lojas if loja.get("rodada")]
    return {
        "total": len(lojas),
        "por_status": cont,
        "com_alerta": sum(bool(loja["alertas"]) for loja in lojas),
        "rodada": rodadas[0] if rodadas else None,
        "criterio_fila": CRITERIO_FILA,
    }


def matriz_fit(
    lojas: list[dict[str, Any]], produtos: Sequence[Mapping[str, str]]
) -> dict[str, Any]:
    nomes = [p["nome"] for p in produtos]
    linhas, desconhecidos = [], set()
    for loja in lojas:
        if loja["status"] in ("duplicada", "falhou"):
            continue
        celulas: dict[str, dict[str, Any] | None] = {n: None for n in nomes}
        for f in loja.get("fit") or []:
            if f.get("produto") in celulas:
                celulas[f["produto"]] = f
            else:
                desconhecidos.add(str(f.get("produto")))
        linhas.append(
            {
                "id": loja["id"],
                "dominio": loja["dominio"],
                "url_bruta": loja["url_bruta"],
                "status": loja["status"],
                "tipo_negocio": loja.get("tipo_negocio"),
                "segmento": loja.get("segmento"),
                "porte": loja.get("porte"),
                "celulas": celulas,
            }
        )
    disponivel = any(c for ln in linhas for c in ln["celulas"].values())
    return {
        "produtos": produtos,
        "linhas": linhas,
        "disponivel": disponivel,
        "produtos_desconhecidos": sorted(
            desconhecidos
        ),  # fit com nome fora do portfólio ativo
        "motivo": None
        if disponivel
        else "O agente de compatibilidade ainda não gravou notas de fit no resultado.json.",
    }
