"""Migração 0020 (#539): o que os gatilhos passam a aceitar, o que continua recusado e o registro.

O banco nasce na 0019 com uma linha sintética em cada tabela e só depois recebe a 0020. Os
comandos abaixo vão direto ao SQLite, sem o código do Sift, e com as chaves estrangeiras
desligadas: aqui se testam os gatilhos, uma tabela por vez. Cada teste desfaz o que fez.
"""

import json
import re
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pytest
from gatilhos_da_0020 import TROCADOS_PELA_0020
from linhas_por_migracao import (
    WS,
    conferir_integridade,
    crescer,
    fotografia,
    migracoes_ate,
)

from raio_x.db import sqlite
from raio_x.db.sqlite import ARQUIVO_TRANSACIONAL, ArmazenamentoSqlite

MARCA = "[contato apagado]"
TEXTO = f"x {MARCA}"
ENDERECO = f"https://example.com/{MARCA}"
OBJETO = json.dumps({"x": MARCA})
LISTA = json.dumps([MARCA])
RESUMO = "0" * 48 + "ab" * 8
SHA = "b" * 64
OUTRO = "outro-valor"
EM = "2026-12-01T12:00:00+00:00"
DEPOIS = "2026-12-01T12:05:00+00:00"

# Tabela: o que a exclusão pode gravar e, onde `OUTRO` não basta, o que o gatilho ainda recusa.
PASSAGENS: dict[str, tuple[dict[str, object], dict[str, object]]] = {
    "briefing_versao": (
        {
            "autor": TEXTO,
            "motivo": TEXTO,
            "texto_da_pessoa": TEXTO,
            "conteudo_sha256": SHA,
        },
        {"conteudo_sha256": "B" * 64},
    ),
    "claim": ({"valor": MARCA}, {"valor": TEXTO}),
    "claim_evidence": (
        {
            "url_origem": ENDERECO,
            "trecho_sha256": RESUMO,
            "trecho": None,
            "restrita": 1,
        },
        {"trecho_sha256": SHA, "trecho": TEXTO, "restrita": 2},
    ),
    "claim_evidence_ref": (
        {"valor_evidenciado": MARCA, "valor_sha256": RESUMO},
        {"valor_evidenciado": TEXTO, "valor_sha256": SHA},
    ),
    "claim_revision": (
        {"valor_corrigido": MARCA, "revisor": TEXTO, "motivo": TEXTO},
        {"valor_corrigido": TEXTO},
    ),
    "confirmacao_de_site": (
        {"confirmado_por": TEXTO, "motivo": TEXTO, "leitura": TEXTO},
        {},
    ),
    "confirmacao_de_site_desfeita": ({"desfeito_por": TEXTO, "motivo": TEXTO}, {}),
    "delivery_history": ({"escopo": TEXTO}, {}),
    "evidence": ({"trecho": TEXTO, "url_origem": ENDERECO}, {}),
    "export_run": ({"criado_por": TEXTO}, {}),
    "field_observation": (
        {"valor": MARCA, "recurso_valor": TEXTO},
        {"valor": TEXTO},
    ),
    "gate_result_claim": ({"marca": RESUMO}, {"marca": SHA}),
    "gate_result_evidencia": ({"marca": RESUMO}, {"marca": SHA}),
    # O `escopo` do grafo é um código com formato fixo: fica entre as colunas que não mudam.
    "grafo_acao": ({"recurso_valor": TEXTO}, {}),
    "grafo_aresta": (
        {
            "de_valor": TEXTO,
            "para_valor": TEXTO,
            "origem_recurso_valor": TEXTO,
            "evidence_id": TEXTO,
            "identidades": LISTA,
        },
        {},
    ),
    "grafo_descarte": ({"recurso_sha256": RESUMO}, {"recurso_sha256": SHA}),
    "grafo_no": ({"valor": TEXTO}, {}),
    "icp_ativacao": ({"autor": TEXTO}, {}),
    "investigation_run": ({"id_legado": TEXTO}, {}),
    "lead_list": ({"nome": TEXTO}, {}),
    "list_membership": ({"escopo": TEXTO}, {}),
    "migracao_lead": (
        {"id_legado": TEXTO, "dominio_legado": TEXTO, "arquivo_markdown": TEXTO},
        {},
    ),
    "oportunidade": (
        {"chave_de_entrada": RESUMO, "conteudo_sha256": SHA},
        {"chave_de_entrada": SHA, "conteudo_sha256": "B" * 64},
    ),
    # O `motivo` só existe nas lacunas e vem de uma lista fixa: nunca carrega contato.
    "oportunidade_claim": ({"marca": SHA}, {"marca": "B" * 64, "motivo": OUTRO}),
    "oportunidade_contraindicacao": ({"descricao": TEXTO}, {}),
    "oportunidade_fit": ({"chave_do_fit": RESUMO}, {"chave_do_fit": SHA}),
    "oportunidade_proposicao": (
        {"hipotese": TEXTO, "pergunta": TEXTO, "condicoes": LISTA},
        {},
    ),
    "prospecting_candidate": ({"identidade": TEXTO, "dados": OBJETO}, {}),
    "prospecting_run": (
        {
            "plano": OBJETO,
            "contagens": OBJETO,
            "recusas": LISTA,
            "avisos": LISTA,
            "plano_sha256": SHA,
            "impressao": "0" * 16,
        },
        {"plano_sha256": "B" * 64, "impressao": "1" * 16},
    ),
    "qualification": (
        {"chave_da_entrada": RESUMO, "conteudo_sha256": SHA},
        {"chave_da_entrada": SHA, "conteudo_sha256": "B" * 64},
    ),
    "qualification_policy_ativacao": ({"autor": TEXTO}, {}),
    "ranking_policy_ativacao": ({"autor": TEXTO}, {}),
    "registro_legado": (
        {"id_legado": TEXTO, "registro": TEXTO, "sha256": RESUMO},
        {"sha256": SHA},
    ),
    "run_event": ({"carga": OBJETO}, {}),
    "work_item": ({"recurso": TEXTO, "escopo": TEXTO}, {}),
}
# A linha que serve de prova, onde a primeira da tabela não aceita a passagem.
ONDE = {
    "grafo_no": "tipo = 'dominio'",
    "investigation_run": "origem IS NOT NULL",
    "qualification": "qualification_id = 'qual-2'",
}


