"""#467: o bloqueio de empresa ou unidade alcança o domínio do site lido pela fila.

A leitura de site grava a observação sem alvo: o vínculo vem do Claim. Só dado sintético.
"""

import json

import pytest
from exportacao_suporte import EMAIL, INICIO, SITE, WS_A, WS_B, Banco
from fastapi.testclient import TestClient

from raio_x.cli import ligar_bloqueios
from raio_x.db import sqlite_empresas
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.evidencias import Dimensao, Natureza
from raio_x.evidencias.servico import FONTES_SITE
from raio_x.exportar import Exportacoes, Unidade
from raio_x.listas.bloqueio import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.observacoes import ServicoObservacoes
from raio_x.site import extracao
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao

DOMINIO, OUTRO_DOMINIO = "example.com", "example.org"
OUTRO_EMAIL = "contato@example.org"
CONTATOS = {DOMINIO: EMAIL, OUTRO_DOMINIO: OUTRO_EMAIL}


def ler_site(
    banco, alvo, dominio, *, ws=WS_A, fonte=SITE, pagina=None, valor=None, claim_id=None
):
    """Uma leitura como a do produto: observação sem alvo, Claim com alvo e prova da página."""
    pagina = pagina or f"https://{dominio}/"
    empresas = ServicoEmpresas(banco.arm.empresas, novo_id=lambda: "sem-uso")
    observacoes = ServicoObservacoes(banco.arm.observacoes)
    banco.ativar(ws)
    recurso = empresas.registrar_recurso(ws, "dominio", dominio).entidade
    ocorrencia = observacoes.registrar_ocorrencia(
        ws,
        recurso,
        fonte=fonte,
        referencia_de_origem=pagina,
        execucao="avulsa",
        politica_fonte=SITE,
    ).entidade
    trecho = f"Atendimento sintético de {alvo.id}"
    snapshot = observacoes.registrar_snapshot(
        ws, ocorrencia, f"<p>{trecho}</p>".encode(), capturado_em=INICIO
    ).entidade
    claim_id = claim_id or f"{alvo.id}-{dominio}-{len(pagina)}"
    banco.evidencias.registrar_claim(
        ws,
        alvo=alvo,
        campo="canal_de_atendimento",
        valor=valor or trecho,
        dimensao=Dimensao.COMERCIAL,
        natureza=Natureza.FATO,
        claim_id=claim_id,
    )
    banco.evidencias.registrar_evidencia(
        ws,
        snapshot_id=snapshot.snapshot_id,
        trecho=trecho,
        url_origem=pagina,
        tipo="observado",
        evidence_id=f"ev-{claim_id}",
    )
    banco.evidencias.vincular(ws, claim_id, f"ev-{claim_id}")


def empresa(banco, id_, ws=WS_A):
    ServicoEmpresas(banco.arm.empresas, novo_id=lambda: "sem-uso").registrar_company(
        ws, "Padaria Sintética", company_id=id_
    )
    return Alvo("company", id_)


def unidade(banco, company, ws=WS_A):
    banco.arm.empresas.inserir_estabelecimento(
        ws, "loja-1", company.id, None, None, INICIO.isoformat()
    )
    return Alvo("establishment", "loja-1")


def dominios(banco, *ids, ws=WS_A):
    return banco.arm.empresas.dominios_para_bloqueio(ws, ids, Exportacoes.de_plataforma)


def bloquear(saida, alvo, ws=WS_A):
    banco = Banco(saida / "banco")
    tipo = TipoDeBloqueio(alvo.tipo)
    feito = banco.listas.bloquear(
        ws, tipo, alvo.id, MotivoDoBloqueio.RECLAMACAO, autor="Pessoa"
    )
    banco.arm.fechar()
    return feito


@pytest.fixture
def saida(tmp_path):
    lojas = [
        {
            "id": str(n),
            "url_bruta": f"https://{dominio}/",
            "status": "coletada",
            "contatos": {"telefones": [], "emails": [{"email": email}]},
        }
        for n, (dominio, email) in enumerate(CONTATOS.items(), 1)
    ]
    (tmp_path / "resultado.json").write_text(json.dumps(lojas), encoding="utf-8")
    return tmp_path


def baixar(saida, ws=WS_A):
    app = criar_app(
        saida, dist=saida / "sem-dist", sem_bloqueados=ligar_bloqueios(saida, ws)
    )
    return TestClient(app).get("/api/fila/exportar.csv")


