"""Migração 0022 (#584): Fit de 0 a 10, limiar de 1 a 10 e o resultado por critério.

O banco nasce na 0021 com linhas sintéticas (`linhas_por_migracao.py`) e só depois recebe a 0022.
"""

import os
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from linhas_por_migracao import (
    EM,
    PASTA_REAL,
    WS,
    conferir_integridade,
    crescer,
    fotografia,
    gravar,
    migracoes_ate,
)

from raio_x.db import sqlite
from raio_x.db.sqlite import ARQUIVO_TRANSACIONAL, ArmazenamentoSqlite
from raio_x.erros import ErroPersistencia

ATE_0021 = "0021_icp_historico"
NOVA = "0022_escala_e_criterios_do_fit"
TROCAS = {
    "oportunidade_fit": (
        "nota IN (1, 3, 7, 10)",
        "nota IN (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10)",
    ),
    "qualification_policy": (
        "limiar_de_fit IN (1, 3, 7, 10)",
        "limiar_de_fit IN (1, 2, 3, 4, 5, 6, 7, 8, 9, 10)",
    ),
}
NOVOS = {
    ("table", "oportunidade_fit_criterio"),
    ("trigger", "oportunidade_fit_criterio_so_na_abertura"),
    ("trigger", "oportunidade_fit_criterio_imutavel_update"),
    ("trigger", "oportunidade_fit_criterio_imutavel_delete"),
}


@contextmanager
def _conexao(arquivo: Path, **opcoes) -> Iterator[sqlite3.Connection]:
    conexao = sqlite3.connect(arquivo, isolation_level=None, **opcoes)
    try:
        yield conexao
    finally:
        conexao.close()


@pytest.fixture
def na_0021(tmp_path, monkeypatch) -> Path:
    """A pasta de um banco que cresceu até a 0021, com uma linha em cada tabela dela."""
    pasta = tmp_path / "dados"
    crescer(monkeypatch, pasta, tmp_path / "codigo", transacional=ATE_0021)
    return pasta


def _migracoes(destino: Path) -> Path:
    """Cópia das migrações transacionais até a 0022, que o teste pode editar."""
    return migracoes_ate(destino, transacional=NOVA) / "transacional"


def _atualizar(monkeypatch, pasta: Path, onde: Path) -> None:
    """Abre o banco como o Sift que tem as migrações até a 0022."""
    with monkeypatch.context() as codigo:
        migracoes = migracoes_ate(onde, transacional=NOVA)
        codigo.setattr(sqlite, "PASTA_MIGRACOES", migracoes)
        with ArmazenamentoSqlite.abrir(pasta):
            pass


def _esquema(arquivo: Path) -> dict[tuple[str, str], str]:
    """Os objetos do esquema pelo nome, sem os internos do SQLite."""
    with _conexao(arquivo) as conexao:
        return {
            (tipo, nome): sql
            for tipo, nome, sql in conexao.execute(
                "SELECT type, name, sql FROM sqlite_master"
                " WHERE name NOT LIKE 'sqlite\\_%' ESCAPE '\\'"
            )
        }


def _desfeito(conexao: sqlite3.Connection, linhas) -> None:
    """Grava as linhas sintéticas e desfaz; a recusa do banco sobe."""
    conexao.execute("BEGIN IMMEDIATE")
    try:
        gravar(conexao, linhas)
    finally:
        conexao.execute("ROLLBACK")


def _analise(oportunidade_id: str = "opo-9") -> list:
    """Uma análise aberta (sem vigência), com Fit pontuado e a evidência `cev-1`."""
    chave = {"oportunidade_id": oportunidade_id}
    return [
        (
            "oportunidade",
            {
                **chave,
                "alvo_tipo": "company",
                "alvo_id": "emp-1",
                "oferta_id": "of-1",
                "oferta_sha256": "a" * 64,
                "chave_de_entrada": "b" * 64,
                "chave_da_ia": "sem_ia",
                "versao_regras": "1",
                "estado": "fundamentada",
                "motivos": '["completa"]',
                "criada_em": EM,
                "conteudo_sha256": "c" * 64,
            },
        ),
        (
            "oportunidade_fit",
            {
                **chave,
                "estado": "pontuado",
                "nota": 10,
                "chave_do_fit": "d" * 64,
                "codigo": "calculado",
            },
        ),
        ("oportunidade_fit_evidencia", {**chave, "evidence_id": "cev-1"}),
    ]


