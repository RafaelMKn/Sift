"""Rotas das listas de Leads, da entrega e do bloqueio de contato (#451).

    GET  /api/listas                             as listas, por data de criação
    POST /api/listas                             cria uma lista de uma oferta
    GET  /api/listas/{list_id}                   uma lista
    GET  /api/listas/{list_id}/pesquisa          lista de pesquisa: todos os Leads presentes
    GET  /api/listas/{list_id}/acionaveis        só os acionáveis agora, sem bloqueio
    GET  /api/listas/{list_id}/historico         entradas e saídas, com o motivo
    POST /api/listas/{list_id}/leads             inclui um ou mais Leads
    POST /api/listas/{list_id}/retiradas         retira um ou mais Leads
    POST /api/listas/{list_id}/entregas          registra a entrega de um ou mais Leads
    GET  /api/bloqueios                          o histórico de bloqueios
    POST /api/bloqueios                          cria um bloqueio
    POST /api/bloqueios/{bloqueio_id}/desfazer   desfaz um bloqueio

Regras e gravação são de `raio_x.listas` (`docs/engenharia/listas.md`). O Workspace e o autor são do
servidor, nunca do pedido. Pedido com vários Leads grava todos ou nenhum. Telefone e e-mail saem
mascarados. Erro sai como `{"detail": {"codigo", "mensagem"}}`, sem repetir valores do pedido.

Cada Lead lido e cada bloqueio de empresa ou unidade traz `empresa`, montada por
`web.empresas_leitura` com a política de fonte restrita da base de empresas, uma vez por página (#461).
A causa de um `listas_falharam` vai para o log só com os tipos das exceções e o lugar no código.
"""

import base64
import binascii
import json
import logging
import traceback
from collections.abc import Callable, Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePath
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator

from raio_x.empresas import Alvo
from raio_x.erros import (
    BancoOcupado,
    ErroPersistencia,
    ErroSift,
    ReferenciaInexistente,
    RegistroImutavel,
)
from raio_x.frescor import PoliticaFrescor
from raio_x.listas.bloqueio import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.listas.erros import (
    CodigoDeRecusa,
    LeadsBloqueados,
    ListaRecusada,
    MotivoDoLeadBloqueado,
)
from raio_x.listas.lista import Chave, LeadList, ListMembership, MotivoDoHistorico
from raio_x.listas.servico import BloqueioGravado, ListasGravadas
from raio_x.pistas import fonte_restrita_por_politica
from raio_x.web.empresas_leitura import (
    CAMPOS_DA_LISTA,
    EmpresaDaLista,
    empresas_dos_alvos,
)

__all__ = [
    "AUTOR",
    "Listas",
    "eh_rota_de_listas",
    "registrar_listas",
    "resposta_de_pedido_invalido",
]

PREFIXO = "/api/listas"
BLOQUEIOS = "/api/bloqueios"
# Quem bloqueia e desfaz por estas rotas; o pedido não informa autor.
AUTOR = "sift-web"
LIMITE_PADRAO = 100
LIMITE_MAXIMO = 500
MAXIMO_DE_LEADS = 500
_ID = r"^[A-Za-z0-9_-]{1,64}$"
_MAXIMO_DO_CURSOR = 2000
_QUADROS_NO_LOG = 6
# Bloqueios cujo valor é o id de um alvo.
_TIPOS_COM_EMPRESA = (TipoDeBloqueio.COMPANY, TipoDeBloqueio.ESTABLISHMENT)

_log = logging.getLogger("sift.listas")


@dataclass(frozen=True)
class Listas:
    """O Workspace do servidor e como abrir o serviço das listas."""

    workspace_id: str
    abrir: Callable[[], AbstractContextManager[ListasGravadas]]
    # Sem qualificação e contatos reais ligados, os acionáveis não são calculados.
    qualificada: bool = False
    fonte_restrita: Callable[[str], bool] = fonte_restrita_por_politica
    agora: Callable[[], datetime] = lambda: datetime.now(UTC)


class Lista(BaseModel):
    list_id: str
    oferta_id: str
    nome: str
    criada_em: datetime


