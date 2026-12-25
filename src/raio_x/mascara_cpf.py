"""Máscara de CPF em texto livre (#129, #213, #313).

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
_BLOCO = r"(?:\d{3}[^\d*]*){3}\d{2}"
_CNPJ = r"\d{2}[. ]?\d{3}[. ]?\d{3}[/ ]?\d{4}[- ]?\d{2}"
_SINAL = r"(?:[^\w\s*]|_)"
_BLOCOS_VISIVEIS = re.compile(r"(?:\d{3}\D+){3}\d{2}")
_NUMERO_NO_NOME = re.compile(
    rf"(?P<cnpj>(?<!\d)(?<!\d{_COLA}){_CNPJ}(?!\d)(?!{_COLA}\d))"
    rf"|(?P<cpf>(?<!\d)(?<!\d{_COLA}){_BLOCO}"
    rf"(?!\d)(?:(?!{_COLA}\d)|(?=-\d(?!\d)(?!{_COLA}\d))))"
    rf"|(?P<serie>(?<!\d)\d(?:{_SINAL}*\d){{11,}})"
    # Um espaço isolado pode separar o rótulo numérico de uma série de oito
    # dígitos. Em blocos por espaço, exija o espaço nas três divisões.
    r"|(?P<espacados>(?<!\d)\d{3,} \d{3} \d{3} \d{2,}(?![\W_]*\d))"
    r"|(?P<blocos>(?<!\d)\d{3,}(?! \d)[^\d*]+(?:\d{3}[^\d*]+){2}\d{2,}(?![\W_]*\d))"
    rf"|(?P<intercalado>(?<!\d)(?<!\d{_COLA})\d(?:[\W_]*\d){{10}}(?!{_SINAL}*\d))"
)
# Só depois dos documentos completos: uma quebra no meio de um CPF misto
# pode deixar um prefixo ASCII que completa nove dígitos com o número anterior.
_NUMERO_CURTO = re.compile(
    rf"(?<![0-9])(?<![0-9]{_SEPARADOR})(?:[0-9]{_SEPARADOR}?){{8,10}}[0-9]{_FIM_DA_CADEIA}"
)


def mascarar_cpf_no_nome(nome: str) -> str:
    """Protege CPF antes de gravar, exibir, buscar ou contar (#129, #213, #313)."""

    def trocar(achado: re.Match[str]) -> str:
        if achado.lastgroup == "cnpj":
            return achado.group()
        if achado.lastgroup == "serie" and not _serie_sensivel(achado):
            return achado.group()
        return CPF_MASCARA

    # Repete até estabilizar: trocar uma sequência pode deixar a vizinha como cadeia própria
    # (`<CPF> <9 dígitos>`), e a segunda aplicação da máscara não pode mudar o resultado.
    # Cada volta troca dígitos por `*`, então o laço termina.
    while True:
        completo = _NUMERO_NO_NOME.sub(trocar, nome)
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


def rotulo_cpf(achado: re.Match[str]) -> bool:
    """O rótulo anterior não atravessa outro número para atingir este."""
    antes = achado.string[max(0, achado.start() - 80) : achado.start()]
    depois = achado.string[achado.end() : achado.end() + 80]
    return bool(
        re.search(r"\bcpf\b\D*$", antes, re.I)
        or re.match(r"\s*[(\[]\s*cpf\s*[)\]]", depois, re.I)
        or re.fullmatch(r"\s*[-:–]?\s*cpf[.\s]*", depois, re.I)
    )


def _serie_sensivel(achado: re.Match[str]) -> bool:
    """Uma janela basta para proteger a cadeia, inclusive janelas sobrepostas."""
    if rotulo_cpf(achado) or _BLOCOS_VISIVEIS.search(achado.group()):
        return True
    digitos = re.sub(r"\D", "", achado.group())
    return any(cpf_valido(digitos[i : i + 11]) for i in range(len(digitos) - 10))
