"""Grafo de pistas persistido e ligado aos WorkItems (#152, parte 3 da #37).

Camada de Aplicação. Recebe o `Roteamento` do roteador (`raio_x.pistas`, que não muda) e o grava na
migração 0005: nós e arestas com origem e evidência por aresta, cada Action aprovada ligada ao
WorkItem dela (pela fila da #146, com a mesma chave de idempotência `(acao, recurso, escopo)` da
ADR 0010) e um RunEvent (#147) para cada pista aceita, descartada e negada. O adaptador SQLite fica em
`raio_x.db` e não é importado aqui; o contrato está em `docs/engenharia/grafo-de-pistas.md`.

Regras que o serviço garante:

- **Reprocessar não duplica.** Cada gravação é `ON CONFLICT DO NOTHING` e só quem criou a linha
  registra o evento dela: gravar o mesmo retrato (ou um retrato maior da mesma investigação) outra
  vez, no mesmo processo ou em outro sobre o mesmo arquivo, não cria nó, aresta, WorkItem nem evento.
- **Decisão e efeito sob a mesma transação.** O grafo, os WorkItems, as ligações e os RunEvents
  confirmam juntos ou nenhum confirma (`BEGIN IMMEDIATE`). Uma recusa (execução inexistente ou
  terminada, retrato incoerente, ação ligada a outro adaptador) não grava nada, nem evento.
- **Posse ligada ao Workspace.** O serviço é de um Workspace; toda leitura e toda gravação o levam, e
  a execução de outro Workspace é `ReferenciaInexistente`. As chaves do banco começam por
  `workspace_id` e `investigation_run_id`.
- **Diagnóstico seguro.** O RunEvent e o registro de descarte levam só ids, nomes de ação, códigos
  de vocabulário fechado, contadores e o SHA-256 do recurso; nunca o recurso, a URL, o texto livre de
  um avaliador nem conteúdo de página. Nenhuma mensagem de erro repete um valor recebido.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from raio_x.empresas import validar_workspace
from raio_x.erros import (
    ErroSift,
    ErroPersistencia,
    ExecucaoInvalida,
    ReferenciaInexistente,
)
from raio_x.execucao.ciclo import ArmazenamentoCiclo
from raio_x.execucao.eventos import Eventos, agora_utc, instante_iso, novo_id
from raio_x.execucao.fila import (
    EXECUCAO_SEM_ITEM_NOVO,
    LIMITE_TENTATIVAS_PADRAO,
    ArmazenamentoFila,
    Fila,
)
from raio_x.execucao.modelo import WorkItem
from raio_x.pistas import (
    Action,
    Descarte,
    Edge,
    EvidenciaRef,
    Motivo,
    MotivoNegacao,
    Node,
    Origem,
    Relacao,
    Roteamento,
)

__all__ = [
    "NEGACAO_NAO_CLASSIFICADA",
    "EVENTOS_DO_GRAFO",
    "EVENTO_ACEITA",
    "EVENTO_ATUALIZADO",
    "EVENTO_DESCARTADA",
    "EVENTO_NEGADA",
    "AcaoGravada",
    "ArmazenamentoGrafo",
    "DescarteGravado",
    "GrafoGravado",
    "PortaExecucaoDoGrafo",
    "ResultadoGravacao",
    "ServicoGrafo",
    "recurso_do_item",
    "sha256_do_recurso",
]

TIPO_EXECUCAO = "investigation_run"
EVENTO_ACEITA = "pista_aceita"
EVENTO_DESCARTADA = "pista_descartada"
EVENTO_NEGADA = "pista_negada"
EVENTO_ATUALIZADO = "grafo_atualizado"
EVENTOS_DO_GRAFO = (EVENTO_ACEITA, EVENTO_DESCARTADA, EVENTO_NEGADA, EVENTO_ATUALIZADO)
# O código gravado para uma negação cujo motivo não é um `MotivoNegacao`: o texto livre de um
# avaliador nunca vai para o banco, para o evento nem para o log.
NEGACAO_NAO_CLASSIFICADA = "negacao_nao_classificada"
_CODIGOS_DE_NEGACAO = frozenset(m.value for m in MotivoNegacao)
_LIMITE_VALOR = 2048
_LIMITE_FONTE = 200
_LIMITE_EVIDENCIA = 200
_LIMITE_IDENTIDADES = 4096


class PortaExecucaoDoGrafo(ArmazenamentoFila, ArmazenamentoCiclo, Protocol):
    """A porta de execução que o serviço usa: a fila (#146) e a transação com os eventos (#147)."""


class ArmazenamentoGrafo(Protocol):
    """A porta de persistência do grafo (o adaptador SQLite, `GrafoSqlite`). Toda operação leva o Workspace."""

    def gravar_nos(
        self,
        workspace_id: str,
        investigation_run_id: str,
        nos: Sequence[tuple[str, str]],
        *,
        em: str,
    ) -> int: ...

    def listar_nos(
        self, workspace_id: str, investigation_run_id: str
    ) -> list[tuple[str, str]]: ...

    def gravar_arestas(
        self,
        workspace_id: str,
        investigation_run_id: str,
        arestas: Sequence[dict[str, Any]],
        *,
        em: str,
    ) -> int: ...

    def listar_arestas(
        self, workspace_id: str, investigation_run_id: str
    ) -> list[dict[str, Any]]: ...

    def vincular_acao(
        self,
        workspace_id: str,
        investigation_run_id: str,
        *,
        acao: str,
        recurso_tipo: str,
        recurso_valor: str,
        escopo: str,
        adaptador: str,
        work_item_id: str,
        em: str,
    ) -> bool: ...

    def listar_acoes(
        self, workspace_id: str, investigation_run_id: str
    ) -> list[dict[str, Any]]: ...

    def registrar_descarte(
        self,
        workspace_id: str,
        investigation_run_id: str,
        *,
        decisao: str,
        codigo: str,
        recurso_tipo: str,
        recurso_sha256: str,
        em: str,
    ) -> bool: ...

    def listar_descartes(
        self, workspace_id: str, investigation_run_id: str
    ) -> list[dict[str, Any]]: ...


@dataclass(frozen=True, slots=True)
class AcaoGravada:
    """Uma Action aprovada e o WorkItem ligado a ela."""

    acao: Action
    work_item_id: str


@dataclass(frozen=True, slots=True)
class DescarteGravado:
    """Uma decisão distinta de descarte (`descartada`) ou de negação (`negada`): só código e hash."""

    decisao: str
    codigo: str
    recurso_tipo: str
    recurso_sha256: str


@dataclass(frozen=True, slots=True)
class GrafoGravado:
    """O grafo de uma investigação como está no banco, em ordem natural (a mesma do `Roteamento`)."""

    nos: tuple[Node, ...]
    arestas: tuple[Edge, ...]
    acoes: tuple[AcaoGravada, ...]
    descartes: tuple[DescarteGravado, ...]


@dataclass(frozen=True, slots=True)
class ResultadoGravacao:
    """O que esta gravação criou de novo. Tudo zero quer dizer que o retrato já estava gravado."""

    nos_novos: int
    arestas_novas: int
    acoes_novas: int
    itens_novos: int
    descartadas_novas: int
    negadas_novas: int
    itens: tuple[WorkItem, ...]

    @property
    def alterou(self) -> bool:
        return any(
            (
                self.nos_novos,
                self.arestas_novas,
                self.acoes_novas,
                self.itens_novos,
                self.descartadas_novas,
                self.negadas_novas,
            )
        )


def recurso_do_item(no: Node) -> str:
    """O texto do recurso no WorkItem (`tipo:valor`). Junto de `acao` e `escopo`, é a chave de idempotência."""
    return f"{no.tipo}:{no.valor}"


def sha256_do_recurso(no: Node) -> str:
    """O hash do recurso que vai para o RunEvent e para o registro de descarte no lugar do recurso."""
    return hashlib.sha256(recurso_do_item(no).encode("utf-8")).hexdigest()


def _texto(valor: object, campo: str) -> str:
    if not isinstance(valor, str) or not valor:
        raise ExecucaoInvalida(f"O campo {campo} é obrigatório e não pode ser vazio.")
    return valor


def _chave_do_no(no: Node) -> tuple[str, str]:
    return (no.tipo, no.valor)


@dataclass(frozen=True, slots=True)
class _Plano:
    """O retrato já validado e convertido em linhas, sem tocar no banco."""

    nos: tuple[tuple[str, str], ...]
    arestas: tuple[dict[str, Any], ...]
    acoes: tuple[Action, ...]
    descartes: tuple[
        tuple[str, str, Node], ...
    ]  # (decisao, codigo, recurso), um por ocorrência


def _incoerente() -> ExecucaoInvalida:
    return ExecucaoInvalida(
        "O roteamento é incoerente com as regras do grafo; nada foi gravado."
    )


def _linha_da_aresta(aresta: Edge) -> dict[str, Any]:
    identidades = list(aresta.identidades)
    evidencia = aresta.evidencia.evidence_id
    fonte = aresta.origem.fonte
    if (
        len(evidencia) > _LIMITE_EVIDENCIA
        or len(fonte) > _LIMITE_FONTE
        or len(json.dumps(identidades, ensure_ascii=False, separators=(",", ":")))
        > _LIMITE_IDENTIDADES
    ):
        raise ExecucaoInvalida("Uma aresta passa do tamanho máximo; nada foi gravado.")
    return {
        "relacao": aresta.relacao.value,
        "de_tipo": aresta.de.tipo,
        "de_valor": aresta.de.valor,
        "para_tipo": aresta.para.tipo,
        "para_valor": aresta.para.valor,
        "origem_adaptador": aresta.origem.adaptador,
        "origem_fonte": fonte,
        "origem_recurso_tipo": aresta.origem.recurso.tipo,
        "origem_recurso_valor": aresta.origem.recurso.valor,
        "evidence_id": evidencia,
        "escopo": aresta.escopo,
        "identidades": identidades,
    }


def _validar_retrato(roteamento: object) -> tuple[Roteamento, set[tuple[str, str]]]:
    """O que o serviço aceita gravar: um `Roteamento` cujas pontas, origens e Actions citam nós dele."""
    if not isinstance(roteamento, Roteamento):
        raise ExecucaoInvalida("O roteamento deve ser o que o roteador devolveu.")
    if not all(isinstance(n, Node) for n in roteamento.nos):
        raise _incoerente()
    nos = {_chave_do_no(n) for n in roteamento.nos}
    if any(len(valor) > _LIMITE_VALOR for _, valor in nos):
        raise ExecucaoInvalida("Um nó passa do tamanho máximo; nada foi gravado.")
    if not all(isinstance(a, Edge) for a in roteamento.arestas) or not all(
        isinstance(a, Action) for a in roteamento.acoes
    ):
        raise _incoerente()
    for aresta in roteamento.arestas:
        pontas = (aresta.de, aresta.para, aresta.origem.recurso)
        if any(_chave_do_no(p) not in nos for p in pontas):
            raise _incoerente()
    if any(_chave_do_no(a.recurso) not in nos for a in roteamento.acoes):
        raise _incoerente()
    return roteamento, nos


def _decisoes(roteamento: Roteamento) -> tuple[tuple[str, str, Node], ...]:
    """Cada descarte como `(decisao, codigo, recurso)`: a negação da política é `negada`, o resto `descartada`."""
    decisoes: list[tuple[str, str, Node]] = []
    for d in roteamento.descartes:
        if not isinstance(d, Descarte) or not isinstance(d.recurso, Node):
            raise _incoerente()
        if d.motivo is Motivo.POLITICA_NEGADA:
            codigo = (
                d.detalhe
                if d.detalhe in _CODIGOS_DE_NEGACAO
                else NEGACAO_NAO_CLASSIFICADA
            )
            decisoes.append(("negada", codigo, d.recurso))
        else:
            decisoes.append(("descartada", Motivo(d.motivo).value, d.recurso))
    return tuple(decisoes)


def _planejar(roteamento: object) -> _Plano:
    retrato, nos = _validar_retrato(roteamento)
    return _Plano(
        nos=tuple(sorted(nos)),
        arestas=tuple(_linha_da_aresta(a) for a in retrato.arestas),
        acoes=tuple(retrato.acoes),
        descartes=_decisoes(retrato),
    )


class ServicoGrafo:
    """O grafo de pistas de um Workspace."""

    def __init__(
        self,
        *,
        workspace_id: str,
        execucao: PortaExecucaoDoGrafo,
        grafo: ArmazenamentoGrafo,
        agora: Callable[[], datetime] = agora_utc,
        gerar_id: Callable[[], str] = novo_id,
        gerar_id_item: Callable[[], str] | None = None,
    ) -> None:
        self._ws = validar_workspace(workspace_id)
        self._exe = execucao
        self._grafo = grafo
        self._agora = agora
        self._eventos = Eventos(execucao, agora=agora, gerar_id=gerar_id)
        self._fila = Fila(execucao, self._ws, relogio=agora, gerar_id=gerar_id_item)

    # ------------------------------------------------------------------ gravar
    def gravar(
        self,
        investigation_run_id: str,
        roteamento: Roteamento,
        *,
        limite_tentativas: int = LIMITE_TENTATIVAS_PADRAO,
    ) -> ResultadoGravacao:
        """Grava o retrato da investigação e devolve o que ele criou de novo.

        `roteamento` é o que `Roteador.executar` ou `Roteador.instantaneo` devolve; um retrato maior
        da mesma investigação só acrescenta. Cada Action aprovada vira um WorkItem pela fila, com
        `limite_tentativas`, e fica ligada a ele. Na execução que terminou ou está cancelando só se
        repete o que já está gravado: o que seria novo é `ExecucaoInvalida` e nada é gravado.
        """
        run = _texto(investigation_run_id, "investigation_run_id")
        plano = _planejar(roteamento)
        em = instante_iso(self._agora())
        with self._eventos.transacao():  # decisão e efeito sob a mesma trava de escrita
            execucao = self._exe.obter_execucao(self._ws, run)
            if execucao is None:
                raise ReferenciaInexistente(
                    "A execução não existe neste Workspace; nada foi gravado."
                )
            nos_novos = self._grafo.gravar_nos(self._ws, run, plano.nos, em=em)
            arestas_novas = self._grafo.gravar_arestas(
                self._ws, run, plano.arestas, em=em
            )
            itens: list[WorkItem] = []
            aceitas: list[tuple[Action, WorkItem, bool]] = []
            for acao in plano.acoes:
                item, criado = self._fila.enfileirar(
                    run,
                    acao.acao,
                    recurso_do_item(acao.recurso),
                    acao.escopo,
                    limite_tentativas=limite_tentativas,
                )
                itens.append(item)
                ligou = self._grafo.vincular_acao(
                    self._ws,
                    run,
                    acao=acao.acao,
                    recurso_tipo=acao.recurso.tipo,
                    recurso_valor=acao.recurso.valor,
                    escopo=acao.escopo,
                    adaptador=acao.adaptador,
                    work_item_id=item.work_item_id,
                    em=em,
                )
                if ligou:
                    aceitas.append((acao, item, criado))
            ocorrencias = Counter(
                (d, c, r.tipo, sha256_do_recurso(r)) for d, c, r in plano.descartes
            )
            novas_decisoes = [
                (chave, quantas)
                for chave, quantas in sorted(ocorrencias.items())
                if self._grafo.registrar_descarte(
                    self._ws,
                    run,
                    decisao=chave[0],
                    codigo=chave[1],
                    recurso_tipo=chave[2],
                    recurso_sha256=chave[3],
                    em=em,
                )
            ]
            resultado = ResultadoGravacao(
                nos_novos=nos_novos,
                arestas_novas=arestas_novas,
                acoes_novas=len(aceitas),
                itens_novos=sum(1 for _, _, criado in aceitas if criado),
                descartadas_novas=sum(
                    1 for c, _ in novas_decisoes if c[0] == "descartada"
                ),
                negadas_novas=sum(1 for c, _ in novas_decisoes if c[0] == "negada"),
                itens=tuple(itens),
            )
            if resultado.alterou and execucao["estado"] in EXECUCAO_SEM_ITEM_NOVO:
                raise ExecucaoInvalida(
                    "A execução terminou ou está sendo cancelada; nada novo entra no grafo."
                )
            self._registrar(run, plano, aceitas, novas_decisoes, ocorrencias, resultado)
            return resultado

    def _registrar(
        self,
        run: str,
        plano: _Plano,
        aceitas: list[tuple[Action, WorkItem, bool]],
        novas: list[tuple[tuple[str, str, str, str], int]],
        ocorrencias: Counter[tuple[str, str, str, str]],
        resultado: ResultadoGravacao,
    ) -> None:
        """Um RunEvent por decisão nova e um resumo; cada um só com ids, códigos, contadores e hash."""
        for acao, item, criado in aceitas:
            self._eventos.registrar(
                self._ws,
                run,
                EVENTO_ACEITA,
                {
                    "work_item_id": item.work_item_id,
                    "acao": acao.acao,
                    "adaptador": acao.adaptador,
                    "escopo": acao.escopo,
                    "recurso_tipo": acao.recurso.tipo,
                    "recurso_sha256": sha256_do_recurso(acao.recurso),
                    "item_criado": criado,
                },
            )
        for (decisao, codigo, tipo, sha), _ in novas:
            self._eventos.registrar(
                self._ws,
                run,
                EVENTO_NEGADA if decisao == "negada" else EVENTO_DESCARTADA,
                {
                    "codigo": codigo,
                    "recurso_tipo": tipo,
                    "recurso_sha256": sha,
                    "ocorrencias": ocorrencias[(decisao, codigo, tipo, sha)],
                },
            )
        if resultado.alterou:
            self._eventos.registrar(
                self._ws,
                run,
                EVENTO_ATUALIZADO,
                {
                    "nos_novos": resultado.nos_novos,
                    "arestas_novas": resultado.arestas_novas,
                    "acoes_novas": resultado.acoes_novas,
                    "itens_novos": resultado.itens_novos,
                    "descartadas_novas": resultado.descartadas_novas,
                    "negadas_novas": resultado.negadas_novas,
                    "total_nos": len(plano.nos),
                    "total_arestas": len(plano.arestas),
                },
            )

    # ------------------------------------------------------------------ ler
    def ler(self, investigation_run_id: str) -> GrafoGravado:
        """O grafo gravado da execução. Execução que não existe neste Workspace é `ReferenciaInexistente`.

        As arestas e as ações são lidas antes dos nós: o grafo só se acrescenta e a gravação põe os
        nós antes de tudo o que aponta para eles, então o que foi lido nunca cita um nó que falta.
        """
        run = _texto(investigation_run_id, "investigation_run_id")
        if self._exe.obter_execucao(self._ws, run) is None:
            raise ReferenciaInexistente("A execução não existe neste Workspace.")
        arestas = self._grafo.listar_arestas(self._ws, run)
        acoes = self._grafo.listar_acoes(self._ws, run)
        descartes = self._grafo.listar_descartes(self._ws, run)
        nos = self._grafo.listar_nos(self._ws, run)
        try:
            return GrafoGravado(
                nos=tuple(sorted(Node(tipo, valor) for tipo, valor in nos)),
                arestas=tuple(sorted(_aresta(linha) for linha in arestas)),
                acoes=tuple(
                    sorted(
                        (
                            AcaoGravada(
                                Action(
                                    a["acao"],
                                    Node(a["recurso_tipo"], a["recurso_valor"]),
                                    a["escopo"],
                                    a["adaptador"],
                                ),
                                a["work_item_id"],
                            )
                            for a in acoes
                        ),
                        key=lambda g: (g.acao.acao, g.acao.recurso, g.acao.escopo),
                    )
                ),
                descartes=tuple(
                    DescarteGravado(
                        d["decisao"],
                        d["codigo"],
                        d["recurso_tipo"],
                        d["recurso_sha256"],
                    )
                    for d in descartes
                ),
            )
        except ErroSift as erro:
            raise ErroPersistencia(
                "O grafo gravado não é válido para as regras atuais."
            ) from erro


def _aresta(linha: Mapping[str, Any]) -> Edge:
    return Edge(
        Relacao(linha["relacao"]),
        Node(linha["de_tipo"], linha["de_valor"]),
        Node(linha["para_tipo"], linha["para_valor"]),
        Origem(
            linha["origem_adaptador"],
            linha["origem_fonte"],
            Node(linha["origem_recurso_tipo"], linha["origem_recurso_valor"]),
        ),
        EvidenciaRef(linha["evidence_id"]),
        tuple(linha["identidades"]),
        linha["escopo"],
    )
