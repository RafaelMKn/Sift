"""A pessoa confirma que um site sem CNPJ é da empresa (#372).

A confirmação é o dado do gate `identidade`: nome, motivo e um trecho já lido no site. Se ela
vale é calculado a cada leitura sobre o que está gravado, sem rede e sem IA. Nome e motivo não
vão a log, erro nem `repr`. Contrato: `docs/engenharia/gates-da-qualificacao.md`.
"""

import hashlib
import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.empresas import Alvo, validar_workspace
from raio_x.erros import ConteudoApagado
from raio_x.evidencias import Evidence, ServicoEvidencias
from raio_x.evidencias.servico import recortes_do_site
from raio_x.execucao.confirmacao_de_site_modelo import (
    Confirmacao,
    ConfirmacaoRecusada,
    LeituraParaConfirmar,
    TrechoAceito,
)
from raio_x.execucao.eventos import agora_utc, novo_id as _novo_id
from raio_x.frescor import PoliticaFrescor
from raio_x.verificacao_evidencia import _textos_pagina, trecho_na_pagina

__all__ = [
    "Confirmacao",
    "ConfirmacaoRecusada",
    "ConfirmacaoVigente",
    "ServicoDeConfirmacao",
    "SiteLido",
    "ler_site",
    "marca",
    "vigente",
]

MAX_NOME = 200
MAX_MOTIVO = 2000
_SEM_CNPJ = "sem_cnpj"


@dataclass(frozen=True, slots=True)
class _Pagina:
    url: str
    html: str = field(repr=False)
    capturado_em: datetime


@dataclass(frozen=True, slots=True)
class SiteLido:
    """O site do alvo numa análise. `motivo`: por que o que foi lido não permite confirmar."""

    alvo: Alvo
    dominio: str | None = field(repr=False)
    motivo: str | None
    arm: ArmazenamentoSqlite = field(repr=False)
    workspace_id: str
    snapshot_ids: tuple[str, ...]
    analise: str = ""
    # Situações dos itens de Claims; vazio, o site não foi lido.
    situacoes: frozenset[str] = frozenset()
    # As leituras do mesmo alvo criadas depois da análise dada; sem ela, todas.
    posteriores: Callable[[str | None], Iterable["SiteLido"]] = field(
        default=lambda _: (), repr=False
    )
    # Quando acabou de ser lida a última página com CNPJ; `None` sem CNPJ ou sem o instante.
    cnpj_em: datetime | None = None

    def encerra(self, dominio: str, evidencia: Evidence) -> bool:
        """Se esta leitura encerra uma confirmação: CNPJ no site, outro domínio ou sem o trecho.

        Leitura que não leu o site não encerra nada.
        """
        if self.dominio is None or not self.situacoes:
            return False
        return (
            self.dominio != dominio
            or self.situacoes != {_SEM_CNPJ}
            or self.lido_em(evidencia) is None
        )

    def mostrou_cnpj_depois(self, dominio: str, em: datetime) -> bool:
        """Se uma página do domínio com CNPJ só acabou de ser lida depois de `em` (#499).

        A ordem de criação não basta: uma análise que já existia pode concluir depois.
        """
        return (
            self.dominio == dominio and self.cnpj_em is not None and self.cnpj_em > em
        )

    def dominio_do_snapshot(self, snapshot_id: str) -> str | None:
        snapshot = self.arm.observacoes.obter_snapshot(self.workspace_id, snapshot_id)
        if snapshot is None:
            return None
        ocorrencia = self.arm.observacoes.obter_ocorrencia(
            self.workspace_id, snapshot["occurrence_id"]
        )
        if ocorrencia is None or ocorrencia["recurso_tipo"] != "dominio":
            return None
        return str(ocorrencia["recurso_valor"])

    def _pagina(self, snapshot_id: str) -> _Pagina | None:
        obs, ws = self.arm.observacoes, self.workspace_id
        if self.dominio_do_snapshot(snapshot_id) != self.dominio:
            return None
        snapshot = obs.obter_snapshot(ws, snapshot_id)
        assert snapshot is not None  # noqa: S101 — o domínio veio dele
        ocorrencia = obs.obter_ocorrencia(ws, snapshot["occurrence_id"])
        assert ocorrencia is not None  # noqa: S101 — idem
        try:
            conteudo = obs.ler_conteudo(ws, snapshot["sha256"])
        except ConteudoApagado:
            return None  # A empresa segue legível; a página só não conta mais (#477).
        if (
            conteudo is None
            or hashlib.sha256(conteudo).hexdigest() != snapshot["sha256"]
        ):
            return None
        return _Pagina(
            str(ocorrencia["referencia_de_origem"]),
            conteudo.decode("utf-8", errors="replace"),
            datetime.fromisoformat(snapshot["capturado_em"]),
        )

    @property
    def permite(self) -> bool:
        return self.motivo is None

    def impedimento(self, politica: PoliticaFrescor, em: datetime) -> str | None:
        """A única regra do `POST`, do `GET` e do aviso na leitura; `None` se pode confirmar."""
        if self.motivo is not None:
            return self.motivo
        capturas = [
            pagina.capturado_em
            for pagina in map(self._pagina, self.snapshot_ids)
            if pagina is not None
        ]
        if not capturas:
            return "site_nao_lido"
        return (
            None
            if _no_prazo(politica, max(capturas), em) is not None
            else "leitura_vencida"
        )

    def aceita(self, politica: PoliticaFrescor, em: datetime) -> bool:
        return self.impedimento(politica, em) is None

    def vence_em(
        self, evidencia: Evidence, politica: PoliticaFrescor, em: datetime
    ) -> datetime | None:
        """Se o trecho vale para confirmar: até quando; `None` se não vale."""
        # Só um trecho das páginas que esta unidade leu; depois, releituras o mantêm.
        if evidencia.snapshot_id not in self.snapshot_ids:
            return None
        return _vence_em(self, evidencia, politica, em)

    def lido_em(self, evidencia: Evidence) -> datetime | None:
        """A leitura mais nova deste site que traz o trecho; `None` se nenhuma traz."""
        trecho = evidencia.trecho
        if evidencia.restrita or trecho is None:
            return None
        if self.dominio_do_snapshot(evidencia.snapshot_id) != self.dominio:
            return None
        achados = []
        for snapshot_id in self.snapshot_ids:
            pagina = self._pagina(snapshot_id)
            if pagina is None:
                continue
            if (
                trecho_na_pagina(trecho, _textos_pagina(pagina.html))
                or trecho in recortes_do_site(pagina.url, pagina.html).values()
            ):
                achados.append(pagina.capturado_em)
        return max(achados, default=None)