@pytest.fixture(scope="module")
def banco_na_0019(tmp_path_factory) -> Path:
    raiz = tmp_path_factory.mktemp("na-0019")
    with pytest.MonkeyPatch.context() as codigo:
        crescer(
            codigo,
            raiz / "banco",
            raiz / "codigo",
            transacional="0019_preparacao_por_empresa",
        )
    return raiz / "banco"


@pytest.fixture(scope="module")
def banco(banco_na_0019, tmp_path_factory) -> Path:
    """O banco da 0019 depois de receber a 0020, sem as migrações que vierem depois."""
    raiz = tmp_path_factory.mktemp("na-0020")
    pasta = raiz / "banco"
    shutil.copytree(banco_na_0019, pasta)
    ate_20 = migracoes_ate(raiz / "codigo", transacional="0020_exclusao_de_contato")
    with pytest.MonkeyPatch.context() as codigo:
        codigo.setattr(sqlite, "PASTA_MIGRACOES", ate_20)
        with ArmazenamentoSqlite.abrir(pasta):
            pass
    return pasta / ARQUIVO_TRANSACIONAL


@contextmanager
def _desfeito(arquivo: Path):
    conexao = sqlite3.connect(arquivo, isolation_level=None)
    try:
        conexao.execute("BEGIN")
        yield conexao
    finally:
        conexao.close()


def _gatilhos(arquivo: Path) -> dict[str, tuple[str, str]]:
    conexao = sqlite3.connect(arquivo)
    try:
        return {
            nome: (tabela, sql)
            for nome, tabela, sql in conexao.execute(
                "SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'trigger'"
            )
        }
    finally:
        conexao.close()


def _exclusao(
    conexao, ws: str = WS, *, numero: str = "1", concluida: str | None = None
) -> None:
    conexao.execute(
        "INSERT INTO exclusao_de_contato (workspace_id, exclusao_id, alvo_tipo, alvo_id, autor,"
        " criada_em, concluida_em) VALUES (?, ?, 'company', ?, 'pessoa-sintetica', ?, ?)",
        (ws, f"excl-{numero}", f"emp-{numero}", EM, concluida),
    )


