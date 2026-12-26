"""Ocorrências de fonte, snapshots e observações de campo (ADR 0010, #102).

Camada de Domínio: regras e tipos, sem SQL. O armazenamento entra por injeção como
`ArmazenamentoObservacoes`; a ligação a um adaptador é feita pela `cli`.

- SourceOccurrence: aparição de um recurso numa fonte, numa execução, com a política vigente.
- Snapshot: captura datada e imutável do conteúdo, com o SHA-256. O conteúdo fica num arquivo
  SQLite separado do transacional (ADR 0011, opção S1); a referência fica no transacional.
- FieldObservation: valor de um campo lido de um Snapshot. **Só se acrescenta**: uma leitura
  nova é outra linha; reenviar a mesma é idempotente; reescrever o mesmo `observation_id`
  com outro conteúdo é recusado. O alvo (Company, Establishment ou nenhum) é explícito: não há
  regra automática de atribuição (a condição de atribuição aguarda a decisão da #105).
"""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import uuid4

from raio_x.empresas import (
    Alvo,
    Gravacao,
    ResourceIdentity,
    alvo_valido,
    exigir,
    texto_obrigatorio,
    validar_workspace,
)
from raio_x.erros import (
    ConflitoDeIdentidade,
    ErroSift,
    ReferenciaInexistente,
    RegistroImutavel,
)

Linha = dict[str, Any]

PRAZO_MINIMO_PADRAO = timedelta(hours=24)


class ObservacaoInvalida(ErroSift, ValueError):
    """Entrada recusada: falta o vínculo de origem ou um campo obrigatório."""


@dataclass(frozen=True, slots=True)
class SourceOccurrence:
    workspace_id: str
    occurrence_id: str
    recurso_tipo: str
    recurso_valor: str
    fonte: str
    referencia_de_origem: str
    execucao: str
    politica_fonte: str
    criado_em: str


@dataclass(frozen=True, slots=True)
class Snapshot:
    workspace_id: str
    snapshot_id: str
    occurrence_id: str
    sha256: str
    tamanho: int
    capturado_em: str
    criado_em: str


@dataclass(frozen=True, slots=True)
class FieldObservation:
    workspace_id: str
    observation_id: str
    snapshot_id: str
    occurrence_id: str
    recurso_tipo: str
    recurso_valor: str
    alvo: Alvo | None
    campo: str
    valor: str
    politica_fonte: str
    versao_extracao: str
    lido_em: str
    registrado_em: str


@dataclass(frozen=True, slots=True)
class ResultadoRetencao:
    """O que a coleta de conteúdo sem referência removeu."""

    conteudos_removidos: int
    # Tamanho do conteúdo original, antes da compressão.
    bytes_removidos: int
    # Bytes que o conteúdo ocupava no arquivo de snapshots (comprimido).
    bytes_armazenados_liberados: int


class ArmazenamentoObservacoes(Protocol):
    """Porta de persistência de observações. Os `inserir_*` não sobrescrevem: devolvem False se a chave já existia."""

    def inserir_ocorrencia(
        self,
        workspace_id: str,
        occurrence_id: str,
        recurso_tipo: str,
        recurso_valor: str,
        fonte: str,
        referencia_de_origem: str,
        execucao: str,
        politica_fonte: str,
        criado_em: str,
    ) -> bool: ...

    def obter_ocorrencia_por_chave(
        self, workspace_id: str, fonte: str, referencia_de_origem: str, execucao: str
    ) -> Linha | None: ...

    def inserir_snapshot(
        self,
        workspace_id: str,
        snapshot_id: str,
        occurrence_id: str,
        sha256: str,
        tamanho: int,
        capturado_em: str,
        criado_em: str,
    ) -> bool: ...

    def gravar_conteudo(
        self, workspace_id: str, sha256: str, conteudo: bytes, criado_em: str
    ) -> bool: ...

    def gravar_snapshot(
        self,
        workspace_id: str,
        snapshot_id: str,
        occurrence_id: str,
        sha256: str,
        conteudo: bytes,
        capturado_em: str,
        criado_em: str,
    ) -> bool:
        """Grava conteúdo e referência sob a mesma trava de escrita que a coleta usa."""
        ...

    def expirar_paginas(
        self, workspace_id: str, agora: datetime, *, simular: bool
    ) -> int: ...

    def remover_conteudo_sem_referencia(
        self, workspace_id: str, criado_antes_de: str
    ) -> Linha:
        """Remove o conteúdo sem referência criado antes do corte; devolve `removidos`, `bytes` e `bytes_armazenados`."""
        ...

    def obter_ocorrencia(
        self, workspace_id: str, occurrence_id: str
    ) -> Linha | None: ...

    def obter_snapshot(self, workspace_id: str, snapshot_id: str) -> Linha | None: ...

    def obter_snapshot_por_chave(
        self, workspace_id: str, occurrence_id: str, sha256: str
    ) -> Linha | None: ...

    def ler_conteudo(self, workspace_id: str, sha256: str) -> bytes | None: ...

    def inserir_observacao(
        self, workspace_id: str, observation_id: str, dados: Linha, registrado_em: str
    ) -> bool: ...

    def obter_observacao(
        self, workspace_id: str, observation_id: str
    ) -> Linha | None: ...

    def listar_observacoes(
        self, workspace_id: str, campo: str | None
    ) -> list[Linha]: ...


