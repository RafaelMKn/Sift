"""Rotas da estratégia (#329, #440): ICP, limiar de Fit e pesos do ranking.

    GET  /api/estrategia                    o que está em uso, os rascunhos e quem ativou
    POST /api/estrategia/politica/rascunho  grava uma versão nova do limiar, sem pô-la em uso
    POST /api/estrategia/politica/ativacao  põe uma versão em uso, com o nome de quem confirmou
    POST /api/estrategia/icp/rascunho       o mesmo para o ICP, com os critérios conferidos
    POST /api/estrategia/icp/ativacao
    POST /api/estrategia/pesos/conferencia  confere os pesos, sem gravar
    POST /api/estrategia/pesos/rascunho     grava uma versão nova dos pesos, sem pô-la em uso
    POST /api/estrategia/pesos/ativacao     põe uma versão em uso; o autor é fixo (`AUTOR_DOS_PESOS`)
    GET  /api/estrategia/{politica,icp,pesos}/previa?versao=N  o que o rascunho mudaria, sem gravar

As versões são imutáveis: não há rota que edite uma. O Workspace é do servidor (`Estrategia`, ligada
pela `cli`), nunca do pedido. A versão e o registro de quem ativou são do serviço da qualificação
(`docs/engenharia/qualificacao.md`);
os pesos são do serviço do ranking (`docs/engenharia/ranking.md`). A forma do critério é a de `criterios_icp.ler`, a mesma dos gates.
Erro sai como `{"detail": {"codigo", "mensagem"}}`, sem repetir valores do pedido. Na recusa de um
critério, `detail.campo` diz a lista (`obrigatorios`, `impeditivos` ou `opcionais`).
"""

import json
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import Lock
from typing import Any, Literal, Protocol

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from raio_x.empresas import Alvo
from raio_x.erros import BancoOcupado, ErroPersistencia, ErroSift
from raio_x.execucao import criterios_icp
from raio_x.frescor import PoliticaFrescor
from raio_x.listas.armazenamento import ArmazenamentoListas
from raio_x.listas.servico import ListasGravadas
from raio_x.observacoes import Linha
from raio_x.oportunidades.entrada import OfertaAnalisada
from raio_x.pistas import fonte_restrita_por_politica
from raio_x.qualificacao import TipoDeVersao
from raio_x.qualificacao.armazenamento import ArmazenamentoQualificacoes
from raio_x.qualificacao.erros import QualificacaoRecusada
from raio_x.qualificacao.servico import (
    MAXIMO_DO_AUTOR,
    Ativacao,
    HistoricoDeQualificacoes,
)
from raio_x.qualificacao.tipos import ESCALA_DO_FIT, Icp, QualificationPolicy
from raio_x.ranking.armazenamento import ArmazenamentoRankings
from raio_x.ranking.configuracao import ler_pesos_iniciais
from raio_x.ranking.erros import RankingRecusado
from raio_x.ranking.servico import POLITICA_INICIAL, HistoricoDeRankings
from raio_x.ranking.tipos import Pesos, RankingPolicy
from raio_x.web.empresas_leitura import (
    CAMPOS_DA_LISTA,
    empresas_dos_alvos,
    regras_de_contato,
)
from raio_x.web.formato_dos_criterios import formato_esperado

__all__ = [
    "AUTOR_DOS_PESOS",
    "PREFIXO",
    "Estrategia",
    "completar_previa",
    "eh_rota_de_estrategia",
    "registrar_estrategia",
    "resposta_de_pedido_invalido",
]

PREFIXO = "/api/estrategia"
# A ativação dos pesos não se apaga: não leva nome nem texto digitado. `sistema` é dos iniciais.
AUTOR_DOS_PESOS = "operador-local"
# Ids das versões criadas pela tela quando o Workspace ainda não tem nada em uso.
_POLITICA = "politica"
_ICP = "icp"
# Teto de um pedido de ICP; o serviço não limita.
MAXIMO_DE_CRITERIOS = 50
MAXIMO_DO_CRITERIO = 2000
_GRUPOS = ("obrigatorios", "impeditivos", "opcionais")
_NOMES = {g: g.replace("obrigatorios", "obrigatórios") for g in _GRUPOS}
# O zero do Fit não serve de limiar: a política o recusa.
_LIMIARES = tuple(n for n in ESCALA_DO_FIT if n > 0)


def _agora() -> datetime:
    return datetime.now(UTC)


class Armazens(Protocol):
    @property
    def qualificacoes(self) -> ArmazenamentoQualificacoes: ...

    @property
    def rankings(self) -> ArmazenamentoRankings: ...

    @property
    def listas(self) -> ArmazenamentoListas: ...


@dataclass(frozen=True)
class Estrategia:
    """O Workspace do servidor e como abrir o armazenamento das versões."""

    workspace_id: str
    abrir: Callable[[], AbstractContextManager[Armazens]]
    # A prévia do serviço de qualificação sobre o armazenamento aberto; o `cli` a liga.
    previa: Callable[..., Mapping[str, Any]] | None = None
    agora: Callable[[], datetime] = _agora
    # Conferir a versão em uso e ativar outra é um passo só neste processo.
    trava: Lock = field(default_factory=Lock)


