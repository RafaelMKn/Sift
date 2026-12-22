"""Persistência SQLite de claims, evidências, vínculos e revisões (#217, migração 0007).

O que só o SQLite oferece: o banco como última barreira (chaves estrangeiras, domínios fechados,
fonte restrita sem payload, só de acréscimo), a atomicidade na transação e a concorrência entre
processos. O contrato comum aos dois armazenamentos está em
`test_evidencias_contrato_armazenamento.py`. Só dados sintéticos (L-001).
"""

import re
import sqlite3

import pytest
from evidencias_sinteticas import (
    ALVO,
    TEL_1,
    TEL_2,
    TRECHO_TEL_1,
    URL,
    WS_A,
    WS_B,
)
from evidencias_sqlite_suporte import (
    AGORA,
    abrir_backend,
    revisar_em_processos,
    servico_sobre,
)

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.erros import (
    ErroPersistencia,
    ReferenciaInexistente,
)
from raio_x.evidencias import Dimensao, Natureza, TipoEvidencia
from raio_x.evidencias.tipos import Metodo, Veredito

SHA = "b" * 64
TABELAS = ("claim", "claim_evidence", "claim_evidence_ref", "claim_revision")
CLAIM = {
    "alvo_tipo": ALVO.tipo,
    "alvo_id": ALVO.id,
    "campo": "telefone",
    "valor": TEL_1,
    "dimensao": "comercial",
    "natureza": "fato",
}


def _evidencia(**mudancas):
    return {
        "snapshot_id": "snap-1",
        "observation_id": None,
        "url_origem": URL,
        "coletada_em": AGORA,
        "tipo": "observado",
        "trecho": TRECHO_TEL_1,
        "trecho_sha256": SHA,
        "restrita": False,
    } | mudancas


def _ref(**mudancas):
    return {
        "relevancia": "sustenta",
        "metodo": "campo",
        "valor_evidenciado": TEL_1,
        "valor_sha256": SHA,
    } | mudancas


def _revisao(**mudancas):
    return {
        "revisor": "revisora-1",
        "motivo": "Número trocado",
        "valor_corrigido": TEL_2,
        "revisado_em": AGORA,
    } | mudancas


@pytest.fixture
def b(tmp_path):
    backend = abrir_backend("sqlite", tmp_path)
    yield backend
    backend.fechar()


@pytest.fixture
def arm(b):
    return b._abertos[0]


def _contagens(arm) -> dict[str, int]:
    return {
        t: arm.tx.execute(f"SELECT count(*) FROM {t}").fetchone()[0]  # noqa: S608 — nomes fixos.
        for t in TABELAS
    }


def _tudo_de(arm, *tabelas: str) -> str:
    """Todas as linhas das tabelas, em texto, para procurar o que não pode estar lá."""
    return "\n".join(
        repr(linha)
        for t in tabelas
        for linha in arm.tx.execute(f"SELECT * FROM {t}")  # noqa: S608 — nomes fixos.
    )


# ---------------------------------------------------------------------- fonte restrita (L-103)
def test_fonte_restrita_nao_persiste_trecho_nem_valor_extraido_so_referencia_e_hash(
    b, arm
):
    servico, _ = servico_sobre(arm.evidencias, b.observacoes)
    claim = servico.registrar_claim(
        WS_A, alvo=ALVO, campo="telefone", valor=TEL_2,
        dimensao="comercial", natureza="fato",
    ).entidade  # fmt: skip
    ev = servico.registrar_evidencia(
        WS_A,
        snapshot_id="snap-restrito",
        trecho=TRECHO_TEL_1,
        url_origem=URL,
        tipo="observado",
        observation_id="obs-tel-restrito",
    ).entidade
    servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    linha = arm.tx.execute(
        "SELECT trecho, trecho_sha256, restrita, snapshot_id, observation_id"
        " FROM claim_evidence WHERE evidence_id = ?",
        (ev.evidence_id,),
    ).fetchone()
    assert linha[0] is None
    assert (len(linha[1]), linha[2], linha[3], linha[4]) == (
        64,
        1,
        "snap-restrito",
        "obs-tel-restrito",
    )
    ref = arm.tx.execute(
        "SELECT valor_evidenciado, valor_sha256 FROM claim_evidence_ref"
    ).fetchone()
    assert ref[0] is None and len(ref[1]) == 64
    guardado = _tudo_de(arm, "claim_evidence", "claim_evidence_ref")
    # Nem o trecho, nem o valor que a observação extraiu da fonte restrita, em tabela alguma daqui.
    assert TRECHO_TEL_1 not in guardado
    assert TEL_1 not in guardado


