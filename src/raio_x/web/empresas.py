"""Rotas da base de empresas (#322): lista filtrada e paginada, e a página de identidade.

    GET /api/empresas        ?q=&uf=&municipio=&situacao=&origem=&tamanho=&apos=
    GET /api/empresas/{id}   identidade, unidades, apelidos, recursos e contatos gravados
    GET /api/empresas/{id}/dossie                             afirmações, oportunidades e linha do tempo
    POST /api/empresas/{id}/oportunidades/{id}/briefing       versão nova do briefing; vem desligada

Só o POST grava. O Workspace é do servidor (`BaseDeEmpresas`, ligada pela `cli`), nunca do pedido: a
empresa de outro Workspace responde o mesmo 404 de uma que não existe. Regras de filtro, ordem, máscara
e estado de cada valor: `raio_x.web.empresas_leitura`. Erro sai como `{"detail": {"codigo", "mensagem"}}`,
sem repetir valores do pedido.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from raio_x.erros import (
    BancoOcupado,
    ConflitoDeIdentidade,
    ErroPersistencia,
    ErroSift,
)
from raio_x.frescor import PoliticaFrescor
from raio_x.oportunidades import GravacaoRecusada, OportunidadeRecusada
from raio_x.web import empresas_dossie as dossie
from raio_x.web import empresas_leitura as leitura
from raio_x.web.empresas_leitura import (
    BaseDeEmpresas,
    DetalheDaEmpresa,
    PaginaDeEmpresas,
)

__all__ = [
    "PREFIXO",
    "eh_rota_de_empresas",
    "registrar_empresas",
    "resposta_de_parametro_invalido",
]

PREFIXO = "/api/empresas"


class ErroDeEmpresas(ErroSift):
    """Recusa das rotas de empresas; `codigo` faz parte do contrato."""

    def __init__(self, status: int, codigo: str, mensagem: str) -> None:
        super().__init__(mensagem)
        self.status = status
        self.codigo = codigo


class DetalheDoErroDeEmpresas(BaseModel):
    codigo: str
    mensagem: str


class RespostaDeErroDeEmpresas(BaseModel):
    detail: DetalheDoErroDeEmpresas


def _agora() -> datetime:
    return datetime.now(UTC)


def eh_rota_de_empresas(caminho: str) -> bool:
    return caminho == PREFIXO or caminho.startswith(PREFIXO + "/")


def _resposta(exc: ErroDeEmpresas) -> JSONResponse:
    return JSONResponse(
        {"detail": {"codigo": exc.codigo, "mensagem": str(exc)}}, status_code=exc.status
    )


def resposta_de_parametro_invalido() -> JSONResponse:
    """O 422 do FastAPI cita o valor recebido; aqui a mensagem é fixa."""
    return _resposta(
        ErroDeEmpresas(
            422, "parametro_invalido", "Um parâmetro não tem a forma esperada."
        )
    )


@contextmanager
def _recusas() -> Iterator[None]:
    """As recusas da leitura e do banco, no formato destas rotas."""
    try:
        yield
    except leitura.FiltroDeEmpresasInvalido as exc:
        raise ErroDeEmpresas(422, "filtro_invalido", str(exc)) from exc
    except leitura.CursorInvalido as exc:
        raise ErroDeEmpresas(422, "cursor_invalido", str(exc)) from exc
    except OportunidadeRecusada as exc:
        raise ErroDeEmpresas(422, "edicao_invalida", str(exc)) from exc
    except ConflitoDeIdentidade as exc:
        raise ErroDeEmpresas(409, "edicao_concorrente", str(exc)) from exc
    except BancoOcupado as exc:
        raise ErroDeEmpresas(
            503, "banco_ocupado", "O banco está ocupado. Tente de novo."
        ) from exc
    except (ErroPersistencia, GravacaoRecusada) as exc:
        raise ErroDeEmpresas(
            500, "leitura_falhou", "Não foi possível ler a base de empresas."
        ) from exc


def _erro(descricao: str) -> dict[str, Any]:
    return {"model": RespostaDeErroDeEmpresas, "description": descricao}


_FALHA = _erro("O banco não pôde ser lido (`leitura_falhou`).")
_INDISPONIVEL = _erro(
    "Sem banco ligado nesta instância (`empresas_indisponiveis`) ou banco ocupado (`banco_ocupado`)."
)


def _sem_422_no_detalhe(app: FastAPI) -> None:
    """O id é texto livre: o detalhe nunca responde o 422 que o FastAPI acrescenta (L-095)."""
    gerar = app.openapi

    def openapi() -> dict[str, Any]:
        spec = gerar()
        for rota in ("/{company_id}", "/{company_id}/dossie"):
            spec["paths"][PREFIXO + rota]["get"]["responses"].pop("422", None)
        return spec

    app.openapi = openapi  # type: ignore[method-assign]


def _registrar_dossie(
    app: FastAPI,
    ligada: Callable[[], BaseDeEmpresas],
    politica: PoliticaFrescor,
) -> None:
    def do_dossie() -> tuple[str, dossie.BaseDoDossie]:
        base = ligada()
        if base.dossie is None:
            raise ErroDeEmpresas(
                503,
                "empresas_indisponiveis",
                "O dossiê não está ligado nesta instância: inicie com `raio-x web`.",
            )
        return base.workspace_id, base.dossie

    def ler(company_id: str) -> dossie.Dossie:
        ws, base = do_dossie()
        lido = dossie.montar(
            base, ws, company_id, politica=politica, agora=lambda: _agora()
        )
        if lido is None:
            raise ErroDeEmpresas(404, "empresa_inexistente", "Empresa não encontrada.")
        return lido

    @app.get(
        PREFIXO + "/{company_id}/dossie",
        response_model=dossie.Dossie,
        responses={
            200: {"description": "Afirmações, análises e linha do tempo gravadas."},
            404: _erro(
                "Não há empresa com esse id neste Workspace (`empresa_inexistente`)."
            ),
            500: _FALHA,
            503: _INDISPONIVEL,
        },
    )
    def obter_dossie(company_id: str) -> dossie.Dossie:
        with _recusas():
            return ler(company_id)

    @app.post(
        PREFIXO + "/{company_id}/oportunidades/{oportunidade_id}/briefing",
        response_model=dossie.Dossie,
        responses={
            200: {"description": "O dossiê com a versão nova do briefing."},
            403: _erro("A edição está desligada (`edicao_indisponivel`)."),
            404: _erro(
                "Empresa ou análise inexistente neste Workspace"
                " (`empresa_inexistente`, `oportunidade_inexistente`)."
            ),
            409: _erro("Outra edição chegou antes (`edicao_concorrente`)."),
            422: _erro("`edicao_invalida` ou `parametro_invalido`."),
            500: _FALHA,
            503: _INDISPONIVEL,
        },
    )
    def editar_briefing(
        company_id: str, oportunidade_id: str, edicao: dossie.EdicaoDoBriefing
    ) -> dossie.Dossie:
        with _recusas():
            ws, base = do_dossie()
            if not base.edicao_habilitada:
                raise ErroDeEmpresas(
                    403,
                    "edicao_indisponivel",
                    "A edição do briefing ainda não está disponível.",
                )
            if not dossie.editar(
                base, ws, company_id, oportunidade_id, edicao, agora=lambda: _agora()
            ):
                raise ErroDeEmpresas(
                    404, "oportunidade_inexistente", "Análise não encontrada."
                )
            return ler(company_id)


def registrar_empresas(app: FastAPI, base: BaseDeEmpresas | None) -> None:
    politica = PoliticaFrescor.ler()

    @app.exception_handler(ErroDeEmpresas)
    async def erro_de_empresas(_request: Request, exc: ErroDeEmpresas) -> JSONResponse:
        return _resposta(exc)

    def ligada() -> BaseDeEmpresas:
        if base is None:
            raise ErroDeEmpresas(
                503,
                "empresas_indisponiveis",
                "A base de empresas não está ligada nesta instância: inicie com `raio-x web`.",
            )
        return base

    @app.get(
        PREFIXO,
        response_model=PaginaDeEmpresas,
        responses={
            200: {"description": "Uma página da base, por nome."},
            422: _erro("`filtro_invalido`, `cursor_invalido` ou `parametro_invalido`."),
            500: _FALHA,
            503: _INDISPONIVEL,
        },
    )
    def listar_empresas(
        q: Annotated[str, Query(description="Nome, apelido ou começo do CNPJ.")] = "",
        uf: Annotated[str, Query(description="Sigla, como `SP`.")] = "",
        municipio: Annotated[str, Query(description="Nome inteiro do município.")] = "",
        situacao: Annotated[
            str, Query(description="Situação cadastral, como `ativa`.")
        ] = "",
        origem: Annotated[str, Query(description="Código de `opcoes.origens`.")] = "",
        tamanho: Annotated[
            int, Query(description="De 1 a 100.")
        ] = leitura.TAMANHO_DA_PAGINA,
        apos: Annotated[
            str | None, Query(description="O `proximo` da página anterior.")
        ] = None,
    ) -> PaginaDeEmpresas:
        with _recusas():
            filtros = leitura.Filtros(q, uf, municipio, situacao, origem)
            base = ligada()
            linhas = leitura.ler_base(base)
            return leitura.listar(
                linhas,
                filtros,
                tamanho=tamanho,
                apos=apos,
                politica=politica,
                agora=_agora(),
                bloqueados=leitura.ler_regras(base, linhas),
            )

    @app.get(
        PREFIXO + "/{company_id}",
        response_model=DetalheDaEmpresa,
        responses={
            200: {"description": "A identidade gravada da empresa."},
            404: _erro(
                "Não há empresa com esse id neste Workspace (`empresa_inexistente`)."
            ),
            500: _FALHA,
            503: _INDISPONIVEL,
        },
    )
    def obter_empresa(company_id: str) -> DetalheDaEmpresa:
        with _recusas():
            linhas = leitura.ler_empresa(ligada(), company_id)
            if linhas is None:
                raise ErroDeEmpresas(
                    404, "empresa_inexistente", "Empresa não encontrada."
                )
            base_ligada = ligada()
            ler = None if base_ligada.dossie is None else base_ligada.dossie.bloqueados
            return leitura.detalhar(
                linhas,
                politica=politica,
                agora=_agora(),
                bloqueados=None
                if ler is None
                else ler(base_ligada.workspace_id, company_id),
            )

    _registrar_dossie(app, ligada, politica)
    _sem_422_no_detalhe(app)
