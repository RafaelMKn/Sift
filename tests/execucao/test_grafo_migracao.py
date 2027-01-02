"""Migração 0005 (#152): aplica sobre um banco com a 0001 a 0004, só acrescenta e fecha o esquema.

Só dados sintéticos: ids e domínios reservados (RFC 2606).
"""

import re
import sqlite3
from pathlib import Path

import pytest
from catalogo_sintetico import cnpj_sintetico
from execucao_sintetica import AGORA, WS_A, WS_B
from gatilhos_da_0020 import TROCADOS_PELA_0020
from prospeccao_sintetica import inserir_candidato, inserir_prospeccao

from raio_x.db import migracoes
from raio_x.db import sqlite as banco
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.erros import RegistroImutavel
from raio_x.pistas import TIPOS_DE_NO, Relacao

PASTA = Path(banco.__file__).parent / "migrations" / "sqlite" / "transacional"
ARQUIVO_0005 = PASTA / "0005_grafo_de_pistas.sql"
# As quatro primeiras já foram aplicadas em bancos de quem migrou: seus bytes não mudam.
CHECKSUMS = {
    "0001_fundacao": "f6dcf73bae6fdc08bc6d16660ac62a4bf4fb9c7f463928f21715fd4f647a7c10",
    "0002_migracao_beta": "a2471bbd42f3353554a45bef30a8c714a4ab32844877b48e2f16abaffb6be088",
    "0003_execucao_duravel": "c03983354519fbfb884958b4afb0370d580959a68364617d115ae1c7cfd1db90",
    "0004_prospecting_run": "e534c9c7af374e00b5702e7e8e66778fb8dcb39f5712be56b9ab772c16ffd9a4",
}
# A mesma consulta de `docs/engenharia/grafo-de-pistas.md` (seção "Evidência").
CONSULTA_DE_EVIDENCIA_ORFA = (
    "SELECT DISTINCT a.workspace_id, a.investigation_run_id, a.evidence_id FROM grafo_aresta AS a"
    " WHERE NOT EXISTS (SELECT 1 FROM evidence AS e WHERE e.workspace_id = a.workspace_id"
    " AND e.evidence_id = a.evidence_id)"
)
OBJETOS_0006 = {"lote", "lote_ativo", "lote_ordem"}  # objetos da #195, fora desta prova
OBJETOS_0008 = {  # objetos da #215, fora desta prova
    "orcamento",
    "orcamento_reserva",
    "orcamento_gasto",
    "orcamento_violacao",
    "orcamento_vez",
    "orcamento_reserva_item",
    "orcamento_gasto_item",
    "orcamento_reserva_cabe",
    "orcamento_reserva_item_do_dono",
    "orcamento_limites_imutaveis",
    "orcamento_gasto_imutavel_update",
    "orcamento_gasto_imutavel_delete",
    "orcamento_violacao_imutavel_update",
    "orcamento_violacao_imutavel_delete",
}
TABELAS_NOVAS = ("grafo_no", "grafo_aresta", "grafo_acao", "grafo_descarte")
TABELAS_0007 = {"claim", "claim_evidence", "claim_evidence_ref", "claim_revision"}
TABELAS_ANTIGAS = (
    "investigation_run",
    "work_item",
    "run_event",
    "prospecting_run",
    "prospecting_candidate",
    "company",
    "evidence",
)


def _banco_ate_0004(tmp_path: Path) -> Path:
    """Diretório de dados cujo banco só tem a 0001 a 0004, com execuções, itens e eventos."""
    pasta = tmp_path / "so-ate-0004"
    pasta.mkdir()
    for nome in CHECKSUMS:
        (pasta / f"{nome}.sql").write_text(
            (PASTA / f"{nome}.sql").read_text(encoding="utf-8"), encoding="utf-8"
        )
    dados = tmp_path / "dados"
    dados.mkdir()
    conexao = sqlite3.connect(dados / "sift.sqlite3", isolation_level=None)
    conexao.execute("PRAGMA foreign_keys = ON")
    banco.aplicar_migracoes(conexao, pasta)
    for ws in (WS_A, WS_B):
        inserir_prospeccao(conexao, ws, "p-1")
        inserir_candidato(conexao, ws, "p-1")
        for n in ("1", "2"):
            conexao.execute(
                "INSERT INTO investigation_run (workspace_id, investigation_run_id, estado,"
                " tipo_origem, criada_em) VALUES (?, ?, 'na_fila', 'avulsa', ?)",
                (ws, f"r{n}", AGORA),
            )
            conexao.execute(
                "INSERT INTO work_item (workspace_id, work_item_id, investigation_run_id, acao,"
                " recurso, escopo, estado, tentativas, limite_tentativas, criado_em, atualizado_em)"
                " VALUES (?, ?, ?, 'ler_site', 'dominio:example.com', 'completo', 'pendente', 0, 3, ?, ?)",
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
        tabela: conexao.execute(f"SELECT * FROM {tabela} ORDER BY 1, 2").fetchall()  # noqa: S608 — nomes fixos.
        for tabela in TABELAS_ANTIGAS
    }


