"""Carga dos JSON e Lotes para o banco (#104). Idempotente: reexecutar não grava linha nova.

Todo id gravado aqui é determinístico (`uuid5` da chave de origem), e toda gravação é
"cria se não existe". Reexecutar sobre a mesma entrada encontra o que já existe e não repete. O de
Evidence e o de contato levam a posição no registro, não o trecho nem o valor (#477). A carga
roda numa transação só (`ArmazenamentoSqlite.transacao_unica`, ver `migrar`): uma falha desfaz tudo o
que ela gravou, inclusive o conteúdo dos Snapshots. O backup feito antes de abrir o banco continua
sendo a recuperação operacional da pasta inteira.

Regras da #105 aplicadas: cada registro de origem vira sua própria Company, mesmo com domínio
repetido; nenhuma Establishment nem CNPJ é inventado; um contato migrado só recebe alvo quando a
Evidence do mesmo Snapshot cita o Alias de exatamente uma Company do Workspace (ADR 0010, regra 3);
com zero ou mais de uma, fica sem alvo, com os três vínculos de origem.
"""

import hashlib
import json
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol
from uuid import NAMESPACE_URL, uuid5

from raio_x.db.sqlite_base import Linha
from raio_x.empresas import Alvo, ResourceIdentity, ServicoEmpresas, normalizar_nome
from raio_x.erros import MARCADOR_DE_CONTATO_APAGADO as MARCADOR
from raio_x.erros import RESUMO_APAGADO, ErroSift
from raio_x.migracao_beta.leitura import (
    Inventario,
    LeadPlanejado,
    MigracaoRecusada,
    RegistroDeOrigem,
    classificar,
    rodada_do_registro,
)
from raio_x.migracao_beta.relatorio import CHAVES_DE_CONTAGEM
from raio_x.observacoes import ServicoObservacoes
from raio_x.portfolio import oferta_da_versao_1

POLITICA_FONTE = (
    "legado-beta"  # política de fonte das ocorrências e observações migradas
)
VERSAO_EXTRACAO = "legado-beta"
EXECUCAO_SEM_RODADA = "sem-rodada"
_NAMESPACE = uuid5(NAMESPACE_URL, "urn:sift:migracao-beta")


