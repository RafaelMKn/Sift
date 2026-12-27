"""Máscara de CPF em texto livre (#129, #213, #313, #470, #475).

Regra comum ao catálogo, ao verificador de resíduos, ao site e à base de empresas.
O resultado oculta a união do que cada conjunto de regras acha: ampliar um não solta o
que o outro já ocultava.
"""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from urllib.parse import unquote

# Máscara fixa do CPF no nome empresarial (#129): nenhum dígito, então nada do número
# original sobrevive nem somado a outro campo.
CPF_MASCARA = "***.***.***-**"

Trecho = tuple[int, int]
Regra = Callable[[str], Iterable[Trecho]]

# A #213 conserva ainda o critério de 9 e 10 dígitos ASCII, com separador simples.
# O CPF antigo separado por espaço de outro número e o sufixo -5 continuam
# independentes. O CNPJ tem precedência sobre qualquer trecho de 11 dígitos.
_SEPARADOR = r"[. /\-]"
_COLA = r"[./-]"
_FIM_DA_CADEIA = rf"(?![0-9])(?!{_SEPARADOR}[0-9])"
# Palavras podem separar blocos inteiros. Dentro dos blocos, admita
# separadores não alfanuméricos sem somar números de frases distintas.
_BLOCO = r"(?:[0-9]{3}[^0-9*]*){3}[0-9]{2}"
_CNPJ = r"[0-9]{2}[. ]?[0-9]{3}[. ]?[0-9]{3}[/ ]?[0-9]{4}[- ]?[0-9]{2}"
_SINAL = r"(?:[^\w\s*]|_)"
_FIM_DO_NUMERO = rf"(?!{_SINAL}*[0-9])"
_BLOCOS_VISIVEIS = re.compile(r"(?:[0-9]{3}[^0-9]+){3}[0-9]{2}")
_NUMERO_NO_NOME = re.compile(
    rf"(?P<cnpj>(?<![0-9])(?<![0-9]{_COLA}){_CNPJ}{_FIM_DO_NUMERO})"
    rf"|(?P<cpf>(?<![0-9])(?<![0-9]{_COLA}){_BLOCO}"
    rf"(?:(?=-[0-9]{_FIM_DO_NUMERO})|{_FIM_DO_NUMERO}))"
    rf"|(?P<serie>(?<![0-9])[0-9](?:{_SINAL}*[0-9]){{11,}})"
    # Um espaço isolado pode separar o rótulo numérico de uma série de oito
    # dígitos. Em blocos por espaço, exija o espaço nas três divisões.
    r"|(?P<espacados>(?<![0-9])[0-9]{3,} [0-9]{3} [0-9]{3} [0-9]{2,}(?![\W_]*[0-9]))"
    r"|(?P<blocos>(?<![0-9])[0-9]{3,}(?! [0-9])[^0-9*]+(?:[0-9]{3}[^0-9*]+){2}[0-9]{2,}(?![\W_]*[0-9]))"
    rf"|(?P<intercalado>(?<![0-9])(?<![0-9]{_COLA})[0-9](?:[\W_]*[0-9]){{10}}{_FIM_DO_NUMERO})"
)
# Só depois dos documentos completos: uma quebra no meio de um CPF misto
# pode deixar um prefixo ASCII que completa nove dígitos com o número anterior.
_NUMERO_CURTO = re.compile(
    rf"(?<![0-9])(?<![0-9]{_SEPARADOR})(?:[0-9]{_SEPARADOR}?){{8,10}}[0-9]{_FIM_DA_CADEIA}"
)

# Grafias da #470: posições 3-3-3-2, lidas direto no texto. A #475 só acrescenta a elas.
_SINAIS_FORTES = "*＊∗✱✳•●◦∙·⋅"
_SINAIS_470 = _SINAIS_FORTES + "#_xXｘＸ×"
_OCULTO_470 = f"[{_SINAIS_470}]"
_POSICAO_470 = f"[0-9{_SINAIS_470}]"
_ENTRE_470 = r"[\s./\\\-‐-―]{0,3}"
_PARCIAL_470 = re.compile(
    rf"(?<![0-9{_SINAIS_FORTES}])(?<!{_POSICAO_470}[./-])"
    rf"(?P<a>{_OCULTO_470}{{3,5}}|{_POSICAO_470}{{3}})(?P<s1>{_ENTRE_470})"
    rf"(?P<b>{_POSICAO_470}{{3}})(?P<s2>{_ENTRE_470})"
    rf"(?P<c>{_POSICAO_470}{{3}}){_ENTRE_470}"
    rf"(?P<d>{_OCULTO_470}{{2,4}}|{_POSICAO_470}{{2}})"
    rf"(?![0-9{_SINAIS_FORTES}])(?![./-]{_POSICAO_470})"
)