def test_o_banco_recusa_trecho_em_evidencia_restrita_e_valor_em_vinculo_restrito(arm):
    arm.evidencias.inserir_claim(WS_A, "c1", CLAIM, AGORA)
    with pytest.raises(ErroPersistencia):
        arm.evidencias.inserir_evidencia(
            WS_A,
            "e-ruim",
            _evidencia(snapshot_id="snap-restrito", restrita=True),
            AGORA,
        )
    with pytest.raises(ErroPersistencia):  # livre sem trecho também não vale
        arm.evidencias.inserir_evidencia(WS_A, "e-ruim", _evidencia(trecho=None), AGORA)
    arm.evidencias.inserir_evidencia(
        WS_A,
        "e-restrita",
        _evidencia(snapshot_id="snap-restrito", trecho=None, restrita=True),
        AGORA,
    )
    with pytest.raises(ErroPersistencia):
        arm.evidencias.inserir_ref(WS_A, "c1", "e-restrita", _ref(), AGORA)
    assert arm.evidencias.inserir_ref(
        WS_A, "c1", "e-restrita", _ref(valor_evidenciado=None), AGORA
    )
    assert arm.evidencias.obter_evidencia(WS_A, "e-ruim") is None
    assert [r["valor_evidenciado"] for r in arm.evidencias.listar_refs(WS_A, "c1")] == [
        None
    ]


# ---------------------------------------------------------------------- referência falha fechado
def test_referencia_inexistente_falha_fechado_e_nao_grava_nada(arm):
    arm.evidencias.inserir_claim(WS_A, "c1", CLAIM, AGORA)
    arm.evidencias.inserir_evidencia(WS_A, "e1", _evidencia(), AGORA)
    antes = _contagens(arm)
    recusas = [
        lambda: arm.evidencias.inserir_evidencia(
            WS_A, "e2", _evidencia(snapshot_id="snap-nao-existe"), AGORA
        ),
        lambda: arm.evidencias.inserir_evidencia(
            WS_A,
            "e2",
            _evidencia(snapshot_id="snap-1", observation_id="obs-nao-existe"),
            AGORA,
        ),
        lambda: arm.evidencias.inserir_evidencia(  # a observação é de outro Snapshot
            WS_A,
            "e2",
            _evidencia(snapshot_id="snap-1", observation_id="obs-tel-restrito"),
            AGORA,
        ),
        lambda: arm.evidencias.inserir_ref(WS_A, "nao-existe", "e1", _ref(), AGORA),
        lambda: arm.evidencias.inserir_ref(WS_A, "c1", "nao-existe", _ref(), AGORA),
        lambda: arm.evidencias.inserir_revisao(WS_A, "nao-existe", 2, _revisao()),
        # Claim e Evidence existem, mas em outro Workspace.
        lambda: arm.evidencias.inserir_ref(WS_B, "c1", "e1", _ref(), AGORA),
        lambda: arm.evidencias.inserir_revisao(WS_B, "c1", 2, _revisao()),
    ]
    for recusa in recusas:
        with pytest.raises(ReferenciaInexistente):
            recusa()
    assert _contagens(arm) == antes


def test_falha_no_meio_da_transacao_desfaz_tudo_sem_gravacao_parcial(arm):
    antes = _contagens(arm)
    with pytest.raises(ReferenciaInexistente), arm.transacao_unica():
        arm.evidencias.inserir_claim(WS_A, "c1", CLAIM, AGORA)
        arm.evidencias.inserir_evidencia(WS_A, "e1", _evidencia(), AGORA)
        arm.evidencias.inserir_ref(WS_A, "c1", "e1", _ref(), AGORA)
        arm.evidencias.inserir_evidencia(
            WS_A, "e2", _evidencia(snapshot_id="snap-nao-existe"), AGORA
        )
    assert _contagens(arm) == antes
    assert arm.evidencias.obter_claim(WS_A, "c1") is None
    # A mesma sequência, sem o erro, confirma tudo junto.
    with arm.transacao_unica():
        arm.evidencias.inserir_claim(WS_A, "c1", CLAIM, AGORA)
        arm.evidencias.inserir_evidencia(WS_A, "e1", _evidencia(), AGORA)
        arm.evidencias.inserir_ref(WS_A, "c1", "e1", _ref(), AGORA)
    assert _contagens(arm) == {
        "claim": 1,
        "claim_evidence": 1,
        "claim_evidence_ref": 1,
        "claim_revision": 0,
    }


