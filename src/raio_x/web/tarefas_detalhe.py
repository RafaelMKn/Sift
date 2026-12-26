"""tarefas_detalhe.py — Eventos, itens e duplicar de uma tarefa da web (#211, parte 3 da #40).

Rotas novas, só por acréscimo, sobre o que a execução durável (#145 a #148) já grava. Nada aqui
grava, exceto `duplicar`, que cria uma tarefa nova como um envio novo (`TarefasDuraveis.duplicar`):

- `GET /api/tarefas/{id}/eventos`: os RunEvents da execução em ordem de `sequencia`, com a `carga`
  filtrada por uma lista de permissão por tipo de evento (`CARGA_PERMITIDA`, documentada em
  `docs/engenharia/observabilidade.md`): chave fora da lista não sai;
- `GET /api/tarefas/{id}/itens`: os WorkItems da execução, em ordem de criação, sem
  `resultado_parcial`, `checkpoint`, dono nem lease;
- `POST /api/tarefas/{id}/duplicar`: 201 e a tarefa nova.

O campo `funil` de `GET /api/tarefas/{id}` mora em `TarefasDuraveis._visao`. Recusas, no padrão da
API (`{"detail": ...}`): 404 para id que não existe neste Workspace, 409 com a execução durável
desligada, 422 para parâmetro fora da faixa.
"""

from collections.abc import Mapping
from typing import Annotated, Any, Literal, Protocol

from fastapi import FastAPI, Query

from raio_x.web.tarefas_duraveis import TarefasDuraveis


class PortaDetalhe(Protocol):
    """O que as rotas de detalhe pedem às tarefas (`Tarefas`; a dependência não pode ser circular)."""

    def eventos(self, id_: str, depois: int, limite: int) -> dict[str, Any]: ...

    def itens(
        self, id_: str, estado: str | None, depois: int, limite: int
    ) -> dict[str, Any]: ...

    def duplicar(self, id_: str) -> dict[str, Any]: ...


LIMITE_PADRAO = 100
LIMITE_MAXIMO = 500
MAIOR_CURSOR = 2**63 - 1  # o maior INTEGER do SQLite: acima disso a leitura estouraria
TIPO_EXECUCAO = "investigation_run"
type EstadoDoItem = Literal[
    "pendente", "em_execucao", "concluido", "falhou", "cancelado"
]

# Chaves da `carga` de cada tipo de evento que a API pode devolver. Tudo o que não está aqui não
# sai: o banco guarda só o que o contrato de execução permite, e esta lista é a segunda trava
# (L-067). `request_id` e `rodada_id` são a correlação (observabilidade.md). Um tipo de evento que
# não está na tabela sai com a `carga` vazia. `tests/tarefas_duraveis/test_detalhe_eventos.py`
# confere esta tabela com a da documentação.
_CORRELACAO = frozenset({"request_id", "rodada_id"})
_TRANSICAO = (
    frozenset({"estado_anterior", "estado_novo", "origem", "motivo"}) | _CORRELACAO
)
_ITEM = frozenset({"work_item_id", "acao", "estado", "tentativas"}) | _CORRELACAO
CARGA_PERMITIDA: Mapping[str, frozenset[str]] = {
    "execucao_criada": frozenset({"estado_novo", "duplicada_de"}) | _CORRELACAO,
    "execucao_iniciada": _TRANSICAO,
    "execucao_pausa_pedida": _TRANSICAO,
    "execucao_pausada": _TRANSICAO,
    "execucao_cancelamento_pedido": _TRANSICAO,
    "execucao_cancelada": _TRANSICAO,
    "execucao_retomada": _TRANSICAO,
    "execucao_concluida": _TRANSICAO,
    "execucao_falhou": _TRANSICAO,
    "item_concluido": _ITEM,
    "item_falhou": _ITEM,
    "item_cancelado": _ITEM,
    "disjuntor_pista_adiada": frozenset(
        ["codigo", "adaptador", "acao", "escopo", "recurso_tipo"]
    )
    | _CORRELACAO,
    "disjuntor_fonte_trocada": frozenset(["codigo", "de", "para"]) | _CORRELACAO,
    "disjuntor_fechado": frozenset(["codigo", "adaptador"]) | _CORRELACAO,
    "disjuntor_aberto": frozenset(["codigo", "adaptador"]) | _CORRELACAO,
    "leitura_do_site": frozenset(["paginas", "bytes"]) | _CORRELACAO,
    "orquestracao_parada": frozenset(["codigo", "estado_final", "passos"])
    | _CORRELACAO,
}
_ESCALARES = (str, int, float, bool, type(None))


