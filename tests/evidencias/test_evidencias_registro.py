"""Evidence: validação literal que falha fechado, isolamento por Workspace e fonte restrita (#200)."""

import hashlib

import pytest
from evidencias_sinteticas import (
    ALVO,
    PAGINA,
    PRAZO,
    TEL_1,
    TEL_2,
    TEL_RESTRITO,
    TRECHO_HORARIO,
    TRECHO_TEL_1,
    TRECHO_TEL_2,
    URL,
    WS_A,
    WS_B,
    ArmazenamentoEspiao,
    claim_telefone,
    evidencia,
    montar,
)

from raio_x.erros import ReferenciaInexistente, RegistroImutavel
from raio_x.evidencias import (
    ConteudoDivergente,
    EvidenciaInvalida,
    TipoEvidencia,
    TrechoNaoEncontrado,
)


def test_evidence_guarda_o_trecho_literal_com_a_coleta_do_snapshot():
    c = montar()
    e = evidencia(c)
    assert e.trecho == TRECHO_TEL_1
    assert e.snapshot_id == "snap-1"
    assert e.url_origem == URL
    assert e.tipo is TipoEvidencia.OBSERVADO
    assert e.coletada_em == "2026-01-15T12:00:00+00:00"
    assert e.restrita is False
    assert c.servico.obter_evidencia(WS_A, e.evidence_id) == e


def test_trecho_normalizado_pela_validacao_literal_tambem_vale():
    c = montar()
    e = evidencia(c, trecho="TELEFONE   comercial:\n(11) 5555-0101")
    assert e.trecho == "TELEFONE   comercial:\n(11) 5555-0101"


@pytest.mark.parametrize(
    "trecho",
    [
        "Telefone comercial: (11) 5555-9999",  # parecido, ausente
        "Texto que nunca esteve na página",
        "Entrega",  # presente, mas abaixo do mínimo de 8 caracteres
        "Brasil",
        "         ",
        "",
    ],
)
def test_trecho_ausente_ou_curto_falha_fechado_e_nada_e_gravado(trecho):
    c = montar()
    with pytest.raises(EvidenciaInvalida) as erro:
        evidencia(c, trecho=trecho)
    assert trecho.strip() == "" or isinstance(erro.value, TrechoNaoEncontrado)
    if trecho.strip():
        assert trecho not in str(erro.value)
    assert c.armazenamento.obter_evidencia(WS_A, "id0001") is None


def test_trecho_de_sete_caracteres_e_recusado_e_o_de_oito_passa():
    c = montar()
    with pytest.raises(TrechoNaoEncontrado):
        evidencia(c, trecho="até 5 d")  # 7 caracteres, presente na página
    assert evidencia(c, trecho="até 5 di").trecho == "até 5 di"  # 8 caracteres


def test_snapshot_inexistente_falha_fechado():
    c = montar()
    with pytest.raises(ReferenciaInexistente) as erro:
        evidencia(c, snapshot_id="snap-que-nao-existe")
    assert "snap-que-nao-existe" not in str(erro.value)


def test_snapshot_de_outro_workspace_falha_fechado():
    c = montar()
    c.observacoes.adicionar_snapshot(WS_B, "snap-so-do-b")
    with pytest.raises(ReferenciaInexistente) as erro:
        evidencia(c, WS_A, snapshot_id="snap-so-do-b")
    assert "snap-so-do-b" not in str(erro.value)
    assert evidencia(c, WS_B, snapshot_id="snap-so-do-b").workspace_id == WS_B


def test_armazenamento_que_ignora_o_workspace_ainda_e_recusado():
    """A linha de outro Workspace, devolvida por um armazenamento descuidado, não vale."""
    c = montar()
    c.observacoes.snapshots[(WS_A, "snap-b")] = c.observacoes.snapshots[
        (WS_B, "snap-1")
    ]
    c.observacoes.snapshots[(WS_A, "snap-b")] = {
        **c.observacoes.snapshots[(WS_A, "snap-b")],
        "workspace_id": WS_B,
    }
    with pytest.raises(ReferenciaInexistente):
        evidencia(c, snapshot_id="snap-b")


def test_observacao_inexistente_de_outro_workspace_ou_de_outro_snapshot_falha_fechado():
    c = montar()
    c.observacoes.adicionar_observacao(WS_B, "obs-so-do-b", "snap-1", "telefone", TEL_1)
    for observation_id in ("obs-nao-existe", "obs-so-do-b", "obs-tel-restrito"):
        with pytest.raises(ReferenciaInexistente) as erro:
            evidencia(c, observation_id=observation_id)
        assert observation_id not in str(erro.value)


