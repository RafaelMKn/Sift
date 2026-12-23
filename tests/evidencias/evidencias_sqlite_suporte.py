"""Suporte dos testes de contrato dos dois armazenamentos de evidências (#217). Só dados sintéticos.

`Backend` entrega, para a mesma fixture de dados, o armazenamento em memória ou o SQLite (com
Snapshots e FieldObservations de verdade no banco, porque a chave estrangeira os exige) e uma
segunda conexão para a concorrência: no SQLite, outra abertura do mesmo arquivo; na memória, o
mesmo objeto.
"""

import hashlib
import multiprocessing
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from itertools import count
from pathlib import Path
from typing import Any

from evidencias_sinteticas import (
    CAMPO_UNICO,
    INICIO,
    PAGINA,
    POLITICA_LIVRE,
    POLITICA_RESTRITA,
    TEL_1,
    TEL_2,
    WS_A,
    WS_B,
    ObservacoesSinteticas,
    Relogio,
    eh_restrita,
)

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.evidencias import (
    ArmazenamentoEmMemoria,
    ArmazenamentoEvidencias,
    ServicoEvidencias,
)
from raio_x.evidencias.armazenamento import LeituraDeObservacoes

AGORA = "2026-01-15T12:00:00+00:00"
OBSERVACOES = (
    ("obs-tel-1", "snap-1", "telefone", TEL_1),
    ("obs-tel-2", "snap-1", "telefone", TEL_2),
    ("obs-unico-1", "snap-1", CAMPO_UNICO, TEL_1),
    ("obs-unico-2", "snap-1", CAMPO_UNICO, TEL_2),
    ("obs-horario", "snap-1", "horario", "9h às 18h"),
    ("obs-tel-restrito", "snap-restrito", "telefone", TEL_1),
)


def _popular_sqlite(arm: ArmazenamentoSqlite) -> None:
    """Dois Workspaces, cada um com `snap-1` (livre) e `snap-restrito` e as observações do falso."""
    sha = hashlib.sha256(PAGINA).hexdigest()
    for ws in (WS_A, WS_B):
        arm.empresas.inserir_recurso(ws, "dominio", "example.com", AGORA)
        for snapshot_id, politica in (
            ("snap-1", POLITICA_LIVRE),
            ("snap-restrito", POLITICA_RESTRITA),
        ):
            ocorrencia = f"oc-{snapshot_id}"
            arm.observacoes.inserir_ocorrencia(
                ws, ocorrencia, "dominio", "example.com", "site",
                f"https://www.example.com/{snapshot_id}", "exec-1", politica, AGORA,
            )  # fmt: skip
            arm.observacoes.gravar_snapshot(
                ws, snapshot_id, ocorrencia, sha, PAGINA, INICIO.isoformat(), AGORA
            )
        for observation_id, snapshot_id, campo, valor in OBSERVACOES:
            arm.observacoes.inserir_observacao(
                ws,
                observation_id,
                {
                    "snapshot_id": snapshot_id,
                    "occurrence_id": f"oc-{snapshot_id}",
                    "recurso_tipo": "dominio",
                    "recurso_valor": "example.com",
                    "alvo_tipo": None,
                    "alvo_id": None,
                    "campo": campo,
                    "valor": valor,
                    "politica_fonte": POLITICA_LIVRE,
                    "versao_extracao": "1",
                    "lido_em": AGORA,
                },
                AGORA,
            )


class Conexao:
    """Uma conexão ao dado, para usar na thread que a abriu (a do `sqlite3` não é compartilhada)."""

    def __init__(
        self,
        armazenamento: ArmazenamentoEvidencias,
        observacoes: LeituraDeObservacoes,
        fechar: Callable[[], None],
    ) -> None:
        self.armazenamento = armazenamento
        self.observacoes = observacoes
        self.fechar = fechar


