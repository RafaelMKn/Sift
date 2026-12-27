"""Máscara de CPF em texto livre (#129, #213, #313, #470).

Regra comum ao catálogo, ao verificador de resíduos, ao site e à base de empresas.
"""

from __future__ import annotations

import re

# Máscara fixa do CPF no nome empresarial (#129): nenhum dígito, então nada do número
# original sobrevive nem somado a outro campo.
CPF_MASCARA = "***.***.***-**"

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

# Grafias da #470: posições 3-3-3-2, com dígito ou sinal de ocultação.
# Os tamanhos são limitados, então o custo cresce só com o tamanho do texto.
_SINAIS_FORTES = "*＊∗✱✳•●◦∙·⋅"
_SINAIS = _SINAIS_FORTES + "#_xXｘＸ×"
_OCULTO = f"[{_SINAIS}]"
_POSICAO = f"[0-9{_SINAIS}]"
_ENTRE = r"[\s./\\\-‐-―]{0,3}"
_PARCIAL = re.compile(
    rf"(?<![0-9{_SINAIS_FORTES}])(?<!{_POSICAO}[./-])"
    rf"(?P<a>{_OCULTO}{{3,5}}|{_POSICAO}{{3}})(?P<s1>{_ENTRE})"
    rf"(?P<b>{_POSICAO}{{3}})(?P<s2>{_ENTRE})"
    rf"(?P<c>{_POSICAO}{{3}}){_ENTRE}"
    rf"(?P<d>{_OCULTO}{{2,4}}|{_POSICAO}{{2}})"
    rf"(?![0-9{_SINAIS_FORTES}])(?![./-]{_POSICAO})"
)


def _copia_de_busca(nome: str) -> str:
    # Um decimal vira um dígito ASCII na cópia de busca (#188). Cada posição
    # continua correspondendo à original, inclusive em nomes com grafias mistas.
    if nome.isascii():
        return nome
    return "".join(str(int(c)) if c.isdecimal() else c for c in nome)


def _cpf_parcial(achado: re.Match[str]) -> bool:
    """Exige dígito e ocultação. Bloco misturado só vale com os pontos do CPF."""
    blocos = achado.group("a", "b", "c", "d")
    texto = "".join(blocos)
    if not any(c in _SINAIS for c in texto) or not any(
        c in "0123456789" for c in texto
    ):
        return False
    inteiros = all(b.isdecimal() or all(c in _SINAIS for c in b) for b in blocos)
    return inteiros or ("." in achado["s1"] and "." in achado["s2"])


def _mascarar_parciais(nome: str) -> str:
    partes: list[str] = []
    inicio = 0
    for achado in _PARCIAL.finditer(_copia_de_busca(nome)):
        if not _cpf_parcial(achado):
            continue
        partes.extend((nome[inicio : achado.start()], CPF_MASCARA))
        inicio = achado.end()
    partes.append(nome[inicio:])
    return "".join(partes)


def _mascarar_documentos(nome: str) -> str:
    busca = _copia_de_busca(nome)
    partes: list[str] = []
    inicio = 0
    for achado in _NUMERO_NO_NOME.finditer(busca):
        if achado.lastgroup == "cnpj":
            continue
        if achado.lastgroup == "serie" and not _serie_sensivel(achado):
            continue
        partes.extend((nome[inicio : achado.start()], CPF_MASCARA))
        inicio = achado.end()
    partes.append(nome[inicio:])
    return "".join(partes)


def mascarar_cpf_no_nome(nome: str) -> str:
    """Protege CPF antes de gravar, exibir, buscar ou contar (#129, #213, #313)."""
    # Repete até estabilizar: trocar uma sequência pode deixar a vizinha como cadeia própria
    # (`<CPF> <9 dígitos>`), e a segunda aplicação da máscara não pode mudar o resultado.
    # Cada volta troca dígitos por `*`, então o laço termina.
    while True:
        # O parcial vem antes: senão a regra de 9 dígitos deixa sobra da ocultação.
        completo = _mascarar_documentos(_mascarar_parciais(nome))
        mascarado = _NUMERO_CURTO.sub(CPF_MASCARA, completo)
        if mascarado == nome:
            return nome
        nome = mascarado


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