def _objetos(conexao: sqlite3.Connection) -> dict[tuple[str, str], str | None]:
    return {
        (tipo, nome): sql
        for tipo, nome, sql in conexao.execute(
            "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
        )
    }


def test_a_0005_nao_toca_a_0001_a_0004():
    for nome, checksum in CHECKSUMS.items():
        assert migracoes.checksum(PASTA / f"{nome}.sql") == checksum
    assert sorted(p.name for p in PASTA.glob("*.sql"))[:5] == [
        "0001_fundacao.sql",
        "0002_migracao_beta.sql",
        "0003_execucao_duravel.sql",
        "0004_prospecting_run.sql",
        "0005_grafo_de_pistas.sql",
    ]


def test_a_0005_so_tem_comandos_de_criacao():
    texto = "\n".join(
        linha.split("--", 1)[0]
        for linha in ARQUIVO_0005.read_text(encoding="utf-8").splitlines()
    )
    # Fora do corpo dos gatilhos (que só têm SELECT), nenhum comando muda ou apaga o que existe.
    assert not re.search(
        r"^\s*(DROP|ALTER|INSERT|UPDATE|DELETE|REPLACE|PRAGMA)\b",
        texto,
        re.IGNORECASE | re.MULTILINE,
    )
    comandos: list[str] = []
    atual = ""
    for linha in texto.splitlines():
        atual += linha + "\n"
        if sqlite3.complete_statement(
            atual
        ):  # `;` dentro de CREATE TRIGGER não fecha o comando
            comandos.append(atual.strip())
            atual = ""
    assert not atual.strip()
    assert len(comandos) > 10
    assert all(re.match(r"CREATE\s+(TABLE|INDEX|TRIGGER|VIEW)\b", c) for c in comandos)