def _com_nota(conexao: sqlite3.Connection, nota) -> None:
    linhas = _analise()
    linhas[1][1]["nota"] = nota
    _desfeito(conexao, linhas)


def _com_limiar(conexao: sqlite3.Connection, limiar) -> None:
    politica = {"policy_id": "politica-9", "versao": 1, "limiar_de_fit": limiar}
    _desfeito(conexao, [("qualification_policy", {**politica, "criado_em": EM})])


def _recusa(gravacao, conexao: sqlite3.Connection, valor) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
        gravacao(conexao, valor)


def _ficou_na_0021(conexao: sqlite3.Connection, arquivo: Path, antes) -> None:
    """Nada mudou no arquivo nem no esquema que esta conexão tem na memória."""
    assert not conexao.in_transaction
    assert conexao.execute("PRAGMA writable_schema").fetchone() == (0,)
    _recusa(_com_nota, conexao, 5)
    _recusa(_com_limiar, conexao, 5)
    assert fotografia(arquivo) == antes


def test_issue_584_banco_cheio_na_0021_chega_a_0022_com_as_mesmas_linhas(
    na_0021, tmp_path, monkeypatch
):
    arquivo = na_0021 / ARQUIVO_TRANSACIONAL
    linhas, esquema = fotografia(arquivo), _esquema(arquivo)
    _atualizar(monkeypatch, na_0021, tmp_path / "novo")
    depois, esquema_depois = fotografia(arquivo), _esquema(arquivo)
    conferir_integridade(arquivo)
    for foto in (linhas, depois):
        del foto["(esquema)"]
    assert len(depois.pop("schema_migracao")) == len(linhas.pop("schema_migracao")) + 1
    assert depois.pop("oportunidade_fit_criterio") == []
    assert depois == linhas
    assert all(linhas[t] for t in ("oportunidade_fit", "qualification_policy"))
    for tabela, (antigo, novo) in TROCAS.items():
        assert esquema["table", tabela].count(antigo) == 1
        esquema["table", tabela] = esquema["table", tabela].replace(antigo, novo)
    assert set(esquema_depois) - set(esquema) == NOVOS
    assert {chave: esquema_depois[chave] for chave in esquema} == esquema
    with _conexao(arquivo) as conexao:
        assert conexao.execute(
            "SELECT limiar_de_fit FROM qualification_policy"
        ).fetchall() == [(7,)]


def test_issue_584_conexao_aberta_antes_passa_a_aceitar_a_escala_nova(
    na_0021, tmp_path, monkeypatch
):
    antiga = sqlite.abrir_conexao(na_0021 / ARQUIVO_TRANSACIONAL, 5000)
    try:
        # Também carrega o esquema antigo nesta conexão, antes de a outra migrar.
        _recusa(_com_nota, antiga, 5)
        _recusa(_com_limiar, antiga, 5)
        _atualizar(monkeypatch, na_0021, tmp_path / "novo")
        for nota in (0, 2, 5, 10):
            _com_nota(antiga, nota)
        for limiar in (1, 2, 5, 10):
            _com_limiar(antiga, limiar)
        for nota in (11, -1, 7.5):
            _recusa(_com_nota, antiga, nota)
        for limiar in (0, 11, 7.5):
            _recusa(_com_limiar, antiga, limiar)
    finally:
        antiga.close()


@pytest.mark.parametrize("defensivo", [True, False], ids=["ligado", "desligado"])
def test_issue_584_modo_defensivo_volta_ao_valor_anterior(na_0021, tmp_path, defensivo):
    arquivo = na_0021 / ARQUIVO_TRANSACIONAL
    conexao = sqlite.abrir_conexao(arquivo, 5000)
    try:
        conexao.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, defensivo)
        assert sqlite.aplicar_migracoes(conexao, _migracoes(tmp_path / "m")) == [NOVA]
        assert conexao.getconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE) is defensivo
        assert conexao.execute("PRAGMA writable_schema").fetchone() == (0,)
        _com_nota(conexao, 5)
        _recusa(_com_nota, conexao, 11)
    finally:
        conexao.close()
    conferir_integridade(arquivo)


