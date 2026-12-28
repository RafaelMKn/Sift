"""Migração 0004 (#154): aplica sobre um banco com a 0001 a 0003, preserva os dados e fecha o esquema.

Só dados sintéticos: ids, nomes e domínios reservados (RFC 2606).
"""

import sqlite3
from pathlib import Path

import pytest
from execucao_sintetica import AGORA, DEPOIS, WS_A, WS_B
from gatilhos_da_0020 import TROCADOS_PELA_0020
from prospeccao_sintetica import inserir_candidato, inserir_prospeccao

from raio_x.db import migracoes
from raio_x.db import sqlite as banco
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.erros import ConflitoDeIdentidade, ReferenciaInexistente

PASTA = Path(banco.__file__).parent / "migrations" / "sqlite" / "transacional"
# As três primeiras já foram aplicadas em bancos de quem migrou: seus bytes não mudam.
CHECKSUMS = {
    "0001_fundacao": "f6dcf73bae6fdc08bc6d16660ac62a4bf4fb9c7f463928f21715fd4f647a7c10",
    "0002_migracao_beta": "a2471bbd42f3353554a45bef30a8c714a4ab32844877b48e2f16abaffb6be088",
}
TABELAS_NOVAS = ("prospecting_run", "prospecting_candidate")
TABELAS_ANTIGAS = ("investigation_run", "work_item", "run_event", "company")


def _banco_ate_0003(tmp_path: Path) -> Path:
    """Diretório de dados cujo banco só tem a 0001 a 0003, com execuções, itens e eventos."""
    pasta = tmp_path / "so-ate-0003"
    pasta.mkdir()
    for nome in ("0001_fundacao", "0002_migracao_beta", "0003_execucao_duravel"):
        (pasta / f"{nome}.sql").write_text(
            (PASTA / f"{nome}.sql").read_text(encoding="utf-8"), encoding="utf-8"
        )
    dados = tmp_path / "dados"
    dados.mkdir()
    conexao = sqlite3.connect(dados / "sift.sqlite3", isolation_level=None)
    conexao.execute("PRAGMA foreign_keys = ON")
    banco.aplicar_migracoes(conexao, pasta)
    for ws in (WS_A, WS_B):
        for n in ("1", "2"):
            conexao.execute(
                "INSERT INTO investigation_run (workspace_id, investigation_run_id, estado,"
                " tipo_origem, criada_em) VALUES (?, ?, 'na_fila', 'avulsa', ?)",
                (ws, f"r{n}", AGORA),
            )
            conexao.execute(
                "INSERT INTO work_item (workspace_id, work_item_id, investigation_run_id, acao,"
                " recurso, escopo, estado, tentativas, limite_tentativas, criado_em, atualizado_em)"
                " VALUES (?, ?, ?, 'coletar', 'dominio:example.com', 'home', 'pendente', 0, 3, ?, ?)",
                (ws, f"i{n}", f"r{n}", AGORA, AGORA),
            )
            conexao.execute(
                "INSERT INTO run_event (workspace_id, event_id, tipo_execucao, execucao_id,"
                " sequencia, ts, evento, carga) VALUES (?, ?, 'investigation_run', ?, 1, ?,"
                " 'execucao_criada', '{}')",
                (ws, f"e{n}", f"r{n}", AGORA),
            )
    conexao.close()
    return dados


def _fotografia(conexao: sqlite3.Connection) -> dict[str, list[tuple[object, ...]]]:
    return {
        tabela: conexao.execute(f"SELECT * FROM {tabela} ORDER BY 1, 2").fetchall()  # noqa: S608
        for tabela in TABELAS_ANTIGAS
    }


def _esquema(conexao: sqlite3.Connection, tabela: str) -> list[tuple[str, str, str]]:
    return conexao.execute(
        "SELECT type, name, sql FROM sqlite_master WHERE tbl_name = ? ORDER BY type, name",
        (tabela,),
    ).fetchall()


def test_a_0004_nao_toca_as_migracoes_anteriores():
    for nome, checksum in CHECKSUMS.items():
        assert migracoes.checksum(PASTA / f"{nome}.sql") == checksum
    assert sorted(p.name for p in PASTA.glob("*.sql"))[:4] == [
        "0001_fundacao.sql",
        "0002_migracao_beta.sql",
        "0003_execucao_duravel.sql",
        "0004_prospecting_run.sql",
    ]


