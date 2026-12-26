"""Leitura em memória do histórico comercial de um Workspace."""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Literal
from urllib.parse import urlsplit

from raio_x.empresas import (
    Alvo,
    IdentidadeInvalida,
    alvo_valido,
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
class Referencia:
    """Referência no histórico. Não cria nem funde cadastros do Workspace."""

    workspace_id: str = field(repr=False)
    tipo: Literal["cnpj", "dominio"] = field(repr=False)
    valor: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class Linha:
    linha: int
    referencia: Referencia
    resultado: Resultado
    dominio: str | None = field(repr=False)
    oferta: str | None = field(repr=False)
    data: date | None = field(repr=False)


@dataclass(frozen=True, slots=True)
class Descarte:
    linha: int
    codigo: str


@dataclass(frozen=True, slots=True)
class Planilha:
    workspace_id: str = field(repr=False)
    registros: tuple[Linha, ...]
    descartes: tuple[Descarte, ...]
    total: int


_COLUNAS = {
    "cnpj": {
        "cnpj",
        "cnpjcompleto",
        "cnpjdaempresa",
        "cnpjempresa",
        "cnpjdareferencia",
        "cnpjreferencia",
        "cnpjdocliente",
    },
    "site": {
        "site",
        "url",
        "urlbruta",
        "website",
        "dominio",
        "link",
        "sitedaempresa",
        "sitedareferencia",
    },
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
    if not isinstance(conteudo, bytes):
        raise ErroHistorico("csv_vazio")
    if len(conteudo) > 5 * 1024 * 1024:
        raise ErroHistorico("csv_grande")
    if not conteudo.strip():
        raise ErroHistorico("csv_vazio")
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


# O limite de campo de csv.reader é global e compartilhado com o upload de
# Leads. Aqui o orçamento é o do arquivo. Cada padrão consome um campo inteiro
# sem retroceder, inclusive entre aspas com quebras de linha ou aspas duplas.
_ENTRE_ASPAS = re.compile(r'"((?:[^"]++|"")*+)"')
_QUEBRA = re.compile(r"\r\n?|\n")


def _linhas(
    texto: str, separador: str, *, conferir_aspas: bool = False
) -> Iterator[tuple[int, list[str]]]:
    simples = re.compile(rf"[^{re.escape(separador)}\r\n]*")
    inicio = linha = 1
    pos = 0
    campos: list[str] = []
    while pos < len(texto):
        aspas = texto[pos] == '"'
        campo = (_ENTRE_ASPAS if aspas else simples).match(texto, pos)
        if campo is None:
            raise ErroHistorico("csv_invalido", inicio)
        pos = campo.end()
        valor = campo[1].replace('""', '"') if aspas else campo[0]
        # Um separador concorrente pode cortar uma observação delimitada
        # e apresentar seus fragmentos como identidade e resultado.
        if conferir_aspas and inicio > 1 and not aspas and valor.count('"') % 2:
            raise ErroHistorico("csv_invalido", inicio)
        campos.append(valor)
        if aspas:
            linha += len(_QUEBRA.findall(valor))
        if texto.startswith(separador, pos):
            pos += 1
            if pos == len(texto):
                campos.append("")
                yield inicio, campos
            continue
        fim = _QUEBRA.match(texto, pos)
        if not fim and pos != len(texto):
            raise ErroHistorico("csv_invalido", inicio)
        yield inicio, campos
        pos = fim.end() if fim else pos
        campos = []
        linha += 1
        inicio = linha


@dataclass(frozen=True, slots=True)
class _Cabecalho:
    separador: str
    largura: int
    indices: dict[str, int]
    duplicada: bool


def _candidato(texto: str, separador: str) -> _Cabecalho | None:
    try:
        _, campos = next(_linhas(texto, separador))
    except (ErroHistorico, StopIteration):
        return None
    indices: dict[str, int] = {}
    duplicada = False
    for i, campo in enumerate(campos):
        nome = _nome(campo)
        for chave, nomes in _COLUNAS.items():
            if nome in nomes:
                duplicada |= chave in indices
                indices[chave] = i
    if "resultado" in indices and ("cnpj" in indices or "site" in indices):
        return _Cabecalho(separador, len(campos), indices, duplicada)
    return None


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
) -> Linha | Descarte:
    cnpj, site = campos.get("cnpj"), campos.get("site")
    try:
        dominio = _dominio(site) if site else None
        if cnpj:
            referencia = Referencia(workspace_id, "cnpj", normalizar_cnpj(cnpj))
        elif dominio:
            referencia = Referencia(workspace_id, "dominio", dominio)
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
    return Linha(
        linha, referencia, resultado, dominio, campos.get("oferta") or None, data
    )


def _interpretar(
    workspace_id: str,
    texto: str,
    cabecalho: _Cabecalho,
    *,
    conferir_aspas: bool = False,
) -> Planilha:
    linhas = _linhas(texto, cabecalho.separador, conferir_aspas=conferir_aspas)
    next(linhas)
    registros: list[Linha] = []
    descartes: list[Descarte] = []
    total = 0
    for linha, valores in linhas:
        total += 1
        if len(valores) != cabecalho.largura:
            descartes.append(Descarte(linha, "largura_invalida"))
            continue
        registro = _registro(
            workspace_id,
            linha,
            {k: valores[i].strip() for k, i in cabecalho.indices.items()},
        )
        if isinstance(registro, Descarte):
            descartes.append(registro)
        else:
            registros.append(registro)
    if not total:
        raise ErroHistorico("sem_registros")
    return Planilha(workspace_id, tuple(registros), tuple(descartes), total)


def _comparar(leituras: list[Planilha]) -> Planilha:
    # Se nenhuma leitura tem um registro válido, conserve o diagnóstico
    # da que reconheceu a estrutura, sem premiar uma maioria de linhas.
    plausiveis = [p for p in leituras if p.registros]
    if not plausiveis:
        plausiveis = [
            p
            for p in leituras
            if any(d.codigo != "largura_invalida" for d in p.descartes)
        ] or leituras
    if not plausiveis or any(p != plausiveis[0] for p in plausiveis[1:]):
        raise ErroHistorico("separador_ambiguo", 1)
    return plausiveis[0]


def _sustenta_largura(estrutura: str, cabecalho: _Cabecalho) -> bool:
    # A estrutura já não contém as quebras internas de campos delimitados.
    # Examine cada registro após o título, mesmo se outro estiver malformado.
    sep = cabecalho.separador
    for registro in re.finditer(r"(?<=[\r\n])[^\r\n]+", estrutura):
        linha = registro[0]
        if linha.startswith('"') or sep + '"' in linha:
            continue  # Restou uma abertura de campo sem fechamento válido.
        if linha.count(sep) + 1 == cabecalho.largura:
            return True
    return False


def _cabecalhos(texto: str) -> list[_Cabecalho]:
    candidatos = [c for sep in (",", ";", "\t", "|") if (c := _candidato(texto, sep))]
    if not candidatos:
        raise ErroHistorico("cabecalho_invalido", 1)
    duplicados = [c for c in candidatos if c.duplicada]
    if not duplicados:
        return candidatos
    if len(duplicados) == len(candidatos):
        raise ErroHistorico("coluna_duplicada", 1)

    # Para conferir larguras, ignore o conteúdo dos campos entre aspas em
    # qualquer formato candidato. Um separador dentro de uma observação
    # delimitada não cria outra coluna, nem uma quebra cria outro registro.
    limites = re.escape("".join(c.separador for c in candidatos) + "\r\n")
    delimitado = rf"(?<![^{limites}]){_ENTRE_ASPAS.pattern}(?=[{limites}]|\Z)"
    estrutura = re.sub(delimitado, "", texto)
    if any(_sustenta_largura(estrutura, c) for c in duplicados):
        raise ErroHistorico("coluna_duplicada", 1)
    return [c for c in candidatos if not c.duplicada]


def _ler(workspace_id: str, texto: str) -> Planilha:
    unicos = _cabecalhos(texto)
    if len(unicos) == 1:
        return _interpretar(workspace_id, texto, unicos[0])

    # Compare as leituras completas antes da resolução. Uma única linha
    # válida divergente já impede a escolha, mesmo com larguras desiguais.
    leituras = []
    for cabecalho in unicos:
        try:
            leituras.append(
                _interpretar(workspace_id, texto, cabecalho, conferir_aspas=True)
            )
        except ErroHistorico:
            continue
    return _comparar(leituras)


def ler_csv_historico(workspace_id: str, conteudo: bytes) -> Planilha:
    """Lê bytes de CSV, preservando o número da primeira linha física de cada registro."""
    try:
        validar_workspace(workspace_id)
    except IdentidadeInvalida:
        raise ErroHistorico("workspace_invalido") from None
    return _ler(workspace_id, _texto(conteudo))


@dataclass(frozen=True, slots=True)
class Registro:
    linha: int
    alvo: Alvo = field(repr=False)
    resultado: Resultado
    oferta: str | None = field(repr=False)
    data: date | None = field(repr=False)


@dataclass(frozen=True, slots=True)
class Historico:
    workspace_id: str = field(repr=False)
    registros: tuple[Registro, ...]
    descartes: tuple[Descarte, ...]
    total: int


type Vinculos = Mapping[Referencia, tuple[Alvo, ...]]


def _indexar_vinculos(
    planilha: Planilha, vinculos: Vinculos
) -> dict[Referencia, tuple[Alvo, ...]]:
    indice: dict[Referencia, tuple[Alvo, ...]] = {}
    if not isinstance(vinculos, Mapping):
        raise ErroHistorico("vinculos_invalidos")
    for ref, alvos in vinculos.items():
        if not isinstance(ref, Referencia) or not isinstance(alvos, tuple):
            raise ErroHistorico("vinculos_invalidos")
        if ref.workspace_id != planilha.workspace_id:
            raise ErroHistorico("workspace_divergente")
        for alvo in alvos:
            if not isinstance(alvo, Alvo):
                raise ErroHistorico("alvo_invalido")
            try:
                alvo_valido(alvo)
            except IdentidadeInvalida:
                raise ErroHistorico("alvo_invalido") from None
        indice[ref] = tuple(dict.fromkeys(alvos))
    return indice


def resolver_historico(planilha: Planilha, vinculos: Vinculos) -> Historico:
    """Conta por Alvo e oferta no Workspace, sem inferir posse por coocorrência."""
    indice = _indexar_vinculos(planilha, vinculos)
    grupos: dict[tuple[Alvo, str | None], list[Registro]] = defaultdict(list)
    descartes = list(planilha.descartes)
    for r in planilha.registros:
        alvos = indice.get(r.referencia, ())
        if len(alvos) != 1:
            codigo = "alvo_ambiguo" if alvos else "alvo_nao_resolvido"
            descartes.append(Descarte(r.linha, codigo))
            continue
        alvo = alvos[0]
        grupos[alvo, r.oferta].append(
            Registro(r.linha, alvo, r.resultado, r.oferta, r.data)
        )
    aceitos = []
    for grupo in grupos.values():
        if len({item.resultado for item in grupo}) > 1:
            descartes.extend(Descarte(item.linha, "conflito") for item in grupo)
        else:
            aceitos.append(grupo[0])
            descartes.extend(Descarte(item.linha, "repetido") for item in grupo[1:])
    return Historico(
        planilha.workspace_id,
        tuple(aceitos),
        tuple(sorted(descartes, key=lambda d: d.linha)),
        planilha.total,
    )