class _DefensivoPreso(sqlite3.Connection):
    """Um SQLite que não deixa desligar o modo defensivo."""

    def setconfig(self, opcao, ligado=True):
        preso = opcao == sqlite3.SQLITE_DBCONFIG_DEFENSIVE
        super().setconfig(opcao, preso or ligado)


def test_issue_584_modo_defensivo_que_nao_desliga_recusa_a_migracao_inteira(
    na_0021, tmp_path
):
    arquivo = na_0021 / ARQUIVO_TRANSACIONAL
    antes = fotografia(arquivo)
    pasta = _migracoes(tmp_path / "m")
    with _conexao(arquivo, factory=_DefensivoPreso) as conexao:
        conexao.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
        with pytest.raises(ErroPersistencia, match="modo defensivo.*Nada foi"):
            sqlite.aplicar_migracoes(conexao, pasta)
        _ficou_na_0021(conexao, arquivo, antes)


# Onde a falha entra no arquivo da 0022: antes do trecho, ou no fim.
PONTOS = {
    "catalogo-aberto": "PRAGMA writable_schema = RESET;",
    "depois-da-troca": "CREATE TABLE oportunidade_fit_criterio",
    "no-fim": None,
}


@pytest.mark.parametrize("ponto", PONTOS.values(), ids=PONTOS.keys())
def test_issue_584_falha_no_meio_deixa_o_banco_na_0021(na_0021, tmp_path, ponto):
    arquivo = na_0021 / ARQUIVO_TRANSACIONAL
    antes = fotografia(arquivo)
    quebrada = _migracoes(tmp_path / "quebrada")
    migracao = quebrada / f"{NOVA}.sql"
    sql = migracao.read_text(encoding="utf-8")
    falha = "SELECT * FROM tabela_que_nao_existe;\n"
    if ponto is None:
        sql = f"{sql}\n{falha}"
    else:
        assert sql.count(ponto) == 1
        sql = sql.replace(ponto, falha + ponto)
    migracao.write_text(sql, encoding="utf-8")
    conexao = sqlite.abrir_conexao(arquivo, 5000)
    try:
        conexao.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
        with pytest.raises(ErroPersistencia, match=NOVA):
            sqlite.aplicar_migracoes(conexao, quebrada)
        assert conexao.getconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE) is True
        _ficou_na_0021(conexao, arquivo, antes)
        assert sqlite.aplicar_migracoes(conexao, _migracoes(tmp_path / "ok")) == [NOVA]
        _com_nota(conexao, 5)
    finally:
        conexao.close()


class _Interrompe(sqlite3.Connection):
    """Ctrl+C depois da troca do catálogo, antes da tabela nova."""

    def execute(self, sql, *parametros):
        if "CREATE TABLE oportunidade_fit_criterio" in sql:
            raise KeyboardInterrupt
        return super().execute(sql, *parametros)


def test_issue_584_interrupcao_no_meio_desfaz_e_rele_o_esquema(na_0021, tmp_path):
    arquivo = na_0021 / ARQUIVO_TRANSACIONAL
    antes = fotografia(arquivo)
    pasta = _migracoes(tmp_path / "m")
    with _conexao(arquivo, factory=_Interrompe) as conexao:
        conexao.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
        with pytest.raises(KeyboardInterrupt):
            sqlite.aplicar_migracoes(conexao, pasta)
        assert conexao.getconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE) is True
        _ficou_na_0021(conexao, arquivo, antes)


_MORRE_NO_MEIO = """
import os, sqlite3, sys
from pathlib import Path
from raio_x.db import sqlite

class Morre(sqlite3.Connection):
    def execute(self, sql, *parametros):
        if "CREATE TABLE oportunidade_fit_criterio" in sql:
            os._exit(9)
        return super().execute(sql, *parametros)

conexao = sqlite3.connect(sys.argv[1], isolation_level=None, factory=Morre)
sqlite.aplicar_migracoes(conexao, Path(sys.argv[2]))
"""


