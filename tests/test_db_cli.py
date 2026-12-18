"""`raio-x db migrar | seed | importar` contra um Postgres real (DATABASE_URL)."""

import pytest

pytest.importorskip("psycopg", reason="instale o extra [db]")

from raio_x import cli
from raio_x.pipeline import verificar_pasta
from test_pipeline import VerificadorFalso, coletar_um

pytestmark = [pytest.mark.db, pytest.mark.integracao]


def test_db_migrar_seed_e_importar_de_ponta_a_ponta(
    conn, db_url, monkeypatch, tmp_path
):
    monkeypatch.setenv("DATABASE_URL", db_url)
    saida = coletar_um(tmp_path, id_=7)
    verificar_pasta(saida, VerificadorFalso())

    assert cli.main(["db", "migrar"]) == 0
    assert cli.main(["db", "seed"]) == 0
    assert cli.main(["db", "seed"]) == 0
    assert cli.main(["db", "importar", str(saida)]) == 0

    assert conn.execute("SELECT count(*) FROM produto").fetchone()[0] == 4
    assert conn.execute("SELECT nome FROM produto ORDER BY nome").fetchall() == [
        ("Agentes de IA sob medida",),
        ("Automação de processos (n8n)",),
        ("Integrações CRM/ERP",),
        ("Produção de vídeo em motion",),
    ]
    assert conn.execute("SELECT count(*) FROM revisor").fetchone()[0] == 2
    # o id 7 da lista de exemplo recebe a execução importada, sem criar entrada nova
    assert conn.execute("SELECT count(*) FROM entrada").fetchone()[0] == 10
    assert conn.execute(
        "SELECT execucao_vigente_id IS NOT NULL FROM entrada WHERE id_origem = '7'"
    ).fetchone()[0]


def test_db_sem_database_url_falha_com_mensagem(monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: None)
    assert cli.main(["db", "migrar"]) == 2
    assert "DATABASE_URL" in capsys.readouterr().err
