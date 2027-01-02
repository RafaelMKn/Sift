"""Migração 0013 (#319): esquema, histórico contra SQL direto, isolamento e backup."""

import re
import shutil
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from checks_da_0022 import com_os_checks_da_0022
from gatilhos_da_0020 import sem_os_trocados
from qualificacao_gravada_suporte import (
    EMAIL,
    OFERTA,
    TABELAS,
    TELEFONE,
    VIZINHA,
    WS_A,
    WS_B,
    Banco,
    politica,
    sql_direto,
)

from raio_x import cli
from raio_x.db import sqlite as sqlite_db
from raio_x.erros import ErroPersistencia
from raio_x.qualificacao import (
    ESCALA_DO_FIT,
    CodigoDoGate,
    Dado,
    Estado,
    Gate,
    Resultado,
)

PASTA = sqlite_db.PASTA_MIGRACOES / "transacional"
ARQUIVO = PASTA / "0013_qualificacao.sql"
SHA = "d" * 64
AGORA = "2026-01-15T12:00:00+00:00"
AMBOS = pytest.mark.parametrize("pragmas", [True, False])


@pytest.fixture
def cheio(banco):
    """Uma qualificação `actionable`, com linha em cada tabela da 0013."""
    banco.qualificar()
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
    conexao: sqlite3.Connection,
    tabela: str,
    linha: dict[str, object],
    verbo: str = "INSERT",
) -> None:
    conexao.execute(
        f"{verbo} INTO {tabela} ({', '.join(linha)}) VALUES ({', '.join('?' * len(linha))})",  # noqa: S608
        tuple(linha.values()),
    )


def _recusa(motivo: str, conexao: sqlite3.Connection, *insercao: Any) -> None:
    with pytest.raises(sqlite3.IntegrityError, match=motivo):
        _inserir(conexao, *insercao)


# ------------------------------------------------------------------ esquema
def _anterior(tmp_path: Path, ultima: str) -> Path:
    """A pasta de migrações como era quando a `ultima` era a mais nova."""
    pasta = tmp_path / f"ate-{ultima}"
    pasta.mkdir()
    for arquivo in PASTA.glob("*.sql"):
        if arquivo.name[:4] <= ultima:
            shutil.copyfile(arquivo, pasta / arquivo.name)
    return pasta


@pytest.mark.parametrize(
    ("ultima", "faltam"),
    [
        (
            "0010",
            [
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
            ],
        ),
        (
            "0012",
            [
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
            ],
        ),
    ],
)
def test_issue_319_banco_anterior_chega_ao_esquema_do_banco_novo(
    tmp_path, ultima, faltam
):
    antigo = sqlite3.connect(":memory:", isolation_level=None)
    novo = sqlite3.connect(":memory:", isolation_level=None)
    sqlite_db.aplicar_migracoes(antigo, _anterior(tmp_path, ultima))
    antigo.execute(
        "INSERT INTO company (workspace_id, company_id, nome, criado_em) VALUES (?, 'c', 'N', 'x')",
        (WS_A,),
    )
    antes = set(antigo.iterdump())
    assert sqlite_db.aplicar_migracoes(antigo, PASTA) == faltam
    sqlite_db.aplicar_migracoes(novo, PASTA)
    assert _esquema(antigo) == _esquema(novo)
    assert com_os_checks_da_0022(sem_os_trocados(antes)) <= set(antigo.iterdump())
    assert antigo.execute("PRAGMA foreign_key_check").fetchall() == []
    assert sqlite_db.aplicar_migracoes(antigo, PASTA) == []


