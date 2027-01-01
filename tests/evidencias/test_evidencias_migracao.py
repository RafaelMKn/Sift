"""Migração 0007 (#217): aplica sobre um banco com a 0001 a 0006, só acrescenta e reaplica sem erro.

Só dados sintéticos: ids e domínios reservados (RFC 2606).
"""

import re
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from gatilhos_da_0020 import sem_os_trocados

from raio_x.db import migracoes
from raio_x.db import sqlite as banco
from raio_x.db.sqlite import ArmazenamentoSqlite

PASTA = Path(banco.__file__).parent / "migrations" / "sqlite" / "transacional"
ARQUIVO = PASTA / "0007_evidencias.sql"
# As seis primeiras já foram aplicadas em bancos de quem migrou: seus bytes não mudam.
CHECKSUMS = {
    "0001_fundacao": "f6dcf73bae6fdc08bc6d16660ac62a4bf4fb9c7f463928f21715fd4f647a7c10",
    "0002_migracao_beta": "a2471bbd42f3353554a45bef30a8c714a4ab32844877b48e2f16abaffb6be088",
    "0003_execucao_duravel": "c03983354519fbfb884958b4afb0370d580959a68364617d115ae1c7cfd1db90",
    "0004_prospecting_run": "e534c9c7af374e00b5702e7e8e66778fb8dcb39f5712be56b9ab772c16ffd9a4",
    "0005_grafo_de_pistas": "5276b25958bf75f0643a3dafa19d30b0719b1c2318570a720a74edfb44be7c8c",
    "0006_lotes": "ffed47a7ed7d05f43071b07028bcbae365c869ebc96f3de83bcf97bb590671d9",
}
TABELAS_NOVAS = {"claim", "claim_evidence", "claim_evidence_ref", "claim_revision"}
AGORA = "2026-01-15T12:00:00+00:00"
SHA = "c" * 64
TABELAS_ANTIGAS = (
    "resource_identity",
    "source_occurrence",
    "snapshot",
    "field_observation",
    "evidence",
)


def _banco_ate_0006(tmp_path: Path) -> Path:
    """Diretório de dados cujo banco só tem a 0001 a 0006, com um Snapshot, uma observação e a `evidence` da 0002."""
    pasta = tmp_path / "so-ate-0006"
    pasta.mkdir()
    for nome in CHECKSUMS:
        (pasta / f"{nome}.sql").write_text(
            (PASTA / f"{nome}.sql").read_text(encoding="utf-8"), encoding="utf-8"
        )
    dados = tmp_path / "dados"
    dados.mkdir()
    c = sqlite3.connect(dados / "sift.sqlite3", isolation_level=None)
    c.execute("PRAGMA foreign_keys = ON")
    banco.aplicar_migracoes(c, pasta)
    for ws in ("ws-a", "ws-b"):
        c.execute(
            "INSERT INTO resource_identity VALUES (?, 'dominio', 'example.com', ?)",
            (ws, AGORA),
        )
        c.execute(
            "INSERT INTO source_occurrence VALUES (?, 'oc-1', 'dominio', 'example.com',"
            " 'site', 'https://www.example.com/', 'exec-1', 'politica-livre', ?)",
            (ws, AGORA),
        )
        c.execute(
            "INSERT INTO snapshot VALUES (?, 'snap-1', 'oc-1', ?, 10, ?, ?)",
            (ws, SHA, AGORA, AGORA),
        )
        c.execute(
            "INSERT INTO field_observation VALUES (?, 'obs-1', 'snap-1', 'oc-1', 'dominio',"
            " 'example.com', NULL, NULL, 'telefone', '(11) 5555-0101', 'politica-livre', '1', ?, ?)",
            (ws, AGORA, AGORA),
        )
        c.execute(
            "INSERT INTO evidence VALUES (?, 'ev-legado', 'snap-1', 'Telefone: (11) 5555-0101',"
            " 'observado', 'https://www.example.com/', ?, ?)",
            (ws, AGORA, AGORA),
        )
    c.close()
    return dados