def test_issue_584_queda_do_processo_no_meio_deixa_o_banco_na_0021(na_0021, tmp_path):
    arquivo = na_0021 / ARQUIVO_TRANSACIONAL
    antes = fotografia(arquivo)
    pasta = _migracoes(tmp_path / "m")
    processo = subprocess.run(  # noqa: S603 — este Python e um código fixo deste teste.
        [sys.executable, "-c", _MORRE_NO_MEIO, str(arquivo), str(pasta)],
        env={**os.environ, "PYTHONPATH": str(Path(sqlite.__file__).parents[2])},
        check=False,
        timeout=120,
    )
    assert processo.returncode == 9
    with _conexao(arquivo) as conexao:
        _ficou_na_0021(conexao, arquivo, antes)
        assert sqlite.aplicar_migracoes(conexao, pasta) == [NOVA]
        _com_nota(conexao, 5)
    conferir_integridade(arquivo)


# Uma edição numa migração antiga que faz o texto do CHECK aparecer zero ou duas vezes.
EDICOES = {
    "fit-sem-o-texto": ("0012_oportunidades", "oportunidade_fit", "(1,3,7,10)"),
    "limiar-sem-o-texto": ("0013_qualificacao", "qualification_policy", "(1,3,7,10)"),
    "fit-duas-vezes": (
        "0012_oportunidades",
        "oportunidade_fit",
        "(1, 3, 7, 10) /* nota IN (1, 3, 7, 10) */",
    ),
    "limiar-duas-vezes": (
        "0013_qualificacao",
        "qualification_policy",
        "(1, 3, 7, 10) /* limiar_de_fit IN (1, 3, 7, 10) */",
    ),
}


@pytest.mark.parametrize(
    ("versao", "tabela", "lista"), EDICOES.values(), ids=EDICOES.keys()
)
def test_issue_584_texto_antigo_fora_de_uma_vez_nao_muda_nada(
    tmp_path, versao, tabela, lista
):
    antigo = TROCAS[tabela][0]
    pasta = migracoes_ate(tmp_path / "editadas", transacional=ATE_0021) / "transacional"
    editada = pasta / f"{versao}.sql"
    sql = editada.read_text(encoding="utf-8")
    assert sql.count(antigo) == 1
    sql = sql.replace(antigo, antigo.replace("(1, 3, 7, 10)", lista))
    editada.write_text(sql, encoding="utf-8")
    arquivo = tmp_path / "banco.db"
    with _conexao(arquivo) as conexao:
        sqlite.aplicar_migracoes(conexao, pasta)
        antes = fotografia(arquivo)
        shutil.copy(PASTA_REAL / "transacional" / f"{NOVA}.sql", pasta)
        with pytest.raises(ErroPersistencia, match=NOVA):
            sqlite.aplicar_migracoes(conexao, pasta)
    assert fotografia(arquivo) == antes


@pytest.fixture
def na_0022(tmp_path, monkeypatch) -> Iterator[sqlite3.Connection]:
    """O banco cheio já na 0022, com uma análise aberta (`opo-9`) para tentar linhas."""
    pasta = tmp_path / "dados"
    crescer(monkeypatch, pasta, tmp_path / "codigo", transacional=NOVA)
    with _conexao(pasta / ARQUIVO_TRANSACIONAL) as conexao:
        conexao.execute("PRAGMA foreign_keys = ON")
        conexao.execute("PRAGMA recursive_triggers = ON")
        gravar(conexao, _analise())
        yield conexao


def _criterio(**campos) -> list:
    linha = {
        "oportunidade_id": "opo-9",
        "posicao": 1,
        "criterio": "Critério sintético.",
        "situacao": "atende",
        "evidence_id": "cev-1",
    }
    return [("oportunidade_fit_criterio", linha | campos)]


