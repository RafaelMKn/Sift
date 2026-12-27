"""Chave da marca de contato (#327, migração 0017). Todos os dados são inventados."""

import sqlite3
import subprocess
import sys
import time

import pytest

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.empresas import Alvo

WS = "ws-327"
ALVO = Alvo("establishment", "unidade-327")

_FILHO = """
import sys, time
from pathlib import Path
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.empresas import Alvo

arm = ArmazenamentoSqlite.abrir(Path(sys.argv[1]))
Path(sys.argv[2]).touch()
while not Path(sys.argv[3]).exists():
    time.sleep(0.01)
chave = arm.chaves_de_marca.obter_ou_criar("ws-327", "establishment", "unidade-327")
print(chave.hex())
arm.fechar()
"""


@pytest.fixture
def arm(tmp_path):
    aberto = ArmazenamentoSqlite.abrir(tmp_path / "d")
    yield aberto
    aberto.fechar()


def test_a_chave_tem_32_bytes_e_se_repete_para_o_mesmo_alvo(arm):
    assert arm.chaves_de_marca.obter(WS, ALVO.tipo, ALVO.id) is None
    chave = arm.chaves_de_marca.obter_ou_criar(WS, ALVO.tipo, ALVO.id)
    assert len(chave) == 32
    assert arm.chaves_de_marca.obter_ou_criar(WS, ALVO.tipo, ALVO.id) == chave
    assert arm.chaves_de_marca.obter(WS, ALVO.tipo, ALVO.id) == chave


@pytest.mark.parametrize(
    ("ws", "alvo"),
    [
        ("outro", ALVO),
        (WS, Alvo("establishment", "outra")),
        (WS, Alvo("company", ALVO.id)),
    ],
    ids=["workspace", "alvo", "tipo"],
)
def test_cada_workspace_e_alvo_tem_a_sua_chave(arm, ws, alvo):
    chave = arm.chaves_de_marca.obter_ou_criar(WS, ALVO.tipo, ALVO.id)
    assert arm.chaves_de_marca.obter_ou_criar(ws, alvo.tipo, alvo.id) != chave


def test_apagar_descarta_a_chave_e_a_proxima_e_nova(arm):
    chave = arm.chaves_de_marca.obter_ou_criar(WS, ALVO.tipo, ALVO.id)
    arm.chaves_de_marca.apagar(WS, ALVO.tipo, ALVO.id)
    assert arm.chaves_de_marca.obter(WS, ALVO.tipo, ALVO.id) is None
    assert arm.chaves_de_marca.obter_ou_criar(WS, ALVO.tipo, ALVO.id) != chave


@pytest.mark.parametrize(
    "comando",
    [
        "UPDATE chave_de_marca SET chave = zeroblob(32)",
        "INSERT OR REPLACE INTO chave_de_marca "
        "VALUES ('ws-327', 'establishment', 'unidade-327', zeroblob(32))",
    ],
    ids=["update", "replace"],
)
def test_a_chave_gravada_nao_muda_por_sql_direto(arm, comando):
    chave = arm.chaves_de_marca.obter_ou_criar(WS, ALVO.tipo, ALVO.id)
    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        arm.tx.execute(comando)
    assert arm.chaves_de_marca.obter(WS, ALVO.tipo, ALVO.id) == chave


@pytest.mark.parametrize("valor", [b"k" * 31, b"k" * 33, "k" * 32])
def test_o_banco_so_aceita_chave_de_32_bytes(arm, valor):
    with pytest.raises(sqlite3.IntegrityError):
        arm.tx.execute(
            "INSERT INTO chave_de_marca VALUES (?, 'company', 'c', ?)", (WS, valor)
        )


def test_dois_processos_simultaneos_criam_uma_so_chave(tmp_path):
    ArmazenamentoSqlite.abrir(tmp_path / "d").fechar()
    largada = tmp_path / "largada"
    prontos = [tmp_path / f"pronto-{n}" for n in range(2)]
    filhos = [
        subprocess.Popen(  # noqa: S603 — interpretador do próprio teste, sem shell.
            [sys.executable, "-c", _FILHO, str(tmp_path / "d"), str(p), str(largada)],
            stdout=subprocess.PIPE,
            text=True,
        )
        for p in prontos
    ]
    try:
        for _ in range(3000):
            if all(p.exists() for p in prontos):
                break
            assert all(f.poll() is None for f in filhos)
            time.sleep(0.01)
        largada.touch()
        saidas = [f.communicate(timeout=60)[0].strip() for f in filhos]
    finally:
        for f in filhos:
            f.kill()
    assert [f.returncode for f in filhos] == [0, 0]
    assert len(saidas[0]) == 64 and saidas[0] == saidas[1]
