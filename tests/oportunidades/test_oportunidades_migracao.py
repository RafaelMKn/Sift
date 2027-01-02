"""Migração 0012 (#315): esquema, histórico contra SQL direto, isolamento e backup."""

import re
import shutil
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest
from gatilhos_da_0020 import sem_os_trocados
from oportunidades_sqlite_suporte import (
    FIT,
    OUTRA_IA,
    SEM_PROPOSTA,
    TABELAS,
    WS_A,
    WS_B,
    Banco,
    sql_direto,
)

from raio_x import cli
from raio_x.db import sqlite as sqlite_db
from raio_x.erros import ErroPersistencia
from raio_x.oportunidades import (
    Contraindicacao,
    EstadoDaOportunidade,
    MotivoDaLacuna,
    Proposicao,
    RegistroDaProposicao,
    ResultadoDoCriterio,
)

PASTA = sqlite_db.PASTA_MIGRACOES / "transacional"
ARQUIVO = PASTA / "0012_oportunidades.sql"
SHA = "d" * 64
AGORA = "2026-01-15T12:00:00+00:00"


@pytest.fixture
def cheio(banco):
    """Uma análise com linha em cada tabela da 0012."""
    banco.gravar(
        # Um critério que atende: a nota é 10.
        banco.entrada(
            nota=10,
            criterios=(ResultadoDoCriterio("Tem telefone.", "atende", "ev-telefone"),),
        ),
        fit=replace(FIT, evidence_ids=("ev-telefone",)),
        proposicao=RegistroDaProposicao(
            "proposta",
            Proposicao(
                contraindicacoes=(
                    Contraindicacao("Já resolvido.", ("claim-telefone",)),
                )
            ),
        ),
    )
    banco.servico.editar_briefing(
        WS_A, "op-1", autor="Pessoa", motivo="Ajuste", texto_da_pessoa="Texto."
    )
    assert all(banco.contar(t) for t in TABELAS)
    return banco


def _esquema(conexao: sqlite3.Connection) -> set[tuple[str, ...]]:
    return set(conexao.execute("SELECT type, name, tbl_name, sql FROM sqlite_master"))


def _linhas(conexao: sqlite3.Connection, tabela: str) -> list[dict[str, object]]:
    cursor = conexao.execute(f"SELECT * FROM {tabela}")  # noqa: S608 — nome fixo do teste.
    nomes = [c[0] for c in cursor.description]
    return [dict(zip(nomes, linha, strict=True)) for linha in cursor.fetchall()]


def _tudo(conexao: sqlite3.Connection) -> dict[str, list[dict[str, object]]]:
    return {t: _linhas(conexao, t) for t in TABELAS}


def _inserir(
    conexao: sqlite3.Connection, tabela: str, linha: dict[str, object], verbo: str
) -> None:
    conexao.execute(
        f"{verbo} INTO {tabela} ({', '.join(linha)}) VALUES ({', '.join('?' * len(linha))})",  # noqa: S608
        tuple(linha.values()),
    )


# ------------------------------------------------------------------ esquema
def _ate_a_0010(tmp_path: Path) -> Path:
    pasta = tmp_path / "ate-0010"
    pasta.mkdir()
    for arquivo in PASTA.glob("*.sql"):
        if arquivo.name < "0011":
            shutil.copyfile(arquivo, pasta / arquivo.name)
    return pasta


def test_issue_315_banco_da_0010_chega_ao_esquema_do_banco_novo(tmp_path):
    antigo = sqlite3.connect(":memory:", isolation_level=None)
    novo = sqlite3.connect(":memory:", isolation_level=None)
    sqlite_db.aplicar_migracoes(antigo, _ate_a_0010(tmp_path))
    antigo.execute(
        "INSERT INTO company (workspace_id, company_id, nome, criado_em) VALUES (?, 'c', 'N', 'x')",
        (WS_A,),
    )
    antes = set(antigo.iterdump())
    assert "0012_oportunidades" in sqlite_db.aplicar_migracoes(antigo, PASTA)
    sqlite_db.aplicar_migracoes(novo, PASTA)
    assert _esquema(antigo) == _esquema(novo)
    assert sem_os_trocados(antes) <= set(antigo.iterdump())
    assert antigo.execute("PRAGMA foreign_key_check").fetchall() == []
    assert sqlite_db.aplicar_migracoes(antigo, PASTA) == []


def test_issue_315_falha_no_meio_da_0012_desfaz_tudo(tmp_path):
    pasta = _ate_a_0010(tmp_path)
    conexao = sqlite3.connect(":memory:", isolation_level=None)
    sqlite_db.aplicar_migracoes(conexao, pasta)
    antes = tuple(conexao.iterdump())
    (pasta / ARQUIVO.name).write_text(
        ARQUIVO.read_text(encoding="utf-8") + "\nCREATE TABLE company (x TEXT);\n",
        encoding="utf-8",
    )
    with pytest.raises(ErroPersistencia, match="0012_oportunidades"):
        sqlite_db.aplicar_migracoes(conexao, pasta)
    assert tuple(conexao.iterdump()) == antes