def test_issue_319_falha_no_meio_da_0013_desfaz_tudo(tmp_path):
    pasta = _anterior(tmp_path, "0012")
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
    ("tabela", "trecho", "membros"),
    [
        ("gate_result", r"gate IN \(([^)]*)\)", {g.value for g in Gate}),
        ("gate_result", r"resultado IN \(([^)]*)\)", {r.value for r in Resultado}),
        # `stale` é calculado na leitura.
        (
            "qualification",
            r"estado IN \(([^)]*)\)",
            {e.value for e in Estado} - {"stale"},
        ),
        # O limiar 0 liberaria o Fit proibido.
        (
            "qualification_policy",
            r"limiar_de_fit IN \(([^)]*)\)",
            {str(n) for n in ESCALA_DO_FIT[1:]},
        ),
    ],
)
def test_issue_319_dominios_fechados_do_banco_sao_os_das_regras(
    tabela, trecho, membros
):
    # Vale o texto do banco migrado: a 0022 (#584) troca o `CHECK` do limiar.
    conexao = sqlite3.connect(":memory:", isolation_level=None)
    sqlite_db.aplicar_migracoes(conexao, PASTA)
    (texto,) = conexao.execute(
        "SELECT sql FROM sqlite_master WHERE name = ?", (tabela,)
    ).fetchone()
    achado = re.search(trecho, texto)
    assert achado is not None
    assert set(re.findall(r"[a-z_0-9]+", achado[1])) == membros


def test_issue_319_todo_codigo_das_regras_cabe_no_banco(banco):
    with sql_direto(banco.pasta, pragmas=False) as conexao:
        for codigo in CodigoDoGate:
            resultado = {"atendido": "passou", "bloqueado": "bloqueado"}
            _inserir(
                conexao,
                "gate_result",
                _gate("fit", f"g-{codigo}", resultado.get(codigo, "falhou"), codigo)
                | {"qualification_id": f"q-{codigo}"},
            )


# ------------------------------------------------------------------ histórico contra SQL direto
@AMBOS
@pytest.mark.parametrize("tabela", TABELAS)
def test_issue_319_sql_direto_nao_altera_nem_apaga_o_historico(cheio, tabela, pragmas):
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
            _recusa("registro_imutavel", conexao, tabela, linha, verbo)
        assert _tudo(conexao) == antes


@AMBOS
@pytest.mark.parametrize(
    ("tabela", "troca"),
    [
        # Id novo e a mesma chave única: o REPLACE apagaria a linha antiga.
        ("qualification", {"qualification_id": "q-outra"}),
        ("gate_result", {"gate_result_id": "g-outro"}),
        # A qualificação fechada não ganha parte.
        ("gate_result_claim", {"claim_id": f"{VIZINHA.id}-agenda"}),
        ("gate_result_evidencia", {"evidence_id": "ev-cadastro"}),
        # A ordem não tem buraco nem linha no meio.
        ("qualification_vigencia", {"sequencia": 3}),
        ("icp_ativacao", {"sequencia": 3}),
        ("qualification_policy_ativacao", {"sequencia": 3}),
    ],
)
def test_issue_319_linha_que_mudaria_o_historico_e_recusada(
    cheio, tabela, troca, pragmas
):
    with sql_direto(cheio.pasta, pragmas=pragmas) as conexao:
        antes = _tudo(conexao)
        _recusa(
            "registro_imutavel",
            conexao,
            tabela,
            antes[tabela][0] | troca,
            "INSERT OR REPLACE",
        )
        assert _tudo(conexao) == antes


# ------------------------------------------------------------------ `actionable` por SQL direto
def _gate(gate: str, id_: str, resultado: str, codigo: str) -> dict[str, object]:
    return {
        "workspace_id": WS_A,
        "gate_result_id": id_,
        "qualification_id": "q-sql",
        "gate": gate,
        "resultado": resultado,
        "codigo": codigo,
    }


def _qualificacao(**troca: object) -> dict[str, object]:
    return {
        "workspace_id": WS_A,
        "qualification_id": "q-sql",
        "alvo_tipo": "company",
        "alvo_id": f"empresa-{WS_A}",
        "oferta_id": OFERTA,
        "icp_id": "icp-1",
        "icp_versao": 1,
        "policy_id": "politica-1",
        "policy_versao": 1,
        "chave_da_entrada": SHA,
        "estado": "actionable",
        "criada_em": AGORA,
        "valida_ate": AGORA,
        "conteudo_sha256": SHA,
    } | troca