@dataclass
class Backend:
    nome: str
    armazenamento: ArmazenamentoEvidencias
    observacoes: LeituraDeObservacoes
    pasta: Path | None
    _abertos: list[ArmazenamentoSqlite]

    def abrir_conexao(self) -> Conexao:
        """Outra conexão ao mesmo dado: no SQLite, outra abertura do arquivo; na memória, o mesmo objeto."""
        if self.pasta is None:
            return Conexao(self.armazenamento, self.observacoes, lambda: None)
        arm = ArmazenamentoSqlite.abrir(self.pasta)
        return Conexao(arm.evidencias, arm.observacoes, arm.fechar)

    def fechar(self) -> None:
        for arm in self._abertos:
            arm.fechar()


class AlinhaLeituras:
    """Delega ao armazenamento e, depois de ler as revisões, espera a outra parte (corrida real).

    Sem isso, duas threads quase nunca leem as revisões antes de a outra gravar, e o conflito da
    mesma versão não é exercitado.
    """

    def __init__(self, armazenamento: ArmazenamentoEvidencias, barreira: Any) -> None:
        self._arm = armazenamento
        self._barreira = barreira

    def __getattr__(self, nome: str) -> Any:
        return getattr(self._arm, nome)

    def listar_revisoes(self, workspace_id: str, claim_id: str) -> Any:
        lidas = self._arm.listar_revisoes(workspace_id, claim_id)
        self._barreira.wait(timeout=30)
        return lidas


def abrir_backend(nome: str, tmp_path: Path) -> Backend:
    if nome == "memoria":
        obs = ObservacoesSinteticas()
        for ws in (WS_A, WS_B):
            obs.adicionar_snapshot(ws, "snap-1")
            obs.adicionar_snapshot(ws, "snap-restrito", politica=POLITICA_RESTRITA)
            for observation_id, snapshot_id, campo, valor in OBSERVACOES:
                obs.adicionar_observacao(ws, observation_id, snapshot_id, campo, valor)
        return Backend(nome, ArmazenamentoEmMemoria(), obs, None, [])
    pasta = tmp_path / "dados"
    arm = ArmazenamentoSqlite.abrir(pasta)
    _popular_sqlite(arm)
    return Backend(nome, arm.evidencias, arm.observacoes, pasta, [arm])


def servico_sobre(
    armazenamento: ArmazenamentoEvidencias,
    observacoes: LeituraDeObservacoes,
    *,
    prefixo: str = "id",
    relogio: Callable[[], Any] | None = None,
) -> tuple[ServicoEvidencias, Relogio]:
    rel = Relogio()
    ids = count(1)
    servico = ServicoEvidencias(
        armazenamento,
        observacoes,
        fonte_restrita=eh_restrita,
        agora=relogio or rel,
        novo_id=lambda: f"{prefixo}{next(ids):04d}",
    )
    return servico, rel


def depois(rel: Relogio, **tempo: int) -> None:
    rel.avancar(timedelta(**tempo))


# ---------------------------------------------------------------------- processos de verdade
def _trabalhador(pasta: str, ws: str, indice: int, barreira: Any, saida: Any) -> None:
    arm = ArmazenamentoSqlite.abrir(Path(pasta))
    try:
        barreira.wait(timeout=60)
        dados = {
            "revisor": f"revisor-{indice}",
            "motivo": "Correção concorrente",
            "valor_corrigido": f"valor-{indice}",
            "revisado_em": AGORA,
        }
        saida.put((indice, arm.evidencias.inserir_revisao(ws, "claim-1", 2, dados)))
    finally:
        arm.fechar()


def revisar_em_processos(pasta: Path, ws: str, quantos: int) -> list[tuple[int, bool]]:
    """`quantos` processos de verdade gravam a versão 2 do mesmo Claim, largando juntos."""
    contexto = multiprocessing.get_context("spawn")
    barreira = contexto.Barrier(quantos)
    saida = contexto.Queue()
    processos = [
        contexto.Process(target=_trabalhador, args=(str(pasta), ws, n, barreira, saida))
        for n in range(quantos)
    ]
    for p in processos:
        p.start()
    resultados = [saida.get(timeout=120) for _ in processos]
    for p in processos:
        p.join(timeout=60)
    assert all(p.exitcode == 0 for p in processos)
    return sorted(resultados)
