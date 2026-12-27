"""Leitura do dossiê e edição do briefing (#328)."""

import json

import pytest
from base_sintetica import AGORA, CPF_SINTETICO, OUTRO_WS, POLITICA_RESTRITA
from dossie_sintetico import (
    ENDERECO,
    HIPOTESE,
    OFERTA,
    PERGUNTA,
    POLITICA,
    SEGREDO,
    Dossie,
    semear_completa,
)
from fastapi.testclient import TestClient

from raio_x.cli import ligar_empresas
from raio_x.web import empresas as rotas
from raio_x.web.app import criar_app

ROTA = "/api/empresas/empresa-dossie/dossie"


def app_de(tmp_path, monkeypatch, *, edicao: bool):
    monkeypatch.setattr(rotas, "_agora", lambda: AGORA)
    base = ligar_empresas(tmp_path / "saida")
    if edicao:
        assert base.dossie is not None
        object.__setattr__(base.dossie, "edicao_habilitada", True)
    return criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", empresas=base)


@pytest.fixture
def ids(tmp_path):
    return semear_completa(tmp_path / "saida")


@pytest.fixture
def api(ids, tmp_path, monkeypatch):
    with TestClient(app_de(tmp_path, monkeypatch, edicao=False)) as c:
        yield c


@pytest.fixture
def editavel(ids, tmp_path, monkeypatch):
    with TestClient(app_de(tmp_path, monkeypatch, edicao=True)) as c:
        yield c


def ler(api, rota=ROTA):
    r = api.get(rota)
    assert r.status_code == 200, r.text
    return r.json()


def por_claim(dossie):
    return {a["claim_id"]: a for a in dossie["afirmacoes"]}


def briefing_de(ids):
    return (
        f"/api/empresas/{ids['company']}/oportunidades/{ids['oportunidade']}/briefing"
    )


PEDIDO = {"autor": "Ana Teste", "motivo": "conferido", "texto": "Ligar à tarde."}


def test_cada_afirmacao_traz_a_evidencia_dela(api, ids):
    afirmacoes = por_claim(ler(api))
    atendimento = afirmacoes[ids["atendimento"]]
    assert atendimento["valor"] == "somente por telefone"
    (evidencia,) = atendimento["evidencias"]
    assert evidencia["trecho"] == "canal_de_atendimento: somente por telefone"
    assert evidencia["endereco"] == ENDERECO
    assert evidencia["coletada_em"].startswith("2026-12-19")
    assert evidencia["sustenta"] is True


def test_estados_distintos(api, ids):
    afirmacoes = por_claim(ler(api))
    estados = {
        n: afirmacoes[ids[n]]["estado"]
        for n in ("atendimento", "restrito", "velho", "conflito_a", "ausente")
    }
    assert estados == {
        "atendimento": "observado",
        "restrito": "restrito",
        "velho": "desatualizado",
        "conflito_a": "conflitante",
        "ausente": "desconhecido",
    }


def test_valor_restrito_nao_sai_da_api(api, ids):
    corpo = api.get(ROTA).text
    assert SEGREDO not in corpo
    restrita = por_claim(json.loads(corpo))[ids["restrito"]]
    assert restrita["valor"] is None
    assert [
        (e["restrita"], e["trecho"], e["endereco"]) for e in restrita["evidencias"]
    ] == [(True, None, None)]
    # Par oposto: o valor de fonte aberta sai.
    assert "somente por telefone" in corpo


