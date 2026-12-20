"""Candidato: o registro de uma fonte, normalizado para a descoberta.

A identidade do candidato é o CNPJ completo, quando existe (`cnpj:<14 dígitos>`, com os
dígitos verificadores conferidos por `empresas.normalizar_cnpj`), ou a
chave natural da fonte (`<fonte>:<chave>`). Nome e domínio nunca entram na identidade:
dois candidatos com o mesmo nome ou o mesmo domínio continuam dois candidatos.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, fields, replace
from typing import Any

from raio_x.discovery.erros import CandidatoInvalido, CnpjInvalido
from raio_x.empresas import IdentidadeInvalida, normalizar_cnpj, normalizar_recurso

_CNPJ = re.compile(r"[0-9]{14}")
_TEXTOS = (
    "nome",
    "uf",
    "municipio_codigo",
    "municipio_nome",
    "cnae_principal",
    "tipo_negocio",
)


@dataclass(frozen=True, slots=True)
class Origem:
    """Onde o candidato apareceu: o id da fonte no manifesto e a chave natural nela."""

    fonte: str
    chave: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Candidato:
    """Um candidato. `dominio` é o site da empresa, quando a fonte o traz (canônico)."""

    fonte: str
    chave: str
    nome: str | None = None
    cnpj: str | None = None
    dominio: str | None = None
    uf: str | None = None
    municipio_codigo: str | None = None
    municipio_nome: str | None = None
    cnae_principal: str | None = None
    tipo_negocio: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    origens: tuple[Origem, ...] = ()

    def __post_init__(self) -> None:
        for campo in ("fonte", "chave", *_TEXTOS):
            self._texto(campo, obrigatorio=campo in ("fonte", "chave"))
        if self.cnpj is not None:
            self._conferir_cnpj(self.cnpj)
        for campo in ("latitude", "longitude"):
            valor = getattr(self, campo)
            if valor is not None and (
                isinstance(valor, bool) or not isinstance(valor, int | float)
            ):
                raise CandidatoInvalido(f"Candidato recusado: `{campo}` não é número.")
        if self.dominio is not None:
            object.__setattr__(self, "dominio", self._dominio(self.dominio))
        if not self.origens:
            object.__setattr__(self, "origens", (Origem(self.fonte, self.chave),))

    @staticmethod
    def _conferir_cnpj(valor: object) -> None:
        """Só entra CNPJ de 14 dígitos com os verificadores corretos (`normalizar_cnpj`)."""
        if not isinstance(valor, str) or not _CNPJ.fullmatch(valor):
            raise CnpjInvalido("Candidato recusado: `cnpj` deve ter 14 dígitos.")
        try:
            normalizar_cnpj(valor)
        except IdentidadeInvalida as erro:
            raise CnpjInvalido(
                "Candidato recusado: `cnpj` com dígitos verificadores inválidos."
            ) from erro

    def _texto(self, campo: str, *, obrigatorio: bool) -> None:
        valor = getattr(self, campo)
        if valor is None and not obrigatorio:
            return
        if not isinstance(valor, str) or not valor.strip():
            raise CandidatoInvalido(
                f"Candidato recusado: `{campo}` deve ser um texto não vazio."
            )

    @staticmethod
    def _dominio(valor: str) -> str:
        try:
            return normalizar_recurso("dominio", valor)
        except IdentidadeInvalida as erro:
            raise CandidatoInvalido("Candidato recusado: `dominio` inválido.") from erro

    @property
    def identidade(self) -> str:
        return f"cnpj:{self.cnpj}" if self.cnpj else f"{self.fonte}:{self.chave}"

    def mesclar(self, outro: Candidato) -> Candidato:
        """Junta o mesmo candidato visto em outra fonte: campo vazio aqui vem de lá."""
        if outro.identidade != self.identidade:
            raise CandidatoInvalido("Candidato recusado: identidades diferentes.")
        novos: dict[str, Any] = {
            f.name: getattr(self, f.name)
            if getattr(self, f.name) is not None
            else getattr(outro, f.name)
            for f in fields(self)
            if f.name != "origens"
        }
        origens = tuple(
            sorted(set(self.origens) | set(outro.origens), key=_chave_origem)
        )
        return replace(self, **novos, origens=origens)


def _chave_origem(origem: Origem) -> tuple[str, str]:
    return (origem.fonte, origem.chave)