def _abrir(
    conexao: sqlite3.Connection,
    resultados: dict[str, tuple[str, str]] | None = None,
    sem: tuple[str, ...] = (),
    sem_referencia: tuple[str, ...] = ("bloqueios",),
) -> None:
    """Grava os gates de `q-sql`, sem fechar; todos passam, fora as trocas."""
    for gate in (g.value for g in Gate if g.value not in sem):
        resultado, codigo = (resultados or {}).get(gate, ("passou", "atendido"))
        _inserir(conexao, "gate_result", _gate(gate, f"g-{gate}", resultado, codigo))
        if gate not in sem_referencia:
            _inserir(
                conexao,
                "gate_result_claim",
                {
                    "workspace_id": WS_A,
                    "gate_result_id": f"g-{gate}",
                    "claim_id": f"empresa-{WS_A}-agenda",
                    "marca": SHA,
                },
            )


RESULTADOS = {
    "falhou": "nao_atendido",
    "desconhecido": "sem_dado",
    "bloqueado": "bloqueado",
}
ESTADO_DO_RESULTADO = {
    "falhou": "ineligible",
    "desconhecido": "pending",
    "bloqueado": "blocked",
}


@AMBOS
@pytest.mark.parametrize("gate", [g.value for g in Gate])
def test_issue_319_actionable_com_menos_de_oito_passou_e_recusada(banco, gate, pragmas):
    with sql_direto(banco.pasta, pragmas=pragmas) as conexao:
        conexao.execute("BEGIN")
        _abrir(conexao, sem=(gate,))
        _recusa("gates_incoerentes", conexao, "qualification", _qualificacao())
        conexao.execute("ROLLBACK")
        for resultado, codigo in RESULTADOS.items():
            conexao.execute("BEGIN")
            _abrir(conexao, {gate: (resultado, codigo)})
            _recusa("gates_incoerentes", conexao, "qualification", _qualificacao())
            # Par oposto: o estado que esses gates dão.
            certo = _qualificacao(estado=ESTADO_DO_RESULTADO[resultado])
            _inserir(conexao, "qualification", certo)
            conexao.execute("ROLLBACK")


@AMBOS
def test_issue_319_oito_passou_so_dao_actionable(banco, pragmas):
    with sql_direto(banco.pasta, pragmas=pragmas) as conexao:
        conexao.execute("BEGIN")
        _abrir(conexao)
        for estado in ("pending", "ineligible", "blocked"):
            _recusa(
                "gates_incoerentes",
                conexao,
                "qualification",
                _qualificacao(estado=estado),
            )
        _inserir(conexao, "qualification", _qualificacao())
        conexao.execute("COMMIT")


@AMBOS
@pytest.mark.parametrize("gate", [g.value for g in Gate if g is not Gate.BLOQUEIOS])
def test_issue_319_passou_sem_referencia_e_recusado(banco, gate, pragmas):
    with sql_direto(banco.pasta, pragmas=pragmas) as conexao:
        conexao.execute("BEGIN")
        _abrir(conexao, sem_referencia=("bloqueios", gate))
        _recusa("gates_incoerentes", conexao, "qualification", _qualificacao())
        # Par oposto: com uma Evidence no lugar do Claim, fecha.
        evidencia = {
            "workspace_id": WS_A,
            "gate_result_id": f"g-{gate}",
            "evidence_id": "ev-agenda",
            "marca": SHA,
        }
        _inserir(conexao, "gate_result_evidencia", evidencia)
        _inserir(conexao, "qualification", _qualificacao())


def test_issue_319_gates_sem_a_qualificacao_nao_sao_confirmados(banco):
    with sql_direto(banco.pasta, pragmas=True) as conexao:
        conexao.execute("BEGIN")
        _abrir(conexao)
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            conexao.execute("COMMIT")
        conexao.execute("ROLLBACK")
        assert _linhas(conexao, "gate_result") == []