class ListaCriada(Lista):
    criada: bool


class PaginaDeListas(BaseModel):
    itens: list[Lista]
    proxima: str | None


class LeadDaLista(BaseModel):
    membership_id: str
    alvo_tipo: str
    alvo_id: str
    escopo: str


class LeadComEmpresa(LeadDaLista):
    empresa: EmpresaDaLista


class LeadComEntrega(LeadComEmpresa):
    ja_entregue: bool


class LeadDaListaDePesquisa(LeadComEntrega):
    # Bloqueado: um bloqueio ativo pega o Lead, ou um contato dele não dá para conferir.
    bloqueado: bool
    # `None` só quando `bloqueado` é falso.
    motivo_do_bloqueio: MotivoDoLeadBloqueado | None


class PaginaDaPesquisa(BaseModel):
    itens: list[LeadDaListaDePesquisa]
    proxima: str | None


class PaginaDeAcionaveis(BaseModel):
    """Uma página pode vir com menos acionáveis que o limite e ainda ter `proxima`."""

    acionaveis: list[LeadComEntrega]
    # Passariam, mas o contato não dá para conferir contra os bloqueios.
    nao_conferidos: list[LeadComEmpresa]
    proxima: str | None


class EventoDoHistorico(LeadComEmpresa):
    presente: bool
    motivo: MotivoDoHistorico
    em: datetime


class PaginaDoHistorico(BaseModel):
    itens: list[EventoDoHistorico]
    proxima: str | None


class LeadAlterado(LeadDaLista):
    presente: bool


class LeadsAlterados(BaseModel):
    leads: list[LeadAlterado]
    # Quantos ganharam evento; repetir o pedido dá zero.
    alterados: int


class Entrega(BaseModel):
    alvo_tipo: str
    alvo_id: str
    escopo: str
    entregue_em: datetime


class Entregas(BaseModel):
    entregas: list[Entrega]


class BloqueioDaLista(BaseModel):
    bloqueio_id: str
    tipo: TipoDeBloqueio
    # Telefone e e-mail saem mascarados.
    valor: str
    motivo: MotivoDoBloqueio
    criado_em: datetime
    criado_por: str
    desfeito_em: datetime | None
    desfeito_por: str | None
    ativo: bool
    # Nulo nos bloqueios de domínio, telefone e e-mail.
    empresa: EmpresaDaLista | None


class PaginaDeBloqueios(BaseModel):
    itens: list[BloqueioDaLista]
    proxima: str | None


def _sem_caractere_nulo(texto: str) -> str:
    """O SQLite aceita gravar o nulo, mas `length` e outras funções de texto param nele."""
    if "\x00" in texto:
        raise ValueError("O texto não pode ter caractere nulo.")
    return texto


