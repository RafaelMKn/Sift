"""Rotas da exportação de Leads (#504).

    POST /api/exportacoes/previa               o que sairia agora, sem gravar
    POST /api/exportacoes                      gera o arquivo e registra
    POST /api/exportacoes/{export_id}/repetir  confere de novo a mesma seleção
    GET  /api/exportacoes                      o histórico, da mais nova para a mais antiga
    GET  /api/exportacoes/{export_id}          uma exportação, sem os valores

As regras são de `raio_x.exportar` (`docs/engenharia/exportacao.md`). O Workspace e o autor são do
servidor. O `Lead` destas rotas é `{alvo_tipo, alvo_id, oferta_id}`, com a oferta da lista: o
`escopo` das rotas de listas não entra aqui, e a empresa com dois escopos é uma linha só.
Toda resposta leva `Cache-Control: no-store`, e erro sai como
`{"detail": {"codigo", "mensagem"}}`, sem repetir valores do pedido nem da base.
"""

import hashlib
import json
import logging
from collections.abc import Callable, Coroutine, Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, FastAPI, Path, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictStr,
    field_validator,
)

from raio_x.empresas import Alvo
from raio_x.erros import BancoOcupado, ErroSift, ReferenciaInexistente
from raio_x.exportar import (
    CodigoDeRecusa,
    Entrega,
    ExportacaoRecusada,
    Finalidade,
    Membro,
    MotivoDeExclusao,
    MotivoDoCampo,
    Unidade,
)
from raio_x.exportar.modelo import COLUNAS_DA_ENTREGA
from raio_x.exportar.servico import (
    LIMITE,
    Exportacoes,
    ResumoDaExportacao,
    celulas_do_arquivo,
)
from raio_x.frescor import PoliticaFrescor
from raio_x.listas.erros import LeadsBloqueados, ListaRecusada
from raio_x.listas.servico import ListasGravadas
from raio_x.web import listas as web_listas
from raio_x.web.empresas_leitura import EmpresaDaLista

PREFIXO = "/api/exportacoes"
# Quem gera e repete por estas rotas; o pedido não informa autor.
AUTOR = "sift-web"

_log = logging.getLogger("sift.exportacoes")


@dataclass(frozen=True)
class ExportacoesDaWeb:
    """As listas do Workspace do servidor e como abrir o serviço da exportação."""

    listas: web_listas.Listas
    abrir: Callable[[], AbstractContextManager[Exportacoes]]


# ---------------------------------------------------------------------- pedidos
class LeadDaExportacao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alvo_tipo: Literal["company", "establishment"]
    alvo_id: StrictStr = Field(min_length=1, max_length=200)
    oferta_id: StrictStr = Field(min_length=1, max_length=200)


class LeadConfirmado(LeadDaExportacao):
    assinatura: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")


class PedidoDePrevia(BaseModel):
    model_config = ConfigDict(extra="forbid")

    list_id: StrictStr = Field(pattern=web_listas._ID)
    # `null` são todos os Leads presentes na lista; o campo é obrigatório.
    leads: list[LeadDaExportacao] | None


class PedidoDeExportacao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    list_id: StrictStr = Field(pattern=web_listas._ID)
    finalidade: Finalidade
    confirmado: Literal[True]
    leads: list[LeadConfirmado]
    marcar_entregue: StrictBool

    @field_validator("confirmado", mode="before")
    @classmethod
    def _booleano(cls, valor: object) -> object:
        # `Literal[True]` sozinho aceitaria `1`.
        if valor is not True:
            raise ValueError("A confirmação precisa ser verdadeira.")
        return valor


# ---------------------------------------------------------------------- respostas
class LeadExportado(BaseModel):
    alvo_tipo: str
    alvo_id: str
    oferta_id: str


class CampoOmitido(BaseModel):
    campo: str
    motivo: MotivoDoCampo


class ItemDaExportacao(LeadExportado):
    empresa: EmpresaDaLista
    incluido: bool
    motivo: MotivoDeExclusao | None
    campos_omitidos: list[CampoOmitido]


class ItemDaPrevia(ItemDaExportacao):
    # Nulos no Lead excluído.
    celulas: dict[str, str] | None
    assinatura: str | None


