"""De que unidade um site e um trecho falam (#356, parte A da #321).

Duas funções puras, sem banco, rede, relógio nem log. Só o CNPJ completo decide: a raiz e o
endereço não atribuem nada. Contrato e limites: `docs/engenharia/evidencias.md`.
"""

import re
from collections.abc import Iterator
from collections.abc import Set as AbstractSet
from enum import StrEnum
from typing import NamedTuple

from raio_x.empresas import IdentidadeInvalida, normalizar_cnpj
from raio_x.evidencias.erros import EvidenciaInvalida

_TAMANHO = 14
_RAIZ = 8
_DIGITOS = re.compile(r"[0-9]+")
# Onde a máscara `00.000.000/0000-00` separa os dígitos. Separador em outro lugar (dois
# telefones seguidos, por exemplo) não forma um CNPJ.
_CORTES = frozenset((2, 5, 8, 12))
_COLADO_ANTES = re.compile(r"[0-9][.\-/]")
_COLADO_DEPOIS = re.compile(r"[.\-/][0-9]")


class SituacaoDoSite(StrEnum):
    """O que os CNPJs mostrados no site dizem sobre a unidade procurada."""

    CONFIRMADA = "confirmada"
    SEM_CNPJ = "sem_cnpj"
    VARIAS_UNIDADES = "varias_unidades"
    DIVERGENTE = "divergente"


class _Citacao(NamedTuple):
    cnpj: str
    inequivoca: bool


def _exigir_cnpj(o_que: str, valor: str) -> str:
    try:
        return normalizar_cnpj(valor)
    except IdentidadeInvalida:
        raise EvidenciaInvalida(
            f"{o_que} é inválido: informe 14 dígitos com dígitos verificadores corretos."
        ) from None


def _cnpj_ou_nada(texto: str) -> str | None:
    try:
        return normalizar_cnpj(texto)
    except IdentidadeInvalida:
        return None


def situacao_do_site(
    cnpjs_no_site: list[str] | tuple[str, ...] | AbstractSet[str],
    cnpj_do_alvo: str | None,
) -> SituacaoDoSite:
    """Compara os CNPJs que o site mostra com o da unidade; `None` é alvo sem CNPJ.

    `varias_unidades` vale quando o site mostra o alvo e outros, ou só outras unidades da mesma
    raiz. Sem CNPJ do alvo, um site que mostra CNPJ é `divergente`: nada o liga ao alvo.
    """
    if not isinstance(cnpjs_no_site, list | tuple | AbstractSet):
        raise EvidenciaInvalida(
            "Os CNPJs do site precisam vir numa lista, tupla ou conjunto."
        )
    no_site = {_exigir_cnpj("Um CNPJ do site", c) for c in cnpjs_no_site}
    alvo = (
        None if cnpj_do_alvo is None else _exigir_cnpj("O CNPJ do alvo", cnpj_do_alvo)
    )
    if not no_site:
        return SituacaoDoSite.SEM_CNPJ
    if no_site == {alvo}:
        return SituacaoDoSite.CONFIRMADA
    if alvo is None:
        return SituacaoDoSite.DIVERGENTE
    if alvo in no_site or {c[:_RAIZ] for c in no_site} == {alvo[:_RAIZ]}:
        return SituacaoDoSite.VARIAS_UNIDADES
    return SituacaoDoSite.DIVERGENTE


def cita_so_a_unidade(trecho: str, cnpj: str) -> bool:
    """O trecho traz o CNPJ completo da unidade e nenhum outro CNPJ válido.

    As duas metades têm rigor diferente, porque o erro caro é entregar o contato a quem não é.
    Para confirmar, o número tem de estar escrito como `normalizar_cnpj` aceita e não pode
    continuar em outro número. Para recusar, basta outro CNPJ válido, com qualquer pontuação.
    """
    unidade = _exigir_cnpj("O CNPJ da unidade", cnpj)
    if not isinstance(trecho, str) or not trecho.strip():
        raise EvidenciaInvalida("O trecho é obrigatório e precisa ser texto.")
    citacoes = list(_citacoes(trecho))
    return all(c.cnpj == unidade for c in citacoes) and any(
        c.inequivoca for c in citacoes
    )


def _citacoes(trecho: str) -> Iterator[_Citacao]:
    # Um CNPJ em dígitos de outro alfabeto não confirma nada, mas mostra outra empresa. A troca
    # é de um caractere por um, então as posições valem nos dois textos.
    em_ascii = "".join(str(int(c)) if c.isdecimal() else c for c in trecho)
    grupos = list(_DIGITOS.finditer(em_ascii))
    for i, primeiro in enumerate(grupos):
        inicio = primeiro.start()
        achado = _quatorze_digitos(em_ascii, grupos[i : i + len(_CORTES) + 1])
        if achado is None:
            continue
        digitos, fim = achado
        cnpj = _cnpj_ou_nada(digitos)
        if cnpj is not None:
            colado = _COLADO_ANTES.fullmatch(
                em_ascii[max(0, inicio - 2) : inicio]
            ) or _COLADO_DEPOIS.match(em_ascii, fim)
            escrito = _cnpj_ou_nada(trecho[inicio:fim])
            yield _Citacao(cnpj, inequivoca=escrito is not None and not colado)


def _quatorze_digitos(
    trecho: str, grupos: list[re.Match[str]]
) -> tuple[str, int] | None:
    """Os 14 dígitos que começam no primeiro grupo e onde terminam no trecho."""
    digitos, fim = "", grupos[0].start()
    for grupo in grupos:
        entre = trecho[fim : grupo.start()]
        if digitos and (len(digitos) not in _CORTES or any(c.isalnum() for c in entre)):
            return None
        digitos += grupo.group()
        fim = grupo.end()
        if len(digitos) >= _TAMANHO:
            break
    return (digitos, fim) if len(digitos) == _TAMANHO else None
