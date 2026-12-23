"""Dados e falsos sintéticos dos testes de evidências (#200). Nenhum dado real (L-001)."""

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import count

from raio_x.empresas import Alvo
from raio_x.evidencias import (
    ArmazenamentoEmMemoria,
    ServicoEvidencias,
    Veredito,
)
from raio_x.observacoes import Linha

WS_A = "ws-a"
WS_B = "ws-b"
INICIO = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
PRAZO = timedelta(days=30)
ALVO = Alvo("company", "empresa-exemplo-1")
OUTRO_ALVO = Alvo("company", "empresa-exemplo-2")
POLITICA_LIVRE = "politica-livre"
POLITICA_RESTRITA = "politica-restrita"
URL = "https://www.example.com/contato"

# Campo de valor único para os testes de conflito: `telefone` aceita vários valores (#264).
CAMPO_UNICO = "telefone_principal"
TEL_1 = "(11) 5555-0101"
TEL_2 = "(11) 5555-0102"
TEL_RESTRITO = "(11) 5555-0777"  # valor da FieldObservation de fonte restrita
TRECHO_TEL_1 = f"Telefone comercial: {TEL_1}"
TRECHO_TEL_2 = f"Telefone alternativo: {TEL_2}"
TRECHO_HORARIO = "Horário de atendimento: segunda a sexta, das 9h às 18h"
PAGINA = (
    "<html><body><h1>Empresa Exemplo</h1>"
    f"<p>{TRECHO_TEL_1}</p><p>{TRECHO_TEL_2}</p><p>{TRECHO_HORARIO}</p>"
    "<p>Entrega em todo o Brasil em até 5 dias</p></body></html>"
).encode()


def eh_restrita(politica: str) -> bool:
    return politica == POLITICA_RESTRITA


class Relogio:
    def __init__(self, inicio: datetime = INICIO) -> None:
        self.agora_ = inicio

    def __call__(self) -> datetime:
        return self.agora_

    def avancar(self, quanto: timedelta) -> None:
        self.agora_ += quanto


class ObservacoesSinteticas:
    """Falso de `LeituraDeObservacoes`: guarda por `(workspace_id, chave)`, como o armazenamento real."""

    def __init__(self) -> None:
        self.ocorrencias: dict[tuple[str, str], Linha] = {}
        self.snapshots: dict[tuple[str, str], Linha] = {}
        self.conteudos: dict[tuple[str, str], bytes] = {}
        self.observacoes: dict[tuple[str, str], Linha] = {}

    def adicionar_snapshot(
        self,
        ws: str,
        snapshot_id: str,
        conteudo: bytes = PAGINA,
        *,
        politica: str = POLITICA_LIVRE,
        capturado_em: datetime = INICIO,
    ) -> Linha:
        occurrence_id = f"oc-{snapshot_id}"
        sha = hashlib.sha256(conteudo).hexdigest()
        self.ocorrencias[(ws, occurrence_id)] = {
            "workspace_id": ws,
            "occurrence_id": occurrence_id,
            "politica_fonte": politica,
        }
        linha: Linha = {
            "workspace_id": ws,
            "snapshot_id": snapshot_id,
            "occurrence_id": occurrence_id,
            "sha256": sha,
            "capturado_em": capturado_em.isoformat(),
        }
        self.snapshots[(ws, snapshot_id)] = linha
        self.conteudos[(ws, sha)] = conteudo
        return linha

    def adicionar_observacao(
        self,
        ws: str,
        observation_id: str,
        snapshot_id: str,
        campo: str,
        valor: str,
        alvo: Alvo | None = None,
    ) -> None:
        self.observacoes[(ws, observation_id)] = {
            "workspace_id": ws,
            "observation_id": observation_id,
            "snapshot_id": snapshot_id,
            "campo": campo,
            "valor": valor,
            "alvo_tipo": alvo.tipo if alvo else None,
            "alvo_id": alvo.id if alvo else None,
        }

    def obter_ocorrencia(self, workspace_id: str, occurrence_id: str) -> Linha | None:
        return self.ocorrencias.get((workspace_id, occurrence_id))

    def obter_snapshot(self, workspace_id: str, snapshot_id: str) -> Linha | None:
        return self.snapshots.get((workspace_id, snapshot_id))

    def ler_conteudo(self, workspace_id: str, sha256: str) -> bytes | None:
        return self.conteudos.get((workspace_id, sha256))

    def obter_observacao(self, workspace_id: str, observation_id: str) -> Linha | None:
        return self.observacoes.get((workspace_id, observation_id))