class PreviaDaExportacao(BaseModel):
    list_id: str
    colunas: list[str]
    incluidos: int
    excluidos: int
    campos_omitidos: int
    itens: list[ItemDaPrevia]


class Resumo(BaseModel):
    export_id: str
    criado_em: datetime
    criado_por: str
    finalidade: Finalidade
    versao_das_colunas: int
    incluidos: int
    excluidos: int
    campos_omitidos: int


class DetalheDaExportacao(Resumo):
    itens: list[ItemDaExportacao]


class PaginaDeExportacoes(BaseModel):
    itens: list[Resumo]
    proxima: str | None


class Arquivo(BaseModel):
    nome: str
    # O CSV inteiro, com o BOM.
    conteudo: str


class LeadQueSaiu(LeadExportado):
    motivo: MotivoDeExclusao


class Diferenca(BaseModel):
    sairam: list[LeadQueSaiu]
    mudaram: list[LeadExportado]


class MarcacaoDeEntrega(BaseModel):
    pedida: bool
    marcados: int
    falha: str | None


class ExportacaoGerada(BaseModel):
    exportacao: Resumo
    arquivo: Arquivo | None
    diferenca: Diferenca
    entrega: MarcacaoDeEntrega


# ---------------------------------------------------------------------- erros
_RECUSAS: dict[CodigoDeRecusa, tuple[int, str, str]] = {
    CodigoDeRecusa.ENTRADA_INVALIDA: (
        422,
        "pedido_invalido",
        "Não há Lead para exportar.",
    ),
    CodigoDeRecusa.UNIDADE_REPETIDA: (
        422,
        "unidade_repetida",
        "O mesmo Lead foi pedido mais de uma vez.",
    ),
    CodigoDeRecusa.LIMITE_EXCEDIDO: (
        422,
        "limite_excedido",
        f"Uma exportação leva no máximo {LIMITE} Leads.",
    ),
    CodigoDeRecusa.ALVO_DESCONHECIDO: (404, *web_listas._LEAD_AUSENTE),
    CodigoDeRecusa.EXPORTACAO_DESCONHECIDA: (
        404,
        "exportacao_desconhecida",
        "A exportação não existe.",
    ),
}
_FORA_DA_LISTA = (404, "vinculo_ausente", "Há Lead que não está na lista.")
_OUTRA_OFERTA = (
    422,
    "oferta_divergente",
    "Há Lead de uma oferta que não é a da lista.",
)


@contextmanager
def _recusas() -> Iterator[None]:
    try:
        yield
    except web_listas.ErroDasListas:
        raise
    except ExportacaoRecusada as exc:
        raise web_listas.ErroDasListas(*_RECUSAS[exc.codigo]) from exc
    except BancoOcupado as exc:
        raise web_listas.ErroDasListas(
            503, "banco_ocupado", "O banco está ocupado. Tente de novo."
        ) from exc
    except (ErroSift, KeyError, TypeError, ValueError) as exc:
        _log.error("exportacoes_falharam: %s", web_listas._causa(exc))
        raise web_listas.ErroDasListas(
            500, "exportacoes_falharam", "Não foi possível ler ou gravar a exportação."
        ) from exc


class _SemCache(APIRoute):
    """Nenhuma resposta destas rotas fica em cache, nem a de erro."""

    def get_route_handler(
        self,
    ) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def responder(request: Request) -> Response:
            try:
                resposta = await original(request)
            except RequestValidationError:
                # O 422 padrão citaria o valor recebido.
                resposta = web_listas.resposta_de_pedido_invalido()
            except web_listas.ErroDasListas as exc:
                resposta = JSONResponse(
                    {"detail": {"codigo": exc.codigo, "mensagem": str(exc)}},
                    status_code=exc.status,
                )
            resposta.headers["Cache-Control"] = "no-store"
            return resposta

        return responder


def _erros(**outros: str) -> dict[int | str, dict[str, Any]]:
    """`outros` é `e404="..."`; 500 e 503 valem para todas as rotas."""
    descricoes = {
        "e500": "`exportacoes_falharam`.",
        "e503": "`exportacoes_indisponiveis` ou `banco_ocupado`.",
    } | outros
    return {
        int(k[1:]): {"model": web_listas.RespostaDeErroDasListas, "description": v}
        for k, v in descricoes.items()
    }