def pagina_recoletada(tmp_path, monkeypatch, antes, depois, campo_depois="telefone"):
    """A mesma página coletada há 5 dias e há 1 dia; com análise enquanto ela era aberta."""
    d = Dossie(tmp_path / "saida")
    try:
        company = d.empresa("Página Exemplo", "empresa-dossie")
        telefone = d.afirmar(company, "telefone", SEGREDO, run="", sem_evidencia=True)
        d.coletar(
            company,
            telefone,
            "telefone",
            SEGREDO,
            run=d.investigacao(),
            politica=antes,
            ha_dias=5,
            pagina=ENDERECO,
        )
        if antes == POLITICA:
            d.analisar(company, [telefone])
        if campo_depois == "telefone":
            outra = telefone
        else:
            outra = d.afirmar(company, campo_depois, "x", run="", sem_evidencia=True)
        d.coletar(
            company,
            outra,
            campo_depois,
            SEGREDO if outra == telefone else "x",
            run=d.investigacao(),
            politica=depois,
            ha_dias=1,
            pagina=ENDERECO,
        )
        if antes != POLITICA and depois == POLITICA and outra == telefone:
            d.analisar(company, [telefone])
    finally:
        d.fechar()
    with TestClient(app_de(tmp_path, monkeypatch, edicao=False)) as c:
        corpo = c.get(ROTA).text
    dossie = json.loads(corpo)
    fatos = [
        f["valor"]
        for o in dossie["ofertas"]
        for f in o["analises"][0]["briefing"]["fatos"]
    ]
    return por_claim(dossie)[telefone], fatos, corpo


def test_pagina_aberta_que_virou_restrita_nao_mostra_o_valor(tmp_path, monkeypatch):
    afirmacao, fatos, corpo = pagina_recoletada(
        tmp_path, monkeypatch, POLITICA, POLITICA_RESTRITA
    )
    assert (afirmacao["estado"], afirmacao["valor"]) == ("restrito", None)
    assert fatos == [None]
    # Nem pelo trecho da leitura antiga da mesma página.
    assert SEGREDO not in corpo


def test_pagina_restrita_que_virou_aberta_mostra_o_valor(tmp_path, monkeypatch):
    afirmacao, fatos, _ = pagina_recoletada(
        tmp_path, monkeypatch, POLITICA_RESTRITA, POLITICA
    )
    assert (afirmacao["estado"], afirmacao["valor"]) == ("observado", SEGREDO)
    assert fatos == [SEGREDO]


def test_leitura_restrita_substituida_nao_libera_o_valor(tmp_path, monkeypatch):
    """A coleta seguinte já não traz o telefone: sem apoio atual, vale o histórico."""
    afirmacao, _, corpo = pagina_recoletada(
        tmp_path, monkeypatch, POLITICA_RESTRITA, POLITICA, campo_depois="horario"
    )
    assert (afirmacao["estado"], afirmacao["valor"]) == ("desatualizado", None)
    assert SEGREDO not in corpo


@pytest.mark.parametrize("politica", ["Busca web", "politica-que-ninguem-conhece"])
def test_politica_que_nao_libera_oculta_mesmo_sem_marca(
    tmp_path, monkeypatch, politica
):
    """A Evidence foi gravada como aberta; a resposta da política (#414) vale mesmo assim."""
    d = Dossie(tmp_path / "saida")
    try:
        company = d.empresa("Política Exemplo", "empresa-dossie")
        telefone = d.afirmar(
            company, "telefone", SEGREDO, run=d.investigacao(), politica=politica
        )
        d.analisar(company, [telefone])
    finally:
        d.fechar()
    with TestClient(app_de(tmp_path, monkeypatch, edicao=False)) as c:
        corpo = c.get(ROTA).text
    dossie = json.loads(corpo)
    afirmacao = por_claim(dossie)[telefone]
    assert (afirmacao["estado"], afirmacao["valor"]) == ("restrito", None)
    (fato,) = dossie["ofertas"][0]["analises"][0]["briefing"]["fatos"]
    assert fato["valor"] is None
    assert SEGREDO not in corpo


def test_apoio_antigo_de_fonte_nao_liberada_sai_sem_trecho(tmp_path, monkeypatch):
    """Sem marca no banco: a política também vale para o histórico de um valor visível."""
    afirmacao, _, _ = pagina_recoletada(tmp_path, monkeypatch, "Busca web", POLITICA)
    assert (afirmacao["estado"], afirmacao["valor"]) == ("observado", SEGREDO)
    assert sorted(
        (e["substituida"], e["restrita"], e["trecho"] is None)
        for e in afirmacao["evidencias"]
    ) == [(False, False, False), (True, True, True)]


