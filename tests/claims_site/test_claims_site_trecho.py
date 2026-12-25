"""O trecho gravado mostra o valor do Claim e está na página (#297)."""

import hashlib
import json
from dataclasses import replace

import pytest
from claims_site_sinteticos import ALVO, CNPJ_1, EMAIL_1, EMAIL_2, TEL_1, TEL_2, URL, WS

from raio_x.claims_site import MotivoDoDescarte, propor
from raio_x.site.extracao import extrair


def html(corpo: str) -> str:
    return f"<html><body>{corpo}</body></html>"


def test_issue_297_trecho_partido_por_etiqueta_e_registrado(banco):
    resultado = banco.registrar(html(f"<p><b>CNPJ:</b> {CNPJ_1}</p>"))
    assert [r.campo for r in resultado.registradas] == ["cnpj"]
    assert resultado.descartadas == ()


def test_issue_297_trecho_fora_da_pagina_continua_recusado(banco):

    dados = extrair("https://empresa.example/", html(f"<p>CNPJ: {CNPJ_1}</p>"))
    resultado = banco.registrar(
        html("<p><b>Outra</b> frase da página</p>"), dados=dados
    )
    assert [d.motivo for d in resultado.descartadas] == [
        MotivoDoDescarte.TRECHO_NAO_LITERAL
    ]


def bloco(*nos, escapar=True):
    return html(
        '<script type="application/ld+json">'
        + json.dumps(list(nos), ensure_ascii=escapar)
        + "</script>"
    )


def provas(banco, resultado):
    return [
        banco.evidencias.obter_evidencia(WS, r.evidence_id)
        for r in resultado.registradas
    ]


@pytest.mark.parametrize("tamanho", [159, 160, 350])
def test_issue_297_recortes_independentes(banco, tamanho):
    corpo = (
        TEL_1 + " e ".ljust(tamanho - len(TEL_1) - len(TEL_2) - 1, "x") + " " + TEL_2
    )
    pagina = html(f"<p>{corpo}</p>")
    dados = extrair(URL, pagina)
    assert [len(t.origem.trecho) for t in dados.telefones] == [min(160, tamanho)] * 2
    assert [p.trecho for p in provas(banco, banco.registrar(pagina))] == [TEL_1, TEL_2]


@pytest.mark.parametrize(
    "destino", ["https://wa.me/551155550101", "tel:%2B551155550101"]
)
@pytest.mark.parametrize("texto", [TEL_1, TEL_2, "Fale conosco"])
def test_issue_297_link_confere_rotulo_e_destino(banco, destino, texto):
    pagina = html(f'<a href="{destino}"><b>{texto}</b></a>')
    resultado = banco.registrar(pagina)
    if texto == TEL_2:
        assert [d.motivo for d in resultado.descartadas] == ["numero_divergente"]
        assert set(banco.contagens().values()) == {0}
    else:
        (ev,) = provas(banco, resultado)
        assert "551155550101" in ev.trecho
        assert resultado.registradas[0].origem == "link"


def test_issue_297_contatos_so_do_no_certo(banco):
    org = {
        "@type": "Organization",
        "url": URL,
        "telephone": TEL_1,
        "email": EMAIL_1,
        "sameAs": "https://instagram.com/lojas",
    }
    pessoa = {"@type": "Person", "email": EMAIL_2, "taxID": CNPJ_1}
    outra = {
        "@type": "Organization",
        "telephone": TEL_2,
        "sameAs": "https://instagram.com/outra",
    }
    pagina = bloco(pessoa, outra, org)
    propostas = propor(extrair(URL, pagina), ALVO)
    assert [p.valor for p in propostas] == ["551155550101", EMAIL_1, "instagram/lojas"]
    resultado = banco.registrar(pagina)
    assert [r.origem for r in resultado.registradas] == ["organizacao"] * 3
    assert {d.campo for d in resultado.descartadas} == {
        "email",
        "telefone",
        "cnpj",
        "perfil_social",
    }
    assert {d.motivo for d in resultado.descartadas} == {"contato_de_terceiro"}
    assert EMAIL_2 not in repr(resultado)


def test_issue_297_perfil_curto_e_descricao_curta(banco):
    pagina = html('<a href="https://instagram.com/lojas/?q=privado">Perfil</a>')
    (ev,) = provas(banco, banco.registrar(pagina))
    assert "lojas" in ev.trecho and "privado" not in ev.trecho
    resultado = banco.registrar(
        bloco({"@type": "Organization", "description": "curta"})
    )
    assert [d.motivo for d in resultado.descartadas] == ["valor_curto"]


