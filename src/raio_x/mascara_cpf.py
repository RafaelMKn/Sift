"""Máscara de CPF no nome empresarial (#129, #213).

Regra geral, na camada mais baixa: usada pela carga do catálogo e pela consulta de CNPJ.
"""

from __future__ import annotations

import re

# Máscara fixa do CPF no nome empresarial (#129): nenhum dígito, então nada do número
# original sobrevive nem somado a outro campo.
CPF_MASCARA = "***.***.***-**"

# Dígito é só `[0-9]` (ASCII): a decodificação ISO-8859-1 não produz outros algarismos
# decimais, e `¹ ² ³` (nem dígito de outro sistema) não formam um número. Cadeia é uma
# sequência de dígitos unidos, dois a dois, por no máximo um separador (`.`, `-`, espaço ou
# `/`). A cadeia vale INTEIRA, nas duas pontas: de 9 a 11 dígitos vira a máscara; de 12 em
# diante fica como está, inteira (#213). A ordem das alternativas importa: o CNPJ (14
# dígitos, com ou sem pontuação) é reconhecido antes, para não ser tratado como número
# pessoal. Depois dele:
# - `cpf`: o CPF no formato antigo da #129 (11 dígitos 3-3-3-2). Para ele, só `.`, `-` e
#   `/` colam um número vizinho à cadeia; o espaço separa dois números, como na #129
#   (rótulo `0001 <CPF>`, `<CPF> <CNPJ>`), então um vizinho por espaço não o protege. Com
#   vizinho colado, ele fica inteiro (L-051). Exceção histórica: `<CPF>-5` (hífen e UM
#   dígito isolado) sai mascarado e o `-5` fica;
# - `numero`: de 9 a 11 dígitos, contíguos ou com um separador (inclusive espaço) entre
#   dois dígitos quaisquer, em qualquer posição do nome e colados ou não a letras, sem
#   dígito nem `<separador><dígito>` nas pontas. Deixa de fora o número de 12 dígitos ou
#   mais e o de 8 ou menos (série, lote, protocolo, ano, "24 Horas").
_SEPARADOR = r"[. /\-]"
_COLA = r"[./-]"
_FIM_DA_CADEIA = rf"(?![0-9])(?!{_SEPARADOR}[0-9])"
_NUMERO_NO_NOME = re.compile(
    r"(?P<cnpj>(?<![0-9])[0-9]{2}\.?[0-9]{3}\.?[0-9]{3}/?[0-9]{4}-?[0-9]{2}(?![0-9]))"
    rf"|(?P<cpf>(?<![0-9])(?<![0-9]{_COLA})"
    r"[0-9]{3}[. ]?[0-9]{3}[. ]?[0-9]{3}[-. ]?[0-9]{2}"
    rf"(?![0-9])(?:(?!{_COLA}[0-9])|(?=-[0-9](?![0-9])(?!{_COLA}[0-9]))))"
    rf"|(?P<numero>(?<![0-9])(?<![0-9]{_SEPARADOR})"
    rf"(?:[0-9]{_SEPARADOR}?){{8,10}}[0-9]{_FIM_DA_CADEIA})"
)


def mascarar_cpf_no_nome(nome: str) -> str:
    """Troca por `CPF_MASCARA` a sequência de 9 a 11 dígitos do nome (#129, #213).

    - Sequência de 9, 10 ou 11 dígitos ASCII (`[0-9]`), contígua ou com um separador
      (`.`, `-`, espaço ou `/`) entre dois dígitos, em qualquer posição do nome e colada
      ou não a letras. A cadeia INTEIRA de dígitos e separadores, nas duas pontas, precisa
      ter de 9 a 11 dígitos: o dígito que vem depois de um separador faz parte da cadeia.
      Duas exceções, ambas da #129 e ambas só para o CPF de 11 dígitos no formato 3-3-3-2:
      (1) `<CPF>-5` (hífen e um único dígito isolado) sai mascarado e o `-5` fica; (2) só
      `.`, `-` e `/` colam um vizinho, e o espaço separa dois números (`0001 <CPF>`,
      `<CPF> <CNPJ>`): o CPF é mascarado e o vizinho vale como número próprio (9 a 11
      dígitos mascara; 8 ou menos e 12 ou mais ficam). Preservar o CPF inteiro nesse caso
      deixaria um CPF visível, contra a #111.
    - Todo o resto fica como está: CNPJ (14 dígitos, com ou sem pontuação), números de 1
      a 8 dígitos (ano, "24 Horas", série curta), cadeias de 12 dígitos ou mais (inteiras,
      com qualquer separador, em qualquer borda, salvo quando trazem um CPF no formato
      antigo separado do vizinho por espaço, as duas exceções acima), e dígitos que não
      são ASCII (`²`, arábico-índico, largura total). A segunda aplicação da máscara não
      muda o resultado.
    """

    def trocar(achado: re.Match[str]) -> str:
        return CPF_MASCARA if achado.lastgroup in ("cpf", "numero") else achado.group()

    # Repete até estabilizar: trocar uma sequência pode deixar a vizinha como cadeia própria
    # (`<CPF> <9 dígitos>`), e a segunda aplicação da máscara não pode mudar o resultado.
    # Cada volta troca dígitos por `*`, então o laço termina.
    while (mascarado := _NUMERO_NO_NOME.sub(trocar, nome)) != nome:
        nome = mascarado
    return nome


def cpf_valido(numero: str) -> bool:
    """Verifica os dois dígitos de controle de um candidato sem pontuação."""
    if len(numero) != 11 or not numero.isdecimal() or len(set(numero)) == 1:
        return False
    for posicao in (9, 10):
        soma = sum(int(d) * (posicao + 1 - i) for i, d in enumerate(numero[:posicao]))
        if soma * 10 % 11 % 10 != int(numero[posicao]):
            return False
    return True
