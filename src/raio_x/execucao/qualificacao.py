"""Aplica os oito gates sobre o que está gravado e guarda a qualificação e o ranking (#327).

O que grava lê, calcula e grava numa só transação `IMMEDIATE`. O que só lê usa uma foto do banco
(`execucao.leitura`), sem segurar quem grava. Em ambos, um bloqueio de outro processo vale por
inteiro ou não vale, nunca no meio. Nenhuma IA e nenhuma rede.
Contrato: `docs/engenharia/gates-da-qualificacao.md`.
"""

import json
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, NoReturn

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_analise import AnaliseSqlite
from raio_x.db.sqlite_em_lote import ArmazenamentoEmLote
from raio_x.empresas import Alvo, validar_workspace
from raio_x.evidencias import Evidence, ServicoEvidencias, SituacaoPorPolitica
from raio_x.execucao import confirmacao_de_site, gates, reanalise
from raio_x.execucao.analise_modelo import Passo
from raio_x.execucao.eventos import agora_utc, novo_id as _novo_id
from raio_x.frescor import PoliticaFrescor
from raio_x.listas import ContatosDoAlvo, TipoDeBloqueio, tipos_bloqueados
from raio_x.listas.servico import BloqueioGravado, ListasGravadas
from raio_x.oportunidades import FitDaOferta, OfertaAnalisada
from raio_x.oportunidades.servico import AnaliseGravada, ServicoOportunidades
from raio_x.orquestracao import ConfiguracaoInvalida
from raio_x.qualificacao import (
    ESCALA_DO_FIT,
    Estado,
    Gate,
    Icp,
    MotivoDeStale,
    Qualification,
    QualificationPolicy,
    Referencia,
    Resultado,
    StaleQualification,
    TipoDeReferencia,
    conferir_validade,
    qualificar as avaliar_gates,
)
from raio_x.qualificacao.servico import (
    Acionaveis,
    HistoricoDeQualificacoes,
    Registro,
)
from raio_x.ranking.erros import RankingRecusado
from raio_x.ranking.motor import (
    Colocado,
    Incompleto,
    RankingResult,
    ranquear as reordenar,
)
from raio_x.ranking.servico import (
    HistoricoDeRankings,
    RankingGravado,
    RegistroDoRanking,
)
from raio_x.ranking.tipos import (
    Candidato,
    EstadoDaQualificacao,
    RankingPolicy,
    Referencia as ReferenciaDoRanking,
    TipoDeReferencia as TipoNoRanking,
    Unidade,
    ValorDoComponente,
    VersaoDaQualificacao,
    VersaoDoIcp,
)
from raio_x.rubricas import TipoDeNegocio, avaliar_cobertura

__all__ = [
    "TETO_DA_PREVIA",
    "ServicoQualificacao",
    "Situacao",
    "candidato_da_qualificacao",
    "nota_minima_inicial",
    "planejar_complemento",
]

# A política criada na primeira vez (#327). A nota mínima dela vem de `qualificacao.json` (#584).
POLITICA_INICIAL = "politica"
# Pares que a prévia mostra (#440). Com a leitura em lote, 200 cabem em até 2 s (#499).
TETO_DA_PREVIA = 200
AUTOR_DO_SISTEMA = "sistema"
_CONFIGURACAO = Path(__file__).with_name("qualificacao.json")
_QUATRO_CASAS = Decimal("0.0001")
# Só para montar sem gravar quando o alvo ainda não tem chave; nenhuma marca sai daqui.
_SEM_CHAVE = bytes(32)
# Sem ICP ativo, os outros sete gates são avaliados com este, só na memória (#327).
_ICP_DA_PREVIA = ("sem-icp", ("uf:um_de:RJ",))
# O que a pessoa pode fazer por um gate que não passou. Bloqueio não tem ação de dado.
_ACAO_DO_GATE = {
    Gate.IDENTIDADE: "informar_site",
    Gate.CADASTRO_ATIVO: "atualizar",
    Gate.ICP: "atualizar",
    Gate.FIT: "atualizar",
    Gate.OPORTUNIDADE: "atualizar",
    Gate.CONTATO: "atualizar",
    Gate.ABORDAGEM: "atualizar",
}


def _origem_do_escopo(escopo: str) -> str | None:
    pedido = reanalise.ler_escopo(escopo)
    return pedido.origem if pedido else None


@dataclass(frozen=True, slots=True)
class Situacao:
    """A qualificação vigente e o estado que vale agora."""

    qualificacao: Qualification
    estado: Estado


@dataclass(frozen=True, slots=True)
class _Coleta:
    """O que foi lido do banco para um alvo e uma oferta."""

    dados: gates.DadosDaMontagem
    investigacao: str
    analisada_em: datetime
    oportunidade: AnaliseGravada | None


class _DaLeitura:
    """O que uma leitura em lote já calculou (#471).

    A meta e os itens de uma página pedem a situação dos mesmos alvos, e cada Claim entra em
    várias conferências. Vale para uma foto do banco: quem grava nunca tem uma destas.
    """

    def __init__(self) -> None:
        self.situacoes: dict[
            tuple[Alvo, str, tuple[BloqueioGravado, ...]], Situacao | None
        ] = {}
        self.coletas: dict[
            tuple[Alvo, str, tuple[BloqueioGravado, ...]], _Coleta | None
        ] = {}
        self.claims: dict[tuple[str, str], SituacaoPorPolitica] = {}
        self.rankings: dict[str, RankingGravado | None] = {}
        self.ofertas: Sequence[OfertaAnalisada] | None = None


def _uma_vez[K, V](
    memoria: dict[K, V] | None, chave: K, calcular: Callable[[], V]
) -> V:
    """`calcular()`, guardado em `memoria` quando há uma."""
    if memoria is None:
        return calcular()
    if chave not in memoria:
        memoria[chave] = calcular()
    return memoria[chave]


def _sem_acesso(*_: object) -> NoReturn:
    raise AssertionError("A leitura de bloqueios não consulta listas.")


