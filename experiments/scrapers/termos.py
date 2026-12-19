"""Análise da página de termos: o texto proíbe coleta automatizada? Sem rede, sem efeito colateral.

É uma heurística conservadora de palavras: não entende negação ("permitimos robôs" também
é achado). O site achado é pulado e uma reserva entra no lugar; o achado não é um parecer
jurídico.
"""

import re
import unicodedata
from html.parser import HTMLParser
from pathlib import Path

from .amostra import EntradaInvalida

PADROES_PADRAO = (
    "robô",
    "spider",
    "crawl",
    "scraping",
    "raspagem",
    "mineração de dados",
    "extração automatizada",
    "meios automatizados",
)
MAX_PADROES = 100
MAX_PADRAO_CARACTERES = 80
MIN_PADRAO_CARACTERES = 3
MAX_ARQUIVO_PADROES_BYTES = 64 * 1024
_IGNORADAS = frozenset({"script", "style", "noscript", "template"})


def normalizar(texto: str) -> str:
    """Minúsculas, sem acentos, espaços colapsados."""
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)
    )
    return " ".join(sem_acento.lower().split())


class _Texto(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.partes: list[str] = []
        self._ignorar = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _IGNORADAS:
            self._ignorar += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in _IGNORADAS and self._ignorar:
            self._ignorar -= 1

    def handle_data(self, data: str) -> None:
        if not self._ignorar:
            self.partes.append(data)


def texto_visivel(corpo: bytes, content_type: str | None) -> str:
    """Texto da página sem marcação, script nem estilo."""
    charset = "utf-8"
    for item in (content_type or "").split(";")[1:]:
        chave, _, valor = item.partition("=")
        if chave.strip().lower() == "charset" and valor.strip():
            charset = valor.strip().strip("\"'")
    try:
        texto = corpo.decode(charset, "replace")
    except LookupError:
        texto = corpo.decode("utf-8", "replace")
    if "html" not in (content_type or "").lower():
        return texto
    extrator = _Texto()
    extrator.feed(texto)
    extrator.close()
    return " ".join(extrator.partes)


def _regex(padrao: str) -> re.Pattern[str]:
    # Início de palavra: "crawl" acha "crawler"; "robo" não acha "microbo".
    return re.compile(r"(?<![a-z0-9])" + re.escape(normalizar(padrao)))


def achar_proibicao(
    texto: str, padroes: tuple[str, ...] = PADROES_PADRAO
) -> str | None:
    """O primeiro padrão (como configurado) que aparece no texto, ou `None`."""
    alvo = normalizar(texto)
    for padrao in padroes:
        if _regex(padrao).search(alvo):
            return padrao
    return None


def ler_padroes(caminho: Path) -> tuple[str, ...]:
    """Um padrão por linha; `#` comenta. Arquivo ausente, vazio ou fora da regra falha."""
    if not caminho.is_file():
        raise EntradaInvalida(f"arquivo de padrões não encontrado: {caminho.name}")
    if caminho.stat().st_size > MAX_ARQUIVO_PADROES_BYTES:
        raise EntradaInvalida("arquivo de padrões acima de 64 KiB")
    try:
        linhas = caminho.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError as erro:
        raise EntradaInvalida("arquivo de padrões não é UTF-8") from erro
    padroes = tuple(
        linha.strip()
        for linha in linhas
        if linha.strip() and not linha.strip().startswith("#")
    )
    if not padroes:
        raise EntradaInvalida("arquivo de padrões sem nenhum padrão")
    if len(padroes) > MAX_PADROES:
        raise EntradaInvalida(f"mais de {MAX_PADROES} padrões")
    for padrao in padroes:
        if (
            not MIN_PADRAO_CARACTERES
            <= len(normalizar(padrao))
            <= MAX_PADRAO_CARACTERES
        ):
            raise EntradaInvalida(
                f"padrão com menos de {MIN_PADRAO_CARACTERES} ou mais de "
                f"{MAX_PADRAO_CARACTERES} caracteres: {padrao[:20]!r}"
            )
    return padroes
