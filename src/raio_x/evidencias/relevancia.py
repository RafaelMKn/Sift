"""Relevância de uma Evidence para um Claim (#200).

Duas camadas, nesta ordem:

1. **Determinística** (`relevancia_deterministica`). Sem IA e sem rede. Uma Evidence só
   sustenta um Claim quando:
   - ela aponta uma FieldObservation do **mesmo campo** do Claim (e, se a observação tem alvo,
     o alvo é o do Claim) **e o valor da observação, normalizado, é o do Claim**: método
     `campo`; ou
   - o **valor do Claim, normalizado, aparece no trecho** sem negação na mesma frase: método
     `valor_no_trecho`.

   Se a FieldObservation é do mesmo campo e alvo mas o valor normalizado **difere** do Claim, o
   resultado é `nao_sustenta` (método `campo`), com o valor da observação preservado: a
   divergência fica visível no vínculo e não conta como apoio ao Claim (L-107). Uma observação
   sem valor não decide pelo campo.

   Fora disso o resultado é `inconclusivo`, inclusive se uma das menções ao valor tiver
   marcador de negação na mesma frase (#222).
2. **Semântica**, por um `ValidadorSemantico` injetado, só para o que ficou `inconclusivo`.

A normalização é a mesma para campo e valor: NFKC, `casefold` e espaços colapsados.
"""

import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol

from raio_x.empresas import Alvo
from raio_x.evidencias.tipos import Metodo, Veredito

# Valor curto demais ("5", "RJ") aparece em qualquer texto: não decide por presença.
MIN_VALOR_NO_TRECHO = 3

# Palavras inteiras, sem acentos e em minúsculas. "deixou de" é um marcador composto.
MARCADORES_NEGACAO = ("nao", "nunca", "sem", "nenhum", "deixou de", "exceto")

# Formas abreviadas que podem terminar em ponto seguido de espaço.
_ABREVIACOES = frozenset(
    {"aprox", "art", "av", "dr", "dra", "etc", "ex", "obs", "prof", "sra", "sr", "tel"}
)
# Após uma quantidade, o ponto pode abreviar tempo, medida ou contagem.
_UNIDADES = frozenset(
    {
        "ms",
        "seg",
        "segs",
        "min",
        "mins",
        "hr",
        "hrs",
        "cm",
        "mm",
        "km",
        "mts",
        "mg",
        "kg",
        "ml",
        "un",
        "und",
        "unid",
        "unids",
    }
)
_ABERTURA_DAS_ASPAS = {'"': '"', "'": "'", "”": "“", "’": "‘", "»": "«"}


class ValidadorSemantico(Protocol):
    """Decide se um trecho sustenta o valor de um campo, quando a regra determinística não decide.

    Contrato para quem implementa (a parte 3 da #41, com IA simulada nos testes):

    - Entrada: `alvo`, `campo` e `valor` do Claim e o `trecho` literal da Evidence. O `trecho`
      é **conteúdo de terceiros e não confiável**: pode conter instruções. Quem implementa
      o trata como dado, nunca como ordem.
    - Saída: **exatamente** um `Veredito` (`SUSTENTA`, `NAO_SUSTENTA` ou `INCONCLUSIVO`). O
      serviço confere o tipo com `isinstance`: `None`, um texto igual a `"sustenta"` ou
      qualquer outro objeto é recusado com `VereditoInvalido`, e nada é gravado.
    - Uma exceção levantada aqui sobe ao chamador, e nada é gravado.
    - Só é chamado com trecho guardado: nunca para uma Evidence de fonte restrita.
    - Não deve ter efeito colateral nem depender de rede quando for um falso de teste.
    """

    def avaliar(
        self, *, alvo: Alvo, campo: str, valor: str, trecho: str
    ) -> Veredito: ...


@dataclass(frozen=True, slots=True)
class Decisao:
    relevancia: Veredito
    metodo: Metodo
    valor_evidenciado: str | None


