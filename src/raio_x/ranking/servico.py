"""Grava e relê os pesos e o ranking, com histórico (#433, parte B da #327).

A gravação ordena pelas regras de `ranquear` com os pesos ativos, em vez de aceitar um resultado
pronto. A leitura nunca grava. O relógio vem de quem chama. Contrato: `docs/engenharia/ranking.md`.
"""

import hashlib
import json
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from raio_x.empresas import Alvo, validar_workspace
from raio_x.erros import RegistroImutavel
from raio_x.observacoes import Linha
from raio_x.ranking.armazenamento import ArmazenamentoRankings
from raio_x.ranking.configuracao import ler_pesos_iniciais
from raio_x.ranking.erros import CodigoDeRecusa, RankingRecusado, exigir
from raio_x.ranking.motor import (
    Colocado,
    Contribuicao,
    Incompleto,
    RankingResult,
    ranquear,
)
from raio_x.ranking.tipos import (
    Candidato,
    Componente,
    Pesos,
    RankingPolicy,
    Referencia,
    TipoDeReferencia,
    Unidade,
    VersaoDaQualificacao,
    VersaoDoIcp,
)

# Muda quando a mesma coorte puder dar outro resultado.
VERSAO_DAS_REGRAS = 1
# Os pesos criados na primeira vez, por `garantir_pesos_iniciais`.
POLITICA_INICIAL = "pesos"
AUTOR_DO_SISTEMA = "sistema"
MAXIMO_DO_AUTOR = 200
# O maior INTEGER do SQLite.
MAIOR_INTEIRO = 2**63 - 1


@dataclass(frozen=True, slots=True)
class Ativacao:
    """Quem pôs uma versão dos pesos em uso, e quando."""

    id: str
    versao: int
    autor: str
    em: datetime


@dataclass(frozen=True, slots=True)
class RankingGravado:
    """O ranking como foi gravado.

    `resultado.fora_da_ordem` vem vazio: quem não é `actionable` não é gravado. `qualificacoes` diz
    qual qualificação sustenta cada alvo.
    """

    ranking_id: str
    oferta_id: str
    criado_em: datetime
    resultado: RankingResult
    qualificacoes: Mapping[Alvo, str]


@dataclass(frozen=True, slots=True)
class RegistroDoRanking:
    """`criado` é falso quando a mesma coorte já estava gravada."""

    ranking: RankingGravado
    criado: bool


def _novo_id() -> str:
    return uuid4().hex


def _texto(valor: object) -> str:
    """Texto não vazio que cabe em UTF-8; sem isso, o SQLite não o guarda nem o procura."""
    if not isinstance(valor, str) or not valor.strip():
        raise RankingRecusado(CodigoDeRecusa.ENTRADA_INVALIDA)
    try:
        valor.encode("utf-8")
    except UnicodeEncodeError:
        raise RankingRecusado(CodigoDeRecusa.ENTRADA_INVALIDA) from None
    return valor


def _versao(valor: object) -> int:
    if type(valor) is not int or not 1 <= valor <= MAIOR_INTEIRO:
        raise RankingRecusado(CodigoDeRecusa.ENTRADA_INVALIDA)
    return valor


@contextmanager
def _lendo() -> Iterator[None]:
    """Linha que não forma um objeto do Domínio é recusada, sem repetir o valor lido."""
    try:
        yield
    except (KeyError, TypeError, ValueError, InvalidOperation):
        raise RankingRecusado(CodigoDeRecusa.LINHA_ADULTERADA) from None


def _json(conteudo: object) -> str:
    return json.dumps(conteudo, sort_keys=True, separators=(",", ":"))


def _sha256(conteudo: object) -> str:
    return hashlib.sha256(_json(conteudo).encode("ascii")).hexdigest()


def _sem(linha: Linha, *fora: str) -> Linha:
    return {c: v for c, v in linha.items() if c not in fora}


def _em_ordem(itens: list[Linha]) -> list[Linha]:
    return sorted(itens, key=lambda x: (x["alvo_tipo"], x["alvo_id"]))


def _chave_da_coorte(
    politica: RankingPolicy, resultado: Linha, itens: list[Linha]
) -> str:
    """Hash de tudo o que define o ranking; ids e instante da gravação ficam fora."""
    return _sha256(
        {
            "regras": VERSAO_DAS_REGRAS,
            "pesos": [politica.pesos.de(c) for c in Componente],
            "resultado": _sem(
                resultado,
                "ranking_id",
                "criado_em",
                "chave_da_coorte",
                "conteudo_sha256",
            ),
            "itens": [_sem(x, "ranking_id") for x in _em_ordem(itens)],
        }
    )


