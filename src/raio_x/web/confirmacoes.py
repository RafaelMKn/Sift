"""Confirmar e desfazer a confirmação de um site sem CNPJ (#372), no formato das rotas de
bloqueio. Nome e motivo não vão a log nem voltam numa recusa."""

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from typing import Annotated

from fastapi import FastAPI, Path
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from raio_x.execucao.confirmacao_de_site_modelo import (
    Confirmacao,
    ConfirmacaoRecusada,
    PortaDeConfirmacao,
)
from raio_x.web.listas import ErroDasListas, _erros, _recusas

__all__ = [
    "CONFIRMACOES",
    "Confirmacoes",
    "eh_rota_de_confirmacoes",
    "registrar_confirmacoes",
]

CONFIRMACOES = "/api/confirmacoes-de-site"
_ID = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,199}$"
_RECUSAS = {
    "pedido_invalido": (422, "O pedido não tem a forma esperada."),
    "lead_inexistente": (404, "A unidade não existe."),
    "trecho_inexistente": (404, "O trecho não está na leitura atual do site."),
    "confirmacao_inexistente": (404, "A confirmação não existe."),
    "confirmacao_nao_permitida": (409, "Este site não permite confirmação."),
    "confirmacao_ja_existe": (409, "Já há uma confirmação vigente."),
}


@dataclass(frozen=True)
class Confirmacoes:
    """Uma conexão por uso, no Workspace do servidor."""

    abrir: Callable[[], AbstractContextManager[PortaDeConfirmacao]]


class PedidoDeConfirmacao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alvo_id: StrictStr = Field(pattern=_ID)
    evidence_id: StrictStr = Field(pattern=_ID)
    nome: StrictStr
    motivo: StrictStr


class PedidoDeAnulacao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nome: StrictStr
    motivo: StrictStr


class ConfirmacaoDeSite(BaseModel):
    id: str
    alvo_id: str
    dominio: str
    evidence_id: str
    confirmado_por: str
    motivo: str
    em: str
    desfeita_em: str | None
    desfeita_por: str | None


def _saida(c: Confirmacao) -> ConfirmacaoDeSite:
    return ConfirmacaoDeSite(
        id=c.confirmacao_id,
        alvo_id=c.establishment_id,
        dominio=c.dominio,
        evidence_id=c.evidence_id,
        confirmado_por=c.confirmado_por,
        motivo=c.motivo,
        em=c.criado_em,
        desfeita_em=c.desfeita_em,
        desfeita_por=c.desfeito_por,
    )


def eh_rota_de_confirmacoes(caminho: str) -> bool:
    return caminho == CONFIRMACOES or caminho.startswith(CONFIRMACOES + "/")


@contextmanager
def _recusada() -> Iterator[None]:
    try:
        yield
    except ConfirmacaoRecusada as exc:
        status, mensagem = _RECUSAS[exc.codigo]
        raise ErroDasListas(status, exc.codigo, mensagem) from exc


@contextmanager
def _falha_propria() -> Iterator[None]:
    """Erro de banco (`listas_falharam`) com uma mensagem que fala da confirmação."""
    try:
        yield
    except ErroDasListas as exc:
        if exc.codigo != "listas_falharam":
            raise
        raise ErroDasListas(
            exc.status,
            exc.codigo,
            "Não foi possível ler ou gravar a confirmação do site.",
        ) from exc


_SEM_BANCO = (
    "Sem banco ligado nesta instância (`confirmacoes_indisponiveis`) ou banco ocupado"
    " (`banco_ocupado`)."
)


def registrar_confirmacoes(app: FastAPI, base: Confirmacoes | None) -> None:
    """`ErroDasListas` é respondido pelo tratador que `registrar_listas` registra."""

    def ligada() -> Confirmacoes:
        if base is None:
            raise ErroDasListas(
                503,
                "confirmacoes_indisponiveis",
                "As confirmações não estão ligadas nesta instância: inicie com"
                " `raio-x web`.",
            )
        return base

    @app.post(
        CONFIRMACOES,
        response_model=ConfirmacaoDeSite,
        responses=_erros(
            e503=_SEM_BANCO,
            e404="A unidade ou o trecho não existe (`lead_inexistente`,"
            " `trecho_inexistente`).",
            e409="`confirmacao_nao_permitida` ou `confirmacao_ja_existe`.",
            e422="O pedido não tem a forma esperada (`pedido_invalido`).",
        ),
    )
    def confirmar_site(pedido: PedidoDeConfirmacao) -> ConfirmacaoDeSite:
        confirmacoes = ligada()
        with _falha_propria(), _recusas(), _recusada(), confirmacoes.abrir() as servico:
            return _saida(
                servico.confirmar(
                    pedido.alvo_id,
                    pedido.evidence_id,
                    nome=pedido.nome,
                    motivo=pedido.motivo,
                )
            )

    @app.post(
        CONFIRMACOES + "/{confirmacao_id}/desfazer",
        response_model=ConfirmacaoDeSite,
        responses=_erros(
            e503=_SEM_BANCO,
            e404="A confirmação não existe (`confirmacao_inexistente`).",
            e422="O pedido não tem a forma esperada (`pedido_invalido`).",
        ),
    )
    def desfazer_confirmacao(
        confirmacao_id: Annotated[str, Path(pattern=_ID)], pedido: PedidoDeAnulacao
    ) -> ConfirmacaoDeSite:
        confirmacoes = ligada()
        with _falha_propria(), _recusas(), _recusada(), confirmacoes.abrir() as servico:
            return _saida(
                servico.desfazer(confirmacao_id, nome=pedido.nome, motivo=pedido.motivo)
            )
