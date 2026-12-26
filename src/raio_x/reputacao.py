"""Reputação por Unidade (#54). O Beta não admite fonte de avaliações."""

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from raio_x.empresas import IdentidadeInvalida, normalizar_cnpj
from raio_x.erros import ErroSift

_CREDITOS = {"sintetica_a": "Fonte sintética A", "sintetica_b": "Fonte sintética B"}
_ESCALAS = {"1-5": (1, 5), "0-10": (0, 10)}
_TEMAS = {"prazo", "atendimento", "entrega"}
_CAMPOS = {
    "cnpj",
    "fonte",
    "data_fonte",
    "inicio",
    "fim",
    "escala",
    "nota",
    "contagem",
    "temas",
}


class ReputacaoInvalida(ErroSift):
    """Código fixo de recusa, sem campos ou valores da entrada."""


@dataclass(frozen=True, slots=True)
class _Indisponivel:
    cnpj: str
    status: Literal["indisponível"] = field(default="indisponível", init=False)
    nota: None = field(default=None, init=False)
    contagem: None = field(default=None, init=False)


@dataclass(frozen=True, slots=True)
class _AmostraSintetica:
    cnpj: str
    fonte: str
    atribuicao: str
    data_fonte: date
    inicio: date
    fim: date
    escala: str
    nota: float
    contagem: int
    temas: tuple[str, ...]
    retencao: Literal["sem_persistencia"] = field(
        default="sem_persistencia", init=False
    )
    natureza: Literal["relato_de_terceiros"] = field(
        default="relato_de_terceiros", init=False
    )
    oportunidade: Literal["hipótese"] = field(default="hipótese", init=False)


def _unidade(valor: object) -> str:
    if type(valor) is str:
        try:
            return normalizar_cnpj(valor)
        except IdentidadeInvalida:
            pass
    raise ReputacaoInvalida("cnpj_invalido")


def reputacao_beta(cnpj: str) -> _Indisponivel:
    """A simulação não alimenta esta consulta."""
    return _Indisponivel(_unidade(cnpj))


def _temas(valor: object) -> tuple[str, ...]:
    if (
        type(valor) is not tuple
        or len(valor) > len(_TEMAS)
        or any(type(t) is not str or t not in _TEMAS for t in valor)
        or len(set(valor)) != len(valor)
    ):
        raise ReputacaoInvalida("temas_invalidos")
    return valor


def _amostra(item: dict[str, object]) -> _AmostraSintetica:
    if (
        len(item) != len(_CAMPOS)
        or any(type(k) is not str for k in item)
        or item.keys() != _CAMPOS
    ):
        raise ReputacaoInvalida("campos_invalidos")
    cnpj = _unidade(item["cnpj"])
    fonte = item["fonte"]
    if type(fonte) is not str or fonte not in _CREDITOS:
        raise ReputacaoInvalida("fonte_invalida")
    inicio, fim, data = item["inicio"], item["fim"], item["data_fonte"]
    if not (
        type(inicio) is date
        and type(fim) is date
        and type(data) is date
        and inicio <= fim <= data
    ):
        raise ReputacaoInvalida("periodo_invalido")
    escala = item["escala"]
    if type(escala) is not str or escala not in _ESCALAS:
        raise ReputacaoInvalida("escala_invalida")
    minimo, maximo = _ESCALAS[escala]
    nota = item["nota"]
    if not ((type(nota) is float or type(nota) is int) and minimo <= nota <= maximo):
        raise ReputacaoInvalida("nota_invalida")
    contagem = item["contagem"]
    if type(contagem) is not int or not 2 <= contagem <= 1_000_000:
        raise ReputacaoInvalida("contagem_invalida")
    return _AmostraSintetica(
        cnpj=cnpj,
        fonte=fonte,
        atribuicao=_CREDITOS[fonte],
        data_fonte=data,
        inicio=inicio,
        fim=fim,
        escala=escala,
        nota=nota,
        contagem=contagem,
        temas=_temas(item["temas"]),
    )


def amostras_sinteticas(entradas: object) -> tuple[_AmostraSintetica, ...]:
    """Valida agregados já calculados, um a um, sem somar nem tirar médias."""
    if (
        type(entradas) is not list
        or not 1 <= len(entradas) <= 100
        or any(type(item) is not dict for item in entradas)
    ):
        raise ReputacaoInvalida("lote_invalido")
    return tuple(_amostra(item) for item in entradas)
