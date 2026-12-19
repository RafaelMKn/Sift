"""Carga dos JSON e Lotes para o banco (#104). Idempotente: reexecutar não grava linha nova.

Todo id gravado aqui é determinístico (`uuid5` da chave de origem), e toda gravação é
"cria se não existe". Reexecutar depois de uma falha, ou depois de uma carga completa, encontra o
que já existe e não repete. A carga não é uma transação única: cada gravação confirma sozinha. O
ponto de retorno é o backup feito antes de abrir o banco (ver `migrar`).

Regras da #105 aplicadas: cada registro de origem vira sua própria Company, mesmo com domínio
repetido; nenhuma Establishment nem CNPJ é inventado; contato migrado não tem alvo (sem empresa).
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol
from uuid import NAMESPACE_URL, uuid5

from raio_x.db.sqlite_base import Linha
from raio_x.empresas import ResourceIdentity, ServicoEmpresas
from raio_x.erros import ErroSift
from raio_x.migracao_beta.leitura import (
    Inventario,
    LeadPlanejado,
    MigracaoRecusada,
    classificar,
)
from raio_x.migracao_beta.relatorio import CHAVES_DE_CONTAGEM
from raio_x.observacoes import ServicoObservacoes

WORKSPACE_BETA = "beta"
POLITICA_FONTE = (
    "legado-beta"  # política de fonte das ocorrências e observações migradas
)
VERSAO_EXTRACAO = "legado-beta"
EXECUCAO_SEM_RODADA = "sem-rodada"
_NAMESPACE = uuid5(NAMESPACE_URL, "urn:sift:migracao-beta")


class MigracaoFalhou(ErroSift):
    """A carga parou depois do backup. O banco pode estar parcialmente carregado; o backup existe."""


class ArmazenamentoMigracao(Protocol):
    """A porta das tabelas da migração (satisfeita por `db.sqlite_migracao.MigracaoSqlite`)."""

    def inserir_lote(
        self,
        workspace_id: str,
        lote_id: str,
        registro: str,
        ativo: bool,
        migrado_em: str,
    ) -> bool: ...
    def obter_lote(self, workspace_id: str, lote_id: str) -> Linha | None: ...
    def inserir_oferta(
        self, workspace_id: str, oferta_id: str, registro: str, migrado_em: str
    ) -> bool: ...
    def obter_oferta(self, workspace_id: str, oferta_id: str) -> Linha | None: ...
    def inserir_lead(
        self,
        workspace_id: str,
        origem: str,
        id_legado: str,
        tipo_origem: str,
        lote_id: str | None,
        company_id: str,
        dominio_legado: str | None,
        arquivo_markdown: str | None,
        migrado_em: str,
    ) -> bool: ...
    def inserir_execucao(
        self,
        workspace_id: str,
        investigation_run_id: str,
        origem: str,
        id_legado: str,
        rodada_id: str | None,
        iniciada_em: str | None,
        versao_codigo: str | None,
        migrado_em: str,
    ) -> bool: ...
    def inserir_registro_legado(
        self,
        workspace_id: str,
        origem: str,
        id_legado: str,
        registro: str,
        sha256: str,
        migrado_em: str,
    ) -> bool: ...
    def obter_registro_legado(
        self, workspace_id: str, origem: str, id_legado: str
    ) -> Linha | None: ...
    def inserir_evidencia(
        self,
        workspace_id: str,
        evidence_id: str,
        snapshot_id: str,
        trecho: str,
        tipo: str,
        url_origem: str,
        coletado_em: str,
        registrado_em: str,
    ) -> bool: ...
    def contagens_da_migracao(
        self, workspace_id: str, politica_fonte: str
    ) -> dict[str, int]: ...


def _id(*partes: str) -> str:
    return uuid5(_NAMESPACE, "|".join(partes)).hex


def _agora() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class Contagem:
    """O que a carga criou e o que já existia, por tipo (as chaves do relatório)."""

    criados: Counter[str] = field(default_factory=Counter)
    existentes: Counter[str] = field(default_factory=Counter)
    _recursos: set[str] = field(default_factory=set)

    def anotar(self, chave: str, criada: bool) -> None:
        (self.criados if criada else self.existentes)[chave] += 1

    def anotar_recurso(self, valor: str, criada: bool) -> None:
        if valor not in self._recursos:  # a contagem é de domínios distintos
            self._recursos.add(valor)
            self.anotar("recursos", criada)

    def criados_por_chave(self) -> dict[str, int]:
        return {chave: self.criados[chave] for chave in CHAVES_DE_CONTAGEM}

    def existentes_por_chave(self) -> dict[str, int]:
        return {chave: self.existentes[chave] for chave in CHAVES_DE_CONTAGEM}


def conferir_sem_divergencia(
    inventario: Inventario, workspace_id: str, porta: ArmazenamentoMigracao
) -> None:
    """Recusa, antes de gravar, se um registro, lote ou oferta já migrado mudou na origem.

    Copiar de novo sobre uma cópia diferente apagaria o que foi guardado; a migração não
    sobrescreve. O remédio é restaurar o backup de antes da primeira migração.
    """
    mudaram: list[str] = []
    for origem in inventario.registros:
        gravado = porta.obter_registro_legado(
            workspace_id, origem.origem, origem.id_legado
        )
        if gravado is not None and gravado["sha256"] != origem.sha256:
            mudaram.append(f"registro ({origem.origem}, {origem.id_legado!r})")
    for lote in inventario.lotes:
        gravado = porta.obter_lote(workspace_id, lote.lote_id)
        if gravado is not None and (gravado["registro"], bool(gravado["ativo"])) != (
            lote.registro,
            lote.ativo,
        ):
            mudaram.append(f"lote {lote.lote_id!r}")
    for oferta in inventario.ofertas:
        gravado = porta.obter_oferta(workspace_id, oferta.oferta_id)
        if gravado is not None and gravado["registro"] != oferta.registro:
            mudaram.append(f"oferta {oferta.oferta_id!r}")
    if mudaram:
        amostra = ", ".join(mudaram[:5])
        raise MigracaoRecusada(
            f"{len(mudaram)} item(ns) já migrado(s) mudaram na origem: {amostra}. "
            "Nada foi sobrescrito. Para refazer a migração, restaure o backup de antes dela."
        )


def _carregar_lead(
    lead: LeadPlanejado,
    ws: str,
    agora: str,
    porta: ArmazenamentoMigracao,
    empresas: ServicoEmpresas,
    observacoes: ServicoObservacoes,
    contagem: Contagem,
) -> None:
    origem = lead.origem
    chave = (ws, origem.origem, origem.id_legado)
    company = empresas.registrar_company(
        ws,
        lead.dominio_legado or f"{origem.origem}/{origem.id_legado}",
        company_id=_id("company", *chave),
    ).entidade
    contagem.anotar(
        "leads",
        porta.inserir_lead(
            ws,
            origem.origem,
            origem.id_legado,
            origem.tipo_origem,
            origem.lote_id,
            company.company_id,
            lead.dominio_legado,
            lead.arquivo_markdown,
            agora,
        ),
    )
    contagem.anotar(
        "execucoes",
        porta.inserir_execucao(
            ws,
            _id("run", *chave, lead.rodada_id or ""),
            origem.origem,
            origem.id_legado,
            lead.rodada_id,
            lead.iniciada_em,
            lead.versao_codigo,
            agora,
        ),
    )
    contagem.anotar(
        "registros_legado",
        porta.inserir_registro_legado(
            ws, origem.origem, origem.id_legado, origem.texto, origem.sha256, agora
        ),
    )
    if lead.recurso is None or lead.fonte is None:
        return  # sem fonte válida: o registro fica só no registro legado
    gravacao = empresas.registrar_recurso(ws, "dominio", lead.recurso)
    recurso: ResourceIdentity = gravacao.entidade
    contagem.anotar_recurso(recurso.valor_canonico, gravacao.criada)
    ocorrencia = observacoes.registrar_ocorrencia(
        ws,
        recurso,
        fonte=lead.fonte,
        referencia_de_origem=f"{origem.origem}/{origem.id_legado}",
        execucao=lead.rodada_id or EXECUCAO_SEM_RODADA,
        politica_fonte=POLITICA_FONTE,
    )
    contagem.anotar("ocorrencias", ocorrencia.criada)
    if lead.conteudo is None or lead.capturado_em is None:
        return  # há ocorrência, não há Snapshot: evidência e contato ficam no registro legado
    snapshot = observacoes.registrar_snapshot(
        ws, ocorrencia.entidade, lead.conteudo, capturado_em=lead.capturado_em
    )
    contagem.anotar("snapshots", snapshot.criada)
    sid = snapshot.entidade.snapshot_id
    for tipo, trecho in lead.evidencias:
        contagem.anotar(
            "evidencias",
            porta.inserir_evidencia(
                ws,
                _id("evidence", sid, tipo, trecho),
                sid,
                trecho,
                tipo,
                lead.fonte,
                snapshot.entidade.capturado_em,
                agora,
            ),
        )
    # Contato sem alvo: não é atribuído a nenhum Lead.
    for campo, valor in lead.contatos:
        observacao = observacoes.registrar_observacao(
            ws,
            snapshot=snapshot.entidade,
            ocorrencia=ocorrencia.entidade,
            recurso=recurso,
            campo=campo,
            valor=valor,
            versao_extracao=VERSAO_EXTRACAO,
            lido_em=lead.capturado_em,
            observation_id=_id("observation", sid, campo, valor),
        )
        contagem.anotar("observacoes", observacao.criada)


def carregar(
    inventario: Inventario,
    *,
    workspace_id: str,
    porta: ArmazenamentoMigracao,
    empresas: ServicoEmpresas,
    observacoes: ServicoObservacoes,
    agora: Callable[[], str] = _agora,
) -> Contagem:
    """Grava tudo o que o inventário descreve e devolve o que foi criado e o que já existia."""
    instante = agora()
    contagem = Contagem()
    for lote in inventario.lotes:
        contagem.anotar(
            "lotes",
            porta.inserir_lote(
                workspace_id, lote.lote_id, lote.registro, lote.ativo, instante
            ),
        )
    for oferta in inventario.ofertas:
        contagem.anotar(
            "ofertas",
            porta.inserir_oferta(
                workspace_id, oferta.oferta_id, oferta.registro, instante
            ),
        )
    for origem in inventario.registros:
        _carregar_lead(
            classificar(origem),
            workspace_id,
            instante,
            porta,
            empresas,
            observacoes,
            contagem,
        )
    return contagem