class VersaoDaPolitica(BaseModel):
    versao: int
    limiar_de_fit: int


class AtivacaoDaPolitica(VersaoDaPolitica):
    autor: str
    em: datetime


class PoliticaDaEstrategia(BaseModel):
    ativa: VersaoDaPolitica | None
    rascunhos: list[VersaoDaPolitica]
    ativacoes: list[AtivacaoDaPolitica]


class VersaoDoIcp(BaseModel):
    versao: int
    obrigatorios: list[str]
    impeditivos: list[str]
    opcionais: list[str]


class AtivacaoDoIcp(BaseModel):
    versao: int
    autor: str
    em: datetime


class IcpDaEstrategia(BaseModel):
    ativa: VersaoDoIcp | None
    rascunhos: list[VersaoDoIcp]
    ativacoes: list[AtivacaoDoIcp]


class PesosDoRanking(BaseModel):
    fit: int
    icp_opcional: int
    forca_da_oportunidade: int
    cobertura: int


class VersaoDosPesos(PesosDoRanking):
    versao: int


class AtivacaoDosPesos(VersaoDosPesos):
    autor: str
    em: datetime


class PesosDaEstrategia(BaseModel):
    ativa: VersaoDosPesos | None
    rascunhos: list[VersaoDosPesos]
    ativacoes: list[AtivacaoDosPesos]


class EstadoDaEstrategia(BaseModel):
    politica: PoliticaDaEstrategia
    icp: IcpDaEstrategia
    pesos: PesosDaEstrategia
    limiares: list[int]
    pesos_iniciais: PesosDoRanking


class RascunhoDaPolitica(VersaoDaPolitica):
    criada: bool