def test_a_0005_aplica_sobre_a_0004_sem_alterar_nenhum_objeto_nem_dado_existente(
    tmp_path,
):
    dados = _banco_ate_0004(tmp_path)
    previo = sqlite3.connect(dados / "sift.sqlite3")
    antes = _fotografia(previo)
    objetos_antes = _objetos(previo)
    previo.close()
    assert len(antes["investigation_run"]) == 4 and len(antes["work_item"]) == 4

    arm = ArmazenamentoSqlite.abrir(dados)
    try:
        tx = arm.tx
        versoes = [
            r[0] for r in tx.execute("SELECT versao FROM schema_migracao ORDER BY 1")
        ]
        assert versoes == [
            "0001_fundacao",
            "0002_migracao_beta",
            "0003_execucao_duravel",
            "0004_prospecting_run",
            "0005_grafo_de_pistas",
            "0006_lotes",  # a 0006 é da #195 e só acrescenta
            "0007_evidencias",
            "0008_orcamento_compartilhado",  # a 0008 é da #215 e só acrescenta
            "0009_disjuntor_por_fonte",  # a 0009 é da #216 e só acrescenta
            "0010_posse_do_orquestrador",  # a 0010 é da #257 e só acrescenta
            "0011_gatilhos_do_orcamento",  # a 0011 é da #262 e só acrescenta gatilhos
            "0012_oportunidades",  # a 0012 é da #315 e só acrescenta
            "0013_qualificacao",  # a 0013 é da #319 e só acrescenta
            "0014_listas",
            "0015_ranking",
            "0016_exportacoes",
            "0017_chave_de_marca",
            "0018_confirmacao_de_site",
            "0019_preparacao_por_empresa",
            "0020_exclusao_de_contato",  # a 0020 é da #539
            "0021_icp_historico",
            "0022_escala_e_criterios_do_fit",
        ]
        assert _fotografia(tx) == antes
        objetos_depois = _objetos(tx)
        # Todo objeto que já existia continua idêntico, byte a byte; só há objetos novos.
        assert all(
            objetos_depois[chave] == sql
            for chave, sql in objetos_antes.items()
            if chave[1] not in TROCADOS_PELA_0020  # a 0020, da #539
        )
        novos = {
            chave
            for chave in objetos_depois
            if chave not in objetos_antes
            and chave[1] not in OBJETOS_0006 | OBJETOS_0008
            # a 0009, da #216, a 0010, da #257, a 0011, da #262, a 0012, da #315, e a 0013, da #319
            and not chave[1].startswith(
                (
                    "confirmacao_de_site",  # a 0018, da #372
                    "work_item_preparacao_empresa",  # a 0019, da #511
                    "exclusao_",  # a 0020, da #539
                    "disjuntor_fonte",
                    "posse_orquestrador",
                    "orcamento_",
                    "oportunidade",
                    "briefing_versao",
                    "icp",
                    "qualification",
                    "gate_result",
                    # a 0014, da #320
                    "lead_list",
                    "list_membership",
                    "delivery_history",
                    "contact_block",
                    "ranking_",  # a 0015, da #433
                    # a 0016, da #331
                    "export_",
                )
            )
            and chave[1] not in {"investigation_run_sem_delete", "work_item_sem_delete"}
        }
        # A pasta atual traz também a 0007 (evidências): só as tabelas dela vêm além das do grafo.
        assert {n for t, n in novos if t == "table"} == set(
            TABELAS_NOVAS
        ) | TABELAS_0007 | {"chave_de_marca"}
        assert {t for t, _ in novos} == {"table", "index", "trigger"}
        for tabela in TABELAS_NOVAS:
            assert tx.execute(f"SELECT count(*) FROM {tabela}").fetchone()[0] == 0  # noqa: S608
        assert tx.execute("PRAGMA foreign_key_check").fetchall() == []
        assert tx.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        arm.fechar()
    # Abrir de novo não reaplica nem muda o checksum registrado.
    de_novo = ArmazenamentoSqlite.abrir(dados)
    try:
        assert (
            de_novo.tx.execute("SELECT count(*) FROM schema_migracao").fetchone()[0]
            == 22
        )
        assert de_novo.tx.execute(
            "SELECT checksum FROM schema_migracao WHERE versao = '0005_grafo_de_pistas'"
        ).fetchone()[0] == migracoes.checksum(ARQUIVO_0005)
    finally:
        de_novo.fechar()


def test_uma_0005_que_falha_e_desfeita_e_nao_e_registrada(tmp_path):
    dados = _banco_ate_0004(tmp_path)
    ruim = tmp_path / "ruim"
    ruim.mkdir()
    for p in PASTA.glob("000[1-4]_*.sql"):
        (ruim / p.name).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    (ruim / "0005_grafo_de_pistas.sql").write_text(
        ARQUIVO_0005.read_text(encoding="utf-8")
        + "\nCREATE TABLE grafo_no (x TEXT);\n",
        encoding="utf-8",
    )
    conexao = sqlite3.connect(dados / "sift.sqlite3", isolation_level=None)
    conexao.execute("PRAGMA foreign_keys = ON")
    antes = _fotografia(conexao)
    objetos_antes = _objetos(conexao)
    with pytest.raises(Exception, match="0005_grafo_de_pistas"):
        banco.aplicar_migracoes(conexao, ruim)
    assert _fotografia(conexao) == antes
    assert _objetos(conexao) == objetos_antes
    assert (
        conexao.execute(
            "SELECT count(*) FROM schema_migracao WHERE versao = '0005_grafo_de_pistas'"
        ).fetchone()[0]
        == 0
    )


