"""Porta de persistência de evidências e o armazenamento em memória dos testes (#200).

A persistência SQLite é a parte 2 da #41. O Protocol usa linhas (`dict`) como o de
`observacoes`, para que um adaptador em `db` não precise importar o Domínio.

Todo método recebe o `workspace_id` e só enxerga o que é dele. Os `inserir_*` não
sobrescrevem: devolvem `False` se a chave já existia, e conferir a chave e gravar a linha é
**uma operação indivisível** do adaptador: de duas gravações da mesma chave, uma devolve `True`
e a outra `False`, e toda confirmação devolvida fica guardada (L-105). Um adaptador SQL cumpre
isso com a chave primária (`INSERT` que falha ou `ON CONFLICT DO NOTHING`).
"""

import threading
from copy import deepcopy
from typing import Protocol
from uuid import uuid4

from raio_x.observacoes import Linha


class LeituraDeObservacoes(Protocol):
    """O que o serviço lê de `observacoes`. `ArmazenamentoObservacoes` já a cumpre."""

    def obter_ocorrencia(
        self, workspace_id: str, occurrence_id: str
    ) -> Linha | None: ...

    def obter_snapshot(self, workspace_id: str, snapshot_id: str) -> Linha | None: ...

    def ler_conteudo(self, workspace_id: str, sha256: str) -> bytes | None: ...

    def obter_observacao(
        self, workspace_id: str, observation_id: str
    ) -> Linha | None: ...


class ArmazenamentoEvidencias(Protocol):
    """Porta de persistência de Claim, Evidence, EvidenceRef e Revisao."""

    def inserir_claim(
        self, workspace_id: str, claim_id: str, dados: Linha, criado_em: str
    ) -> bool: ...

    def obter_claim(self, workspace_id: str, claim_id: str) -> Linha | None: ...

    def listar_claims_do_alvo(
        self, workspace_id: str, alvo_tipo: str, alvo_id: str
    ) -> list[Linha]:
        """Claims do alvo, na ordem de criação."""
        ...

    def inserir_evidencia(
        self, workspace_id: str, evidence_id: str, dados: Linha, criado_em: str
    ) -> bool: ...

    def obter_evidencia(self, workspace_id: str, evidence_id: str) -> Linha | None: ...

    def inserir_ref(
        self,
        workspace_id: str,
        claim_id: str,
        evidence_id: str,
        dados: Linha,
        criado_em: str,
    ) -> bool: ...

    def listar_refs(self, workspace_id: str, claim_id: str) -> list[Linha]:
        """EvidenceRefs do Claim, na ordem de criação."""
        ...

    def inserir_revisao(
        self, workspace_id: str, claim_id: str, versao: int, dados: Linha
    ) -> bool: ...

    def listar_revisoes(self, workspace_id: str, claim_id: str) -> list[Linha]:
        """Revisões do Claim, por `versao` crescente."""
        ...

    def listar_alvos_apagados(self, workspace_id: str) -> frozenset[tuple[str, str]]:
        """(tipo, id) dos alvos com exclusão de contato em vigor (#477)."""
        ...

    def chave_do_alvo(self, workspace_id: str, alvo_tipo: str, alvo_id: str) -> bytes:
        """A chave secreta do alvo, criada no primeiro uso (#477). Nunca vai a log ou erro."""
        ...