def _linha(conexao, tabela: str) -> tuple[list[str], str, tuple]:
    """As colunas, o filtro que acha só a linha de prova e os valores dela."""
    cursor = conexao.execute(
        f"SELECT * FROM {tabela} WHERE {ONDE.get(tabela, '1')} LIMIT 1"  # noqa: S608
    )
    colunas = [d[0] for d in cursor.description]
    valores = cursor.fetchone()
    assert valores is not None, tabela
    return colunas, " AND ".join(f"{c} IS ?" for c in colunas), valores


def _mudar(conexao, tabela: str, novos: dict, filtro: str, valores: tuple) -> int:
    atribuicoes = ", ".join(f"{c} = ?" for c in novos)
    return conexao.execute(
        f"UPDATE {tabela} SET {atribuicoes} WHERE {filtro}",  # noqa: S608 — nomes do esquema.
        (*novos.values(), *valores),
    ).rowcount


def _apagar(conexao, tabela: str, filtro: str, valores: tuple) -> None:
    conexao.execute(f"DELETE FROM {tabela} WHERE {filtro}", valores)  # noqa: S608


def _recusado(acao, *args) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        acao(*args)


def _recusou(acao, *args) -> bool:
    """Se foi o gatilho que recusou: restrição da tabela ou nenhuma recusa não contam."""
    try:
        acao(*args)
    except sqlite3.IntegrityError as erro:
        return "registro_imutavel" in str(erro)
    return False


def _anulaveis(conexao, tabela: str) -> list[str]:
    """As colunas que aceitam ficar vazias, lidas do banco."""
    colunas = conexao.execute(f"PRAGMA table_info({tabela})")
    return [nome for _, nome, _, obrigatoria, *_ in colunas if not obrigatoria]


def _com_valor(conexao, tabela: str, coluna: str) -> tuple[str, tuple]:
    """Uma linha com a coluna preenchida: sem valor não há o que esvaziar.

    Onde nenhuma linha sintética tem valor, põe um, sem os gatilhos e sem os `CHECK`, e devolve
    os dois antes da prova. O teste desfaz a transação no fim.
    """
    procurar = f"SELECT * FROM {tabela} WHERE workspace_id = ? AND {coluna} IS NOT NULL"  # noqa: S608
    if conexao.execute(procurar, (WS,)).fetchone() is None:
        _, filtro, valores = _linha(conexao, tabela)
        gatilhos = conexao.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND tbl_name = ?",
            (tabela,),
        ).fetchall()
        for nome, _ in gatilhos:
            conexao.execute(f"DROP TRIGGER {nome}")
        conexao.execute("PRAGMA ignore_check_constraints = ON")
        novo = {coluna: "valor-sintetico"}
        assert _mudar(conexao, tabela, novo, filtro, valores) == 1
        conexao.execute("PRAGMA ignore_check_constraints = OFF")
        for _, sql in gatilhos:
            conexao.execute(sql)
    cursor = conexao.execute(procurar, (WS,))
    colunas = [d[0] for d in cursor.description]
    valores = cursor.fetchone()
    assert valores is not None, (tabela, coluna)
    return " AND ".join(f"{c} IS ?" for c in colunas), valores


def _protegidas(sql_na_0019: str, colunas: list[str]) -> list[str]:
    """As colunas que o gatilho antigo protegia: as do `UPDATE OF`, ou todas."""
    lista = re.search(r"BEFORE UPDATE OF\s+(.+?)\s+ON\s", sql_na_0019, re.DOTALL)
    if lista is None:
        return colunas
    return [c.strip() for c in lista.group(1).split(",")]


def test_539_a_passagem_tem_prova_em_toda_tabela_que_o_banco_abriu(banco):
    abertas = {
        tabela
        for tabela, sql in _gatilhos(banco).values()
        if "FROM exclusao_de_contato AS e" in sql
    }

    assert abertas == set(PASSAGENS)


