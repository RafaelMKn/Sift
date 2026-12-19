"""Análise da página de termos: o texto cita coleta automatizada? Sem rede, sem efeito colateral.

Limite da aprovação da lista (Rafael): o harness só segue num site quando os termos não
mencionam raspagem, coleta automatizada, robôs ou crawlers, nem com negação ("não proibimos
crawlers", "permitimos raspagem"). A precedência é fixa:

1. **proibição explícita** (`termos_proibem`): uma frase de `proibicao` (por exemplo "é proibida a
   coleta"), não negada logo antes;
2. **menção** (`termos_ambiguo`): qualquer termo de `mencao`, com ou sem negação;
3. **sem menção nenhuma**: o site segue.

Nos dois primeiros o site é pulado e uma reserva entra no lugar. A análise é heurística de palavras
e não é parecer jurídico: ela nunca decide "pode coletar", só "não há menção".
"""

import re
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from typing import NamedTuple

from .amostra import EntradaInvalida

MOTIVO_PROIBEM = "termos_proibem"
MOTIVO_AMBIGUO = "termos_ambiguo"

# Frases de proibição explícita = uma forma de proibir + o ato de coletar/extrair. As formas são
# compostas aqui e valem como as frases do arquivo de padrões (sem acento, sem caixa).
_FORMAS_DE_PROIBIR = (
    "proibida",
    "proibido",
    "proibimos",
    "vedada",
    "vedado",
    "vedamos",
    "não é permitida",
    "não é permitido",
    "não permitimos",
)
_ATOS = (
    "a coleta",
    "a extração",
    "a raspagem",
    "o scraping",
    "a captura",
    "coletar",
    "extrair",
    "raspar",
)
PADROES_PROIBICAO = tuple(
    f"{forma} {ato}" for forma in _FORMAS_DE_PROIBIR for ato in _ATOS
)
# Qualquer menção, com ou sem negação. Palavra inteira (o plural `s`/`es` vale): "bot" não casa
# `botão`, `arrobot` nem `robótica`.
PADROES_MENCAO = (
    "raspagem",
    "raspagens",
    "raspador",
    "scraping",
    "scraper",
    "coleta automatizada",
    "coleta automática",
    "extração automatizada",
    "extração automática",
    "mineração de dados",
    "meios automatizados",
    "robô",
    "robot",
    "bot",
    "crawl",
    "crawler",
    "crawling",
    "crawled",
    "scrape",
    "scraped",
    "data mining",
    "automated means",
    "automated access",
    "spider",
)


class PadroesTermos(NamedTuple):
    """`proibicao`: frases de proibição explícita; `mencao`: termos que tornam o texto ambíguo."""

    proibicao: tuple[str, ...]
    mencao: tuple[str, ...]


PADROES_PADRAO = PadroesTermos(PADROES_PROIBICAO, PADROES_MENCAO)
SECOES = frozenset({"proibicao", "mencao"})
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


def _regex_mencao(padrao: str) -> re.Pattern[str]:
    # Palavra inteira, plural `s`/`es` incluído: "bot" não acha "botao" nem "arrobot".
    return re.compile(
        r"(?<![a-z0-9])" + re.escape(normalizar(padrao)) + r"(?:e?s)?(?![a-z0-9])"
    )


def _regex_proibicao(padrao: str) -> re.Pattern[str]:
    # A frase não vale quando um "não"/"sem" a antecede ("não é proibida a coleta"): aí o texto
    # cai em `mencao` se citar robôs ou coleta automatizada, e segue se não citar.
    negacoes = "".join(f"(?<!{n} )" for n in ("nao", "nao e", "sem", "nunca"))
    return re.compile(
        negacoes + r"(?<![a-z0-9])" + re.escape(normalizar(padrao)) + r"(?![a-z0-9])"
    )


def classificar_termos(
    texto: str, padroes: PadroesTermos = PADROES_PADRAO
) -> tuple[str, str] | None:
    """`(motivo, padrao)` quando o texto proíbe (`termos_proibem`) ou cita (`termos_ambiguo`).

    `None` só quando não há menção nenhuma: é o único caso em que o site segue.
    """
    alvo = normalizar(texto)
    for padrao in padroes.proibicao:
        if _regex_proibicao(padrao).search(alvo):
            return MOTIVO_PROIBEM, padrao
    for padrao in padroes.mencao:
        if _regex_mencao(padrao).search(alvo):
            return MOTIVO_AMBIGUO, padrao
    return None


def _validar_padroes(padroes: list[str], secao: str) -> tuple[str, ...]:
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
    if not padroes:
        raise EntradaInvalida(f"seção [{secao}] sem nenhum padrão")
    return tuple(padroes)


def _ler_secoes(linhas: list[str]) -> dict[str, list[str]]:
    secoes: dict[str, list[str]] = {}
    atual = None
    for bruta in linhas:
        linha = bruta.strip()
        if not linha or linha.startswith("#"):
            continue
        if linha.startswith("[") and linha.endswith("]"):
            atual = normalizar(linha[1:-1])
            if atual not in SECOES:
                raise EntradaInvalida(
                    f"seção desconhecida no arquivo de padrões: {linha[:20]!r}"
                )
            if atual in secoes:
                raise EntradaInvalida(f"seção [{atual}] repetida no arquivo de padrões")
            secoes[atual] = []
        else:
            if atual is None:  # antes de qualquer seção: o formato anterior.
                atual = "proibicao"
                secoes[atual] = []
            secoes[atual].append(linha)
    return secoes


def _acrescentar(padrao: tuple[str, ...], extras: tuple[str, ...]) -> tuple[str, ...]:
    """Os padrões do contrato primeiro; os do arquivo depois, sem repetir (caixa e acento)."""
    vistos = {normalizar(p) for p in padrao}
    novos = []
    for extra in extras:
        if normalizar(extra) not in vistos:
            vistos.add(normalizar(extra))
            novos.append(extra)
    return padrao + tuple(novos)


def ler_padroes(caminho: Path) -> PadroesTermos:
    """Arquivo de padrões: um por linha, `#` comenta, seções `[proibicao]` e `[mencao]`.

    O arquivo só ACRESCENTA: os padrões do contrato (os sinais obrigatórios de raspagem, coleta
    automatizada, robôs e crawlers e as frases de proibição) valem sempre e nenhum arquivo os
    remove nem os enfraquece. Linhas antes de qualquer seção valem como `[proibicao]` (o formato
    anterior). Arquivo ausente, vazio, com seção desconhecida, repetida ou vazia, ou com padrão
    fora do tamanho, falha.
    """
    if not caminho.is_file():
        raise EntradaInvalida(f"arquivo de padrões não encontrado: {caminho.name}")
    if caminho.stat().st_size > MAX_ARQUIVO_PADROES_BYTES:
        raise EntradaInvalida("arquivo de padrões acima de 64 KiB")
    try:
        linhas = caminho.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError as erro:
        raise EntradaInvalida("arquivo de padrões não é UTF-8") from erro
    secoes = _ler_secoes(linhas)
    if not secoes:
        raise EntradaInvalida("arquivo de padrões sem nenhum padrão")
    extras = {nome: _validar_padroes(itens, nome) for nome, itens in secoes.items()}
    return PadroesTermos(
        _acrescentar(PADROES_PROIBICAO, extras.get("proibicao", ())),
        _acrescentar(PADROES_MENCAO, extras.get("mencao", ())),
    )
