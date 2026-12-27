"""#459: as bordas da regra da #458 (ressalva 1 do laudo do PR #466) e o alvo inexistente.

Só dado sintético. A leitura comum é uma observação com alvo, sem Claim.
"""

from datetime import timedelta

import pytest
from base_sintetica import (
    AGORA,
    CPF_SINTETICO,
    POLITICA_RESTRITA,
    WS,
    Base,
    unidade,
)
from dossie_sintetico import Dossie
from test_empresas_dossie_endereco import ID, RAZAO, conferir_oculto
from test_empresas_endereco_claim import (
    DO_SITE,
    OUTRA_PAGINA,
    SITE,
    afirmar_razao,
    cliente,
    conferir_tudo_visivel,
    ler_site,
    preparar,
    vedadas,
)

from raio_x.empresas import Alvo

pytestmark = pytest.mark.integracao

__all__ = ["cliente", "vedadas"]

COM_CPF = f"Exemplo {CPF_SINTETICO}"


def ler_comum(saida, alvo, razao=RAZAO, *, ha_dias=1, pagina=SITE):
    with Base(saida, _ids=iter(range(8000 + ha_dias * 10, 8999))) as base:
        base.ler(
            alvo,
            "site",
            ha_dias=ha_dias,
            pagina=pagina,
            razao_social=razao,
        )


def revisar(saida, claim, valor):
    d = Dossie(saida, prefixo="v")
    try:
        d.evidencias.registrar_revisao(
            WS,
            claim,
            revisor="revisor sintetico",
            motivo="correcao sintetica",
            valor_corrigido=valor,
        )
    finally:
        d.fechar()


def ler_sem_sustentar(saida, claim, alvo):
    """Uma coleta mais nova da mesma página, sem alvo, que mostra outro valor."""
    d = Dossie(saida, prefixo="n")
    try:
        recurso = d.empresas.registrar_recurso(WS, "dominio", "example.com").entidade
        ocorrencia = d.observacoes.registrar_ocorrencia(
            WS,
            recurso,
            fonte="site",
            referencia_de_origem=SITE,
            execucao=d.investigacao(),
            politica_fonte="politica-nova",
        ).entidade
        quando = AGORA - timedelta(days=1)
        snapshot = d.observacoes.registrar_snapshot(
            WS, ocorrencia, b"<p>Outra Razao Exemplo</p>", capturado_em=quando
        ).entidade
        observacao = d.observacoes.registrar_observacao(
            WS,
            snapshot=snapshot,
            ocorrencia=ocorrencia,
            recurso=recurso,
            campo="razao_social",
            valor="Outra Razao Exemplo",
            versao_extracao="1",
            lido_em=quando,
            alvo=None,
        ).entidade
        evidencia = d.evidencias.registrar_evidencia(
            WS,
            observation_id=observacao.observation_id,
            snapshot_id=snapshot.snapshot_id,
            trecho="Outra Razao Exemplo",
            url_origem=SITE,
            tipo="observado",
            evidence_id=f"ev-nao-sustenta-{alvo.id}",
        ).entidade
        d.evidencias.vincular(WS, claim, evidencia.evidence_id)
    finally:
        d.fechar()


def test_issue_459_correcao_que_tira_o_cpf_segue_oculta(tmp_path, cliente):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    claim = afirmar_razao(saida, alvos["company"], valor=COM_CPF, sem_evidencia=True)
    revisar(saida, claim, RAZAO)

    conferir_oculto(cliente, ids)


def test_issue_459_leitura_aberta_que_nao_sustenta_nao_libera(
    tmp_path, cliente, vedadas
):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    # A leitura de site não tem alvo: só o Claim dela oculta.
    ler_site(saida, alvos["company"], ha_dias=5)
    outro = afirmar_razao(
        saida, alvos["company"], valor="Terceira Razao Exemplo", sem_evidencia=True
    )
    ler_sem_sustentar(saida, outro, alvos["company"])
    vedadas.add(DO_SITE)

    conferir_oculto(cliente, ids)


def test_issue_459_leitura_comum_da_mesma_pagina_com_cpf_nao_libera(
    tmp_path, cliente, vedadas
):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    afirmar_razao(saida, alvos["company"], ha_dias=5, pagina=SITE)
    ler_comum(saida, alvos["company"], COM_CPF, ha_dias=3)
    # Mais nova e de outra página: tira o CPF da razão social exibida, sem substituir o Claim.
    ler_comum(saida, alvos["company"], ha_dias=1, pagina=OUTRA_PAGINA)
    vedadas.add(DO_SITE)

    conferir_oculto(cliente, ids)


@pytest.mark.parametrize("da_razao", ["company", "establishment"])
def test_issue_459_leitura_comum_sem_cpf_da_mesma_pagina_reabre(
    tmp_path, cliente, vedadas, da_razao
):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    afirmar_razao(saida, alvos[da_razao], ha_dias=5, pagina=SITE)
    ler_comum(saida, alvos[da_razao])
    vedadas.add(DO_SITE)

    conferir_tudo_visivel(cliente, ids)


@pytest.mark.parametrize(
    ("da_razao", "da_leitura"),
    [("company", "establishment"), ("establishment", "company")],
)
def test_issue_459_leitura_de_outro_alvo_nao_libera(
    tmp_path, cliente, vedadas, da_razao, da_leitura
):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    ler_site(saida, alvos[da_razao], ha_dias=5)
    ler_comum(saida, alvos[da_leitura])
    vedadas.add(DO_SITE)

    conferir_oculto(cliente, ids)


def test_issue_459_leitura_de_outra_unidade_nao_libera(tmp_path, cliente, vedadas):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    d = Dossie(saida, prefixo="u")
    try:
        d.arm.empresas.inserir_estabelecimento(
            WS, "segunda-unidade", ID, None, None, AGORA.isoformat()
        )
    finally:
        d.fechar()
    ler_site(saida, alvos["establishment"], ha_dias=5)
    ler_comum(saida, unidade("segunda-unidade"))
    vedadas.add(DO_SITE)

    conferir_oculto(cliente, ids)


def test_issue_459_valor_restrito_nao_sai_do_banco_para_a_regra(tmp_path):
    saida = tmp_path / "saida"
    _, alvos = preparar(saida)
    d = Dossie(saida, prefixo="f")
    try:
        claim = d.afirmar(
            ID,
            "razao_social",
            RAZAO,
            run=d.investigacao(),
            politica=POLITICA_RESTRITA,
        )
        d.evidencias.registrar_revisao(
            WS,
            claim,
            revisor="revisor sintetico",
            motivo="correcao sintetica",
            valor_corrigido="Outra Razao Restrita",
        )
        linhas = d.arm.empresas.ler_empresa(WS, ID, ("razao_social",))
    finally:
        d.fechar()

    assert [(x["valor"], x["restrita"]) for x in linhas["claims"]] == [(None, 1)] * 2


def test_issue_459_afirmacao_de_alvo_inexistente_nao_derruba_a_lista(tmp_path, cliente):
    saida = tmp_path / "saida"
    preparar(saida)
    antes = cliente.get("/api/empresas")
    d = Dossie(saida, prefixo="a")
    try:
        run = d.investigacao()
        for tipo in ("company", "establishment"):
            alvo = Alvo(tipo, "nao-existe")
            d.afirmar(ID, "razao_social", RAZAO, run=run, alvo=alvo, sem_evidencia=True)
    finally:
        d.fechar()

    depois = cliente.get("/api/empresas")

    assert depois.status_code == 200, depois.text
    assert depois.json() == antes.json()