def test_539_banco_na_0019_aceita_a_0020_com_as_mesmas_linhas(banco_na_0019, banco):
    antes = fotografia(banco_na_0019 / ARQUIVO_TRANSACIONAL)
    depois = fotografia(banco)
    for foto in (antes, depois):
        del foto["(esquema)"], foto["schema_migracao"]

    assert depois.pop("exclusao_de_contato") == []
    assert depois.pop("exclusao_de_contato_pagina") == []
    assert depois == antes
    assert all(antes[tabela] for tabela in PASSAGENS)
    conferir_integridade(banco)


def test_539_a_0020_so_troca_os_gatilhos_declarados(banco_na_0019, banco):
    antes = _gatilhos(banco_na_0019 / ARQUIVO_TRANSACIONAL)
    depois = _gatilhos(banco)

    assert set(antes) <= set(depois)
    assert {n for n in antes if antes[n] != depois[n]} == TROCADOS_PELA_0020


@pytest.mark.parametrize("tabela", sorted(PASSAGENS))
def test_539_sem_exclusao_em_andamento_a_tabela_recusa_mudar_e_apagar(banco, tabela):
    nova, _ = PASSAGENS[tabela]
    with _desfeito(banco) as conexao:
        # Uma exclusão já concluída não abre passagem nenhuma.
        _exclusao(conexao, concluida=DEPOIS)
        _, filtro, valores = _linha(conexao, tabela)

        _recusado(_mudar, conexao, tabela, nova, filtro, valores)
        _recusado(_apagar, conexao, tabela, filtro, valores)


@pytest.mark.parametrize("tabela", sorted(PASSAGENS))
def test_539_exclusao_de_outro_workspace_nao_abre_a_tabela(banco, tabela):
    nova, _ = PASSAGENS[tabela]
    with _desfeito(banco) as conexao:
        _exclusao(conexao, "ws-outro")
        _, filtro, valores = _linha(conexao, tabela)

        _recusado(_mudar, conexao, tabela, nova, filtro, valores)


@pytest.mark.parametrize("tabela", sorted(PASSAGENS))
def test_539_com_exclusao_em_andamento_o_resto_continua_recusado(
    banco_na_0019, banco, tabela
):
    nova, ainda_recusado = PASSAGENS[tabela]
    (antigo,) = [
        sql
        for nome, (alvo, sql) in _gatilhos(banco_na_0019 / ARQUIVO_TRANSACIONAL).items()
        if alvo == tabela and nome in TROCADOS_PELA_0020
    ]
    with _desfeito(banco) as conexao:
        _exclusao(conexao)
        colunas, filtro, valores = _linha(conexao, tabela)

        _recusado(_apagar, conexao, tabela, filtro, valores)
        for coluna in nova:
            _recusado(_mudar, conexao, tabela, {coluna: OUTRO}, filtro, valores)
        for coluna, valor in ainda_recusado.items():
            _recusado(_mudar, conexao, tabela, {coluna: valor}, filtro, valores)
        for coluna in _protegidas(antigo, colunas):
            if coluna not in nova:
                _recusado(_mudar, conexao, tabela, {coluna: OUTRO}, filtro, valores)
        # Esvaziar não é passagem, nem nas colunas que a exclusão reescreve; só o trecho sai.
        vazias = [
            coluna
            for coluna in _anulaveis(conexao, tabela)
            if (coluna in nova or coluna in _protegidas(antigo, colunas))
            and (tabela, coluna) != ("claim_evidence", "trecho")
        ]
        aceitas = [
            coluna
            for coluna in vazias
            if not _recusou(
                _mudar,
                conexao,
                tabela,
                {coluna: None},
                *_com_valor(conexao, tabela, coluna),
            )
        ]
        assert aceitas == []


@pytest.mark.parametrize("tabela", sorted(PASSAGENS))
def test_539_com_exclusao_em_andamento_a_tabela_aceita_a_passagem(banco, tabela):
    nova, _ = PASSAGENS[tabela]
    with _desfeito(banco) as conexao:
        _exclusao(conexao)
        colunas, filtro, valores = _linha(conexao, tabela)

        assert _mudar(conexao, tabela, nova, filtro, valores) == 1
        esperada = tuple(nova.get(c, v) for c, v in zip(colunas, valores, strict=True))
        assert conexao.execute(
            f"SELECT count(*) FROM {tabela} WHERE {filtro}",  # noqa: S608
            esperada,
        ).fetchone() == (1,)


