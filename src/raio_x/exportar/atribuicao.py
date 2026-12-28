"""Crédito às fontes abertas no arquivo da lista (#520).

A Receita Federal e o OpenStreetMap exigem atribuição junto do dado. Cada linha credita a fonte que
deu alguma coluna que saiu com valor e diz quais colunas. Os textos são os de `fonte_rfb` e
`fonte_osm`, do catálogo; `exportar` não o importa, porque a `web` não pode depender dele, e um
teste compara os dois.
"""

from collections.abc import Collection, Iterable, Mapping
from typing import Any

from raio_x.empresas import IdentidadeInvalida, normalizar_nome
from raio_x.exportar.modelo import COLUNAS_DA_ENTREGA

# Chave: a origem gravada no apelido e a política de frescor do Claim. A ordem é a do arquivo.
TEXTOS = {
    "rfb": "Fonte: Receita Federal do Brasil, dados abertos do CNPJ",
    "osm": (
        "Dados do OpenStreetMap e seus contribuidores, licença ODbL: "
        "https://opendatacommons.org/licenses/odbl/1-0/"
    ),
}


def _chave(nome: str) -> str | None:
    try:
        return normalizar_nome(nome)
    except IdentidadeInvalida:
        return None


def fontes_do_nome(
    nome: str, apelidos: Iterable[Mapping[str, Any]], cnpj: str | None
) -> set[str]:
    """A origem dos apelidos gravados com esse nome; sem nenhum, com CNPJ, a Receita.

    Origem que não está em `TEXTOS` volta, mas não é impressa: o nome não é creditado a ninguém.
    """
    chave = _chave(nome)
    origens = {a["origem"] for a in apelidos if chave and _chave(a["nome"]) == chave}
    if origens:
        return origens
    return {"rfb"} if cnpj else set()


def creditos(
    fontes: Mapping[str, Collection[str]], celulas: Mapping[str, str]
) -> list[str]:
    """Um texto por fonte, com as colunas que saíram com valor, na ordem do arquivo."""
    partes = []
    for fonte, texto in TEXTOS.items():
        colunas = [
            c
            for c in COLUNAS_DA_ENTREGA
            if celulas.get(c) and fonte in fontes.get(c, ())
        ]
        if colunas:
            partes.append(f"{texto} ({', '.join(colunas)})")
    return partes