def test_a_0004_aplica_sobre_a_0003_sem_alterar_nenhum_dado_existente(tmp_path):
    dados = _banco_ate_0003(tmp_path)
    previo = sqlite3.connect(dados / "sift.sqlite3")
    antes = _fotografia(previo)
    esquema_antes = {t: _esquema(previo, t) for t in ("investigation_run", "work_item")}
    previo.close()
    assert len(antes["investigation_run"]) == 4 and len(antes["run_event"]) == 4

    arm = ArmazenamentoSqlite.abrir(dados)
    try:
        tx = arm.tx
        versoes = [
            r[0] for r in tx.execute("SELECT versao FROM schema_migracao ORDER BY 1")
        ]
        # As migrações seguintes (a 0005 é da #152) só acrescentam: a 0004 continua registrada.
        assert versoes[:4] == [
            "0001_fundacao",
            "0002_migracao_beta",
            "0003_execucao_duravel",
            "0004_prospecting_run",
        ]
        assert _fotografia(tx) == antes
        # Nenhuma tabela existente foi refeita: o esquema delas é o mesmo, byte a byte, mais o
        # gatilho do vínculo com a ProspectingRun. O `*_sem_delete` é da 0011 (#262) e o índice
        # das preparações, da 0019 (#511). A 0020 (#539) troca os gatilhos de identidade.
        for tabela, esquema in esquema_antes.items():
            depois = [
                linha
                for linha in _esquema(tx, tabela)
                if linha[1]
                not in {
                    "investigation_run_prospeccao_existe",
                    "investigation_run_sem_delete",
                    "work_item_sem_delete",
                    "work_item_preparacao_empresa",
                }
                | TROCADOS_PELA_0020
            ]
            assert depois == [
                linha for linha in esquema if linha[1] not in TROCADOS_PELA_0020
            ]
        for tabela in TABELAS_NOVAS:
            assert tx.execute(f"SELECT count(*) FROM {tabela}").fetchone()[0] == 0  # noqa: S608
        assert tx.execute("PRAGMA foreign_key_check").fetchall() == []
        assert tx.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        arm.fechar()


def test_uma_0004_que_falha_e_desfeita_e_nao_e_registrada(tmp_path):
    dados = _banco_ate_0003(tmp_path)
    ruim = tmp_path / "ruim"
    ruim.mkdir()
    for p in PASTA.glob("000[123]_*.sql"):
        (ruim / p.name).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    sql = (PASTA / "0004_prospecting_run.sql").read_text(encoding="utf-8")
    (ruim / "0004_prospecting_run.sql").write_text(
        sql + "\nCREATE TABLE prospecting_run (x TEXT);\n", encoding="utf-8"
    )
    conexao = sqlite3.connect(dados / "sift.sqlite3", isolation_level=None)
    conexao.execute("PRAGMA foreign_keys = ON")
    banco.aplicar_migracoes(conexao, tmp_path / "so-ate-0003")
    antes = _fotografia(conexao)
    with pytest.raises(Exception, match="0004_prospecting_run"):
        banco.aplicar_migracoes(conexao, ruim)
    assert _fotografia(conexao) == antes
    nomes = {r[0] for r in conexao.execute("SELECT name FROM sqlite_master")}
    assert not nomes & set(TABELAS_NOVAS)
    assert conexao.execute("SELECT count(*) FROM schema_migracao").fetchone()[0] == 3
    # O gatilho da 0003 continua o original: a troca foi desfeita junto.
    assert (
        "prospecting_run"
        not in conexao.execute(
            "SELECT sql FROM sqlite_master WHERE name = 'run_event_execucao_existe'"
        ).fetchone()[0]
    )
    conexao.close()


def test_toda_chave_das_tabelas_novas_comeca_por_workspace_id(arm):
    c = arm.tx
    for tabela in TABELAS_NOVAS:
        colunas = c.execute(f"PRAGMA table_info({tabela})").fetchall()  # noqa: S608
        assert colunas[0][1] == "workspace_id"
        pk = sorted((r for r in colunas if r[5]), key=lambda r: r[5])
        assert pk[0][1] == "workspace_id"
        for fk in c.execute(f"PRAGMA foreign_key_list({tabela})").fetchall():  # noqa: S608
            if fk[1] == 0:  # a primeira coluna de cada chave estrangeira
                assert fk[3] == "workspace_id", f"{tabela}: FK começa por {fk[3]}"
        for _, nome, unico, *_ in c.execute(f"PRAGMA index_list({tabela})").fetchall():  # noqa: S608
            if unico:
                assert (
                    c.execute(f"PRAGMA index_info({nome})").fetchall()[0][2]
                    == "workspace_id"
                )


