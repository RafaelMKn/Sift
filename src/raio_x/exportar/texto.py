"""Contato escondido em texto livre (nome, trecho, hipótese, pergunta, URL).

Na dúvida, o texto conta como contato: oito dígitos ou mais em sequência, fora os formatos
conhecidos abaixo, deixam a célula vazia.
"""

import html
import re
import unicodedata
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from urllib.parse import unquote

from raio_x.empresas import IdentidadeInvalida, normalizar_cnpj
from raio_x.listas.erros import ListaRecusada
from raio_x.listas.normalizacao import normalizar_email

# O que se escreve antes da arroba.
_LOCAL = r"[^\s@<>,;:\"'()\[\]/?=&]"
# Para cada forma de domínio (a segunda aceita letra acentuada), o e-mail que começa onde a busca
# está e o que abre uma sequência.
_EMAILS = tuple(
    (
        re.compile(f"{_LOCAL}+@{dominio}"),
        re.compile(f"(?<!{_LOCAL}){_LOCAL}+@{dominio}"),
    )
    for dominio in (r"[A-Za-z0-9.-]+", r"(?:[^\W_]|[.-])+")
)
# Até o sufixo: `loja ponto exemplo ponto com`.
_ATE_O_SUFIXO = r"(?:[\w-]+ (?:ponto|dot) ){0,3}(?:com|net|org|br)\b"
_ARROBA = re.compile(
    r"[\[({<]\s*(?:at|arroba)\s*[\])}>]|\barroba\s+[\w-]+\.[a-z]{2,}"
    r"|\b(?:arroba|at)\s+[\w-]+(?:\s+(?:ponto|dot)\s+[\w-]+){0,3}?"
    r"\s+(?:ponto|dot)\s+(?:com|net|org|br)\b",
    re.IGNORECASE,
)
_ARROBA_ESCRITA = re.compile(
    r" ?[\[({<] ?(?:at|arroba) ?[\])}>] ?| arroba | ?@ ?"
    rf"| at (?=[\w-]+ (?:ponto|dot) {_ATE_O_SUFIXO})",
    re.IGNORECASE,
)
_PONTO_ESCRITO = re.compile(
    rf" ?[\[({{<] ?(?:dot|ponto) ?[\])}}>] ?| (?:ponto|dot) (?={_ATE_O_SUFIXO})",
    re.IGNORECASE,
)
# Dígitos ligados por separadores de telefone.
_SEQUENCIA = re.compile(r"[0-9](?:[ .()+_/*·•-]{0,3}[0-9])*")
_SEM_SEPARADORES = str.maketrans("", "", " .()+_/*·•-")
# Número que não é telefone. Sai do texto antes da busca e interrompe a sequência.
_OUTRO_NUMERO = re.compile(
    r"(?<![0-9])[0-9]{2}\.[0-9]{3}\.[0-9]{3}/[0-9]{4}-[0-9]{2}(?![0-9])"
    r"|\bCEP:? ?[0-9]{2}\.?[0-9]{3}-[0-9]{3}(?![0-9])"
    r"|(?<![0-9])(?:[0-9]{2}/[0-9]{2}/[0-9]{4}|(?:19|20)[0-9]{2}-[01][0-9]-[0-3][0-9])(?![0-9])"
    r"|R\$ ?(?:[0-9]{1,3}(?:\.[0-9]{3}){0,2},[0-9]{2}|[0-9]{1,6})(?![0-9])",
    re.IGNORECASE,
)
# Os mesmos formatos, agora só na forma válida: dia e mês que existem, ano de 1900 a 2099.
_FORMATO = re.compile(
    r"(?P<cnpj>(?<![0-9])[0-9]{2}\.[0-9]{3}\.[0-9]{3}/[0-9]{4}-[0-9]{2}(?![0-9]))"
    r"|(?P<cep>\bCEP:? ?[0-9]{2}\.?[0-9]{3}-[0-9]{3}(?![0-9]))"
    r"|(?P<data>(?<![0-9])(?:(?:0[1-9]|[12][0-9]|3[01])/(?:0[1-9]|1[0-2])/(?:19|20)[0-9]{2}"
    r"|(?P<iso>(?:19|20)[0-9]{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12][0-9]|3[01])))(?![0-9]))"
    r"|(?P<preco>R\$ ?(?:[0-9]{1,3}(?:\.[0-9]{3}){0,2},[0-9]{2}"
    r"|[0-9]{1,6}(?![0-9])(?:(?:\.[0-9]{3}){1,2}(?:,[0-9]{2})?)?)(?![0-9]))",
    re.IGNORECASE,
)
# O que liga um número ao vizinho. Data e CEP não ligam por espaço, vírgula ou parêntese.
_LIGACAO = frozenset(".+_/*·•-")
_LIGACAO_DE_PRECO = _LIGACAO | frozenset(" ()")
_DDD_ENTRE_PARENTESES = re.compile(r"\(0?[1-9][0-9]\) ?$")
_DDD_SOLTO = re.compile(r"(?<![0-9])0?[1-9][0-9][ -]$")
_MINIMO_DE_DIGITOS = 8
# Grupo final de um telefone. Menor que isto, o vizinho não completa um número.
_GRUPO_DE_TELEFONE = 4
_VOLTAS_DE_DECODIFICACAO = 2
#: A maior leitura que se confere, um pouco acima do maior conteúdo conferido de uma vez. O que
#: passa disto não se confere e conta como contato (#530).
_MAIOR_LEITURA = 330_000
_MARCAS_DE_TECLA = re.compile("(?<=[0-9])[\ufe0e\ufe0f\u20e3]+")
_ESPACOS = re.compile(" {2,}")


