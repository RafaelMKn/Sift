"""#543: armazenamento do histórico de ganhos e perdidos (migração 0021 e adaptador SQLite)."""

import json
import shutil
import sqlite3
from contextlib import contextmanager

import pytest
from catalogo_sintetico import cnpj_sintetico
from checks_da_0022 import com_os_checks_da_0022

from raio_x.db import sqlite as sqlite_db
from raio_x.db import sqlite_historico
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_historico import HistoricoSqlite
from raio_x.erros import ErroPersistencia

PASTA = sqlite_db.PASTA_MIGRACOES / "transacional"
ARQUIVO = PASTA / "0021_icp_historico.sql"
TABELAS = ("icp_historico", "icp_historico_linha", "icp_historico_proposta")
# Os dois ficam na mesma árvore: as chaves de A vêm todas antes das de B.
WS_A, WS_B = "ws-a", "ws-z"
EM = "2026-12-28T12:00:00+00:00"
MARCA = "marcador-543"
AMBOS = pytest.mark.parametrize("pragmas", [True, False])


def aceita(linha, referencia=None, *, tipo="cnpj", resultado="ganho", oferta=None):
    return {
        "linha": linha,
        "referencia_tipo": tipo,
        "referencia": referencia or cnpj_sintetico(linha),
        "resultado": resultado,
        "oferta": oferta,
        "data": None,
        "codigo": None,
    }


def recusada(linha, codigo="sem_identidade"):
    return dict.fromkeys(
        ("referencia_tipo", "referencia", "resultado", "oferta", "data")
    ) | {"linha": linha, "codigo": codigo}


def proposta(ws, historico_id, justificativa="justificativa sintética"):
    return {
        "workspace_id": ws,
        "historico_id": historico_id,
        "numero": 1,
        "oferta": None,
        "criado_em": EM,
        "modelo": "modelo-sintetico",
        "parametros_versao": "h1",
        "criterios": json.dumps([{"justificativa": justificativa}]),
    }


def inserir(conexao, tabela, linha, verbo="INSERT"):
    conexao.execute(
        f"{verbo} INTO {tabela} ({', '.join(linha)}) VALUES ({', '.join('?' * len(linha))})",  # noqa: S608 — nomes fixos do teste.
        tuple(linha.values()),
    )


def linhas(conexao, tabela):
    cursor = conexao.execute(f"SELECT * FROM {tabela} ORDER BY 1, 2, 3")  # noqa: S608
    nomes = [c[0] for c in cursor.description]
    return [dict(zip(nomes, linha, strict=True)) for linha in cursor.fetchall()]


def tudo(conexao):
    return {t: linhas(conexao, t) for t in TABELAS}


@pytest.fixture
def pasta(tmp_path):
    return tmp_path / "dados"


@pytest.fixture
def banco(pasta):
    armazenamento = ArmazenamentoSqlite.abrir(pasta)
    yield armazenamento
    armazenamento.fechar()


@pytest.fixture
def historico(banco):
    return HistoricoSqlite(banco)


@pytest.fixture
def cheio(banco, historico):
    """Um histórico com linha aceita, linha recusada e proposta em cada Workspace."""
    for ws, id_ in ((WS_A, "h-a"), (WS_B, "h-b")):
        assert historico.gravar_historico(
            ws, id_, EM, [aceita(2), recusada(3)], substitui=None
        )
        inserir(banco.tx, "icp_historico_proposta", proposta(ws, id_))
    assert all(linhas(banco.tx, t) for t in TABELAS)
    return banco


@contextmanager
def sql_cru(pasta, *, pragmas):
    """Outra conexão, com ou sem as travas que a aplicação liga."""
    conexao = sqlite3.connect(
        pasta / sqlite_db.ARQUIVO_TRANSACIONAL, isolation_level=None
    )
    try:
        ligado = "ON" if pragmas else "OFF"
        conexao.execute(f"PRAGMA foreign_keys = {ligado}")
        conexao.execute(f"PRAGMA recursive_triggers = {ligado}")
        yield conexao
    finally:
        conexao.close()


