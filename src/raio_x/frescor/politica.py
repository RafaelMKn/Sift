"""Prazo por campo e por fonte e avaliação da validade de um dado.

Os prazos ficam em `frescor.json`, ao lado deste módulo. A política não lê relógio, banco nem
rede: a coleta e o agora vêm de quem chama. Só `PoliticaFrescor.ler` abre arquivo.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal

from raio_x.frescor.erros import ConfiguracaoDeFrescorInvalida, FrescorRecusado

CAMINHO_PADRAO = Path(__file__).with_name("frescor.json")

_NOME = re.compile(r"[a-z][a-z0-9_]*")
_OBRIGATORIOS = frozenset({"versao", "campos", "padrao"})
_ACEITOS = _OBRIGATORIOS | {"fontes"}

Regra = Literal["campo", "fonte", "padrao"]


class Situacao(StrEnum):
    VALIDO = "valido"
    VENCIDO = "vencido"


@dataclass(frozen=True, slots=True)
class PrazoAplicado:
    dias: int
    regra: Regra
    versao: str


@dataclass(frozen=True, slots=True)
class Avaliacao:
    situacao: Situacao
    vence_em: datetime
    """Último instante em que o dado ainda é válido, em UTC."""
    prazo: PrazoAplicado
    politica: str
    """Hash da política que avaliou."""


@dataclass(frozen=True)
class PoliticaFrescor:
    versao: str
    campos: Mapping[str, int]
    fontes: Mapping[str, int]
    padrao: int

    def __post_init__(self) -> None:
        versao = self.versao
        if not isinstance(versao, str) or not versao or versao != versao.strip():
            raise ConfiguracaoDeFrescorInvalida(
                "versao: texto não vazio, sem espaço nas pontas."
            )
        campos = _prazos("campos", self.campos)
        if not campos:
            raise ConfiguracaoDeFrescorInvalida("campos: não pode ser vazio.")
        fontes = _prazos("fontes", self.fontes)
        padrao = _dias("padrao", self.padrao)
        if padrao > min([*campos.values(), *fontes.values()]):
            raise ConfiguracaoDeFrescorInvalida(
                "padrao: não pode ser maior que o menor prazo de campos e fontes."
            )
        object.__setattr__(self, "campos", MappingProxyType(campos))
        object.__setattr__(self, "fontes", MappingProxyType(fontes))

    @classmethod
    def carregar(cls, dados: object) -> "PoliticaFrescor":
        if not isinstance(dados, Mapping):
            raise ConfiguracaoDeFrescorInvalida("frescor: precisa ser um objeto.")
        ausentes = sorted(_OBRIGATORIOS - dados.keys())
        if ausentes:
            raise ConfiguracaoDeFrescorInvalida(f"{ausentes[0]}: campo ausente.")
        if dados.keys() - _ACEITOS:
            raise ConfiguracaoDeFrescorInvalida("frescor: há um campo desconhecido.")
        return cls(
            dados["versao"], dados["campos"], dados.get("fontes", {}), dados["padrao"]
        )

    @classmethod
    def ler(cls, caminho: Path = CAMINHO_PADRAO) -> "PoliticaFrescor":
        """Lê a configuração de um arquivo JSON (o versionado, por padrão)."""
        try:
            texto = caminho.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            raise ConfiguracaoDeFrescorInvalida(
                "frescor: não foi possível ler o arquivo."
            ) from None
        try:
            dados = json.loads(texto, object_pairs_hook=_sem_repeticao)
        except (ValueError, RecursionError):
            raise ConfiguracaoDeFrescorInvalida(
                "frescor: o arquivo não é um JSON válido ou repete um campo."
            ) from None
        return cls.carregar(dados)

    @property
    def hash(self) -> str:
        """SHA-256 do conteúdo em JSON canônico (chaves ordenadas, sem espaços)."""
        canonico = json.dumps(
            {
                "versao": self.versao,
                "campos": dict(self.campos),
                "fontes": dict(self.fontes),
                "padrao": self.padrao,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonico.encode("ascii")).hexdigest()

    def prazo(self, campo: str, fonte: str) -> PrazoAplicado:
        """O menor entre o prazo do campo e o da fonte; campo sem regra usa o `padrao`."""
        for rotulo, nome in (("campo", campo), ("fonte", fonte)):
            if not _canonico(nome):
                raise FrescorRecusado(f"{rotulo}_fora_do_formato")
        do_campo = self.campos.get(campo)
        if do_campo is None:
            # Nenhum prazo de fonte é menor que o `padrao`.
            return PrazoAplicado(self.padrao, "padrao", self.versao)
        da_fonte = self.fontes.get(fonte)
        if da_fonte is not None and da_fonte < do_campo:
            return PrazoAplicado(da_fonte, "fonte", self.versao)
        return PrazoAplicado(do_campo, "campo", self.versao)

    def avaliar(
        self, campo: str, fonte: str, *, coletado_em: datetime, agora: datetime
    ) -> Avaliacao:
        """`valido` até o vencimento, inclusive; `vencido` depois dele."""
        prazo = self.prazo(campo, fonte)
        coleta, atual = _em_utc(coletado_em), _em_utc(agora)
        if coleta > atual:
            raise FrescorRecusado("coleta_no_futuro")
        try:
            vence_em = coleta + timedelta(days=prazo.dias)
        except OverflowError:
            raise FrescorRecusado("instante_fora_do_intervalo") from None
        situacao = Situacao.VALIDO if atual <= vence_em else Situacao.VENCIDO
        return Avaliacao(situacao, vence_em, prazo, self.hash)


def _canonico(nome: object) -> bool:
    return isinstance(nome, str) and _NOME.fullmatch(nome) is not None


def _dias(rotulo: str, valor: object) -> int:
    # `type` e não `isinstance`: bool é subclasse de int. O teto é o do `timedelta`.
    if type(valor) is not int or not 0 < valor <= timedelta.max.days:
        raise ConfiguracaoDeFrescorInvalida(
            f"{rotulo}: número inteiro de dias, positivo e representável."
        )
    return valor


def _prazos(secao: str, valor: object) -> dict[str, int]:
    if not isinstance(valor, Mapping):
        raise ConfiguracaoDeFrescorInvalida(f"{secao}: precisa ser um objeto.")
    prazos: dict[str, int] = {}
    for nome, dias in valor.items():
        if not _canonico(nome):
            raise ConfiguracaoDeFrescorInvalida(
                f"{secao}: há um nome fora do formato [a-z][a-z0-9_]*."
            )
        prazos[nome] = _dias(f"{secao}.{nome}", dias)
    return prazos


def _em_utc(instante: object) -> datetime:
    # A conta é feita em UTC: entre dois datetimes do mesmo fuso o Python ignora o horário de verão.
    if not isinstance(instante, datetime):
        raise FrescorRecusado("instante_invalido")
    if instante.utcoffset() is None:
        raise FrescorRecusado("instante_sem_fuso")
    try:
        return instante.astimezone(UTC)
    except OverflowError:
        raise FrescorRecusado("instante_fora_do_intervalo") from None


def _sem_repeticao(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    objeto = dict(pares)
    if len(objeto) != len(pares):
        raise ValueError("campo repetido")
    return objeto
