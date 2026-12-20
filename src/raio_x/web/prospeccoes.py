"""Rotas da ProspectingRun (#154): criar o plano, ver a prévia paginada e selecionar.

    POST /api/prospeccoes                       corpo: o QueryPlan (JSON); 201 com a prospecção e a prévia pronta
    GET  /api/prospeccoes/{id}                  a prospecção (plano congelado, contagens, estado)
    GET  /api/prospeccoes/{id}/previa           ?tamanho=&apos= — uma página da prévia; idempotente
    POST /api/prospeccoes/{id}/selecao          corpo: {modo, identidades?, confirmacao_orcamento}
    POST /api/prospeccoes/{id}/duplicar         nova prospecção do mesmo plano; 201

O Workspace é do servidor (quem monta `fabrica`), nunca do pedido. A `web` só conhece a porta
(`PortaProspeccao`); o serviço de verdade entra por `fabrica`, uma função que abre uma porta por
pedido (a conexão do SQLite é de uma thread só e o FastAPI roda cada rota numa thread do pool).
Erro de prospecção sai como `{"detail": {"codigo", "mensagem"}}`, sem repetir valores do pedido.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from raio_x.execucao.prospeccao_modelo import (
    TAMANHO_DA_PAGINA,
    CorpoInvalido,
    ErroProspeccao,
    PortaProspeccao,
    ProspeccaoIndisponivel,
)

__all__ = [
    "FabricaDeProspeccao",
    "PREFIXO",
    "eh_rota_de_prospeccao",
    "registrar_prospeccoes",
]

PREFIXO = "/api/prospeccoes"
FabricaDeProspeccao = Callable[[], AbstractContextManager[PortaProspeccao]]

_STATUS: dict[str, int] = {
    "plano_invalido": 422,
    "cursor_invalido": 422,
    "selecao_invalida": 422,
    "orcamento_nao_confirmado": 422,
    "corpo_invalido": 422,
    "prospeccao_inexistente": 404,
    "selecao_ja_feita": 409,
    "fonte_indisponivel": 503,
    "prospeccao_indisponivel": 503,
}


class PedidoDeSelecao(BaseModel):
    """O corpo da seleção. O serviço confere os valores; aqui só a forma e os campos permitidos."""

    model_config = ConfigDict(extra="forbid")

    modo: str | None = None
    identidades: list[Any] | None = None
    confirmacao_orcamento: dict[str, Any] | None = None


def eh_rota_de_prospeccao(caminho: str) -> bool:
    return caminho == PREFIXO or caminho.startswith(PREFIXO + "/")


def resposta_de_erro(exc: ErroProspeccao) -> JSONResponse:
    status = _STATUS.get(exc.codigo, 500)
    return JSONResponse(
        {"detail": {"codigo": exc.codigo, "mensagem": str(exc)}}, status_code=status
    )


def resposta_de_corpo_invalido() -> JSONResponse:
    """O 422 do FastAPI cita o valor recebido; aqui a mensagem é fixa."""
    return resposta_de_erro(
        CorpoInvalido("O pedido não tem a forma esperada (corpo ou parâmetros).")
    )


def registrar_prospeccoes(app: FastAPI, fabrica: FabricaDeProspeccao | None) -> None:
    @app.exception_handler(ErroProspeccao)
    async def erro_de_prospeccao(
        _request: Request, exc: ErroProspeccao
    ) -> JSONResponse:
        return resposta_de_erro(exc)

    def usar() -> AbstractContextManager[PortaProspeccao]:
        if fabrica is None:
            raise ProspeccaoIndisponivel(
                "A prospecção não está configurada nesta instância."
            )
        return fabrica()

    @app.post(PREFIXO, status_code=201, response_model=None)
    def criar(plano: dict[str, Any]) -> dict[str, Any]:
        with usar() as porta:
            return porta.criar(plano).como_dict()

    @app.get(PREFIXO + "/{prospecting_run_id}", response_model=None)
    def obter(prospecting_run_id: str) -> dict[str, Any]:
        with usar() as porta:
            return porta.obter(prospecting_run_id).como_dict()

    @app.get(PREFIXO + "/{prospecting_run_id}/previa", response_model=None)
    def previa(
        prospecting_run_id: str,
        tamanho: int = TAMANHO_DA_PAGINA,
        apos: str | None = None,
    ) -> dict[str, Any]:
        with usar() as porta:
            return porta.previa(
                prospecting_run_id, tamanho=tamanho, apos=apos
            ).como_dict()

    @app.post(PREFIXO + "/{prospecting_run_id}/selecao", response_model=None)
    def selecionar(
        prospecting_run_id: str, pedido: PedidoDeSelecao, resposta: Response
    ) -> dict[str, Any]:
        with usar() as porta:
            resultado = porta.selecionar(
                prospecting_run_id,
                modo=pedido.modo,  # type: ignore[arg-type]  # o serviço recusa `None`
                identidades=pedido.identidades,
                confirmacao=pedido.confirmacao_orcamento,
            )
        resposta.status_code = 201 if resultado.criada else 200
        return resultado.como_dict()

    @app.post(
        PREFIXO + "/{prospecting_run_id}/duplicar", status_code=201, response_model=None
    )
    def duplicar(prospecting_run_id: str) -> dict[str, Any]:
        with usar() as porta:
            return porta.duplicar(prospecting_run_id).como_dict()