def _fotografia(conexao: sqlite3.Connection) -> dict[str, list[tuple[object, ...]]]:
    return {
        t: conexao.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall()  # noqa: S608 — nomes fixos.
        for t in TABELAS_ANTIGAS
    }


def _objetos(conexao: sqlite3.Connection) -> dict[tuple[str, str], str | None]:
    return {
        (tipo, nome): sql
        for tipo, nome, sql in conexao.execute(
            "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
        )
    }


def test_a_0007_nao_toca_a_0001_a_0006():
    for nome, checksum in CHECKSUMS.items():
        assert migracoes.checksum(PASTA / f"{nome}.sql") == checksum
    assert "0007_evidencias.sql" in {p.name for p in PASTA.glob("*.sql")}


def test_a_0007_so_tem_comandos_de_criacao_e_nenhum_que_mude_o_que_existe():
    texto = "\n".join(
        linha.split("--", 1)[0]
        for linha in ARQUIVO.read_text(encoding="utf-8").splitlines()
    )
    assert not re.search(
        r"^\s*(DROP|ALTER|INSERT|UPDATE|DELETE|REPLACE|PRAGMA)\b",
        texto,
        re.IGNORECASE | re.MULTILINE,
    )
    comandos: list[str] = []
    atual = ""
    for linha in texto.splitlines():
        atual += linha + "\n"
        if sqlite3.complete_statement(atual):
            comandos.append(atual.strip())
            atual = ""
    assert not atual.strip()
    assert len(comandos) > 10
    assert all(re.match(r"CREATE\s+(TABLE|INDEX|TRIGGER)\b", c) for c in comandos)
    # Nenhum índice, gatilho ou tabela nova é criado sobre uma tabela antiga.
    for c in comandos:
        if re.match(r"CREATE\s+(INDEX|TRIGGER)\b", c):
            assert re.search(r"\bON\s+(claim\w*)\b", c, re.IGNORECASE), c.split("\n")[0]


def test_a_0007_aplica_sobre_a_0006_sem_alterar_nenhum_objeto_nem_dado_existente(
    tmp_path,
    monkeypatch,
):
    dados = _banco_ate_0006(tmp_path)
    previo = sqlite3.connect(dados / "sift.sqlite3")
    antes = _fotografia(previo)
    objetos_antes = _objetos(previo)
    previo.close()
    assert len(antes["snapshot"]) == 2 and len(antes["evidence"]) == 2

    somente_ate_0007 = tmp_path / "so-ate-0006"
    (somente_ate_0007 / ARQUIVO.name).write_bytes(ARQUIVO.read_bytes())
    migracoes_sqlite = tmp_path / "sqlite"
    migracoes_sqlite.mkdir()
    somente_ate_0007.rename(migracoes_sqlite / "transacional")
    (migracoes_sqlite / "snapshots").symlink_to(
        PASTA.parent / "snapshots", target_is_directory=True
    )
    monkeypatch.setattr(banco, "PASTA_MIGRACOES", migracoes_sqlite)

    arm = ArmazenamentoSqlite.abrir(dados)
    try:
        tx = arm.tx
        versoes = [
            r[0] for r in tx.execute("SELECT versao FROM schema_migracao ORDER BY 1")
        ]
        assert versoes == [*CHECKSUMS, "0007_evidencias"]
        assert _fotografia(tx) == antes
        objetos_depois = _objetos(tx)
        # Todo objeto que já existia continua idêntico, byte a byte; só há objetos novos.
        assert all(objetos_depois[chave] == sql for chave, sql in objetos_antes.items())
        novos = {chave for chave in objetos_depois if chave not in objetos_antes}
        assert {n for t, n in novos if t == "table"} == TABELAS_NOVAS
        assert {t for t, _ in novos} == {"table", "index", "trigger"}
        for tabela in TABELAS_NOVAS:
            assert tx.execute(f"SELECT count(*) FROM {tabela}").fetchone()[0] == 0  # noqa: S608
        assert tx.execute("PRAGMA foreign_key_check").fetchall() == []
        assert tx.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        # A Evidence do contrato nasce ao lado da `evidence` da migração do Beta, que segue como estava.
        arm.evidencias.inserir_evidencia(
            "ws-a",
            "ev-1",
            {
                "snapshot_id": "snap-1",
                "observation_id": "obs-1",
                "url_origem": "https://www.example.com/",
                "coletada_em": AGORA,
                "tipo": "observado",
                "trecho": "Telefone: (11) 5555-0101",
                "trecho_sha256": SHA,
                "restrita": False,
            },
            AGORA,
        )
        assert _fotografia(tx) == antes
    finally:
        arm.fechar()
    # Abrir de novo não reaplica nem muda o checksum registrado.
    de_novo = ArmazenamentoSqlite.abrir(dados)
    try:
        assert (
            de_novo.tx.execute("SELECT count(*) FROM schema_migracao").fetchone()[0]
            == 7
        )
        assert de_novo.tx.execute(
            "SELECT checksum FROM schema_migracao WHERE versao = '0007_evidencias'"
        ).fetchone()[0] == migracoes.checksum(ARQUIVO)
        assert de_novo.evidencias.obter_evidencia("ws-a", "ev-1") is not None
    finally:
        de_novo.fechar()


