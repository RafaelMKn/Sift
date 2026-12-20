"""Rotas da ProspectingRun (#154): criar o plano, ver a prévia paginada e selecionar.

    POST /api/prospeccoes                       corpo: {plano, confirmacao_orcamento}; 201 com a prospecção e a prévia pronta
    GET  /api/prospeccoes/{id}                  a prospecção (plano congelado, contagens, estado)
    GET  /api/prospeccoes/{id}/previa           ?tamanho=&apos= — uma página da prévia; idempotente
    POST /api/prospeccoes/{id}/selecao          corpo: {modo, identidades?}; 201 (nova) ou 200 (a mesma, repetida)
    POST /api/prospeccoes/{id}/duplicar         corpo: {confirmacao_orcamento}; nova prospecção do mesmo plano; 201

O orçamento é confirmado antes da primeira leitura (ADR 0009, seção 1): criar e duplicar levam a `meta`
e o `orcamento` do plano em `confirmacao_orcamento`; sem eles a resposta é 422 `orcamento_nao_confirmado`
e o catálogo nem é aberto. A seleção não repete a confirmação.

O Workspace é do servidor (quem monta `fabrica`), nunca do pedido. A `web` só conhece a porta
(`PortaProspeccao`); o serviço de verdade entra por `fabrica`, uma função que abre uma porta por
pedido (a conexão do SQLite é de uma thread só e o FastAPI roda cada rota numa thread do pool).
Erro de prospecção sai como `{"detail": {"codigo", "mensagem"}}`, sem repetir valores do pedido, e o
OpenAPI declara esse corpo (e não a lista de validação do FastAPI) em todos os códigos de erro.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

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


class _Pedido(BaseModel):
    """Corpo de pedido: o serviço confere os valores; aqui só a forma e os campos permitidos."""

    model_config = ConfigDict(extra="forbid")


class PedidoDeCriacao(_Pedido):
    plano: dict[str, Any] | None = Field(
        default=None, description="O QueryPlan (JSON), com `meta` e `orcamento`."
    )
    confirmacao_orcamento: dict[str, Any] | None = Field(
        default=None,
        description="`{meta, orcamento}` iguais aos do plano: sem isso a fonte não é lida.",
    )


class PedidoDeDuplicacao(_Pedido):
    confirmacao_orcamento: dict[str, Any] | None = Field(
        default=None, description="`{meta, orcamento}` iguais aos do plano congelado."
    )


class PedidoDeSelecao(_Pedido):
    modo: str | None = None
    identidades: list[Any] | None = None


class DetalheDoErro(BaseModel):
    codigo: str
    mensagem: str


class ErroDeProspeccao(BaseModel):
    """O corpo de todo erro das rotas de prospecção (não é a lista de validação do FastAPI)."""

    detail: DetalheDoErro


class ProspeccaoResposta(BaseModel):
    prospecting_run_id: str
    estado: str
    plano_sha256: str
    plano: dict[str, Any]
    duplicada_de: str | None
    versoes: list[dict[str, str]]
    contagens: dict[str, Any]
    recusas: list[dict[str, Any]]
    avisos: list[str]
    orcamento_esgotado: bool
    total: int
    total_ambiguos: int
    modo_selecao: str | None
    total_selecionados: int | None
    criada_em: str
    selecionada_em: str | None


class ItemDaPreviaResposta(BaseModel):
    identidade: str
    candidato: dict[str, Any]
    resolucao: dict[str, Any]
    selecionado: bool
    investigation_run_id: str | None


class PaginaDaPreviaResposta(BaseModel):
    prospecting_run_id: str
    plano_sha256: str
    estado: str
    itens: list[ItemDaPreviaResposta]
    proximo: str | None
    total: int
    ambiguos: list[ItemDaPreviaResposta]
    total_ambiguos: int
    contagens: dict[str, Any]
    recusas: list[dict[str, Any]]
    avisos: list[str]
    orcamento_esgotado: bool
    versoes: list[dict[str, str]]


class ExecucaoCriada(BaseModel):
    identidade: str
    investigation_run_id: str


class SelecaoResposta(BaseModel):
    prospecting_run_id: str
    plano_sha256: str
    modo: str
    identidades: list[str]
    execucoes: list[ExecucaoCriada]
    criada: bool


def _erro(descricao: str) -> dict[str, Any]:
    return {"model": ErroDeProspeccao, "description": descricao}


_INEXISTENTE = _erro(
    "Não há prospecção com esse id neste Workspace (`prospeccao_inexistente`)."
)
_CONFIRMACAO = "Pedido recusado, sem efeito: `plano_invalido`, `orcamento_nao_confirmado`, `corpo_invalido`."
_INDISPONIVEL = _erro(
    "Sem catálogo configurado (`prospeccao_indisponivel`) ou fonte que não abre (`fonte_indisponivel`)."
)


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


def _sem_422_em_obter(app: FastAPI) -> None:
    """O 422 que o FastAPI acrescenta a toda rota com parâmetro não cabe em `obter`.

    O id é texto livre e a rota só responde 200, 404 e 503; o OpenAPI não declara o que a rota nunca
    devolve (L-095).
    """
    gerar = app.openapi

    def openapi() -> dict[str, Any]:
        primeira = app.openapi_schema is None
        spec = gerar()
        if primeira:
            spec["paths"][PREFIXO + "/{prospecting_run_id}"]["get"]["responses"].pop(
                "422", None
            )
        return spec

    app.openapi = openapi  # type: ignore[method-assign]


def registrar_prospeccoes(app: FastAPI, fabrica: FabricaDeProspeccao | None) -> None:
    @app.exception_handler(ErroProspeccao)
    async def erro_de_prospeccao(
        _request: Request, exc: ErroProspeccao
    ) -> JSONResponse:
        return resposta_de_erro(exc)

    def usar() -> AbstractContextManager[PortaProspeccao]:
        if fabrica is None:
            raise ProspeccaoIndisponivel(
                "A prospecção não está configurada nesta instância: informe o catálogo com "
                "`raio-x web --catalogo RAIZ` ou com a variável SIFT_CATALOGO_RAIZ."
            )
        return fabrica()

    @app.post(
        PREFIXO,
        status_code=201,
        response_model=None,
        responses={
            201: {
                "model": ProspeccaoResposta,
                "description": "Prospecção criada, com o plano congelado e a prévia pronta.",
            },
            422: _erro(_CONFIRMACAO),
            503: _INDISPONIVEL,
        },
    )
    def criar(pedido: PedidoDeCriacao) -> dict[str, Any]:
        with usar() as porta:
            return porta.criar(pedido.plano, pedido.confirmacao_orcamento).como_dict()

    @app.get(
        PREFIXO + "/{prospecting_run_id}",
        response_model=None,
        responses={
            200: {"model": ProspeccaoResposta, "description": "A prospecção."},
            404: _INEXISTENTE,
            503: _INDISPONIVEL,
        },
    )
    def obter(prospecting_run_id: str) -> dict[str, Any]:
        with usar() as porta:
            return porta.obter(prospecting_run_id).como_dict()

    @app.get(
        PREFIXO + "/{prospecting_run_id}/previa",
        response_model=None,
        responses={
            200: {
                "model": PaginaDaPreviaResposta,
                "description": "Uma página da prévia; a mesma página devolve o mesmo conteúdo.",
            },
            404: _INEXISTENTE,
            422: _erro(
                "`cursor_invalido` (tamanho ou cursor ruins) ou `corpo_invalido`."
            ),
            503: _INDISPONIVEL,
        },
    )
    def previa(
        prospecting_run_id: str,
        tamanho: int = TAMANHO_DA_PAGINA,
        apos: str | None = None,
    ) -> dict[str, Any]:
        with usar() as porta:
            return porta.previa(
                prospecting_run_id, tamanho=tamanho, apos=apos
            ).como_dict()

    @app.post(
        PREFIXO + "/{prospecting_run_id}/selecao",
        status_code=201,
        response_model=None,
        responses={
            200: {
                "model": SelecaoResposta,
                "description": "A mesma seleção repetida: devolve a que existe (`criada` falso).",
            },
            201: {
                "model": SelecaoResposta,
                "description": "Seleção gravada, com uma execução na fila por escolhido.",
            },
            404: _INEXISTENTE,
            409: _erro(
                "Outra seleção já foi feita nesta prospecção (`selecao_ja_feita`)."
            ),
            422: _erro("`selecao_invalida` ou `corpo_invalido`."),
            503: _INDISPONIVEL,
        },
    )
    def selecionar(
        prospecting_run_id: str, pedido: PedidoDeSelecao, resposta: Response
    ) -> dict[str, Any]:
        with usar() as porta:
            resultado = porta.selecionar(
                prospecting_run_id,
                modo=pedido.modo,  # type: ignore[arg-type]  # o serviço recusa `None`
                identidades=pedido.identidades,
            )
        resposta.status_code = 201 if resultado.criada else 200
        return resultado.como_dict()

    @app.post(
        PREFIXO + "/{prospecting_run_id}/duplicar",
        status_code=201,
        response_model=None,
        responses={
            201: {
                "model": ProspeccaoResposta,
                "description": "Nova prospecção com o plano congelado da outra e descoberta nova.",
            },
            404: _INEXISTENTE,
            422: _erro(_CONFIRMACAO),
            503: _INDISPONIVEL,
        },
    )
    def duplicar(
        prospecting_run_id: str, pedido: PedidoDeDuplicacao | None = None
    ) -> dict[str, Any]:
        confirmacao = pedido.confirmacao_orcamento if pedido else None
        with usar() as porta:
            return porta.duplicar(prospecting_run_id, confirmacao).como_dict()

    _sem_422_em_obter(app)
