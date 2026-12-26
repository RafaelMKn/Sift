"""Validade do Claim por origem de cada Evidence (#282), só com dados sintéticos."""

import socket
from datetime import UTC, datetime, timedelta

import pytest
from evidencias_sinteticas import (
    INICIO,
    TRECHO_TEL_2,
    URL,
    WS_A,
    WS_B,
    claim_telefone,
    evidencia,
    montar,
)

from raio_x.evidencias import EstadoClaim
from raio_x.execucao.cadastro import POLITICA as RFB
from raio_x.frescor import FrescorRecusado, PoliticaFrescor, PrazoAplicado
from raio_x.migracao_beta.carga import POLITICA_FONTE
from raio_x.site.conector import BuscadorSite
from raio_x.site.manifesto import FONTE_SITES

MICRO = timedelta(microseconds=1)
PRIMEIRO = datetime(2026, 1, 1, tzinfo=UTC)


def _sustentar(c, claim, origem, snapshot, *, coleta=INICIO, tipo="observado"):
    c.observacoes.adicionar_snapshot(
        WS_A, snapshot, politica=origem, capturado_em=coleta
    )
    # Mesmo endereço em duas fontes. É a política da ocorrência que as distingue.
    c.observacoes.ocorrencias[WS_A, f"oc-{snapshot}"]["fonte"] = URL
    ev = evidencia(c, snapshot_id=snapshot, tipo=tipo)
    c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    return ev


def test_duas_fontes_vence_quando_a_ultima_perde_validade():
    c = montar()
    claim = claim_telefone(c, campo="Telefone")
    _sustentar(c, claim, RFB, "cadastro")
    _sustentar(c, claim, FONTE_SITES, "pagina", coleta=INICIO + timedelta(days=1))
    politica = PoliticaFrescor("teste", {"telefone": 20}, {"site": 8, "rfb": 12}, 7)
    c.relogio.avancar(timedelta(days=12))
    atual = c.servico.situacao_por_politica(WS_A, claim.claim_id, politica=politica)
    assert atual.estado is EstadoClaim.OBSERVADO
    assert atual.prazo == PrazoAplicado(12, "fonte", "teste")
    assert atual.vence_em == INICIO + timedelta(days=12)
    assert atual.politica == politica.hash
    c.relogio.avancar(MICRO)
    vencida = c.servico.situacao_por_politica(WS_A, claim.claim_id, politica=politica)
    assert vencida.estado is EstadoClaim.DESATUALIZADO
    assert vencida.vence_em == atual.vence_em
    assert vencida.evidencias == atual.evidencias


def test_mudar_politica_sem_busca_nem_releitura_do_conteudo(monkeypatch):
    c = montar()
    claim = claim_telefone(c, campo="Telefone")
    ev = _sustentar(c, claim, POLITICA_FONTE, "migrado", tipo="estimado")
    c.relogio.avancar(timedelta(days=10))

    def proibido(*args, **kwargs):
        pytest.fail("Reavaliar não pode chamar o buscador nem pedir o conteúdo")

    monkeypatch.setattr(BuscadorSite, "__call__", proibido)
    monkeypatch.setattr(c.observacoes, "ler_conteudo", proibido)
    monkeypatch.setattr(socket, "socket", proibido)
    monkeypatch.setattr(socket, "getaddrinfo", proibido)
    for dias, estado in [(8, EstadoClaim.DESATUALIZADO), (14, EstadoClaim.ESTIMADO)]:
        politica = PoliticaFrescor(f"t{dias}", {"telefone": dias}, {}, 7)
        situacao = c.servico.situacao_por_politica(
            WS_A, claim.claim_id, politica=politica
        )
        assert situacao.estado is estado
        assert situacao.prazo == PrazoAplicado(dias, "campo", politica.versao)
        assert situacao.politica == politica.hash
        assert situacao.evidencias[0].evidencia == ev


@pytest.mark.parametrize("origem", ["", "site", "origem-recusada", URL, None])
def test_fonte_nao_listada_recusada_sem_eco(origem):
    c = montar()
    claim = claim_telefone(c)
    _sustentar(c, claim, FONTE_SITES, "pagina")
    c.observacoes.ocorrencias[WS_A, "oc-pagina"]["politica_fonte"] = origem
    with pytest.raises(FrescorRecusado) as erro:
        c.servico.situacao_por_politica(
            WS_A, claim.claim_id, politica=PoliticaFrescor.ler()
        )
    assert erro.value.codigo == "fonte_desconhecida"
    assert not origem or origem not in str(erro.value)
    assert (
        c.servico.situacao(WS_A, claim.claim_id, prazo=MICRO).estado
        is EstadoClaim.OBSERVADO
    )


@pytest.mark.parametrize(
    ("origem", "dias", "regra"), [(RFB, 45, "campo"), (FONTE_SITES, 30, "fonte")]
)
def test_mesma_razao_social_primeiro_dia_no_limite_e_um_micro_depois(
    origem, dias, regra
):
    c = montar()
    claim = claim_telefone(c, campo="razao_social", valor="Empresa Exemplo")
    c.observacoes.adicionar_snapshot(
        WS_A, "origem", politica=origem, capturado_em=PRIMEIRO
    )
    ev = evidencia(c, snapshot_id="origem", trecho="Empresa Exemplo")
    c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    politica = PoliticaFrescor.ler()
    limite = PRIMEIRO + timedelta(days=dias)
    c.relogio.avancar(limite - INICIO)
    for esperado in (EstadoClaim.OBSERVADO, EstadoClaim.DESATUALIZADO):
        resultado = c.servico.situacao_por_politica(
            WS_A, claim.claim_id, politica=politica
        )
        assert resultado.estado is esperado
        assert resultado.vence_em == limite
        assert resultado.prazo == PrazoAplicado(dias, regra, "f2")
        assert resultado.politica == politica.hash
        c.relogio.avancar(MICRO)


