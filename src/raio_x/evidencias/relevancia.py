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
_ASPAS_FINAIS = "\"'”’»"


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


def normalizar(texto: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", texto).casefold().split())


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


def _unidade_apos_numero(texto: str, inicio: int, pos: int) -> bool:
    """Reconhece tanto '10 min.' como '10min.', sem cortar uma continuação."""
    palavra = texto[inicio:pos]
    unidade = palavra.lstrip("0123456789")
    if unidade != palavra:
        # Uma forma compacta como "24h." também pode encerrar a frase.
        return unidade in _UNIDADES
    if inicio < 2 or texto[inicio - 1] != " " or not texto[inicio - 2].isdecimal():
        return False
    if unidade in _UNIDADES:
        return True
    # Se uma forma curta precede uma continuação, prefira não separar.
    return (
        len(unidade) <= 3
        and unidade.isalpha()
        and texto.startswith(
            (" e ", " nem ", " ou ", " com ", " não ", " nao ", " nunca ", " sem "),
            pos + 1,
        )
    )


def _ponto_final(texto: str, pos: int) -> bool:
    """Na dúvida, mantenha o marcador e o valor juntos (#222)."""
    depois = pos + 1
    while depois < len(texto) and texto[depois] in _ASPAS_FINAIS:
        depois += 1
    if depois < len(texto) and texto[depois] != " ":
        return False
    if depois > pos + 1:
        return True  # O ponto encerra a citação, inclusive após uma unidade.
    inicio = pos
    while inicio and texto[inicio - 1].isalnum():
        inicio -= 1
    if _unidade_apos_numero(texto, inicio, pos):
        return False
    palavra = texto[inicio:pos]
    if not palavra.isalpha():
        return True
    if len(palavra) == 1 or palavra in _ABREVIACOES:
        return False
    # O último ponto de uma abreviação composta também pode preceder um espaço.
    return inicio == 0 or texto[inicio - 1] != "."


def _limites_de_frase(texto: str) -> str:
    """Marque os fins de frase sem mudar os índices do texto normalizado."""
    return "".join(
        "." if c in "!?" or (c == "." and _ponto_final(texto, i)) else " "
        for i, c in enumerate(texto)
    )


def _sustenta_por_presenca(valor: str, trecho: str) -> bool:
    """Uma menção negada basta para deixar a decisão ao validador semântico."""
    v, t = normalizar(valor), normalizar(trecho)
    if len(v) < MIN_VALOR_NO_TRECHO:
        return False
    # Procure os limites fora do valor para preservar a pontuação dele (ex.: 1.200).
    limites = _limites_de_frase(t)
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