def test_aplicar_de_novo_a_mesma_pasta_nao_aplica_nada(tmp_path):
    arm = ArmazenamentoSqlite.abrir(tmp_path / "d")
    try:
        assert banco.aplicar_migracoes(arm.tx, PASTA) == []
    finally:
        arm.fechar()


def test_uma_0007_editada_depois_de_aplicada_aborta(tmp_path):
    arm = ArmazenamentoSqlite.abrir(tmp_path / "d")
    adulterada = tmp_path / "adulterada"
    adulterada.mkdir()
    for p in PASTA.glob("*.sql"):
        texto = p.read_text(encoding="utf-8")
        if p.name == ARQUIVO.name:
            texto += "\n-- editada\n"
        (adulterada / p.name).write_text(texto, encoding="utf-8")
    try:
        with pytest.raises(banco.MigracaoDivergente, match="0007_evidencias"):
            banco.aplicar_migracoes(arm.tx, adulterada)
    finally:
        arm.fechar()


def test_uma_0007_que_falha_e_desfeita_e_nao_e_registrada(tmp_path):
    dados = _banco_ate_0006(tmp_path)
    ruim = tmp_path / "ruim"
    ruim.mkdir()
    for p in PASTA.glob("000[1-6]_*.sql"):
        (ruim / p.name).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    (ruim / ARQUIVO.name).write_text(
        ARQUIVO.read_text(encoding="utf-8") + "\nCREATE TABLE claim (x TEXT);\n",
        encoding="utf-8",
    )
    conexao = sqlite3.connect(dados / "sift.sqlite3", isolation_level=None)
    conexao.execute("PRAGMA foreign_keys = ON")
    antes = _fotografia(conexao)
    objetos_antes = _objetos(conexao)
    with pytest.raises(Exception, match="0007_evidencias"):
        banco.aplicar_migracoes(conexao, ruim)
    assert _fotografia(conexao) == antes
    assert _objetos(conexao) == objetos_antes
    assert (
        conexao.execute(
            "SELECT count(*) FROM schema_migracao WHERE versao = '0007_evidencias'"
        ).fetchone()[0]
        == 0
    )
    conexao.close()


