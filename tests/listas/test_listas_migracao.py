"""Migração 0014 (#320): esquema, histórico contra SQL direto, isolamento e backup."""

import re
import shutil
import sqlite3

import pytest
from checks_da_0022 import com_os_checks_da_0022
from gatilhos_da_0020 import sem_os_trocados
from listas_gravadas_suporte import (
    INICIO,
    LISTA,
    OFERTA,
    TABELAS,
    TELEFONE,
    TELEFONE_GRAVADO,
    WS_A,
    WS_B,
    alvo,
    chave,
    sql_cru,
)

from raio_x import cli
from raio_x.db import sqlite as sqlite_db
from raio_x.erros import ErroPersistencia
from raio_x.listas import (
    ENTRADAS,
    SAIDAS,
    MotivoDoBloqueio,
    MotivoDoHistorico,
    TipoDeBloqueio,
)

PASTA = sqlite_db.PASTA_MIGRACOES / "transacional"
ARQUIVO = PASTA / "0014_listas.sql"
AGORA = INICIO.isoformat()
AMBOS = pytest.mark.parametrize("pragmas", [True, False])


def _bloquear(banco, tipo=TipoDeBloqueio.TELEFONE, valor=TELEFONE):
    return banco.listas.bloquear(
        WS_A, tipo, valor, MotivoDoBloqueio.RECLAMACAO, autor="Pessoa"
    )


@pytest.fixture
def cheio(banco):
    """Linha em cada tabela da 0014."""
    banco.incluir()
    banco.listas.registrar_entrega(WS_A, chave())
    _bloquear(banco)
    assert all(banco.contar(t) for t in TABELAS)
    return banco


def _linhas(conexao, tabela):
    cursor = conexao.execute(f"SELECT * FROM {tabela}")  # noqa: S608 — nome fixo do teste.
    nomes = [c[0] for c in cursor.description]
    return [dict(zip(nomes, linha, strict=True)) for linha in cursor.fetchall()]


def _tudo(conexao):
    return {t: _linhas(conexao, t) for t in TABELAS}


def _inserir(conexao, tabela, linha, verbo="INSERT"):
    conexao.execute(
        f"{verbo} INTO {tabela} ({', '.join(linha)}) VALUES ({', '.join('?' * len(linha))})",  # noqa: S608
        tuple(linha.values()),
    )


# ------------------------------------------------------------------ esquema
def _ate_a_0013(tmp_path):
    pasta = tmp_path / "ate-0013"
    pasta.mkdir()
    for arquivo in PASTA.glob("*.sql"):
        if arquivo.name[:4] <= "0013":
            shutil.copyfile(arquivo, pasta / arquivo.name)
    return pasta


def test_issue_320_banco_anterior_chega_ao_esquema_do_banco_novo(tmp_path):
    antigo = sqlite3.connect(":memory:", isolation_level=None)
    novo = sqlite3.connect(":memory:", isolation_level=None)
    sqlite_db.aplicar_migracoes(antigo, _ate_a_0013(tmp_path))
    antigo.execute(
        "INSERT INTO company (workspace_id, company_id, nome, criado_em) VALUES (?, 'c', 'N', 'x')",
        (WS_A,),
    )
    antes = set(antigo.iterdump())
    aplicadas = sqlite_db.aplicar_migracoes(antigo, PASTA)
    assert aplicadas[0] == "0014_listas"
    sqlite_db.aplicar_migracoes(novo, PASTA)
    consulta = "SELECT type, name, tbl_name, sql FROM sqlite_master"
    assert set(antigo.execute(consulta)) == set(novo.execute(consulta))
    assert com_os_checks_da_0022(sem_os_trocados(antes)) <= set(antigo.iterdump())
    assert antigo.execute("PRAGMA foreign_key_check").fetchall() == []


