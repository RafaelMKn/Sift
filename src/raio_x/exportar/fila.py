"""Filtra leads no formato da fila e os exporta para CSV (o CSV da fila)."""

import csv
import io
from typing import Any

from raio_x.erros import ErroSift
from raio_x.exportar.texto import Contatos, legivel

FILTROS = (
    "todas",
    "liberadas",
    "aguardando_verificacao",
    "revisao_humana",
    "falhou",
    "duplicada",
    "com_alerta",
)
PORTES = ("micro", "pequeno", "medio", "grande")
COLUNAS = (
    "id",
    "dominio",
    "url_bruta",
    "url_final",
    "status",
    "tipo_negocio",
    "potencial",
    "segmento",
    "porte",
    "dimensoes_liberadas",
    "telefones",
    "whatsapps",
    "emails",
    "top_fit",
    "pendencias",
    "motivo_status",
)
_DIMENSOES = ("comercial", "cs", "suporte", "risco")
_SEPARADOR_LISTAS = " | "


class FiltroInvalido(ErroSift, ValueError):
    """Filtro de status ou porte fora dos valores aceitos."""


def filtrar_lojas(
    lojas: list[dict[str, Any]],
    filtro: str = "todas",
    q: str = "",
    segmento: str | None = None,
    porte: str | None = None,
) -> list[dict[str, Any]]:
    porte = (porte or "").strip()
    if filtro not in FILTROS:
        raise FiltroInvalido("Filtro inválido.")
    if porte and porte not in PORTES:
        raise FiltroInvalido("Porte inválido.")

    q = q.strip().lower()
    segmento = (segmento or "").strip().casefold()

    def passa_filtro(loja: dict[str, Any]) -> bool:
        if filtro == "todas":
            return True
        if filtro == "liberadas":
            return loja["status"] in {"liberada", "parcial"}
        if filtro == "com_alerta":
            return bool(loja.get("alertas"))
        return bool(loja["status"] == filtro)

    return [
        loja
        for loja in lojas
        if passa_filtro(loja)
        and (
            not q
            or any(
                valor is not None and q in str(valor).lower()
                for valor in (
                    loja.get(c) for c in ("id", "dominio", "url_bruta", "url_final")
                )
            )
        )
        and (
            not segmento or (loja.get("segmento") or "").strip().casefold() == segmento
        )
        and (not porte or loja.get("porte") == porte)
    ]


def sanitizar(valor: str) -> str:
    """Prefixa valores que podem ser interpretados como fórmulas.

    Conta o primeiro sinal depois de espaços e quebras de linha, no valor e no texto já
    normalizado; tabulação ou retorno de carro no começo já bastam.
    """
    perigoso = valor.startswith(("\t", "\r")) or any(
        t.lstrip().startswith(("=", "+", "-", "@")) for t in (valor, legivel(valor))
    )
    return "'" + valor if perigoso else valor


def _top_fit(fit: list[dict[str, Any]]) -> str:
    pontuados = [
        item for item in fit if item["estado"] == "pontuado" and (item["nota"] or 0) > 0
    ]
    maior_nota = max((item["nota"] for item in pontuados), default=0)
    return _SEPARADOR_LISTAS.join(
        f"{item['produto']} ({maior_nota})"
        for item in pontuados
        if item["nota"] == maior_nota
    )


def linha_csv(loja: dict[str, Any]) -> dict[str, str]:
    """Converte uma loja da fila nas 16 células sanitizadas da exportação, sem contato (#489).

    `telefones`, `whatsapps` e `emails` saem vazias. Célula que escreve um telefone ou e-mail,
    ou que pode ser um, também. A linha da fila não tem CNPJ a liberar.
    """
    dimensoes = loja.get("dimensoes") or {}
    celulas = {coluna: loja.get(coluna) for coluna in COLUNAS}
    celulas.update(
        dimensoes_liberadas=_SEPARADOR_LISTAS.join(
            d for d in _DIMENSOES if dimensoes.get(d, {}).get("estado") == "liberada"
        ),
        telefones="",
        whatsapps="",
        emails="",
        top_fit=_top_fit(loja.get("fit") or []),
        pendencias=_SEPARADOR_LISTAS.join(
            f"{p['dimensao']}: {p['motivo']}" for p in loja.get("pendencias") or []
        ),
    )
    textos = {c: "" if v is None else str(v) for c, v in celulas.items()}
    contato = Contatos()
    return {c: "" if contato.em(t) else sanitizar(t) for c, t in textos.items()}


def gerar_csv(lojas: list[dict[str, Any]]) -> str:
    """Gera CSV pt-BR em memória, com BOM e finais de linha CRLF."""
    saida = io.StringIO(newline="")
    saida.write("\ufeff")
    escritor = csv.writer(
        saida, delimiter=";", lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL
    )
    escritor.writerow(COLUNAS)
    for loja in lojas:
        linha = linha_csv(loja)
        escritor.writerow(linha[coluna] for coluna in COLUNAS)
    return saida.getvalue()
