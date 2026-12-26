"""Apoio dos testes da captura (#350): o leitor sobre SQLite real e um site falso.

Só dados sintéticos: domínios reservados e CNPJs de `cnpj_sintetico`. O servidor é um
`httpx.MockTransport`, o relógio do transporte é falso e nada abre rede.
"""

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any

import httpx
from duravel_sintetico import WS, Contador
from duravel_sintetico import Ambiente as AmbienteDuravel
from duravel_sintetico import ambiente as ambiente_duravel
from site_conector import Ambiente as AmbienteDoSite
from site_conector import ambiente as ambiente_do_site
from site_conector import aprovada, dns_publico
from transporte_falso import Rota

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.empresas import ServicoEmpresas
from raio_x.execucao.captura import LeitorComCaptura, limites_do_transporte
from raio_x.execucao.investigacao_limites import LimitesDaInvestigacao
from raio_x.observacoes import ServicoObservacoes
from raio_x.pistas import ESCOPO_PADRAO, Action, Node
from raio_x.site.conector import abrir_transporte
from raio_x.site.manifesto import ACAO_LER, ADAPTADOR
from raio_x.site.transporte import EstadoPorDominio, Limites, Transporte

DOMINIO = "example.com"
RUN = "run-1"
LIMITES = limites_do_transporte(LimitesDaInvestigacao.ler())


def acao(dominio: str = DOMINIO) -> Action:
    return Action(ACAO_LER, Node("dominio", dominio), ESCOPO_PADRAO, ADAPTADOR)


def resposta(
    corpo: bytes, tipo: str = "text/html; charset=utf-8", status: int = 200
) -> httpx.Response:
    return httpx.Response(status, headers={"content-type": tipo}, content=corpo)


@dataclass
class Cenario:
    """O site falso, o banco e o que é preciso para montar leitores sobre os dois."""

    arm: ArmazenamentoSqlite
    site: AmbienteDoSite
    duravel: AmbienteDuravel
    empresas: ServicoEmpresas
    observacoes: ServicoObservacoes
    estado: EstadoPorDominio
    abertos: list[Limites] = field(default_factory=list)

    def abrir(self, limites: Limites) -> Transporte:
        self.abertos.append(limites)
        return abrir_transporte(
            limites,
            cliente=self.site.servidor.cliente(),
            relogio=self.site.relogio.agora,
            dormir=self.site.relogio.dormir,
            resolvedor_dns=dns_publico,
            guardrail_url=aprovada,
            estado=self.estado,
        )

    def leitor(
        self,
        *,
        ws: str = WS,
        execucao: str = RUN,
        limites: Limites = LIMITES,
        abrir: Callable[[Limites], Transporte] | None = None,
        transacao: Callable[[], AbstractContextManager[None]] | None = None,
        observacoes: Any = None,
    ) -> LeitorComCaptura:
        return LeitorComCaptura(
            workspace_id=ws,
            investigation_run_id=execucao,
            abrir=abrir or self.abrir,
            limites=limites,
            empresas=self.empresas,
            observacoes=observacoes or self.observacoes,
            transacao=transacao or self.duravel.eventos.transacao,
            agora=self.duravel.relogio,
        )

    # ------------------------------------------------------------ o que ficou gravado
    def ocorrencias(self, ws: str = WS) -> list[dict[str, Any]]:
        return self._linhas(
            "SELECT * FROM source_occurrence WHERE workspace_id = ? ORDER BY rowid", ws
        )

    def snapshots(self, ws: str = WS) -> list[dict[str, Any]]:
        return self._linhas(
            "SELECT s.*, o.referencia_de_origem AS url FROM snapshot s"
            " JOIN source_occurrence o USING (workspace_id, occurrence_id)"
            " WHERE s.workspace_id = ? ORDER BY s.rowid",
            ws,
        )

    def conteudos(self, ws: str = WS) -> list[tuple[str, str]]:
        """`(url, texto)` de cada Snapshot, na ordem de gravação, lido como a análise lê."""
        pares = []
        for linha in self.snapshots(ws):
            dados = self.observacoes.ler_conteudo(ws, linha["snapshot_id"])
            assert dados is not None
            pares.append((linha["url"], dados.decode("utf-8")))
        return pares

    def _linhas(self, sql: str, ws: str) -> list[dict[str, Any]]:
        cursor = self.arm.tx.execute(sql, (ws,))
        nomes = [coluna[0] for coluna in cursor.description]
        return [dict(zip(nomes, linha, strict=True)) for linha in cursor]


def cenario(
    arm: ArmazenamentoSqlite, rotas: Mapping[str, Rota] | None = None
) -> Cenario:
    site = ambiente_do_site(rotas)
    duravel = ambiente_duravel(arm)
    return Cenario(
        arm=arm,
        site=site,
        duravel=duravel,
        empresas=ServicoEmpresas(
            arm.empresas, agora=duravel.relogio, novo_id=Contador("em")
        ),
        observacoes=ServicoObservacoes(
            arm.observacoes, agora=duravel.relogio, novo_id=Contador("ob")
        ),
        estado=EstadoPorDominio(site.relogio.agora, site.relogio.dormir),
    )