def test_issue_320_falha_no_meio_da_0014_desfaz_tudo(tmp_path):
    pasta = _ate_a_0013(tmp_path)
    conexao = sqlite3.connect(":memory:", isolation_level=None)
    sqlite_db.aplicar_migracoes(conexao, pasta)
    antes = tuple(conexao.iterdump())
    (pasta / ARQUIVO.name).write_text(
        ARQUIVO.read_text(encoding="utf-8") + "\nCREATE TABLE company (x TEXT);\n",
        encoding="utf-8",
    )
    with pytest.raises(ErroPersistencia, match=ARQUIVO.stem):
        sqlite_db.aplicar_migracoes(conexao, pasta)
    assert tuple(conexao.iterdump()) == antes


@pytest.mark.parametrize(
    ("trecho", "membros"),
    [
        (r"\btipo IN \(([^)]*)\)", set(TipoDeBloqueio)),
        (r"motivo IN \(([^)]*)\) -- bloqueio", set(MotivoDoBloqueio)),
        (r"presente = 1 AND motivo IN \(([^)]*)\)", set(ENTRADAS)),
        (r"presente = 0 AND motivo IN \(([^)]*)\)", set(SAIDAS)),
    ],
)
def test_issue_320_dominios_fechados_do_banco_sao_os_das_regras(trecho, membros):
    achado = re.search(trecho, ARQUIVO.read_text(encoding="utf-8"))
    assert achado is not None
    assert set(re.findall(r"[a-z_]+", achado[1])) == {m.value for m in membros}
    assert set(MotivoDoHistorico) == {*ENTRADAS, *SAIDAS}


# ------------------------------------------------------------------ SQL direto
@AMBOS
@pytest.mark.parametrize("tabela", TABELAS)
def test_issue_320_sql_direto_nao_altera_nem_apaga(cheio, tabela, pragmas):
    with sql_cru(cheio.pasta, pragmas=pragmas) as conexao:
        antes = _tudo(conexao)
        linha = antes[tabela][0]
        coluna = list(linha)[-1]
        for sql in (
            f"UPDATE {tabela} SET {coluna} = {coluna}",  # noqa: S608
            f"UPDATE OR REPLACE {tabela} SET {coluna} = {coluna}",  # noqa: S608
            f"DELETE FROM {tabela}",  # noqa: S608
        ):
            with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
                conexao.execute(sql)
        for verbo in ("INSERT OR REPLACE", "REPLACE", "INSERT", "INSERT OR IGNORE"):
            with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
                _inserir(conexao, tabela, linha, verbo)
        assert _tudo(conexao) == antes


@AMBOS
@pytest.mark.parametrize(
    ("tabela", "troca"),
    [
        ("list_membership", {"membership_id": "outro"}),
        ("list_membership_evento", {"sequencia": 3}),
        ("contact_block", {"bloqueio_id": "outro"}),
    ],
)
def test_issue_320_chave_repetida_ou_buraco_e_recusado(cheio, tabela, troca, pragmas):
    with sql_cru(cheio.pasta, pragmas=pragmas) as conexao:
        antes = _tudo(conexao)
        with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
            _inserir(conexao, tabela, antes[tabela][0] | troca, "INSERT OR REPLACE")
        assert _tudo(conexao) == antes


def test_issue_320_indice_parcial_sustenta_um_bloqueio_ativo(cheio):
    with sql_cru(cheio.pasta, pragmas=False) as conexao:
        (linha,) = _linhas(conexao, "contact_block")
        conexao.execute("DROP TRIGGER contact_block_novo")
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE") as recusa:
            _inserir(conexao, "contact_block", linha | {"bloqueio_id": "outro"})
        assert TELEFONE_GRAVADO not in str(recusa.value)


@AMBOS
@pytest.mark.parametrize(
    "troca",
    [
        "valor = '+551155550999', desfeito_em = :em, desfeito_por = 'x'",
        "criado_por = 'x', desfeito_em = :em, desfeito_por = 'x'",
        "desfeito_em = :em",
        "desfeito_por = 'x'",
    ],
)
def test_issue_320_desfazer_so_preenche_quem_e_quando(cheio, troca, pragmas):
    with sql_cru(cheio.pasta, pragmas=pragmas) as conexao:
        antes = _tudo(conexao)
        with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
            conexao.execute(f"UPDATE contact_block SET {troca}", {"em": AGORA})  # noqa: S608
        assert _tudo(conexao) == antes
        conexao.execute(
            "UPDATE contact_block SET desfeito_em = '2026-02-01T00:00:00+00:00', desfeito_por = 'x'"
        )
        for sql in (
            "UPDATE contact_block SET desfeito_em = NULL, desfeito_por = NULL",
            "UPDATE contact_block SET desfeito_por = 'y'",
        ):
            with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
                conexao.execute(sql)