def bytes_do_banco(pasta):
    principal = pasta / sqlite_db.ARQUIVO_TRANSACIONAL
    wal = principal.with_name(principal.name + "-wal")
    return principal.read_bytes() + (wal.read_bytes() if wal.exists() else b"")


# ------------------------------------------------------------------ migração
def test_issue_543_banco_anterior_aceita_a_migracao_sem_perder_nada(tmp_path):
    anterior = tmp_path / "anterior"
    anterior.mkdir()
    for arquivo in PASTA.glob("*.sql"):
        if arquivo.name < ARQUIVO.name:
            shutil.copyfile(arquivo, anterior / arquivo.name)
    antigo = sqlite3.connect(":memory:", isolation_level=None)
    novo = sqlite3.connect(":memory:", isolation_level=None)
    sqlite_db.aplicar_migracoes(antigo, anterior)
    antigo.execute(
        "INSERT INTO company (workspace_id, company_id, nome, criado_em)"
        " VALUES (?, 'c1', 'Empresa Sintética', ?)",
        (WS_A, EM),
    )
    antes = set(antigo.iterdump())
    assert sqlite_db.aplicar_migracoes(antigo, PASTA)[0] == ARQUIVO.stem
    sqlite_db.aplicar_migracoes(novo, PASTA)
    esquema = "SELECT type, name, tbl_name, sql FROM sqlite_master"
    assert set(antigo.execute(esquema)) == set(novo.execute(esquema))
    assert com_os_checks_da_0022(antes) <= set(antigo.iterdump())
    assert antigo.execute("PRAGMA foreign_key_check").fetchall() == []


# ------------------------------------------------------------------ SQL direto
@AMBOS
@pytest.mark.parametrize("tabela", TABELAS)
def test_issue_543_sql_direto_nao_altera_nem_troca(cheio, pasta, tabela, pragmas):
    with sql_cru(pasta, pragmas=pragmas) as conexao:
        antes = tudo(conexao)
        linha = antes[tabela][0]
        coluna = list(linha)[-1]
        for sql in (
            f"UPDATE {tabela} SET {coluna} = {coluna}",  # noqa: S608
            f"UPDATE OR REPLACE {tabela} SET {coluna} = {coluna}",  # noqa: S608
        ):
            with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
                conexao.execute(sql)
        for verbo in ("INSERT", "INSERT OR REPLACE", "REPLACE", "INSERT OR IGNORE"):
            with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
                inserir(conexao, tabela, linha, verbo)
        assert tudo(conexao) == antes


@AMBOS
def test_issue_543_um_historico_por_workspace(cheio, pasta, pragmas):
    with sql_cru(pasta, pragmas=pragmas) as conexao:
        antes = tudo(conexao)
        outro = {"workspace_id": WS_A, "historico_id": "outro", "criado_em": EM}
        with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
            inserir(conexao, "icp_historico", outro, "INSERT OR REPLACE")
        assert tudo(conexao) == antes


@AMBOS
@pytest.mark.parametrize("tabela", TABELAS[1:])
@pytest.mark.parametrize(
    "troca",
    [{"historico_id": "inexistente"}, {"workspace_id": WS_B, "historico_id": "h-a"}],
    ids=["historico_inexistente", "historico_de_outro_workspace"],
)
def test_issue_543_linha_e_proposta_exigem_o_historico_do_workspace(
    cheio, pasta, tabela, troca, pragmas
):
    with sql_cru(pasta, pragmas=pragmas) as conexao:
        antes = tudo(conexao)
        linha = next(x for x in antes[tabela] if x["workspace_id"] == WS_A)
        with pytest.raises(sqlite3.IntegrityError, match="referencia_inexistente"):
            inserir(conexao, tabela, linha | troca)
        assert tudo(conexao) == antes