def test_os_vocabularios_do_banco_sao_os_do_codigo(arm):
    criar = arm.execucao.inserir_execucao(WS_A, "r", "avulsa", None, AGORA)
    assert criar is True
    for tipo in TIPOS_DE_NO:
        valor = "0" * 14 if tipo == "cnpj" else f"{tipo}-x"
        assert arm.grafo.gravar_nos(WS_A, "r", [(tipo, valor)], em=AGORA) == 1
    with pytest.raises(Exception, match="restrição"):
        arm.grafo.gravar_nos(WS_A, "r", [("tipo_inventado", "x")], em=AGORA)
    no = ("dominio", "dominio-x")
    for n, relacao in enumerate(Relacao):
        aresta = {
            "relacao": relacao.value, "de_tipo": no[0], "de_valor": no[1],
            "para_tipo": "perfil_plataforma", "para_valor": "perfil_plataforma-x",
            "origem_adaptador": "leitor", "origem_fonte": "fonte",
            "origem_recurso_tipo": no[0], "origem_recurso_valor": no[1],
            "evidence_id": f"ev-{n}", "escopo": "completo", "identidades": [],
        }  # fmt: skip
        assert arm.grafo.gravar_arestas(WS_A, "r", [aresta], em=AGORA) == 1
    with pytest.raises(Exception, match="restrição"):
        arm.grafo.gravar_arestas(
            WS_A, "r", [{**aresta, "relacao": "inventada"}], em=AGORA
        )
    # O CNPJ guarda só os 14 dígitos.
    c = cnpj_sintetico(2)
    pontuado = f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"
    for ruim in (c[:13], c[:13] + "x", pontuado):
        with pytest.raises(Exception, match="restrição"):
            arm.grafo.gravar_nos(WS_A, "r", [("cnpj", ruim)], em=AGORA)


def test_o_grafo_so_se_acrescenta_nada_muda_nem_se_apaga(arm):
    arm.execucao.inserir_execucao(WS_A, "r", "avulsa", None, AGORA)
    arm.grafo.gravar_nos(
        WS_A, "r", [("dominio", "example.com"), ("dominio", "example.org")], em=AGORA
    )
    arm.grafo.gravar_arestas(
        WS_A, "r",
        [{
            "relacao": "links_to", "de_tipo": "dominio", "de_valor": "example.com",
            "para_tipo": "dominio", "para_valor": "example.org", "origem_adaptador": "leitor",
            "origem_fonte": "fonte", "origem_recurso_tipo": "dominio",
            "origem_recurso_valor": "example.com", "evidence_id": "ev-1", "escopo": "completo",
            "identidades": [],
        }],
        em=AGORA,
    )  # fmt: skip
    arm.grafo.registrar_descarte(
        WS_A, "r", decisao="negada", codigo="url_invalida", recurso_tipo="dominio",
        recurso_sha256="a" * 64, em=AGORA,
    )  # fmt: skip
    for tabela, coluna in (
        ("grafo_no", "valor"),
        ("grafo_aresta", "evidence_id"),
        ("grafo_descarte", "codigo"),
    ):
        for comando in (
            f"UPDATE {tabela} SET {coluna} = {coluna}",  # noqa: S608 — nomes fixos.
            f"DELETE FROM {tabela}",  # noqa: S608
        ):
            with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
                arm.tx.execute(comando)


def test_o_erro_do_banco_de_registro_imutavel_chega_traduzido(arm):
    from raio_x.db.sqlite_base import traduzir_erro

    arm.execucao.inserir_execucao(WS_A, "r", "avulsa", None, AGORA)
    arm.grafo.gravar_nos(WS_A, "r", [("dominio", "example.com")], em=AGORA)
    with pytest.raises(sqlite3.IntegrityError) as erro:
        arm.tx.execute("DELETE FROM grafo_no")
    assert isinstance(traduzir_erro(erro.value), RegistroImutavel)


def test_a_consulta_de_auditoria_lista_a_aresta_cuja_evidencia_nao_esta_gravada(arm):
    arm.execucao.inserir_execucao(WS_A, "r", "avulsa", None, AGORA)
    arm.grafo.gravar_nos(
        WS_A, "r", [("dominio", "example.com"), ("dominio", "example.org")], em=AGORA
    )
    aresta = {
        "relacao": "links_to", "de_tipo": "dominio", "de_valor": "example.com",
        "para_tipo": "dominio", "para_valor": "example.org", "origem_adaptador": "leitor",
        "origem_fonte": "fonte", "origem_recurso_tipo": "dominio",
        "origem_recurso_valor": "example.com", "evidence_id": "ev-sem-registro",
        "escopo": "completo", "identidades": [],
    }  # fmt: skip
    arm.grafo.gravar_arestas(WS_A, "r", [aresta], em=AGORA)
    assert arm.tx.execute(CONSULTA_DE_EVIDENCIA_ORFA).fetchall() == [
        (WS_A, "r", "ev-sem-registro")
    ]
