"""Bloqueio de contato (contrato da M4, item 6). O valor não sai em `repr`, erro ou resposta."""

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum

from raio_x.empresas import Alvo
from raio_x.listas.base import exigir, exigir_alvo, exigir_data, exigir_texto, recusar
from raio_x.listas.erros import CodigoDeRecusa
from raio_x.listas.normalizacao import (
    chaves_de_telefone,
    normalizar_dominio,
    normalizar_email,
    telefone_sem_mascara,
)


class TipoDeBloqueio(StrEnum):
    COMPANY = "company"
    ESTABLISHMENT = "establishment"
    DOMINIO = "dominio"
    TELEFONE = "telefone"
    EMAIL = "email"


class MotivoDoBloqueio(StrEnum):
    PEDIDO_DO_CONTATO = "pedido_do_contato"
    RECLAMACAO = "reclamacao"
    EXIGENCIA_LEGAL = "exigencia_legal"
    CONTATO_ERRADO = "contato_errado"
    DECISAO_DO_OPERADOR = "decisao_do_operador"


def _valor_guardado(tipo: TipoDeBloqueio, valor: str) -> str:
    if tipo is TipoDeBloqueio.DOMINIO:
        return normalizar_dominio(valor)
    if tipo is TipoDeBloqueio.EMAIL:
        return normalizar_email(valor)
    if tipo is TipoDeBloqueio.TELEFONE:
        texto = telefone_sem_mascara(valor)
        # Sem DDD o bloqueio não acharia o mesmo número com DDD.
        exigir(
            texto.startswith("+") or len(texto) >= 10,
            CodigoDeRecusa.TELEFONE_INVALIDO,
        )
        return texto
    exigir_texto(valor)
    return valor


@dataclass(frozen=True, slots=True)
class Bloqueio:
    """Chave `(workspace_id, bloqueio_id)`. Desfazer grava a data; o registro fica.

    `valor` é o id da Company ou da Establishment, ou o contato já normalizado.
    """

    workspace_id: str
    bloqueio_id: str
    tipo: TipoDeBloqueio
    valor: str = field(repr=False)
    motivo: MotivoDoBloqueio
    criado_em: datetime
    desfeito_em: datetime | None = None

    def __post_init__(self) -> None:
        exigir_texto(self.workspace_id, self.bloqueio_id)
        exigir(
            isinstance(self.tipo, TipoDeBloqueio)
            and isinstance(self.motivo, MotivoDoBloqueio)
        )
        object.__setattr__(self, "valor", _valor_guardado(self.tipo, self.valor))
        exigir_data(self.criado_em)
        if self.desfeito_em is not None:
            exigir_data(self.desfeito_em, self.criado_em)

    @property
    def ativo(self) -> bool:
        return self.desfeito_em is None


@dataclass(frozen=True, slots=True)
class ContatosDoAlvo:
    """Contatos a conferir. Ficam fora do `repr`."""

    dominios: tuple[str, ...] = field(default=(), repr=False)
    telefones: tuple[str, ...] = field(default=(), repr=False)
    emails: tuple[str, ...] = field(default=(), repr=False)

    def __post_init__(self) -> None:
        exigir(
            all(
                isinstance(lista, tuple)
                for lista in (self.dominios, self.telefones, self.emails)
            )
        )


def _chaves(bloqueio: Bloqueio) -> frozenset[str]:
    if bloqueio.tipo is TipoDeBloqueio.TELEFONE:
        return chaves_de_telefone(bloqueio.valor)
    return frozenset({bloqueio.valor})


def _do_alvo(
    alvo: Alvo, company_id: str | None, contatos: ContatosDoAlvo
) -> dict[TipoDeBloqueio, frozenset[str]]:
    """As chaves do alvo por tipo. O domínio de um e-mail também é conferido."""
    exigir_alvo(alvo)
    exigir(isinstance(contatos, ContatosDoAlvo))
    unidade = frozenset[str]()
    if alvo.tipo == "company":
        exigir(company_id in (None, alvo.id))
        company_id = alvo.id
    else:
        unidade = frozenset({alvo.id})
    # Sem a Company da unidade, o bloqueio da empresa passaria despercebido.
    if not isinstance(company_id, str) or not company_id.strip():
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    emails = frozenset(map(normalizar_email, contatos.emails))
    dominios = [*contatos.dominios, *(e.split("@")[1] for e in emails)]
    return {
        TipoDeBloqueio.COMPANY: frozenset({company_id}),
        TipoDeBloqueio.ESTABLISHMENT: unidade,
        TipoDeBloqueio.DOMINIO: frozenset(map(normalizar_dominio, dominios)),
        TipoDeBloqueio.TELEFONE: frozenset[str]().union(
            *map(chaves_de_telefone, contatos.telefones)
        ),
        TipoDeBloqueio.EMAIL: emails,
    }


def conferir_bloqueios(
    bloqueios: Iterable[Bloqueio], workspace_id: str
) -> tuple[Bloqueio, ...]:
    """Todos do Workspace; um de outro recusa a conferência, em vez de ser ignorado."""
    todos = tuple(bloqueios)
    exigir(all(isinstance(b, Bloqueio) for b in todos))
    exigir(
        all(b.workspace_id == workspace_id for b in todos),
        CodigoDeRecusa.WORKSPACE_DIVERGENTE,
    )
    return todos


def tipos_bloqueados(
    bloqueios: Iterable[Bloqueio],
    workspace_id: str,
    alvo: Alvo,
    *,
    company_id: str | None = None,
    contatos: ContatosDoAlvo | None = None,
) -> tuple[TipoDeBloqueio, ...]:
    """Tipos de bloqueio ativo que pegam o alvo ou um contato dele. Vazio: nenhum.

    Para uma Establishment, `company_id` é obrigatório. Contato que não dá para normalizar
    recusa a conferência: não vale como contato livre.
    """
    exigir_texto(workspace_id)
    chaves = _do_alvo(alvo, company_id, contatos or ContatosDoAlvo())
    achados = {
        b.tipo
        for b in conferir_bloqueios(bloqueios, workspace_id)
        if b.ativo and not _chaves(b).isdisjoint(chaves[b.tipo])
    }
    return tuple(t for t in TipoDeBloqueio if t in achados)


def registrar_bloqueio(
    bloqueios: tuple[Bloqueio, ...], novo: Bloqueio
) -> tuple[Bloqueio, ...]:
    """Repetir o mesmo bloqueio ativo, ou o mesmo registro, não acrescenta nada."""
    exigir(isinstance(novo, Bloqueio))
    existentes = conferir_bloqueios(bloqueios, novo.workspace_id)
    mesmo_id = [b for b in existentes if b.bloqueio_id == novo.bloqueio_id]
    if mesmo_id:
        exigir(mesmo_id[0] == novo, CodigoDeRecusa.ID_REPETIDO)
        return existentes
    repetido = any(
        b.ativo and novo.ativo and b.tipo is novo.tipo and b.valor == novo.valor
        for b in existentes
    )
    return existentes if repetido else (*existentes, novo)


def desfazer_bloqueio(bloqueio: Bloqueio, *, em: datetime) -> Bloqueio:
    """Grava a data. Desfazer de novo mantém a primeira."""
    exigir(isinstance(bloqueio, Bloqueio))
    exigir_data(em, bloqueio.criado_em)
    return bloqueio if not bloqueio.ativo else replace(bloqueio, desfeito_em=em)