@pytest.mark.parametrize(
    ("resposta", "liberada"), [(False, True), (None, False), (0, False), ("", False)]
)
def test_so_um_false_explicito_libera_a_fonte(
    ids, tmp_path, monkeypatch, resposta, liberada
):
    monkeypatch.setattr(rotas, "_agora", lambda: AGORA)
    app = criar_app(
        tmp_path / "saida",
        dist=tmp_path / "sem-dist",
        empresas=ligar_empresas(
            tmp_path / "saida", fonte_restrita=lambda _politica: resposta
        ),
    )
    with TestClient(app) as c:
        atendimento = por_claim(ler(c))[ids["atendimento"]]
    assert (atendimento["valor"] == "somente por telefone") is liberada
    assert (atendimento["evidencias"][0]["trecho"] is not None) is liberada


@pytest.mark.parametrize("politica", [POLITICA_RESTRITA, POLITICA])
def test_o_fit_nao_reabre_evidence_oculta_em_outra_afirmacao(
    tmp_path, monkeypatch, politica
):
    """A Evidence do Fit também apoia o telefone; se ele some, o trecho não volta pelo Fit."""
    d = Dossie(tmp_path / "saida")
    try:
        company = d.empresa("Fit Exemplo", "empresa-dossie")
        run = d.investigacao()
        telefone = d.afirmar(company, "telefone", SEGREDO, run=run, sem_evidencia=True)
        horario = d.afirmar(company, "horario", "das 8h", run=run, sem_evidencia=True)
        d.coletar(
            company, telefone, "telefone", SEGREDO, run=run, ha_dias=5, pagina=ENDERECO
        )
        (antiga,) = d.evidencias.evidencias_do_claim(d.ws, telefone)
        d.evidencias.vincular(d.ws, horario, antiga.evidencia.evidence_id)
        d.analisar(company, [horario])
        for claim, campo, valor, da_vez, pagina in (
            (telefone, "telefone", SEGREDO, politica, ENDERECO),
            (horario, "horario", "das 8h", POLITICA, "https://example.com/unidade"),
        ):
            d.coletar(
                company,
                claim,
                campo,
                valor,
                run=d.investigacao(),
                politica=da_vez,
                pagina=pagina,
            )
    finally:
        d.fechar()
    with TestClient(app_de(tmp_path, monkeypatch, edicao=False)) as c:
        dossie = ler(c)
    (apoio,) = dossie["ofertas"][0]["analises"][0]["fit_evidencias"]
    assert (apoio["trecho"] is None) is (politica == POLITICA_RESTRITA)
    assert apoio["restrita"] is (politica == POLITICA_RESTRITA)


def test_prova_substituida_sai_marcada_e_a_atual_nao(tmp_path, monkeypatch):
    afirmacao, _, corpo = pagina_recoletada(tmp_path, monkeypatch, POLITICA, POLITICA)
    antiga, atual = sorted(afirmacao["evidencias"], key=lambda e: e["coletada_em"])
    assert (antiga["substituida"], antiga["sustenta"]) == (True, True)
    assert (atual["substituida"], atual["sustenta"]) == (False, True)
    (analise,) = json.loads(corpo)["ofertas"][0]["analises"]
    assert [e["substituida"] for e in analise["fit_evidencias"]] == [True]


@pytest.mark.parametrize("dias", [(1, 2), (2, 1)])
def test_apoio_misto_mostra_o_valor_e_so_o_trecho_aberto(tmp_path, monkeypatch, dias):
    """Um apoio atual aberto basta para o valor; o restrito continua sem trecho."""
    aberta, restrita = "https://example.com/aberta", "https://example.com/fechada"
    d = Dossie(tmp_path / "saida")
    try:
        company = d.empresa("Misto Exemplo", "empresa-dossie")
        telefone = d.afirmar(
            company, "telefone", SEGREDO, run=d.investigacao(), sem_evidencia=True
        )
        for pagina, politica, ha_dias in zip(
            (aberta, restrita), (POLITICA, POLITICA_RESTRITA), dias, strict=True
        ):
            d.coletar(
                company,
                telefone,
                "telefone",
                SEGREDO,
                run=d.investigacao(),
                politica=politica,
                ha_dias=ha_dias,
                pagina=pagina,
            )
    finally:
        d.fechar()
    with TestClient(app_de(tmp_path, monkeypatch, edicao=False)) as c:
        corpo = c.get(ROTA).text
    afirmacao = por_claim(json.loads(corpo))[telefone]
    assert (afirmacao["estado"], afirmacao["valor"]) == ("observado", SEGREDO)
    assert sorted(
        (e["restrita"], e["endereco"] or "") for e in afirmacao["evidencias"]
    ) == [(False, aberta), (True, "")]
    assert restrita not in corpo