@pytest.mark.parametrize(
    "troca",
    [
        {"referencia": None},
        {"referencia": ""},
        {"referencia_tipo": "email"},
        {"resultado": "empate"},
        {"resultado": None},
        {"oferta": ""},
        {"data": "ontem"},
        {"linha": 0},
        {"codigo": "sem_identidade"},
    ],
)
def test_issue_543_linha_aceita_fora_do_contrato_e_recusada(cheio, pasta, troca):
    valida = aceita(9) | {"workspace_id": WS_A, "historico_id": "h-a"}
    with sql_cru(pasta, pragmas=True) as conexao:
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            inserir(conexao, "icp_historico_linha", valida | troca)
        inserir(conexao, "icp_historico_linha", valida)


@pytest.mark.parametrize(
    "troca",
    [
        {"codigo": "11222333000181"},
        {"codigo": ""},
        {"codigo": None},
        {"referencia_tipo": "dominio", "referencia": "valor.example"},
        {"resultado": "ganho"},
        {"oferta": "Oferta Sintética"},
        {"data": "2026-12-28"},
    ],
)
def test_issue_543_linha_recusada_guarda_so_numero_e_codigo(cheio, pasta, troca):
    valida = recusada(9) | {"workspace_id": WS_A, "historico_id": "h-a"}
    with sql_cru(pasta, pragmas=True) as conexao:
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            inserir(conexao, "icp_historico_linha", valida | troca)
        inserir(conexao, "icp_historico_linha", valida)


# ------------------------------------------------------------------ porta
def test_issue_543_le_as_linhas_em_ordem_e_isola_os_workspaces(historico):
    lote = [recusada(7), aceita(2), aceita(5, tipo="dominio", referencia="a.example")]
    assert historico.gravar_historico(WS_A, "h-a", EM, lote, substitui=None)
    assert historico.gravar_historico(WS_B, "h-b", EM, [aceita(2)], substitui=None)
    assert historico.ler_historico(WS_A) == {
        "historico_id": "h-a",
        "criado_em": EM,
        "linhas": [lote[1], lote[2], lote[0]],
    }
    assert historico.ler_historico("ws-vazio") is None
    assert historico.remover_historico(WS_A, "h-b") is False
    assert historico.remover_historico(WS_A, "h-a") is True
    assert historico.remover_historico(WS_A, "h-a") is False
    assert historico.ler_historico(WS_A) is None
    assert historico.ler_historico(WS_B)["linhas"] == [aceita(2)]


@pytest.mark.parametrize("substitui", [None, "h-b"])
def test_issue_543_segundo_envio_sem_o_id_certo_nao_muda_nada(
    cheio, historico, substitui
):
    antes = tudo(cheio.tx)
    assert not historico.gravar_historico(
        WS_A, "h-novo", EM, [aceita(5)], substitui=substitui
    )
    assert tudo(cheio.tx) == antes
    assert not cheio.tx.in_transaction


def test_issue_543_troca_com_o_id_certo_leva_linhas_e_propostas(cheio, historico):
    outro = [
        x for x in tudo(cheio.tx)["icp_historico_linha"] if x["workspace_id"] == WS_B
    ]
    assert historico.gravar_historico(WS_A, "h-novo", EM, [aceita(5)], substitui="h-a")
    assert historico.ler_historico(WS_A) == {
        "historico_id": "h-novo",
        "criado_em": EM,
        "linhas": [aceita(5)],
    }
    assert [x["workspace_id"] for x in linhas(cheio.tx, "icp_historico_proposta")] == [
        WS_B
    ]
    assert [
        x for x in tudo(cheio.tx)["icp_historico_linha"] if x["workspace_id"] == WS_B
    ] == outro


def test_issue_543_sem_historico_o_substitui_nao_impede_o_envio(historico):
    assert historico.gravar_historico(WS_A, "h-a", EM, [aceita(2)], substitui="antigo")
    assert historico.ler_historico(WS_A)["historico_id"] == "h-a"


