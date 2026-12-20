"""robots.txt conforme a RFC 9309: grupos, correspondência mais longa e Crawl-delay.

Cópia adaptada de `experiments/scrapers/robots.py`: `src` não importa de `experiments`.
"""

import math
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import NamedTuple

LIMITE_BYTES = 500 * 1024  # a RFC 9309 manda ler ao menos 500 KiB.


class CrawlDelayInvalido(ValueError):
    """Crawl-delay do grupo aplicável não é um número finito e não negativo."""


def _octetos_nao_ascii(texto: str) -> str:
    """RFC 9309 §2.2.2: caractere fora do ASCII vira os octetos UTF-8, em `%XX` maiúsculo."""
    return "".join(
        c
        if c.isascii()
        else "".join(f"%{octeto:02X}" for octeto in c.encode("utf-8", "replace"))
        for c in texto
    )


_TOKEN = re.compile(r"%[0-9a-fA-F]{2}|.", re.DOTALL)
_RESERVADOS = ":/?#[]@!$&'()*+,;="  # RFC 3986, §2.2: gen-delims e sub-delims.


def _normalizar(texto: str, *, regra: bool = False) -> str:
    """Põe regra e caminho na mesma forma (RFC 9309 §2.2.2), comparável octeto a octeto.

    - não ASCII: octetos UTF-8 em `%XX`, hexadecimal maiúsculo;
    - `%XX` de caractere não reservado (letra, dígito, `-._~`): decodificado; os demais `%xx`
      ficam em maiúsculas e **não** são decodificados (um reservado codificado continua codificado,
      e `%25` continua `%25`);
    - caractere reservado literal: vira `%XX`, para casar com a forma codificada (a segunda linha
      da figura 4: `?baz=https://foo.bar` = `?baz=https%3A%2F%2Ffoo.bar`).

    Ficam literais os quatro delimitadores de estrutura, para não fundir segmentos: o `/` do
    caminho, o primeiro `?` (abre a consulta) e, dentro da consulta, o `&` e o `=`. Na consulta, o
    `/` e os demais reservados viram `%XX`. Na regra, o `*` (curinga) e o `$` do fim (âncora) são
    metacaracteres e ficam como estão; no caminho do pedido eles são caracteres comuns (`%2A`,
    `%24`).
    """
    texto = _octetos_nao_ascii(texto)
    saida: list[str] = []
    consulta = False
    for achado in _TOKEN.finditer(texto):
        pedaco = achado.group()
        if len(pedaco) == 3 and pedaco[0] == "%":
            saida.append(_octeto(pedaco))
        elif pedaco not in _RESERVADOS:
            saida.append(pedaco)
        elif _delimitador(pedaco, consulta, regra, achado.end() == len(texto)):
            saida.append(pedaco)
            consulta = consulta or pedaco == "?"
        else:
            saida.append(f"%{ord(pedaco):02X}")
    return "".join(saida)


def _octeto(pedaco: str) -> str:
    """`%XX` de não reservado vira o caractere; o resto fica em maiúsculas, ainda codificado."""
    caractere = chr(int(pedaco[1:], 16))
    if caractere.isalnum() and caractere.isascii() or caractere in "-._~":
        return caractere
    return pedaco.upper()


def _delimitador(caractere: str, consulta: bool, regra: bool, no_fim: bool) -> bool:
    """O reservado literal fica como está (delimitador ou metacaractere) em vez de virar `%XX`."""
    if caractere in "/?":
        return not consulta
    if caractere in "&=":
        return consulta
    if caractere == "*":
        return regra
    return caractere == "$" and regra and no_fim


class _Padrao(NamedTuple):
    """Regra do robots.txt já separada: trechos literais entre os `*` e a âncora `$` do fim."""

    partes: tuple[str, ...]
    ancorado: bool


def _padrao(regra: str) -> _Padrao:
    ancorado = regra.endswith("$")
    corpo = regra[:-1] if ancorado else regra
    return _Padrao(tuple(corpo.split("*")), ancorado)