@dataclass(frozen=True, slots=True)
class ConfirmacaoVigente:
    confirmacao: Confirmacao
    evidencia: Evidence = field(repr=False)
    vence_em: datetime

    @property
    def marca(self) -> str:
        return marca(self.evidencia.trecho_sha256, self.confirmacao.confirmacao_id)


def marca(trecho_sha256: str, confirmacao_id: str) -> str:
    texto = json.dumps([trecho_sha256, confirmacao_id])
    return hashlib.sha256(texto.encode()).hexdigest()


def ler_site(
    arm: ArmazenamentoSqlite,
    workspace_id: str,
    alvo: Alvo,
    cnpj: str | None,
    snapshot_ids: Sequence[str],
    resultados_dos_claims: Sequence[Any],
    *,
    analise: str = "",
    corrigido: Callable[[str], bool] = lambda _: False,
    posteriores: Callable[[str | None], Iterable[SiteLido]] = lambda _: (),
) -> SiteLido:
    """`resultados_dos_claims` são os itens do passo de Claims: sem nenhum, o site não foi lido.

    `corrigido` diz se uma pessoa corrigiu o CNPJ lido naquele domínio.
    """
    site = SiteLido(
        alvo, None, None, arm, workspace_id, snapshot_ids=tuple(snapshot_ids)
    )
    dominio = next(
        (d for d in map(site.dominio_do_snapshot, snapshot_ids) if d is not None),
        None,
    )
    situacoes = frozenset(
        item["conteudo"]["situacao_do_site"] for item in resultados_dos_claims
    )
    # A ordem é a precedência dos impedimentos.
    motivo: str | None = None
    if cnpj is None:
        motivo = "empresa_sem_cnpj"
    elif dominio is None or not situacoes or alvo.tipo != "establishment":
        motivo = "site_nao_lido"
    elif situacoes != {_SEM_CNPJ}:
        motivo = "site_com_cnpj"
    elif corrigido(dominio):
        motivo = "cnpj_corrigido"
    return SiteLido(
        alvo,
        dominio,
        motivo,
        arm,
        workspace_id,
        tuple(snapshot_ids),
        analise,
        situacoes,
        posteriores,
        cnpj_em=max(
            (
                datetime.fromisoformat(lida["concluida_em"])
                for lida in (item["conteudo"] for item in resultados_dos_claims)
                if lida["situacao_do_site"] != _SEM_CNPJ and "concluida_em" in lida
            ),
            default=None,
        ),
    )