@dataclass
class ValidadorFalso:
    """Falso de `ValidadorSemantico`: devolve `resposta` e registra cada chamada."""

    resposta: object = Veredito.NAO_SUSTENTA
    chamadas: list[dict[str, object]] = field(default_factory=list)

    def avaliar(self, *, alvo: Alvo, campo: str, valor: str, trecho: str) -> Veredito:
        self.chamadas.append(
            {"alvo": alvo, "campo": campo, "valor": valor, "trecho": trecho}
        )
        return self.resposta  # type: ignore[return-value]


class ArmazenamentoEspiao(ArmazenamentoEmMemoria):
    """Guarda tudo o que cada `inserir_*` recebeu, para provar o que não foi entregue (L-103)."""

    def __init__(self) -> None:
        super().__init__()
        self.recebido: list[tuple[str, str, Linha, str]] = []  # Evidence
        self.refs_recebidos: list[tuple[str, str, str, Linha, str]] = []  # EvidenceRef
        self.escritas: list[tuple[str, tuple[object, ...]]] = []  # todas, em ordem

    def inserir_claim(
        self, workspace_id: str, claim_id: str, dados: Linha, criado_em: str
    ) -> bool:
        self.escritas.append(("claim", (workspace_id, claim_id, dict(dados))))
        return super().inserir_claim(workspace_id, claim_id, dados, criado_em)

    def inserir_evidencia(
        self, workspace_id: str, evidence_id: str, dados: Linha, criado_em: str
    ) -> bool:
        self.recebido.append((workspace_id, evidence_id, dict(dados), criado_em))
        self.escritas.append(("evidencia", (workspace_id, evidence_id, dict(dados))))
        return super().inserir_evidencia(workspace_id, evidence_id, dados, criado_em)

    def inserir_ref(
        self,
        workspace_id: str,
        claim_id: str,
        evidence_id: str,
        dados: Linha,
        criado_em: str,
    ) -> bool:
        self.refs_recebidos.append(
            (workspace_id, claim_id, evidence_id, dict(dados), criado_em)
        )
        self.escritas.append(
            ("ref", (workspace_id, claim_id, evidence_id, dict(dados)))
        )
        return super().inserir_ref(
            workspace_id, claim_id, evidence_id, dados, criado_em
        )

    def inserir_revisao(
        self, workspace_id: str, claim_id: str, versao: int, dados: Linha
    ) -> bool:
        self.escritas.append(("revisao", (workspace_id, claim_id, versao, dict(dados))))
        return super().inserir_revisao(workspace_id, claim_id, versao, dados)


@dataclass
class Cenario:
    servico: ServicoEvidencias
    armazenamento: ArmazenamentoEmMemoria
    observacoes: ObservacoesSinteticas
    relogio: Relogio
    validador: ValidadorFalso | None


def montar(
    *,
    validador: ValidadorFalso | None = None,
    armazenamento: ArmazenamentoEmMemoria | None = None,
) -> Cenario:
    """Serviço com dois Workspaces, cada um com o Snapshot `snap-1` da mesma página."""
    arm = armazenamento if armazenamento is not None else ArmazenamentoEmMemoria()
    obs = ObservacoesSinteticas()
    for ws in (WS_A, WS_B):
        obs.adicionar_snapshot(ws, "snap-1")
        obs.adicionar_snapshot(ws, "snap-restrito", politica=POLITICA_RESTRITA)
        obs.adicionar_observacao(ws, "obs-tel-1", "snap-1", "telefone", TEL_1)
        obs.adicionar_observacao(ws, "obs-tel-2", "snap-1", "telefone", TEL_2)
        obs.adicionar_observacao(ws, "obs-horario", "snap-1", "horario", "9h às 18h")
        obs.adicionar_observacao(
            ws, "obs-tel-restrito", "snap-restrito", "telefone", TEL_1
        )
    relogio = Relogio()
    ids = count(1)
    servico = ServicoEvidencias(
        arm,
        obs,
        fonte_restrita=eh_restrita,
        validador=validador,
        agora=relogio,
        novo_id=lambda: f"id{next(ids):04d}",
    )
    return Cenario(servico, arm, obs, relogio, validador)


def claim_telefone(c: Cenario, ws: str = WS_A, valor: str = TEL_1, **extra: object):
    argumentos: dict[str, object] = {
        "alvo": ALVO,
        "campo": "telefone",
        "valor": valor,
        "dimensao": "comercial",
        "natureza": "fato",
    } | extra
    return c.servico.registrar_claim(ws, **argumentos).entidade  # type: ignore[arg-type]


def evidencia(
    c: Cenario,
    ws: str = WS_A,
    *,
    trecho: str = TRECHO_TEL_1,
    snapshot_id: str = "snap-1",
    tipo: str = "observado",
    **extra: object,
):
    argumentos: dict[str, object] = {
        "snapshot_id": snapshot_id,
        "trecho": trecho,
        "url_origem": URL,
        "tipo": tipo,
    } | extra
    return c.servico.registrar_evidencia(ws, **argumentos).entidade  # type: ignore[arg-type]
