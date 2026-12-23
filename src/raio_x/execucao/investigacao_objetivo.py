"""O objetivo da investigação e o extrator que diz quando ele foi atingido (#350).

A investigação procura um campo só, o `cnpj`, que é o que o leitor de site declara. O extrator
padrão da orquestração não serve: para ele, um nó `cnpj` qualquer no grafo já preenche o campo.
"""

from collections.abc import Iterable
from typing import Final

from raio_x.empresas import normalizar_cnpj
from raio_x.erros import ExecucaoInvalida
from raio_x.orquestracao import Objetivo
from raio_x.pistas import Node, Relacao
from raio_x.pistas.roteador import Roteamento

__all__ = ["CAMPO_CNPJ", "OBJETIVO", "CnpjConfirmadoNoSite"]

CAMPO_CNPJ: Final = "cnpj"
# Sem gates: os oito são decididos depois, sobre o que a investigação gravou.
OBJETIVO: Final = Objetivo(gates=frozenset(), comerciais=frozenset({CAMPO_CNPJ}))
_NENHUM: Final[frozenset[str]] = frozenset()


class CnpjConfirmadoNoSite:
    """`{"cnpj"}` quando um dos domínios informados declara o CNPJ do candidato.

    Se o candidato não tem CNPJ, só quando esses domínios, juntos, declaram exatamente um CNPJ
    válido (o roteador já descarta o de dígito verificador errado). CNPJ diferente do esperado não
    atinge a meta e não reprova ninguém: o campo continua faltando, e quem lê a execução vê a meta
    não atingida.
    """

    __slots__ = ("_dominios", "_esperado")

    def __init__(self, dominios: Iterable[str], cnpj: str | None) -> None:
        if isinstance(dominios, str):
            raise ExecucaoInvalida("dominios deve ser uma sequência de domínios.")
        self._dominios = frozenset(Node("dominio", d) for d in dominios)
        if not self._dominios:
            raise ExecucaoInvalida("Informe ao menos um domínio.")
        # CNPJ inválido é recusado aqui: tratá-lo como ausente aceitaria qualquer CNPJ do site.
        self._esperado = None if cnpj is None else Node("cnpj", normalizar_cnpj(cnpj))

    def campos(self, roteamento: Roteamento) -> frozenset[str]:
        declarados = {
            a.para
            for a in roteamento.arestas
            if a.relacao is Relacao.DECLARA
            and a.de in self._dominios
            and a.para.tipo == "cnpj"
        }
        if self._esperado is None:
            confirmado = len(declarados) == 1
        else:
            confirmado = self._esperado in declarados
        return OBJETIVO.comerciais if confirmado else _NENHUM