def test_issue_543_falha_no_meio_da_troca_mantem_o_anterior(cheio, historico):
    antes = tudo(cheio.tx)
    lote = [aceita(2), aceita(3, resultado="empate"), aceita(4)]
    with pytest.raises(ErroPersistencia):
        historico.gravar_historico(WS_A, "h-novo", EM, lote, substitui="h-a")
    assert tudo(cheio.tx) == antes
    assert not cheio.tx.in_transaction


# ------------------------------------------------------------------ remoção
def _grande(banco, pasta, historico):
    """A com 2.000 linhas e B com 700, para o apagamento mexer em páginas divididas."""
    historico.gravar_historico(
        WS_A,
        "h-a",
        EM,
        [
            aceita(
                n,
                f"{MARCA}-{n:06d}.example",
                tipo="dominio",
                oferta="oferta " * (n % 7) or None,
            )
            for n in range(2, 2002)
        ],
        substitui=None,
    )
    historico.gravar_historico(
        WS_B,
        "h-b",
        EM,
        [aceita(n, f"outro-{n:06d}.example", tipo="dominio") for n in range(2, 702)],
        substitui=None,
    )
    inserir(banco.tx, "icp_historico_proposta", proposta(WS_A, "h-a", MARCA))
    banco.tx.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    assert bytes_do_banco(pasta).count(MARCA.encode()) > 2000


def _trocar(historico):
    assert historico.gravar_historico(WS_A, "h-novo", EM, [aceita(5)], substitui="h-a")


def _remover(historico):
    assert historico.remover_historico(WS_A, "h-a")


@pytest.mark.parametrize("apagar", [_remover, _trocar])
def test_issue_543_o_que_sai_nao_fica_no_arquivo_do_banco(
    banco, pasta, historico, apagar
):
    _grande(banco, pasta, historico)
    apagar(historico)
    assert MARCA.encode() not in bytes_do_banco(pasta)
    assert len(historico.ler_historico(WS_B)["linhas"]) == 700


def test_issue_543_secure_delete_vale_so_durante_o_apagamento(
    banco, pasta, historico, monkeypatch, caplog
):
    """Sem a compactação, é o `secure_delete` que zera o que saiu."""

    def ocupado(_conexao):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(sqlite_historico, "compactar", ocupado)
    historico.gravar_historico(
        WS_A,
        "h-a",
        EM,
        [aceita(n, f"{MARCA}-{n:06d}.example", tipo="dominio") for n in range(2, 802)],
        substitui=None,
    )
    banco.tx.execute("PRAGMA secure_delete = OFF")
    assert historico.remover_historico(WS_A, "h-a")
    assert banco.tx.execute("PRAGMA secure_delete").fetchone()[0] == 0
    banco.tx.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    assert MARCA.encode() not in bytes_do_banco(pasta)
    assert historico.ler_historico(WS_A) is None
    assert "historico_compactacao_adiada" in caplog.text
    assert MARCA not in caplog.text


def test_issue_543_com_leitor_no_banco_a_compactacao_adiada_avisa(pasta, caplog):
    """O leitor segura a foto: o checkpoint volta ocupado, sem erro, e fica para depois."""
    banco = ArmazenamentoSqlite.abrir(pasta, busy_timeout_ms=100)
    historico = HistoricoSqlite(banco)
    historico.gravar_historico(
        WS_A,
        "h-a",
        EM,
        [aceita(n, f"{MARCA}-{n}.example.net", tipo="dominio") for n in range(2, 102)],
        substitui=None,
    )
    banco.tx.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()

    with sql_cru(pasta, pragmas=True) as leitor:
        leitor.execute("BEGIN")
        leitor.execute("SELECT count(*) FROM icp_historico").fetchone()
        assert historico.remover_historico(WS_A, "h-a")
        assert "historico_compactacao_adiada" in caplog.text
        assert MARCA.encode() in bytes_do_banco(pasta)  # as páginas antigas ficam
        assert historico.ler_historico(WS_A) is None

    banco.fechar()  # a última conexão a fechar conclui o checkpoint
    assert MARCA.encode() not in bytes_do_banco(pasta)
    assert MARCA not in caplog.text