def test_conteudo_que_nao_confere_com_o_sha256_falha_fechado():
    c = montar()
    sha = c.observacoes.snapshots[(WS_A, "snap-1")]["sha256"]
    c.observacoes.conteudos[(WS_A, sha)] = PAGINA + b"<!-- adulterado -->"
    with pytest.raises(ConteudoDivergente):
        evidencia(c)


def test_conteudo_ausente_falha_fechado():
    c = montar()
    sha = c.observacoes.snapshots[(WS_A, "snap-1")]["sha256"]
    del c.observacoes.conteudos[(WS_A, sha)]
    with pytest.raises(ReferenciaInexistente):
        evidencia(c)


@pytest.mark.parametrize(
    "extra",
    [
        {"tipo": "inventado"},
        {"tipo": None},
        {"tipo": 1},
        {"url_origem": ""},
        {"url_origem": "x" * 3000},
        {"url_origem": None},
    ],
)
def test_entrada_invalida_falha_antes_de_gravar(extra):
    c = montar()
    with pytest.raises(EvidenciaInvalida):
        evidencia(c, **extra)


def test_o_mesmo_evidence_id_e_idempotente_e_nao_reescreve_outro_conteudo():
    c = montar()
    primeira = c.servico.registrar_evidencia(
        WS_A,
        snapshot_id="snap-1",
        trecho=TRECHO_TEL_1,
        url_origem=URL,
        tipo="observado",
        evidence_id="ev-fixo",
    )
    repetida = c.servico.registrar_evidencia(
        WS_A,
        snapshot_id="snap-1",
        trecho=TRECHO_TEL_1,
        url_origem=URL,
        tipo="observado",
        evidence_id="ev-fixo",
    )
    assert (primeira.criada, repetida.criada) == (True, False)
    assert repetida.entidade == primeira.entidade
    with pytest.raises(RegistroImutavel):
        c.servico.registrar_evidencia(
            WS_A,
            snapshot_id="snap-1",
            trecho=TRECHO_HORARIO,
            url_origem=URL,
            tipo="observado",
            evidence_id="ev-fixo",
        )
    assert c.servico.obter_evidencia(WS_A, "ev-fixo") == primeira.entidade


def test_a_mesma_chave_em_dois_workspaces_nao_colide():
    c = montar()
    for ws in (WS_A, WS_B):
        c.servico.registrar_evidencia(
            ws,
            snapshot_id="snap-1",
            trecho=TRECHO_TEL_1,
            url_origem=URL,
            tipo="observado",
            evidence_id="ev-fixo",
        )
    assert c.servico.obter_evidencia(WS_A, "ev-fixo").workspace_id == WS_A
    assert c.servico.obter_evidencia(WS_B, "ev-fixo").workspace_id == WS_B


def test_fonte_restrita_guarda_so_a_referencia_e_o_hash():
    espiao = ArmazenamentoEspiao()
    c = montar(armazenamento=espiao)
    e = evidencia(c, snapshot_id="snap-restrito", observation_id="obs-tel-restrito")
    assert e.restrita is True
    assert e.trecho is None
    assert len(e.trecho_sha256) == 64
    assert e.snapshot_id == "snap-restrito"
    # O armazenamento nunca recebeu o trecho, nem inteiro nem em pedaço.
    assert len(espiao.recebido) == 1
    recebido = repr(espiao.recebido)
    assert TRECHO_TEL_1 not in recebido
    assert TEL_1 not in recebido
    assert espiao.recebido[0][2]["trecho"] is None
    assert espiao.obter_evidencia(WS_A, e.evidence_id)["trecho"] is None


def test_fonte_livre_guarda_o_trecho_no_armazenamento():
    espiao = ArmazenamentoEspiao()
    c = montar(armazenamento=espiao)
    evidencia(c)
    assert espiao.recebido[0][2]["trecho"] == TRECHO_TEL_1


def test_resposta_da_politica_que_nao_e_bool_falha_fechado():
    c = montar()
    c.servico._restrita = lambda politica: "sim"  # type: ignore[assignment,return-value]
    with pytest.raises(EvidenciaInvalida):
        evidencia(c)