@pytest.mark.parametrize("escapar", [True, False])
def test_issue_297_endereco_inteiro_e_descricao(banco, escapar):
    no = {
        "@type": "Organization",
        "address": {"streetAddress": "Praça do Teste", "addressLocality": "São Teste"},
        "description": 'Ação "aberta"\nà tarde',
    }
    pagina = bloco(no, escapar=escapar)
    resultado = banco.registrar(pagina)
    assert [e.trecho for e in provas(banco, resultado)] == [
        "Praça do Teste, São Teste",
        'Ação "aberta" à tarde',
    ]
    assert [s.claim.valor for s in banco.situacoes(resultado)] == [
        e.trecho for e in provas(banco, resultado)
    ]


def test_issue_297_endereco_nao_combina_nos(banco):
    um = {"@type": "Organization", "address": {"streetAddress": "Praça do Teste"}}
    dois = {"@type": "Organization", "address": {"addressLocality": "São Teste"}}
    unido = bloco(um | {"address": um["address"] | dois["address"]})
    resultado = banco.registrar(bloco(um, dois), dados=extrair(URL, unido))
    assert [d.motivo for d in resultado.descartadas] == ["trecho_nao_literal"]
    assert set(banco.contagens().values()) == {0}


def test_issue_297_cpf_vizinho_e_repeticao(banco, caplog):
    cpf = "000.000.001-91"
    telefone = "11955550101"
    pagina = html(
        f"<p>Nome Sintético CPF {cpf}, Rua Sintética 5, telefone {telefone}</p>"
    )
    dados = extrair(URL, pagina)
    assert cpf not in repr(dados)
    snapshot = banco.snapshot(pagina)
    resultado = banco.registrar(pagina, snapshot=snapshot)
    (ev,) = provas(banco, resultado)
    assert ev.trecho == telefone
    assert ev.trecho_sha256 == hashlib.sha256(telefone.encode()).hexdigest()
    antes = banco.contagens()
    assert not banco.registrar(pagina, snapshot=snapshot).registradas[0].criada
    assert antes == banco.contagens()
    assert cpf not in repr(resultado) + caplog.text


def test_issue_297_mascara_hash_e_origem(banco):
    from raio_x.claims_site import ler_origem

    cpf = "000.000.001-91"
    pagina = bloco(
        {"@type": "Organization", "description": f"Empresa CPF {cpf} de teste"}
    )
    snapshot = banco.snapshot(pagina)
    resultado = banco.registrar(pagina, snapshot=snapshot)
    (ev,) = provas(banco, resultado)
    assert ev.trecho == "Empresa CPF ***.***.***-** de teste"
    assert ev.trecho_sha256 == hashlib.sha256(ev.trecho.encode()).hexdigest()
    obs = banco.observacoes.obter_observacao(WS, ev.observation_id)
    assert obs.versao_extracao == "site-2/organizacao"
    assert ler_origem(obs.versao_extracao) == "organizacao"
    for antiga in ("site-1", "site-3/organizacao", "site-2/desconhecido", ""):
        assert ler_origem(antiga) is None
    assert not banco.registrar(pagina, snapshot=snapshot).registradas[0].criada


def test_issue_297_politica_guardada_prevalece(banco):
    from claims_site_sinteticos import RESTRITA

    pagina = html(f"<p>{TEL_1}</p>")
    liberada = banco.ocorrencia
    trocada = replace(liberada, politica_fonte=RESTRITA)
    assert banco.registrar(pagina, ocorrencia=trocada).registradas
    banco.ocorrencia = banco.observacoes.registrar_ocorrencia(
        WS,
        banco.recurso,
        fonte="site",
        referencia_de_origem=URL,
        execucao="exec-2",
        politica_fonte=RESTRITA,
    ).entidade
    antes = banco.contagens()
    resultado = banco.registrar(
        pagina,
        ocorrencia=replace(banco.ocorrencia, politica_fonte=liberada.politica_fonte),
    )
    assert [d.motivo for d in resultado.descartadas] == ["fonte_restrita"]
    assert banco.contagens() == antes


def test_issue_297_outra_pagina_e_workspace(banco):
    from raio_x.erros import ReferenciaInexistente

    pagina = html(f"<p>{TEL_1}</p>")
    snapshot = banco.snapshot(pagina)
    obs = banco.observacoes
    assert obs.obter_ocorrencia("outro", banco.ocorrencia.occurrence_id) is None
    assert obs.obter_snapshot("outro", snapshot.snapshot_id) is None
    outra = URL + "loja"
    with pytest.raises(ReferenciaInexistente, match="origem"):
        banco.registrar(
            pagina,
            dados=extrair(outra, pagina),
            ocorrencia=replace(banco.ocorrencia, referencia_de_origem=outra),
        )
    assert set(banco.contagens().values()) == {0}