def test_evidence_oculta_numa_afirmacao_nao_sai_por_outra(tmp_path, monkeypatch):
    """Um trecho com dois campos: se um deles virou restrito, o trecho não sai."""
    d = Dossie(tmp_path / "saida")
    try:
        company = d.empresa("Trecho Exemplo", "empresa-dossie")
        run = d.investigacao()
        telefone = d.afirmar(company, "telefone", SEGREDO, run=run, sem_evidencia=True)
        horario = d.afirmar(company, "horario", "das 8h", run=run, sem_evidencia=True)
        d.coletar(
            company,
            telefone,
            "telefone",
            SEGREDO,
            run=run,
            ha_dias=5,
            pagina=ENDERECO,
        )
        (antiga,) = d.evidencias.evidencias_do_claim(d.ws, telefone)
        d.evidencias.vincular(d.ws, horario, antiga.evidencia.evidence_id)
        for claim, campo, valor, politica, pagina in (
            (telefone, "telefone", SEGREDO, POLITICA_RESTRITA, ENDERECO),
            (horario, "horario", "das 8h", POLITICA, "https://example.com/unidade"),
        ):
            d.coletar(
                company,
                claim,
                campo,
                valor,
                run=d.investigacao(),
                politica=politica,
                pagina=pagina,
            )
    finally:
        d.fechar()
    with TestClient(app_de(tmp_path, monkeypatch, edicao=False)) as c:
        corpo = c.get(ROTA).text
    lidas = por_claim(json.loads(corpo))
    assert lidas[telefone]["valor"] is None
    assert lidas[horario]["valor"] == "das 8h"
    assert SEGREDO not in corpo


def test_o_cpf_sai_mascarado(api, ids):
    corpo = api.get(ROTA).text
    assert CPF_SINTETICO not in corpo
    assert "***.***.***-**" in por_claim(json.loads(corpo))[ids["cpf"]]["valor"]


def test_oferta_fit_briefing_e_texto_simples(api, ids):
    (oferta,) = ler(api)["ofertas"]
    assert (oferta["oferta_id"], oferta["nome"]) == (
        OFERTA,
        "Automação de processos (n8n)",
    )
    (analise,) = oferta["analises"]
    assert analise["fit_nota"] == 7
    assert analise["fit_evidencias"]
    # O texto vai como foi gravado: quem não o interpreta é a tela.
    assert analise["briefing"]["hipoteses"] == [f"Hipótese: {HIPOTESE}"]
    assert PERGUNTA in analise["briefing"]["perguntas"][0]
    fatos = {f["claim_id"]: f["valor"] for f in analise["briefing"]["fatos"]}
    assert fatos.get(ids["restrito"]) is None


def test_linha_do_tempo_da_investigacao_que_deixou_evidencia(api):
    eventos = ler(api)["linha_do_tempo"]
    assert [(e["investigacao"], e["evento"]) for e in eventos] == [
        (1, "execucao_criada"),
        (1, "execucao_iniciada"),
        (1, "execucao_concluida"),
    ]