def test_workspace_do_candidato_e_da_duplicacao_nao_atravessa(arm):
    c = arm.tx
    inserir_prospeccao(c, WS_A, "p-1")
    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        inserir_candidato(c, WS_B, "p-1")  # a ProspectingRun é do outro Workspace
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        inserir_prospeccao(c, WS_B, "p-2", duplicada_de="p-1")


# ------------------------------------------------------------------ o vínculo da execução de investigação
def _nova_execucao(c, ws, run, prospecting_run_id):
    c.execute(
        "INSERT INTO investigation_run (workspace_id, investigation_run_id, estado, tipo_origem,"
        " prospecting_run_id, criada_em) VALUES (?, ?, 'na_fila', 'prospeccao', ?, ?)",
        (ws, run, prospecting_run_id, AGORA),
    )


def test_execucao_de_prospeccao_exige_a_prospeccao_do_mesmo_workspace(arm):
    c = arm.tx
    inserir_prospeccao(c, WS_A, "p-1")
    _nova_execucao(c, WS_A, "r-1", "p-1")
    with pytest.raises(sqlite3.IntegrityError, match="alvo_inexistente"):
        _nova_execucao(c, WS_A, "r-2", "p-9")  # não existe
    with pytest.raises(sqlite3.IntegrityError, match="alvo_inexistente"):
        _nova_execucao(c, WS_B, "r-3", "p-1")  # existe, mas no outro Workspace
    # A execução avulsa não é afetada.
    c.execute(
        "INSERT INTO investigation_run (workspace_id, investigation_run_id, estado, tipo_origem,"
        " criada_em) VALUES (?, 'r-4', 'na_fila', 'avulsa', ?)",
        (WS_A, AGORA),
    )


# ------------------------------------------------------------------ RunEvent da prospecção
def _evento(c, ws, tipo, execucao, sequencia, event_id):
    c.execute(
        "INSERT INTO run_event (workspace_id, event_id, tipo_execucao, execucao_id, sequencia, ts,"
        " evento, carga) VALUES (?, ?, ?, ?, ?, ?, 'prospeccao_criada', '{}')",
        (ws, event_id, tipo, execucao, sequencia, AGORA),
    )


def test_run_event_aceita_a_prospeccao_que_existe_no_workspace_e_so_ela(arm):
    c = arm.tx
    inserir_prospeccao(c, WS_A, "p-1")
    _evento(c, WS_A, "prospecting_run", "p-1", 1, "e-1")
    _evento(c, WS_A, "prospecting_run", "p-1", 2, "e-2")
    with pytest.raises(sqlite3.IntegrityError, match="alvo_inexistente"):
        _evento(c, WS_A, "prospecting_run", "p-9", 1, "e-3")
    with pytest.raises(sqlite3.IntegrityError, match="alvo_inexistente"):
        _evento(c, WS_B, "prospecting_run", "p-1", 1, "e-4")
    # O mesmo id nos dois tipos não se confunde: `p-1` não é uma InvestigationRun.
    with pytest.raises(sqlite3.IntegrityError, match="alvo_inexistente"):
        _evento(c, WS_A, "investigation_run", "p-1", 1, "e-5")
    # O evento da InvestigationRun continua valendo.
    _nova_execucao(c, WS_A, "r-1", "p-1")
    _evento(c, WS_A, "investigation_run", "r-1", 1, "e-6")


# ------------------------------------------------------------------ plano congelado e seleção única
@pytest.mark.parametrize(
    ("coluna", "valor"),
    [
        ("plano", '{"meta":1}'),
        ("plano_sha256", "b" * 64),
        ("impressao", "fedcba9876543210"),
        ("versoes", '[["catalogo","v2"]]'),
        ("contagens", '{"lidos":1}'),
        ("recusas", "[]"),
        ("avisos", '["x"]'),
        ("orcamento_esgotado", 1),
        ("total_candidatos", 9),
        ("total_ambiguos", 1),
        ("criada_em", DEPOIS),
        ("duplicada_de", None),
        ("prospecting_run_id", "p-9"),
        ("workspace_id", WS_B),
    ],
)
def test_o_plano_e_a_descoberta_congelados_nao_mudam(arm, coluna, valor):
    c = arm.tx
    inserir_prospeccao(c, WS_A, "p-1")
    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        c.execute(f"UPDATE prospecting_run SET {coluna} = ?", (valor,))  # noqa: S608
    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        c.execute("DELETE FROM prospecting_run")