def _como_se_le(c: str) -> str:
    """O que um caractere vira na leitura; vazio é caractere que some."""
    if c.isspace():
        return " "
    categoria = unicodedata.category(c)
    if categoria == "Pd" or c == "\u2212":
        return "-"
    if categoria == "Nd":
        return str(unicodedata.decimal(c))
    return "" if categoria == "Cf" else c


def legivel(texto: str, teto: int | None = None) -> str:
    """O texto como se lê: largura cheia, traços, espaços, invisíveis e `%40` desfeitos.

    Com `teto`, a leitura maior que ele levanta `ValueError`.
    """
    lido = unicodedata.normalize("NFKC", unquote(texto))
    if teto is not None and len(lido) > teto:
        raise ValueError("leitura grande demais para conferir")
    # Cada caractere diferente é classificado uma vez só: o texto pode ser uma página (#530).
    return lido.translate({ord(c): _como_se_le(c) for c in set(lido)})


def leituras(texto: str) -> tuple[str, ...] | None:
    """O texto como se lê e, se mudar, como se lê depois de decodificado (#463).

    Vale a leitura direta ou a decodificada: decodificar nunca deixa algo mais visível.
    `None` é o texto que não se lê, ou grande demais para conferir, e conta como contato.
    """
    decodificado = texto
    try:
        texto.encode()  # um substituto solto não vira arquivo
        for _ in range(_VOLTAS_DE_DECODIFICACAO):
            decodificado = html.unescape(unquote(decodificado))
        direta = legivel(texto, _MAIOR_LEITURA)
        refeita = legivel(decodificado, _MAIOR_LEITURA)
    except ValueError:
        return None
    refeita = _ESPACOS.sub(" ", _MARCAS_DE_TECLA.sub("", refeita))
    return (direta,) if refeita == direta else (direta, refeita)


def sequencias(texto: str) -> Iterator[str]:
    """Os dígitos de cada sequência de um texto já `legivel`."""
    for achado in _SEQUENCIA.findall(texto):
        yield achado.translate(_SEM_SEPARADORES)


def _achados(
    texto: str, aqui: re.Pattern[str], abrindo: re.Pattern[str]
) -> Iterator[str]:
    """O mesmo que `aqui.findall(texto)`, em uma passada (#530).

    Basta tentar onde a busca parou e no começo de cada sequência: quem acha no meio dela já
    achava uma letra antes.
    """
    inicio = 0
    while achado := aqui.match(texto, inicio) or abrindo.search(texto, inicio):
        yield achado[0]
        inicio = achado.end()


def emails(lido: str) -> set[str]:
    """Os e-mails de um texto já `legivel`."""
    if "@" not in lido:
        return set()
    # Em ASCII, a segunda forma acha o mesmo que a primeira.
    formas = _EMAILS[:1] if lido.isascii() else _EMAILS
    return {
        achado for aqui, abrindo in formas for achado in _achados(lido, aqui, abrindo)
    }


def arroba_desfeita(lido: str) -> str:
    """`nome arroba loja ponto com` vira `nome@loja.com`, para comparar com o bloqueado."""
    return _PONTO_ESCRITO.sub(".", _ARROBA_ESCRITA.sub("@", lido))


