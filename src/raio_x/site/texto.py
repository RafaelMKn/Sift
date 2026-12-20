"""Texto legível de uma página de site, em markdown, sem rede e sem IA (#171).

`ler_pagina(url, html)` devolve o texto que a análise lê (o mesmo formato que o Crawl4AI entregava:
título na primeira linha, `#` nos títulos, `[texto](destino)` nos links, `- ` nas listas), a lista de
links da página e se a página depende de JavaScript para mostrar o conteúdo. A árvore é sanitizada
antes (sem script, estilo, comentário, elemento embutido nem atributo que não seja `href`), como na
extração (`raio_x.site.extracao`), e nada do que o site escreve é executado.
"""

import re
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import urljoin, urlsplit, urlunsplit

import lxml.html
from lxml import etree
from lxml.html.clean import Cleaner

LIMITE_HTML: Final = 2_000_000
LIMITE_URL: Final = 2048
LIMITE_LINKS: Final = 200
# Menos que isto de texto visível, com script ou aviso de JavaScript, é página que se monta no navegador.
TEXTO_MINIMO_SEM_SCRIPT: Final = 200
_RAIZES_DE_APLICATIVO: Final = frozenset(
    {"root", "app", "__next", "__nuxt", "___gatsby", "svelte"}
)
_AVISO_DE_JAVASCRIPT: Final = re.compile(
    r"javascript|habilit|ativ(e|ar)\s+o\s+js|enable\s+js", re.IGNORECASE
)
_BLOCOS: Final = frozenset(
    {
        *("address", "article", "aside", "blockquote", "body", "br", "dd", "div"),
        *("dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "header"),
        *("h1", "h2", "h3", "h4", "h5", "h6", "hr", "li", "main", "nav", "ol", "p"),
        *("pre", "section", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul"),
    }
)
_PREFIXOS: Final = {f"h{n}": "#" * n + " " for n in range(1, 7)} | {"li": "- "}
_LIMPEZA: Final = Cleaner(
    scripts=True,
    javascript=True,
    comments=True,
    style=True,
    inline_style=True,
    processing_instructions=True,
    embedded=True,
    frames=True,
    forms=True,
    meta=True,
    links=True,
    page_structure=False,
    remove_unknown_tags=False,
    safe_attrs_only=True,
    safe_attrs=frozenset({"href"}),
    kill_tags={"svg", "math", "template", "noscript", "object", "embed", "applet"},
)


class TextoInvalido(ValueError):
    """URL ou HTML que não se lê. A mensagem não repete o que foi recebido."""


@dataclass(frozen=True, slots=True)
class Link:
    """Link `http(s)` da página: destino absoluto, sem fragmento, e o texto da âncora."""

    url: str
    texto: str


@dataclass(frozen=True, slots=True)
class PaginaLida:
    """O texto de uma página. `precisa_renderizar` é uma heurística, sem navegador."""

    url: str
    titulo: str
    markdown: str
    links: tuple[Link, ...]
    precisa_renderizar: bool

    @property
    def palavras(self) -> int:
        return len(self.markdown.split())


def _compactar(texto: str | None) -> str:
    return " ".join((texto or "").split())


def _destino(href: str, base: str) -> str | None:
    """Destino absoluto de um link; `None` quando não serve (âncora, `javascript:`, vazio)."""
    bruto = href.strip()
    if not bruto or bruto.startswith("#") or len(bruto) > LIMITE_URL:
        return None
    absoluto = urljoin(base, bruto)
    esquema = urlsplit(absoluto).scheme
    if esquema in ("mailto", "tel"):
        return absoluto
    if esquema not in ("http", "https"):
        return None
    try:
        partes = urlsplit(absoluto)
        partes.port  # noqa: B018 - porta inválida levanta ValueError
    except ValueError:
        return None
    if not partes.hostname or partes.username is not None or partes.password:
        return None
    return urlunsplit(partes._replace(fragment=""))


class _Conversor:
    """Percorre a árvore já limpa e escreve markdown, um bloco por vez."""

    def __init__(self, base: str) -> None:
        self._base = base
        self._blocos: list[str] = []
        self._partes: list[str] = []
        self._prefixo = ""
        self.links: list[Link] = []

    def converter(self, raiz: Any) -> str:
        self._visitar(raiz)
        self._fechar()
        return _juntar(self._blocos)

    def _visitar(self, no: Any) -> None:
        tag = no.tag if isinstance(no.tag, str) else ""
        bloco = tag in _BLOCOS
        if bloco:
            self._fechar()
            self._prefixo = _PREFIXOS.get(tag, "")
        if tag == "a":
            self._ancora(no)
            return
        self._partes.append(no.text or "")
        for filho in no:
            self._visitar(filho)
            self._partes.append(filho.tail or "")
        if bloco:
            self._fechar()

    def _ancora(self, no: Any) -> None:
        texto = _compactar(no.text_content())
        destino = _destino(str(no.get("href") or ""), self._base)
        if destino is None or not texto:
            self._partes.append(texto)
            return
        self._partes.append(f"[{texto}]({destino})")
        if destino.startswith("http") and len(self.links) < LIMITE_LINKS:
            self.links.append(Link(destino, texto))

    def _fechar(self) -> None:
        texto = _compactar(" ".join(self._partes))
        if texto:
            self._blocos.append(self._prefixo + texto)
        self._partes = []
        self._prefixo = ""


def _juntar(blocos: list[str]) -> str:
    """Itens de lista seguidos ficam juntos; os demais blocos têm uma linha em branco entre si."""
    saida: list[str] = []
    for i, bloco in enumerate(blocos):
        if i:
            lista = bloco.startswith("- ") and blocos[i - 1].startswith("- ")
            saida.append("\n" if lista else "\n\n")
        saida.append(bloco)
    return "".join(saida)


def _arvore(html: object) -> Any:
    if not isinstance(html, str) or not html.strip():
        raise TextoInvalido("HTML inválido: informe o texto da página, não vazio.")
    if len(html) > LIMITE_HTML:
        raise TextoInvalido(f"HTML acima do limite de {LIMITE_HTML} caracteres.")
    try:
        return lxml.html.document_fromstring(
            html.encode("utf-8", errors="replace"),
            parser=lxml.html.HTMLParser(encoding="utf-8"),
        )
    except (etree.LxmlError, ValueError):
        raise TextoInvalido("HTML inválido: a página não pôde ser lida.") from None


def _aviso_de_javascript(arvore: Any) -> bool:
    avisos = (_compactar(n.text_content()) for n in arvore.iter("noscript"))
    return any(_AVISO_DE_JAVASCRIPT.search(a) for a in avisos)


def _tem_script_ativo(arvore: Any) -> bool:
    return any(
        (s.get("type") or "").lower() != "application/ld+json"
        for s in arvore.iter("script")
    )


def _raiz_de_aplicativo(arvore: Any) -> bool:
    return any(
        (e.get("id") or "") in _RAIZES_DE_APLICATIVO
        and not _compactar(e.text_content())
        for e in arvore.iter("div")
    )


def _depende_de_javascript(arvore: Any, texto: str) -> bool:
    """Pouco texto visível e sinal de que a página se monta por script: renderização necessária."""
    if len(texto) >= TEXTO_MINIMO_SEM_SCRIPT:
        return False
    return (
        _tem_script_ativo(arvore)
        or _aviso_de_javascript(arvore)
        or _raiz_de_aplicativo(arvore)
    )


def _titulo(arvore: Any) -> str:
    for no in arvore.iter("title"):
        return _compactar(no.text_content())[:120]
    return ""


def ler_pagina(url: str, html: str) -> PaginaLida:
    """Texto da página em markdown. `TextoInvalido` se a URL ou o HTML não servem."""
    if not isinstance(url, str) or not url.strip() or len(url) > LIMITE_URL:
        raise TextoInvalido("URL da página inválida.")
    arvore = _arvore(html)
    titulo = _titulo(arvore)
    sinais = (_tem_script_ativo(arvore), _aviso_de_javascript(arvore))
    raiz_vazia = _raiz_de_aplicativo(arvore)
    _LIMPEZA(arvore)
    conversor = _Conversor(url)
    corpo = arvore.find("body")
    markdown = conversor.converter(arvore if corpo is None else corpo)
    visivel = _compactar((arvore if corpo is None else corpo).text_content())
    if titulo and not markdown.startswith("# "):
        markdown = f"# {titulo}\n\n{markdown}" if markdown else f"# {titulo}"
    precisa = len(visivel) < TEXTO_MINIMO_SEM_SCRIPT and (any(sinais) or raiz_vazia)
    return PaginaLida(url, titulo, markdown, tuple(conversor.links), precisa)