@AMBOS
@pytest.mark.parametrize(
    ("tabela", "troca", "motivo"),
    [
        ("list_membership", {"alvo_id": alvo(2, WS_B).id}, "alvo_inexistente"),
        ("list_membership", {"alvo_tipo": "establishment"}, "alvo_inexistente"),
        ("list_membership", {"list_id": "outra"}, "referencia_inexistente"),
        ("list_membership", {"oferta_id": "outra"}, "referencia_inexistente"),
        (
            "list_membership_evento",
            {"membership_id": "outro", "sequencia": 1},
            "referencia_inexistente",
        ),
        ("delivery_history", {"alvo_id": alvo(2, WS_B).id}, "alvo_inexistente"),
        (
            "contact_block",
            {"tipo": "company", "valor": alvo(2, WS_B).id},
            "alvo_inexistente",
        ),
        ("contact_block", {"tipo": "establishment", "valor": "x"}, "alvo_inexistente"),
    ],
)
def test_issue_320_alvo_de_outro_workspace_e_recusado(
    cheio, tabela, troca, motivo, pragmas
):
    with sql_cru(cheio.pasta, pragmas=pragmas) as conexao:
        antes = _tudo(conexao)
        linha = dict(antes[tabela][0])
        if tabela == "list_membership":
            linha |= {"membership_id": "novo", "escopo": "outro"}
        if tabela == "contact_block":
            linha |= {"bloqueio_id": "novo"}
        with pytest.raises(sqlite3.IntegrityError, match=motivo):
            _inserir(conexao, tabela, linha | troca)
        assert _tudo(conexao) == antes


def test_issue_320_o_mesmo_alvo_no_proprio_workspace_e_aceito(cheio):
    with sql_cru(cheio.pasta, pragmas=False) as conexao:
        (linha,) = _linhas(conexao, "delivery_history")
        _inserir(conexao, "delivery_history", linha | {"alvo_id": alvo(2).id})


# ------------------------------------------------------------------ backup e restauração
def test_issue_320_backup_preserva_bloqueios_e_restaurar_avisa(cheio, tmp_path, capsys):
    saida = tmp_path / "saida"
    cheio.arm.fechar()
    copias = tmp_path / "copias"
    copias.mkdir()
    assert cli.main(["backup", str(saida), str(copias)]) == 0
    (arquivo,) = copias.iterdir()
    assert "bloqueios" not in capsys.readouterr().err
    destino = tmp_path / "restaurado"
    assert cli.main(["restaurar", str(arquivo), str(destino)]) == 0
    aviso = capsys.readouterr().err
    assert "bloqueios" in aviso and "refeitos" in aviso
    assert TELEFONE_GRAVADO not in aviso
    with sql_cru(destino / "banco", pragmas=True) as conexao:
        assert [x["valor"] for x in _linhas(conexao, "contact_block")] == [
            TELEFONE_GRAVADO
        ]


def test_issue_320_restauracao_recusada_nao_avisa(tmp_path, capsys):
    ruim = tmp_path / "ruim.tar.gz"
    ruim.write_bytes(b"nada")
    assert cli.main(["restaurar", str(ruim), str(tmp_path / "destino")]) == 1
    assert "refeitos" not in capsys.readouterr().err


def test_issue_320_lista_e_de_uma_oferta(cheio):
    with sql_cru(cheio.pasta, pragmas=True) as conexao:
        lista = next(x for x in _linhas(conexao, "lead_list") if x["list_id"] == LISTA)
        assert lista["oferta_id"] == OFERTA