@pytest.mark.parametrize(
    ("resultado", "codigo"),
    [
        ("passou", "bloqueado"),
        ("passou", "sem_dado"),
        ("falhou", "atendido"),
        ("desconhecido", "bloqueado"),
        ("bloqueado", "nao_atendido"),
        ("falhou", "Texto livre"),
        ("falhou", ""),
    ],
)
def test_issue_319_par_de_resultado_e_codigo_errado_e_recusado(
    banco, resultado, codigo
):
    with sql_direto(banco.pasta, pragmas=True) as conexao:
        linha = _gate("contato", "g-1", resultado, codigo)
        _recusa("CHECK", conexao, "gate_result", linha)


# ------------------------------------------------------------------ alvo e referências de outro Workspace
@pytest.fixture
def so_no_b(banco):
    """ICP, política, alvo, Claim e Evidence que só existem no Workspace B."""
    with sql_direto(banco.pasta, pragmas=True) as conexao:
        for tabela, coluna, id_, novo in (
            ("company", "company_id", VIZINHA.id, "empresa-do-b"),
            ("claim", "claim_id", f"{VIZINHA.id}-agenda", "claim-do-b"),
            ("claim_evidence", "evidence_id", "ev-agenda", "ev-do-b"),
        ):
            (linha,) = (
                x
                for x in _linhas(conexao, tabela)
                if (x["workspace_id"], x[coluna]) == (WS_B, id_)
            )
            _inserir(conexao, tabela, linha | {coluna: novo})
        for tabela, coluna in (
            ("icp", "icp_id"),
            ("qualification_policy", "policy_id"),
        ):
            linha = next(
                x for x in _linhas(conexao, tabela) if x["workspace_id"] == WS_B
            )
            _inserir(conexao, tabela, linha | {coluna: "do-b"})
    return banco


@AMBOS
@pytest.mark.parametrize(
    ("troca", "motivo"),
    [
        ({"alvo_id": "empresa-do-b"}, "alvo_inexistente"),
        ({"alvo_tipo": "establishment"}, "alvo_inexistente"),
        ({"icp_id": "do-b"}, "referencia_inexistente"),
        ({"icp_versao": 2}, "referencia_inexistente"),
        ({"policy_id": "do-b"}, "referencia_inexistente"),
        ({"policy_versao": 2}, "referencia_inexistente"),
    ],
)
def test_issue_319_alvo_icp_e_politica_de_outro_workspace_sao_recusados(
    so_no_b, troca, motivo, pragmas
):
    with sql_direto(so_no_b.pasta, pragmas=pragmas) as conexao:
        conexao.execute("BEGIN")
        _abrir(conexao)
        _recusa(motivo, conexao, "qualification", _qualificacao(**troca))
        # Par oposto: os mesmos gates, com o que é do Workspace.
        _inserir(conexao, "qualification", _qualificacao())


@AMBOS
def test_issue_319_claim_e_evidence_de_outro_workspace_sao_recusados(so_no_b, pragmas):
    base = {"workspace_id": WS_A, "gate_result_id": "g-contato", "marca": SHA}
    with sql_direto(so_no_b.pasta, pragmas=pragmas) as conexao:
        conexao.execute("BEGIN")
        _abrir(conexao, sem_referencia=("bloqueios", "contato"))
        for tabela, linha in (
            ("gate_result_claim", base | {"claim_id": "claim-do-b"}),
            ("gate_result_evidencia", base | {"evidence_id": "ev-do-b"}),
            (
                "gate_result_evidencia",
                base | {"evidence_id": "ev-agenda", "gate_result_id": "g-ausente"},
            ),
        ):
            _recusa("referencia_inexistente", conexao, tabela, linha)
        _inserir(conexao, "gate_result_evidencia", base | {"evidence_id": "ev-agenda"})
        _inserir(conexao, "qualification", _qualificacao())


@AMBOS
def test_issue_319_claim_de_outro_alvo_e_recusado(banco, pragmas):
    with sql_direto(banco.pasta, pragmas=pragmas) as conexao:
        conexao.execute("BEGIN")
        _abrir(conexao)
        vizinha = _qualificacao(alvo_id=VIZINHA.id)
        _recusa("referencia_inexistente", conexao, "qualification", vizinha)