def test_toda_chave_e_indice_unico_das_tabelas_novas_comeca_por_workspace(tmp_path):
    arm = ArmazenamentoSqlite.abrir(tmp_path / "d")
    try:
        for tabela in TABELAS_NOVAS:
            pk = [
                r[1]
                for r in sorted(
                    arm.tx.execute(f"PRAGMA table_info({tabela})"),  # noqa: S608
                    key=lambda r: r[5],
                )
                if r[5]
            ]
            assert pk[0] == "workspace_id", tabela
            for fk in arm.tx.execute(f"PRAGMA foreign_key_list({tabela})"):  # noqa: S608
                assert fk[3] is not None
            por_tabela = {}
            for fk in arm.tx.execute(f"PRAGMA foreign_key_list({tabela})"):  # noqa: S608
                por_tabela.setdefault(fk[0], []).append(fk[3])
            assert all(cols[0] == "workspace_id" for cols in por_tabela.values()), (
                tabela
            )
    finally:
        arm.fechar()


@pytest.fixture
def conexao_0007(tmp_path):
    dados = _banco_ate_0006(tmp_path)
    pasta_0007 = tmp_path / "so-ate-0006"
    (pasta_0007 / ARQUIVO.name).write_bytes(ARQUIVO.read_bytes())
    with closing(sqlite3.connect(dados / "sift.sqlite3", isolation_level=None)) as tx:
        tx.execute("PRAGMA foreign_keys = ON")
        assert banco.aplicar_migracoes(tx, pasta_0007) == ["0007_evidencias"]
        tx.execute(
            "INSERT INTO claim VALUES ('ws-a', 'claim-1', 'company', 'co-1',"
            " 'horario', '9h às 18h', 'comercial', 'fato', ?)",
            (AGORA,),
        )
        yield tx


def test_0008_preserva_esquema_e_dados_da_0007_e_nao_reaplica(conexao_0007):
    tx = conexao_0007
    antes = set(tx.iterdump())
    assert banco.aplicar_migracoes(tx, PASTA) == [
        "0008_orcamento_compartilhado",
        "0009_disjuntor_por_fonte",
        "0010_posse_do_orquestrador",
        "0011_gatilhos_do_orcamento",
        "0012_oportunidades",
        "0013_qualificacao",
        "0014_listas",
        "0015_ranking",
        "0016_exportacoes",
        "0017_chave_de_marca",
        "0018_confirmacao_de_site",
        "0019_preparacao_por_empresa",
        "0020_exclusao_de_contato",
        "0021_icp_historico",
        "0022_escala_e_criterios_do_fit",
    ]
    assert sem_os_trocados(antes) <= set(tx.iterdump())
    assert tx.execute("PRAGMA foreign_key_check").fetchall() == []
    assert tx.execute("PRAGMA integrity_check").fetchone() == ("ok",)

    depois = tuple(tx.iterdump())
    assert banco.aplicar_migracoes(tx, PASTA) == []
    assert tuple(tx.iterdump()) == depois


def test_falha_no_meio_da_0008_reverte_objetos_dados_e_registro(conexao_0007, tmp_path):
    tx = conexao_0007
    ruim = tmp_path / "ruim-0008"
    ruim.mkdir()
    for arquivo in PASTA.glob("000[1-7]_*.sql"):
        (ruim / arquivo.name).write_bytes(arquivo.read_bytes())
    arquivo = "0008_orcamento_compartilhado.sql"
    texto = (PASTA / arquivo).read_text(encoding="utf-8")
    trecho, restante = texto.split("CREATE TABLE orcamento_reserva", 1)
    (ruim / arquivo).write_text(
        trecho
        + "CREATE TABLE orcamento (x TEXT);\nCREATE TABLE orcamento_reserva"
        + restante,
        encoding="utf-8",
    )

    antes = tuple(tx.iterdump())
    with pytest.raises(
        banco.ErroPersistencia, match="0008_orcamento_compartilhado falhou"
    ) as falha:
        banco.aplicar_migracoes(tx, ruim)
    assert isinstance(falha.value.__cause__, sqlite3.OperationalError)
    assert "already exists" in str(falha.value.__cause__)
    assert tuple(tx.iterdump()) == antes
