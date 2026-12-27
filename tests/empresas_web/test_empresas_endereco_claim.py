"""#458: razão social de site restrita, ou com CPF, oculta o endereço. Só dado sintético.

A razão social entra pela leitura de site de verdade (`claims_site.registrar`, sem alvo na
observação); o endereço vem de outra fonte, aberta.
"""

import json
from datetime import timedelta

import pytest
from base_sintetica import (
    AGORA,
    CPF_SINTETICO,
    OUTRO_WS,
    WS,
    Base,
    company,
    unidade,
)
from dossie_sintetico import Dossie
from fastapi.testclient import TestClient
from test_empresas_dossie_endereco import (
    CADASTRO,
    ID,
    RAZAO,
    RUA,
    conferir_oculto,
    conferir_visivel,
    respostas,
    semear,
)

from raio_x.claims_site import registrar
from raio_x.cli import ligar_empresas
from raio_x.frescor import PoliticaFrescor
from raio_x.site.extracao import extrair
from raio_x.web import empresas as rotas
from raio_x.web import empresas_dossie
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao

SITE = "https://example.com/quem-somos"
OUTRA_PAGINA = "https://example.com/termos"
DO_SITE = "politica-do-site"
DA_OUTRA = "politica-da-outra-pagina"


@pytest.fixture
def vedadas():
    """As políticas que passaram a restritas depois da leitura."""
    return set()


@pytest.fixture
def cliente(tmp_path, monkeypatch, vedadas):
    monkeypatch.setattr(rotas, "_agora", lambda: AGORA)
    empresas = ligar_empresas(
        tmp_path / "saida", fonte_restrita=lambda politica: politica in vedadas
    )
    app = criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", empresas=empresas)
    with TestClient(app) as c:
        yield c


def preparar(saida, onde="company"):
    """Endereço de outra fonte na afirmação (dossiê) e na unidade (página)."""
    ids = semear(saida, onde=onde)
    with Base(saida, _ids=iter(range(7000, 7999))) as base:
        (loja,) = base._arm.empresas.listar_estabelecimentos(WS, ID)
        base.ler(
            unidade(loja["establishment_id"]),
            "rfb",
            politica=CADASTRO,
            endereco=RUA,
        )
    return ids, {
        "company": company(ID),
        "establishment": unidade(loja["establishment_id"]),
    }


def ler_site(
    saida,
    alvo,
    razao=RAZAO,
    *,
    ha_dias=2,
    pagina=SITE,
    politica=DO_SITE,
    ws=WS,
    contatos=False,
):
    """Uma leitura de página institucional, pelo caminho que o produto usa."""
    no = {"@type": "Organization", "name": "Marca Exemplo", "legalName": razao}
    corpo = ""
    if contatos:
        no["address"] = "Rua Sintetica do Site, 100"
        corpo = (
            "<p>Telefone comercial: (11) 5555-0177</p>"
            "<p>Escreva para contato@empresa.example hoje</p>"
        )
    html = (
        "<html><head><title>Exemplo</title>"
        f'<script type="application/ld+json">{json.dumps(no)}</script></head>'
        f"<body><p>{ha_dias}</p>{corpo}</body></html>"
    )
    d = Dossie(saida, ws, prefixo=f"s{ha_dias}{len(pagina)}{alvo.id[-4:]}")
    try:
        recurso = d.empresas.registrar_recurso(ws, "dominio", "example.com").entidade
        ocorrencia = d.observacoes.registrar_ocorrencia(
            ws,
            recurso,
            fonte="site",
            referencia_de_origem=pagina,
            execucao=d.investigacao(),
            politica_fonte=politica,
        ).entidade
        # Microssegundos, como o relógio real grava.
        snapshot = d.observacoes.registrar_snapshot(
            ws,
            ocorrencia,
            html.encode(),
            capturado_em=AGORA - timedelta(days=ha_dias, microseconds=-137),
        ).entidade
        resultado = registrar(
            ws,
            extrair(pagina, html),
            alvo,
            snapshot=snapshot,
            ocorrencia=ocorrencia,
            recurso=recurso,
            evidencias=d.evidencias,
            observacoes=d.observacoes,
            empresas=d.empresas,
            fonte_restrita=lambda _: False,
        )
        assert "razao_social" in {r.campo for r in resultado.registradas}, resultado
    finally:
        d.fechar()


