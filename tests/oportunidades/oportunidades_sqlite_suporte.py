"""Banco SQLite sintético para os testes de gravação de oportunidades (#315). Nenhum dado real."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path

from raio_x.db.sqlite import ARQUIVO_TRANSACIONAL, ArmazenamentoSqlite
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.evidencias import Dimensao, Natureza, ServicoEvidencias
from raio_x.observacoes import ServicoObservacoes
from raio_x.oportunidades import (
    SEM_IA,
    EntradaDaAnalise,
    FitDaOferta,
    OfertaAnalisada,
    Proposicao,
    Registro,
    RegistroDaProposicao,
    RegistroDoFit,
    ResultadoDoCriterio,
    ServicoOportunidades,
)

WS_A, WS_B = "ws-a", "ws-b"
INICIO = datetime(2026, 1, 15, 12, tzinfo=UTC)
PRAZO = timedelta(days=30)
TELEFONE = "(11) 5555-0101"
COM_IA = "a" * 64
OUTRA_IA = "b" * 64
PADRAO = "padrao"
FIT = RegistroDoFit("c" * 64, "calculado", ("ev-atendimento",))
VAZIA = RegistroDaProposicao("falha_do_provedor")
SEM_PROPOSTA = RegistroDaProposicao("sem_proposta")
PROPOSTA = RegistroDaProposicao(
    "proposta",
    Proposicao(hipotese="Atendimento manual.", pergunta="Como atendem hoje?"),
    ("claim-atendimento",),
)
VALORES = {
    "telefone": TELEFONE,
    "atendimento": "somente por telefone",
    "agenda": "sem agenda on-line",
}
PAGINA = "".join(f"<p>{campo}: {valor}</p>" for campo, valor in VALORES.items())
TABELAS = (
    "oportunidade",
    "oportunidade_fit",
    "oportunidade_fit_evidencia",
    "oportunidade_fit_criterio",
    "oportunidade_proposicao",
    "oportunidade_claim",
    "oportunidade_claim_evidencia",
    "oportunidade_contraindicacao",
    "oportunidade_contraindicacao_claim",
    "oportunidade_vigencia",
    "briefing_versao",
)


def oferta(ws: str = WS_A, oferta_id: str = "oferta-1", **campos: str):
    base = {
        "nome": "Oferta Sintética",
        "categoria": "",
        "descricao": "Descrição inventada.",
        "criterio_3": "Critério três.",
        "criterio_7": "Critério sete.",
        "versao_matriz": "v1",
    }
    return OfertaAnalisada(ws, oferta_id, **(base | campos))


class Banco:
    """Uma conexão ao banco da pasta, com os serviços e um relógio que só anda quando mandado."""

    def __init__(self, pasta: Path, prefixo: str = "op") -> None:
        self.pasta = pasta
        self.arm = ArmazenamentoSqlite.abrir(pasta)
        self.agora = INICIO
        ids = count(1)
        self.evidencias = ServicoEvidencias(
            self.arm.evidencias,
            self.arm.observacoes,
            fonte_restrita=lambda _: False,
            agora=lambda: self.agora,
        )
        self.servico = ServicoOportunidades(
            self.arm.oportunidades,
            self.evidencias,
            agora=lambda: self.agora,
            novo_id=lambda: f"{prefixo}-{next(ids)}",
        )

    def alvo(self, ws: str = WS_A) -> Alvo:
        return Alvo("company", f"empresa-{ws}")

    def semear(self) -> None:
        empresas = ServicoEmpresas(self.arm.empresas, novo_id=lambda: "id-sem-uso")
        observacoes = ServicoObservacoes(self.arm.observacoes)
        for ws in (WS_A, WS_B):
            for nome in (f"empresa-{ws}", "empresa-vizinha"):
                self.arm.empresas.inserir_company(
                    ws, nome, "Empresa Sintética", None, INICIO.isoformat()
                )
            recurso = empresas.registrar_recurso(ws, "dominio", "example.com").entidade
            ocorrencia = observacoes.registrar_ocorrencia(
                ws,
                recurso,
                fonte="site",
                referencia_de_origem="https://example.com/",
                execucao="exec-1",
                politica_fonte="livre",
            ).entidade
            snapshot = observacoes.registrar_snapshot(
                ws, ocorrencia, PAGINA.encode(), capturado_em=INICIO
            ).entidade
            for campo, valor in VALORES.items():
                self.evidencias.registrar_claim(
                    ws,
                    alvo=self.alvo(ws),
                    campo=campo,
                    valor=valor,
                    dimensao=Dimensao.COMERCIAL,
                    natureza=Natureza.FATO,
                    claim_id=f"claim-{campo}",
                )
                evidencia = self.evidencias.registrar_evidencia(
                    ws,
                    snapshot_id=snapshot.snapshot_id,
                    trecho=f"{campo}: {valor}",
                    url_origem="https://example.com/",
                    tipo="observado",
                    evidence_id=f"ev-{campo}",
                ).entidade
                self.evidencias.vincular(ws, f"claim-{campo}", evidencia.evidence_id)

    def entrada(
        self,
        ws: str = WS_A,
        *campos: str,
        nota: int | None = 7,
        da_oferta: OfertaAnalisada | None = None,
        criterios: tuple[ResultadoDoCriterio, ...] = (),
    ) -> EntradaDaAnalise:
        da_oferta = da_oferta or oferta(ws)
        estado = "sem_dados" if nota is None else "pontuado" if nota else "proibido"
        return EntradaDaAnalise(
            ws,
            self.alvo(ws),
            da_oferta,
            FitDaOferta(
                ws, self.alvo(ws), da_oferta.oferta_id, estado, nota, criterios
            ),
            tuple(
                self.evidencias.situacao(ws, f"claim-{c}", prazo=PRAZO)
                for c in (campos or tuple(VALORES))
            ),
        )

    def gravar(
        self,
        entrada: EntradaDaAnalise | None = None,
        *,
        fit: RegistroDoFit = FIT,
        proposicao: RegistroDaProposicao = VAZIA,
        chave_da_ia: str = PADRAO,
    ) -> Registro:
        """Sem chave dada, a proposta com texto usa a da IA e a vazia, `sem_ia`."""
        if chave_da_ia == PADRAO:
            proposta = getattr(proposicao, "proposicao", Proposicao())
            chave_da_ia = SEM_IA if proposta == Proposicao() else COM_IA
        return self.servico.registrar_analise(
            entrada or self.entrada(),
            fit=fit,
            proposicao=proposicao,
            chave_da_ia=chave_da_ia,
            prazo=PRAZO,
        )

    def contar(self, tabela: str) -> int:
        return int(
            self.arm.tx.execute(f"SELECT count(*) FROM {tabela}").fetchone()[0]  # noqa: S608 — nome fixo do teste.
        )


@contextmanager
def sql_direto(pasta: Path, *, pragmas: bool) -> Iterator[sqlite3.Connection]:
    """Conexão de fora do Sift, com ou sem os PRAGMA que ele liga."""
    conexao = sqlite3.connect(pasta / ARQUIVO_TRANSACIONAL, isolation_level=None)
    try:
        for nome in ("foreign_keys", "recursive_triggers"):
            conexao.execute(f"PRAGMA {nome} = {'ON' if pragmas else 'OFF'}")
        yield conexao
    finally:
        conexao.close()


def adulterar(pasta: Path, tabela: str, sql: str) -> None:
    """Executa `sql` sem os gatilhos da tabela, como quem mexe no arquivo por fora."""
    with sql_direto(pasta, pragmas=False) as conexao:
        gatilhos = conexao.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND tbl_name = ?",
            (tabela,),
        ).fetchall()
        for nome, _ in gatilhos:
            conexao.execute(f"DROP TRIGGER {nome}")
        assert conexao.execute(sql).rowcount == 1
        for _, criacao in gatilhos:
            conexao.execute(criacao)
