"""Contrato de `ArmazenamentoEvidencias` sobre os DOIS armazenamentos (#217, critério 1).

O mesmo conjunto roda na memória (`ArmazenamentoEmMemoria`) e no SQLite (`EvidenciasSqlite`), na
porta (linhas) e pelo `ServicoEvidencias`. A concorrência usa conexões distintas ao mesmo dado
(threads com barreira, sem `sleep`; no SQLite, outra abertura do arquivo): de duas gravações da
mesma chave, uma confirma e a outra devolve `False`, e toda confirmação fica guardada (L-105).
Só dados sintéticos (L-001).
"""

import threading
from datetime import timedelta

import pytest
from evidencias_sinteticas import (
    ALVO,
    CAMPO_UNICO,
    OUTRO_ALVO,
    PRAZO,
    TEL_1,
    TEL_2,
    TRECHO_TEL_1,
    TRECHO_TEL_2,
    URL,
    WS_A,
    WS_B,
)
from evidencias_sqlite_suporte import (
    AGORA,
    AlinhaLeituras,
    abrir_backend,
    depois,
    servico_sobre,
)

from raio_x.db.sqlite_exclusao import concluir, desfazer, registrar
from raio_x.erros import ConflitoDeIdentidade, ReferenciaInexistente
from raio_x.evidencias import EstadoClaim

pytestmark = pytest.mark.contrato

CLAIM = {
    "alvo_tipo": ALVO.tipo,
    "alvo_id": ALVO.id,
    "campo": "telefone",
    "valor": TEL_1,
    "dimensao": "comercial",
    "natureza": "fato",
}
SHA = "a" * 64


