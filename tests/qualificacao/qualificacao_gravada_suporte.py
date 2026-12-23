"""Banco SQLite sintético para os testes de gravação da qualificação (#319). Nenhum dado real."""

import hashlib
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path

from raio_x.db.sqlite import ARQUIVO_TRANSACIONAL, ArmazenamentoSqlite
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.evidencias import Dimensao, Natureza, ServicoEvidencias
from raio_x.observacoes import ServicoObservacoes
from raio_x.qualificacao import (
    CriterioAvaliado,
    Dado,
    DadoDeFit,
    DadoDeIcp,
    EntradaDaQualificacao,
    HistoricoDeQualificacoes,
    Icp,
    QualificationPolicy,
    Referencia,
    Registro,
    TipoDeReferencia,
)

WS_A, WS_B = "ws-a", "ws-b"
INICIO = datetime(2026, 1, 15, 12, tzinfo=UTC)
VENCE = INICIO + timedelta(days=30)
OFERTA = "oferta-1"
VIZINHA = Alvo("company", "empresa-vizinha")
TELEFONE, EMAIL = "(11) 5555-0101", "contato@example.com"
VALORES = {
    "cadastro": "cadastro ativo",
    "telefone": TELEFONE,
    "email": EMAIL,
    "agenda": "sem agenda on-line",
}
# Execução -> prospecção; a avulsa não tem.
EXECUCOES = {"run-1": "prosp-1", "run-2": "prosp-1", "run-3": "prosp-2", "avulsa": None}
TABELAS = (
    "icp",
    "icp_ativacao",
    "qualification_policy",
    "qualification_policy_ativacao",
    "qualification",
    "gate_result",
    "gate_result_claim",
    "gate_result_evidencia",
    "qualification_vigencia",
    "qualification_execucao",
)


def icp(ws: str = WS_A, versao: int = 1) -> Icp:
    return Icp(ws, "icp-1", versao, ("tem-telefone",), ("é-concorrente",), ("extra",))


def politica(ws: str = WS_A, versao: int = 1, limiar: int = 7) -> QualificationPolicy:
    return QualificationPolicy(ws, "politica-1", versao, limiar)