# Grafias da #475: posições 3-3-3-2, com dígito ou sinal de ocultação. A busca
# roda numa cópia legível do texto, e só o trecho achado muda no original.
_SINAIS = "*∗✱✳•●◦∙·⋅#_xX×"
# Sinais que a cópia legível troca por um dos de cima.
_EQUIVALENTES = str.maketrans("○■█□Хх", "****Xx")
_OCULTO = f"[{_SINAIS}]"
_POSICAO = f"[0-9{_SINAIS}]"
_ENTRE = r"[\s./\\\-‐-―,:;|'_·•]{0,3}"
# Uma sequência de sinais é lida desde o começo, então o custo cresce com o tamanho do texto.
# Dígito colado só impede quando o trecho também começa ou termina em dígito.
_INICIO = rf"(?<!{_OCULTO}(?={_OCULTO}))(?<![0-9](?=[0-9]))"
_PARCIAL = re.compile(
    rf"{_INICIO}"
    rf"(?P<a>{_OCULTO}+|{_POSICAO}{{3}})(?P<s1>{_ENTRE})"
    rf"(?P<b>{_POSICAO}{{3}})(?P<s2>{_ENTRE})"
    rf"(?P<c>{_POSICAO}{{3}})"
    rf"(?P<s3>{_ENTRE})"
    # Sinais seguidos de ".000" já são o começo do número vizinho.
    rf"(?P<d>{_POSICAO}{{2}}(?![0-9{_SINAIS}])|{_OCULTO}+(?![{_SINAIS}])(?![./][0-9]{{3}}))"
)
# Sem os dois últimos: três sinais ou mais, dois blocos de dígitos e nenhum número depois.
_SEM_FINAL = re.compile(
    rf"(?<!R\$)(?<!R\$ ){_INICIO}{_OCULTO}{{3,}}{_ENTRE}"
    rf"[0-9]{{3}}{_ENTRE}[0-9]{{3}}(?!{_ENTRE}[0-9{_SINAIS}])"
)
# Os 11 caracteres juntos, com sinais só nas pontas.
_COLADO = re.compile(
    rf"(?<![^\W0-9_])(?<![0-9{_SINAIS}])(?=[0-9{_SINAIS}]{{11}}(?![0-9{_SINAIS}]))"
    rf"{_OCULTO}*[0-9]{{6,}}{_OCULTO}*(?![0-9{_SINAIS}])"
)
_CELULAR = re.compile(r"[1-9]{2}9")
# Sinais que também são texto comum: só valem no desenho 3.3.3-2 com os pontos e o hífen.
_AMBIGUOS = r"\-.?+~$@NAZnaz"
_PONTUADO = re.compile(
    rf"(?<![0-9])[{_AMBIGUOS}{_SINAIS}]{{3}}\.?[0-9]{{3}}\.[0-9]{{3}}-"
    rf"[{_AMBIGUOS}{_SINAIS}]{{1,2}}(?![0-9])"
)
# Escapes de URL (um caractere UTF-8), entidades e marcas HTML, espaços seguidos.
# A máscara já posta não volta a contar como sinal: senão ela come o número vizinho.
_ESCAPE = re.compile(
    rf"(?P<mascara>{re.escape(CPF_MASCARA)})|"
    r"(?P<url>%[0-7][0-9A-Fa-f]|%[CDcd][0-9A-Fa-f]%[89ABab][0-9A-Fa-f]"
    r"|%[Ee][0-9A-Fa-f](?:%[89ABab][0-9A-Fa-f]){2})"
    r"|(?P<entidade>&(?:#[0-9]{1,7}|#[xX][0-9A-Fa-f]{1,6}|[A-Za-z]{2,8});)"
    r"|(?P<marca></?[A-Za-z][^<>]{0,40}>)"
    r"|(?P<espaco>\s+)"
    r"|(?P<outro>.)",
    re.S,
)


def _copia_de_busca(nome: str) -> str:
    # Um decimal vira um dígito ASCII na cópia de busca (#188). Cada posição
    # continua correspondendo à original, inclusive em nomes com grafias mistas.
    if nome.isascii():
        return nome
    return "".join(str(int(c)) if c.isdecimal() else c for c in nome)


def _ler(achado: re.Match[str]) -> str:
    """O trecho como se lê: sem escape, largura cheia nem caractere invisível."""
    trecho = achado.group()
    if achado.lastgroup == "mascara":
        return "¤"
    if achado.lastgroup == "marca":
        return ""
    if achado.lastgroup == "espaco":
        return " "
    if achado.lastgroup == "url":
        trecho = unquote(trecho)
    elif achado.lastgroup == "entidade":
        trecho = html.unescape(trecho)
    return "".join(_ler_caractere(c) for c in trecho)


