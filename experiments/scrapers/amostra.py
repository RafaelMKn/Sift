"""Leitura e validação da amostra (perfil, URL) e do gabarito. Sem efeito colateral."""

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .campos import CAMPOS, normalizar
from .rede import eh_ip_literal, host_reservado

PERFIS = ("ecommerce", "b2b_servicos", "clinica", "saas", "outro")
MAX_AMOSTRA_BYTES = 2 * 1024 * 1024


class EntradaInvalida(ValueError):
    """Entrada ausente, vazia, malformada ou fora da regra."""


@dataclass(frozen=True)
class Candidato:
    perfil: str
    url: str


def validar_url(url: str, loopback: bool) -> None:
    partes = urlsplit(url)
    host = (partes.hostname or "").lower()
    if partes.scheme not in ("http", "https") or not host:
        raise EntradaInvalida("URL precisa ser http(s) com host")
    if partes.username or partes.password:
        raise EntradaInvalida("URL com credenciais não é aceita")
    try:
        partes.port  # noqa: B018 — porta inválida levanta ValueError.
    except ValueError as erro:
        raise EntradaInvalida("porta inválida") from erro
    if eh_ip_literal(host) or "." not in host:
        raise EntradaInvalida(
            "host precisa ser um nome de domínio, não IP nem nome simples"
        )
    if loopback and not host_reservado(host):
        raise EntradaInvalida(
            "no modo loopback só domínios reservados (example.com/.org/.net, .test, .invalid)"
        )


def ler_amostra(caminho: Path, loopback: bool) -> list[Candidato]:
    if not caminho.is_file():
        raise EntradaInvalida(f"amostra não encontrada: {caminho.name}")
    if caminho.stat().st_size > MAX_AMOSTRA_BYTES:
        raise EntradaInvalida("amostra acima de 2 MiB")
    try:
        linhas = list(csv.reader(caminho.read_text(encoding="utf-8").splitlines()))
    except (UnicodeDecodeError, csv.Error) as erro:
        raise EntradaInvalida(f"amostra ilegível: {type(erro).__name__}") from erro
    if not linhas or [c.strip() for c in linhas[0]] != ["perfil", "url"]:
        raise EntradaInvalida("amostra precisa começar com o cabeçalho 'perfil,url'")
    candidatos: list[Candidato] = []
    vistas: set[str] = set()
    for numero, linha in enumerate(linhas[1:], start=2):
        if not linha:
            continue
        candidatos.append(_candidato(numero, linha, loopback, vistas))
    if not candidatos:
        raise EntradaInvalida("amostra sem candidatos")
    return candidatos


def _candidato(
    numero: int, linha: list[str], loopback: bool, vistas: set[str]
) -> Candidato:
    if len(linha) != 2:
        raise EntradaInvalida(f"linha {numero}: esperadas 2 colunas (perfil,url)")
    perfil, url = (c.strip() for c in linha)
    if perfil not in PERFIS:
        raise EntradaInvalida(
            f"linha {numero}: perfil inválido {perfil!r}; use {', '.join(PERFIS)}"
        )
    try:
        validar_url(url, loopback)
    except EntradaInvalida as erro:
        raise EntradaInvalida(f"linha {numero}: {erro}") from erro
    if url in vistas:
        raise EntradaInvalida(f"linha {numero}: URL repetida")
    vistas.add(url)
    return Candidato(perfil, url)


def ler_gabarito(
    caminho: Path, candidatos: list[Candidato]
) -> dict[str, dict[str, list[str]]]:
    """URL -> campo -> valores. Toda URL da amostra precisa ter entrada (pode ser `{}`)."""
    if not caminho.is_file():
        raise EntradaInvalida(f"gabarito não encontrado: {caminho.name}")
    try:
        bruto = json.loads(caminho.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, ValueError) as erro:
        raise EntradaInvalida(f"gabarito ilegível: {type(erro).__name__}") from erro
    if not isinstance(bruto, dict):
        raise EntradaInvalida("gabarito precisa ser um objeto URL -> campos")
    urls = {c.url for c in candidatos}
    if urls - bruto.keys():
        raise EntradaInvalida(
            f"gabarito sem entrada para {len(urls - bruto.keys())} URL(s) da amostra"
        )
    if bruto.keys() - urls:
        raise EntradaInvalida(
            f"gabarito com {len(bruto.keys() - urls)} URL(s) fora da amostra"
        )
    return {url: _campos(url, campos) for url, campos in bruto.items()}


def _campos(url: str, campos: object) -> dict[str, list[str]]:
    if not isinstance(campos, dict):
        raise EntradaInvalida(
            "entrada do gabarito precisa ser um objeto campo -> valores"
        )
    resultado: dict[str, list[str]] = {}
    for campo, valores in campos.items():
        if campo not in CAMPOS:
            raise EntradaInvalida(
                f"gabarito: campo desconhecido {campo!r}; use {', '.join(CAMPOS)}"
            )
        itens = valores if isinstance(valores, list) else [valores]
        if not itens or not all(isinstance(i, str) and normalizar(i) for i in itens):
            raise EntradaInvalida(
                f"gabarito: valores de {campo!r} precisam ser textos não vazios"
            )
        resultado[campo] = [normalizar(i) for i in itens]
    return resultado