INSERCOES = {
    "posicao-0": ({"posicao": 0}, "CHECK"),
    "posicao-11": ({"posicao": 11}, "CHECK"),
    "criterio-vazio": ({"criterio": ""}, "CHECK"),
    "criterio-binario": ({"criterio": b"binario"}, "CHECK"),
    "criterio-longo": ({"criterio": "x" * 2001}, "CHECK"),
    "situacao-outra": ({"situacao": "talvez"}, "CHECK"),
    "atende-sem-evidencia": ({"evidence_id": None}, "CHECK"),
    "nao-atende-sem-evidencia": (
        {"situacao": "nao_atende", "evidence_id": None},
        "CHECK",
    ),
    "sem-informacao-com-evidencia": ({"situacao": "sem_informacao"}, "CHECK"),
    "evidencia-fora-do-fit": ({"evidence_id": "cev-2"}, "referencia_inexistente"),
    "sem-fit": ({"oportunidade_id": "opo-nao-existe"}, "referencia_inexistente"),
    "analise-fechada": ({"oportunidade_id": "opo-2"}, "registro_imutavel"),
}


@pytest.mark.parametrize(("campos", "recusa"), INSERCOES.values(), ids=INSERCOES.keys())
def test_issue_584_o_banco_recusa_linha_de_criterio_invalida(na_0022, campos, recusa):
    _desfeito(na_0022, _criterio())  # a linha certa entra
    with pytest.raises(sqlite3.IntegrityError, match=recusa):
        _desfeito(na_0022, _criterio(**campos))


@pytest.mark.parametrize(
    "campos",
    [{"evidence_id": "cev-2"}, {"oportunidade_id": "opo-nao-existe"}],
    ids=["evidencia-fora-do-fit", "sem-fit"],
)
def test_issue_584_sem_foreign_keys_o_gatilho_recusa_a_referencia(na_0022, campos):
    na_0022.execute("PRAGMA foreign_keys = OFF")  # como numa conexão externa
    with pytest.raises(sqlite3.IntegrityError, match="referencia_inexistente"):
        _desfeito(na_0022, _criterio(**campos))


_MARCADO = "criterio = 'Tem [contato apagado]'"
MUDANCAS = {
    "texto-sem-marcador": "criterio = 'Outro.'",
    "nulo": "criterio = NULL",
    "numero": "criterio = 1",
    "blob": "criterio = x'00'",
    "blob-com-marcador": "criterio = CAST('[contato apagado]' AS BLOB)",
    "posicao": f"{_MARCADO}, posicao = 9",
    "situacao": f"{_MARCADO}, situacao = 'nao_atende'",
    "evidencia": f"{_MARCADO}, evidence_id = 'cev-2'",
    "evidencia-nula": f"{_MARCADO}, evidence_id = NULL",
    "analise": f"{_MARCADO}, oportunidade_id = 'opo-9'",
    "workspace": f"{_MARCADO}, workspace_id = 'ws-outro'",
}


def _mudar(conexao: sqlite3.Connection, mudanca: str, *, excluindo: bool) -> None:
    """Muda a primeira linha de critério de `opo-2`, com ou sem exclusão de contato aberta."""
    conexao.execute("PRAGMA foreign_keys = OFF")  # aqui se testa o gatilho
    conexao.execute("BEGIN IMMEDIATE")
    try:
        if excluindo:
            exclusao = {"exclusao_id": "excl-9", "alvo_tipo": "company"}
            exclusao |= {"alvo_id": "emp-1", "autor": "pessoa", "criada_em": EM}
            gravar(conexao, [("exclusao_de_contato", exclusao)])
        feito = conexao.execute(
            f"UPDATE oportunidade_fit_criterio SET {mudanca}"  # noqa: S608 — texto deste arquivo.
            " WHERE workspace_id = ? AND oportunidade_id = 'opo-2' AND posicao = 1",
            (WS,),
        )
        assert feito.rowcount == 1
    finally:
        conexao.execute("ROLLBACK")


def test_issue_584_exclusao_de_contato_pode_marcar_o_criterio(na_0022):
    _mudar(na_0022, _MARCADO, excluindo=True)
    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        _mudar(na_0022, _MARCADO, excluindo=False)


@pytest.mark.parametrize("mudanca", MUDANCAS.values(), ids=MUDANCAS.keys())
def test_issue_584_exclusao_aberta_nao_deixa_mudar_outra_coisa(na_0022, mudanca):
    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        _mudar(na_0022, mudanca, excluindo=True)


def test_issue_584_criterio_gravado_nao_se_apaga(na_0022):
    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        na_0022.execute("DELETE FROM oportunidade_fit_criterio")