def _impressao(politica: RankingPolicy, resultado: Linha, itens: list[Linha]) -> str:
    return _sha256(
        {
            "pesos": [politica.pesos.de(c) for c in Componente],
            "resultado": _sem(resultado, "conteudo_sha256"),
            "itens": _em_ordem(itens),
        }
    )


def _contribuicoes_em_json(contribuicoes: tuple[Contribuicao, ...]) -> str:
    return _json(
        [
            {
                "componente": c.componente.value,
                "valor": str(c.valor),
                "peso": c.peso,
                "pontos": str(c.pontos),
                "referencias": [[r.tipo.value, r.id] for r in c.referencias],
            }
            for c in contribuicoes
        ]
    )


def _contribuicoes_lidas(texto: str) -> tuple[Contribuicao, ...]:
    return tuple(
        Contribuicao(
            Componente(c["componente"]),
            Decimal(c["valor"]),
            c["peso"],
            Decimal(c["pontos"]),
            tuple(Referencia(TipoDeReferencia(t), i) for t, i in c["referencias"]),
        )
        for c in json.loads(texto)
    )


def _itens(
    resultado: RankingResult, ranking_id: str, qualificacoes: Mapping[Alvo, str]
) -> list[Linha]:
    colocados: list[tuple[Colocado | Incompleto, Linha]] = [
        (
            x,
            {
                "posicao": x.posicao,
                "incompleto": 0,
                "pontos": str(x.pontos),
                "nota": str(x.nota),
            },
        )
        for x in resultado.ordem
    ]
    colocados += [
        (x, {"posicao": None, "incompleto": 1, "pontos": None, "nota": None})
        for x in resultado.incompletos
    ]
    linhas = []
    for item, numeros in colocados:
        alvo = item.unidade.alvo
        linhas.append(
            {
                "workspace_id": item.unidade.workspace_id,
                "ranking_id": ranking_id,
                "alvo_tipo": alvo.tipo,
                "alvo_id": alvo.id,
                # Acionável sem a qualificação que o sustenta não é gravado.
                "qualification_id": _texto(qualificacoes.get(alvo)),
                "contribuicoes": _contribuicoes_em_json(item.contribuicoes),
                **numeros,
            }
        )
    return linhas


