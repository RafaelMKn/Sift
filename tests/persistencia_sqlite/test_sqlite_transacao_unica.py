"""Transação única sobre os dois arquivos SQLite (#104): tudo confirmado junto ou nada, sem estado
parcial visível, e a limpeza do conteúdo de Snapshot quando a última confirmação falha."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime

import pytest

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.empresas import ServicoEmpresas
from raio_x.erros import BancoOcupado, ErroPersistencia
from raio_x.observacoes import ServicoObservacoes

WS = "ws-transacao"


@pytest.fixture
def arm(tmp_path):
    with ArmazenamentoSqlite.abrir(tmp_path / "banco") as armazenamento:
        yield armazenamento


def _contar(arm: ArmazenamentoSqlite) -> tuple[int, int]:
    """(companies, conteúdos) vistos por conexões novas, como veria outro leitor."""
    with closing(sqlite3.connect(arm.caminho_transacional)) as tx:
        companies = tx.execute("SELECT count(*) FROM company").fetchone()[0]
    with closing(sqlite3.connect(arm.caminho_snapshots)) as snap:
        conteudos = snap.execute("SELECT count(*) FROM conteudo").fetchone()[0]
    return companies, conteudos


def _gravar(arm: ArmazenamentoSqlite) -> None:
    empresas = ServicoEmpresas(arm.empresas)
    observacoes = ServicoObservacoes(arm.observacoes)
    empresas.registrar_company(WS, "Empresa Exemplo")
    recurso = empresas.registrar_recurso(WS, "dominio", "exemplo.example.com").entidade
    ocorrencia = observacoes.registrar_ocorrencia(
        WS,
        recurso,
        fonte="https://exemplo.example.com/",
        referencia_de_origem="a/1",
        execucao="x",
        politica_fonte="teste",
    ).entidade
    observacoes.registrar_snapshot(
        WS, ocorrencia, b"conteudo", capturado_em=datetime(2026, 12, 1, tzinfo=UTC)
    )


def test_confirma_os_dois_arquivos_so_ao_sair_do_bloco(arm):
    with arm.transacao_unica():
        _gravar(arm)
        assert _contar(arm) == (0, 0)  # outro leitor não vê nada antes do fim
    assert _contar(arm) == (1, 1)


def test_erro_no_bloco_desfaz_os_dois_arquivos(arm):
    with pytest.raises(RuntimeError), arm.transacao_unica():
        _gravar(arm)
        raise RuntimeError("falha")
    assert _contar(arm) == (0, 0)
    assert not arm.tx.in_transaction and not arm.snap.in_transaction


def test_erro_do_sqlite_no_bloco_vira_erro_do_sift_e_desfaz(arm):
    with pytest.raises(ErroPersistencia), arm.transacao_unica():
        _gravar(arm)
        arm.tx.execute("SELECT * FROM tabela_que_nao_existe")
    assert _contar(arm) == (0, 0)


def test_nao_aninha_transacoes_unicas(arm):
    with pytest.raises(ErroPersistencia), arm.transacao_unica(), arm.transacao_unica():
        pass
    assert _contar(arm) == (0, 0)


def test_trava_ocupada_ao_abrir_desfaz_o_que_abriu(tmp_path):
    with ArmazenamentoSqlite.abrir(tmp_path / "banco", busy_timeout_ms=50) as arm:
        with closing(
            sqlite3.connect(arm.caminho_snapshots, isolation_level=None)
        ) as outro:
            outro.execute(
                "BEGIN IMMEDIATE"
            )  # outro escritor segura o arquivo de Snapshots
            with pytest.raises(BancoOcupado), arm.transacao_unica():
                pass
        assert not arm.tx.in_transaction and not arm.snap.in_transaction


def test_falha_ao_confirmar_apaga_o_conteudo_ja_confirmado(arm, monkeypatch):
    def nao_confirma(self):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(ArmazenamentoSqlite, "_confirmar_transacional", nao_confirma)
    with pytest.raises(BancoOcupado), arm.transacao_unica():
        _gravar(arm)
    assert _contar(arm) == (0, 0)
    assert not arm.tx.in_transaction


def test_falha_na_limpeza_nao_esconde_o_erro_de_confirmacao(arm, monkeypatch):
    def nao_confirma(self):
        raise ErroPersistencia("falha ao confirmar")

    def nao_apaga(self, chaves):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(ArmazenamentoSqlite, "_confirmar_transacional", nao_confirma)
    monkeypatch.setattr(ArmazenamentoSqlite, "_apagar_conteudo", nao_apaga)
    with (
        pytest.raises(ErroPersistencia, match="falha ao confirmar"),
        arm.transacao_unica(),
    ):
        _gravar(arm)
    companies, conteudos = _contar(arm)
    assert companies == 0  # as referências não ficaram
    assert (
        conteudos == 1
    )  # sobrou só conteúdo sem referência, que nenhuma consulta alcança


def test_limpeza_sem_conteudo_novo_nao_faz_nada(arm):
    arm._apagar_conteudo(set())
    assert not arm.snap.in_transaction


def test_limpeza_que_falha_desfaz_o_que_abriu_e_repassa_o_erro(arm):
    with pytest.raises(sqlite3.Error):
        arm._apagar_conteudo({("a", "b", "c")})  # type: ignore[arg-type]  # chave malformada
    assert not arm.snap.in_transaction