def carga_permitida(evento: str, carga: Mapping[str, Any]) -> dict[str, Any]:
    """A `carga` só com as chaves permitidas para o tipo do evento, e só com valores escalares."""
    permitidas = CARGA_PERMITIDA.get(evento, frozenset())
    return {
        chave: valor
        for chave, valor in carga.items()
        if chave in permitidas and isinstance(valor, _ESCALARES)
    }


def ler_eventos(
    dono: TarefasDuraveis, id_: str, depois: int, limite: int
) -> dict[str, Any]:
    """Até `limite` eventos com `sequencia` maior que `depois`, e `proximo` se há mais."""
    with dono.ler_tarefa(id_) as porta:
        # Um a mais que o pedido: é o que diz se há outra página, sem inventar uma contagem.
        linhas = porta.listar_eventos(
            dono.ws, TIPO_EXECUCAO, id_, depois_de=depois, limite=limite + 1
        )
    pagina = linhas[:limite]
    return {
        "eventos": [
            {
                "sequencia": e["sequencia"],
                "evento": e["evento"],
                "ts": e["ts"],
                "carga": carga_permitida(e["evento"], e["carga"]),
            }
            for e in pagina
        ],
        "proximo": pagina[-1]["sequencia"] if len(linhas) > limite else None,
    }


def ler_itens(
    dono: TarefasDuraveis,
    id_: str,
    estado: str | None,
    depois: int,
    limite: int,
) -> dict[str, Any]:
    """Até `limite` itens da tarefa, em ordem de criação, e `proximo` (o cursor) se há mais."""
    with dono.ler_tarefa(id_) as porta:
        linhas = porta.listar_work_items_pagina(
            dono.ws, id_, estado=estado, depois=depois, limite=limite + 1
        )
    pagina = linhas[:limite]
    return {
        "itens": [
            {
                "acao": i["acao"],
                "recurso": i["recurso"],
                "escopo": i["escopo"],
                "estado": i["estado"],
                "tentativas": i["tentativas"],
                "limite_tentativas": i["limite_tentativas"],
                "criado_em": i["criado_em"],
                "atualizado_em": i["atualizado_em"],
            }
            for i in pagina
        ],
        "proximo": pagina[-1]["posicao"] if len(linhas) > limite else None,
    }


def registrar_rotas_de_detalhe(app: FastAPI, tarefas: PortaDetalhe) -> None:
    """Eventos, itens e duplicar de uma tarefa (#211): rotas novas, por acréscimo."""

    @app.get("/api/tarefas/{id_}/eventos", response_model=None)
    def eventos_da_tarefa(
        id_: str,
        depois: Annotated[int, Query(ge=0, le=MAIOR_CURSOR)] = 0,
        limite: Annotated[int, Query(ge=1, le=LIMITE_MAXIMO)] = LIMITE_PADRAO,
    ) -> dict[str, Any]:
        return tarefas.eventos(id_, depois, limite)

    @app.get("/api/tarefas/{id_}/itens", response_model=None)
    def itens_da_tarefa(
        id_: str,
        estado: Annotated[EstadoDoItem | None, Query()] = None,
        depois: Annotated[int, Query(ge=0, le=MAIOR_CURSOR)] = 0,
        limite: Annotated[int, Query(ge=1, le=LIMITE_MAXIMO)] = LIMITE_PADRAO,
    ) -> dict[str, Any]:
        return tarefas.itens(id_, estado, depois, limite)

    @app.post("/api/tarefas/{id_}/duplicar", status_code=201, response_model=None)
    def duplicar_tarefa(id_: str) -> dict[str, Any]:
        return tarefas.duplicar(id_)
