"""app.py — API HTTP do Sift e servidor do front compilado (web/dist).

    raio-x web [--saida saida/] [--porta 8000]

Rotas (CSV de importação do portfólio e markdown são texto):
    GET  /api/status                  pasta de saída, disponibilidade de IA, lote ativo, existência de dados
                                      e, quando há rodada medida, `metricas_rodada`
    GET  /api/config/ia               configuração de IA por provedor, sem credenciais
    PUT  /api/config/ia               atualiza provedor e modelos de IA
    GET  /api/fila                    resumo com lote + lojas ordenadas (critério provisório)
    GET  /api/fila/exportar.csv        download da fila em CSV, sem contatos
    GET  /api/lojas/{id}              loja do lote ou de uma consulta avulsa (sem lote_id)
    GET  /api/lojas/{id}/markdown     conteúdo coletado (evidência bruta)
    GET  /api/lotes                   histórico de lotes e identificador do ativo
    POST /api/lotes/{lote_id}/ativar  seleciona um lote concluído como ativo
    GET  /api/portfolio               ofertas ativas (?incluir_arquivadas=true para todas)
    POST /api/portfolio               cria uma oferta
    PUT  /api/portfolio/{id}          atualiza parcialmente (inclui reativação)
    DELETE /api/portfolio/{id}        arquiva a oferta sem excluí-la
    POST /api/portfolio/importar-csv  mescla ofertas a partir do corpo cru text/csv
    GET  /api/produtos                ofertas do portfólio avaliáveis
    GET  /api/fit                     matriz loja x produto (vazia até o agente de fit gravar)
    GET  /api/tarefas                 tarefas em andamento e concluídas
    GET  /api/tarefas/{id}
    POST /api/tarefas/{id}/pausar     pausa a tarefa (cooperativo: termina o item em curso)
    POST /api/tarefas/{id}/cancelar   cancela a tarefa (cooperativo; nenhuma ação nova começa)
    POST /api/tarefas/{id}/retomar    devolve à fila a tarefa pausada
    GET  /api/tarefas/{id}/eventos    RunEvents da execução, paginados por `sequencia`
    GET  /api/tarefas/{id}/itens      WorkItems da execução, com filtro de estado e cursor
    POST /api/tarefas/{id}/duplicar   cria outra tarefa com a mesma entrada
    POST /api/tarefas/lote            cria lote do kit; {"arquivo": "data/urls_exemplo.csv"} (opcional)
    POST /api/tarefas/lote/previa     valida e mostra prévia; multipart: arquivo, coluna_url (opcional)
    POST /api/tarefas/lote/upload     cria lote; multipart: arquivo, coluna_url (opcional)
    POST /api/tarefas/consulta        {"url": "https://..."}
    GET  /api/empresas                base de empresas do Workspace, com filtros e cursor (#322)
    GET  /api/empresas/{id}           identidade, unidades, apelidos, recursos e contatos gravados
    GET  /api/empresas/{id}/dossie    afirmações, oportunidades e linha do tempo (#328)
    POST /api/empresas/{id}/oportunidades/{id}/briefing   versão nova do briefing; vem desligada
                                      (rotas em `web/empresas.py`; 503 sem `empresas=` ligada)
    GET  /api/estrategia              ICP, limiar de Fit e pesos em uso, rascunhos e quem ativou (#329)
    POST /api/estrategia/politica/rascunho|ativacao  versão nova do limiar e a troca da que está em uso
    POST /api/estrategia/icp/rascunho|ativacao       o mesmo para o ICP
    POST /api/estrategia/pesos/rascunho|ativacao     o mesmo para os pesos do ranking (#440)
    GET  /api/estrategia/politica|icp|pesos/previa   o que o rascunho mudaria, sem gravar (#440)
    POST /api/estrategia/pesos/conferencia  confere os pesos, sem gravar
                                      (rotas em `web/estrategia.py`; 503 sem `estrategia=` ligada)
    /api/listas e /api/bloqueios      listas de Leads, entrega e bloqueio de contato (#451)
                                      (rotas em `web/listas.py`; 503 sem `listas=` ligada)
    /api/confirmacoes-de-site         GET (#502), confirmar e desfazer site sem CNPJ (#372)
                                      (`web/confirmacoes.py`; 503 sem `confirmacoes=`)
    GET|POST /api/icp/historico       histórico de ganhos e perdidos; o envio é o CSV no corpo (#543)
    DELETE /api/icp/historico/{id}    apaga o histórico; GET .../teste testa uma versão do ICP
                                      (`web/historico_icp.py`; 503 sem `historico_icp=`)
    POST /api/prospeccoes             cria a ProspectingRun: congela o QueryPlan e a prévia (#154)
    GET  /api/prospeccoes/{id}        a prospecção; /previa (?tamanho=&apos=) pagina; /selecao e /duplicar (POST)
                                      (rotas em `web/prospeccoes.py`; só existem com `prospeccao=` ligada)

Fila, exportação CSV, lojas, markdown e fit aceitam ?lote_id=; sem ele, usam o ativo ou a saída raiz.
A fila não leva contatos. Com o serviço de listas ligado, contato bloqueado não sai na fila, na loja,
no markdown nem no fit (`web/lojas_contatos.py`).

As tarefas só sobrevivem ao reinício, e só podem ser pausadas, canceladas e retomadas, quando o
servidor recebe `execucao` (ligada pela `cli`): veja `raio_x.web.tarefas_duraveis`.
"""

