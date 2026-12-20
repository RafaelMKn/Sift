"""Manifesto de adaptador (#150): o que aceita, o que emite, quanto custa e sob qual política.

O roteador escolhe o adaptador só por este manifesto. Manifesto inválido é recusado na
carga, com o nome do campo na mensagem e sem repetir o valor recebido.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from raio_x.pistas.erros import ManifestoInvalido, PistaInvalida
from raio_x.pistas.tipos import TIPOS_DE_NO, rotulo

# Títulos de seção de `docs/coleta/politicas-fontes.md`. Um teste compara esta lista com o
# documento, para que nome novo ou renomeado apareça nos dois lugares.
FONTES_DE_POLITICA = (
    "Dados abertos RFB/CNPJ",
    "OpenStreetMap (Geofabrik + Pyosmium)",
    "Sites das empresas (HTTPX + lxml, Extruct)",
    "Busca web",
    "Agregadores de links",
    "Google Maps",
    "Instagram",
    "LinkedIn",
    "Reclame Aqui",
    "BrasilAPI: CNPJ",
    "BrasilAPI: CEP e geocodificação",
)

CAMPOS_DO_MANIFESTO = (
    "nome",
    "accepts",
    "emits",
    "capabilities",
    "custo",
    "limite",
    "politica",
)


def _rotulo(campo: str, valor: object) -> str:
    try:
        return rotulo(campo, valor)
    except PistaInvalida as erro:
        raise ManifestoInvalido(str(erro)) from None


def _sequencia(campo: str, valor: object) -> tuple[Any, ...]:
    if isinstance(valor, str) or not isinstance(valor, Sequence) or not valor:
        raise ManifestoInvalido(f"{campo} deve ser uma lista não vazia.")
    try:
        repetido = len(set(valor)) != len(valor)
    except TypeError:
        raise ManifestoInvalido(f"{campo} deve conter só textos.") from None
    if repetido:
        raise ManifestoInvalido(f"{campo} não pode repetir itens.")
    return tuple(valor)


def _tipos_de_no(campo: str, valor: object) -> tuple[str, ...]:
    tipos = _sequencia(campo, valor)
    if not all(isinstance(t, str) and t in TIPOS_DE_NO for t in tipos):
        raise ManifestoInvalido(
            f"{campo} tem tipo de nó desconhecido; use só: {', '.join(TIPOS_DE_NO)}."
        )
    return tuple(tipos)


def _inteiro(campo: str, valor: object, minimo: int) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < minimo:
        raise ManifestoInvalido(
            f"{campo} deve ser um inteiro maior ou igual a {minimo}."
        )
    return valor


@dataclass(frozen=True, slots=True)
class Manifesto:
    """Declaração de um adaptador. `limite` é o máximo de ações por investigação."""

    nome: str
    accepts: tuple[str, ...]
    emits: tuple[str, ...]
    capabilities: tuple[str, ...]
    custo: int
    limite: int
    politica: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "nome", _rotulo("nome", self.nome))
        object.__setattr__(self, "accepts", _tipos_de_no("accepts", self.accepts))
        object.__setattr__(self, "emits", _tipos_de_no("emits", self.emits))
        capacidades = _sequencia("capabilities", self.capabilities)
        object.__setattr__(
            self, "capabilities", tuple(_rotulo("capabilities", c) for c in capacidades)
        )
        _inteiro("custo", self.custo, 0)
        _inteiro("limite", self.limite, 1)
        if self.politica not in FONTES_DE_POLITICA:
            raise ManifestoInvalido(
                "politica deve ser o nome de uma fonte de docs/coleta/politicas-fontes.md."
            )

    @classmethod
    def carregar(cls, dados: Mapping[str, Any]) -> "Manifesto":
        """Carrega um manifesto de um dicionário (por exemplo, lido de JSON)."""
        if not isinstance(dados, Mapping):
            raise ManifestoInvalido(
                "O manifesto deve ser um objeto com campos nomeados."
            )
        ausentes = [c for c in CAMPOS_DO_MANIFESTO if c not in dados]
        if ausentes:
            raise ManifestoInvalido(
                f"Campos ausentes no manifesto: {', '.join(ausentes)}."
            )
        extras = sorted(str(c) for c in dados if c not in CAMPOS_DO_MANIFESTO)
        if extras:
            raise ManifestoInvalido(
                f"Campos desconhecidos no manifesto: {', '.join(extras)}."
            )
        return cls(**{campo: dados[campo] for campo in CAMPOS_DO_MANIFESTO})
