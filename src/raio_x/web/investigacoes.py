"""Confirmação, fila independente e monitor das investigações da prospecção."""

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from threading import Event, Thread
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Path, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from raio_x.erros import TransicaoInvalida
from raio_x.execucao.investigacao_modelo import (
    LIMITE_DE_DOMINIOS,
    MAIOR_LIMITE,
    ConsultaDaInvestigacao,
    ErroInvestigacao,
    InicioDaAtualizacao,
    InicioDaInvestigacao,
    Investigacao,
    InvestigacaoIndisponivel,
    OrcamentoDaInvestigacao,
    PortaInvestigacao,
    ReanaliseDaProspeccao,
    SiteInformado,
)
from raio_x.execucao.prospeccao_modelo import MAX_SELECIONADOS
from raio_x.frescor import PoliticaFrescor
from raio_x.web.confirmacoes import texto_do_dossie
from raio_x.web.empresas_leitura import BaseDeEmpresas
from raio_x.web.prospeccoes import ErroDeProspeccao
from raio_x.web.tarefas_duraveis import FabricaDePosse
from raio_x.web.tarefas_erros import AcaoRecusada

_LOG = logging.getLogger("sift.investigacao")
_ROTA = "/api/prospeccoes/{prospecting_run_id}/investigacao"
_ERROS: dict[int | str, dict[str, Any]] = {
    n: {"model": ErroDeProspeccao} for n in (404, 409, 422, 503)
}


