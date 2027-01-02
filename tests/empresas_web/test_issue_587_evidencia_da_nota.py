"""#587, seção 7: a tela da empresa mostra a prova da nota e segue as regras de ocultação.

A Evidence da nota não é ligada a nenhuma afirmação, como a análise grava. Só dado sintético.
"""

from datetime import timedelta

from base_sintetica import AGORA, CPF_SINTETICO, POLITICA_RESTRITA
from dossie_sintetico import ENDERECO, POLITICA, Dossie
from fastapi.testclient import TestClient
from test_dossie_431 import BLOQUEADO, bloquear
from test_empresas_dossie_endereco import ID, PAGINA, RUA, semear

from raio_x.cli import ligar_empresas
from raio_x.evidencias import ServicoEvidencias
from raio_x.listas.bloqueio import TipoDeBloqueio
from raio_x.web import empresas as rotas
from raio_x.web.app import criar_app

LIVRE = "atendemos somente por telefone"
NOTA = (("Atende por telefone.", "atende"), ("Tem loja virtual.", "nao_atende"))


def provar(d, trecho, *, politica=POLITICA, pagina=ENDERECO):
    """Uma Evidence solta, como a que a análise grava para a nota."""
    recurso = d.empresas.registrar_recurso(d.ws, "dominio", "example.com").entidade
    ocorrencia = d.observacoes.registrar_ocorrencia(
        d.ws,
        recurso,
        fonte="site",
        referencia_de_origem=d._id(),
        execucao=d.investigacao(),
        politica_fonte=politica,
    ).entidade
    snapshot = d.observacoes.registrar_snapshot(
        d.ws,
        ocorrencia,
        f"<p>{trecho}</p>".encode(),
        capturado_em=AGORA - timedelta(days=1),
    ).entidade
    return d.evidencias.registrar_evidencia(
        d.ws,
        snapshot_id=snapshot.snapshot_id,
        trecho=trecho,
        url_origem=pagina,
        tipo="observado",
        evidence_id=d._id(),
    ).entidade.evidence_id


def analisar(saida, trecho, *, afirmar_restrito=False, criterios=NOTA, **fonte):
    """Uma empresa com uma afirmação aberta e uma análise cuja nota cita `trecho`."""
    d = Dossie(saida)
    try:
        d.empresa("Nota Exemplo", "empresa-dossie")
        run = d.investigacao()
        claim = d.afirmar("empresa-dossie", "canal", "telefone fixo", run=run)
        if afirmar_restrito:
            # A mesma página e o mesmo trecho, com outro identificador, numa fonte restrita.
            d.afirmar(
                "empresa-dossie",
                "porte",
                "pequeno",
                run=run,
                politica=POLITICA_RESTRITA,
            )
        prova = provar(d, trecho, **fonte)
        d.analisar("empresa-dossie", [claim], criterios=criterios, prova=prova)
        return prova
    finally:
        d.fechar()


def ler(tmp_path, monkeypatch, company="empresa-dossie", **ligacao):
    monkeypatch.setattr(rotas, "_agora", lambda: AGORA)
    app = criar_app(
        tmp_path / "saida",
        dist=tmp_path / "sem-dist",
        empresas=ligar_empresas(tmp_path / "saida", **ligacao),
    )
    with TestClient(app) as cliente:
        resposta = cliente.get(f"/api/empresas/{company}/dossie")
    assert resposta.status_code == 200, resposta.text
    (oferta,) = resposta.json()["ofertas"]
    return oferta["analises"][-1], resposta


def provas(analise):
    """As Evidences dos critérios respondidos e a da lista da nota."""
    return [c["evidencia"] for c in analise["fit_criterios"]] + analise[
        "fit_evidencias"
    ]


def conferir_oculta(analise, prova, bloqueada=False):
    lidas = provas(analise)
    assert len(lidas) == 3
    for e in lidas:
        assert (e["evidence_id"], e["restrita"]) == (prova, True)
        assert (e["trecho"], e["endereco"]) == (None, None)
        assert e["contato_bloqueado"] is bloqueada


def test_prova_aberta_sai_com_trecho_e_endereco_em_cada_resposta(tmp_path, monkeypatch):
    prova = analisar(tmp_path / "saida", LIVRE)
    analise, resposta = ler(tmp_path, monkeypatch)
    lidas = provas(analise)
    assert len(lidas) == 3
    for e in lidas:
        assert (e["evidence_id"], e["trecho"], e["endereco"]) == (
            prova,
            LIVRE,
            ENDERECO,
        )
        assert (e["restrita"], e["sustenta"], e["substituida"]) == (False, True, False)
    # A prova da nota não vira afirmação.
    assert prova not in [
        e["evidence_id"] for a in resposta.json()["afirmacoes"] for e in a["evidencias"]
    ]


def test_analise_sem_criterios_passa_a_trazer_a_prova_da_nota(tmp_path, monkeypatch):
    prova = analisar(tmp_path / "saida", LIVRE, criterios=())
    analise, _ = ler(tmp_path, monkeypatch)
    assert analise["fit_criterios"] == []
    assert [(e["evidence_id"], e["trecho"]) for e in analise["fit_evidencias"]] == [
        (prova, LIVRE)
    ]