def conferir_tudo_visivel(cliente, ids):
    conferir_visivel(cliente, ids)
    pagina, _ = respostas(cliente)
    assert RUA in pagina.text


@pytest.mark.parametrize("da_razao", ["company", "establishment"])
@pytest.mark.parametrize("do_endereco", ["company", "establishment"])
def test_issue_458_fonte_da_razao_social_que_fecha_depois_oculta_o_endereco(
    tmp_path, cliente, vedadas, da_razao, do_endereco
):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida, do_endereco)
    ler_site(saida, alvos[da_razao])
    assert all(RUA in r.text for r in respostas(cliente))

    vedadas.add(DO_SITE)

    conferir_oculto(cliente, ids, do_endereco)


@pytest.mark.parametrize("da_razao", ["company", "establishment"])
def test_issue_458_cpf_no_claim_de_razao_social_oculta_o_endereco(
    tmp_path, cliente, da_razao
):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    ler_site(saida, alvos[da_razao], f"Exemplo {CPF_SINTETICO}")
    conferir_oculto(cliente, ids)


@pytest.mark.parametrize("outra_razao", [RAZAO, "Outra Razao Exemplo Ltda"])
def test_issue_458_outra_pagina_aberta_nao_libera_o_endereco(
    tmp_path, cliente, vedadas, outra_razao
):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    ler_site(saida, alvos["company"], ha_dias=5)
    ler_site(
        saida,
        alvos["company"],
        outra_razao,
        ha_dias=1,
        pagina=OUTRA_PAGINA,
        politica=DA_OUTRA,
    )
    vedadas.add(DO_SITE)
    conferir_oculto(cliente, ids)


def test_issue_458_razao_social_de_site_aberta_e_sem_cpf_mantem_o_endereco(
    tmp_path, cliente
):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    ler_site(saida, alvos["company"])
    conferir_tudo_visivel(cliente, ids)


@pytest.mark.parametrize("nova_razao", [RAZAO, "Outra Razao Exemplo Ltda"])
def test_issue_458_leitura_aberta_mais_nova_da_mesma_pagina_volta_a_mostrar(
    tmp_path, cliente, vedadas, nova_razao
):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    ler_site(saida, alvos["company"], ha_dias=5)
    ler_site(saida, alvos["company"], nova_razao, ha_dias=1, politica=DA_OUTRA)
    vedadas.add(DO_SITE)
    conferir_tudo_visivel(cliente, ids)


def test_issue_458_leitura_restrita_mais_nova_da_mesma_pagina_oculta(
    tmp_path, cliente, vedadas
):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    ler_site(saida, alvos["company"], ha_dias=5, politica=DA_OUTRA)
    ler_site(saida, alvos["company"], ha_dias=1)
    vedadas.add(DO_SITE)
    conferir_oculto(cliente, ids)


def test_issue_458_leitura_nova_sem_cpf_da_mesma_pagina_volta_a_mostrar(
    tmp_path, cliente
):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    ler_site(saida, alvos["company"], f"Exemplo {CPF_SINTETICO}", ha_dias=5)
    ler_site(saida, alvos["company"], ha_dias=1)
    conferir_tudo_visivel(cliente, ids)


def test_issue_458_leitura_sem_cpf_de_outra_pagina_nao_libera(tmp_path, cliente):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    ler_site(saida, alvos["company"], f"Exemplo {CPF_SINTETICO}", ha_dias=5)
    ler_site(saida, alvos["company"], ha_dias=1, pagina=OUTRA_PAGINA)
    conferir_oculto(cliente, ids)