def test_a_unica_transicao_e_previa_pronta_para_selecionada_com_a_contagem_certa(arm):
    c = arm.tx
    inserir_prospeccao(c, WS_A, "p-1")
    inserir_candidato(c, WS_A, "p-1", posicao=0, identidade="osm:node:1")
    inserir_candidato(c, WS_A, "p-1", posicao=1, identidade="osm:node:2")
    selecionar = (
        "UPDATE prospecting_run SET estado = 'selecionada', modo_selecao = 'manual',"
        " total_selecionados = ?, selecionada_em = ?"
    )
    # Sem candidato marcado, a seleção não bate.
    with pytest.raises(sqlite3.IntegrityError, match="selecao_incoerente"):
        c.execute(selecionar, (1, DEPOIS))
    with pytest.raises(sqlite3.IntegrityError, match="transicao_invalida"):
        c.execute(
            "UPDATE prospecting_run SET estado = 'previa_pronta'"
        )  # nem para o próprio estado
    _nova_execucao(c, WS_A, "r-1", "p-1")
    c.execute(
        "UPDATE prospecting_candidate SET selecionado = 1, investigation_run_id = 'r-1'"
        " WHERE posicao = 0"
    )
    with pytest.raises(sqlite3.IntegrityError, match="selecao_incoerente"):
        c.execute(selecionar, (2, DEPOIS))  # diz 2, há 1 marcado
    c.execute(selecionar, (1, DEPOIS))
    # Selecionada é final: nada volta e nenhum candidato muda.
    with pytest.raises(sqlite3.IntegrityError, match="transicao_invalida"):
        c.execute(
            "UPDATE prospecting_run SET estado = 'previa_pronta', modo_selecao = NULL,"
            " total_selecionados = NULL, selecionada_em = NULL"
        )
    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        c.execute(
            "UPDATE prospecting_candidate SET selecionado = 1, investigation_run_id = 'r-1'"
            " WHERE posicao = 1"
        )
    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        inserir_candidato(c, WS_A, "p-1", posicao=2, identidade="osm:node:3")


def test_o_candidato_so_muda_a_marca_de_selecao_e_so_para_uma_execucao_da_mesma_prospeccao(
    arm,
):
    c = arm.tx
    inserir_prospeccao(c, WS_A, "p-1")
    inserir_prospeccao(c, WS_A, "p-2")
    inserir_candidato(c, WS_A, "p-1", posicao=0, identidade="osm:node:1")
    inserir_candidato(
        c, WS_A, "p-1", grupo="ambiguo", posicao=0, identidade="osm:node:2"
    )
    for coluna, valor in (
        ("identidade", "osm:node:9"),
        ("dados", '{"a":1}'),
        ("posicao", 5),
        ("grupo", "ambiguo"),
    ):
        with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
            c.execute(
                f"UPDATE prospecting_candidate SET {coluna} = ? WHERE identidade = 'osm:node:1'",  # noqa: S608
                (valor,),
            )
    _nova_execucao(c, WS_A, "r-de-p2", "p-2")
    with pytest.raises(sqlite3.IntegrityError, match="selecao_incoerente"):
        c.execute(
            "UPDATE prospecting_candidate SET selecionado = 1, investigation_run_id = 'r-de-p2'"
            " WHERE identidade = 'osm:node:1'"
        )
    with pytest.raises(sqlite3.IntegrityError, match="selecao_incoerente"):
        c.execute(
            "UPDATE prospecting_candidate SET selecionado = 1, investigation_run_id = 'nao-existe'"
            " WHERE identidade = 'osm:node:1'"
        )
    # Ambíguo nunca é escolhido; a marca sem execução (e o inverso) é recusada pelo próprio esquema.
    _nova_execucao(c, WS_A, "r-1", "p-1")
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        c.execute(
            "UPDATE prospecting_candidate SET selecionado = 1, investigation_run_id = 'r-1'"
            " WHERE grupo = 'ambiguo'"
        )
    with pytest.raises(sqlite3.IntegrityError, match="selecao_incoerente"):
        c.execute(
            "UPDATE prospecting_candidate SET selecionado = 1 WHERE identidade = 'osm:node:1'"
        )
    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        c.execute("DELETE FROM prospecting_candidate")
    # A mesma execução não serve a dois candidatos.
    inserir_candidato(c, WS_A, "p-1", posicao=1, identidade="osm:node:3")
    c.execute(
        "UPDATE prospecting_candidate SET selecionado = 1, investigation_run_id = 'r-1'"
        " WHERE identidade = 'osm:node:1'"
    )
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        c.execute(
            "UPDATE prospecting_candidate SET selecionado = 1, investigation_run_id = 'r-1'"
            " WHERE identidade = 'osm:node:3'"
        )