def _decimal(parte: int, todo: int) -> Decimal:
    return (Decimal(parte) * 100 / Decimal(todo)).quantize(_QUATRO_CASAS)


def _gate(
    gate: Gate, resultado: Resultado, codigo: str, acao: str | None = None
) -> dict[str, str | None]:
    if acao is None and resultado is not Resultado.PASSOU:
        acao = _ACAO_DO_GATE.get(gate)
    return {
        "gate": gate.value,
        "resultado": resultado.value,
        "codigo": codigo,
        "acao": acao,
    }


def _oferecer_confirmacao(ofertas: list[dict[str, Any]]) -> None:
    for oferta in ofertas:
        for gate in oferta["gates"]:
            if gate["gate"] == Gate.IDENTIDADE.value:
                gate["acao_adicional"] = "confirmar_site"


def _lida(vale: confirmacao_de_site.ConfirmacaoVigente) -> dict[str, str | None]:
    lida = vale.confirmacao
    return {
        "id": lida.confirmacao_id,
        "confirmado_por": lida.confirmado_por,
        "motivo": lida.motivo,
        "em": lida.criado_em,
        "trecho": vale.evidencia.trecho,
        "dominio": lida.dominio,
    }


def _no_ranking(referencias: Sequence[Referencia]) -> tuple[ReferenciaDoRanking, ...]:
    return tuple(
        ReferenciaDoRanking(TipoNoRanking(r.tipo.value), r.id) for r in referencias
    )


def planejar_complemento(
    faltas: Mapping[Alvo, Collection[Gate]],
    fontes: Mapping[Gate, Sequence[str]],
    *,
    tentadas: Collection[tuple[Alvo, str]] = (),
    saldo: int,
) -> list[tuple[Alvo, str]]:
    """No máximo uma investigação complementar por alvo, uma ação de saldo cada.

    `fontes` diz quais fontes permitidas preenchem o campo de cada gate. Sem saldo, sem fonte
    ou com todas já tentadas, o alvo fica de fora. O Beta tem um leitor só: a tabela é vazia.
    """
    plano: list[tuple[Alvo, str]] = []
    for alvo, gates_sem_dado in faltas.items():
        if len(plano) >= saldo:
            break
        fonte = next(
            (
                f
                for gate in Gate
                if gate in gates_sem_dado
                for f in fontes.get(gate, ())
                if (alvo, f) not in tentadas
            ),
            None,
        )
        if fonte is not None:
            plano.append((alvo, fonte))
    return plano


def candidato_da_qualificacao(
    qualificacao: Qualification,
    montada: gates.Montada,
    *,
    sinais: int,
    teto_de_sinais: int,
    cobertura: tuple[int, int, tuple[str, ...]] | None,
) -> Candidato:
    """O único ponto que converte uma qualificação no candidato do ranking.

    O estado vai pelo valor do código. Ao ranking só chegam o `Alvo`, textos e números.
    """
    por_gate = {g.gate: g for g in qualificacao.gates}
    icp, politica = qualificacao.icp, qualificacao.politica
    fit = montada.entrada.fit
    nota = None
    if fit is not None and fit.nota is not None:
        nota = ValorDoComponente(
            Decimal(fit.nota) * 10, _no_ranking(por_gate[Gate.FIT].referencias)
        )
    opcionais = None
    if icp.opcionais and montada.entrada.icp is not None:
        lidos = [
            c for c in montada.entrada.icp.criterios if c.criterio_id in icp.opcionais
        ]
        if lidos and all(c.atendido is not None for c in lidos):
            opcionais = ValorDoComponente(
                _decimal(sum(bool(c.atendido) for c in lidos), len(lidos)),
                _no_ranking([r for c in lidos for r in c.referencias]),
            )
    cobertos = None
    if cobertura is not None and cobertura[1]:
        cobertos = ValorDoComponente(
            _decimal(cobertura[0], cobertura[1]),
            tuple(ReferenciaDoRanking(TipoNoRanking.EVIDENCE, e) for e in cobertura[2]),
        )
    return Candidato(
        unidade=Unidade(
            qualificacao.workspace_id, qualificacao.alvo, qualificacao.oferta_id
        ),
        estado=EstadoDaQualificacao(qualificacao.estado.value),
        icp=VersaoDoIcp(icp.icp_id, icp.versao, bool(icp.opcionais)),
        qualificacao=VersaoDaQualificacao(politica.policy_id, politica.versao),
        fit=nota,
        icp_opcional=opcionais,
        forca_da_oportunidade=ValorDoComponente(
            _decimal(min(sinais, teto_de_sinais), teto_de_sinais),
            _no_ranking(por_gate[Gate.OPORTUNIDADE].referencias),
        ),
        cobertura=cobertos,
    )


def _posicoes_com_outros_pesos(
    lido: RankingResult,
    pesos: RankingPolicy,
    icp: VersaoDoIcp,
    qualificacao: VersaoDaQualificacao,
    oferta_id: str,
) -> tuple[str, list[dict[str, Any]]]:
    """Reordena os valores já gravados de um ranking com outros pesos, sem gravar."""
    itens: tuple[Colocado | Incompleto, ...] = (*lido.ordem, *lido.incompletos)
    try:
        novo = reordenar(
            pesos,
            [
                Candidato(
                    unidade=item.unidade,
                    estado=EstadoDaQualificacao.ACTIONABLE,
                    icp=icp,
                    qualificacao=qualificacao,
                    **{
                        c.componente.value: ValorDoComponente(c.valor, c.referencias)
                        for c in item.contribuicoes
                    },
                )
                for item in itens
            ],
        )
    except RankingRecusado:
        return "pesos_sem_aplicacao", []
    antes = {c.unidade.alvo: c for c in lido.ordem}
    depois = {c.unidade.alvo: c for c in novo.ordem}
    posicoes = []
    for item in itens:
        alvo = item.unidade.alvo
        a, d = antes.get(alvo), depois.get(alvo)
        posicoes.append(
            {
                "alvo_tipo": alvo.tipo,
                "alvo_id": alvo.id,
                "oferta_id": oferta_id,
                "posicao_atual": a and a.posicao,
                "nota_atual": a and str(a.nota),
                "posicao_nova": d and d.posicao,
                "nota_nova": d and str(d.nota),
            }
        )
    return "comparado", posicoes