def test_outro_workspace_nao_aparece(api, ids, tmp_path):
    # Mesmo id de empresa no outro Workspace, com conteúdo próprio: falha se o filtro sair.
    alheio = Dossie(tmp_path / "saida", ws=OUTRO_WS, prefixo="x")
    alheio.empresa("Alheia Exemplo", ids["company"])
    run = alheio.investigacao()
    claim = alheio.afirmar(ids["company"], "atendimento", "valor alheio", run=run)
    alheio.analisar(ids["company"], [claim], hipotese="Hipótese alheia.")
    so_de_la = alheio.empresa("Só De Lá Exemplo", "so-de-la")
    alheio.fechar()

    corpo = api.get(ROTA).text
    assert "alheio" not in corpo and "alheia" not in corpo
    assert len(json.loads(corpo)["linha_do_tempo"]) == 3
    r = api.get(f"/api/empresas/{so_de_la}/dossie")
    assert (r.status_code, r.json()["detail"]["codigo"]) == (404, "empresa_inexistente")


def test_empresa_sem_nada_gravado(api, tmp_path):
    d = Dossie(tmp_path / "saida", prefixo="v")
    vazia = d.empresa("Vazia Exemplo", "vazia")
    d.fechar()
    assert ler(api, f"/api/empresas/{vazia}/dossie") == {
        "edicao_habilitada": False,
        "afirmacoes": [],
        "ofertas": [],
        "investigacoes": [],
        "investigacoes_total": 0,
        "linha_do_tempo": [],
        "gates": [],
        "cobertura": [],
    }


def test_edicao_desligada_por_padrao(api, ids):
    r = api.post(briefing_de(ids), json=PEDIDO)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (403, "edicao_indisponivel")
    assert ler(api)["ofertas"][0]["analises"][0]["briefing"]["edicoes"] == []


def test_edicao_cria_versao_nova_com_autor(editavel, ids):
    antes = ler(editavel)["ofertas"][0]["analises"][-1]["briefing"]["versao"]
    r = editavel.post(briefing_de(ids), json=PEDIDO)
    assert r.status_code == 200, r.text
    briefing = r.json()["ofertas"][0]["analises"][-1]["briefing"]
    assert briefing["versao"] == antes + 1
    assert [(e["autor"], e["motivo"], e["texto"]) for e in briefing["edicoes"]] == [
        ("Ana Teste", "conferido", "Ligar à tarde.")
    ]
    # Repetir grava outra versão, sem apagar a anterior.
    outra = editavel.post(briefing_de(ids), json=PEDIDO | {"autor": "Bia Teste"}).json()
    edicoes = outra["ofertas"][0]["analises"][-1]["briefing"]["edicoes"]
    assert [e["autor"] for e in edicoes] == ["Ana Teste", "Bia Teste"]


@pytest.mark.parametrize("campo", ["autor", "motivo", "texto"])
def test_edicao_recusa_campo_vazio_sem_gravar(editavel, ids, campo):
    r = editavel.post(briefing_de(ids), json=PEDIDO | {campo: "  "})
    assert (r.status_code, r.json()["detail"]["codigo"]) == (422, "edicao_invalida")
    assert ler(editavel)["ofertas"][0]["analises"][-1]["briefing"]["edicoes"] == []


def test_edicao_no_limite_do_autor(editavel, ids):
    assert (
        editavel.post(briefing_de(ids), json=PEDIDO | {"autor": "a" * 201}).status_code
        == 422
    )
    assert (
        editavel.post(briefing_de(ids), json=PEDIDO | {"autor": "a" * 200}).status_code
        == 200
    )


def test_edicao_de_outra_empresa_ou_inexistente(editavel, ids, tmp_path):
    d = Dossie(tmp_path / "saida", prefixo="v")
    d.empresa("Vizinha Exemplo", "vizinha")
    d.fechar()
    for rota, codigo in (
        (
            f"/api/empresas/vizinha/oportunidades/{ids['oportunidade']}/briefing",
            "oportunidade_inexistente",
        ),
        (
            f"/api/empresas/{ids['company']}/oportunidades/nenhuma/briefing",
            "oportunidade_inexistente",
        ),
        (
            f"/api/empresas/nenhuma/oportunidades/{ids['oportunidade']}/briefing",
            "oportunidade_inexistente",
        ),
    ):
        r = editavel.post(rota, json=PEDIDO)
        assert (r.status_code, r.json()["detail"]["codigo"]) == (404, codigo), rota
