"""Páginas e banco sintéticos dos testes dos Claims do site (#283). Nenhum dado real (L-001)."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path
from typing import Any

from raio_x.claims_site import ResultadoDoRegistro, registrar
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.empresas import Alvo, ResourceIdentity, ServicoEmpresas
from raio_x.evidencias import ArmazenamentoEmMemoria, ServicoEvidencias
from raio_x.observacoes import ServicoObservacoes, Snapshot, SourceOccurrence
from raio_x.site.extracao import DadosDoSite, extrair

WS = "ws-sintetico"
ALVO = Alvo("company", "empresa-sintetica")
URL = "https://empresa.example/"
INICIO = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
PRAZO = timedelta(days=30)
RESTRITA = "politica-restrita"

CNPJ_1 = "11.222.333/0001-81"
CNPJ_2 = "11.444.777/0001-61"
TEL_1 = "(11) 5555-0101"
TEL_2 = "(11) 5555-0102"
EMAIL_1 = "contato@empresa.example"
EMAIL_2 = "vendas@empresa.example"
RAZAO = "Empresa Sintetica de Testes Ltda"


def pagina(
    *,
    tipo: str = "Organization",
    cnpjs: tuple[str, ...] = (CNPJ_1,),
    telefones: tuple[str, ...] = (TEL_1,),
    emails: tuple[str, ...] = (EMAIL_1,),
    perfil: str | None = "empresasintetica",
    razao: str | None = RAZAO,
    extra: str = "",
) -> str:
    no: dict[str, Any] = {
        "@type": tipo,
        "name": "Nome Fantasia Sintetico",
    }
    if razao:
        no["legalName"] = razao
    corpo = "".join(f"<p>CNPJ: {c}</p>" for c in cnpjs)
    corpo += "".join(f"<p>Telefone comercial: {t}</p>" for t in telefones)
    corpo += "".join(f"<p>Escreva para {e} hoje</p>" for e in emails)
    if perfil:
        corpo += f'<a href="https://www.instagram.com/{perfil}/">Instagram</a>'
    return (
        "<html><head><title>Empresa Sintetica</title>"
        f'<script type="application/ld+json">{json.dumps(no)}</script></head>'
        f"<body>{corpo}{extra}</body></html>"
    )


@dataclass
class Banco:
    observacoes: ServicoObservacoes
    evidencias: ServicoEvidencias
    ocorrencia: SourceOccurrence
    recurso: ResourceIdentity
    sqlite: ArmazenamentoSqlite
    empresas: ServicoEmpresas

    def snapshot(self, conteudo: str) -> Snapshot:
        return self.observacoes.registrar_snapshot(
            WS, self.ocorrencia, conteudo.encode(), capturado_em=INICIO
        ).entidade

    def registrar(
        self,
        html: str,
        *,
        dados: DadosDoSite | None = None,
        snapshot: Snapshot | None = None,
        alvo: Alvo = ALVO,
        **trocas: Any,
    ) -> ResultadoDoRegistro:
        argumentos: dict[str, Any] = {
            "snapshot": snapshot or self.snapshot(html),
            "ocorrencia": self.ocorrencia,
            "recurso": self.recurso,
            "evidencias": self.evidencias,
            "observacoes": self.observacoes,
            "empresas": self.empresas,
            "fonte_restrita": lambda politica: politica == RESTRITA,
        }
        argumentos.update(trocas)
        return registrar(WS, dados or extrair(URL, html), alvo, **argumentos)

    def situacoes(self, resultado: ResultadoDoRegistro) -> list[Any]:
        ids = dict.fromkeys(r.claim_id for r in resultado.registradas)
        return [self.evidencias.situacao(WS, i, prazo=PRAZO) for i in ids]

    def contagens(self) -> dict[str, int]:
        """Linhas de observação, Claim, Evidence e vínculo, lidas pelas portas públicas."""
        arm = self.evidencias._arm  # noqa: SLF001 - só leitura no teste
        claims = arm.listar_claims_do_alvo(WS, ALVO.tipo, ALVO.id)
        refs = [r for c in claims for r in arm.listar_refs(WS, c["claim_id"])]
        return {
            "observacoes": len(self.observacoes.listar_observacoes(WS)),
            "claims": len(claims),
            "evidencias": len(
                {
                    r["evidence_id"]
                    for r in refs
                    if arm.obter_evidencia(WS, r["evidence_id"])
                }
            ),
            "vinculos": len(refs),
        }


def abrir(nome: str, pasta: Path, politica: str = "politica-livre") -> Banco:
    """Observações sempre no SQLite real; as evidências, na memória ou no SQLite."""
    ids = count(1)

    def novo_id() -> str:
        return f"id{next(ids):04d}"

    def agora() -> datetime:
        return INICIO

    sqlite = ArmazenamentoSqlite.abrir(pasta / "dados")
    empresas = ServicoEmpresas(sqlite.empresas, agora=agora, novo_id=novo_id)
    observacoes = ServicoObservacoes(sqlite.observacoes, agora=agora, novo_id=novo_id)
    empresas.registrar_company(WS, "Empresa Sintetica", company_id=ALVO.id)
    recurso = empresas.registrar_recurso(WS, "dominio", "example.com").entidade
    ocorrencia = observacoes.registrar_ocorrencia(
        WS,
        recurso,
        fonte="site",
        referencia_de_origem=URL,
        execucao="exec-1",
        politica_fonte=politica,
    ).entidade
    evidencias = ServicoEvidencias(
        ArmazenamentoEmMemoria() if nome == "memoria" else sqlite.evidencias,
        sqlite.observacoes,
        fonte_restrita=lambda p: p == RESTRITA,
        agora=agora,
        novo_id=novo_id,
    )
    return Banco(observacoes, evidencias, ocorrencia, recurso, sqlite, empresas)
