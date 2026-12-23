"""Rubrica versionada em dados (#252): tipos, validação e leitura do JSON.

A validação vive em `Rubrica`, para que uma rubrica montada em código passe pelas mesmas regras
da lida de `rubricas.json`. Toda recusa nomeia a posição e nunca repete o valor recebido.
"""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from importlib import resources
from typing import Any

from raio_x.rubricas.erros import RubricaInvalida

GRUPOS = (
    "cadastro_canais",
    "presenca_institucional",
    "maturidade_atendimento",
    "porte",
    "maturidade_digital",
)
GRUPO_PORTE = "porte"

_NOME = re.compile(r"[a-z][a-z0-9_]{0,63}")
_VERSAO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


class TipoDeNegocio(StrEnum):
    ECOMMERCE = "ecommerce"
    B2B_SERVICOS = "b2b_servicos"
    CLINICA = "clinica"
    SAAS = "saas"
    OUTRO = "outro"


@dataclass(frozen=True, slots=True)
class EixoDaRubrica:
    nome: str
    campos: tuple[str, ...]
    tipos_negocio: tuple[TipoDeNegocio, ...]


@dataclass(frozen=True, slots=True)
class GrupoDaRubrica:
    nome: str
    eixos: tuple[EixoDaRubrica, ...]


@dataclass(frozen=True, slots=True)
class Rubrica:
    """Rubrica válida. Construir com conteúdo inválido levanta `RubricaInvalida`."""

    versao: str
    grupos: tuple[GrupoDaRubrica, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.versao, str) or not _VERSAO.fullmatch(self.versao):
            raise RubricaInvalida("versao ausente ou fora do formato.")
        _conferir_grupos(self.grupos)


def _conferir_grupos(grupos: object) -> None:
    if not isinstance(grupos, tuple) or not all(
        isinstance(g, GrupoDaRubrica) for g in grupos
    ):
        raise RubricaInvalida("grupos deve ser uma sequência de grupos.")
    nomes = [g.nome for g in grupos]
    if any(n not in GRUPOS for n in nomes):
        raise RubricaInvalida("Há um grupo desconhecido em grupos.")
    if len(set(nomes)) != len(nomes):
        raise RubricaInvalida("Há um grupo repetido em grupos.")
    if len(nomes) != len(GRUPOS):
        raise RubricaInvalida(f"grupos exige os {len(GRUPOS)}: {', '.join(GRUPOS)}.")
    eixos: list[str] = []
    for posicao, grupo in enumerate(grupos):
        _conferir_grupo(f"grupos[{posicao}]", grupo)
        eixos.extend(e.nome for e in grupo.eixos)
    if len(set(eixos)) != len(eixos):
        raise RubricaInvalida("Há um eixo repetido na rubrica.")


def _conferir_grupo(caminho: str, grupo: GrupoDaRubrica) -> None:
    if (
        not isinstance(grupo.eixos, tuple)
        or not grupo.eixos
        or not all(isinstance(e, EixoDaRubrica) for e in grupo.eixos)
    ):
        raise RubricaInvalida(f"{caminho}.eixos deve ter ao menos um eixo.")
    for posicao, eixo in enumerate(grupo.eixos):
        _conferir_eixo(f"{caminho}.eixos[{posicao}]", eixo)
    # Porte: um campo num só eixo, para o cadastral não preencher o estimado nem o contrário.
    campos = [c for e in grupo.eixos for c in e.campos]
    if grupo.nome == GRUPO_PORTE and len(set(campos)) != len(campos):
        raise RubricaInvalida(f"{caminho}: os eixos de porte não dividem campos.")


def _conferir_eixo(caminho: str, eixo: EixoDaRubrica) -> None:
    if not isinstance(eixo.nome, str) or not _NOME.fullmatch(eixo.nome):
        raise RubricaInvalida(f"{caminho}.nome fora do formato.")
    _conferir_lista(
        f"{caminho}.campos",
        eixo.campos,
        lambda c: isinstance(c, str) and _NOME.fullmatch(c) is not None,
    )
    _conferir_lista(
        f"{caminho}.tipos_negocio",
        eixo.tipos_negocio,
        lambda t: isinstance(t, TipoDeNegocio),
    )


