"""Tradução dos erros conhecidos para o contrato HTTP legado."""

from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from raio_x.arquivos import VersaoEsquemaNaoSuportada
from raio_x.erros import BancoOcupado, ErroPersistencia, ErroSift
from raio_x.exportar import FiltroInvalido
from raio_x.lotes import (
    ErroPlanilha,
    HistoricoCorrompido,
    LoteNaoAtivavel,
    LoteNaoEncontrado,
)
from raio_x.portfolio import (
    ErroImportacao,
    NomeDuplicado,
    OfertaInvalida,
    OfertaNaoEncontrada,
    PortfolioCorrompido,
    PortfolioVersaoNaoSuportada,
)
from raio_x.provedores_ia import (
    ConfigIACorrompida,
    ConfigIAInvalida,
    ConfigIAVersaoNaoSuportada,
    ProvedorNaoPermitido,
)
from raio_x.execucao.investigacao_modelo import SiteInvalido, OrcamentoInvalido
from raio_x.web.empresas import eh_rota_de_empresas, resposta_de_parametro_invalido
from raio_x.web.estrategia import eh_rota_de_estrategia, resposta_de_pedido_invalido
from raio_x.web.historico_icp import eh_rota_do_historico
from raio_x.web.historico_icp import resposta_de_pedido_invalido as historico_invalido
from raio_x.web.confirmacoes import eh_rota_de_confirmacoes
from raio_x.web.listas import eh_rota_de_listas
from raio_x.web.listas import resposta_de_pedido_invalido as pedido_de_lista_invalido
from raio_x.web.prospeccoes import eh_rota_de_prospeccao, resposta_de_corpo_invalido
from raio_x.web.tarefas_erros import AcaoRecusada, LoteEmAndamento, TarefaNaoEncontrada

# Nos 500 conhecidos, não publique caminhos internos ou a causa da corrupção.
_RESPOSTAS: dict[type[ErroSift], tuple[int, str | None]] = {
    ProvedorNaoPermitido: (403, None),
    ConfigIAInvalida: (422, None),
    ConfigIACorrompida: (
        500,
        "Configuração de IA corrompida: workspace/config_ia.json não foi alterado.",
    ),
    # A mensagem cita só o nome do arquivo e as versões (#5).
    ConfigIAVersaoNaoSuportada: (500, None),
    NomeDuplicado: (409, None),
    OfertaInvalida: (422, None),
    OfertaNaoEncontrada: (404, None),
    PortfolioCorrompido: (
        500,
        "Portfólio corrompido: workspace/portfolio.json não foi alterado.",
    ),
    PortfolioVersaoNaoSuportada: (500, None),  # só nome do arquivo e versões (#5)
    FiltroInvalido: (422, None),
    LoteEmAndamento: (409, None),
    AcaoRecusada: (409, None),
    TarefaNaoEncontrada: (404, None),
    LoteNaoEncontrado: (404, None),
    LoteNaoAtivavel: (409, None),
    HistoricoCorrompido: (
        500,
        "Histórico de lotes corrompido: lotes/historico.json não foi alterado.",
    ),
    # Execuções duráveis (#148): as mensagens do armazenamento nunca trazem caminho nem valor.
    BancoOcupado: (503, None),
    ErroPersistencia: (500, None),
}


# Rotas em que o 422 padrão devolveria o que veio no pedido: nome ou documento na busca (#322),
# o nome de quem ativa a estratégia, telefone ou e-mail de um bloqueio (#451), a oferta (#543).
_PEDIDO_INVALIDO: tuple[
    tuple[Callable[[str], bool], Callable[[], JSONResponse]], ...
] = (
    (eh_rota_de_empresas, resposta_de_parametro_invalido),
    (eh_rota_de_estrategia, resposta_de_pedido_invalido),
    (eh_rota_de_listas, pedido_de_lista_invalido),
    (eh_rota_de_confirmacoes, pedido_de_lista_invalido),
    (eh_rota_do_historico, historico_invalido),
)


def _responder(
    status: int, mensagem: str | None
) -> Callable[[Request, Exception], Awaitable[JSONResponse]]:
    async def handler(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            {"detail": str(exc) if mensagem is None else mensagem}, status_code=status
        )

    return handler


def registrar_erros(app: FastAPI, *, endpoint_config_ia: Callable[..., object]) -> None:
    # Registre apenas tipos mapeados: erros inesperados seguem o tratamento padrão.
    for tipo, (status, mensagem) in _RESPOSTAS.items():
        app.add_exception_handler(tipo, _responder(status, mensagem))
    # `resultado.json` de versão de esquema mais nova (#5); a mensagem não tem caminho.
    app.add_exception_handler(VersaoEsquemaNaoSuportada, _responder(500, None))

    @app.exception_handler(ErroImportacao)
    async def csv_invalido(_request: Request, exc: ErroImportacao) -> JSONResponse:
        return JSONResponse({"detail": {"erros": exc.erros}}, status_code=422)

    @app.exception_handler(ErroPlanilha)
    async def planilha_invalida(_request: Request, exc: ErroPlanilha) -> JSONResponse:
        return JSONResponse(
            {"detail": {"erros": exc.erros, "colunas": exc.colunas}}, status_code=422
        )

    @app.exception_handler(RequestValidationError)
    async def pedido_invalido(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        if request.scope.get("endpoint") is endpoint_config_ia:
            # O 422 padrão inclui valores rejeitados, que podem ser credenciais.
            return JSONResponse(
                {"detail": "Corpo de configuração de IA inválido."}, status_code=422
            )
        if eh_rota_de_prospeccao(request.url.path):
            if request.method == "POST" and request.url.path.endswith("/investigacao"):
                site = any(e["loc"][:2] == ("body", "sites") for e in exc.errors())
                erro = SiteInvalido if site else OrcamentoInvalido
                return JSONResponse(
                    {"detail": {"codigo": erro.codigo, "mensagem": erro.mensagem}},
                    status_code=422,
                )
            # O plano e a seleção citam identidades e filtros; o 422 padrão os devolveria (#154).
            return resposta_de_corpo_invalido()
        for eh_rota, responder in _PEDIDO_INVALIDO:
            if eh_rota(request.url.path):
                return responder()
        return await request_validation_exception_handler(request, exc)