@pytest.mark.parametrize(
    ("trecho", "membros"),
    [
        (r"estado IN \(('fundamentada'[^)]*)\)", EstadoDaOportunidade),
        (r"motivo IN \(([^)]*)\)", MotivoDaLacuna),
    ],
)
def test_issue_315_dominios_fechados_do_banco_sao_os_das_regras(trecho, membros):
    achado = re.search(trecho, ARQUIVO.read_text(encoding="utf-8"))
    assert achado is not None
    assert set(re.findall(r"'([a-z_]+)'", achado[1])) == {m.value for m in membros}


# ------------------------------------------------------------------ histórico contra SQL direto
@pytest.mark.parametrize("pragmas", [True, False])
@pytest.mark.parametrize("tabela", TABELAS)
def test_issue_315_sql_direto_nao_altera_nem_apaga_o_historico(cheio, tabela, pragmas):
    with sql_direto(cheio.pasta, pragmas=pragmas) as conexao:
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


@pytest.mark.parametrize("pragmas", [True, False])
def test_issue_315_replace_pela_chave_da_analise_e_recusado(cheio, pragmas):
    """Id novo e a mesma chave única: o REPLACE apagaria a análise antiga."""
    with sql_direto(cheio.pasta, pragmas=pragmas) as conexao:
        antes = _tudo(conexao)
        linha = antes["oportunidade"][0] | {"oportunidade_id": "op-outra"}
        with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
            _inserir(conexao, "oportunidade", linha, "INSERT OR REPLACE")
        assert _tudo(conexao) == antes


@pytest.mark.parametrize("pragmas", [True, False])
@pytest.mark.parametrize(
    ("tabela", "troca"),
    [
        ("oportunidade_fit_evidencia", {"evidence_id": "ev-agenda"}),
        ("oportunidade_fit_criterio", {"posicao": 2}),
        ("oportunidade_claim", {"claim_id": "claim-novo"}),
        ("oportunidade_claim_evidencia", {"evidence_id": "ev-agenda"}),
        ("oportunidade_contraindicacao", {"posicao": 1}),
        ("oportunidade_contraindicacao_claim", {"claim_id": "claim-agenda"}),
        ("oportunidade_vigencia", {"sequencia": 3}),
        ("briefing_versao", {"versao": 4}),
    ],
)
def test_issue_315_analise_fechada_nao_ganha_linha(cheio, tabela, troca, pragmas):
    with sql_direto(cheio.pasta, pragmas=pragmas) as conexao:
        linha = _linhas(conexao, tabela)[0] | troca
        with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
            _inserir(conexao, tabela, linha, "INSERT")


# ------------------------------------------------------------------ isolamento por SQL direto
def _abrir_analise(conexao: sqlite3.Connection, **troca: object) -> None:
    linha = {
        "workspace_id": WS_A,
        "oportunidade_id": "op-sql",
        "alvo_tipo": "company",
        "alvo_id": f"empresa-{WS_A}",
        "oferta_id": "oferta-1",
        "oferta_sha256": SHA,
        "chave_de_entrada": SHA,
        "chave_da_ia": "sem_ia",
        "versao_regras": "1",
        "estado": "pendente",
        "motivos": "[]",
        "criada_em": AGORA,
        "conteudo_sha256": SHA,
    }
    _inserir(conexao, "oportunidade", linha | troca, "INSERT")


@pytest.fixture
def com_claim_so_no_b(banco):
    """Um Claim, com Evidence, que só existe no Workspace B."""
    banco.evidencias.registrar_claim(
        WS_B,
        alvo=banco.alvo(WS_B),
        campo="agenda",
        valor="sem agenda on-line",
        dimensao="comercial",
        natureza="fato",
        claim_id="claim-do-b",
    )
    evidencia = banco.arm.evidencias.obter_evidencia(WS_B, "ev-agenda")
    banco.evidencias.registrar_evidencia(
        WS_B,
        snapshot_id=evidencia["snapshot_id"],
        trecho=evidencia["trecho"],
        url_origem="https://example.com/",
        tipo="observado",
        evidence_id="ev-do-b",
    )
    return banco


