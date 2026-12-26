"""Base de empresas sintética (#322). Nenhum dado real; os CNPJs são os de
`tests/persistencia_sqlite/sinteticos.py`, gerados por script; domínios reservados."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path
from typing import Any

from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.evidencias import ServicoEvidencias
from raio_x.observacoes import ServicoObservacoes

AGORA = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
WS = "beta"
OUTRO_WS = "outro"
POLITICA = "politica-livre"
POLITICA_RESTRITA = "politica-restrita"
CNPJ_MATRIZ = "15740317000131"
CNPJ_FILIAL = "15740317000212"
CNPJ_RAIZ = "15740317"
# Onze dígitos em sequência, à vista fictícios: só o formato importa para a máscara.
CPF_SINTETICO = "123.456.789-01"
MASCARA = "***.***.***-**"


@dataclass
class Base:
    """Grava pelos serviços de verdade; o relógio e os ids são previsíveis."""

    saida: Path
    ws: str = WS
    _arm: ArmazenamentoSqlite | None = None
    _ids: Any = field(default_factory=lambda: count(1))

    def __enter__(self) -> "Base":
        self._arm = ArmazenamentoSqlite.abrir(pasta_do_banco(self.saida))
        self.empresas = ServicoEmpresas(
            self._arm.empresas, agora=lambda: AGORA - timedelta(days=1), novo_id=self.id
        )
        self.observacoes = ServicoObservacoes(
            self._arm.observacoes, agora=lambda: AGORA, novo_id=self.id
        )
        return self

    def __exit__(self, *_: object) -> None:
        assert self._arm is not None
        self._arm.fechar()

    def id(self) -> str:
        return f"{self.ws}-{next(self._ids):05d}"

    def empresa(self, nome: str, *, id_: str | None = None, **outros: Any) -> str:
        return self.empresas.registrar_company(
            self.ws, nome, company_id=id_, **outros
        ).entidade.company_id

    def unidade(self, company_id: str, **outros: Any) -> str:
        return self.empresas.registrar_estabelecimento(
            self.ws, company_id, **outros
        ).entidade.establishment_id

    def ler(
        self,
        alvo: Alvo | None,
        fonte: str = "rfb",
        *,
        ha_dias: int = 1,
        politica: str = POLITICA,
        dominio: str = "example.com",
        pagina: str | None = None,
        **campos: str,
    ) -> Any:
        """Uma leitura por campo, de um Snapshot próprio; devolve o Snapshot."""
        n = self.id()
        recurso = self.empresas.registrar_recurso(self.ws, "dominio", dominio).entidade
        ocorrencia = self.observacoes.registrar_ocorrencia(
            self.ws,
            recurso,
            fonte=fonte,
            referencia_de_origem=pagina or f"ref-{n}",
            execucao=f"exec-{n}",
            politica_fonte=politica,
        ).entidade
        quando = AGORA - timedelta(days=ha_dias)
        snapshot = self.observacoes.registrar_snapshot(
            self.ws, ocorrencia, f"Conteudo sintetico {n}".encode(), capturado_em=quando
        ).entidade
        for campo, valor in campos.items():
            self.observacoes.registrar_observacao(
                self.ws,
                snapshot=snapshot,
                ocorrencia=ocorrencia,
                recurso=recurso,
                campo=campo,
                valor=valor,
                versao_extracao="1",
                lido_em=quando,
                alvo=alvo,
            )
        return snapshot

    def marcar_restrita(self, snapshot: Any) -> None:
        """Uma Evidence de fonte restrita: é assim que o banco registra que a política é restrita."""
        assert self._arm is not None
        ServicoEvidencias(
            self._arm.evidencias,
            self._arm.observacoes,
            fonte_restrita=lambda politica: politica == POLITICA_RESTRITA,
            novo_id=self.id,
        ).registrar_evidencia(
            self.ws,
            snapshot_id=snapshot.snapshot_id,
            trecho="Conteudo sintetico",
            url_origem="https://example.com/",
            tipo="observado",
        )


def company(id_: str) -> Alvo:
    return Alvo("company", id_)


def unidade(id_: str) -> Alvo:
    return Alvo("establishment", id_)