def sha(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()


class Banco:
    """Uma conexão ao banco da pasta, com os serviços e um relógio que só anda quando mandado."""

    def __init__(self, pasta: Path, prefixo: str = "q") -> None:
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
        self.servico = HistoricoDeQualificacoes(
            self.arm.qualificacoes,
            self.atuais,
            agora=lambda: self.agora,
            novo_id=lambda: f"{prefixo}-{next(ids)}",
        )

    def alvo(self, ws: str = WS_A) -> Alvo:
        return Alvo("company", f"empresa-{ws}")

    # ------------------------------------------------------------------ referências
    def claim(self, ws: str, alvo: Alvo, campo: str) -> Referencia:
        """O Claim como está agora: a marca é o hash do valor vigente."""
        claim_id = f"{alvo.id}-{campo}"
        marca = sha(self.evidencias.valor_vigente(ws, claim_id))
        return Referencia(TipoDeReferencia.CLAIM, claim_id, marca)

    def evidencia(self, ws: str, evidence_id: str) -> Referencia:
        lida = self.evidencias.obter_evidencia(ws, evidence_id)
        assert lida is not None
        return Referencia(TipoDeReferencia.EVIDENCE, evidence_id, sha(lida.trecho))

    def atuais(self, ws: str, citadas: tuple[Referencia, ...]) -> Iterator[Referencia]:
        for ref in citadas:
            if ref.tipo is TipoDeReferencia.EVIDENCE:
                yield self.evidencia(ws, ref.id)
            else:
                valor = self.evidencias.valor_vigente(ws, ref.id)
                yield replace(ref, marca=sha(valor))

    # ------------------------------------------------------------------ dados
    def semear(self) -> None:
        empresas = ServicoEmpresas(self.arm.empresas, novo_id=lambda: "id-sem-uso")
        observacoes = ServicoObservacoes(self.arm.observacoes)
        for ws in (WS_A, WS_B):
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
                ws,
                ocorrencia,
                "".join(f"<p>{v}</p>" for v in VALORES.values()).encode(),
                capturado_em=INICIO,
            ).entidade
            for nome in ("agenda", "cadastro"):
                self.evidencias.registrar_evidencia(
                    ws,
                    snapshot_id=snapshot.snapshot_id,
                    trecho=VALORES[nome],
                    url_origem="https://example.com/",
                    tipo="observado",
                    evidence_id=f"ev-{nome}",
                )
            for alvo in (self.alvo(ws), VIZINHA):
                self.arm.empresas.inserir_company(
                    ws, alvo.id, "Empresa Sintética", None, INICIO.isoformat()
                )
                for campo, valor in VALORES.items():
                    self.evidencias.registrar_claim(
                        ws,
                        alvo=alvo,
                        campo=campo,
                        valor=valor,
                        dimensao=Dimensao.COMERCIAL,
                        natureza=Natureza.FATO,
                        claim_id=f"{alvo.id}-{campo}",
                    )
            self._semear_execucoes(ws)
            self.ativar(ws, icp(ws), politica(ws))

    def _semear_execucoes(self, ws: str) -> None:
        em = INICIO.isoformat()
        for prospeccao in ("prosp-1", "prosp-2", "prosp-vazia"):
            self.arm.tx.execute(
                "INSERT INTO prospecting_run (workspace_id, prospecting_run_id, estado, plano_sha256,"
                " plano, impressao, versoes, contagens, recusas, avisos, orcamento_esgotado,"
                " total_candidatos, total_ambiguos, criada_em)"
                " VALUES (?, ?, 'previa_pronta', ?, '{}', ?, '[]', '{}', '[]', '[]', 0, 1, 0, ?)",
                (ws, prospeccao, "a" * 64, "a" * 16, em),
            )
        for run, prospeccao in EXECUCOES.items():
            origem = "avulsa" if prospeccao is None else "prospeccao"
            self.arm.execucao.inserir_execucao(ws, run, origem, prospeccao, em)

    def ativar(self, ws: str, *versoes: Icp | QualificationPolicy) -> None:
        for v in versoes:
            if isinstance(v, Icp):
                self.servico.gravar_icp(v)
                self.servico.ativar_icp(ws, v.icp_id, v.versao, autor="Pessoa")
            else:
                self.servico.gravar_politica(v)
                self.servico.ativar_politica(ws, v.policy_id, v.versao, autor="Pessoa")

    # ------------------------------------------------------------------ qualificação
    def entrada(
        self,
        ws: str = WS_A,
        alvo: Alvo | None = None,
        oferta: str = OFERTA,
        **trocas: object,
    ) -> EntradaDaQualificacao:
        """Entrada em que os oito gates passam, com as trocas pedidas."""
        alvo = alvo or self.alvo(ws)

        def dado(*campos: str) -> Dado:
            return Dado(oferta, True, tuple(self.claim(ws, alvo, c) for c in campos))

        dados: dict[str, object] = {
            "identidade": dado("cadastro"),
            "cadastro_ativo": dado("cadastro"),
            "icp": DadoDeIcp(
                oferta,
                (
                    CriterioAvaliado(
                        "tem-telefone", True, (self.claim(ws, alvo, "telefone"),)
                    ),
                    CriterioAvaliado("é-concorrente", False),
                ),
            ),
            "fit": DadoDeFit(oferta, 7, (self.evidencia(ws, "ev-agenda"),)),
            "oportunidade": dado("agenda"),
            "contato": dado("telefone", "email"),
            "abordagem": dado("agenda"),
            "bloqueios": Dado(oferta, True),
        }
        return EntradaDaQualificacao(
            workspace_id=ws, alvo=alvo, oferta_id=oferta, **(dados | trocas)
        )

    def qualificar(
        self,
        entrada: EntradaDaQualificacao | None = None,
        run: str = "run-1",
        *,
        valida_ate: datetime = VENCE,
    ) -> Registro:
        """Qualifica com o ICP e a política ativos."""
        entrada = entrada or self.entrada()
        do_icp = self.servico.icp_ativo(entrada.workspace_id)
        da_politica = self.servico.politica_ativa(entrada.workspace_id)
        assert do_icp is not None and da_politica is not None
        return self.servico.qualificar(
            entrada,
            do_icp,
            da_politica,
            valida_ate=valida_ate,
            investigation_run_id=run,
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


def adulterar(
    pasta: Path, tabela: str, troca: str | None, onde: str = f"workspace_id = '{WS_A}'"
) -> None:
    """Muda (ou apaga, sem `troca`) linhas sem os gatilhos nem os CHECK, como quem mexe no arquivo por fora."""
    comando = f"UPDATE {tabela} SET {troca}" if troca else f"DELETE FROM {tabela}"  # noqa: S608 — textos fixos do teste.
    with sql_direto(pasta, pragmas=False) as conexao:
        conexao.execute("PRAGMA ignore_check_constraints = ON")
        gatilhos = conexao.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND tbl_name = ?",
            (tabela,),
        ).fetchall()
        for nome, _ in gatilhos:
            conexao.execute(f"DROP TRIGGER {nome}")
        assert conexao.execute(f"{comando} WHERE {onde}").rowcount >= 1
        for _, criacao in gatilhos:
            conexao.execute(criacao)