def _confirmacao(linha: dict[str, Any]) -> Confirmacao:
    return Confirmacao(**{k: v for k, v in linha.items() if k != "leitura"})


def vigente(
    site: SiteLido,
    evidencias: ServicoEvidencias,
    politica: PoliticaFrescor,
    em: datetime,
) -> ConfirmacaoVigente | None:
    """A confirmação que vale agora para este site, ou `None`."""
    if not site.permite or site.dominio is None:
        return None
    linha = site.arm.confirmacoes_de_site.ultima(
        site.workspace_id, site.alvo.id, site.dominio
    )
    if linha is None or linha["desfeita_em"] is not None:
        return None
    evidencia = evidencias.obter_evidencia(site.workspace_id, linha["evidence_id"])
    if evidencia is None:
        return None
    vence_em = _vence_em(site, evidencia, politica, em)
    if vence_em is None:
        return None
    # O que uma leitura encerrou não volta quando o site volta a ser como antes.
    confirmada_em = datetime.fromisoformat(linha["criado_em"])
    if any(
        leitura.encerra(site.dominio, evidencia)
        for leitura in site.posteriores(linha["leitura"])
    ) or any(
        leitura.mostrou_cnpj_depois(site.dominio, confirmada_em)
        for leitura in site.posteriores(None)
    ):
        return None
    return ConfirmacaoVigente(_confirmacao(linha), evidencia, vence_em)


def _vence_em(
    site: SiteLido, evidencia: Evidence, politica: PoliticaFrescor, em: datetime
) -> datetime | None:
    """O prazo do CNPJ lido no site, contado da última leitura com o trecho; vencido, `None`."""
    lido_em = site.lido_em(evidencia)
    return None if lido_em is None else _no_prazo(politica, lido_em, em)


def _no_prazo(
    politica: PoliticaFrescor, lido_em: datetime, em: datetime
) -> datetime | None:
    vence_em = politica.avaliar("cnpj", "site", coletado_em=lido_em, agora=em).vence_em
    return None if em > vence_em else vence_em


def _texto(valor: object, maximo: int) -> str:
    if (
        not isinstance(valor, str)
        or "\x00" in valor
        or not valor.strip()
        or len(valor.strip()) > maximo
        # Um surrogate solto vem em JSON válido e o banco não grava.
        or any("\ud800" <= c <= "\udfff" for c in valor)
    ):
        raise ConfirmacaoRecusada("pedido_invalido")
    return valor.strip()