class MigracaoFalhou(ErroSift):
    """A migração parou depois do backup; o backup existe.

    `carga_confirmada` diz em que estado ficou o banco: `False`, a carga foi desfeita (nenhuma linha
    dela ficou, nem conteúdo de Snapshot); `True`, ela já estava confirmada quando algo falhou
    depois (por exemplo, ao fechar o armazenamento), e as linhas dela estão gravadas.
    """

    def __init__(self, mensagem: str, *, carga_confirmada: bool = False) -> None:
        super().__init__(mensagem)
        self.carga_confirmada = carga_confirmada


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
        rodada_id: str,
        registro: str,
        sha256: str,
        migrado_em: str,
    ) -> bool: ...
    def obter_registro_legado(
        self, workspace_id: str, origem: str, id_legado: str, rodada_id: str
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
    def aliases_de_company_no_texto(
        self, workspace_id: str, texto_normalizado: str
    ) -> list[Linha]: ...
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


def _registro_mudou(
    workspace_id: str, origem: RegistroDeOrigem, porta: ArmazenamentoMigracao
) -> bool:
    """True se a cópia fiel desta rodada já migrada tem conteúdo diferente do registro de agora.

    A cópia é por `(origem, id, rodada)`; registro sem carimbo de rodada usa a rodada vazia. Outra
    rodada do mesmo Lead não tem cópia ainda (ou tem a sua) e não é mudança: o plano manda criar a
    execução e a cópia dela e preservar as anteriores.
    """
    rodada = rodada_do_registro(origem.registro) or ""
    gravado = porta.obter_registro_legado(
        workspace_id, origem.origem, origem.id_legado, rodada
    )
    if gravado is None:
        return False
    anterior = str(gravado["sha256"])
    # Cópia com contato apagado a pedido (#477) tem resumo apagado: não há o que comparar.
    return anterior != origem.sha256 and not anterior.startswith(RESUMO_APAGADO)


def _mesma_oferta(gravada: str, lida: str) -> bool:
    """A cópia guardada com o par antigo é a mesma oferta lida agora com a lista (#585).

    Só a comparação converte; a cópia guardada não é regravada.
    """
    if gravada == lida:
        return True
    anterior: dict[str, object] = json.loads(gravada)
    if not {"criterio_3", "criterio_7"} <= anterior.keys():
        return False
    convertida: dict[str, object] = oferta_da_versao_1(anterior)
    atual: dict[str, object] = json.loads(lida)
    return convertida == atual


def conferir_sem_divergencia(
    inventario: Inventario, workspace_id: str, porta: ArmazenamentoMigracao
) -> None:
    """Recusa, antes de gravar, se um registro, lote ou oferta já migrado mudou na origem.

    Copiar de novo sobre uma cópia diferente apagaria o que foi guardado; a migração não
    sobrescreve. O remédio é restaurar o backup de antes da primeira migração. Uma rodada nova do
    mesmo Lead não é divergência (ver `_registro_mudou`).
    """
    mudaram: list[str] = []
    for origem in inventario.registros:
        if _registro_mudou(workspace_id, origem, porta):
            mudaram.append(f"registro ({origem.origem}, {origem.id_legado!r})")
    for lote in inventario.lotes:
        gravado = porta.obter_lote(workspace_id, lote.lote_id)
        if gravado is None or MARCADOR in gravado["registro"]:
            continue
        if (gravado["registro"], bool(gravado["ativo"])) != (lote.registro, lote.ativo):
            mudaram.append(f"lote {lote.lote_id!r}")
    for oferta in inventario.ofertas:
        gravado = porta.obter_oferta(workspace_id, oferta.oferta_id)
        if gravado is None or MARCADOR in gravado["registro"]:
            continue
        if not _mesma_oferta(gravado["registro"], oferta.registro):
            mudaram.append(f"oferta {oferta.oferta_id!r}")
    if mudaram:
        amostra = ", ".join(mudaram[:5])
        raise MigracaoRecusada(
            f"{len(mudaram)} item(ns) já migrado(s) mudaram na origem: {amostra}. "
            "Nada foi sobrescrito. Para refazer a migração, restaure o backup de antes dela."
        )


def _alvo_do_contato(
    workspace_id: str,
    porta: ArmazenamentoMigracao,
    evidencias: tuple[tuple[str, str], ...],
) -> Alvo | None:
    """A Company que a Evidence do Snapshot resolve pelo Alias, se for exatamente uma.

    Um Alias "citado" é o nome normalizado dele (sem acento nem caixa) como palavra inteira no
    trecho literal. Zero Companies, ou mais de uma (no mesmo trecho, em trechos diferentes ou o mesmo
    Alias em duas Companies), deixam o contato sem alvo (ADR 0010, regra 3).
    """
    companies: set[str] = set()
    for _tipo, trecho in evidencias:
        texto = normalizar_nome(trecho)
        for alias in porta.aliases_de_company_no_texto(workspace_id, texto):
            nome = re.escape(alias["nome_normalizado"])
            if re.search(rf"(?<!\w){nome}(?!\w)", texto):
                companies.add(alias["alvo_id"])
    return Alvo("company", companies.pop()) if len(companies) == 1 else None


def _contar_sem_gravar(lead: LeadPlanejado, contagem: Contagem) -> None:
    """O lead de um alvo apagado, ou com página apagada (#477), não grava nada e conta como o que
    já existia.

    Assim a carga continua fechando com o dry-run, que não lê o banco.
    """
    for chave in ("leads", "execucoes", "registros_legado"):
        contagem.anotar(chave, False)
    if lead.recurso is None or lead.fonte is None:
        return
    contagem.anotar_recurso(lead.recurso, False)
    contagem.anotar("ocorrencias", False)
    if lead.conteudo is None or lead.capturado_em is None:
        return
    contagem.anotar("snapshots", False)
    for _ in lead.evidencias:
        contagem.anotar("evidencias", False)
    for _ in lead.contatos:
        contagem.anotar("observacoes", False)


def _carregar_lead(
    lead: LeadPlanejado,
    ws: str,
    agora: str,
    porta: ArmazenamentoMigracao,
    empresas: ServicoEmpresas,
    observacoes: ServicoObservacoes,
    contagem: Contagem,
    excluidas: frozenset[str],
    paginas_apagadas: frozenset[str],
) -> None:
    origem = lead.origem
    chave = (ws, origem.origem, origem.id_legado)
    pagina = hashlib.sha256(lead.conteudo).hexdigest() if lead.conteudo else None
    # Nada é gravado: a cópia fiel do registro levaria o contato de volta.
    if _id("company", *chave) in excluidas or pagina in paginas_apagadas:
        _contar_sem_gravar(lead, contagem)
        return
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
            ws,
            origem.origem,
            origem.id_legado,
            lead.rodada_id or "",
            origem.texto,
            origem.sha256,
            agora,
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
    for posicao, (tipo, trecho) in enumerate(lead.evidencias):
        contagem.anotar(
            "evidencias",
            porta.inserir_evidencia(
                ws,
                _id("evidence", sid, tipo, str(posicao)),
                sid,
                trecho,
                tipo,
                lead.fonte,
                snapshot.entidade.capturado_em,
                agora,
            ),
        )
    # O contato não é do Lead de origem: o alvo só existe quando a Evidence resolve uma Company.
    alvo = _alvo_do_contato(ws, porta, lead.evidencias)
    for posicao, (campo, valor) in enumerate(lead.contatos):
        oid = _id("observation", sid, campo, str(posicao))
        anterior = _id("observation", sid, campo, valor)  # carga de antes da posição
        if any(observacoes.obter_observacao(ws, i) for i in (oid, anterior)):
            contagem.anotar("observacoes", False)  # atribuir depois é outra observação
            continue
        if alvo is not None and alvo.id in excluidas:
            contagem.anotar("observacoes", False)  # alvo apagado (#477)
            continue
        observacao = observacoes.registrar_observacao(
            ws,
            snapshot=snapshot.entidade,
            ocorrencia=ocorrencia.entidade,
            recurso=recurso,
            campo=campo,
            valor=valor,
            versao_extracao=VERSAO_EXTRACAO,
            lido_em=lead.capturado_em,
            alvo=alvo,
            observation_id=oid,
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
    excluidas: frozenset[str] = frozenset(),
    paginas_apagadas: frozenset[str] = frozenset(),
) -> Contagem:
    """Grava tudo o que o inventário descreve e devolve o que foi criado e o que já existia.

    `excluidas` são as Companies com os contatos apagados a pedido (#477): nada novo é delas.
    O lead cuja página é uma das `paginas_apagadas` também não entra.
    """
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
            excluidas,
            paginas_apagadas,
        )
    return contagem
