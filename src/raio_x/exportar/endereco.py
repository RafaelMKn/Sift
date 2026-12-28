"""Endereço escondido em texto livre (#459): a mesma função para o dossiê e a exportação.

Na dúvida, o texto conta como endereço. Município, UF e bairro sozinhos não contam. As formas
reconhecidas e os limites aceitos estão em `docs/engenharia/base-de-empresas.md`.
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
    r"|\bc\.?e\.?p\.?[\W_]{0,3}(?:n[o\u00b0]?\.?[\W_]{0,3})?"
    r"[0-9]{2}[. ]?[0-9]{3}[-. ]?[0-9]{3}(?![0-9])"
    # Com espaço e sem "CEP": só o grupo sozinho, para não pegar número maior.
    r"|(?<![0-9])(?<![0-9][ .])[0-9]{5} [0-9]{3}(?![ .]?[0-9])",
    re.IGNORECASE,
)
# "r", "al", "tv", "pc" e "tr" são também outras coisas: sem o ponto, ver as regras abaixo.
_TIPOS = (
    "rua|avenida|avda|av|travessa|trav|alameda|praca|pca|estrada|estr|rodovia|rodov|rod"
    "|largo|lgo|ladeira|viela|beco|servidao|boulevard|bulevar|esplanada|avn|aven|avd"
)
# Só contam com um número perto: sozinhos são palavras comuns ou nome de bairro.
_TIPOS_COM_NUMERO = (
    "via|vila|passagem|acesso|marginal|quadra|conjunto|vl|conj|cj|cjto|qd|jd|cond|bl"
    "|parque|jardim|loteamento|lote|bloco|setor|chacara|sitio|fazenda|calcada|galeria"
    "|condominio|edificio|trevo|contorno|anel|ruas|avenidas|travessas|alamedas|rodovias"
)
# Estas pedem também uma palavra antes do número: "TV 50" é um aparelho.
_ABREVIACOES_COM_NOME_E_NUMERO = r"al|tv|tvs|tr|pc|ed(?=\.)|v(?=\.)"
# Do tipo ao que vem depois, qualquer sinal ou espaço separa.
_SEPARADOR = r"[\W_]+"
# Entre o nome e o número o ponto, "!" e "?" encerram a frase e "$" abre um preço; o ponto
# só passa depois de palavra curta ("Dr.").
_ENTRE_PALAVRAS = r"(?:[^\w.!?$]|_)+"
_PALAVRA = r"(?:[^\W\d_]{1,4}\.|[^\W_]+)"
_COM_LETRA = r"(?=[0-9]{0,6}[^\W\d_])"
# A letra da unidade vai até "f": "4K" e "5G" não são número de porta. "Sem número" vale
# como número: "s/n", "sn", "S-N" e "s nº".
_NUMERO = (
    r"(?:(?:km)?[0-9]{1,6}[a-f]?|s ?[/\\.] ?n[o\u00b0]?|s-?n[o\u00b0]?|s n[o\u00b0]"
    r"|sem (?:numero|n[o\u00b0]))(?![^\W_])"
)
# No nome, contam também o ordinal ("45º" é lido como "45o") e o número longo.
_NUMERO_NO_NOME = rf"(?:{_NUMERO}|(?:[0-9]+o|[0-9]{{7,}})(?![^\W_]))"
_LOGRADOURO = re.compile(
    rf"(?<![^\W_])(?:(?:{_TIPOS})(?![^\W_])|(?:r|al|tv|tvs|pc|tr)(?=\.))"
    rf"{_SEPARADOR}[^\W_]",
    re.IGNORECASE,
)
# "Est." só antes de palavra: "Est. 1990" é o ano de fundação.
_EST = re.compile(r"(?<![^\W_])est\.[\W_]*[^\W0-9_]{2}", re.IGNORECASE)
# "R" sem ponto, com qualquer sinal menos "$" (preço) e "&" ("R&S").
_R = r"(?<![^\W_])r(?:[^\w.$&]|_)+"
_R_SEM_PONTO = re.compile(rf"{_R}[^\W_]", re.IGNORECASE)
# No nome da empresa, o "R" sozinho só conta com número: até oito palavras depois ou logo
# antes dele.
_R_COM_NUMERO = re.compile(
    rf"{_R}(?:{_PALAVRA}{_ENTRE_PALAVRAS}){{0,8}}?{_NUMERO_NO_NOME}"
    rf"|(?<![^\W_])[0-9]+{_ENTRE_PALAVRAS}{_R}[^\W0-9_]",
    re.IGNORECASE,
)
# Lido antes de tirar o acento: "pç" não se confunde com "PC".
_PC_CEDILHA = re.compile(rf"(?<![^\W_])pç(?![^\W_]){_SEPARADOR}[^\W_]", re.IGNORECASE)
_RODOVIA_FEDERAL = re.compile(
    r"(?<![^\W_])br[\W_]{0,3}"
    r"(?:(?:n[o\u00b0]?\.?[\W_]{0,2})?[0-9]{3}(?![0-9])|km[\W_]{0,3}[0-9])",
    re.IGNORECASE,
)
_UF = "AC|AL|AM|AP|BA|CE|DF|ES|GO|MA|MG|MS|MT|PA|PB|PE|PI|PR|RJ|RN|RO|RR|RS|SC|SE|SP|TO"
# Só em maiúsculas: "es-419" é idioma, "se 100" é frase. Colada ao número, a sigla também
# começa nome de produto ("MS365", "RS232").
_PRODUTOS = "MS365|RS232|RS422|RS485|PE100"
_RODOVIA_ESTADUAL = re.compile(
    rf"(?<![^\W_])(?:(?:{_UF})[- /]|(?!{_PRODUTOS})(?:{_UF}))"
    rf"[0-9]{{3}}(?![^\W_]|[.,][0-9])"
)
# Letra no lugar do número, em maiúscula: "quadra a combinar" é frase.
_UNIDADE_COM_LETRA = re.compile(
    r"(?<![^\W_])(?i:quadra|conjunto|bloco|lote|setor|qd|cj|cjto|conj|bl)"
    r"(?:\.? |[-+_])[A-Z](?![^\W_])"
)
# Unidade com o número junto: em "apartamento de 2 quartos" há palavra no meio.
_UNIDADE_COM_NUMERO = re.compile(
    r"(?<![^\W_])(?:apto|apartamento|sala)[ .:-]{0,3}(?:n[o\u00b0]?\.? ?)?"
    r"[0-9]{1,6}[a-f]?(?![^\W_])",
    re.IGNORECASE,
)
# Número colado ao tipo, "Q 5 L 3" e os códigos de quadra de Brasília.
_CODIGO_DE_QUADRA = re.compile(
    r"(?<![^\W_])(?:(?:qd|cj)[0-9]"
    r"|q[\W_]{1,4}[0-9]{1,4}[\W_]{1,3}l(?:t|ote)?\.?[\W_]{0,3}[0-9]"
    r"|(?:sqn|sqs|sqsw|sqnw|shis|shin|srtvs|srtvn|scln|scls|qn[a-r]|qs[b-f])"
    r"[\W_]{0,3}[0-9])",
    re.IGNORECASE,
)
# "RuaSintetica": a maiúscula marca o começo do nome.
_COLADO_AO_TIPO = re.compile(
    r"(?<![^\W_])(?:Rua|Avenida|Travessa|Alameda)(?=[A-Z][a-z])"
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
    _EST,
    _RODOVIA_FEDERAL,
    _RODOVIA_ESTADUAL,
    _UNIDADE_COM_LETRA,
    _UNIDADE_COM_NUMERO,
    _CODIGO_DE_QUADRA,
    _COLADO_AO_TIPO,
    _NUMERADO,
    _NOMEADO_E_NUMERADO,
)
_VOLTAS_DE_CODIFICACAO = 3


def _decodificado(texto: str) -> str:
    """Desfaz `&nbsp;` e `%2520`."""
    for _ in range(_VOLTAS_DE_CODIFICACAO):
        texto = html.unescape(unquote(texto))
    return texto


def _separado(texto: str) -> str:
    """O caractere invisível passa a separar."""
    return "".join(" " if unicodedata.category(c) == "Cf" else c for c in texto)


def _sem_acento(texto: str) -> str:
    separado = unicodedata.normalize("NFKD", legivel(texto))
    return "".join(c for c in separado if not unicodedata.combining(c))


def _colado(texto: str) -> str:
    """Só letras e números, sem caixa: a grafia deixa de importar."""
    return "".join(c for c in texto.casefold() if c.isalnum())


def _traz_logradouro_ou_cep(texto: str, r: re.Pattern[str]) -> bool:
    if _PC_CEDILHA.search(legivel(texto)):
        return True
    lido = _sem_acento(texto)
    return r.search(lido) is not None or any(p.search(lido) for p in _PADROES)


def parece_endereco(
    texto: str | None,
    guardados: Iterable[str] = (),
    *,
    nome_de_empresa: bool = False,
) -> bool:
    """O texto traz um dos endereços guardados, um CEP ou um logradouro com nome.

    Com `nome_de_empresa`, o "R" sem ponto só conta se houver número depois.
    """
    if not texto:
        return False
    # Vale a leitura direta ou a decodificada: decodificar nunca deixa algo mais visível.
    # Na decodificada, o invisível é lido como espaço e também como nada ("Ru&shy;a").
    try:
        decodificado = _decodificado(texto)
    except ValueError:
        # O que não se consegue ler conta como endereço e sai oculto (#518).
        return True
    leituras = {texto, decodificado, _separado(decodificado)}
    r = _R_COM_NUMERO if nome_de_empresa else _R_SEM_PONTO
    if any(_traz_logradouro_ou_cep(leitura, r) for leitura in leituras):
        return True
    colados = [_colado(_sem_acento(leitura)) for leitura in leituras]
    formas = (_colado(_sem_acento(g)) for g in guardados)
    return any(
        len(f) >= _MINIMO_DO_GUARDADO and any(f in c for c in colados) for f in formas
    )