def _ler_caractere(c: str) -> str:
    # Sobrescritos e afins continuam como estão: não são decimais.
    if unicodedata.category(c) != "No":
        c = unicodedata.normalize("NFKC", c)
    return "".join(
        str(unicodedata.decimal(x)) if x.isdecimal() else " " if x.isspace() else x
        for x in c.translate(_EQUIVALENTES).replace("\u2212", "-")
        if unicodedata.category(x) != "Cf"
    )


def _copia_legivel(nome: str) -> tuple[str, list[int], list[int]]:
    """A cópia e, para cada caractere dela, onde começa e termina no original."""
    partes: list[str] = []
    inicios: list[int] = []
    fins: list[int] = []
    for achado in _ESCAPE.finditer(nome):
        lido = _ler(achado)
        partes.append(lido)
        inicios.extend([achado.start()] * len(lido))
        fins.extend([achado.end()] * len(lido))
    return "".join(partes), inicios, fins


def _parcial_valido(achado: re.Match[str], sinais: str) -> bool:
    """Exige dígito e ocultação. Bloco misturado só vale com os pontos do CPF."""
    blocos = achado.group("a", "b", "c", "d")
    texto = "".join(blocos)
    if not any(c in sinais for c in texto) or not any(c in "0123456789" for c in texto):
        return False
    inteiros = all(b.isdecimal() or all(c in sinais for c in b) for b in blocos)
    return inteiros or ("." in achado["s1"] and "." in achado["s2"])


def _cpf_parcial(achado: re.Match[str]) -> bool:
    return (
        _parcial_valido(achado, _SINAIS)
        and _inicio_plausivel(achado)
        and _final_plausivel(achado)
    )


def _inicio_plausivel(achado: re.Match[str]) -> bool:
    """Um ou dois sinais no começo não podem ser o fim de uma palavra ou de um código."""
    a, b, c = achado.group("a", "b", "c")
    if len(a) >= 3 or not all(x in _SINAIS for x in a):
        return True
    antes = achado.string[max(0, achado.start() - 1) : achado.start()]
    return (b + c).isdecimal() and not antes.isalpha()


def _final_plausivel(achado: re.Match[str]) -> bool:
    """Vírgula em valor é centavo; um sinal colado ao terceiro bloco é texto."""
    s3, d = achado.group("s3", "d")
    antes = achado.string[max(0, achado.start() - 3) : achado.start()]
    if "," in s3 and (any(x.isdecimal() for x in d) or "R$" in antes):
        return False
    return not (len(d) == 1 and not s3 and d in _SINAIS)


def _aceitos(
    padrao: re.Pattern[str], copia: str, aceita: Callable[[re.Match[str]], bool]
) -> Iterator[tuple[int, int]]:
    """Um achado recusado não esconde outro que começa dentro dele."""
    posicao = 0
    while achado := padrao.search(copia, posicao):
        if aceita(achado):
            yield achado.span()
            posicao = achado.end()
        else:
            posicao = achado.start() + 1


def _colado_sensivel(achado: re.Match[str]) -> bool:
    texto = achado.group()
    return any(c in _SINAIS for c in texto) and not _CELULAR.match(texto)


def _achados_470(nome: str) -> Iterator[Trecho]:
    for achado in _PARCIAL_470.finditer(_copia_de_busca(nome)):
        if _parcial_valido(achado, _SINAIS_470):
            yield achado.span()


def _achados_475(nome: str) -> Iterator[Trecho]:
    copia, inicios, fins = _copia_legivel(nome)
    achados = [
        *_aceitos(_PARCIAL, copia, _cpf_parcial),
        *_aceitos(_COLADO, copia, _colado_sensivel),
        *(a.span() for p in (_SEM_FINAL, _PONTUADO) for a in p.finditer(copia)),
    ]
    for de, ate in achados:
        yield inicios[de], fins[ate - 1]


def _mascarar_parciais(nome: str) -> str:
    """Só as regras de posições, sem documentos nem números curtos."""
    achados = [*_achados_470(nome), *_achados_475(nome)]
    return _substituir(nome, _juntar(achados))


def _achados_documentos(nome: str) -> Iterator[Trecho]:
    for achado in _NUMERO_NO_NOME.finditer(_copia_de_busca(nome)):
        if achado.lastgroup == "cnpj":
            continue
        if achado.lastgroup == "serie" and not _serie_sensivel(achado):
            continue
        yield achado.span()


def _achados_curtos(nome: str) -> Iterator[Trecho]:
    return (achado.span() for achado in _NUMERO_CURTO.finditer(nome))