def test_issue_297_dimensao_reclassificada(banco, monkeypatch):
    from raio_x.claims_site import proposta
    from raio_x.evidencias import Dimensao

    pagina = html(f"<p>{TEL_1}</p>")
    (antes,) = banco.registrar(pagina).registradas
    monkeypatch.setitem(proposta._DIMENSOES, "telefone", Dimensao.RISCO)
    (depois,) = banco.registrar(pagina).registradas
    assert antes.claim_id != depois.claim_id
    assert antes.evidence_id == depois.evidence_id
    assert (
        banco.evidencias.obter_claim(WS, antes.claim_id).dimensao == Dimensao.COMERCIAL
    )
    assert banco.evidencias.obter_claim(WS, depois.claim_id).dimensao == Dimensao.RISCO


def test_issue_297_chamador_nao_pode_isentar_cpf(banco):
    from raio_x.evidencias import TrechoNaoEncontrado

    cpf = "11955550101"
    pagina = html(f"<p>CPF: {cpf}</p><p>Telefone: {TEL_2}</p>")
    snapshot = banco.snapshot(pagina)
    resultado = banco.registrar(pagina, snapshot=snapshot)
    (ev,) = provas(banco, resultado)
    assert ev.trecho == TEL_2
    with pytest.raises(TrechoNaoEncontrado) as erro:
        banco.evidencias.registrar_evidencia(
            WS,
            snapshot_id=snapshot.snapshot_id,
            observation_id=ev.observation_id,
            trecho=cpf,
            url_origem=URL,
            tipo="observado",
            evidence_id="prova-forjada",
        )
    assert cpf not in str(erro.value)
    assert banco.evidencias.obter_evidencia(WS, "prova-forjada") is None


def test_issue_297_fonte_do_leitor(banco):
    from raio_x.site.manifesto import FONTE_SITES

    banco.ocorrencia = banco.observacoes.registrar_ocorrencia(
        WS,
        banco.recurso,
        fonte=FONTE_SITES,
        referencia_de_origem=URL,
        execucao="captura",
        politica_fonte=FONTE_SITES,
    ).entidade
    assert banco.registrar(html(f"<p>{EMAIL_1}</p>")).registradas[0].origem == "texto"


@pytest.mark.parametrize("rotulo", ["CPF", "CPF do titular", "CPF nº", "CPF (titular)"])
def test_issue_297_numero_ambiguo_nao_e_telefone(banco, rotulo):
    pagina = html(f"<p>{rotulo}: 11955550101</p>")
    assert not banco.registrar(pagina).registradas
    assert set(banco.contagens().values()) == {0}


def test_issue_297_mascara_no_servico_quando_recebe_contexto(banco):
    pagina = html(f"<p>CPF 000.000.001-91, contato {TEL_1}</p>")
    snapshot = banco.snapshot(pagina)
    (ev,) = provas(banco, banco.registrar(pagina))
    origem = extrair(URL, pagina).telefones[0].origem
    resultado = banco.evidencias.registrar_evidencia(
        WS,
        snapshot_id=snapshot.snapshot_id,
        observation_id=ev.observation_id,
        trecho=origem.trecho,
        url_origem=URL,
        tipo="observado",
    )
    assert resultado.entidade.trecho == TEL_1
    assert resultado.entidade.trecho_sha256 == ev.trecho_sha256


@pytest.mark.parametrize(
    "corpo",
    [
        "CPF. 11955550101",
        "11955550101 (CPF)",
        '<a href="tel:+5511955550101">CPF 11955550101</a>',
        '<a href="https://wa.me/5511955550101">11955550101 (CPF)</a>',
    ],
)
def test_issue_297_rotulo_de_cpf_nao_libera_numero(banco, corpo):
    assert banco.registrar(html(f"<p>{corpo}</p>")).registradas == ()
    assert set(banco.contagens().values()) == {0}


def test_issue_297_link_recusado_nao_apaga_fonte_independente(banco):
    pagina = html(f'<a href="tel:+551155550101">{TEL_2}</a><p>{TEL_1}</p>')
    resultado = banco.registrar(pagina)
    assert [d.motivo for d in resultado.descartadas] == ["numero_divergente"]
    assert [r.origem for r in resultado.registradas] == ["texto"]
    assert [ev.trecho for ev in provas(banco, resultado)] == [TEL_1]