# ---------------------------------------------------------------------- montagem
type _Posicao = tuple[str, str]
type _Empresas = dict[tuple[str, str], EmpresaDaLista]


def _alvo(m: Membro) -> _Posicao:
    return m.unidade.alvo.tipo, m.unidade.alvo.id


def _lead(m: Membro) -> dict[str, str]:
    tipo, id_ = _alvo(m)
    return {"alvo_tipo": tipo, "alvo_id": id_, "oferta_id": m.unidade.oferta_id}


def _item(m: Membro, empresas: _Empresas) -> ItemDaExportacao:
    return ItemDaExportacao(
        **_lead(m),
        empresa=empresas[_alvo(m)],
        incluido=m.incluido,
        motivo=m.motivo,
        campos_omitidos=[
            CampoOmitido(campo=c.campo, motivo=c.motivo)
            for c in m.campos
            if c.motivo is not None
        ],
    )


def _assinatura(celulas: dict[str, str]) -> str:
    texto = json.dumps(celulas, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(texto.encode()).hexdigest()


def _item_da_previa(m: Membro, empresas: _Empresas) -> ItemDaPrevia:
    celulas = celulas_do_arquivo(m) if m.incluido else None
    return ItemDaPrevia(
        **_item(m, empresas).model_dump(),
        celulas=celulas,
        assinatura=None if celulas is None else _assinatura(celulas),
    )


def _resumo(x: ResumoDaExportacao) -> Resumo:
    return Resumo(
        export_id=x.export_id,
        criado_em=x.criado_em,
        criado_por=x.criado_por,
        finalidade=x.finalidade,
        versao_das_colunas=x.versao_das_colunas,
        incluidos=x.incluidos,
        excluidos=x.excluidos,
        campos_omitidos=x.campos_omitidos,
    )


def _gerada(
    entrega: Entrega,
    mudaram: Iterable[Membro],
    sairam: Iterable[Membro],
    marcacao: MarcacaoDeEntrega,
) -> ExportacaoGerada:
    arquivo = None
    if entrega.previa.incluidos:
        assert entrega.arquivo is not None  # noqa: S101 - `gerar` sempre o monta
        arquivo = Arquivo(
            nome=f"exportacao-{entrega.export_id}.csv", conteudo=entrega.arquivo
        )
    return ExportacaoGerada(
        exportacao=_resumo(ResumoDaExportacao.de(entrega)),
        arquivo=arquivo,
        diferenca=Diferenca(
            sairam=[
                LeadQueSaiu(**_lead(m), motivo=m.motivo)
                for m in sairam
                if m.motivo is not None
            ],
            mudaram=[LeadExportado(**_lead(m)) for m in mudaram],
        ),
        entrega=marcacao,
    )


# ---------------------------------------------------------------------- lista
def _presentes(
    servico: ListasGravadas, ws: str, list_id: str
) -> tuple[str, dict[_Posicao, list[str]]]:
    """A oferta da lista e, por alvo presente, os escopos dele na lista.

    Lista que não existe, ou é de outro Workspace, responde `lista_inexistente`.
    """
    try:
        oferta = servico.cabecalho(ws, list_id).oferta_id
        presentes: dict[_Posicao, list[str]] = {}
        depois = None
        while True:
            pagina = servico.pesquisa(ws, list_id, limite=LIMITE, depois_de=depois)
            for x in pagina.itens:
                chave = x.vinculo.chave
                alvo = chave.alvo.tipo, chave.alvo.id
                presentes.setdefault(alvo, []).append(chave.escopo)
            if pagina.proxima is None:
                return oferta, presentes
            tipo, id_, escopo = map(str, pagina.proxima)
            depois = tipo, id_, escopo
    except ReferenciaInexistente as exc:
        raise web_listas.ErroDasListas(404, *web_listas._LISTA_AUSENTE) from exc


def _unidades(
    oferta: str,
    presentes: dict[_Posicao, list[str]],
    leads: Iterable[LeadDaExportacao] | None,
) -> list[Unidade]:
    """`None` são todos os presentes. Lead de outra oferta ou fora da lista recusa tudo."""
    if leads is None:
        return [Unidade(Alvo(tipo, id_), oferta) for tipo, id_ in presentes]
    pedidos = list(leads)
    if any(x.oferta_id != oferta for x in pedidos):
        raise web_listas.ErroDasListas(*_OUTRA_OFERTA)
    if any((x.alvo_tipo, x.alvo_id) not in presentes for x in pedidos):
        raise web_listas.ErroDasListas(*_FORA_DA_LISTA)
    return [Unidade(Alvo(x.alvo_tipo, x.alvo_id), x.oferta_id) for x in pedidos]


def _marcar(
    base: ExportacoesDaWeb,
    list_id: str,
    leads: list[tuple[Alvo, str]],
    quantos: int,
) -> MarcacaoDeEntrega:
    """A exportação já está gravada: falha aqui vira `falha`, nunca erro da resposta."""
    try:
        with base.listas.abrir() as servico:
            servico.registrar_entregas(base.listas.workspace_id, list_id, leads)
    except (LeadsBloqueados, ListaRecusada) as exc:
        falha = exc.codigo.value
    except BancoOcupado:
        falha = "banco_ocupado"
    except ReferenciaInexistente:
        falha = web_listas._LISTA_AUSENTE[0]
    except (ErroSift, KeyError, TypeError, ValueError) as exc:
        _log.error("marcacao_de_entrega_falhou: %s", web_listas._causa(exc))
        falha = "listas_falharam"
    else:
        return MarcacaoDeEntrega(pedida=True, marcados=quantos, falha=None)
    return MarcacaoDeEntrega(pedida=True, marcados=0, falha=falha)


# ---------------------------------------------------------------------- rotas
type _Ligada = Callable[[], ExportacoesDaWeb]
type _LerEmpresas = Callable[[ExportacoesDaWeb, Iterable[Membro]], _Empresas]

_IdDaExportacao = Annotated[str, Path(pattern=web_listas._ID)]
_SEM_LISTA = "`lista_inexistente`, `vinculo_ausente` ou `lead_inexistente`."
_PEDIDO = (
    "`pedido_invalido`, `oferta_divergente`, `unidade_repetida` ou `limite_excedido`."
)
_SEM_EXPORTACAO = "`exportacao_desconhecida` ou `lead_inexistente`."


def _registrar_geracao(
    rotas: APIRouter, ligada: _Ligada, empresas_de: _LerEmpresas
) -> None:
    @rotas.post(
        PREFIXO + "/previa",
        response_model=PreviaDaExportacao,
        responses=_erros(e404=_SEM_LISTA, e422=_PEDIDO),
    )
    def previa(pedido: PedidoDePrevia) -> PreviaDaExportacao:
        base = ligada()
        ws = base.listas.workspace_id
        with _recusas():
            with base.listas.abrir() as servico:
                oferta, presentes = _presentes(servico, ws, pedido.list_id)
            unidades = _unidades(oferta, presentes, pedido.leads)
            with base.abrir() as exportacoes:
                lida = exportacoes.previa(ws, unidades)
            empresas = empresas_de(base, lida.membros)
            return PreviaDaExportacao(
                list_id=pedido.list_id,
                colunas=list(COLUNAS_DA_ENTREGA),
                incluidos=len(lida.incluidos),
                excluidos=len(lida.excluidos),
                campos_omitidos=lida.campos_omitidos,
                itens=[_item_da_previa(m, empresas) for m in lida.membros],
            )

    @rotas.post(
        PREFIXO,
        response_model=ExportacaoGerada,
        responses=_erros(e404=_SEM_LISTA, e422=_PEDIDO),
    )
    def gerar(pedido: PedidoDeExportacao) -> ExportacaoGerada:
        base = ligada()
        ws = base.listas.workspace_id
        with _recusas():
            with base.listas.abrir() as servico:
                oferta, presentes = _presentes(servico, ws, pedido.list_id)
            unidades = _unidades(oferta, presentes, pedido.leads)
            with base.abrir() as exportacoes:
                gerada = exportacoes.gerar_da_lista(
                    ws,
                    pedido.list_id,
                    unidades,
                    finalidade=pedido.finalidade,
                    autor=AUTOR,
                )
            # Todos os pedidos saíram da lista durante a conferência: nada foi gravado.
            if gerada is None:
                raise web_listas.ErroDasListas(*_FORA_DA_LISTA)
        entrega, escopos = gerada
        assinadas: dict[tuple[str, str], str] = {
            (x.alvo_tipo, x.alvo_id): x.assinatura for x in pedido.leads
        }
        incluidos = entrega.previa.incluidos
        marcacao = MarcacaoDeEntrega(pedida=False, marcados=0, falha=None)
        if pedido.marcar_entregue:
            marcacao = _marcar(
                base,
                pedido.list_id,
                [(m.unidade.alvo, e) for m in incluidos for e in escopos[_alvo(m)]],
                len(incluidos),
            )
        return _gerada(
            entrega,
            [
                m
                for m in incluidos
                if _assinatura(celulas_do_arquivo(m)) != assinadas[_alvo(m)]
            ],
            entrega.previa.excluidos,
            marcacao,
        )

    @rotas.post(
        PREFIXO + "/{export_id}/repetir",
        response_model=ExportacaoGerada,
        responses=_erros(e404=_SEM_EXPORTACAO, e422=_PEDIDO),
    )
    def repetir(
        export_id: _IdDaExportacao,
        pedido: web_listas.PedidoVazio | None = None,
    ) -> ExportacaoGerada:
        base = ligada()
        ws = base.listas.workspace_id
        with _recusas(), base.abrir() as exportacoes:
            original = exportacoes.obter(ws, export_id)
            entrega = exportacoes.repetir(ws, export_id, autor=AUTOR)
        antes = {m.unidade for m in original.previa.incluidos}
        return _gerada(
            entrega,
            [],
            [m for m in entrega.previa.excluidos if m.unidade in antes],
            MarcacaoDeEntrega(pedida=False, marcados=0, falha=None),
        )


def _registrar_leitura(
    rotas: APIRouter, ligada: _Ligada, empresas_de: _LerEmpresas
) -> None:
    @rotas.get(
        PREFIXO,
        response_model=PaginaDeExportacoes,
        responses=_erros(e422="`cursor_invalido` ou `pedido_invalido`."),
    )
    def historico(
        limite: web_listas._Limite = web_listas.LIMITE_PADRAO,
        cursor: str | None = None,
    ) -> PaginaDeExportacoes:
        base = ligada()
        chave = web_listas._chave_do_cursor(cursor, "exportacoes", (str, str))
        with _recusas(), base.abrir() as exportacoes:
            itens, proxima = exportacoes.historico(
                base.listas.workspace_id, limite=limite, depois_de=chave
            )
        return PaginaDeExportacoes(
            itens=[_resumo(x) for x in itens],
            proxima=web_listas._cursor("exportacoes", proxima),
        )

    @rotas.get(
        PREFIXO + "/{export_id}",
        response_model=DetalheDaExportacao,
        responses=_erros(e404="`exportacao_desconhecida`.", e422="`pedido_invalido`."),
    )
    def detalhe(export_id: _IdDaExportacao) -> DetalheDaExportacao:
        base = ligada()
        ws = base.listas.workspace_id
        with _recusas():
            with base.abrir() as exportacoes:
                resumo = exportacoes.resumo(ws, export_id)
                membros = exportacoes.obter(ws, export_id).previa.membros
            empresas = empresas_de(base, membros)
            return DetalheDaExportacao(
                **_resumo(resumo).model_dump(),
                itens=[_item(m, empresas) for m in membros],
            )


def registrar_exportacoes(app: FastAPI, base: ExportacoesDaWeb | None) -> None:
    def ligada() -> ExportacoesDaWeb:
        if base is None:
            raise web_listas.ErroDasListas(
                503,
                "exportacoes_indisponiveis",
                "As exportações não estão ligadas nesta instância: inicie com `raio-x web`.",
            )
        return base

    ler = web_listas._leitor_de_empresas(PoliticaFrescor.ler())

    def empresas_de(base: ExportacoesDaWeb, membros: Iterable[Membro]) -> _Empresas:
        with base.listas.abrir() as servico:
            return ler(base.listas, servico, map(_alvo, membros))

    rotas = APIRouter(route_class=_SemCache)
    _registrar_geracao(rotas, ligada, empresas_de)
    _registrar_leitura(rotas, ligada, empresas_de)
    app.include_router(rotas)