class PedidoDeRascunho(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limiar_de_fit: StrictInt


class RascunhoDoIcp(VersaoDoIcp):
    criada: bool


_Criterios = Field(max_length=MAXIMO_DE_CRITERIOS)


class PedidoDeIcp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    obrigatorios: list[StrictStr] = _Criterios
    impeditivos: list[StrictStr] = _Criterios
    opcionais: list[StrictStr] = _Criterios


class VersoesVistasNaPrevia(BaseModel):
    """As três versões em uso quando a prévia foi gerada; nulo quer dizer nenhuma."""

    model_config = ConfigDict(extra="forbid")

    icp: StrictInt | None
    politica: StrictInt | None
    pesos: StrictInt | None


class PedidoDeAtivacao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    versao: StrictInt
    # A versão que a tela mostrava como em uso na confirmação; nulo quando não havia nenhuma.
    versao_ativa: StrictInt | None
    autor: StrictStr
    versoes_da_previa: VersoesVistasNaPrevia | None = None


class RascunhoDosPesos(VersaoDosPesos):
    criada: bool


class PedidoDeAtivacaoDosPesos(BaseModel):
    # Sem `autor`: um corpo que o traga é recusado.
    model_config = ConfigDict(extra="forbid")

    versao: StrictInt
    versao_ativa: StrictInt | None
    versoes_da_previa: VersoesVistasNaPrevia | None = None


class PedidoDePesos(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fit: StrictInt
    icp_opcional: StrictInt
    forca_da_oportunidade: StrictInt
    cobertura: StrictInt


class ErroDaEstrategia(ErroSift):
    """Recusa das rotas de estratégia; `codigo` faz parte do contrato."""

    def __init__(
        self, status: int, codigo: str, mensagem: str, campo: str | None = None
    ) -> None:
        super().__init__(mensagem)
        self.status = status
        self.codigo = codigo
        self.campo = campo


class EstadoDoParNaPrevia(BaseModel):
    alvo_tipo: str
    alvo_id: str
    oferta_id: str
    estado_atual: str
    estado_novo: str
    nome_da_empresa: str | None = None
    nome_da_oferta: str | None = None


class PosicaoDoParNaPrevia(BaseModel):
    """Sem posição e nota, o par está incompleto no ranking."""

    alvo_tipo: str
    alvo_id: str
    oferta_id: str
    posicao_atual: int | None
    nota_atual: str | None
    posicao_nova: int | None
    nota_nova: str | None
    nome_da_empresa: str | None = None
    nome_da_oferta: str | None = None
    # Bloqueado depois que o ranking foi gravado.
    bloqueado: bool = False


class RankingNaPrevia(BaseModel):
    oferta_id: str
    situacao: Literal["comparado", "desatualizado", "pesos_sem_aplicacao"]
    nome_da_oferta: str | None = None


def completar_previa(
    armazenamento: Armazens,
    workspace_id: str,
    previa: Mapping[str, Any],
    *,
    ofertas: Iterable[OfertaAnalisada],
    agora: datetime,
    nomes: ListasGravadas | None = None,
) -> dict[str, Any]:
    """Nomes da empresa e da oferta, e quem foi bloqueado depois do ranking gravado (#486).

    O nome é o da lista de empresas, lido de uma vez para todos os pares. Alvo que não é do
    Workspace e oferta que saiu do Portfólio ficam sem nome. Nome com contato bloqueado sai
    substituído, como nas listas (#529); `nomes` é a leitura usada para isso.
    """
    listas = ListasGravadas(armazenamento.listas, vigente=lambda *_: None)
    nomes_das_ofertas = {o.oferta_id: o.nome for o in ofertas}
    pares = [*previa["estados"], *previa["posicoes"]]
    alvos = sorted({(p["alvo_tipo"], p["alvo_id"]) for p in pares})
    empresas = {}
    if alvos:
        linhas = armazenamento.listas.ler_empresas_dos_alvos(
            workspace_id, alvos, CAMPOS_DA_LISTA, fonte_restrita_por_politica
        )
        regras = regras_de_contato(
            nomes or listas,
            workspace_id,
            [x["company_id"] for x in linhas["companies"]],
        )
        empresas = empresas_dos_alvos(
            linhas,
            alvos,
            politica=PoliticaFrescor.ler(),
            agora=agora,
            bloqueados=regras,
        )

    def nomeado(par: Mapping[str, Any]) -> dict[str, Any]:
        empresa = empresas.get((par["alvo_tipo"], par["alvo_id"]))
        return {
            **par,
            "nome_da_empresa": None if empresa is None else empresa.nome.valor,
            "nome_da_oferta": nomes_das_ofertas.get(par["oferta_id"]),
        }

    # A regra e a leitura em lote da lista acionável: vale também para o Lead já desatualizado.
    ordenados = [Alvo(p["alvo_tipo"], p["alvo_id"]) for p in previa["posicoes"]]
    with armazenamento.listas.lendo():
        bloqueados = listas.bloqueados(workspace_id, ordenados)

    return {
        **previa,
        "estados": [nomeado(p) for p in previa["estados"]],
        "posicoes": [
            {**nomeado(p), "bloqueado": alvo in bloqueados}
            for alvo, p in zip(ordenados, previa["posicoes"], strict=True)
        ],
        "rankings": [
            {**r, "nome_da_oferta": nomes_das_ofertas.get(r["oferta_id"])}
            for r in previa["rankings"]
        ],
    }


class VersoesEmUsoNaPrevia(BaseModel):
    icp: int | None
    politica: int | None
    pesos: int | None


class PreviaDaEstrategia(BaseModel):
    """`total_de_pares` zero quer dizer que não há o que comparar."""

    versao: int
    versoes: VersoesEmUsoNaPrevia
    total_de_pares: int
    estados: list[EstadoDoParNaPrevia]
    posicoes: list[PosicaoDoParNaPrevia]
    rankings: list[RankingNaPrevia]


class DetalheDoErroDaEstrategia(BaseModel):
    codigo: str
    mensagem: str
    campo: str | None = None


class RespostaDeErroDaEstrategia(BaseModel):
    detail: DetalheDoErroDaEstrategia


def eh_rota_de_estrategia(caminho: str) -> bool:
    return caminho == PREFIXO or caminho.startswith(PREFIXO + "/")


def _resposta(exc: ErroDaEstrategia) -> JSONResponse:
    detalhe = {"codigo": exc.codigo, "mensagem": str(exc)}
    if exc.campo is not None:
        detalhe["campo"] = exc.campo
    return JSONResponse({"detail": detalhe}, status_code=exc.status)


def resposta_de_pedido_invalido() -> JSONResponse:
    """O 422 do FastAPI cita o valor recebido; aqui a mensagem é fixa."""
    return _resposta(
        ErroDaEstrategia(422, "pedido_invalido", "O pedido não tem a forma esperada.")
    )


@contextmanager
def _recusas() -> Iterator[None]:
    """As recusas do banco e das linhas gravadas, no formato destas rotas."""
    try:
        yield
    except ErroDaEstrategia:
        raise
    except BancoOcupado as exc:
        raise ErroDaEstrategia(
            503, "banco_ocupado", "O banco está ocupado. Tente de novo."
        ) from exc
    except (
        ErroPersistencia,
        RankingRecusado,
        KeyError,
        TypeError,
        ValueError,
    ) as exc:
        raise ErroDaEstrategia(
            500, "estrategia_falhou", "Não foi possível ler ou gravar a estratégia."
        ) from exc


def _servico(
    arm: ArmazenamentoQualificacoes, base: Estrategia
) -> HistoricoDeQualificacoes:
    # As rotas não leem qualificações, então nenhuma referência é conferida.
    return HistoricoDeQualificacoes(arm, lambda _ws, _refs: (), agora=base.agora)


def _versoes(
    arm: ArmazenamentoQualificacoes, ws: str, tipo: TipoDeVersao, id_: str
) -> list[Linha]:
    """As versões gravadas, da primeira à última. A numeração não tem buracos."""
    linhas: list[Linha] = []
    while linha := arm.obter_versao(ws, tipo, id_, len(linhas) + 1):
        linhas.append(linha)
    return linhas


def _politica(
    arm: ArmazenamentoQualificacoes, ws: str, ativacoes: tuple[Ativacao, ...]
) -> PoliticaDaEstrategia:
    id_ = ativacoes[-1].id if ativacoes else _POLITICA
    limiares: dict[tuple[str, int], int] = {
        (id_, x["versao"]): x["limiar_de_fit"]
        for x in _versoes(arm, ws, "politica", id_)
    }

    def limiar(a: Ativacao) -> int:
        if (a.id, a.versao) not in limiares:
            linha = arm.obter_versao(ws, "politica", a.id, a.versao)
            if linha is None:
                raise ErroPersistencia("Falta a versão ativada.")
            limiares[a.id, a.versao] = linha["limiar_de_fit"]
        return limiares[a.id, a.versao]

    historico = [
        AtivacaoDaPolitica(
            versao=a.versao, limiar_de_fit=limiar(a), autor=a.autor, em=a.em
        )
        for a in reversed(ativacoes)
    ]
    usadas = {a.versao for a in ativacoes if a.id == id_}
    ativa = historico[0] if historico else None
    return PoliticaDaEstrategia(
        ativa=None
        if ativa is None
        else VersaoDaPolitica(versao=ativa.versao, limiar_de_fit=ativa.limiar_de_fit),
        rascunhos=[
            VersaoDaPolitica(versao=v, limiar_de_fit=n)
            for (i, v), n in sorted(limiares.items(), reverse=True)
            if i == id_ and v not in usadas
        ],
        ativacoes=historico,
    )


def _versao_do_icp(linha: Linha) -> VersaoDoIcp:
    return VersaoDoIcp(
        versao=linha["versao"],
        **{grupo: json.loads(linha[grupo]) for grupo in _GRUPOS},
    )


def _icp(
    arm: ArmazenamentoQualificacoes, ws: str, ativacoes: tuple[Ativacao, ...]
) -> IcpDaEstrategia:
    id_ = ativacoes[-1].id if ativacoes else _ICP
    versoes = [_versao_do_icp(x) for x in _versoes(arm, ws, "icp", id_)]
    usadas = {a.versao for a in ativacoes if a.id == id_}
    return IcpDaEstrategia(
        ativa=versoes[ativacoes[-1].versao - 1] if ativacoes else None,
        rascunhos=[v for v in reversed(versoes) if v.versao not in usadas],
        ativacoes=[
            AtivacaoDoIcp(versao=a.versao, autor=a.autor, em=a.em)
            for a in reversed(ativacoes)
        ],
    )


def _ranking(arm: Armazens, base: Estrategia) -> HistoricoDeRankings:
    return HistoricoDeRankings(arm.rankings, agora=base.agora)


def _versoes_dos_pesos(
    servico: HistoricoDeRankings, ws: str, id_: str
) -> list[RankingPolicy]:
    """Da primeira à última. A numeração não tem buracos."""
    versoes: list[RankingPolicy] = []
    while politica := servico.obter_pesos(ws, id_, len(versoes) + 1):
        versoes.append(politica)
    return versoes


def _versao_dos_pesos(politica: RankingPolicy) -> VersaoDosPesos:
    numeros = PesosDoRanking.model_validate(politica.pesos, from_attributes=True)
    return VersaoDosPesos(versao=politica.versao, **numeros.model_dump())


def _pesos(servico: HistoricoDeRankings, ws: str, iniciais: Pesos) -> PesosDaEstrategia:
    ativacoes = servico.ativacoes_dos_pesos(ws)
    id_ = ativacoes[-1].id if ativacoes else POLITICA_INICIAL
    versoes = {
        (id_, p.versao): _versao_dos_pesos(p)
        for p in _versoes_dos_pesos(servico, ws, id_)
    }

    def versao_de(id_da_ativacao: str, versao: int) -> VersaoDosPesos:
        if (id_da_ativacao, versao) not in versoes:
            politica = servico.obter_pesos(ws, id_da_ativacao, versao)
            if politica is None:
                raise ErroPersistencia("Falta a versão ativada.")
            versoes[id_da_ativacao, versao] = _versao_dos_pesos(politica)
        return versoes[id_da_ativacao, versao]

    historico = [
        AtivacaoDosPesos(
            **versao_de(a.id, a.versao).model_dump(), autor=a.autor, em=a.em
        )
        for a in reversed(ativacoes)
    ]
    usadas = {a.versao for a in ativacoes if a.id == id_}
    # Sem ativação, os iniciais já valem: a versão 1 deles não é um rascunho a ativar.
    if not ativacoes:
        primeira = servico.obter_pesos(ws, id_, 1)
        if primeira is not None and primeira.pesos == iniciais:
            usadas = {1}
    return PesosDaEstrategia(
        ativa=versao_de(ativacoes[-1].id, ativacoes[-1].versao) if ativacoes else None,
        rascunhos=[
            v
            for (i, n), v in sorted(versoes.items(), reverse=True)
            if i == id_ and n not in usadas
        ],
        ativacoes=historico,
    )


def _rascunhar_pesos(
    base: Estrategia, pedido: PedidoDePesos, iniciais: Pesos
) -> RascunhoDosPesos:
    try:
        pesos = Pesos(**pedido.model_dump())
    except RankingRecusado as exc:
        raise ErroDaEstrategia(422, "pesos_invalidos", str(exc)) from exc
    ws = base.workspace_id
    with base.trava, base.abrir() as arm:
        servico = _ranking(arm, base)
        ativacoes = servico.ativacoes_dos_pesos(ws)
        id_ = ativacoes[-1].id if ativacoes else POLITICA_INICIAL
        versoes = _versoes_dos_pesos(servico, ws, id_)
        em_uso = versoes[ativacoes[-1].versao - 1].pesos if ativacoes else iniciais
        if pesos == em_uso:
            raise ErroDaEstrategia(
                409, "pesos_ja_em_uso", "Esses já são os pesos em uso."
            )
        usadas = {a.versao for a in ativacoes if a.id == id_}
        for v in versoes:
            # Pedir o mesmo rascunho de novo (clique duplo) não cria outra versão.
            if v.pesos == pesos and v.versao not in usadas:
                return RascunhoDosPesos(
                    **_versao_dos_pesos(v).model_dump(), criada=False
                )
        if not versoes:
            # A versão 1 é a dos pesos iniciais: é o que o worker grava e ativa na primeira
            # ordenação (`garantir_pesos_iniciais`). Um rascunho nela travaria essa gravação.
            inicial = RankingPolicy(ws, id_, 1, iniciais)
            servico.gravar_pesos(inicial)
            versoes = [inicial]
        nova = RankingPolicy(ws, id_, len(versoes) + 1, pesos)
        criada = servico.gravar_pesos(nova)
        return RascunhoDosPesos(**_versao_dos_pesos(nova).model_dump(), criada=criada)


def _mudou() -> ErroDaEstrategia:
    return ErroDaEstrategia(
        409,
        "estrategia_mudou",
        "Outra versão entrou em uso. Confira a tela e confirme de novo.",
    )


def _conferir_previa(
    armazens: Armazens, base: Estrategia, vistas: VersoesVistasNaPrevia | None
) -> None:
    """Recusa a ativação confirmada sobre uma prévia vencida (#486). Só com `base.trava`."""
    if vistas is None:
        return
    ws = base.workspace_id
    servico = _servico(armazens.qualificacoes, base)
    icp = servico.ativacoes_do_icp(ws)
    politica = servico.ativacoes_da_politica(ws)
    pesos = _ranking(armazens, base).ativacoes_dos_pesos(ws)
    em_uso = VersoesVistasNaPrevia(
        icp=icp[-1].versao if icp else None,
        politica=politica[-1].versao if politica else None,
        pesos=pesos[-1].versao if pesos else None,
    )
    if vistas != em_uso:
        raise _mudou()


def _ativar_pesos(base: Estrategia, pedido: PedidoDeAtivacaoDosPesos) -> None:
    ws = base.workspace_id
    with base.trava, base.abrir() as arm:
        servico = _ranking(arm, base)
        ativacoes = servico.ativacoes_dos_pesos(ws)
        ativa = ativacoes[-1] if ativacoes else None
        # Repetir a confirmação não registra uma segunda ativação.
        if ativa is not None and ativa.versao == pedido.versao:
            return
        if (ativa.versao if ativa else None) != pedido.versao_ativa:
            raise _mudou()
        _conferir_previa(arm, base, pedido.versoes_da_previa)
        id_ = ativa.id if ativa else POLITICA_INICIAL
        if pedido.versao not in range(1, len(_versoes_dos_pesos(servico, ws, id_)) + 1):
            raise ErroDaEstrategia(404, "versao_inexistente", "Essa versão não existe.")
        servico.ativar_pesos(ws, id_, pedido.versao, autor=AUTOR_DOS_PESOS)


def _estado(base: Estrategia, pesos: Pesos) -> EstadoDaEstrategia:
    ws = base.workspace_id
    with base.abrir() as arm:
        versoes = arm.qualificacoes
        servico = _servico(versoes, base)
        return EstadoDaEstrategia(
            politica=_politica(versoes, ws, servico.ativacoes_da_politica(ws)),
            icp=_icp(versoes, ws, servico.ativacoes_do_icp(ws)),
            pesos=_pesos(_ranking(arm, base), ws, pesos),
            limiares=list(_LIMIARES),
            pesos_iniciais=PesosDoRanking.model_validate(pesos, from_attributes=True),
        )


def _rascunhar(base: Estrategia, limiar: int) -> RascunhoDaPolitica:
    if limiar not in _LIMIARES:
        raise ErroDaEstrategia(
            422, "limiar_invalido", "O limiar de Fit precisa ser 1, 3, 7 ou 10."
        )
    ws = base.workspace_id
    with base.trava, base.abrir() as armazens:
        arm = armazens.qualificacoes
        servico = _servico(arm, base)
        ativacoes = servico.ativacoes_da_politica(ws)
        id_ = ativacoes[-1].id if ativacoes else _POLITICA
        versoes = _versoes(arm, ws, "politica", id_)
        usadas = {a.versao for a in ativacoes if a.id == id_}
        if ativacoes and versoes[ativacoes[-1].versao - 1]["limiar_de_fit"] == limiar:
            raise ErroDaEstrategia(
                409, "limiar_ja_em_uso", "Esse já é o limiar de Fit em uso."
            )
        for x in versoes:
            # Pedir o mesmo rascunho de novo (clique duplo) não cria outra versão.
            if x["limiar_de_fit"] == limiar and x["versao"] not in usadas:
                return RascunhoDaPolitica(
                    versao=x["versao"], limiar_de_fit=limiar, criada=False
                )
        nova = QualificationPolicy(ws, id_, len(versoes) + 1, limiar)
        criada = servico.gravar_politica(nova)
        return RascunhoDaPolitica(
            versao=nova.versao, limiar_de_fit=limiar, criada=criada
        )


def _conferir_criterios(listas: dict[str, tuple[str, ...]]) -> None:
    for grupo in _GRUPOS:
        for posicao, texto in enumerate(listas[grupo], 1):
            _conferir_criterio(grupo, posicao, texto)


def _conferir_criterio(grupo: str, posicao: int, texto: str) -> None:
    onde = f"O critério {posicao} dos {_NOMES[grupo]}"

    def recusa(mensagem: str, codigo: str = "criterio_invalido") -> ErroDaEstrategia:
        return ErroDaEstrategia(422, codigo, mensagem, grupo)

    criterio = criterios_icp.ler(texto)
    if criterio is None:
        raise recusa(f"{onde} não está na forma campo:operador:valor.")
    # Sem Claim para citar, o gate ficaria sempre sem avaliação (`gates-da-qualificacao.md`).
    if grupo == "obrigatorios" and criterio.campo == "tipo_negocio":
        raise recusa(
            "Tipo de negócio não pode ser obrigatório. Use cnae_principal (a atividade principal do CNPJ).",
            "tipo_negocio_obrigatorio",
        )
    formato = formato_esperado(criterio)
    if formato is not None:
        raise recusa(f"{onde} tem um valor fora do formato. {formato}")


def _listas(origem: PedidoDeIcp | VersaoDoIcp) -> dict[str, tuple[str, ...]]:
    return {grupo: tuple(getattr(origem, grupo)) for grupo in _GRUPOS}


def _icp_pedido(ws: str, id_: str, versao: int, pedido: PedidoDeIcp) -> Icp:
    listas = _listas(pedido)
    for grupo, textos in listas.items():
        if any(len(c) > MAXIMO_DO_CRITERIO or not _gravavel(c) for c in textos):
            raise ErroDaEstrategia(
                422,
                "criterio_invalido",
                "Há um critério longo demais ou ilegível.",
                grupo,
            )
    _conferir_criterios(listas)
    try:
        return Icp(ws, id_, versao, **listas)
    except QualificacaoRecusada as exc:
        raise ErroDaEstrategia(
            422,
            "icp_invalido",
            "Informe ao menos um critério obrigatório e não repita critérios.",
        ) from exc


def _gravavel(texto: str) -> bool:
    try:
        texto.encode()
    except UnicodeEncodeError:
        return False
    return True


def _rascunhar_icp(base: Estrategia, pedido: PedidoDeIcp) -> RascunhoDoIcp:
    ws = base.workspace_id
    with base.trava, base.abrir() as armazens:
        arm = armazens.qualificacoes
        servico = _servico(arm, base)
        ativacoes = servico.ativacoes_do_icp(ws)
        id_ = ativacoes[-1].id if ativacoes else _ICP
        versoes = [_versao_do_icp(x) for x in _versoes(arm, ws, "icp", id_)]
        nova = _icp_pedido(ws, id_, len(versoes) + 1, pedido)
        conteudo = tuple(list(getattr(nova, grupo)) for grupo in _GRUPOS)
        iguais = [
            v
            for v in versoes
            if tuple(getattr(v, grupo) for grupo in _GRUPOS) == conteudo
        ]
        if ativacoes and versoes[ativacoes[-1].versao - 1] in iguais:
            raise ErroDaEstrategia(
                409, "icp_ja_em_uso", "Esses já são os critérios em uso."
            )
        usadas = {a.versao for a in ativacoes if a.id == id_}
        for v in iguais:
            # Pedir o mesmo rascunho de novo (clique duplo) não cria outra versão.
            if v.versao not in usadas:
                return RascunhoDoIcp(**v.model_dump(), criada=False)
        criada = servico.gravar_icp(nova)
        return RascunhoDoIcp(
            versao=nova.versao,
            **dict(zip(_GRUPOS, conteudo, strict=True)),
            criada=criada,
        )


def _ativar(base: Estrategia, tipo: TipoDeVersao, pedido: PedidoDeAtivacao) -> None:
    autor = pedido.autor.strip()
    invalido = ErroDaEstrategia(
        422,
        "autor_invalido",
        f"Informe quem está ativando, com até {MAXIMO_DO_AUTOR} caracteres.",
    )
    if not autor or len(autor) > MAXIMO_DO_AUTOR:
        raise invalido
    ws = base.workspace_id
    with base.trava, base.abrir() as armazens:
        arm = armazens.qualificacoes
        servico = _servico(arm, base)
        ativacoes = (
            servico.ativacoes_do_icp(ws)
            if tipo == "icp"
            else servico.ativacoes_da_politica(ws)
        )
        ativa = ativacoes[-1] if ativacoes else None
        # Repetir a confirmação não registra uma segunda ativação.
        if ativa is not None and ativa.versao == pedido.versao:
            return
        if (ativa.versao if ativa else None) != pedido.versao_ativa:
            raise _mudou()
        _conferir_previa(armazens, base, pedido.versoes_da_previa)
        id_ = ativa.id if ativa else (_ICP if tipo == "icp" else _POLITICA)
        versoes = {x["versao"]: x for x in _versoes(arm, ws, tipo, id_)}
        if pedido.versao not in versoes:
            raise ErroDaEstrategia(404, "versao_inexistente", "Essa versão não existe.")
        if tipo == "icp":
            # Uma versão gravada por outro caminho passa pela mesma conferência.
            _conferir_criterios(_listas(_versao_do_icp(versoes[pedido.versao])))
        try:
            if tipo == "icp":
                servico.ativar_icp(ws, id_, pedido.versao, autor=autor)
            else:
                servico.ativar_politica(ws, id_, pedido.versao, autor=autor)
        except QualificacaoRecusada as exc:
            raise invalido from exc


def _previa(
    base: Estrategia, tipo: Literal["politica", "icp", "pesos"], versao: int
) -> PreviaDaEstrategia:
    if base.previa is None:
        raise ErroDaEstrategia(
            503,
            "estrategia_indisponivel",
            "A prévia não está ligada nesta instância: inicie com `raio-x web`.",
        )
    inexistente = ErroDaEstrategia(404, "versao_inexistente", "Essa versão não existe.")
    ws = base.workspace_id
    with base.abrir() as armazens:
        arm = armazens.qualificacoes
        rascunho: dict[str, Any] = {}
        if tipo == "pesos":
            rankings = _ranking(armazens, base)
            ativacoes = rankings.ativacoes_dos_pesos(ws)
            id_ = ativacoes[-1].id if ativacoes else POLITICA_INICIAL
            if versao not in range(1, len(_versoes_dos_pesos(rankings, ws, id_)) + 1):
                raise inexistente
            rascunho["pesos"] = rankings.obter_pesos(ws, id_, versao)
        else:
            servico = _servico(arm, base)
            anteriores = (
                servico.ativacoes_do_icp(ws)
                if tipo == "icp"
                else servico.ativacoes_da_politica(ws)
            )
            id_ = (
                anteriores[-1].id
                if anteriores
                else (_ICP if tipo == "icp" else _POLITICA)
            )
            versoes = {x["versao"]: x for x in _versoes(arm, ws, tipo, id_)}
            if versao not in versoes:
                raise inexistente
            linha = versoes[versao]
            if tipo == "icp":
                listas = _listas(_versao_do_icp(linha))
                rascunho["icp"] = Icp(ws, id_, versao, **listas)
            else:
                rascunho["politica"] = QualificationPolicy(
                    ws, id_, versao, linha["limiar_de_fit"]
                )
        return PreviaDaEstrategia(versao=versao, **base.previa(armazens, **rascunho))


def _registrar_previas(app: FastAPI, ligada: Callable[[], Estrategia]) -> None:
    respostas: dict[int | str, dict[str, Any]] = {
        404: _erro("A versão não existe (`versao_inexistente`)."),
        422: _erro("`pedido_invalido`."),
        500: _FALHA,
        503: _INDISPONIVEL,
    }

    @app.get(
        PREFIXO + "/politica/previa",
        response_model=PreviaDaEstrategia,
        responses=respostas,
    )
    def prever_politica(versao: int) -> PreviaDaEstrategia:
        with _recusas():
            return _previa(ligada(), "politica", versao)

    @app.get(
        PREFIXO + "/icp/previa",
        response_model=PreviaDaEstrategia,
        responses=respostas,
    )
    def prever_icp(versao: int) -> PreviaDaEstrategia:
        with _recusas():
            return _previa(ligada(), "icp", versao)

    @app.get(
        PREFIXO + "/pesos/previa",
        response_model=PreviaDaEstrategia,
        responses=respostas,
    )
    def prever_pesos(versao: int) -> PreviaDaEstrategia:
        with _recusas():
            return _previa(ligada(), "pesos", versao)


def _erro(descricao: str) -> dict[str, Any]:
    return {"model": RespostaDeErroDaEstrategia, "description": descricao}


_FALHA = _erro("O banco não pôde ser lido ou gravado (`estrategia_falhou`).")
_INDISPONIVEL = _erro(
    "Sem banco ligado nesta instância (`estrategia_indisponivel`) ou banco ocupado (`banco_ocupado`)."
)


def _registrar_icp(
    app: FastAPI, ligada: Callable[[], Estrategia], pesos: Pesos
) -> None:
    @app.post(
        PREFIXO + "/icp/rascunho",
        response_model=RascunhoDoIcp,
        responses={
            409: _erro("Os critérios já estão em uso (`icp_ja_em_uso`)."),
            422: _erro(
                "`criterio_invalido`, `tipo_negocio_obrigatorio`, `icp_invalido` ou `pedido_invalido`."
            ),
            500: _FALHA,
            503: _INDISPONIVEL,
        },
    )
    def rascunhar_icp(pedido: PedidoDeIcp) -> RascunhoDoIcp:
        with _recusas():
            return _rascunhar_icp(ligada(), pedido)

    @app.post(
        PREFIXO + "/icp/ativacao",
        response_model=EstadoDaEstrategia,
        responses={
            404: _erro("A versão não existe (`versao_inexistente`)."),
            409: _erro("Outra versão entrou em uso (`estrategia_mudou`)."),
            422: _erro(
                "`autor_invalido`, `criterio_invalido`, `tipo_negocio_obrigatorio` ou `pedido_invalido`."
            ),
            500: _FALHA,
            503: _INDISPONIVEL,
        },
    )
    def ativar_icp(pedido: PedidoDeAtivacao) -> EstadoDaEstrategia:
        with _recusas():
            _ativar(ligada(), "icp", pedido)
            return _estado(ligada(), pesos)


def _registrar_pesos(
    app: FastAPI, ligada: Callable[[], Estrategia], pesos: Pesos
) -> None:
    @app.post(
        PREFIXO + "/pesos/rascunho",
        response_model=RascunhoDosPesos,
        responses={
            409: _erro("Os pesos já estão em uso (`pesos_ja_em_uso`)."),
            422: _erro("`pesos_invalidos` ou `pedido_invalido`."),
            500: _FALHA,
            503: _INDISPONIVEL,
        },
    )
    def rascunhar_pesos(pedido: PedidoDePesos) -> RascunhoDosPesos:
        with _recusas():
            return _rascunhar_pesos(ligada(), pedido, pesos)

    @app.post(
        PREFIXO + "/pesos/ativacao",
        response_model=EstadoDaEstrategia,
        responses={
            404: _erro("A versão não existe (`versao_inexistente`)."),
            409: _erro("Outra versão entrou em uso (`estrategia_mudou`)."),
            422: _erro("`pedido_invalido`."),
            500: _FALHA,
            503: _INDISPONIVEL,
        },
    )
    def ativar_pesos(pedido: PedidoDeAtivacaoDosPesos) -> EstadoDaEstrategia:
        with _recusas():
            _ativar_pesos(ligada(), pedido)
            return _estado(ligada(), pesos)


def registrar_estrategia(app: FastAPI, base: Estrategia | None) -> None:
    pesos = ler_pesos_iniciais().pesos

    @app.exception_handler(ErroDaEstrategia)
    async def erro_da_estrategia(
        _request: Request, exc: ErroDaEstrategia
    ) -> JSONResponse:
        return _resposta(exc)

    def ligada() -> Estrategia:
        if base is None:
            raise ErroDaEstrategia(
                503,
                "estrategia_indisponivel",
                "A estratégia não está ligada nesta instância: inicie com `raio-x web`.",
            )
        return base

    @app.get(
        PREFIXO,
        response_model=EstadoDaEstrategia,
        responses={500: _FALHA, 503: _INDISPONIVEL},
    )
    def obter_estrategia() -> EstadoDaEstrategia:
        with _recusas():
            return _estado(ligada(), pesos)

    @app.post(
        PREFIXO + "/politica/rascunho",
        response_model=RascunhoDaPolitica,
        responses={
            409: _erro("O limiar já está em uso (`limiar_ja_em_uso`)."),
            422: _erro("`limiar_invalido` ou `pedido_invalido`."),
            500: _FALHA,
            503: _INDISPONIVEL,
        },
    )
    def rascunhar_politica(pedido: PedidoDeRascunho) -> RascunhoDaPolitica:
        with _recusas():
            return _rascunhar(ligada(), pedido.limiar_de_fit)

    @app.post(
        PREFIXO + "/politica/ativacao",
        response_model=EstadoDaEstrategia,
        responses={
            404: _erro("A versão não existe (`versao_inexistente`)."),
            409: _erro("Outra versão entrou em uso (`estrategia_mudou`)."),
            422: _erro("`autor_invalido` ou `pedido_invalido`."),
            500: _FALHA,
            503: _INDISPONIVEL,
        },
    )
    def ativar_politica(pedido: PedidoDeAtivacao) -> EstadoDaEstrategia:
        with _recusas():
            _ativar(ligada(), "politica", pedido)
            return _estado(ligada(), pesos)

    _registrar_icp(app, ligada, pesos)
    _registrar_pesos(app, ligada, pesos)
    _registrar_previas(app, ligada)

    @app.post(
        PREFIXO + "/pesos/conferencia",
        response_model=PesosDoRanking,
        responses={422: _erro("`pesos_invalidos` ou `pedido_invalido`.")},
    )
    def conferir_pesos(pedido: PedidoDePesos) -> PesosDoRanking:
        try:
            Pesos(**pedido.model_dump())
        except RankingRecusado as exc:
            raise ErroDaEstrategia(422, "pesos_invalidos", str(exc)) from exc
        return PesosDoRanking(**pedido.model_dump())