@pytest.mark.parametrize("pragmas", [True, False])
def test_issue_315_sql_direto_recusa_alvo_claim_e_evidence_de_outro_workspace(
    com_claim_so_no_b, pragmas
):
    base = {"workspace_id": WS_A, "oportunidade_id": "op-sql"}
    fit = base | {
        "estado": "pontuado",
        "nota": 7,
        "chave_do_fit": SHA,
        "codigo": "calculado",
    }
    claim = base | {"papel": "sinal", "marca": SHA, "citado": 0}
    with sql_direto(com_claim_so_no_b.pasta, pragmas=pragmas) as conexao:
        with pytest.raises(sqlite3.IntegrityError, match="alvo_inexistente"):
            _abrir_analise(conexao, alvo_id=f"empresa-{WS_B}")
        _abrir_analise(conexao)
        _inserir(conexao, "oportunidade_fit", fit, "INSERT")
        for tabela, linha in (
            ("oportunidade_claim", claim | {"claim_id": "claim-do-b"}),
            ("oportunidade_fit_evidencia", base | {"evidence_id": "ev-do-b"}),
        ):
            with pytest.raises(sqlite3.IntegrityError, match="referencia_inexistente"):
                _inserir(conexao, tabela, linha, "INSERT")
        # Par oposto: as mesmas linhas, com o que é do Workspace.
        _inserir(
            conexao,
            "oportunidade_claim",
            claim | {"claim_id": "claim-agenda"},
            "INSERT",
        )
        _inserir(
            conexao,
            "oportunidade_fit_evidencia",
            base | {"evidence_id": "ev-agenda"},
            "INSERT",
        )
        _inserir(
            conexao,
            "oportunidade_claim",
            claim | {"claim_id": "claim-telefone"},
            "INSERT",
        )
        citada = base | {"claim_id": "claim-telefone"}
        for evidencia in ("ev-do-b", "ev-agenda"):  # a segunda é de outro Claim
            with pytest.raises(sqlite3.IntegrityError, match="referencia_inexistente"):
                _inserir(
                    conexao,
                    "oportunidade_claim_evidencia",
                    citada | {"evidence_id": evidencia},
                    "INSERT",
                )
        _inserir(
            conexao,
            "oportunidade_claim_evidencia",
            citada | {"evidence_id": "ev-telefone"},
            "INSERT",
        )
        criterio = base | {"posicao": 1, "criterio": "Atende.", "situacao": "atende"}
        with pytest.raises(sqlite3.IntegrityError, match="referencia_inexistente"):
            _inserir(
                conexao,
                "oportunidade_fit_criterio",
                criterio | {"evidence_id": "ev-do-b"},
                "INSERT",
            )
        _inserir(
            conexao,
            "oportunidade_fit_criterio",
            criterio | {"evidence_id": "ev-agenda"},
            "INSERT",
        )


@pytest.mark.parametrize("pragmas", [True, False])
def test_issue_315_claim_de_outro_alvo_e_recusado(banco, pragmas):
    with sql_direto(banco.pasta, pragmas=pragmas) as conexao:
        _abrir_analise(conexao, alvo_id="empresa-vizinha")
        with pytest.raises(sqlite3.IntegrityError, match="referencia_inexistente"):
            _inserir(
                conexao,
                "oportunidade_claim",
                {
                    "workspace_id": WS_A,
                    "oportunidade_id": "op-sql",
                    "claim_id": "claim-agenda",
                    "papel": "sinal",
                    "marca": SHA,
                    "citado": 0,
                },
                "INSERT",
            )


@pytest.mark.parametrize("pragmas", [True, False])
@pytest.mark.parametrize(
    "tabela",
    [
        "oportunidade_fit",
        "oportunidade_proposicao",
        "oportunidade_contraindicacao",
        "briefing_versao",
    ],
)
def test_issue_315_parte_sem_a_analise_e_recusada(cheio, tabela, pragmas):
    with sql_direto(cheio.pasta, pragmas=pragmas) as conexao:
        linha = _linhas(conexao, tabela)[0] | {"oportunidade_id": "op-ausente"}
        with pytest.raises(sqlite3.IntegrityError, match="referencia_inexistente"):
            _inserir(conexao, tabela, linha, "INSERT")


@pytest.mark.parametrize("pragmas", [True, False])
def test_issue_315_contraindicacao_so_cita_claim_que_a_sustenta(banco, pragmas):
    base = {"workspace_id": WS_A, "oportunidade_id": "op-sql"}
    with sql_direto(banco.pasta, pragmas=pragmas) as conexao:
        _abrir_analise(conexao)
        descricao = base | {"posicao": 0, "descricao": "Já resolvido."}
        _inserir(conexao, "oportunidade_contraindicacao", descricao, "INSERT")
        for claim_id, papel in (
            ("claim-agenda", "sinal"),
            ("claim-telefone", "contraindicacao"),
        ):
            claim = {"claim_id": claim_id, "papel": papel, "marca": SHA, "citado": 1}
            _inserir(conexao, "oportunidade_claim", base | claim, "INSERT")
        citacao = base | {"posicao": 0, "claim_id": "claim-agenda"}
        with pytest.raises(sqlite3.IntegrityError, match="referencia_inexistente"):
            _inserir(conexao, "oportunidade_contraindicacao_claim", citacao, "INSERT")
        # Par oposto: o Claim que pesa contra a oferta entra.
        citacao["claim_id"] = "claim-telefone"
        _inserir(conexao, "oportunidade_contraindicacao_claim", citacao, "INSERT")