class PedidoDeLista(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Informado por quem chama, faz o pedido repetido não criar outra lista.
    list_id: StrictStr | None = Field(default=None, pattern=_ID)
    nome: StrictStr = Field(min_length=1, max_length=200)
    oferta_id: StrictStr = Field(min_length=1, max_length=200)

    _sem_nulo = field_validator("nome", "oferta_id")(_sem_caractere_nulo)


class Lead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alvo_tipo: Literal["company", "establishment"]
    alvo_id: StrictStr = Field(min_length=1, max_length=200)
    escopo: StrictStr = Field(min_length=1, max_length=200)

    _sem_nulo = field_validator("escopo")(_sem_caractere_nulo)


_Leads = Field(min_length=1, max_length=MAXIMO_DE_LEADS)


class PedidoDeLeads(BaseModel):
    model_config = ConfigDict(extra="forbid")

    motivo: MotivoDoHistorico
    leads: list[Lead] = _Leads


class PedidoDeEntrega(BaseModel):
    model_config = ConfigDict(extra="forbid")

    leads: list[Lead] = _Leads


class PedidoDeBloqueio(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tipo: TipoDeBloqueio
    valor: StrictStr = Field(min_length=1, max_length=320)
    motivo: MotivoDoBloqueio


class PedidoVazio(BaseModel):
    """Desfazer não recebe nada; corpo com qualquer campo é recusado."""

    model_config = ConfigDict(extra="forbid")


class ErroDasListas(ErroSift):
    """Recusa das rotas de listas e bloqueios; `codigo` faz parte do contrato."""

    def __init__(
        self,
        status: int,
        codigo: str,
        mensagem: str,
        leads: tuple[tuple[str, str, str, MotivoDoLeadBloqueado], ...] = (),
    ) -> None:
        super().__init__(mensagem)
        self.status = status
        self.codigo = codigo
        self.leads = leads


class DetalheDoErroDasListas(BaseModel):
    codigo: str
    mensagem: str


class RespostaDeErroDasListas(BaseModel):
    detail: DetalheDoErroDasListas


class LeadRecusado(BaseModel):
    alvo_tipo: str
    alvo_id: str
    escopo: str
    motivo_do_bloqueio: MotivoDoLeadBloqueado


class DetalheDaEntregaRecusada(DetalheDoErroDasListas):
    # Só em `lead_bloqueado`: todos os Leads do pedido que estão bloqueados.
    leads: list[LeadRecusado] = Field(default_factory=list)


class RespostaDeEntregaRecusada(BaseModel):
    detail: DetalheDaEntregaRecusada


def eh_rota_de_listas(caminho: str) -> bool:
    return any(
        caminho == p or caminho.startswith(p + "/") for p in (PREFIXO, BLOQUEIOS)
    )


def _resposta(exc: ErroDasListas) -> JSONResponse:
    detalhe: dict[str, Any] = {"codigo": exc.codigo, "mensagem": str(exc)}
    if exc.leads:
        detalhe["leads"] = [
            {
                "alvo_tipo": tipo,
                "alvo_id": id_,
                "escopo": escopo,
                "motivo_do_bloqueio": motivo.value,
            }
            for tipo, id_, escopo, motivo in exc.leads
        ]
    return JSONResponse({"detail": detalhe}, status_code=exc.status)


def resposta_de_pedido_invalido() -> JSONResponse:
    """O 422 do FastAPI cita o valor recebido; aqui a mensagem é fixa."""
    return _resposta(
        ErroDasListas(422, "pedido_invalido", "O pedido não tem a forma esperada.")
    )


_FALHOU = (500, "listas_falharam", "Não foi possível ler ou gravar as listas.")


def _causa(exc: BaseException) -> str:
    """Os tipos da cadeia e onde estourou. A mensagem fica de fora: pode citar um valor."""
    tipos: list[str] = []
    atual: BaseException | None = exc
    origem = exc
    while atual is not None and len(tipos) < _QUADROS_NO_LOG:
        codigo = getattr(atual, "sqlite_errorname", None)
        nome = type(atual).__name__
        tipos.append(f"{nome}({codigo})" if codigo else nome)
        origem, atual = atual, atual.__cause__ or atual.__context__
    quadros = traceback.extract_tb(origem.__traceback__)[-_QUADROS_NO_LOG:]
    lugares = [f"{PurePath(q.filename).name}:{q.lineno} {q.name}" for q in quadros]
    return f"{' <- '.join(tipos)} em {' > '.join(lugares)}"


def _falha(exc: BaseException) -> ErroDasListas:
    _log.error("listas_falharam: %s", _causa(exc))
    return ErroDasListas(*_FALHOU)


@contextmanager
def _recusas(*, ausente: tuple[str, str] | None = None) -> Iterator[None]:
    """As recusas do banco, no formato destas rotas. `ausente` nomeia o que não foi achado."""
    try:
        yield
    except ErroDasListas:
        raise
    except BancoOcupado as exc:
        raise ErroDasListas(
            503, "banco_ocupado", "O banco está ocupado. Tente de novo."
        ) from exc
    except ReferenciaInexistente as exc:
        if ausente is None:
            raise _falha(exc) from exc
        raise ErroDasListas(404, *ausente) from exc
    except (ErroPersistencia, KeyError, TypeError, ValueError) as exc:
        raise _falha(exc) from exc


_LISTA_AUSENTE = ("lista_inexistente", "A lista não existe.")
_LEAD_AUSENTE = ("lead_inexistente", "A empresa ou unidade não existe.")


@contextmanager
def _pedido_recusado() -> Iterator[None]:
    """A recusa das regras de lista, só nas escritas: numa leitura ela é linha ruim no banco."""
    try:
        yield
    except LeadsBloqueados as exc:
        raise ErroDasListas(409, exc.codigo.value, str(exc), exc.leads) from exc
    except ListaRecusada as exc:
        status = {
            CodigoDeRecusa.VINCULO_AUSENTE: 404,
            CodigoDeRecusa.DATA_INVALIDA: 409,
        }.get(exc.codigo, 422)
        raise ErroDasListas(status, exc.codigo.value, str(exc)) from exc


# ---------------------------------------------------------------------- cursores
def _cursor(leitura: str, chave: tuple[str | int, ...] | None) -> str | None:
    """Opaco e preso à leitura que o gerou. Leva só ids e datas, nunca contato."""
    if chave is None:
        return None
    texto = json.dumps([leitura, *chave], separators=(",", ":"))
    return base64.urlsafe_b64encode(texto.encode()).decode().rstrip("=")


def _cursor_invalido() -> ErroDasListas:
    return ErroDasListas(422, "cursor_invalido", "A página pedida não é válida.")


def _chave_do_cursor(cursor: str | None, leitura: str, forma: tuple[type, ...]) -> Any:
    if cursor is None:
        return None
    invalido = _cursor_invalido()
    if len(cursor) > _MAXIMO_DO_CURSOR:
        raise invalido
    try:
        dados = json.loads(
            base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        )
    except (binascii.Error, ValueError, RecursionError):
        raise invalido from None
    if not isinstance(dados, list) or dados[:1] != [leitura]:
        raise invalido
    chave = dados[1:]
    if tuple(map(type, chave)) != forma or not all(map(_gravavel, chave)):
        raise invalido
    return tuple(chave)


def _gravavel(valor: str | int) -> bool:
    """Cabe no SQLite: texto em UTF-8 e inteiro de 64 bits."""
    if isinstance(valor, int):
        return 0 <= valor < 2**63
    if not valor.strip() or len(valor) > 200:
        return False
    try:
        valor.encode()
    except UnicodeEncodeError:
        return False
    return True


# ---------------------------------------------------------------------- formas
def _lista(x: LeadList) -> Lista:
    return Lista(
        list_id=x.list_id, oferta_id=x.oferta_id, nome=x.nome, criada_em=x.criada_em
    )


def _lead(v: ListMembership) -> dict[str, str]:
    return {
        "membership_id": v.membership_id,
        "alvo_tipo": v.chave.alvo.tipo,
        "alvo_id": v.chave.alvo.id,
        "escopo": v.chave.escopo,
    }


def _mascarado(tipo: TipoDeBloqueio, valor: str) -> str:
    """O bastante para reconhecer o bloqueio; domínio, empresa e unidade saem inteiros."""
    if tipo is TipoDeBloqueio.TELEFONE:
        return "***" + valor[-2:]
    if tipo is TipoDeBloqueio.EMAIL:
        return "***@" + valor.rpartition("@")[2]
    return valor


type _Empresas = dict[tuple[str, str], EmpresaDaLista]
type _LerEmpresas = Callable[
    [Listas, ListasGravadas, Iterable[tuple[str, str]]], _Empresas
]


def _leitor_de_empresas(politica: PoliticaFrescor) -> _LerEmpresas:
    """Uma leitura para todos os alvos da página; sem alvo, nenhuma."""

    def ler(
        base: Listas, servico: ListasGravadas, alvos: Iterable[tuple[str, str]]
    ) -> _Empresas:
        pedidos = sorted(set(alvos))
        if not pedidos:
            return {}
        linhas = servico.linhas_das_empresas(
            base.workspace_id, pedidos, CAMPOS_DA_LISTA, base.fonte_restrita
        )
        return empresas_dos_alvos(
            linhas, pedidos, politica=politica, agora=base.agora()
        )

    return ler


def _alvo(v: ListMembership) -> tuple[str, str]:
    return v.chave.alvo.tipo, v.chave.alvo.id


def _alvos_bloqueados(itens: Iterable[BloqueioGravado]) -> list[tuple[str, str]]:
    return [
        (x.bloqueio.tipo.value, x.bloqueio.valor)
        for x in itens
        if x.bloqueio.tipo in _TIPOS_COM_EMPRESA
    ]


def _bloqueio(x: BloqueioGravado, empresas: _Empresas) -> BloqueioDaLista:
    b = x.bloqueio
    return BloqueioDaLista(
        bloqueio_id=b.bloqueio_id,
        tipo=b.tipo,
        valor=_mascarado(b.tipo, b.valor),
        motivo=b.motivo,
        criado_em=b.criado_em,
        criado_por=x.criado_por,
        desfeito_em=b.desfeito_em,
        desfeito_por=x.desfeito_por,
        ativo=b.ativo,
        empresa=empresas.get((b.tipo.value, b.valor))
        if b.tipo in _TIPOS_COM_EMPRESA
        else None,
    )


def _alvos(leads: list[Lead]) -> list[tuple[Alvo, str]]:
    return [(Alvo(x.alvo_tipo, x.alvo_id), x.escopo) for x in leads]


# ---------------------------------------------------------------------- rotas
_Limite = Annotated[int, Query(ge=1, le=LIMITE_MAXIMO)]
_IdDaLista = Annotated[str, Path(pattern=_ID)]


def _erro(descricao: str) -> dict[str, Any]:
    return {"model": RespostaDeErroDasListas, "description": descricao}


def _erros(**outros: str) -> dict[int | str, dict[str, Any]]:
    """`outros` é `e404="..."`; 500 e 503 valem para todas as rotas."""
    base: dict[int | str, dict[str, Any]] = {
        500: _erro("O banco não pôde ser lido ou gravado (`listas_falharam`)."),
        503: _erro(
            "Sem banco ligado nesta instância (`listas_indisponiveis`) ou banco ocupado (`banco_ocupado`)."
        ),
    }
    return base | {int(k[1:]): _erro(v) for k, v in outros.items()}


_SEM_LISTA = "A lista não existe (`lista_inexistente`)."
_PAGINA_RUIM = "`cursor_invalido` ou `pedido_invalido`."
_RECUSA = "O código da recusa (`docs/engenharia/listas.md`) ou `pedido_invalido`."


def _registrar_leitura(
    app: FastAPI, ligada: Callable[[], Listas], empresas_de: _LerEmpresas
) -> None:
    @app.get(
        PREFIXO, response_model=PaginaDeListas, responses=_erros(e422=_PAGINA_RUIM)
    )
    def listar_listas(
        limite: _Limite = LIMITE_PADRAO, depois: str | None = None
    ) -> PaginaDeListas:
        base = ligada()
        chave = _chave_do_cursor(depois, "listas", (str, str))
        with _recusas(), base.abrir() as servico:
            pagina = servico.listas(base.workspace_id, limite=limite, depois_de=chave)
        return PaginaDeListas(
            itens=[_lista(x) for x in pagina.itens],
            proxima=_cursor("listas", pagina.proxima),
        )

    @app.get(
        PREFIXO + "/{list_id}",
        response_model=Lista,
        responses=_erros(e404=_SEM_LISTA, e422="`pedido_invalido`."),
    )
    def abrir_lista(list_id: _IdDaLista) -> Lista:
        base = ligada()
        with _recusas(ausente=_LISTA_AUSENTE), base.abrir() as servico:
            return _lista(servico.cabecalho(base.workspace_id, list_id))

    @app.get(
        PREFIXO + "/{list_id}/pesquisa",
        response_model=PaginaDaPesquisa,
        responses=_erros(e404=_SEM_LISTA, e422=_PAGINA_RUIM),
    )
    def ler_pesquisa(
        list_id: _IdDaLista,
        limite: _Limite = LIMITE_PADRAO,
        depois: str | None = None,
    ) -> PaginaDaPesquisa:
        base = ligada()
        leitura = "pesquisa:" + list_id
        chave = _chave_do_cursor(depois, leitura, (str, str, str))
        with _recusas(ausente=_LISTA_AUSENTE), base.abrir() as servico:
            pagina = servico.pesquisa(
                base.workspace_id, list_id, limite=limite, depois_de=chave
            )
            empresas = empresas_de(
                base, servico, (_alvo(x.vinculo) for x in pagina.itens)
            )
            itens = [
                LeadDaListaDePesquisa(
                    **_lead(x.vinculo),
                    ja_entregue=x.ja_entregue,
                    bloqueado=x.motivo_do_bloqueio is not None,
                    motivo_do_bloqueio=x.motivo_do_bloqueio,
                    empresa=empresas[_alvo(x.vinculo)],
                )
                for x in pagina.itens
            ]
        return PaginaDaPesquisa(
            itens=itens,
            proxima=_cursor(leitura, pagina.proxima),
        )

    @app.get(
        PREFIXO + "/{list_id}/historico",
        response_model=PaginaDoHistorico,
        responses=_erros(e404=_SEM_LISTA, e422=_PAGINA_RUIM),
    )
    def ler_historico(
        list_id: _IdDaLista,
        limite: _Limite = LIMITE_PADRAO,
        depois: str | None = None,
    ) -> PaginaDoHistorico:
        base = ligada()
        leitura = "historico:" + list_id
        chave = _chave_do_cursor(depois, leitura, (str, str, str, str, int))
        with _recusas(ausente=_LISTA_AUSENTE), base.abrir() as servico:
            pagina = servico.historico_da_lista(
                base.workspace_id, list_id, limite=limite, depois_de=chave
            )
            empresas = empresas_de(
                base,
                servico,
                ((e.chave.alvo.tipo, e.chave.alvo.id) for e in pagina.itens),
            )
            itens = [
                EventoDoHistorico(
                    membership_id=e.membership_id,
                    alvo_tipo=e.chave.alvo.tipo,
                    alvo_id=e.chave.alvo.id,
                    escopo=e.chave.escopo,
                    presente=e.presente,
                    motivo=e.motivo,
                    em=e.em,
                    empresa=empresas[e.chave.alvo.tipo, e.chave.alvo.id],
                )
                for e in pagina.itens
            ]
        return PaginaDoHistorico(
            itens=itens,
            proxima=_cursor(leitura, pagina.proxima),
        )


def _registrar_acionaveis(
    app: FastAPI, ligada: Callable[[], Listas], empresas_de: _LerEmpresas
) -> None:
    @app.get(
        PREFIXO + "/{list_id}/acionaveis",
        response_model=PaginaDeAcionaveis,
        responses=_erros(e404=_SEM_LISTA, e422=_PAGINA_RUIM)
        | {
            503: _erro(
                "`qualificacao_indisponivel`, `listas_indisponiveis` ou `banco_ocupado`."
            )
        },
    )
    def ler_acionaveis(
        list_id: _IdDaLista,
        limite: _Limite = LIMITE_PADRAO,
        depois: str | None = None,
    ) -> PaginaDeAcionaveis:
        base = ligada()
        leitura = "acionaveis:" + list_id
        chave = _chave_do_cursor(depois, leitura, (str, str, str))
        with _recusas(ausente=_LISTA_AUSENTE), base.abrir() as servico:
            # A lista inexistente responde antes: o aviso não diz se ela existe.
            servico.cabecalho(base.workspace_id, list_id)
            if not base.qualificada:
                raise ErroDasListas(
                    503,
                    "qualificacao_indisponivel",
                    "A qualificação não está ligada: os acionáveis não podem ser calculados.",
                )
            depois_de = None
            if chave is not None:
                oferta = servico.cabecalho(base.workspace_id, list_id).oferta_id
                try:
                    depois_de = Chave(Alvo(chave[0], chave[1]), oferta, chave[2])
                except ListaRecusada as exc:
                    raise _cursor_invalido() from exc
            pagina = servico.projetar(
                base.workspace_id, list_id, limite=limite, depois_de=depois_de
            )
            vinculos = [x.vinculo for x in pagina.acionaveis]
            vinculos += pagina.nao_conferidos
            empresas = empresas_de(base, servico, map(_alvo, vinculos))
            acionaveis = [
                LeadComEntrega(
                    **_lead(x.vinculo),
                    ja_entregue=x.ja_entregue,
                    empresa=empresas[_alvo(x.vinculo)],
                )
                for x in pagina.acionaveis
            ]
            nao_conferidos = [
                LeadComEmpresa(**_lead(v), empresa=empresas[_alvo(v)])
                for v in pagina.nao_conferidos
            ]
        return PaginaDeAcionaveis(
            acionaveis=acionaveis,
            nao_conferidos=nao_conferidos,
            proxima=_cursor(
                leitura,
                None
                if pagina.proxima is None
                else (
                    pagina.proxima.alvo.tipo,
                    pagina.proxima.alvo.id,
                    pagina.proxima.escopo,
                ),
            ),
        )


def _registrar_escrita(app: FastAPI, ligada: Callable[[], Listas]) -> None:
    @app.post(
        PREFIXO,
        response_model=ListaCriada,
        responses=_erros(
            e409="Já há outra lista com este id (`lista_ja_existe`).", e422=_RECUSA
        ),
    )
    def criar_lista(pedido: PedidoDeLista) -> ListaCriada:
        base = ligada()
        with _recusas(), _pedido_recusado(), base.abrir() as servico:
            try:
                lista, criada = servico.criar_lista(
                    base.workspace_id, pedido.list_id, pedido.oferta_id, pedido.nome
                )
            except RegistroImutavel as exc:
                raise ErroDasListas(
                    409, "lista_ja_existe", "Já existe outra lista com este id."
                ) from exc
        return ListaCriada(**_lista(lista).model_dump(), criada=criada)

    def mudar(list_id: str, pedido: PedidoDeLeads, *, entrada: bool) -> LeadsAlterados:
        base = ligada()
        with (
            _recusas(ausente=_LEAD_AUSENTE),
            _pedido_recusado(),
            base.abrir() as servico,
        ):
            with _recusas(ausente=_LISTA_AUSENTE):
                servico.cabecalho(base.workspace_id, list_id)
            operar = servico.incluir_varios if entrada else servico.remover_varios
            vinculos, alterados = operar(
                base.workspace_id,
                list_id,
                _alvos(pedido.leads),
                motivo=pedido.motivo,
            )
        return LeadsAlterados(
            leads=[LeadAlterado(**_lead(v), presente=v.presente) for v in vinculos],
            alterados=alterados,
        )

    respostas = _erros(
        e404="`lista_inexistente`, `lead_inexistente` ou `vinculo_ausente`.",
        e409="O instante é anterior ao do último evento (`data_invalida`).",
        e422=_RECUSA,
    )

    @app.post(
        PREFIXO + "/{list_id}/leads", response_model=LeadsAlterados, responses=respostas
    )
    def incluir_leads(list_id: _IdDaLista, pedido: PedidoDeLeads) -> LeadsAlterados:
        return mudar(list_id, pedido, entrada=True)

    @app.post(
        PREFIXO + "/{list_id}/retiradas",
        response_model=LeadsAlterados,
        responses=respostas,
    )
    def retirar_leads(list_id: _IdDaLista, pedido: PedidoDeLeads) -> LeadsAlterados:
        return mudar(list_id, pedido, entrada=False)

    @app.post(
        PREFIXO + "/{list_id}/entregas",
        response_model=Entregas,
        responses=respostas
        | {
            409: {
                "model": RespostaDeEntregaRecusada,
                "description": "Há Lead bloqueado (`lead_bloqueado`, com `leads`) ou o instante é anterior ao do último evento (`data_invalida`). Nada é gravado.",
            }
        },
    )
    def registrar_entregas(list_id: _IdDaLista, pedido: PedidoDeEntrega) -> Entregas:
        base = ligada()
        with (
            _recusas(ausente=_LISTA_AUSENTE),
            _pedido_recusado(),
            base.abrir() as servico,
        ):
            feitas = servico.registrar_entregas(
                base.workspace_id, list_id, _alvos(pedido.leads)
            )
        return Entregas(
            entregas=[
                Entrega(
                    alvo_tipo=x.chave.alvo.tipo,
                    alvo_id=x.chave.alvo.id,
                    escopo=x.chave.escopo,
                    entregue_em=x.entregue_em,
                )
                for x in feitas
            ]
        )


def _registrar_bloqueios(
    app: FastAPI, ligada: Callable[[], Listas], empresas_de: _LerEmpresas
) -> None:
    @app.get(
        BLOQUEIOS,
        response_model=PaginaDeBloqueios,
        responses=_erros(e422=_PAGINA_RUIM),
    )
    def listar_bloqueios(
        limite: _Limite = LIMITE_PADRAO, depois: str | None = None
    ) -> PaginaDeBloqueios:
        base = ligada()
        chave = _chave_do_cursor(depois, "bloqueios", (str, str))
        with _recusas(), base.abrir() as servico:
            pagina = servico.pagina_de_bloqueios(
                base.workspace_id, limite=limite, depois_de=chave
            )
            empresas = empresas_de(base, servico, _alvos_bloqueados(pagina.itens))
            itens = [_bloqueio(x, empresas) for x in pagina.itens]
        return PaginaDeBloqueios(
            itens=itens,
            proxima=_cursor("bloqueios", pagina.proxima),
        )

    @app.post(
        BLOQUEIOS,
        response_model=BloqueioDaLista,
        responses=_erros(
            e404="A empresa ou unidade não existe (`lead_inexistente`).", e422=_RECUSA
        ),
    )
    def criar_bloqueio(pedido: PedidoDeBloqueio) -> BloqueioDaLista:
        base = ligada()
        ws = base.workspace_id
        with (
            _recusas(ausente=_LEAD_AUSENTE),
            _pedido_recusado(),
            base.abrir() as servico,
            # Uma transação só: falha em qualquer leitura não deixa o bloqueio gravado.
            servico.escrevendo(),
        ):
            alvos = (
                [(pedido.tipo.value, pedido.valor)]
                if pedido.tipo in _TIPOS_COM_EMPRESA
                else []
            )
            empresas = empresas_de(base, servico, alvos)
            novo = servico.bloquear(
                ws, pedido.tipo, pedido.valor, pedido.motivo, autor=AUTOR
            )
            return _bloqueio(servico.bloqueio(ws, novo.bloqueio_id), empresas)

    @app.post(
        BLOQUEIOS + "/{bloqueio_id}/desfazer",
        response_model=BloqueioDaLista,
        responses=_erros(
            e404="O bloqueio não existe (`bloqueio_inexistente`).",
            e409="O instante é anterior ao do bloqueio (`data_invalida`).",
            e422=_RECUSA,
        ),
    )
    def desfazer_bloqueio(
        bloqueio_id: Annotated[str, Path(pattern=_ID)],
        pedido: PedidoVazio | None = None,
    ) -> BloqueioDaLista:
        base = ligada()
        ws = base.workspace_id
        ausente = ("bloqueio_inexistente", "O bloqueio não existe.")
        with (
            _recusas(ausente=ausente),
            _pedido_recusado(),
            base.abrir() as servico,
            servico.escrevendo(),
        ):
            antes = servico.bloqueio(ws, bloqueio_id)
            empresas = empresas_de(base, servico, _alvos_bloqueados([antes]))
            servico.desfazer(ws, bloqueio_id, autor=AUTOR)
            return _bloqueio(servico.bloqueio(ws, bloqueio_id), empresas)


def registrar_listas(app: FastAPI, base: Listas | None) -> None:
    @app.exception_handler(ErroDasListas)
    async def erro_das_listas(_request: Request, exc: ErroDasListas) -> JSONResponse:
        return _resposta(exc)

    def ligada() -> Listas:
        if base is None:
            raise ErroDasListas(
                503,
                "listas_indisponiveis",
                "As listas não estão ligadas nesta instância: inicie com `raio-x web`.",
            )
        return base

    empresas_de = _leitor_de_empresas(PoliticaFrescor.ler())
    _registrar_leitura(app, ligada, empresas_de)
    _registrar_acionaveis(app, ligada, empresas_de)
    _registrar_escrita(app, ligada)
    _registrar_bloqueios(app, ligada, empresas_de)