def test_relogio_sem_fuso_falha_fechado_antes_de_gravar():
    from datetime import datetime

    from evidencias_sinteticas import ObservacoesSinteticas, eh_restrita

    from raio_x.evidencias import ArmazenamentoEmMemoria, ServicoEvidencias

    arm = ArmazenamentoEmMemoria()
    servico = ServicoEvidencias(
        arm,
        ObservacoesSinteticas(),
        fonte_restrita=eh_restrita,
        agora=lambda: datetime(2026, 1, 1, 12, 0),
    )
    with pytest.raises(EvidenciaInvalida):
        servico.registrar_claim(
            WS_A,
            alvo=ALVO,
            campo="telefone",
            valor=TEL_1,
            dimensao="comercial",
            natureza="fato",
        )
    assert arm.listar_claims_do_alvo(WS_A, ALVO.tipo, ALVO.id) == []


def test_ids_e_relogio_padrao_geram_valores_validos():
    from evidencias_sinteticas import ObservacoesSinteticas, eh_restrita

    from raio_x.evidencias import ArmazenamentoEmMemoria, ServicoEvidencias

    servico = ServicoEvidencias(
        ArmazenamentoEmMemoria(), ObservacoesSinteticas(), fonte_restrita=eh_restrita
    )
    a = servico.registrar_claim(
        WS_A,
        alvo=ALVO,
        campo="telefone",
        valor=TEL_1,
        dimensao="comercial",
        natureza="fato",
    ).entidade
    b = servico.registrar_claim(
        WS_A,
        alvo=ALVO,
        campo="telefone",
        valor=TEL_1,
        dimensao="comercial",
        natureza="fato",
    ).entidade
    assert a.claim_id != b.claim_id
    assert a.criado_em.endswith("+00:00")


def test_o_mesmo_par_nao_se_repete_no_armazenamento_de_refs():
    c = montar()
    claim = c.servico.registrar_claim(
        WS_A,
        alvo=ALVO,
        campo="telefone",
        valor=TEL_1,
        dimensao="comercial",
        natureza="fato",
    ).entidade
    ev = evidencia(c)
    assert c.armazenamento.inserir_ref(WS_A, claim.claim_id, ev.evidence_id, {}, "t")
    assert not c.armazenamento.inserir_ref(
        WS_A, claim.claim_id, ev.evidence_id, {}, "t"
    )


def _normalizado_sha256(texto: str) -> str:
    return hashlib.sha256(" ".join(texto.casefold().split()).encode()).hexdigest()


def test_fonte_restrita_nenhuma_escrita_derivada_carrega_o_valor_extraido():
    """L-103: o vínculo também só grava referência e hash, nunca o valor da FieldObservation."""
    espiao = ArmazenamentoEspiao()
    c = montar(armazenamento=espiao)
    c.observacoes.adicionar_observacao(
        WS_A, "obs-restrita-valor", "snap-restrito", "telefone", TEL_RESTRITO
    )
    claim = claim_telefone(c)  # o Claim tem outro valor: o do vínculo vem só da fonte
    ev = evidencia(c, snapshot_id="snap-restrito", observation_id="obs-restrita-valor")
    ref = c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade

    gravado_pela_fonte = repr(
        [e for e in espiao.escritas if e[0] in {"evidencia", "ref"}]
    )
    assert TEL_RESTRITO not in gravado_pela_fonte
    assert TRECHO_TEL_1 not in gravado_pela_fonte
    assert len(espiao.refs_recebidos) == 1
    dados = espiao.refs_recebidos[0][3]
    assert dados["valor_evidenciado"] is None
    assert dados["valor_sha256"] == _normalizado_sha256(TEL_RESTRITO)
    # O que o serviço devolve e o que ficou guardado seguem o mesmo contrato.
    assert ref.valor_evidenciado is None
    assert ref.valor_sha256 == _normalizado_sha256(TEL_RESTRITO)
    assert espiao.listar_refs(WS_A, claim.claim_id)[0]["valor_evidenciado"] is None
    assert TEL_RESTRITO not in repr(
        c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO)
    )


def test_fonte_livre_guarda_o_valor_evidenciado_e_o_hash_no_vinculo():
    espiao = ArmazenamentoEspiao()
    c = montar(armazenamento=espiao)
    claim = claim_telefone(c)
    ev = evidencia(c, observation_id="obs-tel-2", trecho=TRECHO_TEL_2)
    ref = c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id).entidade
    assert ref.valor_evidenciado == TEL_2
    assert ref.valor_sha256 == _normalizado_sha256(TEL_2)
    assert espiao.refs_recebidos[0][3]["valor_evidenciado"] == TEL_2