def test_539_evento_aceita_o_resumo_apagado_no_lugar_do_marcador(banco):
    with _desfeito(banco) as conexao:
        _exclusao(conexao)
        _, filtro, valores = _linha(conexao, "run_event")

        carga = json.dumps({"marca": RESUMO})
        assert _mudar(conexao, "run_event", {"carga": carga}, filtro, valores) == 1


def _mudar_de_posicao(conexao, tabela: str) -> None:
    _, filtro, valores = _linha(conexao, tabela)
    conexao.execute(
        f"UPDATE {tabela} SET rowid = rowid + 1000 WHERE {filtro}",  # noqa: S608
        valores,
    )


def test_539_tabela_com_rowid_nao_muda_a_posicao_da_linha(banco_na_0019, banco):
    # A lista sai do banco na 0019: as tabelas em que ela já recusava a mudança de posição.
    paradas = []
    for tabela in sorted(PASSAGENS):
        with _desfeito(banco_na_0019 / ARQUIVO_TRANSACIONAL) as conexao:
            # Tabela `WITHOUT ROWID` não tem a coluna: o SQLite responde com erro de operação.
            try:
                if _recusou(_mudar_de_posicao, conexao, tabela):
                    paradas.append(tabela)
            except sqlite3.OperationalError as erro:
                assert "rowid" in str(erro), tabela
    assert len(paradas) == 13

    with _desfeito(banco) as conexao:
        _exclusao(conexao)
        soltas = [
            tabela
            for tabela in paradas
            if not _recusou(_mudar_de_posicao, conexao, tabela)
        ]
        assert soltas == []


@pytest.mark.parametrize(
    "tabela",
    ["investigation_run", "prospecting_candidate", "prospecting_run", "work_item"],
)
def test_477_coluna_permitida_nao_leva_junto_a_posicao_da_linha(banco, tabela):
    # Nestas quatro o gatilho só dispara pelas colunas: a posição vai junto com uma permitida.
    coluna, valor = next(iter(PASSAGENS[tabela][0].items()))
    assert MARCA in str(valor)
    with _desfeito(banco) as conexao:
        _exclusao(conexao)
        _, filtro, valores = _linha(conexao, tabela)

        novos = {coluna: valor, "rowid": 100_000}
        _recusado(_mudar, conexao, tabela, novos, filtro, valores)


# O registro -----------------------------------------------------------------------------


def _desfazer(conexao, numero: str = "1") -> None:
    conexao.execute(
        "UPDATE exclusao_de_contato SET desfeita_em = ?, desfeita_por = 'pessoa-sintetica'"
        " WHERE workspace_id = ? AND exclusao_id = ?",
        (DEPOIS, WS, f"excl-{numero}"),
    )


def _outra_do_mesmo_alvo(conexao, ws: str = WS, alvo_id: str = "emp-1") -> None:
    conexao.execute(
        "INSERT INTO exclusao_de_contato (workspace_id, exclusao_id, alvo_tipo, alvo_id, autor,"
        " criada_em) VALUES (?, 'excl-nova', 'company', ?, 'pessoa-sintetica', ?)",
        (ws, alvo_id, DEPOIS),
    )


@pytest.mark.parametrize("concluida", [None, DEPOIS], ids=["em-andamento", "concluida"])
def test_539_um_alvo_tem_no_maximo_um_registro_em_vigor(banco, concluida):
    with _desfeito(banco) as conexao:
        _exclusao(conexao, concluida=concluida)

        _recusado(_outra_do_mesmo_alvo, conexao)


def test_539_sem_o_gatilho_de_insercao_o_indice_unico_recusa_o_segundo_em_vigor(banco):
    with _desfeito(banco) as conexao:
        _exclusao(conexao)
        conexao.execute("DROP TRIGGER exclusao_de_contato_nao_substitui")

        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE constraint failed"):
            _outra_do_mesmo_alvo(conexao)


def test_539_outro_registro_entra_depois_que_o_alvo_e_liberado(banco):
    with _desfeito(banco) as conexao:
        _exclusao(conexao, concluida=DEPOIS)
        _desfazer(conexao)

        _outra_do_mesmo_alvo(conexao)