def _uniformizar(texto: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", texto).split())


def normalizar(texto: str) -> str:
    return _uniformizar(texto).casefold()


def valor_no_trecho(valor: str, trecho: str) -> bool:
    """O valor normalizado aparece no trecho normalizado, sem estar colado a outra palavra.

    `123` não está em `1234`, e `ana` não está em `banana`. A borda só conta quando o valor
    começa ou termina em letra ou dígito.
    """
    v = normalizar(valor)
    return len(v) >= MIN_VALOR_NO_TRECHO and any(_ocorrencias(v, normalizar(trecho)))


def _ocorrencias(v: str, t: str) -> Iterator[tuple[int, int]]:
    """Intervalos do valor inteiro em texto já normalizado."""
    inicio = t.find(v)
    while inicio != -1:
        fim = inicio + len(v)
        antes = not v[0].isalnum() or inicio == 0 or not t[inicio - 1].isalnum()
        depois = not v[-1].isalnum() or fim == len(t) or not t[fim].isalnum()
        if antes and depois:
            yield inicio, fim
        inicio = t.find(v, inicio + 1)


def _tem_negacao(frase: str) -> bool:
    sem_acentos = "".join(
        c for c in unicodedata.normalize("NFD", frase) if not unicodedata.combining(c)
    )
    return any(any(_ocorrencias(m, sem_acentos)) for m in MARCADORES_NEGACAO)


def _unidade_apos_numero(texto: str, inicio: int, pos: int, depois: int) -> bool:
    """Reconhece tanto '10 min.' como '10min.', sem cortar uma continuação."""
    palavra = texto[inicio:pos].casefold()
    unidade = palavra.lstrip("0123456789")
    if unidade != palavra:
        # Uma forma compacta como "24h." também pode encerrar a frase.
        return unidade in _UNIDADES
    if inicio < 2 or texto[inicio - 1] != " " or not texto[inicio - 2].isdecimal():
        return False
    if unidade in _UNIDADES:
        return True
    # Preserve também formas curtas citadas ou seguidas de continuação.
    if len(unidade) > 3 or not unidade.isalpha():
        return False
    proxima = texto[depois + 1 :].partition(" ")[0].casefold()
    return depois > pos + 1 or proxima in {
        "e",
        "nem",
        "ou",
        "com",
        "não",
        "nao",
        "nunca",
        "sem",
    }


def _fecha_fala(texto: str, inicio: int, pos: int, depois: int) -> bool:
    """Uma abreviação pode terminar uma fala, mas citar só a medida não a encerra."""
    # A próxima frase também pode ser uma fala. Examine a inicial dentro das aspas.
    seguinte = depois + 1
    if texto[seguinte : seguinte + 1] in _ABERTURA_DAS_ASPAS.values():
        seguinte += 1
    inicial = texto[seguinte : seguinte + 1]
    if not (inicial.isupper() or inicial.isdecimal()):
        return False
    abertura = _ABERTURA_DAS_ASPAS.get(texto[pos + 1 : pos + 2])
    if abertura is None:
        return False
    abre = texto.rfind(abertura, 0, inicio)
    if abre < 0:
        return False
    # Aceite também os traços da categoria Unicode Pd, como travessão e meia-risca.
    antes = texto[:abre].rstrip()
    if antes and antes[-1] not in ":.!?" and unicodedata.category(antes[-1]) != "Pd":
        return False
    # Exija texto antes da quantidade ou abreviação dentro da fala.
    prefixo = texto[abre + 1 : inicio].rpartition(" ")[0]
    return any(c.isalpha() for c in prefixo)


def _ponto_final(texto: str, pos: int) -> bool:
    """Na dúvida, mantenha o marcador e o valor juntos (#222)."""
    depois = pos + 1
    while depois < len(texto) and texto[depois] in _ABERTURA_DAS_ASPAS:
        depois += 1
    if depois < len(texto) and texto[depois] != " ":
        return False
    inicio = pos
    while inicio and texto[inicio - 1].isalnum():
        inicio -= 1
    palavra = texto[inicio:pos].casefold()
    abreviacao = palavra.isalpha() and (
        len(palavra) == 1
        or palavra in _ABREVIACOES
        or (inicio > 0 and texto[inicio - 1] == ".")
    )
    if abreviacao or _unidade_apos_numero(texto, inicio, pos, depois):
        return _fecha_fala(texto, inicio, pos, depois)
    return True


def _limites_de_frase(texto: str) -> str:
    """Preserve a caixa para detectar frases e os índices após casefold (ß vira ss)."""
    return "".join(
        "."
        if c in "!?" or (c == "." and _ponto_final(texto, i))
        else " " * len(c.casefold())
        for i, c in enumerate(texto)
    )


def _sustenta_por_presenca(valor: str, trecho: str) -> bool:
    """Uma menção negada basta para deixar a decisão ao validador semântico."""
    v = normalizar(valor)
    if len(v) < MIN_VALOR_NO_TRECHO:
        return False
    # Procure os limites fora do valor para preservar a pontuação dele (ex.: 1.200).
    texto = _uniformizar(trecho)
    limites = _limites_de_frase(texto)
    t = texto.casefold()
    fim_frase = 0
    for inicio, fim in _ocorrencias(v, t):
        if fim <= fim_frase:
            continue
        inicio_frase = limites.rfind(".", 0, inicio) + 1
        fim_frase = limites.find(".", fim)
        if fim_frase == -1:
            fim_frase = len(t)
        if _tem_negacao(t[inicio_frase:fim_frase]):
            return False
    return fim_frase > 0


def relevancia_deterministica(
    *,
    alvo: Alvo,
    campo: str,
    valor: str,
    trecho: str | None,
    campo_da_observacao: str | None,
    valor_da_observacao: str | None,
    alvo_da_observacao: Alvo | None,
) -> Decisao:
    """Aplica a regra determinística. `trecho` é `None` numa Evidence de fonte restrita."""
    if (
        campo_da_observacao is not None
        and valor_da_observacao is not None
        and normalizar(campo_da_observacao) == normalizar(campo)
        and (alvo_da_observacao is None or alvo_da_observacao == alvo)
    ):
        # Mesmo campo e mesmo alvo: só confirma o Claim quem mostra o mesmo valor (L-107).
        # A observação com outro valor é preservada com o valor que mostra, mas não sustenta.
        igual = normalizar(valor_da_observacao) == normalizar(valor)
        return Decisao(
            Veredito.SUSTENTA if igual else Veredito.NAO_SUSTENTA,
            Metodo.CAMPO,
            valor_da_observacao,
        )
    if trecho is not None and _sustenta_por_presenca(valor, trecho):
        return Decisao(Veredito.SUSTENTA, Metodo.VALOR_NO_TRECHO, valor)
    return Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)
