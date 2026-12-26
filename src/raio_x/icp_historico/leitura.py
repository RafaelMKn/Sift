"""Leitura em memória do histórico comercial de um Workspace."""

import csv
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from io import StringIO
from typing import Literal
from urllib.parse import urlsplit

from raio_x.empresas import (
    IdentidadeInvalida,
    normalizar_cnpj,
    normalizar_recurso,
    validar_workspace,
)
from raio_x.erros import ErroSift


class ErroHistorico(ErroSift):
    """Recusa do arquivo ou da avaliação, sem valores da entrada."""

    def __init__(self, codigo: str, linha: int | None = None):
        self.codigo = codigo
        self.linha = linha
        super().__init__(codigo)


class Resultado(StrEnum):
    GANHO = "ganho"
    PERDIDO = "perdido"


@dataclass(frozen=True, slots=True)
class Empresa:
    """Referência no histórico. Não cria nem funde cadastros do Workspace."""

    workspace_id: str = field(repr=False)
    tipo: Literal["cnpj", "dominio"] = field(repr=False)
    valor: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class Registro:
    linha: int
    empresa: Empresa
    resultado: Resultado
    dominio: str | None = field(repr=False)
    oferta: str | None = field(repr=False)
    data: date | None = field(repr=False)


@dataclass(frozen=True, slots=True)
class Descarte:
    linha: int
    codigo: str


@dataclass(frozen=True, slots=True)
class Historico:
    workspace_id: str = field(repr=False)
    registros: tuple[Registro, ...]
    descartes: tuple[Descarte, ...]
    total: int


_COLUNAS = {
    "cnpj": {"cnpj", "cnpjcompleto", "cnpjdaempresa", "cnpjempresa", "cnpjdocliente"},
    "site": {"site", "url", "urlbruta", "website", "dominio", "link", "sitedaempresa"},
    "resultado": {
        "resultado",
        "status",
        "situacao",
        "desfecho",
        "outcome",
        "result",
        "resultadodavenda",
    },
    "oferta": {"oferta", "ofertaid", "idoferta", "produto", "servico", "offer"},
    "data": {
        "data",
        "date",
        "datafechamento",
        "datadefechamento",
        "datadavenda",
        "closedate",
    },
}
_RESULTADOS = {
    "ganho": Resultado.GANHO,
    "ganha": Resultado.GANHO,
    "won": Resultado.GANHO,
    "perdido": Resultado.PERDIDO,
    "perdida": Resultado.PERDIDO,
    "lost": Resultado.PERDIDO,
}


def _texto(conteudo: bytes) -> str:
    if not isinstance(conteudo, bytes) or not conteudo.strip():
        raise ErroHistorico("csv_vazio")
    if len(conteudo) > 5 * 1024 * 1024:
        raise ErroHistorico("csv_grande")
    if b"\0" in conteudo:
        raise ErroHistorico("csv_invalido")
    try:
        return conteudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        return conteudo.decode("latin-1")


def _nome(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", texto.casefold()) if c.isalnum()
    )


def _cabecalho(texto: str) -> tuple[str, dict[str, int], int]:
    # Testar o cabeçalho com o próprio parser respeita separadores entre aspas.
    for separador in (",", ";", "\t", "|"):
        try:
            campos = next(
                csv.reader(
                    StringIO(texto, newline=""), delimiter=separador, strict=True
                ),
                [],
            )
        except csv.Error:
            continue
        if len(campos) < 2:
            continue
        indices: dict[str, int] = {}
        for i, campo in enumerate(campos):
            nome = _nome(campo)
            for chave, nomes in _COLUNAS.items():
                if nome in nomes:
                    if chave in indices:
                        raise ErroHistorico("coluna_duplicada", 1)
                    indices[chave] = i
        if "resultado" in indices and ("cnpj" in indices or "site" in indices):
            return separador, indices, len(campos)
    raise ErroHistorico("cabecalho_invalido", 1)


def _dominio(site: str) -> str:
    url = site if "://" in site or site.startswith("//") else "//" + site
    partes = urlsplit(url)
    if (
        partes.scheme not in ("", "http", "https")
        or not partes.hostname
        or partes.username is not None
        or partes.port == 0
        or partes.netloc.endswith(":")
        or any(c.isspace() for c in site)
    ):
        raise ValueError
    return normalizar_recurso("dominio", partes.hostname)


def _data(texto: str) -> date | None:
    if not texto:
        return None
    if re.fullmatch(r"[0-9]{2}/[0-9]{2}/[0-9]{4}", texto):
        texto = "-".join(reversed(texto.split("/")))
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", texto):
        raise ValueError
    return date.fromisoformat(texto)


def _registro(
    workspace_id: str, linha: int, campos: dict[str, str]
) -> Registro | Descarte:
    cnpj, site = campos.get("cnpj"), campos.get("site")
    try:
        dominio = _dominio(site) if site else None
        if cnpj:
            empresa = Empresa(workspace_id, "cnpj", normalizar_cnpj(cnpj))
        elif dominio:
            empresa = Empresa(workspace_id, "dominio", dominio)
        else:
            return Descarte(linha, "sem_identidade")
    except ValueError:
        return Descarte(linha, "identidade_invalida")
    resultado = _RESULTADOS.get(campos["resultado"].casefold())
    if resultado is None:
        return Descarte(linha, "resultado_invalido")
    try:
        data = _data(campos.get("data", ""))
    except ValueError:
        return Descarte(linha, "data_invalida")
    return Registro(
        linha, empresa, resultado, dominio, campos.get("oferta") or None, data
    )


def _ler(workspace_id: str, texto: str) -> Historico:
    separador, indices, largura = _cabecalho(texto)
    leitor = csv.reader(StringIO(texto, newline=""), delimiter=separador, strict=True)
    next(leitor)
    grupos: dict[tuple[Empresa, str | None], list[Registro]] = defaultdict(list)
    descartes: list[Descarte] = []
    total = 0
    while True:
        linha = leitor.line_num + 1
        try:
            valores = next(leitor, None)
        except csv.Error:
            raise ErroHistorico("csv_invalido", linha) from None
        if valores is None:
            break
        total += 1
        if len(valores) != largura:
            descartes.append(Descarte(linha, "largura_invalida"))
            continue
        registro = _registro(
            workspace_id, linha, {k: valores[i].strip() for k, i in indices.items()}
        )
        if isinstance(registro, Descarte):
            descartes.append(registro)
        else:
            grupos[registro.empresa, registro.oferta].append(registro)
    if not total:
        raise ErroHistorico("sem_registros")
    aceitos = []
    for grupo in grupos.values():
        if len({r.resultado for r in grupo}) > 1:
            descartes.extend(Descarte(r.linha, "conflito") for r in grupo)
        else:
            aceitos.append(grupo[0])
            descartes.extend(Descarte(r.linha, "repetido") for r in grupo[1:])
    return Historico(
        workspace_id,
        tuple(aceitos),
        tuple(sorted(descartes, key=lambda d: d.linha)),
        total,
    )


def ler_csv_historico(workspace_id: str, conteudo: bytes) -> Historico:
    """Lê bytes de CSV, preservando o número da primeira linha física de cada registro."""
    try:
        validar_workspace(workspace_id)
    except IdentidadeInvalida:
        raise ErroHistorico("workspace_invalido") from None
    return _ler(workspace_id, _texto(conteudo))