def _tapar(texto: str, achados: list[re.Match[str]]) -> str:
    partes, fim = [], 0
    for achado in achados:
        partes += [texto[fim : achado.start()], "|" * len(achado[0])]
        fim = achado.end()
    return "".join(partes) + texto[fim:]


def _completa_telefone(vizinho: re.Match[str] | None) -> bool:
    """Grupo de dígitos que, junto do formato ao lado, ainda pode ser um telefone.

    Vizinho de oito dígitos ou mais já é conferido sozinho.
    """
    if vizinho is None:
        return False
    digitos = sum(c.isdigit() for c in vizinho[0])
    return _GRUPO_DE_TELEFONE <= digitos < _MINIMO_DE_DIGITOS


def _sem_formatos(lido: str) -> str:
    """`lido` sem os números que só podem ser data, CEP, CNPJ ou preço."""
    achados = [a for a in _FORMATO.finditer(lido) if not a["cnpj"] or _cnpj(a["cnpj"])]
    # Com todos tapados, um formato não conta como vizinho do outro.
    tapado = _tapar(lido, achados)
    antes = {s.end(): s for s in _SEQUENCIA.finditer(tapado)}

    def so_formato(achado: re.Match[str]) -> bool:
        if achado["cnpj"]:  # os dígitos verificadores já conferem
            return True
        inicio, fim = achado.span()
        ligacao = _LIGACAO_DE_PRECO if achado["preco"] else _LIGACAO
        if tapado[fim : fim + 1] in ligacao:
            depois = _SEQUENCIA.match(tapado, fim + 1)
            if depois and achado["cep"]:
                return sum(c.isdigit() for c in depois[0]) >= _MINIMO_DE_DIGITOS
            if _completa_telefone(depois):
                return False
        if not achado["data"]:
            return True
        if tapado[inicio - 1 : inicio] in _LIGACAO and _completa_telefone(
            antes.get(inicio - 1)
        ):
            return False
        cabeca = max(0, inicio - 8)
        return not (
            _DDD_ENTRE_PARENTESES.search(tapado, cabeca, inicio)
            or (achado["iso"] and _DDD_SOLTO.search(tapado, cabeca, inicio))
        )

    return _tapar(lido, [a for a in achados if so_formato(a)])


def _cnpj(escrito: str) -> bool:
    try:
        normalizar_cnpj(escrito)
    except IdentidadeInvalida:
        return False
    return True


def _formas(numero: str) -> set[str]:
    """Os dígitos que um telefone liberado libera: sempre com DDD, nunca só o número local."""
    digitos = "".join(c for c in numero if c.isdigit())
    if not numero.startswith("+55"):
        return {digitos}
    nacional = digitos[2:]
    return {digitos, nacional}


@dataclass(frozen=True, slots=True)
class Contatos:
    """Os contatos que podem aparecer e os que não podem, já normalizados."""

    permitidos: Collection[str] = field(default=(), repr=False)
    vedados: Collection[str] = field(default=(), repr=False)
    # CNPJ do próprio Lead: a raiz abre o nome de empresa individual.
    cnpj: str | None = field(default=None, repr=False)

    def em(self, texto: str) -> bool:
        """Há no texto um contato que não é um dos exportados, ou algo que pode ser."""
        lidas = leituras(texto)
        return lidas is None or any(self._na_leitura(lido) for lido in lidas)

    def _na_leitura(self, lido: str) -> bool:
        junto = re.sub(r" ?@ ?", "@", lido)
        if any(v.casefold() in junto.casefold() for v in self.vedados):
            return True
        if _ARROBA.search(junto):
            return True
        if any(self._email(e) not in self.permitidos for e in emails(junto)):
            return True
        liberados = {
            forma for p in self.permitidos if "@" not in p for forma in _formas(p)
        }
        if self.cnpj:
            liberados |= {self.cnpj, self.cnpj[:8]}
        # Tirar todo formato e tirar só o que não pode ser telefone: basta um dos dois achar.
        return any(
            len(d) >= _MINIMO_DE_DIGITOS and d not in liberados
            for corrido in (_OUTRO_NUMERO.sub("|", lido), _sem_formatos(lido))
            for d in sequencias(corrido)
        )

    @staticmethod
    def _email(valor: str) -> str | None:
        try:
            return normalizar_email(valor)
        except ListaRecusada:
            return None