class _Corpo(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class LimitesConfirmados(_Corpo):
    acoes: int = Field(ge=1, le=MAIOR_LIMITE)
    bytes: int = Field(ge=1, le=MAIOR_LIMITE)
    tokens: int = Field(ge=0, le=MAIOR_LIMITE)


class SitesDaEmpresa(_Corpo):
    identidade: str = Field(min_length=1, max_length=512)
    dominios: list[str] = Field(min_length=1, max_length=LIMITE_DE_DOMINIOS)


class PedidoInvestigacao(_Corpo):
    confirmacao_orcamento: LimitesConfirmados
    sites: list[SitesDaEmpresa] = Field(max_length=MAX_SELECIONADOS)


class PedidoAtualizacao(_Corpo):
    investigation_run_id: str = Field(min_length=1, max_length=200, pattern=r"^\S+$")
    confirmacao_orcamento: LimitesConfirmados


class TokensConfirmados(_Corpo):
    tokens: int = Field(ge=0, le=MAIOR_LIMITE)


class PedidoReanalise(_Corpo):
    confirmacao_orcamento: TokensConfirmados


class _Medida(BaseModel):
    limite: int
    gasto: int
    gasto_desta: int
    reservado: int
    restante: int


class _Saldo(BaseModel):
    acoes: _Medida
    tokens: _Medida
    bytes: _Medida
    ms: None
    fechado: bool


class _Candidato(BaseModel):
    identidade: str
    nome: str | None
    uf: str | None
    municipio: str | None


class _Meta(BaseModel):
    campos: list[str]
    atingida: bool | None


class _Parada(BaseModel):
    codigo: str
    natureza: str


class _PassoDaAnalise(BaseModel):
    passo: str
    estado: str
    codigo: str | None


class _OfertaDaAnalise(BaseModel):
    oferta_id: str
    estado: str
    motivos: list[str]
    codigo_da_ia: str | None


class _Analise(BaseModel):
    """A análise da investigação concluída (#414): só estados e códigos fixos."""

    investigation_run_id: str
    estado: str
    situacao_do_alvo: Literal["resolvido", "ambiguo"] | None
    situacao_do_site: str | None
    passos: list[_PassoDaAnalise]
    ofertas: list[_OfertaDaAnalise]


class _Gate(BaseModel):
    gate: str
    resultado: str
    codigo: str
    acao: Literal["informar_site", "atualizar", "ativar_icp"] | None
    # Só o gate `identidade`, quando a rota de confirmar aceitaria o pedido (#372).
    acao_adicional: Literal["confirmar_site"] | None = None


class _Posicao(BaseModel):
    posicao: int | None
    nota: str | None


class _OfertaQualificada(BaseModel):
    oferta_id: str
    estado: str
    motivos_de_stale: list[str]
    gates: list[_Gate]
    ranking: _Posicao | None


class _Versoes(BaseModel):
    icp: int | None
    politica: int | None
    ranking: int | None


class _Confirmacao(BaseModel):
    """A confirmação vigente do site (#372): a tela não pode dizer que o CNPJ foi achado."""

    id: str
    confirmado_por: str
    motivo: str
    em: str
    trecho: str
    dominio: str


class _Qualificacao(BaseModel):
    """Qualificação e ranking do alvo (#327) e a confirmação do site (#372)."""

    icp_ativo: bool
    versoes: _Versoes
    ofertas: list[_OfertaQualificada]
    confirmacao: _Confirmacao | None = None


class _ResumoDaMeta(BaseModel):
    meta: int
    unidades_acionaveis: int
    leads_acionaveis: int
    atingida: bool


class _Monitor(BaseModel):
    candidato: _Candidato
    aguardando: Literal["site", "confirmacao"] | None
    meta: _Meta
    orcamento: _Saldo | None
    parada: _Parada | None
    analise: _Analise | None
    qualificacao: _Qualificacao | None
    meta_atingida: bool = False


class _Resumo(BaseModel):
    id: str
    tipo: Literal["investigacao"]
    tipo_origem: Literal["prospeccao"]
    investigation_run_id: str
    prospecting_run_id: str
    estado_execucao: str
    criada_em: str | None
    iniciada_em: str | None
    terminada_em: str | None
    investigacao: _Monitor


class ListaDeInvestigacoes(BaseModel):
    itens: list[_Resumo]
    proximo: str | None
    total: int
    resumo_da_meta: _ResumoDaMeta | None


def _resumo(i: Investigacao) -> dict[str, Any]:
    return {
        "id": i.investigation_run_id,
        "tipo": "investigacao",
        "tipo_origem": "prospeccao",
        "estado_execucao": i.estado,
        "investigation_run_id": i.investigation_run_id,
        "prospecting_run_id": i.prospecting_run_id,
        "criada_em": i.criada_em,
        "iniciada_em": i.iniciada_em,
        "terminada_em": i.terminada_em,
        "investigacao": i.como_dict(),
    }


@dataclass(frozen=True, slots=True)
class FabricaDeInvestigacao:
    abrir: Callable[[], AbstractContextManager[PortaInvestigacao]]
    posse_de: FabricaDePosse
    ativa: bool


class InvestigacoesDuraveis:
    """Um consumidor por servidor. Convites acumulados viram uma única releitura da fila."""

    def __init__(self, fabrica: FabricaDeInvestigacao | None) -> None:
        self.fabrica = fabrica
        # O dossiê, para a regra do texto livre na confirmação de site; sem ele, sai oculto.
        self.empresas: BaseDeEmpresas | None = None
        self._acordar = Event()
        self._fim = Event()
        self._thread: Thread | None = None

    def resumo(self, i: Investigacao, *, na_lista: bool = False) -> dict[str, Any]:
        """`_resumo`, com o nome e o motivo da confirmação pela regra do dossiê (#499).

        Na lista os dois saem ocultos, sem ler o dossiê: a regra lê o banco por Company, e as
        consultas da lista não crescem com os alvos (#471). O detalhe traz os dois."""
        resumo = _resumo(i)
        qualificacao = resumo["investigacao"]["qualificacao"]
        if qualificacao and "confirmacao" in qualificacao:
            lida = dict(qualificacao["confirmacao"])
            company_id = lida.pop("company_id", None)
            base = None if na_lista else self.empresas
            texto = texto_do_dossie(base, company_id, PoliticaFrescor.ler())
            lida["confirmado_por"] = texto(lida["confirmado_por"])
            lida["motivo"] = texto(lida["motivo"])
            qualificacao["confirmacao"] = lida
        return resumo

    def abrir(self) -> AbstractContextManager[PortaInvestigacao]:
        if self.fabrica is None:
            raise InvestigacaoIndisponivel
        return self.fabrica.abrir()

    def subir(self) -> None:
        if self.fabrica and self.fabrica.ativa:
            self._fim.clear()
            self._thread = Thread(target=self._rodar, name="sift-investigacoes")
            self._thread.start()
        elif self.fabrica:
            self._retomar_uma_vez()

    def _retomar_uma_vez(self) -> None:
        """Sem leitura de sites, uma passada na subida: `proxima` só retoma o descarte (#562)."""
        try:
            with self.abrir() as porta:
                porta.proxima()
        except Exception as erro:  # noqa: BLE001 — a subida segue, sem expor a causa.
            _LOG.warning(
                "descarte_por_exclusao_pendente",
                extra={"tipo_erro": type(erro).__name__},
            )

    def fechar(self) -> None:
        self._fim.set()
        self.acordar()
        if self._thread:
            self._thread.join()

    def acordar(self) -> None:
        self._acordar.set()

    def _rodar(self) -> None:
        while not self._fim.is_set():
            self._acordar.clear()
            try:
                with self.abrir() as porta:
                    while (
                        not self._fim.is_set() and (run := porta.proxima()) is not None
                    ):
                        porta.executar(run)
            except Exception:  # noqa: BLE001 — fronteira da thread, preservar a fila sem expor a causa.
                _LOG.error("investigacao_interrompida")
            if not self._fim.is_set():
                self._acordar.wait(30)

    def tarefa(self, run: str, pedido: str | None = None) -> dict[str, Any] | None:
        if not self.fabrica:
            return None
        with self.abrir() as porta:
            atual = porta.ler(run)
            if atual is None:
                return None
            if pedido:
                try:
                    atual = {
                        "pausar": porta.pausar,
                        "cancelar": porta.cancelar,
                        "retomar": porta.retomar,
                    }[pedido](run)
                except TransicaoInvalida:
                    raise AcaoRecusada(
                        "A investigação não aceita esse pedido no estado atual."
                    ) from None
                self.acordar()
            return self.resumo(atual)


def registrar_investigacoes(
    app: FastAPI,
    fila: InvestigacoesDuraveis,
    empresas: BaseDeEmpresas | None = None,
) -> None:
    fila.empresas = empresas

    @app.exception_handler(ErroInvestigacao)
    async def erro(_pedido: Request, exc: ErroInvestigacao) -> JSONResponse:
        status = {
            "prospeccao_nao_selecionada": 409,
            "orcamento_ja_confirmado": 409,
            "investigacao_ja_iniciada": 409,
            "investigacao_indisponivel": 503,
            "investigacao_inexistente": 404,
            "conflito_atualizacao": 409,
        }.get(exc.codigo, 422)
        return JSONResponse(
            {"detail": {"codigo": exc.codigo, "mensagem": exc.mensagem}},
            status_code=status,
        )

    @app.get(_ROTA, responses=_ERROS)
    def consultar_investigacao(
        prospecting_run_id: Annotated[str, Path(max_length=200)],
    ) -> ConsultaDaInvestigacao:
        with fila.abrir() as porta:
            return porta.consultar(prospecting_run_id)

    @app.post(
        _ROTA,
        status_code=201,
        responses={**_ERROS, 200: {"model": InicioDaInvestigacao}},
    )
    def iniciar_investigacao(
        prospecting_run_id: str, pedido: PedidoInvestigacao, response: Response
    ) -> InicioDaInvestigacao:
        limites = OrcamentoDaInvestigacao(**pedido.confirmacao_orcamento.model_dump())
        sites = [SiteInformado(s.identidade, tuple(s.dominios)) for s in pedido.sites]
        with fila.abrir() as porta:
            inicio = porta.iniciar(prospecting_run_id, orcamento=limites, sites=sites)
        response.status_code = 201 if inicio.criada else 200
        fila.acordar()
        return inicio

    @app.post(
        "/api/prospeccoes/{prospecting_run_id}/atualizacao",
        status_code=201,
        responses={**_ERROS, 200: {"model": InicioDaAtualizacao}},
    )
    def atualizar_investigacao(
        prospecting_run_id: Annotated[str, Path(max_length=200)],
        pedido: PedidoAtualizacao,
        response: Response,
    ) -> InicioDaAtualizacao:
        limites = OrcamentoDaInvestigacao(**pedido.confirmacao_orcamento.model_dump())
        with fila.abrir() as porta:
            inicio = porta.atualizar(
                prospecting_run_id, pedido.investigation_run_id, orcamento=limites
            )
        response.status_code = 201 if inicio.criada else 200
        if inicio.criada:
            fila.acordar()
        return inicio

    @app.post(
        "/api/prospeccoes/{prospecting_run_id}/reanalise",
        status_code=201,
        responses={**_ERROS, 200: {"model": ReanaliseDaProspeccao}},
    )
    def reanalisar_prospeccao(
        prospecting_run_id: Annotated[str, Path(max_length=200)],
        pedido: PedidoReanalise,
        response: Response,
    ) -> ReanaliseDaProspeccao:
        with fila.abrir() as porta:
            feito = porta.reanalisar(
                prospecting_run_id, tokens=pedido.confirmacao_orcamento.tokens
            )
        response.status_code = 201 if feito.criada else 200
        if feito.criada:
            fila.acordar()
        return feito

    @app.get(
        "/api/prospeccoes/{prospecting_run_id}/investigacoes",
        responses=_ERROS,
        response_model=ListaDeInvestigacoes,
        # Campo opcional ausente fica ausente, como em `/api/tarefas/<id>` (#372).
        response_model_exclude_unset=True,
    )
    def listar_investigacoes(
        prospecting_run_id: str,
        depois: str | None = None,
        limite: Annotated[int, Query(ge=1, le=1000)] = 100,
    ) -> dict[str, Any]:
        with fila.abrir() as porta:
            pagina = porta.listar(prospecting_run_id, depois=depois, limite=limite)
        return {
            "itens": [fila.resumo(i, na_lista=True) for i in pagina.itens],
            "proximo": pagina.proximo,
            "total": pagina.total,
            "resumo_da_meta": None
            if pagina.resumo_da_meta is None
            else pagina.resumo_da_meta.como_dict(),
        }