def test_a_identidade_do_candidato_e_unica_na_prospeccao_e_a_posicao_na_chave(arm):
    c = arm.tx
    inserir_prospeccao(c, WS_A, "p-1")
    inserir_candidato(c, WS_A, "p-1", posicao=0, identidade="osm:node:1")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        inserir_candidato(
            c, WS_A, "p-1", grupo="ambiguo", posicao=0, identidade="osm:node:1"
        )
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        inserir_candidato(c, WS_A, "p-1", posicao=0, identidade="osm:node:2")
    inserir_prospeccao(c, WS_B, "p-1")  # outro Workspace, mesmo id: outra prospecção
    inserir_candidato(c, WS_B, "p-1", posicao=0, identidade="osm:node:1")


@pytest.mark.parametrize(
    "sobre",
    [
        {"estado": "pausada"},
        {"plano_sha256": "A" * 64},
        {"plano_sha256": "a" * 63},
        {"plano": "[]"},
        {"plano": "não é json"},
        {"versoes": "{}"},
        {"orcamento_esgotado": 2},
        {"total_candidatos": -1},
        {"modo_selecao": "automatica"},  # sem estado selecionada
        {"estado": "selecionada"},  # sem modo, total e instante
        {"criada_em": ""},
    ],
)
def test_o_esquema_recusa_prospeccao_incoerente(arm, sobre):
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        inserir_prospeccao(arm.tx, **sobre)


# ------------------------------------------------------------------ origens legadas da 0003 (L-027)
ORFAS = [
    (WS_A, "r-orfa-1", "p-legado"),
    (WS_A, "r-orfa-2", "p-legado"),
    (WS_B, "r-orfa-1", "p-outro-legado"),
]


def _banco_ate_0003_com_origens_legadas(tmp_path: Path) -> Path:
    """O banco da 0003 com cada forma de execução que ela aceitava: avulsa, migrada e prospecção.

    A execução de prospecção da 0003 apontava para uma ProspectingRun que ainda não existia (sem
    chave estrangeira): o vínculo é órfão, e a 0004 tem de decidir o que fazer com ele.
    """
    dados = _banco_ate_0003(tmp_path)
    conexao = sqlite3.connect(dados / "sift.sqlite3", isolation_level=None)
    conexao.execute("PRAGMA foreign_keys = ON")
    conexao.execute(
        "INSERT INTO company (workspace_id, company_id, nome, criado_em)"
        " VALUES (?, 'c-1', 'Empresa Exemplo', ?)",
        (WS_A, AGORA),
    )
    conexao.execute(
        "INSERT INTO migracao_lead (workspace_id, origem, id_legado, tipo_origem, company_id,"
        " dominio_legado, migrado_em) VALUES (?, 'raiz', '1', 'raiz', 'c-1', 'example.com', ?)",
        (WS_A, AGORA),
    )
    conexao.execute(
        "INSERT INTO investigation_run (workspace_id, investigation_run_id, estado, tipo_origem,"
        " origem, id_legado, migrado_em, criada_em) VALUES (?, 'r-migrada', 'concluida',"
        " 'migrada', 'raiz', '1', ?, ?)",
        (WS_A, AGORA, AGORA),
    )
    for ws, run, prospeccao in ORFAS:
        conexao.execute(
            "INSERT INTO investigation_run (workspace_id, investigation_run_id, estado,"
            " tipo_origem, prospecting_run_id, criada_em) VALUES (?, ?, 'na_fila', 'prospeccao', ?, ?)",
            (ws, run, prospeccao, AGORA),
        )
    conexao.close()
    return dados