class ArmazenamentoEmMemoria:
    """Implementação em memória de `ArmazenamentoEvidencias`, para os testes.

    Guarda e devolve cópias: mexer numa linha devolvida não altera o que está guardado.
    Um `RLock` torna cada operação indivisível, para o uso por várias threads.
    """

    def __init__(self) -> None:
        self._trava = threading.RLock()
        self._claims: dict[tuple[str, str], Linha] = {}
        self._evidencias: dict[tuple[str, str], Linha] = {}
        self._refs: dict[tuple[str, str, str], Linha] = {}
        self._revisoes: dict[tuple[str, str, int], Linha] = {}
        # (workspace, tipo, id) com exclusão de contato em vigor; o teste preenche.
        self.alvos_apagados: set[tuple[str, str, str]] = set()
        self._chaves: dict[tuple[str, str, str], bytes] = {}

    @staticmethod
    def _linha(
        workspace_id: str, chave: dict[str, object], dados: Linha, criado_em: str | None
    ) -> Linha:
        linha: Linha = {"workspace_id": workspace_id, **chave, **deepcopy(dados)}
        if criado_em is not None:
            linha["criado_em"] = criado_em
        return linha

    def inserir_claim(
        self, workspace_id: str, claim_id: str, dados: Linha, criado_em: str
    ) -> bool:
        with self._trava:
            chave = (workspace_id, claim_id)
            if chave in self._claims:
                return False
            self._claims[chave] = self._linha(
                workspace_id, {"claim_id": claim_id}, dados, criado_em
            )
            return True

    def obter_claim(self, workspace_id: str, claim_id: str) -> Linha | None:
        with self._trava:
            linha = self._claims.get((workspace_id, claim_id))
            return deepcopy(linha) if linha else None

    def listar_claims_do_alvo(
        self, workspace_id: str, alvo_tipo: str, alvo_id: str
    ) -> list[Linha]:
        with self._trava:
            return [
                deepcopy(c)
                for (ws, _), c in self._claims.items()
                if ws == workspace_id
                and c["alvo_tipo"] == alvo_tipo
                and c["alvo_id"] == alvo_id
            ]

    def inserir_evidencia(
        self, workspace_id: str, evidence_id: str, dados: Linha, criado_em: str
    ) -> bool:
        with self._trava:
            chave = (workspace_id, evidence_id)
            if chave in self._evidencias:
                return False
            self._evidencias[chave] = self._linha(
                workspace_id, {"evidence_id": evidence_id}, dados, criado_em
            )
            return True

    def obter_evidencia(self, workspace_id: str, evidence_id: str) -> Linha | None:
        with self._trava:
            linha = self._evidencias.get((workspace_id, evidence_id))
            return deepcopy(linha) if linha else None

    def inserir_ref(
        self,
        workspace_id: str,
        claim_id: str,
        evidence_id: str,
        dados: Linha,
        criado_em: str,
    ) -> bool:
        with self._trava:
            chave = (workspace_id, claim_id, evidence_id)
            if chave in self._refs:
                return False
            self._refs[chave] = self._linha(
                workspace_id,
                {"claim_id": claim_id, "evidence_id": evidence_id},
                dados,
                criado_em,
            )
            return True

    def listar_refs(self, workspace_id: str, claim_id: str) -> list[Linha]:
        with self._trava:
            return [
                deepcopy(r)
                for (ws, cid, _), r in self._refs.items()
                if ws == workspace_id and cid == claim_id
            ]

    def inserir_revisao(
        self, workspace_id: str, claim_id: str, versao: int, dados: Linha
    ) -> bool:
        with self._trava:
            chave = (workspace_id, claim_id, versao)
            if chave in self._revisoes:
                return False
            self._revisoes[chave] = self._linha(
                workspace_id, {"claim_id": claim_id, "versao": versao}, dados, None
            )
            return True

    def listar_revisoes(self, workspace_id: str, claim_id: str) -> list[Linha]:
        with self._trava:
            achadas = [
                deepcopy(r)
                for (ws, cid, _), r in self._revisoes.items()
                if ws == workspace_id and cid == claim_id
            ]
            return sorted(achadas, key=lambda r: int(r["versao"]))

    def listar_alvos_apagados(self, workspace_id: str) -> frozenset[tuple[str, str]]:
        with self._trava:
            return frozenset(
                (tipo, alvo_id)
                for ws, tipo, alvo_id in self.alvos_apagados
                if ws == workspace_id
            )

    def chave_do_alvo(self, workspace_id: str, alvo_tipo: str, alvo_id: str) -> bytes:
        with self._trava:
            # `uuid4` vem do gerador seguro do sistema; o pacote não importa `secrets`.
            return self._chaves.setdefault(
                (workspace_id, alvo_tipo, alvo_id), uuid4().bytes + uuid4().bytes
            )
