"""Teste de uma versão do cliente ideal contra ganhos e perdidos (#542).

Função pura: não grava, não consulta banco e não chama IA. A leitura do critério é injetada
(`atendido`), porque `raio_x.execucao` fica fora do alcance deste pacote.
"""

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from typing import Literal

from raio_x.empresas import Alvo

from .criterios import aviso_de_amostra
from .leitura import ErroHistorico, Historico, Registro, Resultado

type Observados = Mapping[Alvo, Mapping[str, Collection[str]]]
type Atendido = Callable[[str, Collection[str]], bool | None]


@dataclass(frozen=True, slots=True)
class Grupo:
    """`passam + barrados + sem_dado == total`. Sem `posicoes`, os dois últimos são `None`."""

    total: int
    passam: int
    barrados: int
    sem_dado: int
    com_posicao: int | None
    no_topo: int | None


@dataclass(frozen=True, slots=True)
class Validacao:
    workspace_id: str = field(repr=False)
    oferta: str | None = field(repr=False)
    ganhos: Grupo
    perdidos: Grupo
    aviso: Literal["insuficiente"] | None


def _colecao_de_textos(valores: object) -> bool:
    # `str` também é coleção: passaria a ser lida letra por letra.
    return (
        isinstance(valores, Collection)
        and not isinstance(valores, str | bytes | Mapping)
        and all(isinstance(v, str) for v in valores)
    )


def _campos_validos(campos: object) -> bool:
    return isinstance(campos, Mapping) and all(
        isinstance(campo, str) and _colecao_de_textos(valores)
        for campo, valores in campos.items()
    )


def validar_observados(observados: object) -> None:
    """Recusa o que não for valores de texto por `Alvo` e campo."""
    if not isinstance(observados, Mapping) or not all(
        isinstance(alvo, Alvo) and _campos_validos(campos)
        for alvo, campos in observados.items()
    ):
        raise ErroHistorico("observados_invalidos")


def validar_recorte(
    historico: object, oferta: object, workspace_id: str, minimo_amostra: object
) -> None:
    """Confere o histórico resolvido e o recorte pedido dele."""
    if not isinstance(historico, Historico):
        raise ErroHistorico("historico_nao_resolvido")
    if workspace_id != historico.workspace_id:
        raise ErroHistorico("workspace_divergente")
    if type(minimo_amostra) is not int or minimo_amostra < 1:
        raise ErroHistorico("minimo_invalido")
    if oferta is not None and not isinstance(oferta, str):
        raise ErroHistorico("oferta_invalida")


def _validar_criterios(criterios: object) -> None:
    if not _colecao_de_textos(criterios) or not all(
        c.strip()
        for c in criterios  # type: ignore[attr-defined]
    ):
        raise ErroHistorico("criterios_invalidos")


def _validar_posicoes(posicoes: object) -> None:
    if posicoes is None:
        return
    if not isinstance(posicoes, Mapping) or not all(
        isinstance(alvo, Alvo) and type(posicao) is int and posicao >= 1
        for alvo, posicao in posicoes.items()
    ):
        raise ErroHistorico("posicoes_invalidas")


@dataclass(frozen=True, slots=True)
class _Versao:
    observados: Observados
    atendido: Atendido
    obrigatorios: tuple[str, ...]
    impeditivos: tuple[str, ...]

    def _resposta(self, alvo: Alvo, criterio: str) -> bool | None:
        campo = criterio.partition(":")[0]
        valor = self.atendido(criterio, self.observados.get(alvo, {}).get(campo, ()))
        if valor is not None and type(valor) is not bool:
            raise ErroHistorico("atributo_invalido")
        return valor

    def situacao(self, alvo: Alvo) -> Literal["passam", "barrados", "sem_dado"]:
        obrigatorios = [self._resposta(alvo, c) for c in self.obrigatorios]
        impeditivos = [self._resposta(alvo, c) for c in self.impeditivos]
        if False in obrigatorios or True in impeditivos:
            return "barrados"
        if None in obrigatorios or None in impeditivos:
            return "sem_dado"
        return "passam"


def _grupo(
    registros: list[Registro],
    versao: _Versao,
    posicoes: Mapping[Alvo, int] | None,
    topo: int,
) -> Grupo:
    situacoes = [versao.situacao(r.alvo) for r in registros]
    com_posicao = no_topo = None
    if posicoes is not None:
        achadas = [posicoes[r.alvo] for r in registros if r.alvo in posicoes]
        com_posicao = len(achadas)
        no_topo = sum(posicao <= topo for posicao in achadas)
    return Grupo(
        len(registros),
        situacoes.count("passam"),
        situacoes.count("barrados"),
        situacoes.count("sem_dado"),
        com_posicao,
        no_topo,
    )


def validar_versao(
    historico: Historico,
    observados: Observados,
    *,
    atendido: Atendido,
    obrigatorios: Collection[str],
    impeditivos: Collection[str],
    workspace_id: str,
    minimo_amostra: int,
    topo: int,
    posicoes: Mapping[Alvo, int] | None = None,
    oferta: str | None = None,
) -> Validacao:
    """Separa os registros da oferta em passa, barrado e sem dado; `None` são os sem oferta.

    `posicoes` liga o alvo à posição no ranking, a partir de 1. Entrada fora do contrato
    levanta `ErroHistorico`.
    """
    validar_recorte(historico, oferta, workspace_id, minimo_amostra)
    validar_observados(observados)
    _validar_criterios(obrigatorios)
    _validar_criterios(impeditivos)
    _validar_posicoes(posicoes)
    if type(topo) is not int or topo < 1:
        raise ErroHistorico("topo_invalido")
    versao = _Versao(observados, atendido, tuple(obrigatorios), tuple(impeditivos))
    registros = [r for r in historico.registros if r.oferta == oferta]
    ganhos, perdidos = (
        _grupo(
            [r for r in registros if r.resultado == resultado], versao, posicoes, topo
        )
        for resultado in (Resultado.GANHO, Resultado.PERDIDO)
    )
    return Validacao(
        historico.workspace_id,
        oferta,
        ganhos,
        perdidos,
        aviso_de_amostra(len(registros), minimo_amostra),
    )