def _orfas(conexao: sqlite3.Connection) -> list[tuple[str, str, str]]:
    return conexao.execute(
        "SELECT workspace_id, investigation_run_id, prospecting_run_id"
        " FROM investigation_run_prospeccao_orfa ORDER BY 1, 2"
    ).fetchall()


def test_a_0004_preserva_as_execucoes_legadas_e_lista_as_de_prospeccao_sem_origem(
    tmp_path,
):
    dados = _banco_ate_0003_com_origens_legadas(tmp_path)
    previo = sqlite3.connect(dados / "sift.sqlite3")
    antes = _fotografia(previo)
    previo.close()
    assert len(antes["investigation_run"]) == 8  # 4 avulsas, 1 migrada, 3 de prospecção

    arm = ArmazenamentoSqlite.abrir(dados)
    try:
        # Nada foi apagado nem inventado: nenhuma ProspectingRun foi criada para cobrir o órfão.
        assert _fotografia(arm.tx) == antes
        assert arm.tx.execute("SELECT count(*) FROM prospecting_run").fetchone()[0] == 0
        # O tratamento explícito: a visão lista cada vínculo sem ProspectingRun, para conferência.
        assert _orfas(arm.tx) == sorted(ORFAS)
        assert arm.tx.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        arm.fechar()


def test_repetir_a_insercao_de_uma_execucao_legada_continua_idempotente(tmp_path):
    arm = ArmazenamentoSqlite.abrir(_banco_ate_0003_com_origens_legadas(tmp_path))
    try:
        antes = arm.tx.execute(
            "SELECT * FROM investigation_run ORDER BY 1, 2"
        ).fetchall()
        # Como na 0003: o mesmo id com os mesmos dados é `False`, não `ReferenciaInexistente`.
        for ws, run, prospeccao in ORFAS:
            assert (
                arm.execucao.inserir_execucao(ws, run, "prospeccao", prospeccao, AGORA)
                is False
            )
        assert arm.execucao.inserir_execucao(WS_A, "r1", "avulsa", None, AGORA) is False
        # Dado diferente continua sendo recusado, e nada muda.
        for ws, run, tipo, prospeccao, criada in (
            (WS_A, "r-orfa-1", "prospeccao", "p-legado", DEPOIS),
            (WS_A, "r-orfa-1", "prospeccao", "p-outro", AGORA),
            (WS_A, "r-orfa-1", "avulsa", None, AGORA),
        ):
            with pytest.raises(ConflitoDeIdentidade):
                arm.execucao.inserir_execucao(ws, run, tipo, prospeccao, criada)
        assert (
            arm.tx.execute("SELECT * FROM investigation_run ORDER BY 1, 2").fetchall()
            == antes
        )
    finally:
        arm.fechar()


def test_execucao_nova_de_prospeccao_continua_exigindo_a_prospeccao_que_existe(
    tmp_path,
):
    arm = ArmazenamentoSqlite.abrir(_banco_ate_0003_com_origens_legadas(tmp_path))
    try:
        # O vínculo órfão da 0003 não vira alvo válido para execução nova.
        with pytest.raises(ReferenciaInexistente):
            arm.execucao.inserir_execucao(
                WS_A, "r-nova", "prospeccao", "p-legado", AGORA
            )
        inserir_prospeccao(arm.tx, WS_A, "p-real")
        assert arm.execucao.inserir_execucao(
            WS_A, "r-nova", "prospeccao", "p-real", AGORA
        )
        assert (WS_A, "r-nova", "p-real") not in _orfas(arm.tx)
        # Se a ProspectingRun do id legado passar a existir, o vínculo deixa de ser órfão.
        inserir_prospeccao(arm.tx, WS_A, "p-legado")
        assert _orfas(arm.tx) == [(WS_B, "r-orfa-1", "p-outro-legado")]
    finally:
        arm.fechar()


def test_banco_novo_nao_tem_vinculo_orfao(arm):
    assert _orfas(arm.tx) == []
    inserir_prospeccao(arm.tx, WS_A, "p-1")
    _nova_execucao(arm.tx, WS_A, "r-1", "p-1")
    assert _orfas(arm.tx) == []