def _casa(padrao: _Padrao, alvo: str) -> bool:
    """Casa o padrão no começo de `alvo` com custo linear, sem motor de regex.

    As regras vêm do site e são hostis por definição: um motor com retrocesso pode gastar tempo
    exponencial ou polinomial num `*a*a*a*b`. Aqui cada trecho literal é procurado uma só vez,
    adiante da posição anterior (a primeira ocorrência deixa o máximo de texto para os trechos
    seguintes), então o trabalho é proporcional ao tamanho do padrão mais o do alvo.
    """
    primeiro, *resto = padrao.partes
    if not alvo.startswith(primeiro):
        return False
    posicao = len(primeiro)
    if not resto:  # sem `*`: o `$` exige que o alvo termine aí.
        return not padrao.ancorado or len(alvo) == posicao
    for trecho in resto[:-1]:
        achado = alvo.find(trecho, posicao)
        if achado < 0:
            return False
        posicao = achado + len(trecho)
    ultimo = resto[-1]
    if padrao.ancorado:  # o último trecho tem de ser o fim do alvo, depois da posição.
        return len(alvo) - len(ultimo) >= posicao and alvo.endswith(ultimo)
    return alvo.find(ultimo, posicao) >= 0


@dataclass
class Grupo:
    agentes: list[str] = field(default_factory=list)
    regras: list[tuple[bool, str]] = field(default_factory=list)
    atrasos: list[str] = field(default_factory=list)


def _diretivas(texto: str) -> Iterator[tuple[str, str]]:
    texto = texto.encode("utf-8", "replace")[:LIMITE_BYTES].decode("utf-8", "replace")
    for linha in re.split(r"\r\n|\r|\n", texto.lstrip("\ufeff")):
        linha = linha.split("#", 1)[0].strip()
        chave, separador, valor = linha.partition(":")
        if separador:
            yield chave.strip().lower(), valor.strip()


def _grupos(texto: str) -> list[Grupo]:
    grupos: list[Grupo] = []
    em_agentes = False
    for chave, valor in _diretivas(texto):
        if chave == "user-agent":
            if not em_agentes:
                grupos.append(Grupo())
            grupos[-1].agentes.append(valor.lower())
            em_agentes = True
        elif chave == "crawl-delay" and grupos:
            # Extensão: RFC 9309, §2.2.4, manda registros que não são do protocolo não
            # interferirem no processamento dos definidos. Não encerra a sequência de
            # `User-agent`, senão uma linha de atraso entre dois agentes parte o grupo e solta as
            # regras de `Disallow` que vêm depois.
            grupos[-1].atrasos.append(valor)
        elif chave in ("allow", "disallow") and grupos:
            em_agentes = False
            _anotar(grupos[-1], chave, valor)
    return grupos


def _anotar(grupo: Grupo, chave: str, valor: str) -> None:
    if valor:  # `Disallow:` vazio não proíbe nada e `Allow:` vazio não libera nada.
        grupo.regras.append((chave == "allow", _normalizar(valor, regra=True)))


class Robots:
    """Regras aplicáveis a um agente, já resolvidas."""

    def __init__(self, texto: str, agente: str) -> None:
        grupos = _grupos(texto)
        agente = agente.lower()
        escolhidos = [g for g in grupos if agente in g.agentes]
        if not escolhidos:
            escolhidos = [g for g in grupos if "*" in g.agentes]
        self._regras = [
            (permitir, _padrao(regra), len(regra))
            for g in escolhidos
            for permitir, regra in g.regras
        ]
        self.crawl_delay = self._atraso([a for g in escolhidos for a in g.atrasos])

    @staticmethod
    def _atraso(valores: list[str]) -> float | None:
        atrasos = []
        for valor in valores:
            try:
                numero = float(valor)
            except ValueError:
                numero = math.nan
            if not math.isfinite(numero) or numero < 0:
                # Sem eco do valor lido: o texto do robots.txt não entra em mensagem (L-036).
                raise CrawlDelayInvalido("Crawl-delay inválido.")
            atrasos.append(numero)
        return max(atrasos) if atrasos else None

    def permitido(self, caminho: str) -> bool:
        """`caminho` inclui a query. Vence a regra mais longa; empate libera."""
        alvo = _normalizar(caminho or "/")
        melhor_tamanho = -1
        resultado = True
        for permitir, padrao, tamanho in self._regras:
            if _casa(padrao, alvo) and (
                tamanho > melhor_tamanho or (tamanho == melhor_tamanho and permitir)
            ):
                melhor_tamanho, resultado = tamanho, permitir
        return resultado


def permite_tudo(agente: str) -> Robots:
    return Robots("", agente)