@pytest.mark.parametrize("pragmas", [True, False])
def test_issue_315_analise_incompleta_nao_entra_em_vigor(banco, pragmas):
    vigencia = {
        "workspace_id": WS_A,
        "sequencia": 1,
        "oportunidade_id": "op-sql",
        "em": AGORA,
    }
    with sql_direto(banco.pasta, pragmas=pragmas) as conexao:
        _abrir_analise(conexao)
        with pytest.raises(sqlite3.IntegrityError, match="referencia_inexistente"):
            _inserir(conexao, "oportunidade_vigencia", vigencia, "INSERT")


@pytest.mark.parametrize(
    ("estado", "nota"),
    [
        ("pontuado", None),
        ("pontuado", 11),
        ("proibido", None),
        # O 5 entrou na escala (#584), mas o proibido continua sendo só o 0.
        ("proibido", 5),
        ("sem_dados", 0),
    ],
)
def test_issue_315_fit_fora_da_escala_e_recusado_pelo_banco(banco, estado, nota):
    with sql_direto(banco.pasta, pragmas=True) as conexao:
        _abrir_analise(conexao)
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            _inserir(
                conexao,
                "oportunidade_fit",
                {
                    "workspace_id": WS_A,
                    "oportunidade_id": "op-sql",
                    "estado": estado,
                    "nota": nota,
                    "chave_do_fit": SHA,
                    "codigo": "calculado",
                },
                "INSERT",
            )


@pytest.mark.parametrize(
    ("codigo", "aceito"),
    [
        ("codigo_novo_9", True),
        ("Texto livre", False),
        ("é", False),
        ("codigo\0Texto livre", False),
    ],
)
def test_issue_315_banco_confere_a_forma_do_codigo(banco, codigo, aceito):
    linha = {
        "workspace_id": WS_A,
        "oportunidade_id": "op-sql",
        "codigo": codigo,
        "condicoes": "[]",
    }
    with sql_direto(banco.pasta, pragmas=True) as conexao:
        _abrir_analise(conexao)
        if aceito:
            _inserir(conexao, "oportunidade_proposicao", linha, "INSERT")
        else:
            with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
                _inserir(conexao, "oportunidade_proposicao", linha, "INSERT")


def test_issue_315_adaptador_recusa_linhas_fora_do_contrato(cheio):
    arm = cheio.arm.oportunidades
    linhas = arm.obter_analise(WS_A, "op-1")
    nova = {
        t: [linha | {"oportunidade_id": "op-2"} for linha in lista]
        for t, lista in linhas.items()
    }
    nova["oportunidade"][0]["chave_da_ia"] = OUTRA_IA
    a_mais = {**nova, "oportunidade_fit": [nova["oportunidade_fit"][0] | {"x": 1}]}
    misturada = {**nova, "oportunidade_fit": linhas["oportunidade_fit"]}
    sem_tabela = {t: v for t, v in nova.items() if t != "oportunidade_claim"}
    antes = _tudo(cheio.arm.tx)
    for ruim in (a_mais, misturada, sem_tabela, {**nova, "oportunidade": []}):
        with pytest.raises(ErroPersistencia):
            arm.gravar_analise(WS_A, ruim, AGORA)
        assert _tudo(cheio.arm.tx) == antes
    with pytest.raises(ErroPersistencia):
        arm.inserir_versao(WS_A, "op-1", 3, {"autor": "P"})


# ------------------------------------------------------------------ backup
def test_issue_315_backup_e_restauracao_preservam_as_analises(cheio, tmp_path):
    cheio.gravar(proposicao=SEM_PROPOSTA, chave_da_ia=OUTRA_IA)
    antes, analises = (
        _tudo(cheio.arm.tx),
        cheio.servico.historico(WS_A, cheio.alvo(), "oferta-1"),
    )
    arquivo, destino = tmp_path / "b.tar.gz", tmp_path / "restaurada"
    assert cli.main(["backup", str(cheio.pasta.parent), str(arquivo)]) == 0
    assert cli.main(["restaurar", str(arquivo), str(destino)]) == 0
    restaurado = Banco(destino / "banco")
    try:
        assert _tudo(restaurado.arm.tx) == antes
        lidas = restaurado.servico.historico(WS_A, cheio.alvo(), "oferta-1")
        assert lidas == analises
        assert len(lidas) == 2
    finally:
        restaurado.arm.fechar()