@AMBOS
@pytest.mark.parametrize(
    ("tabela", "troca"),
    [
        ("icp_ativacao", {"sequencia": 2, "icp_id": "do-b"}),
        ("qualification_policy_ativacao", {"sequencia": 2, "policy_id": "do-b"}),
        ("qualification_vigencia", {"sequencia": 2, "qualification_id": "q-ausente"}),
        ("qualification_execucao", {"qualification_id": "q-ausente"}),
        ("qualification_execucao", {"investigation_run_id": "run-ausente"}),
    ],
)
def test_issue_319_registro_que_aponta_para_fora_do_workspace_e_recusado(
    so_no_b, tabela, troca, pragmas
):
    so_no_b.qualificar()
    with sql_direto(so_no_b.pasta, pragmas=pragmas) as conexao:
        linha = next(x for x in _linhas(conexao, tabela) if x["workspace_id"] == WS_A)
        _recusa("referencia_inexistente", conexao, tabela, linha | troca)


# ------------------------------------------------------------------ forma das linhas
@pytest.mark.parametrize(
    "troca",
    [
        {"alvo_id": None},
        {"valida_ate": None},
        {"valida_ate": "2026-01-15T11:59:59+00:00"},
        {"valida_ate": "2026-01-16"},
        {"criada_em": "2026-01-15T12:00:00"},
        {"criada_em": "2026-01-15T09:00:00-03:00"},
        {"estado": "stale"},
        {"chave_da_entrada": "x"},
        {"conteudo_sha256": SHA.upper()},
    ],
)
def test_issue_319_qualificacao_fora_do_contrato_e_recusada(banco, troca):
    with sql_direto(banco.pasta, pragmas=True) as conexao:
        conexao.execute("BEGIN")
        _abrir(conexao)
        with pytest.raises(sqlite3.IntegrityError):
            _inserir(conexao, "qualification", _qualificacao(**troca))
        _inserir(conexao, "qualification", _qualificacao())


@pytest.mark.parametrize(
    ("troca", "motivo"),
    [
        ({"obrigatorios": "[]"}, "CHECK"),
        ({"obrigatorios": "texto"}, "CHECK|malformed"),
        ({"obrigatorios": '{"a": "b"}'}, "CHECK"),
        ({"obrigatorios": "[1]"}, "criterio_invalido"),
        ({"obrigatorios": '["a", "a"]'}, "criterio_invalido"),
        ({"obrigatorios": '[" "]'}, "criterio_invalido"),
        ({"opcionais": '["a"]'}, "criterio_invalido"),
        ({"versao": 0}, "CHECK"),
        ({"versao": 1.5}, "CHECK"),
    ],
)
def test_issue_319_icp_fora_do_contrato_e_recusado(banco, troca, motivo):
    icp = {
        "workspace_id": WS_A,
        "icp_id": "icp-sql",
        "versao": 1,
        "obrigatorios": '["a"]',
        "impeditivos": "[]",
        "opcionais": "[]",
        "criado_em": AGORA,
    }
    with sql_direto(banco.pasta, pragmas=True) as conexao:
        with pytest.raises(sqlite3.Error, match=motivo):
            _inserir(conexao, "icp", icp | troca)
        _inserir(conexao, "icp", icp)


@pytest.mark.parametrize("limiar", [0, 11, 2.5, None])
def test_issue_319_limiar_fora_da_escala_e_recusado_pelo_banco(banco, limiar):
    linha = {
        "workspace_id": WS_A,
        "policy_id": "politica-sql",
        "versao": 1,
        "limiar_de_fit": limiar,
        "criado_em": AGORA,
    }
    with sql_direto(banco.pasta, pragmas=True) as conexao:
        with pytest.raises(sqlite3.IntegrityError):
            _inserir(conexao, "qualification_policy", linha)
        _inserir(conexao, "qualification_policy", linha | {"limiar_de_fit": 1})