import logging
import os
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime, UTC
from pathlib import Path, PureWindowsPath
from time import perf_counter
from typing import Annotated, Any, NotRequired, TypedDict
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, with_config

from raio_x.execucao.historico_icp_modelo import ServicoDoHistorico
from raio_x.exportar import filtrar_lojas, gerar_csv
from raio_x.guardrails_url import url_para_registro
from raio_x.lotes import (
    LIMITE_BYTES,
    LoteNaoEncontrado,
    PlanilhaLida,
    ler_csv_leads,
)
from raio_x.portfolio import ErroImportacao, Portfolio
from raio_x.provedores_ia import ConfigIA
from raio_x.observabilidade import contexto_log, ler_metricas
from raio_x.web import dados
from raio_x.web.confirmacoes import Confirmacoes, registrar_confirmacoes
from raio_x.web.empresas import registrar_empresas
from raio_x.web.empresas_leitura import BaseDeEmpresas
from raio_x.web.erros import registrar_erros
from raio_x.web.estrategia import Estrategia, registrar_estrategia
from raio_x.web.exportacoes import ExportacoesDaWeb, registrar_exportacoes
from raio_x.web.historico_icp import registrar_historico_icp
from raio_x.web.listas import Listas, registrar_listas
from raio_x.web.lojas_contatos import (
    RECUSAS,
    conteudo_sem_bloqueados,
    sem_bloqueados,
)
from raio_x.web.investigacoes import (
    FabricaDeInvestigacao,
    InvestigacoesDuraveis,
    registrar_investigacoes,
)
from raio_x.web.prospeccoes import FabricaDeProspeccao, registrar_prospeccoes
from raio_x.web.tarefas import ExecucaoDuravel, Tarefas
from raio_x.web.tarefas_detalhe import registrar_rotas_de_detalhe

_LOG = logging.getLogger("sift.web")
_CABECALHO_REQUEST_ID = "X-Request-ID"
_REQUEST_ID_VALIDO = re.compile(r"[A-Za-z0-9._-]{1,64}")
PLANILHA_PADRAO = dados.RAIZ / "data" / "urls_exemplo.csv"
DIST_PADRAO = dados.RAIZ / "web" / "dist"


class PedidoConsulta(BaseModel):
    url: str


class PedidoLote(BaseModel):
    arquivo: str | None = None


# Os limites ficam só no esquema: quem recusa é o portfólio, com a mensagem dele.
_Criterios = Annotated[
    list[str],
    Field(
        description="De 1 a 10 critérios, sem repetir.",
        json_schema_extra={"minItems": 1, "maxItems": 10},
    ),
]
_PrimeiroCriterio = Annotated[
    str,
    Field(
        description="Mantido por compatibilidade: o 1º item de `criterios`. "
        "Não envie junto com `criterios`."
    ),
]
_SegundoCriterio = Annotated[
    str,
    Field(
        description="Mantido por compatibilidade: o 2º item de `criterios`. "
        "Não envie junto com `criterios`."
    ),
]