class ServicoDeConfirmacao:
    """Confirma e desfaz, cada um numa transação `IMMEDIATE`: vale o estado na hora de gravar."""

    def __init__(
        self,
        arm: ArmazenamentoSqlite,
        workspace_id: str,
        *,
        site_lido: Callable[[Alvo], SiteLido | None],
        fonte_restrita: Callable[[str], bool],
        agora: Callable[[], datetime] = agora_utc,
        frescor: PoliticaFrescor | None = None,
        novo_id: Callable[[], str] = _novo_id,
    ) -> None:
        self.arm = arm
        self.ws = validar_workspace(workspace_id)
        self._site_lido = site_lido
        self._agora = agora
        self._novo_id = novo_id
        self._frescor = frescor or PoliticaFrescor.ler()
        self._evidencias = ServicoEvidencias(
            arm.evidencias,
            arm.observacoes,
            fonte_restrita=fonte_restrita,
            agora=agora,
        )

    def confirmar(
        self, establishment_id: str, evidence_id: str, *, nome: str, motivo: str
    ) -> Confirmacao:
        """Grava a confirmação. Repetir o mesmo pedido devolve a que já existe."""
        nome, motivo = _texto(nome, MAX_NOME), _texto(motivo, MAX_MOTIVO)
        with self.arm.execucao.transacao():
            if (
                self.arm.empresas.obter_estabelecimento(self.ws, establishment_id)
                is None
            ):
                raise ConfirmacaoRecusada("lead_inexistente")
            site = self._site_lido(Alvo("establishment", establishment_id))
            if (
                site is None
                or site.dominio is None
                or not site.aceita(self._frescor, self._agora())
            ):
                raise ConfirmacaoRecusada("confirmacao_nao_permitida")
            evidencia = self._evidencias.obter_evidencia(self.ws, evidence_id)
            if (
                evidencia is None
                or site.vence_em(evidencia, self._frescor, self._agora()) is None
            ):
                raise ConfirmacaoRecusada("trecho_inexistente")
            atual = vigente(site, self._evidencias, self._frescor, self._agora())
            if atual is not None:
                anterior = atual.confirmacao
                if (
                    anterior.evidence_id,
                    anterior.confirmado_por,
                    anterior.motivo,
                ) == (evidence_id, nome, motivo):
                    return anterior
                raise ConfirmacaoRecusada("confirmacao_ja_existe")
            confirmacao_id = self._novo_id()
            self.arm.confirmacoes_de_site.inserir(
                self.ws,
                confirmacao_id=confirmacao_id,
                establishment_id=establishment_id,
                dominio=site.dominio,
                evidence_id=evidence_id,
                confirmado_por=nome,
                motivo=motivo,
                criado_em=self._agora().isoformat(),
                leitura=site.analise,
            )
            return self._obter(confirmacao_id)

    def ler(self, establishment_id: str) -> LeituraParaConfirmar:
        """O que o `confirmar` faria agora, sem gravar nada."""
        unidade = self.arm.empresas.obter_estabelecimento(self.ws, establishment_id)
        if unidade is None:
            raise ConfirmacaoRecusada("lead_inexistente")
        company_id = str(unidade["company_id"])
        site = self._site_lido(Alvo("establishment", establishment_id))
        if site is None:
            return LeituraParaConfirmar(company_id, None, "site_nao_lido")
        em = self._agora()
        atual = vigente(site, self._evidencias, self._frescor, em)
        if atual is not None:
            return LeituraParaConfirmar(
                company_id,
                site.dominio,
                "confirmacao_ja_existe",
                confirmacao=atual.confirmacao,
                vence_em=atual.vence_em,
            )
        impedimento = site.impedimento(self._frescor, em)
        trechos = () if impedimento else self._trechos(site, em)
        return LeituraParaConfirmar(company_id, site.dominio, impedimento, trechos)

    def _trechos(self, site: SiteLido, em: datetime) -> tuple[TrechoAceito, ...]:
        """Os trechos das afirmações da unidade que o `confirmar` aceita, do mais novo."""
        ligadas = {
            v.evidencia.evidence_id: v.evidencia
            for claim in self.arm.evidencias.listar_claims_do_alvo(
                self.ws, site.alvo.tipo, site.alvo.id
            )
            for v in self._evidencias.evidencias_do_claim(self.ws, claim["claim_id"])
        }
        aceitos = [
            (lido_em, e.coletada_em, eid)
            for eid, e in ligadas.items()
            if site.vence_em(e, self._frescor, em) is not None
            and (lido_em := site.lido_em(e)) is not None
        ]
        return tuple(
            TrechoAceito(eid, lido_em)
            for lido_em, _, eid in sorted(aceitos, reverse=True)
        )

    def desfazer(self, confirmacao_id: str, *, nome: str, motivo: str) -> Confirmacao:
        """Acrescenta quem desfez e por quê. Desfazer de novo mantém o primeiro."""
        nome, motivo = _texto(nome, MAX_NOME), _texto(motivo, MAX_MOTIVO)
        with self.arm.execucao.transacao():
            if self._obter(confirmacao_id).desfeita_em is None:
                self.arm.confirmacoes_de_site.desfazer(
                    self.ws,
                    confirmacao_id,
                    desfeito_por=nome,
                    motivo=motivo,
                    criado_em=self._agora().isoformat(),
                )
            return self._obter(confirmacao_id)

    def historico(self, establishment_id: str) -> tuple[Confirmacao, ...]:
        return tuple(
            map(
                _confirmacao,
                self.arm.confirmacoes_de_site.listar_da_unidade(
                    self.ws, establishment_id
                ),
            )
        )

    def _obter(self, confirmacao_id: str) -> Confirmacao:
        linha = self.arm.confirmacoes_de_site.obter(self.ws, confirmacao_id)
        if linha is None:
            raise ConfirmacaoRecusada("confirmacao_inexistente")
        return _confirmacao(linha)
