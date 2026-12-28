"""Rotas do histórico de ganhos e perdidos (#543).

    GET    /api/icp/historico               o histórico guardado, os parâmetros e o que está ligado
    POST   /api/icp/historico?substitui=ID  recebe o CSV no corpo, com `Content-Type: text/csv`
    DELETE /api/icp/historico/{id}          apaga as linhas e as propostas
    GET    /api/icp/historico/teste?versao=N&oferta=TEXTO  como a versão separaria os dois grupos
    GET    /api/icp/historico/proposta?oferta=TEXTO  contagens e última proposta, sem IA (#544)
    POST   /api/icp/historico/proposta               pede uma proposta à IA (#544)

O Workspace é do servidor (`cli.ligar_historico`), nunca do pedido. O corpo é lido em partes até
5 MiB, com o `Content-Type` conferido antes: sem formulário, o app não recebe o nome do arquivo nem
cria arquivo temporário, e outra origem não envia `text/csv` sem preflight. O erro sai como
`{"detail": {"codigo", "mensagem", "linha"?}}`, sem repetir o que veio no pedido. Contrato:
`docs/engenharia/icp-historico.md`.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, StrictInt, StrictStr

from raio_x.erros import BancoOcupado, ErroSift
from raio_x.execucao.historico_icp_modelo import (
    RecusaDoHistorico,
    ServicoDoHistorico,
    SituacaoDoHistorico,
    TesteDoHistorico,
)
from raio_x.execucao.proposta_icp_modelo import PropostaPedida, SituacaoDaProposta

__all__ = [
    "LIMITE_DO_CSV",
    "PREFIXO",
    "eh_rota_do_historico",
    "registrar_historico_icp",
    "resposta_de_pedido_invalido",
]

PREFIXO = "/api/icp/historico"
LIMITE_DO_CSV = 5 * 1024 * 1024
_TIPO = "text/csv"
_FALHOU = "historico_falhou"

# Código do contrato → status e mensagem fixa. Os códigos do leitor saem com a `linha`.
_RECUSAS: dict[str, tuple[int, str]] = {
    "historico_indisponivel": (
        503,
        "O histórico não está ligado nesta instância: inicie com `raio-x web`.",
    ),
    "banco_ocupado": (503, "O banco está ocupado. Tente de novo."),
    "fonte_indisponivel": (503, "O catálogo público configurado não abriu."),
    _FALHOU: (500, "Não foi possível ler ou gravar o histórico."),
    "tipo_invalido": (415, "Envie o CSV no corpo, com Content-Type text/csv."),
    "csv_grande": (413, "O arquivo passa de 5 MiB."),
    "historico_ja_existe": (
        409,
        "Já há um histórico. Para trocar, informe em `substitui` o id dele.",
    ),
    "historico_inexistente": (404, "Esse histórico não existe."),
    "versao_inexistente": (404, "Essa versão do cliente ideal não existe."),
    "oferta_inexistente": (404, "O histórico não tem linhas dessa oferta."),
    "historico_grande": (422, "O arquivo tem mais linhas do que o aceito."),
    "csv_vazio": (422, "O arquivo está vazio."),
    "csv_invalido": (422, "O CSV tem um erro de formato."),
    "sem_registros": (422, "O arquivo não tem linhas depois do cabeçalho."),
    "cabecalho_invalido": (422, "O cabeçalho precisa de resultado e de CNPJ ou site."),
    "coluna_duplicada": (422, "O cabeçalho repete um campo."),
    "separador_ambiguo": (422, "Não dá para saber o separador das colunas."),
    "pedido_invalido": (422, "O pedido não tem a forma esperada."),
    "limite_invalido": (422, "O limite de tokens está fora do aceito."),
    "ia_indisponivel": (503, "A IA não está configurada nesta instância."),
    "proposta_em_andamento": (409, "Já há uma proposta sendo feita. Espere terminar."),
    "historico_mudou": (
        409,
        "O histórico mudou durante o pedido. A proposta não vale mais.",
    ),
}


class DetalheDoErroDoHistorico(BaseModel):
    codigo: str
    mensagem: str
    linha: int | None = None


class RespostaDeErroDoHistorico(BaseModel):
    detail: DetalheDoErroDoHistorico


class PedidoDeProposta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    oferta: StrictStr | None = None
    limite_de_tokens: StrictInt


def eh_rota_do_historico(caminho: str) -> bool:
    return caminho == PREFIXO or caminho.startswith(PREFIXO + "/")


def _resposta(exc: RecusaDoHistorico) -> JSONResponse:
    codigo = exc.codigo if exc.codigo in _RECUSAS else _FALHOU
    status, mensagem = _RECUSAS[codigo]
    detalhe: dict[str, Any] = {"codigo": codigo, "mensagem": mensagem}
    if exc.linha is not None and status == 422:
        detalhe["linha"] = exc.linha
    return JSONResponse({"detail": detalhe}, status_code=status)


def resposta_de_pedido_invalido() -> JSONResponse:
    """O 422 do FastAPI cita o valor recebido; aqui a mensagem é fixa."""
    return _resposta(RecusaDoHistorico("pedido_invalido"))


@contextmanager
def _recusas() -> Iterator[None]:
    """As falhas do banco e das linhas gravadas, no formato destas rotas."""
    try:
        yield
    except RecusaDoHistorico:
        raise
    except BancoOcupado as exc:
        raise RecusaDoHistorico("banco_ocupado") from exc
    except (ErroSift, OSError, KeyError, TypeError, ValueError) as exc:
        raise RecusaDoHistorico(_FALHOU) from exc


async def _corpo_do_csv(request: Request) -> bytes:
    """O corpo em partes: o tipo é conferido antes de ler, e a leitura para no limite."""
    tipo = request.headers.get("content-type", "").partition(";")[0]
    if tipo.strip().lower() != _TIPO:
        raise RecusaDoHistorico("tipo_invalido")
    partes: list[bytes] = []
    lidos = 0
    async for parte in request.stream():
        lidos += len(parte)
        if lidos > LIMITE_DO_CSV:
            raise RecusaDoHistorico("csv_grande")
        partes.append(parte)
    return b"".join(partes)


def _erro(descricao: str) -> dict[str, Any]:
    return {"model": RespostaDeErroDoHistorico, "description": descricao}


_FALHA = _erro("O banco não pôde ser lido ou gravado (`historico_falhou`).")
_INDISPONIVEL = _erro(
    "Sem banco nesta instância (`historico_indisponivel`), banco ocupado (`banco_ocupado`)"
    " ou catálogo configurado que não abre (`fonte_indisponivel`)."
)
_CORPO_CSV: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {_TIPO: {"schema": {"type": "string"}}},
    },
}


def registrar_historico_icp(app: FastAPI, base: ServicoDoHistorico | None) -> None:
    @app.exception_handler(RecusaDoHistorico)
    async def recusa_do_historico(
        _request: Request, exc: RecusaDoHistorico
    ) -> JSONResponse:
        return _resposta(exc)

    def ligado() -> ServicoDoHistorico:
        if base is None:
            raise RecusaDoHistorico("historico_indisponivel")
        return base

    @app.get(
        PREFIXO,
        response_model=SituacaoDoHistorico,
        responses={500: _FALHA, 503: _INDISPONIVEL},
    )
    def obter_historico() -> SituacaoDoHistorico:
        with _recusas():
            return ligado().ler()

    @app.post(
        PREFIXO,
        status_code=201,
        response_model=SituacaoDoHistorico,
        responses={
            409: _erro("Já há um histórico (`historico_ja_existe`)."),
            413: _erro("O corpo passa de 5 MiB (`csv_grande`)."),
            415: _erro("O corpo não é `text/csv` (`tipo_invalido`)."),
            422: _erro(
                "O arquivo foi recusado: `csv_vazio`, `csv_invalido`, `sem_registros`,"
                " `cabecalho_invalido`, `coluna_duplicada` ou `separador_ambiguo`,"
                " com a `linha` quando há, ou `historico_grande`."
            ),
            500: _FALHA,
            503: _INDISPONIVEL,
        },
        openapi_extra=_CORPO_CSV,
    )
    async def enviar_historico(
        request: Request, substitui: str | None = None
    ) -> SituacaoDoHistorico:
        servico = ligado()
        conteudo = await _corpo_do_csv(request)
        with _recusas():
            return await run_in_threadpool(servico.enviar, conteudo, substitui)

    _registrar_remocao_e_teste(app, ligado)
    _registrar_proposta(app, ligado)


def _registrar_remocao_e_teste(
    app: FastAPI, ligado: Callable[[], ServicoDoHistorico]
) -> None:
    @app.delete(
        PREFIXO + "/{historico_id}",
        status_code=204,
        response_class=Response,
        responses={
            404: _erro("O histórico não existe (`historico_inexistente`)."),
            422: _erro("`pedido_invalido`."),
            500: _FALHA,
            503: _erro("`historico_indisponivel` ou `banco_ocupado`."),
        },
    )
    def remover_historico(historico_id: str) -> Response:
        with _recusas():
            ligado().remover(historico_id)
        return Response(status_code=204)

    @app.get(
        PREFIXO + "/teste",
        response_model=TesteDoHistorico,
        responses={
            404: _erro(
                "`historico_inexistente`, `versao_inexistente` ou `oferta_inexistente`."
            ),
            422: _erro("`pedido_invalido`."),
            500: _FALHA,
            503: _INDISPONIVEL,
        },
    )
    def testar_versao(versao: int, oferta: str | None = None) -> TesteDoHistorico:
        with _recusas():
            return ligado().testar(versao, oferta)


def _registrar_proposta(app: FastAPI, ligado: Callable[[], ServicoDoHistorico]) -> None:
    inexistente = _erro("`historico_inexistente` ou `oferta_inexistente`.")

    @app.get(
        PREFIXO + "/proposta",
        response_model=SituacaoDaProposta,
        responses={
            404: inexistente,
            422: _erro("`pedido_invalido`."),
            500: _FALHA,
            503: _INDISPONIVEL,
        },
    )
    def obter_proposta(oferta: str | None = None) -> SituacaoDaProposta:
        with _recusas():
            return ligado().ler_proposta(oferta)

    @app.post(
        PREFIXO + "/proposta",
        response_model=PropostaPedida,
        responses={
            404: inexistente,
            409: _erro(
                "Já há uma proposta em andamento (`proposta_em_andamento`) ou o histórico"
                " foi trocado ou removido durante a chamada (`historico_mudou`)."
            ),
            422: _erro("`limite_invalido` ou `pedido_invalido`."),
            500: _FALHA,
            503: _erro(
                "`ia_indisponivel`, `historico_indisponivel`, `banco_ocupado` ou"
                " `fonte_indisponivel`."
            ),
        },
    )
    def pedir_proposta(pedido: PedidoDeProposta) -> PropostaPedida:
        with _recusas():
            return ligado().propor(pedido.oferta, pedido.limite_de_tokens)