@with_config(ConfigDict(strict=True, extra="forbid"))
class NovaOferta(TypedDict):
    """Informe `criterios` ou o par `criterio_3` e `criterio_7`, nunca os dois."""

    nome: str
    descricao: str
    criterios: NotRequired[_Criterios]
    criterio_3: NotRequired[_PrimeiroCriterio]
    criterio_7: NotRequired[_SegundoCriterio]
    categoria: NotRequired[str]
    ordem: NotRequired[int]


@with_config(ConfigDict(strict=True, extra="forbid"))
class EdicaoOferta(TypedDict, total=False):
    """`criterios` troca a lista inteira; `criterio_3` e `criterio_7`, o 1º e o 2º."""

    nome: str
    descricao: str
    criterios: _Criterios
    criterio_3: _PrimeiroCriterio
    criterio_7: _SegundoCriterio
    categoria: str
    ordem: int
    ativo: bool


@with_config(ConfigDict(strict=True, extra="forbid"))
class EdicaoConfigIA(TypedDict, total=False):
    provedor_ativo: str
    modelo_verificacao: str
    modelo_analise: str
    modelo: str
    modelos: dict[str, dict[str, str]]


def _com_par_antigo(oferta: dict[str, Any]) -> dict[str, Any]:
    """Resposta HTTP: `criterio_3` e `criterio_7` são o 1º e o 2º itens (`""` sem o 2º)."""
    primeiro, segundo = (*oferta["criterios"], "")[:2]
    return {**oferta, "criterio_3": primeiro, "criterio_7": segundo}


def _request_id(recebido: str | None) -> str:
    """Aproveita o id do cliente só se for curto e sem caracteres que sujem o log."""
    if recebido is not None and _REQUEST_ID_VALIDO.fullmatch(recebido):
        return recebido
    return uuid4().hex