def test_estados_anteriores_ao_frescor_e_divergencia():
    c = montar()
    politica = PoliticaFrescor.ler()
    claim = claim_telefone(c, campo="principal")
    restrito = claim_telefone(c)
    c.observacoes.observacoes[WS_A, "obs-tel-2"]["campo"] = claim.campo
    divergente = evidencia(c, trecho=TRECHO_TEL_2, observation_id="obs-tel-2")
    c.servico.vincular(WS_A, claim.claim_id, divergente.evidence_id)
    ev = evidencia(c, snapshot_id="snap-restrito", observation_id="obs-tel-restrito")
    c.servico.vincular(WS_A, restrito.claim_id, ev.evidence_id)
    c.relogio.avancar(timedelta(days=90))

    def conferir(alvo, esperado):
        situacao = c.servico.situacao_por_politica(
            WS_A, alvo.claim_id, politica=politica
        )
        assert situacao.estado is esperado
        assert situacao.prazo is situacao.vence_em is None
        assert situacao.politica == politica.hash

    conferir(claim, EstadoClaim.DESCONHECIDO)
    conferir(restrito, EstadoClaim.RESTRITO)
    _sustentar(c, claim, RFB, "cadastro")
    conferir(claim, EstadoClaim.CONFLITANTE)


def test_mesma_evidencia_compartilhada_e_origem_de_outro_workspace():
    from raio_x.erros import ReferenciaInexistente

    c = montar()
    claim = claim_telefone(c, campo="principal")
    outra = claim_telefone(c, campo="principal")
    ev = _sustentar(c, claim, RFB, "cadastro")
    c.servico.vincular(WS_A, outra.claim_id, ev.evidence_id)
    politica = PoliticaFrescor.ler()
    for alvo in (claim, outra):
        situacao = c.servico.situacao_por_politica(
            WS_A, alvo.claim_id, politica=politica
        )
        assert situacao.estado is EstadoClaim.OBSERVADO
        assert situacao.prazo == PrazoAplicado(7, "padrao", "f2")
        assert len(situacao.evidencias) == 1
    c.observacoes.ocorrencias[WS_A, "oc-cadastro"]["workspace_id"] = WS_B
    with pytest.raises(ReferenciaInexistente):
        c.servico.situacao_por_politica(WS_A, claim.claim_id, politica=politica)


def test_tabela_fechada_cobre_manifesto_e_migracao():
    from raio_x.evidencias.servico import FONTES_DE_FRESCOR
    from raio_x.pistas.manifesto import FONTES_DE_POLITICA

    assert set(FONTES_DE_FRESCOR) == {*FONTES_DE_POLITICA, POLITICA_FONTE}
    assert len(set(FONTES_DE_FRESCOR.values())) == len(FONTES_DE_FRESCOR)
    assert FONTES_DE_FRESCOR[POLITICA_FONTE] == "legado_beta"
    for titulo, fonte in FONTES_DE_FRESCOR.items():
        c = montar()
        claim = claim_telefone(c)
        _sustentar(c, claim, titulo, "origem")
        politica = PoliticaFrescor("t", {"telefone": 12}, {fonte: 9}, 7)
        resultado = c.servico.situacao_por_politica(
            WS_A, claim.claim_id, politica=politica
        )
        assert resultado.prazo == PrazoAplicado(9, "fonte", "t")


def test_coleta_invalida_nao_expoe_o_dado_na_recusa():
    c = montar()
    claim = claim_telefone(c)
    marcador = "instante-sintetico-invalido"
    c.observacoes.adicionar_snapshot(WS_A, "data", politica=RFB)
    c.observacoes.snapshots[WS_A, "data"]["capturado_em"] = marcador
    ev = evidencia(c, snapshot_id="data")
    c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    with pytest.raises(FrescorRecusado) as erro:
        c.servico.situacao_por_politica(
            WS_A, claim.claim_id, politica=PoliticaFrescor.ler()
        )
    assert erro.value.codigo == "instante_invalido"
    assert marcador not in str(erro.value)


def test_divergente_recente_nao_prolonga_o_prazo():
    c = montar()
    claim = claim_telefone(c)
    _sustentar(c, claim, RFB, "antigo", coleta=PRIMEIRO)
    c.relogio.avancar(MICRO)
    divergente = evidencia(c, trecho=TRECHO_TEL_2, observation_id="obs-tel-2")
    c.servico.vincular(WS_A, claim.claim_id, divergente.evidence_id)
    resultado = c.servico.situacao_por_politica(
        WS_A, claim.claim_id, politica=PoliticaFrescor.ler()
    )
    assert resultado.estado is EstadoClaim.DESATUALIZADO
    assert resultado.vence_em == PRIMEIRO + timedelta(days=14)
    assert len(resultado.evidencias) == 2