# ------------------------------------------------------------------ contato
def test_issue_319_o_contato_usado_no_gate_nao_esta_em_nenhuma_tabela(cheio):
    """O valor fica no Claim; o gate guarda o id e o hash."""
    procurados = (TELEFONE, EMAIL, re.sub(r"[^0-9]", "", TELEFONE), "5555")

    def achados(linhas: object) -> list[str]:
        return [p for p in procurados if p in repr(linhas)]

    conexao = cheio.arm.tx
    citados = {x["claim_id"] for x in _linhas(conexao, "gate_result_claim")}
    assert {f"{cheio.alvo().id}-{c}" for c in ("telefone", "email")} <= citados
    assert achados(_tudo(conexao)) == []
    # Par oposto: a mesma busca acha o contato onde ele mora.
    assert achados(_linhas(conexao, "claim")) == [TELEFONE, EMAIL, "5555"]


# ------------------------------------------------------------------ contrato do adaptador
def test_issue_319_adaptador_recusa_linhas_fora_do_contrato(cheio):
    arm = cheio.arm.qualificacoes
    linhas = arm.obter_qualificacao(WS_A, "q-1")
    assert linhas is not None

    def nova(**troca: object) -> dict[str, list[dict[str, object]]]:
        """As mesmas linhas com ids novos e outra chave."""
        refeitas = {
            tabela: [
                {
                    c: f"{v}-2" if c in ("gate_result_id", "qualification_id") else v
                    for c, v in linha.items()
                }
                for linha in lista
            ]
            for tabela, lista in linhas.items()
        }
        refeitas["qualification"][0]["chave_da_entrada"] = SHA
        return refeitas | troca

    base = nova()
    gates, claims = base["gate_result"], base["gate_result_claim"]
    ruins = [
        nova(gate_result=[gates[0] | {"x": 1}, *gates[1:]]),
        nova(gate_result=[gates[0] | {"qualification_id": "q-9"}, *gates[1:]]),
        nova(gate_result=[gates[0] | {"workspace_id": WS_B}, *gates[1:]]),
        nova(gate_result=gates[1:]),
        nova(gate_result_claim=linhas["gate_result_claim"]),
        nova(gate_result_claim=[claims[0] | {"marca": None}, *claims[1:]]),
        nova(qualification=[]),
        nova(qualification=base["qualification"] * 2),
        {t: v for t, v in base.items() if t != "gate_result_evidencia"},
        nova(outra=[]),
    ]
    antes = _tudo(cheio.arm.tx)
    for ruim in ruins:
        with pytest.raises(ErroPersistencia):
            arm.gravar_qualificacao(WS_A, ruim, investigation_run_id="run-1", em=AGORA)
        assert _tudo(cheio.arm.tx) == antes
    with pytest.raises(ErroPersistencia):
        arm.inserir_versao(WS_A, "icp", "icp-1", 3, {"criado_em": AGORA})
    # Par oposto: as linhas inteiras entram.
    assert arm.gravar_qualificacao(
        WS_A, base, investigation_run_id="run-1", em=AGORA
    ) == ("q-1-2", True)


# ------------------------------------------------------------------ backup
def test_issue_319_backup_e_restauracao_preservam_as_linhas(cheio, tmp_path):
    cheio.qualificar(cheio.entrada(contato=Dado(OFERTA, None)), "run-3")
    cheio.ativar(WS_A, politica(versao=2))
    s = cheio.servico
    antes = _tudo(cheio.arm.tx)
    lidas = s.historico(WS_A, cheio.alvo(), OFERTA)
    arquivo, destino = tmp_path / "b.tar.gz", tmp_path / "restaurada"
    assert cli.main(["backup", str(cheio.pasta.parent), str(arquivo)]) == 0
    assert cli.main(["restaurar", str(arquivo), str(destino)]) == 0
    restaurado = Banco(destino / "banco")
    try:
        r = restaurado.servico
        assert _tudo(restaurado.arm.tx) == antes
        assert r.historico(WS_A, cheio.alvo(), OFERTA) == lidas
        assert len(lidas) == 2
        assert r.politica_ativa(WS_A) == politica(versao=2)
        assert r.ativacoes_da_politica(WS_A) == s.ativacoes_da_politica(WS_A)
    finally:
        restaurado.arm.fechar()