def _juntar(trechos: Iterable[Trecho]) -> list[Trecho]:
    """Ordena e funde os trechos sobrepostos; vizinhos que só se tocam ficam separados."""
    juntos: list[Trecho] = []
    for de, ate in sorted(trechos):
        if juntos and de < juntos[-1][1]:
            juntos[-1] = (juntos[-1][0], max(juntos[-1][1], ate))
        else:
            juntos.append((de, ate))
    return juntos


def _substituir(nome: str, trechos: list[Trecho]) -> str:
    partes: list[str] = []
    inicio = 0
    for de, ate in trechos:
        partes.extend((nome[inicio:de], CPF_MASCARA))
        inicio = ate
    partes.append(nome[inicio:])
    return "".join(partes)


def _ocultos(nome: str, regras: tuple[Regra, ...]) -> list[Trecho]:
    """Os trechos do texto original que um conjunto de regras oculta até estabilizar."""
    # Repete até estabilizar: trocar uma sequência pode deixar a vizinha como cadeia própria
    # (`<CPF> <9 dígitos>`). Cada volta relê o texto; sem limite, uma repetição longa
    # custaria o quadrado do tamanho. Passado o limite, oculta tudo.
    texto = nome
    origem = [(i, i + 1) for i in range(len(nome))]
    ocultos: list[Trecho] = []
    for _ in range(_VOLTAS):
        antes = texto
        for regra in regras:
            trechos = _juntar(regra(texto))
            novas: list[Trecho] = []
            inicio = 0
            for de, ate in trechos:
                alvo = (origem[de][0], origem[ate - 1][1])
                ocultos.append(alvo)
                novas += origem[inicio:de] + [alvo] * len(CPF_MASCARA)
                inicio = ate
            origem = novas + origem[inicio:]
            texto = _substituir(texto, trechos)
        if texto == antes:
            return ocultos
    return [(0, len(nome))]


# Sem parciais, com os da #470 e com os da #475. O parcial vem antes dos demais: senão a
# regra de 9 dígitos deixa sobra da ocultação.
_DEMAIS: tuple[Regra, ...] = (_achados_documentos, _achados_curtos)
_CONJUNTOS = (_DEMAIS, (_achados_470, *_DEMAIS), (_achados_475, *_DEMAIS))
# Nome real estabiliza em duas ou três voltas.
_VOLTAS = 16


def mascarar_cpf_no_nome(nome: str) -> str:
    """Protege CPF antes de gravar, exibir, buscar ou contar (#129, #213, #313)."""
    # A segunda aplicação não pode mudar o resultado.
    for _ in range(_VOLTAS):
        trechos = [t for regras in _CONJUNTOS for t in _ocultos(nome, regras)]
        mascarado = _substituir(nome, _juntar(trechos))
        if mascarado == nome:
            return nome
        nome = mascarado
    return CPF_MASCARA


def cpf_valido(numero: str) -> bool:
    """Verifica os dois dígitos de controle de um candidato sem pontuação."""
    if len(numero) != 11 or not numero.isdecimal() or len(set(numero)) == 1:
        return False
    for posicao in (9, 10):
        soma = sum(int(d) * (posicao + 1 - i) for i, d in enumerate(numero[:posicao]))
        if soma * 10 % 11 % 10 != int(numero[posicao]):
            return False
    return True


def tem_sequencia_sensivel(nome: str) -> bool:
    """Indica resíduo após a máscara, sem expor o nome nem duplicar o detector."""
    return mascarar_cpf_no_nome(nome) != nome


_OUTRO_CONTEXTO = re.compile(
    r"[.!?;|]\s|\b(?:tel|fone|telefone|cel|celular|whats\s?app|zap|wpp)\b",
    re.I,
)


def rotulo_cpf(achado: re.Match[str]) -> bool:
    """O rótulo vale até outro número, frase ou indicação de telefone."""
    antes = achado.string[max(0, achado.start() - 80) : achado.start()]
    depois = achado.string[achado.end() : achado.end() + 80]
    rotulo = re.search(r"\bcpf\b(\D*)\Z", antes, re.I)
    return bool(
        (rotulo and not _OUTRO_CONTEXTO.search(rotulo[1]))
        or re.match(r"\s*[(\[]\s*cpf\s*[)\]]", depois, re.I)
        or re.fullmatch(r"\s*[-:–]?\s*cpf[.\s]*", depois, re.I)
    )


def _serie_sensivel(achado: re.Match[str]) -> bool:
    """Uma janela basta para proteger a cadeia, inclusive janelas sobrepostas."""
    if rotulo_cpf(achado) or _BLOCOS_VISIVEIS.search(achado.group()):
        return True
    digitos = re.sub(r"\D", "", achado.group())
    return any(cpf_valido(digitos[i : i + 11]) for i in range(len(digitos) - 10))