def test_fonte_restrita_na_gravacao_sai_sem_trecho(tmp_path, monkeypatch):
    prova = analisar(tmp_path / "saida", LIVRE, politica=POLITICA_RESTRITA)
    analise, resposta = ler(tmp_path, monkeypatch, fonte_restrita=lambda _p: False)
    conferir_oculta(analise, prova)
    assert LIVRE not in resposta.text


def test_politica_que_passa_a_restringir_oculta_a_prova(tmp_path, monkeypatch):
    prova = analisar(tmp_path / "saida", LIVRE, politica="politica-desconhecida")
    analise, resposta = ler(tmp_path, monkeypatch)
    conferir_oculta(analise, prova)
    assert LIVRE not in resposta.text


def test_contato_bloqueado_na_prova_da_nota(tmp_path, monkeypatch):
    prova = analisar(tmp_path / "saida", f"ligue {BLOQUEADO} agora")
    bloquear(tmp_path / "saida", TipoDeBloqueio.TELEFONE, BLOQUEADO)
    analise, resposta = ler(tmp_path, monkeypatch)
    conferir_oculta(analise, prova, bloqueada=True)
    assert BLOQUEADO not in resposta.text


def test_cpf_na_prova_da_nota_sai_mascarado(tmp_path, monkeypatch):
    analisar(tmp_path / "saida", f"responsável CPF {CPF_SINTETICO}")
    analise, resposta = ler(tmp_path, monkeypatch)
    assert {e["trecho"] for e in provas(analise)} == {"responsável CPF ***.***.***-**"}
    assert CPF_SINTETICO not in resposta.text


def test_trecho_oculto_numa_afirmacao_sai_oculto_na_nota(tmp_path, monkeypatch):
    prova = analisar(tmp_path / "saida", "porte: pequeno", afirmar_restrito=True)
    analise, resposta = ler(tmp_path, monkeypatch)
    conferir_oculta(analise, prova)
    assert "porte: pequeno" not in resposta.text


def test_prova_ligada_tambem_sai_oculta_pelo_mesmo_trecho(tmp_path, monkeypatch):
    d = Dossie(tmp_path / "saida")
    try:
        d.empresa("Nota Exemplo", "empresa-dossie")
        run = d.investigacao()
        aberta = d.afirmar("empresa-dossie", "porte", "pequeno", run=run)
        d.afirmar(
            "empresa-dossie", "porte", "pequeno", run=run, politica=POLITICA_RESTRITA
        )
        d.analisar("empresa-dossie", [aberta], criterios=NOTA)
    finally:
        d.fechar()
    analise, _ = ler(tmp_path, monkeypatch)
    lidas = provas(analise)
    assert len(lidas) == 3
    for e in lidas:
        assert (e["trecho"], e["endereco"], e["restrita"]) == (None, None, True)


def test_mesmo_trecho_de_outra_pagina_continua_visivel(tmp_path, monkeypatch):
    analisar(
        tmp_path / "saida",
        "porte: pequeno",
        afirmar_restrito=True,
        pagina="https://example.com/outra",
    )
    analise, _ = ler(tmp_path, monkeypatch)
    assert {e["trecho"] for e in provas(analise)} == {"porte: pequeno"}


def test_endereco_vedado_pela_regra_oculta_a_prova_da_nota(tmp_path, monkeypatch):
    saida = tmp_path / "saida"
    ids = semear(saida, razoes=[("company", POLITICA_RESTRITA, 1, "Razão Exemplo")])
    d = Dossie(saida, prefixo="x")
    try:
        prova = provar(d, f"estamos na {RUA}", pagina=PAGINA)
        d.analisar(ID, [ids["municipio_nome"]], criterios=NOTA, prova=prova)
    finally:
        d.fechar()
    analise, resposta = ler(tmp_path, monkeypatch, company=ID)
    conferir_oculta(analise, prova)
    assert RUA not in resposta.text


def test_cada_prova_e_lida_uma_vez_por_pedido(tmp_path, monkeypatch):
    saida = tmp_path / "saida"
    prova = analisar(saida, LIVRE)
    d = Dossie(saida, prefixo="y")
    try:
        (claim, *_) = d.arm.evidencias.listar_claims_do_alvo(
            d.ws, "company", "empresa-dossie"
        )
        d.analisar(
            "empresa-dossie",
            [claim["claim_id"]],
            criterios=NOTA[:1],
            prova=prova,
        )
    finally:
        d.fechar()
    lidas = []
    original = ServicoEvidencias.obter_evidencia

    def contar(self, ws, evidence_id):
        lidas.append(evidence_id)
        return original(self, ws, evidence_id)

    monkeypatch.setattr(ServicoEvidencias, "obter_evidencia", contar)
    ler(tmp_path, monkeypatch)
    assert lidas == [prova]