@pytest.fixture
def lidas(saida):
    """Duas empresas, cada uma com o seu site lido e nenhum recurso com alvo."""
    banco = Banco(saida / "banco")
    a, b = empresa(banco, "emp-a"), empresa(banco, "emp-b")
    ler_site(banco, a, DOMINIO)
    ler_site(banco, b, OUTRO_DOMINIO)
    loja = unidade(banco, a)
    banco.arm.fechar()
    return a, b, loja


@pytest.mark.parametrize("qual", [0, 2], ids=["empresa", "unidade"])
def test_issue_467_bloqueio_tira_do_csv_o_site_lido_so_daquela_empresa(
    saida, lidas, qual
):
    bloquear(saida, lidas[qual])

    resposta = baixar(saida)

    assert EMAIL not in resposta.text and OUTRO_EMAIL in resposta.text
    assert resposta.headers["X-Sift-Contatos-Bloqueados"] == "1"


def test_issue_467_site_lido_na_unidade_vale_para_o_bloqueio_da_empresa(saida):
    banco = Banco(saida / "banco")
    a = empresa(banco, "emp-a")
    ler_site(banco, unidade(banco, a), DOMINIO)
    banco.arm.fechar()
    bloquear(saida, a)

    assert EMAIL not in baixar(saida).text


def test_issue_467_desfazer_o_bloqueio_devolve_o_contato(saida, lidas):
    antes = baixar(saida).content
    feito = bloquear(saida, lidas[0])
    assert baixar(saida).content != antes
    banco = Banco(saida / "banco")
    banco.agora = INICIO.replace(hour=13)
    banco.listas.desfazer(WS_A, feito.bloqueio_id, autor="Pessoa")
    banco.arm.fechar()

    assert baixar(saida).content == antes


def test_issue_467_bloqueio_de_outro_workspace_nao_influencia(saida, lidas):
    antes = baixar(saida).content
    banco = Banco(saida / "banco")
    # Mesmo identificador de empresa, com o mesmo site, no outro Workspace.
    ler_site(banco, empresa(banco, "emp-a", WS_B), OUTRO_DOMINIO, ws=WS_B)
    assert dominios(banco, "emp-a") == {"emp-a": (DOMINIO,)}
    assert dominios(banco, "emp-a", ws=WS_B) == {"emp-a": (OUTRO_DOMINIO,)}
    banco.arm.fechar()
    bloquear(saida, lidas[0], WS_B)

    assert baixar(saida).content == antes


@pytest.mark.parametrize(
    "pagina",
    [
        "https://instagram.com/marca",
        "https://wa.me/551155550101",
        "https://mercadolivre.com.br/loja/marca",
    ],
)
def test_issue_467_plataforma_nao_vira_dominio_da_empresa(tmp_path, pagina):
    banco = Banco(tmp_path)
    dominio = pagina.split("/")[2]
    a, b = empresa(banco, "emp-a"), empresa(banco, "emp-b")
    ler_site(banco, a, dominio, pagina=pagina)
    ler_site(banco, b, dominio, pagina=f"{pagina}-b")

    assert dominios(banco, a.id, b.id) == {a.id: (), b.id: ()}


def test_issue_467_agregador_de_links_nao_vira_dominio_da_empresa(
    tmp_path, monkeypatch
):
    # Os agregadores reais só podem aparecer no módulo deles (#170).
    monkeypatch.setattr(extracao, "_AGREGADORES", ("example.net",))
    banco = Banco(tmp_path)
    a = empresa(banco, "emp-a")
    ler_site(banco, a, "example.net", pagina="https://example.net/marca")

    assert dominios(banco, a.id) == {a.id: ()}


def test_issue_467_fonte_de_catalogo_e_prova_que_nao_sustenta_nao_contam(tmp_path):
    banco = Banco(tmp_path)
    a = empresa(banco, "emp-a")
    ler_site(banco, a, DOMINIO, fonte="Google Maps")
    ler_site(banco, a, OUTRO_DOMINIO, valor="Valor que a página não diz")

    assert dominios(banco, a.id) == {a.id: ()}


def test_issue_467_as_fontes_de_pagina_sao_as_mesmas_das_evidencias():
    assert sqlite_empresas.FONTES_SITE == FONTES_SITE