def instalar_request_id(app: FastAPI) -> None:
    """`request_id` nos logs (inclusive das tarefas disparadas) e no cabeçalho `X-Request-ID`."""

    @app.middleware("http")
    async def request_id(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        identificador = _request_id(request.headers.get(_CABECALHO_REQUEST_ID))
        with contexto_log(request_id=identificador):
            inicio = perf_counter()
            resposta = await call_next(request)
            resposta.headers[_CABECALHO_REQUEST_ID] = identificador
            _LOG.info(
                "requisicao",
                extra={
                    "metodo": request.method,
                    "caminho": request.url.path,
                    "status": resposta.status_code,
                    "duracao_s": round(perf_counter() - inicio, 4),
                },
            )
        return resposta


def _ler_upload(
    arquivo: UploadFile, coluna_url: str | None
) -> tuple[str, bytes, PlanilhaLida]:
    nome = PureWindowsPath(arquivo.filename or "").name
    if Path(nome).suffix.lower() != ".csv":
        raise HTTPException(422, "Envie um arquivo com extensão .csv")
    conteudo = arquivo.file.read(LIMITE_BYTES + 1)
    return nome, conteudo, ler_csv_leads(conteudo, (coluna_url or "").strip() or None)


def _na_subida(
    tarefas: Tarefas,
    fila: InvestigacoesDuraveis,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    """A subida do app: a recuperação do ciclo roda uma vez, aqui, e nunca de novo (sem agendamento)."""

    @asynccontextmanager
    async def subida(_app: FastAPI) -> AsyncIterator[None]:
        await run_in_threadpool(tarefas.na_subida)
        fila.subir()
        try:
            yield
        finally:
            await run_in_threadpool(fila.fechar)

    return subida


def _rotas_de_controle(app: FastAPI, tarefas: Tarefas) -> None:
    """Pausar, cancelar e retomar uma tarefa (#148): rotas novas, por acréscimo."""

    @app.post("/api/tarefas/{id_}/pausar", response_model=None)
    def pausar_tarefa(id_: str) -> dict[str, Any]:
        return tarefas.pausar(id_)

    @app.post("/api/tarefas/{id_}/cancelar", response_model=None)
    def cancelar_tarefa(id_: str) -> dict[str, Any]:
        return tarefas.cancelar(id_)

    @app.post("/api/tarefas/{id_}/retomar", response_model=None)
    def retomar_tarefa(id_: str) -> dict[str, Any]:
        return tarefas.retomar(id_)


def _sem_valor_no_erro(
    resolver: Callable[[str | None], tuple[Path, dict[str, Any] | None]],
    lote_id: str | None,
) -> tuple[Path, dict[str, Any] | None]:
    """A exportação não repete no erro o valor recebido (#331)."""
    try:
        return resolver(lote_id)
    except LoteNaoEncontrado:
        raise LoteNaoEncontrado("Lote não encontrado.") from None


def criar_app(
    saida: Path | str = "saida",
    dist: Path | None = None,
    tarefas: Tarefas | None = None,
    host: str = "127.0.0.1",
    prospeccao: FabricaDeProspeccao | None = None,
    execucao: ExecucaoDuravel | None = None,
    empresas: BaseDeEmpresas | None = None,
    investigacao: FabricaDeInvestigacao | None = None,
    estrategia: Estrategia | None = None,
    listas: Listas | None = None,
    exportacoes: ExportacoesDaWeb | None = None,
    confirmacoes: Confirmacoes | None = None,
    historico_icp: ServicoDoHistorico | None = None,
) -> FastAPI:
    saida = Path(saida).resolve()
    if tarefas is None:
        tarefas = Tarefas(saida, host=host, execucao=execucao)
    fila_investigacoes = InvestigacoesDuraveis(investigacao)
    tarefas.ligar_investigacoes(fila_investigacoes)
    historico = tarefas.historico
    app = FastAPI(
        title="Sift",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        lifespan=_na_subida(tarefas, fila_investigacoes),
    )
    instalar_request_id(app)

    def _resolver_lote(
        lote_id: str | None = None,
    ) -> tuple[Path, dict[str, Any] | None]:
        lote = historico.ativo() if lote_id is None else historico.obter(lote_id)
        if lote_id is not None and lote is None:
            raise LoteNaoEncontrado(f"Lote não encontrado: {lote_id}.")
        return (saida / lote["pasta"], lote) if lote else (saida, None)

    def _fila(pasta: Path) -> list[dict[str, Any]]:
        lojas = dados.montar_fila(dados.ler_resultado(pasta))
        # A tela da fila não usa os contatos: eles não saem.
        return sem_bloqueados(listas, [x | {"contatos": None} for x in lojas])

    def _achar(
        id_: str, lote_id: str | None
    ) -> tuple[dict[str, Any], Path, list[dict[str, Any]] | None]:
        if (
            lote_id is None
            and id_ not in (".", "..")
            and not PureWindowsPath(id_).drive
            and not any(c in id_ for c in ("/", "\\", "\0"))
        ):
            pasta_c = saida / "consultas" / id_
            if pasta_c.is_dir():
                regs = dados.ler_resultado(pasta_c)
                if regs:
                    return regs[0], pasta_c, None
        pasta, _ = _resolver_lote(lote_id)
        registros = dados.ler_resultado(pasta)
        for r in registros:
            if str(r.get("id")) == id_:
                return r, pasta, registros
        raise HTTPException(404, f"Loja {id_} não encontrada")

    # As anotações de retorno não devem mudar a serialização nem o OpenAPI legado.
    @app.get("/api/lotes", response_model=None)
    def listar_lotes() -> dict[str, Any]:
        lotes = historico.listar()
        ativo = next((lote["lote_id"] for lote in lotes if lote["ativo"]), None)
        return {"ativo": ativo, "lotes": lotes}

    @app.post("/api/lotes/{lote_id}/ativar", response_model=None)
    def ativar_lote(lote_id: str) -> dict[str, Any]:
        return historico.ativar(lote_id)

    @app.get("/api/status", response_model=None)
    def status() -> dict[str, Any]:
        pasta, lote = _resolver_lote()
        metricas = ler_metricas(pasta)
        return {
            "saida": str(saida),
            "tem_dados": (pasta / "resultado.json").exists(),
            "lote_ativo": lote,
            "ia": ConfigIA(saida).status_ia(host=host),
            "planilha_padrao": PLANILHA_PADRAO.relative_to(dados.RAIZ).as_posix(),
            # Campo opcional: ausente até existir uma rodada medida (contrato legado preservado).
            **({"metricas_rodada": metricas} if metricas else {}),
        }

    @app.get("/api/config/ia", response_model=None)
    def obter_config_ia() -> dict[str, Any]:
        return ConfigIA(saida).detalhe_config(host=host)

    @app.put("/api/config/ia", response_model=None)
    def atualizar_config_ia(payload: EdicaoConfigIA) -> dict[str, Any]:
        load_dotenv()
        cfg = ConfigIA(saida)
        cfg.atualizar(**payload, host=host)
        return cfg.detalhe_config(host=host)

    registrar_erros(app, endpoint_config_ia=atualizar_config_ia)
    registrar_prospeccoes(app, prospeccao)
    registrar_investigacoes(app, fila_investigacoes, empresas)
    registrar_empresas(app, empresas)
    registrar_estrategia(app, estrategia)
    registrar_listas(app, listas)
    registrar_exportacoes(app, exportacoes)
    registrar_confirmacoes(app, confirmacoes, empresas)
    registrar_historico_icp(app, historico_icp)

    @app.get("/api/fila", response_model=None, responses=RECUSAS)
    def fila(lote_id: str | None = None) -> dict[str, Any]:
        pasta, lote = _resolver_lote(lote_id)
        lojas = _fila(pasta)
        return {"resumo": {**dados.resumo(lojas), "lote": lote}, "lojas": lojas}

    @app.get("/api/fila/exportar.csv", response_class=Response)
    def exportar_fila(
        filtro: str = "todas",
        q: str = "",
        segmento: str | None = None,
        porte: str | None = None,
        lote_id: str | None = None,
    ) -> Response:
        pasta, lote = _sem_valor_no_erro(_resolver_lote, lote_id)
        registros = dados.ler_resultado(pasta)
        # Completa os contatos legados no próprio registro, antes de ordenar a fila.
        for reg in registros:
            if reg.get("contatos") is None:
                reg["contatos"] = dados.montar_loja(reg, pasta)["contatos"]
        lojas = filtrar_lojas(
            dados.montar_fila(registros),
            filtro=filtro,
            q=q,
            segmento=segmento,
            porte=porte,
        )
        conteudo = gerar_csv(lojas)
        identificador = lote["lote_id"] if lote else "resultado"
        data_utc = datetime.now(UTC).strftime("%Y%m%d")
        return Response(
            content=conteudo.encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="sift-{identificador}-{data_utc}.csv"',
            },
        )

    @app.get("/api/lojas/{id_}", response_model=None, responses=RECUSAS)
    def loja(id_: str, lote_id: str | None = None) -> dict[str, Any]:
        reg, pasta, registros = _achar(id_, lote_id)
        detalhe = dados.montar_loja(reg, pasta)
        if registros is not None:
            detalhe["posicao"] = next(
                (
                    x["posicao"]
                    for x in dados.montar_fila(registros)
                    if x["id"] == detalhe["id"]
                ),
                None,
            )
        return sem_bloqueados(listas, [detalhe])[0]

    @app.get(
        "/api/lojas/{id_}/markdown",
        response_class=PlainTextResponse,
        response_model=None,
        responses=RECUSAS,
    )
    def markdown(id_: str, lote_id: str | None = None) -> str:
        reg, pasta, _ = _achar(id_, lote_id)
        arq: str | None = ((reg.get("coleta", reg).get("evidencia")) or {}).get(
            "arquivo"
        )
        if not arq or not (pasta / arq).exists():
            raise HTTPException(404, "Sem conteúdo coletado para esta loja")
        conteudo = (pasta / arq).read_text(encoding="utf-8")
        return conteudo_sem_bloqueados(listas, reg, conteudo, 300_000)

    @app.get("/api/portfolio", response_model=None)
    def listar_portfolio(incluir_arquivadas: bool = False) -> list[dict[str, Any]]:
        ofertas = Portfolio(saida).listar(incluir_arquivadas)
        return [_com_par_antigo(oferta) for oferta in ofertas]

    @app.post("/api/portfolio", status_code=201, response_model=None)
    def criar_oferta(p: NovaOferta) -> dict[str, Any]:
        return _com_par_antigo(Portfolio(saida).criar(**p))

    @app.put("/api/portfolio/{id}", response_model=None)
    def atualizar_oferta(id: str, p: EdicaoOferta) -> dict[str, Any]:
        return _com_par_antigo(Portfolio(saida).atualizar(id, **p))

    @app.delete("/api/portfolio/{id}", response_model=None)
    def arquivar_oferta(id: str) -> dict[str, Any]:
        return _com_par_antigo(Portfolio(saida).arquivar(id))

    def _importar_csv(texto: str) -> dict[str, int]:
        return Portfolio(saida).importar_csv(texto)

    @app.post(
        "/api/portfolio/importar-csv",
        response_model=None,
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"text/csv": {"schema": {"type": "string"}}},
            },
        },
    )
    async def importar_csv(request: Request) -> dict[str, int]:
        try:
            texto = (await request.body()).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ErroImportacao(
                [{"linha": 1, "erro": "O CSV deve ser texto UTF-8 válido."}]
            ) from exc
        return await run_in_threadpool(_importar_csv, texto)

    @app.get("/api/produtos", response_model=None)
    def produtos() -> list[dict[str, Any]]:
        return [_com_par_antigo(p) for p in Portfolio(saida).produtos_ativos()]

    @app.get("/api/fit", response_model=None, responses=RECUSAS)
    def fit(lote_id: str | None = None) -> dict[str, Any]:
        pasta, _ = _resolver_lote(lote_id)
        return dados.matriz_fit(_fila(pasta), produtos())

    @app.get("/api/tarefas", response_model=None)
    def listar_tarefas() -> list[dict[str, Any]]:
        return tarefas.listar()

    @app.get("/api/tarefas/{id_}", response_model=None)
    def obter_tarefa(id_: str) -> dict[str, Any]:
        t = tarefas.obter(id_, com_funil=True)
        if not t:
            raise HTTPException(404, "Tarefa não encontrada")
        return t

    _rotas_de_controle(app, tarefas)
    registrar_rotas_de_detalhe(app, tarefas)  # eventos, itens e duplicar (#211)

    @app.post("/api/tarefas/consulta", status_code=202, response_model=None)
    def nova_consulta(p: PedidoConsulta) -> dict[str, Any]:
        url = p.url.strip()
        if not url or len(url) > 2000:
            raise HTTPException(422, "Informe uma URL")
        return tarefas.consultar_url(url_para_registro(url))

    @app.post("/api/tarefas/lote/previa", response_model=None)
    def previa_lote(
        arquivo: UploadFile = File(...),  # noqa: B008 — File é metadado de parâmetro lido pelo FastAPI.
        coluna_url: str | None = Form(None),
    ) -> dict[str, Any]:
        nome, _, planilha = _ler_upload(arquivo, coluna_url)
        return {
            "arquivo": nome,
            "encoding": planilha.encoding,
            "delimitador": planilha.delimitador,
            "colunas": planilha.colunas,
            "coluna_url": planilha.coluna_url,
            "previa": planilha.previa,
            "total_urls": len(planilha.itens),
            "ignoradas": planilha.ignoradas,
            "ids_gerados": planilha.ids_gerados,
        }

    @app.post("/api/tarefas/lote/upload", status_code=202, response_model=None)
    def upload_lote(
        arquivo: UploadFile = File(...),  # noqa: B008 — File é metadado de parâmetro lido pelo FastAPI.
        coluna_url: str | None = Form(None),
    ) -> dict[str, Any]:
        tarefas.exigir_lote_disponivel()
        nome, conteudo, planilha = _ler_upload(arquivo, coluna_url)
        return tarefas.processar_lote(planilha, nome, conteudo)

    @app.post("/api/tarefas/lote", status_code=202, response_model=None)
    def novo_lote(p: PedidoLote) -> dict[str, Any]:
        caminho = (dados.RAIZ / p.arquivo).resolve() if p.arquivo else PLANILHA_PADRAO
        if (
            dados.RAIZ not in caminho.parents
            or caminho.suffix.lower() != ".csv"
            or not caminho.is_file()
        ):
            raise HTTPException(422, "Planilha CSV não encontrada no repositório")
        return tarefas.processar_planilha(caminho)

    dist = Path(dist or os.environ.get("RAIO_X_WEB_DIST") or DIST_PADRAO)
    if (dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{caminho:path}", include_in_schema=False)
        def spa(caminho: str) -> FileResponse:
            arq = (dist / caminho).resolve()
            if caminho and dist.resolve() in arq.parents and arq.is_file():
                return FileResponse(arq)
            return FileResponse(dist / "index.html")

    return app