class HistoricoDeRankings:
    """Pesos e rankings de um banco. O relógio vem de quem chama."""

    def __init__(
        self,
        armazenamento: ArmazenamentoRankings,
        *,
        agora: Callable[[], datetime],
        novo_id: Callable[[], str] = _novo_id,
    ) -> None:
        self._arm = armazenamento
        self._agora = agora
        self._novo_id = novo_id

    def _instante(self) -> str:
        agora = self._agora()
        exigir(isinstance(agora, datetime) and agora.utcoffset() is not None)
        return agora.astimezone(UTC).isoformat()

    # ------------------------------------------------------------------ pesos
    def gravar_pesos(self, politica: RankingPolicy) -> bool:
        """`False` se a versão já existe igual. Com outros pesos, `RegistroImutavel`."""
        exigir(isinstance(politica, RankingPolicy))
        ws = validar_workspace(politica.workspace_id)
        policy_id, versao = _texto(politica.policy_id), _versao(politica.versao)
        dados: Linha = {c.value: politica.pesos.de(c) for c in Componente}
        criada = self._arm.inserir_versao(
            ws, policy_id, versao, dados | {"criado_em": self._instante()}
        )
        if self.obter_pesos(ws, policy_id, versao) != politica:
            raise RegistroImutavel(
                "Esta versão já existe com outro conteúdo; crie outra versão."
            )
        return criada

    def obter_pesos(
        self, workspace_id: str, policy_id: str, versao: int
    ) -> RankingPolicy | None:
        ws = validar_workspace(workspace_id)
        linha = self._arm.obter_versao(ws, _texto(policy_id), _versao(versao))
        if linha is None:
            return None
        with _lendo():
            pesos = Pesos(**{c.value: linha[c.value] for c in Componente})
            return RankingPolicy(ws, policy_id, versao, pesos)

    def ativar_pesos(
        self, workspace_id: str, policy_id: str, versao: int, *, autor: str
    ) -> Ativacao:
        """Põe a versão em uso no Workspace e devolve a ativação que vale."""
        ws = validar_workspace(workspace_id)
        exigir(len(_texto(autor)) <= MAXIMO_DO_AUTOR)
        self._arm.ativar(
            ws,
            _texto(policy_id),
            _versao(versao),
            autor=autor,
            em=self._instante(),
        )
        return self.ativacoes_dos_pesos(ws)[-1]

    def ativacoes_dos_pesos(self, workspace_id: str) -> tuple[Ativacao, ...]:
        """Por ordem de gravação; a última é a ativa."""
        linhas = self._arm.listar_ativacoes(validar_workspace(workspace_id))
        with _lendo():
            return tuple(
                Ativacao(
                    x["policy_id"],
                    x["versao"],
                    x["autor"],
                    datetime.fromisoformat(x["em"]),
                )
                for x in linhas
            )

    def pesos_ativos(self, workspace_id: str) -> RankingPolicy | None:
        """Só lê: `None` se o Workspace ainda não tem pesos em uso."""
        ativacoes = self.ativacoes_dos_pesos(workspace_id)
        if not ativacoes:
            return None
        return self._pesos_gravados(
            workspace_id, ativacoes[-1].id, ativacoes[-1].versao
        )

    def _pesos_gravados(self, ws: str, policy_id: str, versao: int) -> RankingPolicy:
        politica = self.obter_pesos(ws, policy_id, versao)
        if politica is None:
            raise RankingRecusado(CodigoDeRecusa.LINHA_ADULTERADA)
        return politica

    def garantir_pesos_iniciais(self, workspace_id: str) -> RankingPolicy:
        """Os pesos ativos. Na primeira vez, grava e ativa a versão 1 com autor `sistema`."""
        ativos = self.pesos_ativos(workspace_id)
        if ativos is None:
            iniciais = RankingPolicy(
                workspace_id, POLITICA_INICIAL, 1, ler_pesos_iniciais().pesos
            )
            self.gravar_pesos(iniciais)
            # Se outra chamada ativou algo nesse meio tempo, vale o que ela ativou.
            self._arm.ativar(
                iniciais.workspace_id,
                iniciais.policy_id,
                iniciais.versao,
                autor=AUTOR_DO_SISTEMA,
                em=self._instante(),
                so_a_primeira=True,
            )
            ativos = self.pesos_ativos(workspace_id)
        if ativos is None:
            raise RankingRecusado(CodigoDeRecusa.LINHA_ADULTERADA)
        return ativos

    # ------------------------------------------------------------------ ranking
    def gravar(
        self,
        workspace_id: str,
        oferta_id: str,
        candidatos: Iterable[Candidato],
        *,
        qualificacoes: Mapping[Alvo, str],
    ) -> RegistroDoRanking:
        """Ordena a coorte da oferta com os pesos ativos e grava o resultado.

        `qualificacoes` dá o id da qualificação de cada candidato `actionable`; o banco confere que
        ela é `actionable`, do alvo, da oferta e das mesmas versões. Com a mesma coorte e os mesmos
        pesos, devolve o ranking que já existe, que volta a ser o vigente se não era.
        """
        ws = validar_workspace(workspace_id)
        oferta = _texto(oferta_id)
        coorte = tuple(candidatos)
        exigir(
            bool(coorte)
            and all(
                isinstance(c, Candidato)
                and (c.unidade.workspace_id, c.unidade.oferta_id) == (ws, oferta)
                for c in coorte
            )
        )
        while True:
            feito = self._gravar_com(
                self.garantir_pesos_iniciais(ws), oferta, coorte, qualificacoes
            )
            # `None`: ativaram outros pesos no meio da gravação. Ordena de novo com eles.
            if feito is not None:
                return RegistroDoRanking(self._existente(ws, feito[0]), feito[1])

    def _gravar_com(
        self,
        politica: RankingPolicy,
        oferta: str,
        coorte: tuple[Candidato, ...],
        qualificacoes: Mapping[Alvo, str],
    ) -> tuple[str, bool] | None:
        ws = politica.workspace_id
        resultado = ranquear(politica, coorte)
        icp, qualificacao = resultado.icp, resultado.qualificacao
        if icp is None or qualificacao is None:
            raise RankingRecusado(CodigoDeRecusa.ENTRADA_INVALIDA)
        ranking_id = self._novo_id()
        itens = _itens(resultado, ranking_id, qualificacoes)
        linha: Linha = {
            "workspace_id": ws,
            "ranking_id": ranking_id,
            "oferta_id": oferta,
            "policy_id": politica.policy_id,
            "versao": politica.versao,
            "icp_id": _texto(icp.icp_id),
            "icp_versao": _versao(icp.versao),
            "icp_tem_opcional": int(icp.tem_opcional),
            "qualificacao_policy_id": _texto(qualificacao.policy_id),
            "qualificacao_policy_versao": _versao(qualificacao.versao),
            "criado_em": self._instante(),
        }
        linha["chave_da_coorte"] = _chave_da_coorte(politica, linha, itens)
        linha["conteudo_sha256"] = _impressao(politica, linha, itens)
        return self._arm.gravar_ranking(ws, linha, itens)

    def obter(self, workspace_id: str, ranking_id: str) -> RankingGravado | None:
        return self._ler(validar_workspace(workspace_id), _texto(ranking_id))

    def historico(
        self, workspace_id: str, oferta_id: str
    ) -> tuple[RankingGravado, ...]:
        """Todos os da oferta; o último é o vigente."""
        ws = validar_workspace(workspace_id)
        ids = self._arm.listar_rankings(ws, _texto(oferta_id))
        return tuple(self._existente(ws, i) for i in ids)

    def vigente(self, workspace_id: str, oferta_id: str) -> RankingGravado | None:
        ws = validar_workspace(workspace_id)
        ids = self._arm.listar_rankings(ws, _texto(oferta_id))
        return self._existente(ws, ids[-1]) if ids else None

    def _existente(self, ws: str, ranking_id: str) -> RankingGravado:
        lido = self._ler(ws, ranking_id)
        if lido is None:
            raise RankingRecusado(CodigoDeRecusa.LINHA_ADULTERADA)
        return lido

    def _ler(self, ws: str, ranking_id: str) -> RankingGravado | None:
        linhas = self._arm.obter_ranking(ws, ranking_id)
        if linhas is None:
            return None
        x, itens = linhas
        with _lendo():
            politica = self._pesos_gravados(ws, x["policy_id"], x["versao"])
            exigir(
                _impressao(politica, x, itens) == x["conteudo_sha256"],
                CodigoDeRecusa.LINHA_ADULTERADA,
            )
            return _refazer(politica, x, itens)


