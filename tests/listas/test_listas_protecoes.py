"""Proteções da 0014 que faltavam em teste (#331, ressalvas do PR #436)."""

import sqlite3

import pytest
from listas_gravadas_suporte import (
    INICIO,
    TELEFONE,
    WS_A,
    WS_B,
    chave,
    sql_cru,
)

from raio_x.listas import MotivoDoBloqueio, TipoDeBloqueio

AGORA = INICIO.isoformat()


@pytest.fixture
def cheio(banco):
    banco.incluir()
    banco.listas.registrar_entrega(WS_A, chave())
    banco.listas.bloquear(
        WS_A,
        TipoDeBloqueio.TELEFONE,
        TELEFONE,
        MotivoDoBloqueio.RECLAMACAO,
        autor="Pessoa",
    )
    for ws, unidade in ((WS_A, "unidade-a"), (WS_B, "unidade-b")):
        banco.arm.tx.execute(
            "INSERT INTO establishment (workspace_id, establishment_id, company_id, criado_em)"
            " VALUES (?, ?, ?, ?)",
            (ws, unidade, f"empresa-1-{ws}", AGORA),
        )
    return banco


def _linha(conexao, tabela):
    cursor = conexao.execute(f"SELECT * FROM {tabela} LIMIT 1")  # noqa: S608 — nome fixo.
    return dict(zip([c[0] for c in cursor.description], cursor.fetchone(), strict=True))


def _trocas(tabela, unidade):
    if tabela == "contact_block":
        return {"bloqueio_id": "novo", "tipo": "establishment", "valor": unidade}
    troca = {"alvo_tipo": "establishment", "alvo_id": unidade}
    if tabela == "list_membership":
        troca |= {"membership_id": "novo", "escopo": "outro"}
    return troca


def _inserir(conexao, tabela, unidade):
    linha = _linha(conexao, tabela) | _trocas(tabela, unidade)
    conexao.execute(
        f"INSERT INTO {tabela} ({', '.join(linha)})"  # noqa: S608 — nomes fixos.
        f" VALUES ({', '.join('?' * len(linha))})",
        tuple(linha.values()),
    )


@pytest.mark.parametrize("pragmas", [True, False])
@pytest.mark.parametrize(
    "tabela", ["list_membership", "delivery_history", "contact_block"]
)
def test_establishment_de_outro_workspace_e_recusada(cheio, tabela, pragmas):
    with sql_cru(cheio.pasta, pragmas=pragmas) as conexao:
        with pytest.raises(sqlite3.IntegrityError, match="alvo_inexistente"):
            _inserir(conexao, tabela, "unidade-b")
        _inserir(conexao, tabela, "unidade-a")


@pytest.mark.parametrize("pragmas", [True, False])
@pytest.mark.parametrize(
    "troca", ["motivo = 'contato_errado'", f"workspace_id = '{WS_B}'"]
)
def test_desfazer_nao_troca_o_motivo_nem_o_workspace(cheio, troca, pragmas):
    with sql_cru(cheio.pasta, pragmas=pragmas) as conexao:
        antes = _linha(conexao, "contact_block")
        with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
            conexao.execute(
                "UPDATE contact_block SET desfeito_em = ?, desfeito_por = 'x',"  # noqa: S608
                f" {troca}",
                (AGORA,),
            )
        assert _linha(conexao, "contact_block") == antes


def test_a_busca_do_bloqueio_ativo_confere_o_tipo(banco):
    banco.empresa(WS_A, "example.com")
    da_empresa = banco.listas.bloquear(
        WS_A,
        TipoDeBloqueio.COMPANY,
        "example.com",
        MotivoDoBloqueio.RECLAMACAO,
        autor="Pessoa",
    )
    do_dominio = banco.listas.bloquear(
        WS_A,
        TipoDeBloqueio.DOMINIO,
        "example.com",
        MotivoDoBloqueio.RECLAMACAO,
        autor="Pessoa",
    )

    assert do_dominio.tipo is TipoDeBloqueio.DOMINIO
    assert do_dominio.bloqueio_id != da_empresa.bloqueio_id
    assert banco.arm.listas.obter_bloqueio_ativo(WS_A, "email", "example.com") is None