def _agora() -> datetime:
    return datetime.now(UTC)


def _novo_id() -> str:
    return uuid4().hex


def _data(nome: str, valor: datetime) -> str:
    if not isinstance(valor, datetime) or valor.tzinfo is None:
        raise ObservacaoInvalida(
            f"{nome} precisa ser uma data e hora com fuso horário."
        )
    return valor.astimezone(UTC).isoformat()


def _obrigatorio(nome: str, valor: object) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise ObservacaoInvalida(f"{nome} é obrigatório.")
    return valor.strip()


def _do_workspace(
    workspace_id: str, *entidades: SourceOccurrence | Snapshot | ResourceIdentity
) -> None:
    """Recusa a entidade recebida de outro Workspace, mesmo que a chave local exista neste."""
    if any(e.workspace_id != workspace_id for e in entidades):
        raise ReferenciaInexistente(
            "A origem informada não pertence a este Workspace; nada foi gravado."
        )


def _ocorrencia(linha: Linha) -> SourceOccurrence:
    return SourceOccurrence(**linha)


def _snapshot(linha: Linha) -> Snapshot:
    return Snapshot(**linha)


def _observacao(linha: Linha) -> FieldObservation:
    campos = {k: v for k, v in linha.items() if k not in ("alvo_tipo", "alvo_id")}
    alvo = Alvo(linha["alvo_tipo"], linha["alvo_id"]) if linha["alvo_tipo"] else None
    return FieldObservation(alvo=alvo, **campos)