def _refazer(politica: RankingPolicy, x: Linha, itens: list[Linha]) -> RankingGravado:
    ws, oferta = x["workspace_id"], x["oferta_id"]
    icp = VersaoDoIcp(x["icp_id"], x["icp_versao"], bool(x["icp_tem_opcional"]))
    componentes = tuple(
        c for c in Componente if c is not Componente.ICP_OPCIONAL or icp.tem_opcional
    )
    ordem: list[Colocado] = []
    incompletos: list[Incompleto] = []
    qualificacoes: dict[Alvo, str] = {}
    for item in _em_ordem(itens):
        unidade = Unidade(ws, Alvo(item["alvo_tipo"], item["alvo_id"]), oferta)
        qualificacoes[unidade.alvo] = item["qualification_id"]
        contribuicoes = _contribuicoes_lidas(item["contribuicoes"])
        if item["incompleto"]:
            presentes = {c.componente for c in contribuicoes}
            faltam = tuple(c for c in componentes if c not in presentes)
            incompletos.append(Incompleto(unidade, faltam, contribuicoes))
        else:
            ordem.append(
                Colocado(
                    item["posicao"],
                    unidade,
                    Decimal(item["nota"]),
                    Decimal(item["pontos"]),
                    contribuicoes,
                )
            )
    resultado = RankingResult(
        politica=politica,
        icp=icp,
        qualificacao=VersaoDaQualificacao(
            x["qualificacao_policy_id"], x["qualificacao_policy_versao"]
        ),
        componentes=componentes,
        soma_dos_pesos=sum(politica.pesos.de(c) for c in componentes),
        ordem=tuple(sorted(ordem, key=lambda c: c.posicao)),
        incompletos=tuple(incompletos),
    )
    return RankingGravado(
        x["ranking_id"],
        oferta,
        datetime.fromisoformat(x["criado_em"]),
        resultado,
        qualificacoes,
    )