# ---------------------------------------------------------------------- só de acréscimo
@pytest.mark.parametrize(
    ("tabela", "coluna"),
    [
        ("claim", "valor"),
        ("claim_evidence", "url_origem"),
        ("claim_evidence_ref", "relevancia"),
        ("claim_revision", "motivo"),
    ],
)
def test_nenhuma_tabela_muda_nem_apaga_linha(arm, tabela, coluna):
    e = arm.evidencias
    e.inserir_claim(WS_A, "c1", CLAIM, AGORA)
    e.inserir_evidencia(WS_A, "e1", _evidencia(), AGORA)
    e.inserir_ref(WS_A, "c1", "e1", _ref(), AGORA)
    e.inserir_revisao(WS_A, "c1", 2, _revisao())
    antes = _tudo_de(arm, tabela)
    for sql in (
        f"UPDATE {tabela} SET {coluna} = {coluna} || 'x'",  # noqa: S608 — nomes fixos.
        f"DELETE FROM {tabela}",  # noqa: S608
    ):
        with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
            arm.tx.execute(sql)
    assert _tudo_de(arm, tabela) == antes


def test_revisao_nao_altera_claim_snapshot_nem_observacao(b, arm):
    servico, _ = servico_sobre(arm.evidencias, b.observacoes)
    claim = servico.registrar_claim(
        WS_A, alvo=ALVO, campo="telefone", valor=TEL_1,
        dimensao="comercial", natureza="fato",
    ).entidade  # fmt: skip
    antes = (
        _tudo_de(arm, "claim", "snapshot", "field_observation", "source_occurrence"),
        arm.snap.execute("SELECT workspace_id, sha256, dados FROM conteudo").fetchall(),
    )
    servico.registrar_revisao(
        WS_A,
        claim.claim_id,
        revisor="r1",
        motivo="Número trocado",
        valor_corrigido=TEL_2,
    )
    assert antes == (
        _tudo_de(arm, "claim", "snapshot", "field_observation", "source_occurrence"),
        arm.snap.execute("SELECT workspace_id, sha256, dados FROM conteudo").fetchall(),
    )
    assert _contagens(arm)["claim_revision"] == 1


# ---------------------------------------------------------------------- domínios e linhas do contrato
def _valores_do_check(arm, tabela: str, coluna: str) -> set[str]:
    sql = arm.tx.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (tabela,)
    ).fetchone()[0]
    achado = re.search(rf"{coluna} IN \(([^)]*)\)", sql)
    assert achado, f"{tabela}.{coluna} sem CHECK de domínio"
    return set(re.findall(r"'([a-z_]+)'", achado.group(1)))


@pytest.mark.parametrize(
    ("tabela", "coluna", "enum"),
    [
        ("claim", "dimensao", Dimensao),
        ("claim", "natureza", Natureza),
        ("claim_evidence", "tipo", TipoEvidencia),
        ("claim_evidence_ref", "relevancia", Veredito),
        ("claim_evidence_ref", "metodo", Metodo),
    ],
)
def test_check_de_dominio_bate_com_o_enum_do_contrato(arm, tabela, coluna, enum):
    assert _valores_do_check(arm, tabela, coluna) == {m.value for m in enum}


def test_o_estado_do_claim_nao_e_coluna_porque_e_derivado(arm):
    colunas = {r[1] for t in TABELAS for r in arm.tx.execute(f"PRAGMA table_info({t})")}  # noqa: S608
    assert "estado" not in colunas


@pytest.mark.parametrize(
    "dados",
    [
        CLAIM | {"natureza": "opiniao"},
        CLAIM | {"dimensao": "financeiro"},
        CLAIM | {"alvo_tipo": "lead"},
        CLAIM | {"valor": ""},
        CLAIM | {"campo": "c" * 201},
        CLAIM | {"valor": "v" * 2001},
    ],
)
def test_o_banco_recusa_claim_fora_do_dominio(arm, dados):
    with pytest.raises(ErroPersistencia):
        arm.evidencias.inserir_claim(WS_A, "c1", dados, AGORA)
    assert _contagens(arm)["claim"] == 0


@pytest.mark.parametrize(
    "dados",
    [
        _evidencia(tipo="inferido"),
        _evidencia(trecho_sha256="curto"),
        _evidencia(trecho_sha256="G" * 64),
        _evidencia(trecho=""),
        _evidencia(url_origem=""),
    ],
)
def test_o_banco_recusa_evidencia_fora_do_dominio(arm, dados):
    with pytest.raises(ErroPersistencia):
        arm.evidencias.inserir_evidencia(WS_A, "e1", dados, AGORA)
    assert _contagens(arm)["claim_evidence"] == 0