def afirmar_razao(saida, alvo, campo="razao_social", valor=RAZAO, **outros):
    d = Dossie(saida, prefixo="r")
    try:
        return d.afirmar(
            alvo.id,
            campo,
            valor,
            run=d.investigacao(),
            alvo=alvo,
            politica=DO_SITE,
            **outros,
        )
    finally:
        d.fechar()


def test_issue_458_claim_sem_prova_com_cpf_oculta(tmp_path, cliente):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    afirmar_razao(
        saida,
        alvos["company"],
        valor=f"Exemplo {CPF_SINTETICO}",
        sem_evidencia=True,
    )
    conferir_oculto(cliente, ids)


def test_issue_458_cpf_na_correcao_do_claim_oculta(tmp_path, cliente):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    claim = afirmar_razao(saida, alvos["company"], sem_evidencia=True)
    d = Dossie(saida, prefixo="v")
    try:
        d.evidencias.registrar_revisao(
            WS,
            claim,
            revisor="revisor sintetico",
            motivo="correcao sintetica",
            valor_corrigido=f"Exemplo {CPF_SINTETICO}",
        )
    finally:
        d.fechar()
    conferir_oculto(cliente, ids)


def test_issue_458_claim_restrito_de_outro_campo_nao_oculta(tmp_path, cliente, vedadas):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    afirmar_razao(saida, alvos["company"], "nome_fantasia", "Marca Exemplo")
    vedadas.add(DO_SITE)
    conferir_tudo_visivel(cliente, ids)


def test_issue_458_claim_restrito_de_outra_empresa_nao_oculta(
    tmp_path, cliente, vedadas
):
    saida = tmp_path / "saida"
    ids, _ = preparar(saida)
    d = Dossie(saida, prefixo="o")
    try:
        outra = d.empresa("Outra Empresa Exemplo")
    finally:
        d.fechar()
    ler_site(saida, company(outra))
    vedadas.add(DO_SITE)
    conferir_tudo_visivel(cliente, ids)


def test_issue_458_outro_workspace_nao_influencia(tmp_path, cliente, vedadas):
    saida = tmp_path / "saida"
    ids, _ = preparar(saida)
    d = Dossie(saida, OUTRO_WS, prefixo="w")
    try:
        d.empresa("Endereco Exemplo", ID)
    finally:
        d.fechar()
    ler_site(saida, company(ID), ws=OUTRO_WS)
    ler_site(saida, company(ID), f"Exemplo {CPF_SINTETICO}", ha_dias=1, ws=OUTRO_WS)
    vedadas.add(DO_SITE)
    conferir_tudo_visivel(cliente, ids)


def test_issue_458_contatos_e_endereco_da_leitura_de_site_seguem_fora_da_pagina(
    tmp_path, cliente
):
    saida = tmp_path / "saida"
    ids, alvos = preparar(saida)
    ler_site(saida, alvos["company"], contatos=True)
    pagina, _ = respostas(cliente)
    for do_site in ("Rua Sintetica do Site", "5555-0177", "contato@empresa.example"):
        assert do_site not in pagina.text
    conferir_tudo_visivel(cliente, ids)


def test_issue_458_dossie_sem_a_regra_ligada_nao_mostra_o_endereco(tmp_path):
    """O padrão seguro de `BaseDoDossie`, sem a página para decidir."""
    saida = tmp_path / "saida"
    ids, _ = preparar(saida)
    ligada = ligar_empresas(saida).dossie
    solta = empresas_dossie.BaseDoDossie(
        ligada.abrir, ligada.ofertas, ligada.fonte_restrita
    )
    lido = empresas_dossie.montar(
        solta, WS, ID, politica=PoliticaFrescor.ler(), agora=lambda: AGORA
    )
    assert lido is not None and RUA not in lido.model_dump_json()
    (endereco,) = [a for a in lido.afirmacoes if a.claim_id == ids["endereco"]]
    assert (endereco.valor, endereco.estado) == (None, "restrito")