@pytest.mark.parametrize(
    ("ws", "alvo_id"),
    [("ws-outro", "emp-1"), (WS, "emp-2")],
    ids=["outro-workspace", "outro-alvo"],
)
def test_539_o_registro_de_um_alvo_nao_impede_o_de_outro(banco, ws, alvo_id):
    with _desfeito(banco) as conexao:
        _exclusao(conexao)

        _outra_do_mesmo_alvo(conexao, ws, alvo_id)


def test_539_o_registro_nao_e_apagado_nem_reescrito(banco):
    with _desfeito(banco) as conexao:
        _exclusao(conexao)
        _, filtro, valores = _linha(conexao, "exclusao_de_contato")

        _recusado(_apagar, conexao, "exclusao_de_contato", filtro, valores)
        fixas = [
            "workspace_id",
            "exclusao_id",
            "alvo_tipo",
            "alvo_id",
            "autor",
            "criada_em",
        ]
        for coluna in [*fixas, "rowid"]:
            _recusado(
                _mudar,
                conexao,
                "exclusao_de_contato",
                {coluna: 1000},
                filtro,
                valores,
            )


def test_539_cada_campo_do_registro_e_preenchido_uma_vez_so(banco):
    with _desfeito(banco) as conexao:
        _exclusao(conexao)
        preencher = "UPDATE exclusao_de_contato SET {} = ? WHERE exclusao_id = 'excl-1'"
        conexao.execute(preencher.format("concluida_em"), (DEPOIS,))
        _desfazer(conexao)

        for coluna, outro in (
            ("concluida_em", EM),
            ("concluida_em", None),
            ("desfeita_em", EM),
            ("desfeita_por", "outra-pessoa"),
        ):
            with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
                conexao.execute(preencher.format(coluna), (outro,))


def test_539_registro_em_andamento_nao_pode_ser_desfeito(banco):
    with _desfeito(banco) as conexao:
        _exclusao(conexao)

        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            _desfazer(conexao)


def test_539_a_lista_de_paginas_nao_e_apagada_nem_reescrita(banco):
    with _desfeito(banco) as conexao:
        _exclusao(conexao)
        conexao.execute(
            "INSERT INTO exclusao_de_contato_pagina (workspace_id, exclusao_id, sha256)"
            " VALUES (?, 'excl-1', ?)",
            (WS, SHA),
        )
        _, filtro, valores = _linha(conexao, "exclusao_de_contato_pagina")

        _recusado(_apagar, conexao, "exclusao_de_contato_pagina", filtro, valores)
        _recusado(
            _mudar,
            conexao,
            "exclusao_de_contato_pagina",
            {"sha256": "c" * 64},
            filtro,
            valores,
        )


# `INSERT OR REPLACE` -----------------------------------------------------------------------

NOVO_REGISTRO = {
    "workspace_id": WS,
    "exclusao_id": "excl-nova",
    "alvo_tipo": "company",
    "alvo_id": "emp-9",
    "autor": "pessoa-sintetica",
    "criada_em": DEPOIS,
}
PAGINA = {"workspace_id": WS, "exclusao_id": "excl-1", "sha256": SHA}


def _substituir(conexao, tabela: str, linha: dict) -> None:
    marcas = ", ".join("?" * len(linha))
    conexao.execute(
        f"INSERT OR REPLACE INTO {tabela} ({', '.join(linha)}) VALUES ({marcas})",  # noqa: S608
        tuple(linha.values()),
    )


def _conteudo(conexao, tabela: str) -> list[tuple]:
    return conexao.execute(f"SELECT rowid, * FROM {tabela}").fetchall()  # noqa: S608


@pytest.mark.parametrize(
    ("concluida", "troca"),
    [
        (DEPOIS, {"exclusao_id": "excl-1"}),
        (DEPOIS, {"exclusao_id": "excl-1", "alvo_id": "emp-1", "autor": "outra"}),
        (DEPOIS, {"exclusao_id": "excl-1", "alvo_id": "emp-1"}),
        (None, {"alvo_id": "emp-1"}),
        (None, {"rowid": 1}),
    ],
    ids=[
        "mesma-chave-outro-alvo",
        "mesma-chave-outro-autor",
        "concluida-volta-a-em-andamento",
        "mesmo-alvo-outra-chave",
        "posicao-de-outro-registro",
    ],
)
def test_539_o_registro_nao_e_trocado_por_insercao(banco, concluida, troca):
    with _desfeito(banco) as conexao:
        # Por fora do Sift o `recursive_triggers` vem desligado: o REPLACE apaga sem DELETE.
        assert conexao.execute("PRAGMA recursive_triggers").fetchone() == (0,)
        _exclusao(conexao, concluida=concluida)
        antes = _conteudo(conexao, "exclusao_de_contato")

        linha = {**NOVO_REGISTRO, **troca}
        _recusado(_substituir, conexao, "exclusao_de_contato", linha)

        assert _conteudo(conexao, "exclusao_de_contato") == antes


