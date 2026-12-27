"""Endereço escondido em texto livre (#459): a mesma função para o dossiê e a exportação.

Na dúvida, o texto conta como endereço. Município, UF e bairro sozinhos não contam. Passa o
endereço escrito sem tipo de logradouro, sem CEP e diferente dos guardados.
"""

import html
import re
import unicodedata
from collections.abc import Iterable
from urllib.parse import unquote

from raio_x.exportar.texto import legivel

# Abaixo disto, um valor guardado ("SP", "s/n") casaria com qualquer texto.
_MINIMO_DO_GUARDADO = 6
_CEP = re.compile(
    r"(?<![0-9])(?:[0-9]{5}|[0-9]{2}\.[0-9]{3}) ?- ?[0-9]{3}(?![0-9])"
    r"|\bcep\W{0,3}[0-9]{2}\.?[0-9]{3}[- ]?[0-9]{3}(?![0-9])",
    re.IGNORECASE,
)
# "r", "al", "tv", "pc" e "tr" são também outras coisas: sem o ponto, ver as regras abaixo.
_TIPOS = (
    "rua|avenida|avda|av|travessa|trav|alameda|praca|pca|estrada|estr|rodovia|rodov|rod"
    "|largo|lgo|ladeira|viela|beco|servidao|boulevard|bulevar|esplanada"
)
# Só contam com um número perto: sozinhos são palavras comuns ou nome de bairro.
_TIPOS_COM_NUMERO = "via|vila|passagem|acesso|marginal|quadra|conjunto|vl|conj|cj|qd"
# Estas pedem também uma palavra antes do número: "TV 50" é um aparelho.
_ABREVIACOES_COM_NOME_E_NUMERO = "al|tv|tr|pc"
_PONTUACAO = ",;\"'\u201c\u201d\u2018\u2019\u00ab\u00bb()\\[\\]{}=|\u00b7\u2022*#"
_SEPARADOR = rf"[\s.:\-_/+{_PONTUACAO}]+"
# Entre o nome e o número o ponto encerra a frase; só passa depois de palavra curta ("Dr.").
_ENTRE_PALAVRAS = rf"[\s:\-_/+{_PONTUACAO}]+"
_PALAVRA = r"(?:[^\W\d_]{1,4}\.|[^\W_]+)"
_COM_LETRA = r"(?=[0-9]{0,6}[^\W\d_])"
_NUMERO = r"[0-9]{1,6}[a-c]?(?![^\W_])"
_LOGRADOURO = re.compile(
    rf"(?<![^\W_])(?:(?:{_TIPOS})(?![^\W_])|(?:r|al|tv|pc|tr)(?=\.))"
    rf"{_SEPARADOR}[^\W_]",
    re.IGNORECASE,
)
# "R" sem ponto: espaço na frase, ou o hífen, o sublinhado e o "+" do link.
_R_SEM_PONTO = re.compile(r"(?<![^\W_])r[\s\-_+]+[^\W_]", re.IGNORECASE)
# Lido antes de tirar o acento: "pç" não se confunde com "PC".
_PC_CEDILHA = re.compile(rf"(?<![^\W_])pç(?![^\W_]){_SEPARADOR}[^\W_]", re.IGNORECASE)
_RODOVIA_FEDERAL = re.compile(
    r"(?<![^\W_])br[\s\-_+]{0,3}[0-9]{3}(?![0-9])", re.IGNORECASE
)
# Até oito palavras entre o tipo e o número: o limite mantém o tempo na proporção do texto.
_NUMERADO = re.compile(
    rf"(?<![^\W_])(?:{_TIPOS_COM_NUMERO})(?![^\W_]){_SEPARADOR}"
    rf"(?:{_PALAVRA}{_ENTRE_PALAVRAS}){{0,8}}?{_NUMERO}",
    re.IGNORECASE,
)
_NOMEADO_E_NUMERADO = re.compile(
    rf"(?<![^\W_])(?:{_ABREVIACOES_COM_NOME_E_NUMERO})(?![^\W_]){_SEPARADOR}"
    rf"{_COM_LETRA}{_PALAVRA}{_ENTRE_PALAVRAS}"
    rf"(?:{_PALAVRA}{_ENTRE_PALAVRAS}){{0,7}}?{_NUMERO}",
    re.IGNORECASE,
)
_PADROES = (
    _CEP,
    _LOGRADOURO,
    _R_SEM_PONTO,
    _RODOVIA_FEDERAL,
    _NUMERADO,
    _NOMEADO_E_NUMERADO,
)
_VOLTAS_DE_CODIFICACAO = 3


def _decodificado(texto: str) -> str:
    """Desfaz `&nbsp;` e `%2520`; o caractere invisível passa a separar."""
    for _ in range(_VOLTAS_DE_CODIFICACAO):
        texto = html.unescape(unquote(texto))
    return "".join(" " if unicodedata.category(c) == "Cf" else c for c in texto)


def _sem_acento(texto: str) -> str:
    separado = unicodedata.normalize("NFKD", legivel(texto))
    return "".join(c for c in separado if not unicodedata.combining(c))


def _colado(texto: str) -> str:
    """Só letras e números, sem caixa: a grafia deixa de importar."""
    return "".join(c for c in texto.casefold() if c.isalnum())


def _traz_logradouro_ou_cep(texto: str) -> bool:
    if _PC_CEDILHA.search(legivel(texto)):
        return True
    lido = _sem_acento(texto)
    return any(padrao.search(lido) for padrao in _PADROES)


def parece_endereco(texto: str | None, guardados: Iterable[str] = ()) -> bool:
    """O texto traz um dos endereços guardados, um CEP ou um logradouro com nome."""
    if not texto:
        return False
    # Vale a leitura direta ou a decodificada: decodificar nunca deixa algo mais visível.
    leituras = {texto, _decodificado(texto)}
    if any(_traz_logradouro_ou_cep(leitura) for leitura in leituras):
        return True
    colados = [_colado(_sem_acento(leitura)) for leitura in leituras]
    formas = (_colado(_sem_acento(g)) for g in guardados)
    return any(
        len(f) >= _MINIMO_DO_GUARDADO and any(f in c for c in colados) for f in formas
    )
