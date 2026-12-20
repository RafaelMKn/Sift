"""Relevância de uma Evidence para um Claim (#200).

Duas camadas, nesta ordem:

1. **Determinística** (`relevancia_deterministica`). Sem IA e sem rede. Uma Evidence só
   sustenta um Claim quando:
   - ela aponta uma FieldObservation do **mesmo campo** do Claim (e, se a observação tem alvo,
     o alvo é o do Claim) **e o valor da observação, normalizado, é o do Claim**: método
     `campo`; ou
   - o **valor do Claim, normalizado, aparece no trecho**: método `valor_no_trecho`.

   Se a FieldObservation é do mesmo campo e alvo mas o valor normalizado **difere** do Claim, o
   resultado é `nao_sustenta` (método `campo`), com o valor da observação preservado: a
   divergência fica visível no vínculo e não conta como apoio ao Claim (L-107). Uma observação
   sem valor não decide pelo campo.

   Fora disso o resultado é `inconclusivo`. A regra é só de presença do texto: ela não lê
   negação ("não atendemos 24h" contém "24h"). Decidir isso é papel do `ValidadorSemantico`
   (parte 3 da #41), que hoje só é consultado quando o resultado é `inconclusivo`.
2. **Semântica**, por um `ValidadorSemantico` injetado, só para o que ficou `inconclusivo`.

A normalização é a mesma para campo e valor: NFKC, `casefold` e espaços colapsados.
"""

import unicodedata
from dataclasses import dataclass
from typing import Protocol

from raio_x.empresas import Alvo
from raio_x.evidencias.tipos import Metodo, Veredito

# Valor curto demais ("5", "sim") aparece em qualquer texto: não decide por presença.
MIN_VALOR_NO_TRECHO = 3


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
    v, t = normalizar(valor), normalizar(trecho)
    if len(v) < MIN_VALOR_NO_TRECHO:
        return False
    inicio = t.find(v)
    while inicio != -1:
        fim = inicio + len(v)
        antes = not v[0].isalnum() or inicio == 0 or not t[inicio - 1].isalnum()
        depois = not v[-1].isalnum() or fim == len(t) or not t[fim].isalnum()
        if antes and depois:
            return True
        inicio = t.find(v, inicio + 1)
    return False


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
    if trecho is not None and valor_no_trecho(valor, trecho):
        return Decisao(Veredito.SUSTENTA, Metodo.VALOR_NO_TRECHO, valor)
    return Decisao(Veredito.INCONCLUSIVO, Metodo.NENHUM, None)