def _evidencia(**mudancas):
    return {
        "snapshot_id": "snap-1",
        "observation_id": None,
        "url_origem": URL,
        "coletada_em": "2026-01-15T12:00:00+00:00",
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


@pytest.fixture(params=["memoria", "sqlite"])
def backend(request, tmp_path):
    b = abrir_backend(request.param, tmp_path)
    yield b
    b.fechar()


@pytest.fixture
def arm(backend):
    return backend.armazenamento


def _ao_mesmo_tempo(tarefas):
    """Roda cada tarefa numa thread, todas largando juntas; devolve os resultados na ordem."""
    barreira = threading.Barrier(len(tarefas))
    resultados = [None] * len(tarefas)

    def rodar(n, tarefa):
        barreira.wait(timeout=30)
        try:
            resultados[n] = tarefa()
        except BaseException as erro:  # noqa: BLE001 — a thread devolve o erro ao teste.
            resultados[n] = erro

    threads = [
        threading.Thread(target=rodar, args=(n, t)) for n, t in enumerate(tarefas)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    return resultados


# ---------------------------------------------------------------------- Claim
def test_claim_gravado_volta_igual_e_a_repeticao_nao_sobrescreve(arm):
    assert arm.inserir_claim(WS_A, "c1", CLAIM, AGORA) is True
    outro = CLAIM | {"valor": "(11) 5555-0999", "natureza": "hipotese"}
    assert arm.inserir_claim(WS_A, "c1", outro, "2027-01-01T00:00:00+00:00") is False
    assert arm.obter_claim(WS_A, "c1") == {
        "workspace_id": WS_A,
        "claim_id": "c1",
        **CLAIM,
        "criado_em": AGORA,
    }


def test_claim_de_outro_workspace_nao_existe_e_o_mesmo_id_convive(arm):
    arm.inserir_claim(WS_A, "c1", CLAIM, AGORA)
    assert arm.obter_claim(WS_B, "c1") is None
    assert arm.listar_claims_do_alvo(WS_B, ALVO.tipo, ALVO.id) == []
    assert arm.inserir_claim(WS_B, "c1", CLAIM | {"valor": TEL_2}, AGORA) is True
    assert arm.obter_claim(WS_A, "c1")["valor"] == TEL_1
    assert arm.obter_claim(WS_B, "c1")["valor"] == TEL_2


def test_claims_do_alvo_vem_na_ordem_de_criacao_e_so_do_alvo(arm):
    for cid in ("c3", "c1", "c2"):
        arm.inserir_claim(WS_A, cid, CLAIM, AGORA)
    arm.inserir_claim(WS_A, "c9", CLAIM | {"alvo_id": OUTRO_ALVO.id}, AGORA)
    assert [
        c["claim_id"] for c in arm.listar_claims_do_alvo(WS_A, ALVO.tipo, ALVO.id)
    ] == [
        "c3",
        "c1",
        "c2",
    ]


def test_linha_devolvida_e_copia_e_mexer_nela_nao_altera_o_guardado(arm):
    arm.inserir_claim(WS_A, "c1", CLAIM, AGORA)
    linha = arm.obter_claim(WS_A, "c1")
    linha["valor"] = "alterado"
    assert arm.obter_claim(WS_A, "c1")["valor"] == TEL_1


# ---------------------------------------------------------------------- Evidence
def test_evidencia_volta_igual_inclusive_a_restrita_como_bool(arm):
    assert arm.inserir_evidencia(WS_A, "e1", _evidencia(), AGORA) is True
    assert arm.obter_evidencia(WS_A, "e1") == {
        "workspace_id": WS_A,
        "evidence_id": "e1",
        **_evidencia(),
        "criado_em": AGORA,
    }
    assert arm.obter_evidencia(WS_A, "e1")["restrita"] is False


def test_evidencia_restrita_guarda_o_hash_e_nao_o_trecho(arm):
    dados = _evidencia(snapshot_id="snap-restrito", trecho=None, restrita=True)
    assert arm.inserir_evidencia(WS_A, "e1", dados, AGORA) is True
    linha = arm.obter_evidencia(WS_A, "e1")
    assert (linha["trecho"], linha["trecho_sha256"], linha["restrita"]) == (
        None,
        SHA,
        True,
    )


def test_evidencia_repetida_nao_sobrescreve_e_outro_workspace_nao_enxerga(arm):
    arm.inserir_evidencia(WS_A, "e1", _evidencia(), AGORA)
    assert arm.inserir_evidencia(WS_A, "e1", _evidencia(trecho="outro"), AGORA) is False
    assert arm.obter_evidencia(WS_A, "e1")["trecho"] == TRECHO_TEL_1
    assert arm.obter_evidencia(WS_B, "e1") is None


# ---------------------------------------------------------------------- EvidenceRef
def test_refs_na_ordem_do_vinculo_sem_sobrescrever_e_isoladas_por_workspace(arm):
    arm.inserir_claim(WS_A, "c1", CLAIM, AGORA)
    for eid in ("e2", "e1"):
        arm.inserir_evidencia(WS_A, eid, _evidencia(), AGORA)
        assert arm.inserir_ref(WS_A, "c1", eid, _ref(), AGORA) is True
    assert (
        arm.inserir_ref(WS_A, "c1", "e1", _ref(relevancia="nao_sustenta"), AGORA)
        is False
    )
    refs = arm.listar_refs(WS_A, "c1")
    assert [(r["evidence_id"], r["relevancia"]) for r in refs] == [
        ("e2", "sustenta"),
        ("e1", "sustenta"),
    ]
    assert refs[0] == {
        "workspace_id": WS_A,
        "claim_id": "c1",
        "evidence_id": "e2",
        **_ref(),
        "criado_em": AGORA,
    }
    assert arm.listar_refs(WS_B, "c1") == []


def test_a_mesma_evidencia_liga_a_dois_claims(arm):
    arm.inserir_evidencia(WS_A, "e1", _evidencia(), AGORA)
    for cid in ("c1", "c2"):
        arm.inserir_claim(WS_A, cid, CLAIM, AGORA)
        assert arm.inserir_ref(WS_A, cid, "e1", _ref(), AGORA) is True
    assert [r["claim_id"] for r in arm.listar_refs(WS_A, "c1")] == ["c1"]
    assert [r["claim_id"] for r in arm.listar_refs(WS_A, "c2")] == ["c2"]


# ---------------------------------------------------------------------- Revisao
def test_revisoes_so_acrescentam_e_vem_por_versao_crescente(arm):
    arm.inserir_claim(WS_A, "c1", CLAIM, AGORA)
    assert (
        arm.inserir_revisao(WS_A, "c1", 3, _revisao(valor_corrigido="terceira")) is True
    )
    assert arm.inserir_revisao(WS_A, "c1", 2, _revisao()) is True
    assert (
        arm.inserir_revisao(WS_A, "c1", 2, _revisao(valor_corrigido="outra")) is False
    )
    revisoes = arm.listar_revisoes(WS_A, "c1")
    assert [(r["versao"], r["valor_corrigido"]) for r in revisoes] == [
        (2, TEL_2),
        (3, "terceira"),
    ]
    assert revisoes[0] == {
        "workspace_id": WS_A,
        "claim_id": "c1",
        "versao": 2,
        **_revisao(),
    }
    assert arm.listar_revisoes(WS_B, "c1") == []


# ---------------------------------------------------------------------- concorrência (L-105)
def _disputar(backend, disputa):
    """Duas threads, cada uma com a sua conexão, largam juntas na mesma `disputa(conexao, n)`."""

    def tarefa(n):
        def rodar():
            conexao = backend.abrir_conexao()
            try:
                return disputa(conexao, n)
            finally:
                conexao.fechar()

        return rodar

    return _ao_mesmo_tempo([tarefa(0), tarefa(1)])


@pytest.mark.parametrize("rodada", range(3))
def test_gravacao_concorrente_da_mesma_chave_confirma_uma_so_em_cada_tabela(
    backend, rodada
):
    arm = backend.armazenamento
    arm.inserir_claim(WS_A, "base", CLAIM, AGORA)
    arm.inserir_evidencia(WS_A, f"e{rodada}", _evidencia(), AGORA)
    chave = f"k{rodada}"
    disputas = {
        "claim": lambda c, n: c.armazenamento.inserir_claim(
            WS_A, chave, CLAIM | {"valor": f"v{n}"}, AGORA
        ),
        "evidencia": lambda c, n: c.armazenamento.inserir_evidencia(
            WS_A, chave, _evidencia(trecho=f"t{n}"), AGORA
        ),
        "ref": lambda c, n: c.armazenamento.inserir_ref(
            WS_A, "base", f"e{rodada}", _ref(valor_evidenciado=f"v{n}"), AGORA
        ),
        "revisao": lambda c, n: c.armazenamento.inserir_revisao(
            WS_A, "base", 2, _revisao(valor_corrigido=f"v{n}")
        ),
    }
    for nome, disputa in disputas.items():  # uma tabela por vez, chaves novas
        r = _disputar(backend, disputa)
        assert sorted(r, key=str) == [False, True], nome
    # Cada confirmação ficou guardada, e a perdedora não sobrescreveu.
    assert arm.obter_claim(WS_A, chave)["valor"] in ("v0", "v1")
    assert arm.obter_evidencia(WS_A, chave)["trecho"] in ("t0", "t1")
    assert [r["valor_evidenciado"] for r in arm.listar_refs(WS_A, "base")] in (
        ["v0"],
        ["v1"],
    )
    assert len(arm.listar_revisoes(WS_A, "base")) == 1


def test_revisao_concorrente_pelo_servico_confirma_uma_e_recusa_a_outra(backend):
    servico, _ = servico_sobre(backend.armazenamento, backend.observacoes)
    claim = servico.registrar_claim(
        WS_A,
        alvo=ALVO,
        campo="telefone",
        valor=TEL_1,
        dimensao="comercial",
        natureza="fato",
    ).entidade
    barreira = threading.Barrier(
        2
    )  # as duas leem as revisões antes de qualquer gravação

    def revisar(conexao, n):
        s, _ = servico_sobre(
            AlinhaLeituras(conexao.armazenamento, barreira),
            conexao.observacoes,
            prefixo=f"p{n}",
        )
        return s.registrar_revisao(
            WS_A,
            claim.claim_id,
            revisor="revisora-1",
            motivo="Correção concorrente",
            valor_corrigido=f"valor-{n}",
        )

    r = _disputar(backend, revisar)
    confirmadas = [x for x in r if not isinstance(x, BaseException)]
    perdedoras = [x for x in r if isinstance(x, BaseException)]
    assert len(confirmadas) == 1
    assert [type(x) for x in perdedoras] == [ConflitoDeIdentidade]
    historico = servico.historico(WS_A, claim.claim_id)
    assert [(v.versao, v.valor) for v in historico] == [
        (1, TEL_1),
        (2, confirmadas[0].valor_corrigido),
    ]


# ---------------------------------------------------------------------- pelo serviço
def _cenario(backend, campo="telefone"):
    servico, relogio = servico_sobre(backend.armazenamento, backend.observacoes)
    claim = servico.registrar_claim(
        WS_A,
        alvo=ALVO,
        campo=campo,
        valor=TEL_1,
        dimensao="comercial",
        natureza="fato",
    ).entidade
    return servico, relogio, claim


def test_estados_pelo_servico_observado_conflitante_e_desatualizado(backend):
    # Campo de valor único: `telefone` aceita vários valores e não conflita (#264).
    servico, relogio, claim = _cenario(backend, CAMPO_UNICO)
    ev1 = servico.registrar_evidencia(
        WS_A,
        snapshot_id="snap-1",
        trecho=TRECHO_TEL_1,
        url_origem=URL,
        tipo="observado",
        observation_id="obs-unico-1",
    ).entidade
    assert servico.situacao(WS_A, claim.claim_id, prazo=PRAZO).estado is (
        EstadoClaim.DESCONHECIDO
    )
    servico.vincular(WS_A, claim.claim_id, ev1.evidence_id)
    assert servico.situacao(WS_A, claim.claim_id, prazo=PRAZO).estado is (
        EstadoClaim.OBSERVADO
    )
    ev2 = servico.registrar_evidencia(
        WS_A,
        snapshot_id="snap-1",
        trecho=TRECHO_TEL_2,
        url_origem=URL,
        tipo="observado",
        observation_id="obs-unico-2",
    ).entidade
    servico.vincular(WS_A, claim.claim_id, ev2.evidence_id)
    situacao = servico.situacao(WS_A, claim.claim_id, prazo=PRAZO)
    assert situacao.estado is EstadoClaim.CONFLITANTE
    assert [e.ref.evidence_id for e in situacao.evidencias] == [
        ev1.evidence_id,
        ev2.evidence_id,
    ]
    depois(relogio, days=60)
    # O conflito continua acima do frescor; sem ele, só a primeira evidência envelhece.
    assert servico.situacao(WS_A, claim.claim_id, prazo=PRAZO).estado is (
        EstadoClaim.CONFLITANTE
    )


def test_estado_desatualizado_e_restrito_pelo_servico(backend):
    servico, relogio, claim = _cenario(backend)
    livre = servico.registrar_evidencia(
        WS_A,
        snapshot_id="snap-1",
        trecho=TRECHO_TEL_1,
        url_origem=URL,
        tipo="observado",
    ).entidade
    servico.vincular(WS_A, claim.claim_id, livre.evidence_id)
    depois(relogio, days=31)
    assert servico.situacao(WS_A, claim.claim_id, prazo=PRAZO).estado is (
        EstadoClaim.DESATUALIZADO
    )
    outro = servico.registrar_claim(
        WS_A,
        alvo=OUTRO_ALVO,
        campo="telefone",
        valor=TEL_1,
        dimensao="comercial",
        natureza="fato",
    ).entidade
    restrita = servico.registrar_evidencia(
        WS_A,
        snapshot_id="snap-restrito",
        trecho=TRECHO_TEL_1,
        url_origem=URL,
        tipo="observado",
        observation_id="obs-tel-restrito",
    ).entidade
    assert (restrita.restrita, restrita.trecho) == (True, None)
    servico.vincular(WS_A, outro.claim_id, restrita.evidence_id)
    situacao = servico.situacao(WS_A, outro.claim_id, prazo=timedelta(days=3650))
    assert situacao.estado is EstadoClaim.RESTRITO
    assert situacao.evidencias[0].ref.valor_evidenciado is None


def test_historico_pelo_servico_tem_versoes_e_o_original_nao_muda(backend):
    servico, relogio, claim = _cenario(backend)
    depois(relogio, hours=1)
    servico.registrar_revisao(
        WS_A,
        claim.claim_id,
        revisor="r1",
        motivo="Número trocado",
        valor_corrigido=TEL_2,
    )
    depois(relogio, hours=1)
    servico.registrar_revisao(
        WS_A,
        claim.claim_id,
        revisor="r2",
        motivo="Voltou",
        valor_corrigido=TEL_1 + " r2",
    )
    historico = servico.historico(WS_A, claim.claim_id)
    assert [(v.versao, v.valor, v.revisor) for v in historico] == [
        (1, TEL_1, None),
        (2, TEL_2, "r1"),
        (3, TEL_1 + " r2", "r2"),
    ]
    assert servico.obter_claim(WS_A, claim.claim_id).valor == TEL_1
    assert servico.valor_vigente(WS_A, claim.claim_id) == TEL_1 + " r2"


def test_outro_workspace_nao_ve_claim_evidencia_nem_historico_pelo_servico(backend):
    servico, _, claim = _cenario(backend)
    ev = servico.registrar_evidencia(
        WS_A,
        snapshot_id="snap-1",
        trecho=TRECHO_TEL_1,
        url_origem=URL,
        tipo="observado",
    ).entidade
    assert servico.obter_claim(WS_B, claim.claim_id) is None
    assert servico.obter_evidencia(WS_B, ev.evidence_id) is None
    for chamada in (
        lambda: servico.historico(WS_B, claim.claim_id),
        lambda: servico.situacao(WS_B, claim.claim_id, prazo=PRAZO),
        lambda: servico.vincular(WS_B, claim.claim_id, ev.evidence_id),
    ):
        with pytest.raises(ReferenciaInexistente):
            chamada()


def test_referencia_a_snapshot_ou_observacao_inexistente_falha_sem_gravar(backend):
    servico, _, claim = _cenario(backend)
    for extra in (
        {"snapshot_id": "snap-nao-existe"},
        {"observation_id": "obs-nao-existe"},
        {"observation_id": "obs-tel-restrito"},  # existe, mas é de outro Snapshot
    ):
        argumentos = {
            "snapshot_id": "snap-1",
            "trecho": TRECHO_TEL_1,
            "url_origem": URL,
            "tipo": "observado",
        } | extra
        with pytest.raises(ReferenciaInexistente):
            servico.registrar_evidencia(WS_A, **argumentos)
    assert servico.evidencias_do_claim(WS_A, claim.claim_id) == ()


# ---------------------------------------------------------------- exclusão de contato (#539)
def test_539_alvos_apagados_sao_os_em_vigor_do_workspace(backend):
    arm = backend.armazenamento
    alvo, outro = ("company", "emp-apagada"), ("establishment", "est-apagado")

    def excluir(ws, chave):
        if backend.pasta is None:
            arm.alvos_apagados.add((ws, *chave))
        else:
            tx = backend._abertos[0].tx
            registrar(tx, ws, chave, "pessoa-1", AGORA)
            concluir(tx, ws, AGORA)

    def liberar(ws, chave):
        if backend.pasta is None:
            arm.alvos_apagados.discard((ws, *chave))
        else:
            assert desfazer(backend._abertos[0].tx, ws, chave, "pessoa-1", AGORA) == 1

    assert arm.listar_alvos_apagados(WS_A) == frozenset()

    excluir(WS_A, alvo)
    excluir(WS_B, outro)

    assert arm.listar_alvos_apagados(WS_A) == {alvo}
    assert arm.listar_alvos_apagados(WS_B) == {outro}

    liberar(WS_A, alvo)

    assert arm.listar_alvos_apagados(WS_A) == frozenset()
    assert arm.listar_alvos_apagados(WS_B) == {outro}


def test_477_chave_do_alvo_nasce_uma_vez_por_workspace_e_alvo(backend):
    arm = backend.armazenamento

    chave = arm.chave_do_alvo(WS_A, "company", "emp-com-chave")

    assert len(chave) == 32
    assert arm.chave_do_alvo(WS_A, "company", "emp-com-chave") == chave
    assert arm.chave_do_alvo(WS_A, "company", "emp-sem-relacao") != chave
    assert arm.chave_do_alvo(WS_A, "establishment", "emp-com-chave") != chave
    assert arm.chave_do_alvo(WS_B, "company", "emp-com-chave") != chave
    outra = backend.abrir_conexao()
    assert outra.armazenamento.chave_do_alvo(WS_A, "company", "emp-com-chave") == chave
    outra.fechar()