def test_issue_467_pede_varias_empresas_de_uma_vez_e_repete_sem_duplicar(tmp_path):
    banco = Banco(tmp_path)
    a = empresa(banco, "emp-a")
    ler_site(banco, a, DOMINIO)
    ler_site(banco, a, DOMINIO, pagina=f"https://{DOMINIO}/contato")

    assert dominios(banco, a.id, a.id, "inexistente") == {
        a.id: (DOMINIO,),
        "inexistente": (),
    }
    assert dominios(banco) == {}


def consultas(banco, leitura):
    vistas: list[str] = []
    banco.arm.tx.set_trace_callback(vistas.append)
    leitura()
    banco.arm.tx.set_trace_callback(None)
    return vistas


def test_issue_467_consultas_nao_crescem_com_as_empresas(tmp_path):
    banco = Banco(tmp_path)
    ids = [f"emp-{n}" for n in range(12)]
    for n, id_ in enumerate(ids):
        ler_site(banco, empresa(banco, id_), DOMINIO, pagina=f"https://{DOMINIO}/{n}")

    uma = consultas(banco, lambda: dominios(banco, ids[0]))
    todas = consultas(banco, lambda: dominios(banco, *ids))

    assert len(uma) == len(todas) >= 1


def test_issue_467_a_lista_de_empresas_nao_le_claims(tmp_path):
    banco = Banco(tmp_path)
    a = empresa(banco, "emp-a")
    ler_site(banco, a, DOMINIO)
    porta, campos = banco.arm.empresas, ("canal_de_atendimento",)
    alvos = [(a.tipo, a.id)]

    for leitura in (
        lambda: porta.ler_base(WS_A, campos),
        lambda: porta.ler_dos_alvos(WS_A, alvos, campos),
    ):
        assert not [c for c in consultas(banco, leitura) if "FROM claim k" in c]
        assert leitura()["claims"] == []
    assert porta.ler_empresa(WS_A, a.id, campos)["claims"]


def test_issue_467_previa_da_entrega_mostra_bloqueado_pelo_dominio_do_site(tmp_path):
    banco = Banco(tmp_path)
    a = empresa(banco, "emp-a")
    ler_site(banco, a, DOMINIO)
    banco.listas.bloquear(
        WS_A,
        TipoDeBloqueio.DOMINIO,
        DOMINIO,
        MotivoDoBloqueio.RECLAMACAO,
        autor="Pessoa",
    )

    previa = banco.exportacoes.previa(WS_A, [Unidade(a, "oferta-1")])

    (membro,) = previa.membros
    assert (membro.motivo.value, membro.detalhe) == ("bloqueado", "dominio")


@pytest.mark.parametrize(
    "terceiro",
    ["https://example.net/marca", "https://example.net/"],
    ids=["pela-pagina", "pelo-dominio"],
)
def test_issue_489_cada_filtro_de_plataforma_basta_sozinho(tmp_path, terceiro):
    banco = Banco(tmp_path)
    a = empresa(banco, "emp-a")
    ler_site(banco, a, "example.net", pagina="https://example.net/marca")

    achados = banco.arm.empresas.dominios_para_bloqueio(
        WS_A, [a.id], lambda url: url == terceiro
    )

    assert achados == {a.id: ()}


def test_issue_489_claim_de_outro_workspace_com_o_mesmo_id_nao_liga_a_pagina(tmp_path):
    banco = Banco(tmp_path)
    b = empresa(banco, "emp-b")
    ler_site(banco, b, OUTRO_DOMINIO, claim_id="claim-igual")
    a = empresa(banco, "emp-a")
    ler_site(
        banco, empresa(banco, "emp-a", WS_B), DOMINIO, ws=WS_B, claim_id="claim-igual"
    )

    assert dominios(banco, a.id, b.id) == {a.id: (), b.id: (OUTRO_DOMINIO,)}


def test_issue_489_a_busca_de_dominios_parte_das_empresas_pedidas(tmp_path):
    banco = Banco(tmp_path)
    a = empresa(banco, "emp-a")
    ler_site(banco, a, DOMINIO)
    (consulta,) = [
        c for c in consultas(banco, lambda: dominios(banco, a.id)) if "claim k" in c
    ]

    plano = [x[3] for x in banco.arm.tx.execute(f"EXPLAIN QUERY PLAN {consulta}")]

    # O Claim é procurado pelo alvo; pelo Workspace só, leria todos os Claims dele.
    (do_claim,) = [p for p in plano if p.startswith(("SEARCH k ", "SCAN k"))]
    assert "alvo_id=?" in do_claim