def _conferir_lista(caminho: str, itens: object, aceita: Any) -> None:
    if not isinstance(itens, tuple) or not itens:
        raise RubricaInvalida(f"{caminho} deve ter ao menos um item.")
    if not all(aceita(i) for i in itens):
        raise RubricaInvalida(f"{caminho} tem um item desconhecido ou fora do formato.")
    if len(set(itens)) != len(itens):
        raise RubricaInvalida(f"{caminho} tem um item repetido.")


def _objeto(caminho: str, valor: object, campos: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(valor, dict):
        raise RubricaInvalida(f"{caminho} deve ser um objeto.")
    ausentes = [c for c in campos if c not in valor]
    if ausentes:
        raise RubricaInvalida(f"Campos ausentes em {caminho}: {', '.join(ausentes)}.")
    if len(valor) != len(campos):
        raise RubricaInvalida(f"Há campo extra em {caminho}.")
    return valor


def _lista(caminho: str, valor: object) -> list[Any]:
    if not isinstance(valor, list):
        raise RubricaInvalida(f"{caminho} deve ser uma lista.")
    return valor


def _tipo(valor: object) -> object:
    """O membro do enum; o que não for um deles segue como veio, para a validação recusar."""
    return next((t for t in TipoDeNegocio if t.value == valor), valor)


def _eixo(caminho: str, dados: object) -> EixoDaRubrica:
    eixo = _objeto(caminho, dados, ("nome", "campos", "tipos_negocio"))
    tipos: Iterable[Any] = _lista(f"{caminho}.tipos_negocio", eixo["tipos_negocio"])
    return EixoDaRubrica(
        eixo["nome"],
        tuple(_lista(f"{caminho}.campos", eixo["campos"])),
        tuple(_tipo(t) for t in tipos),  # type: ignore[misc]  # conferido em Rubrica
    )


def _grupo(caminho: str, dados: object) -> GrupoDaRubrica:
    grupo = _objeto(caminho, dados, ("nome", "eixos"))
    if not isinstance(grupo["nome"], str):
        raise RubricaInvalida(f"{caminho}.nome deve ser um texto.")
    eixos = _lista(f"{caminho}.eixos", grupo["eixos"])
    return GrupoDaRubrica(
        grupo["nome"],
        tuple(_eixo(f"{caminho}.eixos[{i}]", e) for i, e in enumerate(eixos)),
    )


def _sem_chave_repetida(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    dados = dict(pares)
    if len(dados) != len(pares):
        raise RubricaInvalida("A rubrica tem uma chave repetida no mesmo objeto.")
    return dados


def carregar_rubrica(texto: str) -> Rubrica:
    """Lê e valida uma rubrica em JSON."""
    if not isinstance(texto, str):
        raise RubricaInvalida("A rubrica deve ser um texto JSON.")
    try:
        dados = json.loads(texto, object_pairs_hook=_sem_chave_repetida)
    except RubricaInvalida:
        raise
    except (ValueError, RecursionError):
        # `from None`: a mensagem do decodificador pode citar o conteúdo recebido.
        raise RubricaInvalida("A rubrica não é um JSON válido.") from None
    raiz = _objeto("rubrica", dados, ("versao", "grupos"))
    grupos = _lista("grupos", raiz["grupos"])
    return Rubrica(
        raiz["versao"],
        tuple(_grupo(f"grupos[{i}]", g) for i, g in enumerate(grupos)),
    )


def rubrica_padrao() -> Rubrica:
    """A rubrica distribuída com o pacote (`rubricas.json`)."""
    arquivo = resources.files("raio_x.rubricas").joinpath("rubricas.json")
    return carregar_rubrica(arquivo.read_text(encoding="utf-8"))
