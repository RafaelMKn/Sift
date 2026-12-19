"""robots.txt conforme a RFC 9309: grupos, correspondência mais longa e Crawl-delay."""

import math
import re
from dataclasses import dataclass, field

LIMITE_BYTES = 500 * 1024  # a RFC 9309 manda ler ao menos 500 KiB.
_PERCENTUAL = re.compile(r"%([0-9a-fA-F]{2})")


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


def _normalizar(texto: str) -> str:
    """Põe regra e caminho na mesma forma: não ASCII em `%XX` (UTF-8), `%XX` de caractere não
    reservado decodificado e o resto do `%xx` em maiúsculas."""

    def trocar(achado: re.Match[str]) -> str:
        caractere = chr(int(achado.group(1), 16))
        if caractere.isalnum() and caractere.isascii() or caractere in "-._~":
            return caractere
        return "%" + achado.group(1).upper()

    return _PERCENTUAL.sub(trocar, _octetos_nao_ascii(texto))


def _padrao(regra: str) -> re.Pattern[str]:
    ancorado = regra.endswith("$")
    corpo = regra[:-1] if ancorado else regra
    expressao = ".*".join(re.escape(parte) for parte in corpo.split("*"))
    return re.compile(expressao + ("$" if ancorado else ""), re.DOTALL)


@dataclass
class Grupo:
    agentes: list[str] = field(default_factory=list)
    regras: list[tuple[bool, str]] = field(default_factory=list)
    atrasos: list[str] = field(default_factory=list)


def _diretivas(texto: str):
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
        elif chave in ("allow", "disallow", "crawl-delay") and grupos:
            em_agentes = False
            _anotar(grupos[-1], chave, valor)
    return grupos


def _anotar(grupo: Grupo, chave: str, valor: str) -> None:
    if chave == "crawl-delay":
        grupo.atrasos.append(valor)
    elif valor:  # `Disallow:` vazio não proíbe nada e `Allow:` vazio não libera nada.
        grupo.regras.append((chave == "allow", _normalizar(valor)))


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
                raise CrawlDelayInvalido(f"Crawl-delay inválido: {valor[:40]!r}")
            atrasos.append(numero)
        return max(atrasos) if atrasos else None

    def permitido(self, caminho: str) -> bool:
        """`caminho` inclui a query. Vence a regra mais longa; empate libera."""
        alvo = _normalizar(caminho or "/")
        melhor_tamanho = -1
        resultado = True
        for permitir, padrao, tamanho in self._regras:
            if padrao.match(alvo) and (
                tamanho > melhor_tamanho or (tamanho == melhor_tamanho and permitir)
            ):
                melhor_tamanho, resultado = tamanho, permitir
        return resultado


def permite_tudo(agente: str) -> Robots:
    return Robots("", agente)
