"""QueryPlan: o plano congelado de uma descoberta de candidatos (#35, parte 1).

O plano é imutável e se normaliza ao ser criado: texto sem espaços repetidos, listas sem
repetição e em ordem. Planos equivalentes têm a mesma serialização canônica e o mesmo
hash (SHA-256). Para "editar", crie um plano novo com `dataclasses.replace`: a validação
roda de novo. Toda recusa levanta `PlanoInvalido` com o nome do campo e sem o valor.

Os filtros de lista valem como OU dentro do filtro e como E entre filtros. `icp` e `oferta`
são referências opacas (o ICP versionado é da #46): entram no hash e não são interpretadas.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields
from math import prod
from typing import Any

from raio_x.catalogo import TIPOS_NEGOCIO
from raio_x.discovery.erros import PlanoInvalido

VERSAO_PLANO = 1
ESCOPOS = ("novas", "conhecidas", "ambas")
MAX_TEXTO = 200
MAX_REFERENCIA = 200
MAX_VALORES = 20
MAX_EXCLUSOES = 1_000
MAX_COMBINACOES = 64
MAX_META = 10_000
MAX_ORCAMENTO = 1_000_000

# `\d` sem `re.ASCII` aceita qualquer dígito decimal Unicode; o catálogo só tem ASCII.
_CNAE = re.compile(r"\d{7}", re.ASCII)
_UF = re.compile(r"[A-Z]{2}")
_MUNICIPIO = re.compile(r"[0-9A-Za-z]{1,16}")
_EXCLUSAO = re.compile(r"cnpj:\d{14}|osm:(?:node|way|relation):[1-9]\d{0,18}", re.ASCII)


def _recusar(campo: str, motivo: str) -> PlanoInvalido:
    return PlanoInvalido(f"Plano recusado: `{campo}` {motivo}.")


def _texto(campo: str, valor: object, maximo: int) -> str:
    if not isinstance(valor, str):
        raise _recusar(campo, "deve ser um texto")
    texto = " ".join(unicodedata.normalize("NFC", valor).split())
    if len(texto) > maximo:
        raise _recusar(campo, f"passa de {maximo} caracteres")
    if any(unicodedata.category(c).startswith("C") for c in texto):
        raise _recusar(campo, "tem caractere de controle")
    return texto


def _texto_livre(valor: object) -> str:
    return _texto("texto", valor, MAX_TEXTO)


def _referencia(campo: str) -> Callable[[object], str | None]:
    def normalizar(valor: object) -> str | None:
        if valor is None:
            return None
        texto = _texto(campo, valor, MAX_REFERENCIA)
        if not texto:
            raise _recusar(campo, "não pode ser vazio (use ausente)")
        return texto

    return normalizar


def _conjunto(
    campo: str, aceita: Callable[[str], bool], maximo: int = MAX_VALORES
) -> Callable[[object], tuple[str, ...]]:
    def normalizar(valor: object) -> tuple[str, ...]:
        if not isinstance(valor, tuple | list):
            raise _recusar(campo, "deve ser uma lista")
        if not all(isinstance(v, str) for v in valor):
            raise _recusar(campo, "deve ter só textos")
        itens = sorted(set(valor))
        if len(itens) > maximo:
            raise _recusar(campo, f"passa de {maximo} valores")
        if not all(aceita(v) for v in itens):
            raise _recusar(campo, "tem valor fora do formato")
        return tuple(itens)

    return normalizar


def _inteiro(campo: str, maximo: int) -> Callable[[object], int]:
    def normalizar(valor: object) -> int:
        if isinstance(valor, bool) or not isinstance(valor, int):
            raise _recusar(campo, "deve ser um inteiro")
        if not 1 <= valor <= maximo:
            raise _recusar(campo, f"deve estar entre 1 e {maximo}")
        return valor

    return normalizar


def _escopo(valor: object) -> str:
    if not isinstance(valor, str) or valor not in ESCOPOS:
        raise _recusar("escopo", f"deve ser um de: {', '.join(ESCOPOS)}")
    return valor


_NORMALIZADORES: dict[str, Callable[[object], Any]] = {
    "texto": _texto_livre,
    "ufs": _conjunto("ufs", lambda v: _UF.fullmatch(v) is not None),
    "municipios": _conjunto(
        "municipios", lambda v: _MUNICIPIO.fullmatch(v) is not None
    ),
    "cnaes": _conjunto("cnaes", lambda v: _CNAE.fullmatch(v) is not None),
    "tipos_negocio": _conjunto("tipos_negocio", lambda v: v in TIPOS_NEGOCIO),
    "icp": _referencia("icp"),
    "oferta": _referencia("oferta"),
    "meta": _inteiro("meta", MAX_META),
    "orcamento": _inteiro("orcamento", MAX_ORCAMENTO),
    "escopo": _escopo,
    "exclusoes": _conjunto(
        "exclusoes", lambda v: _EXCLUSAO.fullmatch(v) is not None, MAX_EXCLUSOES
    ),
}
_FILTROS = ("ufs", "municipios", "cnaes", "tipos_negocio")


@dataclass(frozen=True, slots=True, kw_only=True)
class QueryPlan:
    """O plano de uma descoberta. `meta` e `orcamento` são obrigatórios.

    - `texto`: busca livre; o adaptador do catálogo não a aplica (veja `capabilities`).
    - `ufs`, `municipios` (código do município da RFB), `cnaes` (7 dígitos ASCII) e
      `tipos_negocio` (um dos cinco do Beta): filtros em lista.
    - `meta`: quantos candidatos promovíveis o plano quer; `orcamento`: o máximo de
      registros que as fontes entregam ao adaptador como conteúdo de página, inclusive
      os descartados (maior ou igual à meta). A sondagem de presença do adaptador do
      catálogo local, de no máximo um registro por combinação e sem entregá-lo, fica
      fora; um adaptador de fonte remota conta qualquer sondagem.
    - `escopo`: `novas`, `conhecidas` ou `ambas`.
    - `exclusoes`: identidades de candidato (`cnpj:<14 dígitos>` ou
      `osm:<tipo>:<id>`), só com dígitos ASCII.
    """

    meta: int
    orcamento: int
    texto: str = ""
    ufs: tuple[str, ...] = ()
    municipios: tuple[str, ...] = ()
    cnaes: tuple[str, ...] = ()
    tipos_negocio: tuple[str, ...] = ()
    icp: str | None = None
    oferta: str | None = None
    escopo: str = "ambas"
    exclusoes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for campo, normalizar in _NORMALIZADORES.items():
            object.__setattr__(self, campo, normalizar(getattr(self, campo)))
        if self.orcamento < self.meta:
            raise _recusar("orcamento", "não pode ser menor que `meta`")
        if not (self.texto or any(getattr(self, f) for f in _FILTROS)):
            raise _recusar("texto", "ou algum filtro é obrigatório (plano vazio)")
        if self.combinacoes > MAX_COMBINACOES:
            raise _recusar("filtros", f"somam mais de {MAX_COMBINACOES} combinações")

    @property
    def combinacoes(self) -> int:
        """Quantas consultas por página o produto dos filtros pede ao catálogo."""
        return prod(max(1, len(getattr(self, f))) for f in _FILTROS)

    def como_dict(self) -> dict[str, Any]:
        dados: dict[str, Any] = {"versao_plano": VERSAO_PLANO}
        for campo in _NORMALIZADORES:
            valor = getattr(self, campo)
            dados[campo] = list(valor) if isinstance(valor, tuple) else valor
        return dados

    def canonico(self) -> str:
        """JSON canônico: chaves em ordem, sem espaços, ASCII. Base do hash."""
        return json.dumps(
            self.como_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.canonico().encode("ascii")).hexdigest()

    @classmethod
    def de_dict(cls, dados: object) -> QueryPlan:
        if not isinstance(dados, Mapping):
            raise _recusar("plano", "deve ser um objeto")
        if dados.get("versao_plano") != VERSAO_PLANO or isinstance(
            dados.get("versao_plano"), bool
        ):
            raise _recusar("versao_plano", f"deve ser {VERSAO_PLANO}")
        conhecidos = {f.name for f in fields(cls)} | {"versao_plano"}
        if not set(dados) <= conhecidos:
            raise _recusar("plano", "tem campos desconhecidos")
        faltam = [c for c in ("meta", "orcamento") if c not in dados]
        if faltam:
            raise _recusar(faltam[0], "é obrigatório")
        return cls(**{k: v for k, v in dados.items() if k != "versao_plano"})

    @classmethod
    def de_json(cls, texto: object) -> QueryPlan:
        if not isinstance(texto, str):
            raise _recusar("plano", "deve ser um texto JSON")
        try:
            dados = json.loads(
                texto,
                object_pairs_hook=_sem_chave_repetida,
                parse_constant=_recusar_constante,
            )
        except (ValueError, RecursionError) as erro:
            raise _recusar("plano", "não é um JSON válido") from erro
        return cls.de_dict(dados)


def _sem_chave_repetida(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    chaves = [chave for chave, _ in pares]
    if len(chaves) != len(set(chaves)):
        raise ValueError("chave repetida")
    return dict(pares)


def _recusar_constante(_nome: str) -> Any:
    raise ValueError("constante não permitida")