class ServicoObservacoes:
    """Casos de uso de observações. O relógio e o gerador de ids são injetáveis."""

    def __init__(
        self,
        armazenamento: ArmazenamentoObservacoes,
        *,
        agora: Callable[[], datetime] = _agora,
        novo_id: Callable[[], str] = _novo_id,
    ) -> None:
        self._arm = armazenamento
        self._agora = agora
        self._novo_id = novo_id

    def _instante(self) -> str:
        return _data("instante", self._agora())

    def registrar_ocorrencia(
        self,
        workspace_id: str,
        recurso: ResourceIdentity,
        *,
        fonte: str,
        referencia_de_origem: str,
        execucao: str,
        politica_fonte: str,
    ) -> Gravacao[SourceOccurrence]:
        ws = validar_workspace(workspace_id)
        if not isinstance(recurso, ResourceIdentity):
            raise ObservacaoInvalida("O recurso de origem é obrigatório.")
        _do_workspace(ws, recurso)
        fonte = _obrigatorio("fonte", fonte)
        referencia = _obrigatorio("referencia_de_origem", referencia_de_origem)
        execucao = _obrigatorio("execucao", execucao)
        politica = _obrigatorio("politica_fonte", politica_fonte)
        criada = self._arm.inserir_ocorrencia(
            ws,
            self._novo_id(),
            recurso.tipo,
            recurso.valor_canonico,
            fonte,
            referencia,
            execucao,
            politica,
            self._instante(),
        )
        existente = _ocorrencia(
            exigir(
                self._arm.obter_ocorrencia_por_chave(ws, fonte, referencia, execucao)
            )
        )
        if not criada and (
            existente.recurso_tipo,
            existente.recurso_valor,
            existente.politica_fonte,
        ) != (
            recurso.tipo,
            recurso.valor_canonico,
            politica,
        ):
            raise ConflitoDeIdentidade(
                "A ocorrência já existe com outro recurso ou outra política; nada foi alterado."
            )
        return Gravacao(existente, criada)

    def registrar_snapshot(
        self,
        workspace_id: str,
        ocorrencia: SourceOccurrence,
        conteudo: bytes,
        *,
        capturado_em: datetime,
    ) -> Gravacao[Snapshot]:
        """Guarda o conteúdo (endereçado por SHA-256) e a referência; a referência nunca fica sem conteúdo.

        A origem é conferida antes de qualquer gravação: a ocorrência recebida precisa ser deste
        Workspace e existir nele. O conteúdo e a referência são gravados sob a trava de escrita
        do transacional, a mesma que a coleta (`coletar_conteudo_sem_referencia`) pega antes de
        conferir as referências. Se a referência falhar, o conteúdo **não é apagado aqui**: o
        outro arquivo já o confirmou e a coleta é quem decide, sob a trava. Conteúdo sem
        referência é inofensivo e sai na retenção depois do prazo mínimo.
        """
        ws = validar_workspace(workspace_id)
        if not isinstance(ocorrencia, SourceOccurrence):
            raise ObservacaoInvalida("A ocorrência de origem é obrigatória.")
        if not isinstance(conteudo, bytes) or not conteudo:
            raise ObservacaoInvalida(
                "O conteúdo do snapshot precisa ser bytes não vazios."
            )
        capturado = _data("capturado_em", capturado_em)
        _do_workspace(ws, ocorrencia)
        persistida = _ocorrencia(
            self._existente(self._arm.obter_ocorrencia(ws, ocorrencia.occurrence_id))
        )
        sha256 = hashlib.sha256(conteudo).hexdigest()
        agora = self._instante()
        criada = self._arm.gravar_snapshot(
            ws,
            self._novo_id(),
            persistida.occurrence_id,
            sha256,
            conteudo,
            capturado,
            agora,
        )
        linha = exigir(
            self._arm.obter_snapshot_por_chave(ws, persistida.occurrence_id, sha256)
        )
        return Gravacao(_snapshot(linha), criada)

    def expirar_paginas(self, workspace_id: str, *, simular: bool) -> int:
        """Conta páginas elegíveis, removendo só com simular=False explícito."""
        ws = validar_workspace(workspace_id)
        if type(simular) is not bool:
            raise ObservacaoInvalida("Informe se a execução é uma simulação.")
        return self._arm.expirar_paginas(
            ws, datetime.fromisoformat(self._instante()), simular=simular
        )

    def coletar_conteudo_sem_referencia(
        self, workspace_id: str, *, prazo_minimo: timedelta = PRAZO_MINIMO_PADRAO
    ) -> ResultadoRetencao:
        """Remove do Workspace o conteúdo sem Snapshot que o referencie e mais antigo que o prazo mínimo.

        Execução explícita: nada a agenda. A conferência das referências e a remoção acontecem
        sob a mesma trava de escrita da gravação (`registrar_snapshot`): com uma gravação em
        andamento, a coleta espera o `busy_timeout` e falha com `BancoOcupado`, sem remover nada;
        uma gravação que chega durante a coleta também espera e, se a coleta continuar, falha sem
        deixar referência sem conteúdo. Conteúdo com referência nunca é removido. O prazo vem
        do chamador (padrão de 24 h); `timedelta(0)` remove todo conteúdo sem referência criado
        antes do instante da coleta. Prazo ausente, negativo ou de outro tipo é recusado antes
        de qualquer remoção.
        """
        ws = validar_workspace(workspace_id)
        if prazo_minimo is None:
            raise ObservacaoInvalida("O prazo mínimo é obrigatório.")
        if not isinstance(prazo_minimo, timedelta):
            raise ObservacaoInvalida(
                "O prazo mínimo precisa ser um intervalo de tempo (timedelta)."
            )
        if prazo_minimo < timedelta(0):
            raise ObservacaoInvalida("O prazo mínimo não pode ser negativo.")
        agora = datetime.fromisoformat(self._instante())
        try:
            corte = agora - prazo_minimo
        except OverflowError:
            raise ObservacaoInvalida("O prazo mínimo é grande demais.") from None
        removido = self._arm.remover_conteudo_sem_referencia(ws, corte.isoformat())
        return ResultadoRetencao(
            conteudos_removidos=removido["removidos"],
            bytes_removidos=removido["bytes"],
            bytes_armazenados_liberados=removido["bytes_armazenados"],
        )

    @staticmethod
    def _existente(linha: Linha | None) -> Linha:
        if linha is None:
            raise ReferenciaInexistente(
                "A origem informada não existe neste Workspace; nada foi gravado."
            )
        return linha

    def _origem(
        self,
        ws: str,
        snapshot: Snapshot,
        ocorrencia: SourceOccurrence,
        recurso: ResourceIdentity,
    ) -> SourceOccurrence:
        """Confere a chave inteira da origem recebida e devolve a ocorrência **gravada**."""
        _do_workspace(ws, snapshot, ocorrencia, recurso)
        gravada = _ocorrencia(
            self._existente(self._arm.obter_ocorrencia(ws, ocorrencia.occurrence_id))
        )
        do_snapshot = self._existente(
            self._arm.obter_snapshot(ws, snapshot.snapshot_id)
        )
        if do_snapshot["occurrence_id"] != gravada.occurrence_id or (
            gravada.recurso_tipo,
            gravada.recurso_valor,
        ) != (recurso.tipo, recurso.valor_canonico):
            raise ReferenciaInexistente(
                "A origem informada não é coerente com o que está gravado; nada foi gravado."
            )
        return gravada

    def ler_conteudo(self, workspace_id: str, snapshot_id: str) -> bytes | None:
        """Conteúdo do Snapshot, conferido contra o SHA-256; None se o Snapshot não é deste Workspace."""
        ws = validar_workspace(workspace_id)
        linha = self._arm.obter_snapshot(ws, snapshot_id)
        return self._arm.ler_conteudo(ws, linha["sha256"]) if linha else None

    def registrar_observacao(
        self,
        workspace_id: str,
        *,
        snapshot: Snapshot,
        ocorrencia: SourceOccurrence,
        recurso: ResourceIdentity,
        campo: str,
        valor: str,
        versao_extracao: str,
        lido_em: datetime,
        alvo: Alvo | None = None,
        observation_id: str | None = None,
    ) -> Gravacao[FieldObservation]:
        ws = validar_workspace(workspace_id)
        for nome, objeto, tipo in (
            ("snapshot", snapshot, Snapshot),
            ("ocorrencia", ocorrencia, SourceOccurrence),
            ("recurso", recurso, ResourceIdentity),
        ):
            if not isinstance(objeto, tipo):
                raise ObservacaoInvalida(f"O vínculo de origem é obrigatório: {nome}.")
        gravada = self._origem(ws, snapshot, ocorrencia, recurso)
        dados: Linha = {
            "snapshot_id": snapshot.snapshot_id,
            "occurrence_id": gravada.occurrence_id,
            "recurso_tipo": gravada.recurso_tipo,
            "recurso_valor": gravada.recurso_valor,
            "alvo_tipo": alvo_valido(alvo).tipo if alvo else None,
            "alvo_id": alvo.id if alvo else None,
            "campo": _obrigatorio("campo", campo),
            "valor": self._valor(valor),
            "politica_fonte": gravada.politica_fonte,
            "versao_extracao": _obrigatorio("versao_extracao", versao_extracao),
            "lido_em": _data("lido_em", lido_em),
        }
        oid = (
            texto_obrigatorio("observation_id", observation_id)
            if observation_id
            else self._novo_id()
        )
        criada = self._arm.inserir_observacao(ws, oid, dados, self._instante())
        existente = exigir(self._arm.obter_observacao(ws, oid))
        if not criada and any(existente[k] != v for k, v in dados.items()):
            raise RegistroImutavel(
                "A observação só se acrescenta: o observation_id já existe com outro conteúdo."
            )
        return Gravacao(_observacao(existente), criada)

    @staticmethod
    def _valor(valor: object) -> str:
        if not isinstance(valor, str) or not valor.strip():
            raise ObservacaoInvalida("valor é obrigatório e precisa ser texto.")
        return valor  # literal: não se remove nem se normaliza nada do que foi lido.

    def obter_ocorrencia(
        self, workspace_id: str, occurrence_id: str
    ) -> SourceOccurrence | None:
        ws = validar_workspace(workspace_id)
        linha = self._arm.obter_ocorrencia(ws, occurrence_id)
        return _ocorrencia(linha) if linha and linha["workspace_id"] == ws else None

    def obter_snapshot(self, workspace_id: str, snapshot_id: str) -> Snapshot | None:
        ws = validar_workspace(workspace_id)
        linha = self._arm.obter_snapshot(ws, snapshot_id)
        return _snapshot(linha) if linha and linha["workspace_id"] == ws else None

    def obter_observacao(
        self, workspace_id: str, observation_id: str
    ) -> FieldObservation | None:
        linha = self._arm.obter_observacao(
            validar_workspace(workspace_id), observation_id
        )
        return _observacao(linha) if linha else None

    def listar_observacoes(
        self, workspace_id: str, *, campo: str | None = None
    ) -> list[FieldObservation]:
        """Observações do Workspace na ordem em que foram acrescentadas."""
        linhas = self._arm.listar_observacoes(validar_workspace(workspace_id), campo)
        return [_observacao(linha) for linha in linhas]