def nota_minima_inicial() -> int:
    """A nota mínima de Fit da primeira política de um Workspace, lida de `qualificacao.json`."""
    mensagem = "qualificacao.json: nota_minima_inicial deve ser um inteiro de 1 a 10."
    try:
        texto = _CONFIGURACAO.read_text(encoding="utf-8")
        valor = json.loads(texto)["nota_minima_inicial"]
    except (OSError, ValueError, KeyError, TypeError) as erro:
        raise ConfiguracaoInvalida(mensagem) from erro
    # `True` e `7.0` são iguais a números da escala: o tipo é conferido antes do valor.
    if type(valor) is not int or valor not in ESCALA_DO_FIT[1:]:
        raise ConfiguracaoInvalida(mensagem)
    return valor


class ServicoQualificacao:
    """Qualificação e ranking de um Workspace, a partir do que está no banco."""

    def __init__(
        self,
        arm: ArmazenamentoSqlite,
        workspace_id: str,
        *,
        ofertas: Callable[[], Sequence[OfertaAnalisada]],
        fonte_restrita: Callable[[str], bool],
        agora: Callable[[], datetime] = agora_utc,
        frescor: PoliticaFrescor | None = None,
        novo_id: Callable[[], str] = _novo_id,
    ) -> None:
        self.arm = arm
        self.ws = validar_workspace(workspace_id)
        self._ofertas = ofertas
        self._fonte_restrita = fonte_restrita
        self._agora = agora
        self._novo_id = novo_id
        self._frescor = frescor or PoliticaFrescor.ler()
        self._db = AnaliseSqlite(arm, self.ws)
        self._evidencias = ServicoEvidencias(
            arm.evidencias,
            arm.observacoes,
            fonte_restrita=fonte_restrita,
            agora=agora,
        )
        self._oportunidades = ServicoOportunidades(
            arm.oportunidades, self._evidencias, agora=agora, novo_id=novo_id
        )
        self._listas = ListasGravadas(
            arm.listas, vigente=_sem_acesso, contatos=_sem_acesso, agora=agora
        )
        self._rankings = HistoricoDeRankings(arm.rankings, agora=agora, novo_id=novo_id)
        # Só o serviço de uma leitura em lote guarda o que calcula (`em_lote`).
        self._lido: _DaLeitura | None = None
        self._teto = int(
            json.loads(_CONFIGURACAO.read_text(encoding="utf-8"))["teto_de_sinais"]
        )
        self._nota_minima = nota_minima_inicial()

    # ------------------------------------------------------------------ operações
    def qualificar(
        self, alvo: Alvo, oferta_id: str, *, escopo: str | None = None
    ) -> Registro | None:
        """Grava a qualificação do alvo para a oferta.

        `escopo` é o da preparação da análise de quem pede: a qualificação fica ligada à
        investigação dele, e conta na meta da prospecção dela. Sem ele, fica ligada à da análise
        mais nova do alvo, de onde vêm os dados.

        `None`, sem gravar nada, quando não há ICP ativo ou o alvo não tem análise.
        """
        with self.arm.execucao.transacao():
            historico = self._historico()
            icp = historico.icp_ativo(self.ws)
            if icp is None:
                return None
            coleta = self._coletar(alvo, oferta_id, icp, self._bloqueios())
            if coleta is None:
                return None
            politica = self._politica(historico)
            montada = self._montar(
                coleta.dados,
                self.arm.chaves_de_marca.obter_ou_criar(self.ws, alvo.tipo, alvo.id),
            )
            return historico.qualificar(
                montada.entrada,
                icp,
                politica,
                valida_ate=montada.valida_ate or self._validade_sem_referencia(coleta),
                investigation_run_id=(
                    coleta.investigacao if escopo is None else self._origem(escopo)[0]
                ),
            )

    def situacao_vigente(self, alvo: Alvo, oferta_id: str) -> Situacao | None:
        """A vigente, com `stale` e bloqueios conferidos agora. Nunca grava."""
        with self.arm.execucao.transacao():
            return self._situacao(alvo, oferta_id, self._bloqueios())

    def ranquear(self, oferta_id: str) -> RegistroDoRanking | None:
        """Ordena o que está vigente, válido e acionável. Sem ninguém, não grava."""
        with self.arm.execucao.transacao():
            bloqueios = self._bloqueios()
            candidatos: list[Candidato] = []
            qualificacoes: dict[Alvo, str] = {}
            for tipo, alvo_id in self.arm.qualificacoes.listar_alvos_da_oferta(
                self.ws, oferta_id
            ):
                alvo = Alvo(tipo, alvo_id)
                situacao = self._situacao(alvo, oferta_id, bloqueios)
                if situacao is None or situacao.estado is not Estado.ACTIONABLE:
                    continue
                candidatos.append(self._candidato(situacao.qualificacao, bloqueios))
                qualificacoes[alvo] = situacao.qualificacao.qualification_id
            if not candidatos:
                return None
            return self._rankings.gravar(
                self.ws, oferta_id, candidatos, qualificacoes=qualificacoes
            )

    def _previa_de_pesos(
        self,
        previa: dict[str, Any],
        pesos: RankingPolicy,
        ofertas: list[str],
        icp: Icp,
        politica: QualificationPolicy,
        pesos_ativos: RankingPolicy | None,
    ) -> dict[str, Any]:
        """Posição e nota de cada Lead no ranking gravado, se os pesos fossem usados."""
        icp_em_uso = VersaoDoIcp(icp.icp_id, icp.versao, bool(icp.opcionais))
        politica_em_uso = VersaoDaQualificacao(politica.policy_id, politica.versao)
        posicoes: list[dict[str, Any]] = []
        for oferta_id in ofertas:
            vigente = self._rankings.vigente(self.ws, oferta_id)
            if vigente is None:
                continue
            lido = vigente.resultado
            situacao = "desatualizado"
            if (lido.politica, lido.icp, lido.qualificacao) == (
                pesos_ativos,
                icp_em_uso,
                politica_em_uso,
            ):
                situacao, novas = _posicoes_com_outros_pesos(
                    lido, pesos, icp_em_uso, politica_em_uso, oferta_id
                )
                posicoes.extend(novas)
            previa["rankings"].append({"oferta_id": oferta_id, "situacao": situacao})
        posicoes.sort(key=lambda p: (p["alvo_tipo"], p["alvo_id"], p["oferta_id"]))
        previa["total_de_pares"] = len(posicoes)
        previa["posicoes"] = posicoes[:TETO_DA_PREVIA]
        return previa

    def previa_de_rascunho(
        self,
        *,
        icp: Icp | None = None,
        politica: QualificationPolicy | None = None,
        pesos: RankingPolicy | None = None,
    ) -> dict[str, Any]:
        """O que mudaria com o rascunho em uso (#440). Nunca grava: nem chave, nem versão.

        Com ICP ou política, o estado de hoje e o novo de cada par já qualificado, pelo mesmo
        caminho de `qualificar`. Com pesos, a posição e a nota no ranking gravado. A resposta
        traz só estados, identificadores do par, posições, notas e versões. Lê numa foto do
        banco, sem segurar quem grava.
        """
        with self.arm.execucao.leitura():
            historico = self._historico()
            icp_ativo = historico.icp_ativo(self.ws)
            politica_ativa = historico.politica_ativa(self.ws)
            pesos_ativos = self._rankings.pesos_ativos(self.ws)
            ofertas = sorted(o.oferta_id for o in self._ofertas())
            previa: dict[str, Any] = {
                "versoes": {
                    "icp": None if icp_ativo is None else icp_ativo.versao,
                    "politica": None
                    if politica_ativa is None
                    else politica_ativa.versao,
                    "pesos": None if pesos_ativos is None else pesos_ativos.versao,
                },
                "total_de_pares": 0,
                "estados": [],
                "posicoes": [],
                "rankings": [],
            }
            # Sem ICP e política em uso, nada foi qualificado: não há o que comparar.
            if icp_ativo is None or politica_ativa is None:
                return previa
            if pesos is not None:
                return self._previa_de_pesos(
                    previa, pesos, ofertas, icp_ativo, politica_ativa, pesos_ativos
                )
            pares = sorted(
                (tipo, alvo_id, oferta_id)
                for oferta_id in ofertas
                for tipo, alvo_id in self.arm.qualificacoes.listar_alvos_da_oferta(
                    self.ws, oferta_id
                )
            )
            previa["total_de_pares"] = len(pares)
            amostra = pares[:TETO_DA_PREVIA]
            # A amostra é lida em lote, como a meta e a listagem (#471).
            servico = self.em_lote(
                [Alvo(tipo, alvo_id) for tipo, alvo_id, _ in amostra]
            )
            icp_usado = icp or icp_ativo
            politica_usada = politica or politica_ativa
            bloqueios = servico._bloqueios()
            for tipo, alvo_id, oferta_id in amostra:
                alvo = Alvo(tipo, alvo_id)
                situacao = servico._situacao(alvo, oferta_id, bloqueios)
                assert situacao is not None  # noqa: S101 — o par veio das qualificações
                estado_novo = Estado.STALE
                coleta = servico._coletar(alvo, oferta_id, icp_usado, bloqueios)
                if coleta is not None:
                    montada = servico._montar(
                        coleta.dados,
                        servico.arm.chaves_de_marca.obter(self.ws, alvo.tipo, alvo.id)
                        or _SEM_CHAVE,
                    )
                    em = self._agora()
                    avaliada = avaliar_gates(
                        montada.entrada,
                        icp_usado,
                        politica_usada,
                        qualification_id="previa",
                        em=em,
                        valida_ate=montada.valida_ate
                        or servico._validade_sem_referencia(coleta),
                    )
                    # Gravada, ela seria lida com a validade conferida.
                    estado_novo = conferir_validade(
                        avaliada,
                        icp=icp_usado,
                        politica=politica_usada,
                        referencias=avaliada.referencias,
                        em=em,
                    ).estado
                previa["estados"].append(
                    {
                        "alvo_tipo": alvo.tipo,
                        "alvo_id": alvo.id,
                        "oferta_id": oferta_id,
                        "estado_atual": situacao.estado.value,
                        "estado_novo": estado_novo.value,
                    }
                )
            return previa

    def nota_minima_em_uso(self) -> int:
        """A da política vigente; sem política, a inicial da configuração."""
        ativa = self._historico().politica_ativa(self.ws)
        return self._nota_minima if ativa is None else ativa.limiar_de_fit

    def icp_ativo(self) -> bool:
        return self._historico().icp_ativo(self.ws) is not None

    def em_lote(self, alvos: Sequence[Alvo]) -> "ServicoQualificacao":
        """Este serviço, com o que ele lê destes alvos já na memória (#471).

        Vale para uma leitura só: use dentro de `arm.execucao.leitura()` e descarte.
        """
        arm: Any = self.arm
        if not isinstance(arm, ArmazenamentoEmLote):
            arm = ArmazenamentoEmLote(arm, self.ws)
        arm.adiantar(
            ((a.tipo, a.id) for a in alvos),
            (o.oferta_id for o in self._ofertas()),
            preparar=Passo.PREPARAR,
            claims_do_site=Passo.CLAIMS,
            origem_de=_origem_do_escopo,
        )
        analise = arm.analise
        if arm is self.arm:
            self._db = analise
            self._lido = self._lido or _DaLeitura()
            return self
        servico = ServicoQualificacao(
            arm,
            self.ws,
            ofertas=self._ofertas,
            fonte_restrita=self._fonte_restrita,
            agora=self._agora,
            frescor=self._frescor,
            novo_id=self._novo_id,
        )
        servico._db = analise
        servico._lido = _DaLeitura()
        return servico

    def acionaveis(self, prospecting_run_id: str) -> Acionaveis:
        """Alvos distintos e pares alvo e oferta acionáveis agora, ligados à prospecção."""
        with self.arm.execucao.leitura():
            servico = self.em_lote(
                [
                    Alvo(tipo, alvo_id)
                    for tipo, alvo_id in self.arm.qualificacoes.listar_alvos_da_prospeccao(
                        self.ws, prospecting_run_id
                    )
                ]
            )
            bloqueios = servico._bloqueios()
            pares = []
            for lida in servico._historico().vigentes_da_prospeccao(
                self.ws, prospecting_run_id
            ):
                situacao = servico._situacao(lida.alvo, lida.oferta_id, bloqueios)
                if situacao is not None and situacao.estado is Estado.ACTIONABLE:
                    pares.append((lida.alvo, lida.oferta_id))
            return Acionaveis(len({alvo for alvo, _ in pares}), len(pares))

    def leitura(self, alvo: Alvo | None) -> dict[str, Any]:
        """O campo `qualificacao` da leitura: só estados e códigos fixos. Nunca grava."""
        with self.arm.execucao.leitura():
            historico = self._historico()
            icp = historico.icp_ativo(self.ws)
            politica = historico.politica_ativa(self.ws)
            pesos = self._rankings.pesos_ativos(self.ws)
            bloqueios = self._bloqueios()
            ofertas = []
            for oferta in self._ofertas() if alvo is not None else ():
                assert alvo is not None  # noqa: S101 — sem alvo não há oferta a ler
                lida = (
                    self._previa(alvo, oferta.oferta_id, politica, bloqueios)
                    if icp is None
                    else self._gravada(alvo, oferta.oferta_id, bloqueios)
                )
                if lida is not None:
                    ofertas.append(lida)
            site = None if alvo is None else self.site_lido(alvo)
            vale = self._confirmacao(site)
            if (
                vale is None
                and site is not None
                and site.aceita(self._frescor, self._agora())
            ):
                _oferecer_confirmacao(ofertas)
            return {
                **({} if vale is None else {"confirmacao": _lida(vale)}),
                "icp_ativo": icp is not None,
                "versoes": {
                    "icp": None if icp is None else icp.versao,
                    "politica": None if politica is None else politica.versao,
                    "ranking": None if pesos is None else pesos.versao,
                },
                "ofertas": ofertas,
            }

    def _gravada(
        self, alvo: Alvo, oferta_id: str, bloqueios: tuple[BloqueioGravado, ...]
    ) -> dict[str, Any] | None:
        situacao = self._situacao(alvo, oferta_id, bloqueios)
        if situacao is None:
            return None
        lida = situacao.qualificacao
        posicao = None
        if situacao.estado is Estado.ACTIONABLE:
            vigente = self._ranking_vigente(oferta_id)
            if (
                vigente is not None
                and vigente.qualificacoes.get(alvo) == lida.qualification_id
            ):
                posicao = next(
                    (
                        {"posicao": c.posicao, "nota": str(c.nota)}
                        for c in vigente.resultado.ordem
                        if c.unidade.alvo == alvo
                    ),
                    {"posicao": None, "nota": None},
                )
        return {
            "oferta_id": oferta_id,
            "estado": situacao.estado.value,
            "motivos_de_stale": [
                m.value for m in getattr(lida, "motivos_de_stale", ())
            ],
            "gates": [_gate(g.gate, g.resultado, g.codigo.value) for g in lida.gates],
            "ranking": posicao,
        }

    def _previa(
        self,
        alvo: Alvo,
        oferta_id: str,
        politica: QualificationPolicy | None,
        bloqueios: tuple[BloqueioGravado, ...],
    ) -> dict[str, Any] | None:
        """Sem ICP ativo: os gates calculados agora, com o do ICP desconhecido."""
        icp = Icp(self.ws, _ICP_DA_PREVIA[0], 1, _ICP_DA_PREVIA[1])
        coleta = self._coletar(alvo, oferta_id, icp, bloqueios)
        if coleta is None:
            return None
        chave = self.arm.chaves_de_marca.obter(self.ws, alvo.tipo, alvo.id)
        montada = self._montar(coleta.dados, chave or _SEM_CHAVE)
        avaliada = avaliar_gates(
            montada.entrada,
            icp,
            politica
            or QualificationPolicy(self.ws, POLITICA_INICIAL, 1, self._nota_minima),
            qualification_id="previa",
            em=self._agora(),
            valida_ate=montada.valida_ate or self._validade_sem_referencia(coleta),
        )
        gates_lidos = [
            _gate(g.gate, Resultado.DESCONHECIDO, "sem_dado", "ativar_icp")
            if g.gate is Gate.ICP
            else _gate(g.gate, g.resultado, g.codigo.value)
            for g in avaliada.gates
        ]
        resultados = {g["resultado"] for g in gates_lidos}
        estado = Estado.PENDING
        if Resultado.BLOQUEADO.value in resultados:
            estado = Estado.BLOCKED
        elif Resultado.FALHOU.value in resultados:
            estado = Estado.INELIGIBLE
        return {
            "oferta_id": oferta_id,
            "estado": estado.value,
            "motivos_de_stale": [],
            "gates": gates_lidos,
            "ranking": None,
        }

    # ------------------------------------------------------------------ leitura
    def _historico(
        self, ignorar: Callable[[Referencia], bool] = lambda _: False
    ) -> HistoricoDeQualificacoes:
        def atuais(ws: str, referencias: tuple[Referencia, ...]) -> list[Referencia]:
            lidas = (self._atual(ws, r) for r in referencias if not ignorar(r))
            return [r for r in lidas if r is not None]

        return HistoricoDeQualificacoes(
            self.arm.qualificacoes, atuais, agora=self._agora, novo_id=self._novo_id
        )

    def _atual(self, ws: str, referencia: Referencia) -> Referencia | None:
        """A referência como está agora; `None` se sumiu ou se a chave foi descartada."""
        if referencia.tipo is TipoDeReferencia.EVIDENCE:
            evidencia = self._evidencias.obter_evidencia(ws, referencia.id)
            if evidencia is None:
                return None
            atual = Referencia(referencia.tipo, referencia.id, evidencia.trecho_sha256)
            if atual == referencia:
                return atual
            return referencia if self._confirma(referencia) else atual
        claim = self._evidencias.obter_claim(ws, referencia.id)
        if claim is None:
            return None
        chave = self.arm.chaves_de_marca.obter(ws, claim.alvo.tipo, claim.alvo.id)
        if chave is None:
            return None
        situacao = self._situacao_do_claim(ws, referencia.id)
        return Referencia(
            referencia.tipo, referencia.id, gates.marca_no_gate(situacao, chave)
        )

    def site_lido(self, alvo: Alvo) -> confirmacao_de_site.SiteLido | None:
        """O site do alvo na análise mais nova (#372); `None` sem análise."""
        preparada = self._db.ultima_preparacao(Passo.PREPARAR, alvo.tipo, alvo.id)
        if preparada is None:
            return None
        analise, escopo, _, resultado = preparada
        return self._ler_site(alvo, analise, self._origem(escopo)[2], resultado)

    def _ler_site(
        self,
        alvo: Alvo,
        analise: str,
        origens: list[str],
        resultado: Any,
        *,
        vigente: bool = True,
    ) -> confirmacao_de_site.SiteLido:
        plano = resultado["conteudo"]
        cnpj = plano["resolucao"]["cnpj"]
        return confirmacao_de_site.ler_site(
            self.arm,
            self.ws,
            alvo,
            cnpj,
            plano["snapshot_ids"],
            [
                item
                for run in (analise, *origens)
                for item in self._db.resultados_da_analise(run, Passo.CLAIMS)
            ],
            analise=analise,
            corrigido=lambda dominio: (
                vigente and self._correcao(alvo, cnpj, dominio) is not None
            ),
            posteriores=lambda depois_de: self._leituras(alvo, depois_de),
        )

    def _leituras(
        self, alvo: Alvo, depois_de: str | None = None
    ) -> Iterator[confirmacao_de_site.SiteLido]:
        """As leituras do site do alvo. A análise refeita (#326) não lê o site de novo."""
        for analise, escopo, resultado in self._db.preparacoes_do_alvo(
            Passo.PREPARAR, alvo.tipo, alvo.id, depois_de
        ):
            if reanalise.ler_escopo(escopo) is None:
                yield self._ler_site(alvo, analise, [], resultado, vigente=False)

    def _correcao(
        self, alvo: Alvo, cnpj: str | None, dominio: str | None
    ) -> Evidence | None:
        """A correção humana que ainda vale para o CNPJ lido no site do alvo neste domínio.

        Conta a mais recente entre os Claims de CNPJ de qualquer leitura do domínio. Se ela
        aponta outro CNPJ, devolve um trecho do Claim corrigido; gate, leitura e rotas usam esta.
        """
        esperado = gates.cnpj_normalizado(cnpj)
        if esperado is None or dominio is None:
            return None
        revisados = {}
        for s in self._claims(alvo):
            if s.claim.campo == "cnpj":
                versoes = self._evidencias.historico(self.ws, s.claim.claim_id)
                if len(versoes) > 1:
                    revisados[s.claim.claim_id] = (versoes[-1], s)
        if not revisados:
            return None
        lidos: set[str] = set()
        for analise, _, resultado in self._db.preparacoes_do_alvo(
            Passo.PREPARAR, alvo.tipo, alvo.id
        ):
            snapshots = resultado["conteudo"]["snapshot_ids"]
            if dominio in self._db.dominios_dos_snapshots(snapshots):
                lidos.update(
                    r["claim_id"]
                    for item in self._db.resultados_da_analise(analise, Passo.CLAIMS)
                    for r in item["conteudo"]["registradas"]
                )
        no_dominio = [par for claim, par in revisados.items() if claim in lidos]
        if not no_dominio:
            return None
        # No mesmo instante, fica a que aponta outro CNPJ.
        versao, situacao = max(
            no_dominio,
            key=lambda par: (
                datetime.fromisoformat(par[0].em),
                gates.cnpj_normalizado(par[0].valor) != esperado,
            ),
        )
        if gates.cnpj_normalizado(versao.valor) in (None, esperado):
            return None
        trechos = self._evidencias.evidencias_do_claim(self.ws, situacao.claim.claim_id)
        return trechos[-1].evidencia if trechos else None

    def _confirmacao(
        self, site: confirmacao_de_site.SiteLido | None
    ) -> confirmacao_de_site.ConfirmacaoVigente | None:
        if site is None:
            return None
        return confirmacao_de_site.vigente(
            site, self._evidencias, self._frescor, self._agora()
        )

    def _confirma(self, referencia: Referencia) -> bool:
        """A marca é a da confirmação que ainda vale para a unidade dela."""
        for linha in self.arm.confirmacoes_de_site.listar_da_evidencia(
            self.ws, referencia.id
        ):
            alvo = Alvo("establishment", linha["establishment_id"])
            vale = self._confirmacao(self.site_lido(alvo))
            if vale is not None and vale.marca == referencia.marca:
                return True
        return False

    def _ranking_vigente(self, oferta_id: str) -> RankingGravado | None:
        return _uma_vez(
            None if self._lido is None else self._lido.rankings,
            oferta_id,
            lambda: self._rankings.vigente(self.ws, oferta_id),
        )

    def _situacao(
        self, alvo: Alvo, oferta_id: str, bloqueios: tuple[BloqueioGravado, ...]
    ) -> Situacao | None:
        return _uma_vez(
            None if self._lido is None else self._lido.situacoes,
            (alvo, oferta_id, bloqueios),
            lambda: self._conferir(alvo, oferta_id, bloqueios),
        )

    def _conferir(
        self, alvo: Alvo, oferta_id: str, bloqueios: tuple[BloqueioGravado, ...]
    ) -> Situacao | None:
        """A qualificação gravada contra o que o banco mostra agora."""
        historico = self._historico()
        lida = historico.vigente(self.ws, alvo, oferta_id)
        if lida is None:
            return None
        if lida.estado is not Estado.ACTIONABLE:
            return Situacao(lida, lida.estado)
        coleta = self._coletar(alvo, oferta_id, lida.icp, bloqueios)
        if coleta is None:
            return Situacao(lida, Estado.STALE)
        chave = (
            self.arm.chaves_de_marca.obter(self.ws, alvo.tipo, alvo.id) or _SEM_CHAVE
        )
        agora = self._montar(coleta.dados, chave).entrada
        if agora.bloqueios is not None and agora.bloqueios.bloqueado:
            return Situacao(lida, Estado.BLOCKED)
        if coleta.dados.oportunidade_vencida:
            # A oferta mudou ou saiu do Portfólio: até a Reanalisar, não é acionável (#499).
            mudada = StaleQualification(
                **{f.name: getattr(lida, f.name) for f in fields(Qualification)},
                motivos_de_stale=(MotivoDeStale.REFERENCIA_MUDOU,),
            )
            return Situacao(mudada, Estado.STALE)
        if agora.identidade is None or agora.identidade.atendido is not True:
            # A identidade cita a Evidence, que não muda quando uma pessoa corrige o CNPJ.
            identidade = {
                r
                for g in lida.gates
                if g.gate is Gate.IDENTIDADE
                for r in g.referencias
            }
            lida = self._historico(identidade.__contains__).vigente(
                self.ws, alvo, oferta_id
            )
            assert lida is not None  # noqa: S101 — a mesma linha, na mesma transação
            return Situacao(lida, lida.estado)
        if agora.bloqueios is None or agora.bloqueios.atendido is not True:
            # Contato que já não dá para conferir não vale como contato livre.
            return Situacao(lida, Estado.STALE)
        return Situacao(lida, lida.estado)

    def _candidato(
        self, qualificacao: Qualification, bloqueios: tuple[BloqueioGravado, ...]
    ) -> Candidato:
        coleta = self._coletar(
            qualificacao.alvo, qualificacao.oferta_id, qualificacao.icp, bloqueios
        )
        assert coleta is not None  # noqa: S101 — acionável foi conferido nesta transação
        chave = self.arm.chaves_de_marca.obter(
            self.ws, qualificacao.alvo.tipo, qualificacao.alvo.id
        )
        montada = self._montar(coleta.dados, chave or _SEM_CHAVE)
        oportunidade = coleta.oportunidade
        cobertura = None
        if coleta.dados.tipo_negocio is not None:
            avaliada = avaliar_cobertura(coleta.dados.tipo_negocio, coleta.dados.claims)
            grupos = [g.cobertura for g in avaliada.grupos if g.cobertura is not None]
            cobertura = (
                sum(c for c, _ in grupos),
                sum(a for _, a in grupos),
                avaliada.evidencias,
            )
        return candidato_da_qualificacao(
            qualificacao,
            montada,
            sinais=len(oportunidade.oportunidade.sinais) if oportunidade else 0,
            teto_de_sinais=self._teto,
            cobertura=cobertura,
        )

    def _bloqueios(self) -> tuple[BloqueioGravado, ...]:
        bloqueios: tuple[BloqueioGravado, ...] = self._listas.historico_de_bloqueios(
            self.ws
        )
        return bloqueios

    def _montar(self, dados: gates.DadosDaMontagem, chave: bytes) -> gates.Montada:
        return gates.montar(
            dados, chave_de_marca=chave, politica=self._frescor, em=self._agora()
        )

    def _claims(self, alvo: Alvo) -> tuple[SituacaoPorPolitica, ...]:
        return tuple(
            self._situacao_do_claim(self.ws, linha["claim_id"])
            for linha in self.arm.evidencias.listar_claims_do_alvo(
                self.ws, alvo.tipo, alvo.id
            )
        )

    def _situacao_do_claim(self, ws: str, claim_id: str) -> SituacaoPorPolitica:
        return _uma_vez(
            None if self._lido is None else self._lido.claims,
            (ws, claim_id),
            lambda: self._evidencias.situacao_por_politica(
                ws, claim_id, politica=self._frescor
            ),
        )

    def _portfolio(self) -> Sequence[OfertaAnalisada]:
        """As ofertas do Portfólio; numa leitura em lote, lidas uma vez só (#499)."""
        if self._lido is None:
            return self._ofertas()
        if self._lido.ofertas is None:
            self._lido.ofertas = self._ofertas()
        return self._lido.ofertas

    def _coletar(
        self,
        alvo: Alvo,
        oferta_id: str,
        icp: Icp,
        bloqueios: tuple[BloqueioGravado, ...],
    ) -> _Coleta | None:
        """O que está gravado, com o ICP pedido.

        Numa leitura em lote, o banco é lido uma vez por alvo e oferta, qualquer que seja o ICP:
        a prévia confere o estado de hoje e calcula o do rascunho (#499).
        """
        coleta = _uma_vez(
            None if self._lido is None else self._lido.coletas,
            (alvo, oferta_id, bloqueios),
            lambda: self._colher(alvo, oferta_id, bloqueios),
        )
        if coleta is None:
            return None
        return replace(coleta, dados=replace(coleta.dados, icp=icp))

    def _colher(
        self, alvo: Alvo, oferta_id: str, bloqueios: tuple[BloqueioGravado, ...]
    ) -> _Coleta | None:
        preparada = self._db.ultima_preparacao(Passo.PREPARAR, alvo.tipo, alvo.id)
        if preparada is None:
            return None
        analise, escopo, criada_em, resultado = preparada
        plano = resultado["conteudo"]
        investigacao, criada_na_origem, origens = self._origem(escopo)
        analises = [analise, *origens]
        criada_em = criada_na_origem or criada_em
        do_site = frozenset(
            r["claim_id"]
            for run in analises
            for item in self._db.resultados_da_analise(run, Passo.CLAIMS)
            for r in item["conteudo"]["registradas"]
        )
        dominios = self._db.dominios_dos_snapshots(plano["snapshot_ids"])
        gravada = self._oportunidades.vigente(self.ws, alvo, oferta_id)
        fit, oportunidade = None, None
        evidencias_do_fit: tuple[Evidence, ...] = ()
        vencida: bool | None = None
        briefing = None
        if gravada is not None:
            oportunidade = gravada.oportunidade
            ofertas = [o for o in self._portfolio() if o.oferta_id == oferta_id]
            # Oferta que saiu do Portfólio também vence a análise.
            vencida = not ofertas or any(
                m.oportunidade_id == oportunidade.oportunidade_id
                for m in self._oportunidades.ofertas_mudadas(self.ws, ofertas)
            )
            briefing = oportunidade.oferta_id if gravada.briefing else None
            lidas = [
                self._evidencias.obter_evidencia(self.ws, i)
                for i in gravada.fit.evidence_ids
            ]
            if oportunidade.fit_estado == "pontuado" and all(lidas):
                fit = FitDaOferta(
                    self.ws,
                    alvo,
                    oferta_id,
                    "pontuado",
                    oportunidade.fit_nota,
                    criterios=oportunidade.fit_criterios,
                )
                evidencias_do_fit = tuple(e for e in lidas if e is not None)
        tipo = plano["tipo_negocio"]
        site = self.site_lido(alvo)
        vale = self._confirmacao(site)
        dados = gates.DadosDaMontagem(
            workspace_id=self.ws,
            alvo=alvo,
            oferta_id=oferta_id,
            cnpj=plano["resolucao"]["cnpj"],
            company_id=plano["resolucao"]["company_id"],
            dominio_do_site=self._dominio(alvo, dominios, bloqueios),
            tipo_negocio=None if tipo is None else TipoDeNegocio(tipo),
            claims=self._claims(alvo),
            claims_do_site=do_site,
            fit=fit,
            evidencias_do_fit=evidencias_do_fit,
            oportunidade=oportunidade,
            oportunidade_vencida=vencida,
            oferta_do_briefing=briefing,
            # Nada do que é gravado hoje diz que a empresa não tem site: sem domínio é "não sei".
            sem_site=False,
            bloqueios=tuple(b.bloqueio for b in bloqueios if b.bloqueio.ativo),
            confirmacao=None
            if vale is None
            else gates.ConfirmacaoDoSite(vale.evidencia, vale.marca, vale.vence_em),
            correcao=None
            if site is None
            else self._correcao(alvo, plano["resolucao"]["cnpj"], site.dominio),
            contato_apagado=self._evidencias.contato_apagado(self.ws, alvo),
        )
        return _Coleta(dados, investigacao, datetime.fromisoformat(criada_em), gravada)

    def _origem(self, escopo: str) -> tuple[str, str | None, list[str]]:
        """A investigação por trás do escopo de uma preparação.

        A análise refeita (#326) não tem investigação nem Claims próprios: vêm da origem. Devolve
        também o instante da preparação de origem e as análises percorridas até ela.
        """
        criada_em, analises = None, []
        while pedido := reanalise.ler_escopo(escopo):
            analises.append(pedido.origem)
            origem = self._db.escopo_da_preparacao(pedido.origem, Passo.PREPARAR)
            assert origem is not None  # noqa: S101 — a reanálise só nasce de uma concluída
            escopo, criada_em = origem
        return escopo, criada_em, analises

    def _dominio(
        self,
        alvo: Alvo,
        dominios: Sequence[str],
        bloqueios: tuple[BloqueioGravado, ...],
    ) -> str | None:
        """O domínio conferido nos bloqueios: entre vários lidos, o bloqueado vem primeiro."""
        de_dominio = tuple(
            b.bloqueio
            for b in bloqueios
            if b.bloqueio.ativo and b.bloqueio.tipo is TipoDeBloqueio.DOMINIO
        )
        for dominio in dominios:
            contatos = ContatosDoAlvo((dominio,), (), ())
            if tipos_bloqueados(
                de_dominio, self.ws, alvo, company_id=alvo.id, contatos=contatos
            ):
                return dominio
        return dominios[0] if dominios else None

    def _politica(self, historico: HistoricoDeQualificacoes) -> QualificationPolicy:
        """A ativa, de quem quer que seja. Na primeira vez, cria e ativa a do sistema."""
        ativa = historico.politica_ativa(self.ws)
        if ativa is not None:
            return ativa
        versao = 1
        while self.arm.qualificacoes.obter_versao(
            self.ws, "politica", POLITICA_INICIAL, versao
        ):
            # Rascunho de uma pessoa fica como está.
            versao += 1
        nova = QualificationPolicy(self.ws, POLITICA_INICIAL, versao, self._nota_minima)
        historico.gravar_politica(nova)
        historico.ativar_politica(
            self.ws, POLITICA_INICIAL, versao, autor=AUTOR_DO_SISTEMA
        )
        return nova

    def _validade_sem_referencia(self, coleta: _Coleta) -> datetime:
        """Sem referência, a validade conta da análise, em períodos: repetir não muda a data."""
        periodo = timedelta(days=self._frescor.padrao)
        vence, agora = coleta.analisada_em + periodo, self._agora()
        while vence < agora:
            vence += periodo
        return vence