@pytest.mark.parametrize(
    "dados",
    [
        _ref(relevancia="talvez"),
        _ref(metodo="adivinhacao"),
        _ref(valor_evidenciado=TEL_1, valor_sha256=None),
        _ref(valor_sha256="curto"),
    ],
)
def test_o_banco_recusa_vinculo_fora_do_dominio(arm, dados):
    arm.evidencias.inserir_claim(WS_A, "c1", CLAIM, AGORA)
    arm.evidencias.inserir_evidencia(WS_A, "e1", _evidencia(), AGORA)
    with pytest.raises(ErroPersistencia):
        arm.evidencias.inserir_ref(WS_A, "c1", "e1", dados, AGORA)
    assert _contagens(arm)["claim_evidence_ref"] == 0


@pytest.mark.parametrize("versao", [0, 1, -3])
def test_a_versao_1_e_o_proprio_claim_e_nao_se_grava_como_revisao(arm, versao):
    arm.evidencias.inserir_claim(WS_A, "c1", CLAIM, AGORA)
    with pytest.raises(ErroPersistencia):
        arm.evidencias.inserir_revisao(WS_A, "c1", versao, _revisao())


@pytest.mark.parametrize(
    "dados",
    [
        {k: v for k, v in CLAIM.items() if k != "valor"},  # falta campo
        CLAIM | {"extra": "x"},  # campo a mais
    ],
)
def test_linha_com_campos_diferentes_do_contrato_e_recusada_sem_gravar(arm, dados):
    with pytest.raises(ErroPersistencia):
        arm.evidencias.inserir_claim(WS_A, "c1", dados, AGORA)
    assert _contagens(arm)["claim"] == 0


@pytest.mark.parametrize("restrita", [1, 0, "sim", None])
def test_restrita_precisa_ser_booleano(arm, restrita):
    with pytest.raises(ErroPersistencia):
        arm.evidencias.inserir_evidencia(
            WS_A, "e1", _evidencia(restrita=restrita), AGORA
        )
    assert _contagens(arm)["claim_evidence"] == 0


def test_mensagem_de_erro_nao_repete_o_valor_recebido(arm):
    segredo = "valor-sintetico-que-nao-pode-vazar"
    with pytest.raises(ErroPersistencia) as erro:
        arm.evidencias.inserir_claim(WS_A, "c1", CLAIM | {"natureza": segredo}, AGORA)
    assert segredo not in str(erro.value)
    assert str(arm.caminho_transacional) not in str(erro.value)


# ---------------------------------------------------------------------- persistência entre aberturas
def test_o_que_foi_gravado_sobrevive_a_reabrir_o_banco(b, arm):
    e = arm.evidencias
    e.inserir_claim(WS_A, "c1", CLAIM, AGORA)
    e.inserir_evidencia(WS_A, "e1", _evidencia(), AGORA)
    e.inserir_ref(WS_A, "c1", "e1", _ref(), AGORA)
    e.inserir_revisao(WS_A, "c1", 2, _revisao())
    outra = b.abrir_conexao()
    try:
        o = outra.armazenamento
        assert o.obter_claim(WS_A, "c1")["valor"] == TEL_1
        assert o.obter_evidencia(WS_A, "e1")["trecho"] == TRECHO_TEL_1
        assert [r["evidence_id"] for r in o.listar_refs(WS_A, "c1")] == ["e1"]
        assert [r["versao"] for r in o.listar_revisoes(WS_A, "c1")] == [2]
    finally:
        outra.fechar()


# ---------------------------------------------------------------------- processos de verdade
def test_dois_processos_gravando_a_mesma_versao_confirmam_um_so(b, arm):
    arm.evidencias.inserir_claim(WS_A, "claim-1", CLAIM, AGORA)
    resultados = revisar_em_processos(b.pasta, WS_A, 2)
    assert sorted(r[1] for r in resultados) == [False, True]
    reaberto = ArmazenamentoSqlite.abrir(b.pasta)
    try:
        revisoes = reaberto.evidencias.listar_revisoes(WS_A, "claim-1")
    finally:
        reaberto.fechar()
    assert len(revisoes) == 1
    assert revisoes[0]["valor_corrigido"] in ("valor-0", "valor-1")
    assert [r[0] for r in resultados if r[1]] == [
        int(revisoes[0]["valor_corrigido"][-1])
    ]