@pytest.mark.parametrize(
    "troca",
    [{}, {"sha256": "c" * 64, "rowid": 1}],
    ids=["pagina-repetida", "posicao-de-outra-pagina"],
)
def test_539_a_lista_de_paginas_nao_e_trocada_por_insercao(banco, troca):
    with _desfeito(banco) as conexao:
        assert conexao.execute("PRAGMA recursive_triggers").fetchone() == (0,)
        _exclusao(conexao)
        _substituir(conexao, "exclusao_de_contato_pagina", PAGINA)
        antes = _conteudo(conexao, "exclusao_de_contato_pagina")

        linha = {**PAGINA, **troca}
        _recusado(_substituir, conexao, "exclusao_de_contato_pagina", linha)

        assert _conteudo(conexao, "exclusao_de_contato_pagina") == antes
        _substituir(
            conexao, "exclusao_de_contato_pagina", {**PAGINA, "sha256": "d" * 64}
        )


def test_539_rowid_nao_informado_nao_conta_como_posicao_ocupada(banco):
    # O SQLite mostra -1 ao gatilho quando o comando não informa o `rowid`.
    with _desfeito(banco) as conexao:
        _substituir(conexao, "exclusao_de_contato", {**NOVO_REGISTRO, "rowid": -1})
        outro = {**NOVO_REGISTRO, "exclusao_id": "excl-1", "alvo_id": "emp-1"}
        _substituir(conexao, "exclusao_de_contato", outro)
        _substituir(conexao, "exclusao_de_contato_pagina", {**PAGINA, "rowid": -1})
        _substituir(
            conexao, "exclusao_de_contato_pagina", {**PAGINA, "sha256": "d" * 64}
        )

        assert len(_conteudo(conexao, "exclusao_de_contato")) == 2
        assert len(_conteudo(conexao, "exclusao_de_contato_pagina")) == 2


# Inserção legítima ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "troca",
    [
        {"workspace_id": "ws-outro", "exclusao_id": "excl-1"},
        {"alvo_tipo": "establishment", "alvo_id": "emp-1"},
        {
            "alvo_id": "emp-1",
            "concluida_em": DEPOIS,
            "desfeita_em": DEPOIS,
            "desfeita_por": "pessoa-sintetica",
        },
    ],
    ids=[
        "mesma-chave-em-outro-workspace",
        "mesmo-id-com-outro-tipo-de-alvo",
        "registro-que-ja-entra-liberado",
    ],
)
def test_477_registro_legitimo_entra_ao_lado_do_que_esta_em_vigor(banco, troca):
    with _desfeito(banco) as conexao:
        _exclusao(conexao)

        _substituir(conexao, "exclusao_de_contato", {**NOVO_REGISTRO, **troca})

        assert len(_conteudo(conexao, "exclusao_de_contato")) == 2


@pytest.mark.parametrize(
    "troca",
    [{"exclusao_id": "excl-2"}, {"workspace_id": "ws-outro"}],
    ids=["em-outro-registro", "em-outro-workspace"],
)
def test_477_a_mesma_pagina_entra_de_novo_onde_e_legitimo(banco, troca):
    with _desfeito(banco) as conexao:
        _exclusao(conexao)
        _exclusao(conexao, numero="2")
        _exclusao(conexao, "ws-outro")
        _substituir(conexao, "exclusao_de_contato_pagina", PAGINA)

        _substituir(conexao, "exclusao_de_contato_pagina", {**PAGINA, **troca})

        assert len(_conteudo(conexao, "exclusao_de_contato_pagina")) == 2
