"""Tipos da confirmação de site (#372) que a rota usa: sem banco, para a web não depender dele."""

from dataclasses import dataclass, field
from typing import Protocol

from raio_x.erros import ErroSift

__all__ = ["Confirmacao", "ConfirmacaoRecusada", "PortaDeConfirmacao"]


class ConfirmacaoRecusada(ErroSift, ValueError):
    """A mensagem é só o código: nenhum valor recebido aparece nela."""

    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


@dataclass(frozen=True, slots=True)
class Confirmacao:
    confirmacao_id: str
    establishment_id: str
    dominio: str = field(repr=False)
    evidence_id: str
    confirmado_por: str = field(repr=False)
    motivo: str = field(repr=False)
    criado_em: str
    desfeito_por: str | None = field(default=None, repr=False)
    motivo_da_anulacao: str | None = field(default=None, repr=False)
    desfeita_em: str | None = None


class PortaDeConfirmacao(Protocol):
    def confirmar(
        self, establishment_id: str, evidence_id: str, *, nome: str, motivo: str
    ) -> Confirmacao: ...

    def desfazer(
        self, confirmacao_id: str, *, nome: str, motivo: str
    ) -> Confirmacao: ...
