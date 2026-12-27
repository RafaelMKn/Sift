"""#467: da leitura de site pela fila ao bloqueio no CSV e na prévia. Só dado sintético.

O site é o servidor local de `test_ler_sites`; a empresa só se liga ao domínio pelo Claim.
"""

import json

import pytest
from fastapi.testclient import TestClient
from prospeccao_sintetica import publicar_catalogo
from test_investigacao_servico import A
from test_ler_sites import (  # noqa: F401 — as fixtures valem aqui também.
    WS,
    aguardar_fim,
    argumentos,
    fila,
    ler_pela_cli,
    real,
    sem_conexao_externa,
    site_local,
)

from raio_x import cli
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.evidencias import ServicoEvidencias
from raio_x.execucao.analise import fonte_restrita_por_politica
from raio_x.exportar import Exportacoes, Finalidade, Unidade
from raio_x.frescor import PoliticaFrescor
from raio_x.listas.bloqueio import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.listas.servico import ListasGravadas

pytestmark = [pytest.mark.integracao, pytest.mark.enable_socket]

EMAIL, OUTRO_EMAIL = "contato@example.com", "contato@example.org"
PAGINA = (
    '<html><head><script type="application/ld+json">'
    '{"@type":"Organization","name":"Marca Exemplo","legalName":"Exemplo Ltda"}'
    "</script></head><body><p>Telefone comercial: (11) 5555-0177</p></body></html>"
)


@pytest.fixture
def lido(tmp_path, site_local):  # noqa: F811
    """A fila leu o site de uma empresa; devolve `(saida, company_id)`."""
    site_local.rotas[A, "/"] = 200, {"Content-Type": "text/html"}, PAGINA.encode()
    run, *_ = fila(tmp_path)
    ler_pela_cli(tmp_path, real(site_local)[0])
    aguardar_fim(tmp_path, run, com_analise=True)
    lojas = [
        {
            "id": str(n),
            "url_bruta": f"https://{dominio}/",
            "status": "coletada",
            "contatos": {"telefones": [], "emails": [{"email": email}]},
        }
        for n, (dominio, email) in enumerate(
            ((A, EMAIL), ("example.org", OUTRO_EMAIL)), 1
        )
    ]
    (tmp_path / "resultado.json").write_text(json.dumps(lojas), encoding="utf-8")
    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path)) as arm:
        (linha,) = arm.tx.execute(
            "SELECT company_id FROM company WHERE workspace_id = ?", (WS,)
        ).fetchall()
        # O vínculo não existe por leitura com alvo (ADR 0010).
        assert not arm.tx.execute(
            "SELECT 1 FROM field_observation WHERE alvo_tipo IS NOT NULL"
        ).fetchall()
    return tmp_path, linha[0]


def _listas(arm):
    return ListasGravadas(arm.listas, vigente=lambda *_: None, contatos=lambda *_: None)


def bloquear(saida, tipo, valor):
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        _listas(arm).bloquear(
            WS, tipo, valor, MotivoDoBloqueio.RECLAMACAO, autor="Pessoa"
        )


def previa(saida, company_id):
    """O motivo na prévia e na entrega, que têm de ser o mesmo."""
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        listas = _listas(arm)
        servico = Exportacoes(
            arm.exportacoes,
            empresas=arm.empresas,
            evidencias=ServicoEvidencias(
                arm.evidencias,
                arm.observacoes,
                fonte_restrita=fonte_restrita_por_politica,
            ),
            frescor=PoliticaFrescor.ler(),
            fonte_restrita=fonte_restrita_por_politica,
            vigente=lambda *_: None,
            analise=lambda *_: None,
            bloqueios=lambda ws: [
                g.bloqueio for g in listas.historico_de_bloqueios(ws)
            ],
        )
        unidade = Unidade(Alvo("company", company_id), "oferta-1")
        (membro,) = servico.previa(WS, [unidade]).membros
        entrega = servico.gerar(
            WS, [unidade], finalidade=Finalidade.PROSPECCAO_COMERCIAL, autor="Pessoa"
        )
        (entregue,) = entrega.previa.membros
    assert (entregue.motivo, entregue.detalhe) == (membro.motivo, membro.detalhe)
    return membro.motivo.value, membro.detalhe


def test_issue_467_dominio_bloqueado_aparece_bloqueado_na_previa_e_na_entrega(lido):
    saida, company_id = lido
    assert previa(saida, company_id) == ("sem_qualificacao", None)

    bloquear(saida, TipoDeBloqueio.DOMINIO, A)

    assert previa(saida, company_id) == ("bloqueado", "dominio")


@pytest.mark.parametrize("com_catalogo", [False, True], ids=["sem", "com"])
def test_issue_467_empresa_bloqueada_sai_sem_contato_no_csv_do_app(lido, com_catalogo):
    saida, company_id = lido
    args = argumentos(saida, ler_sites=False)
    if com_catalogo:
        args.catalogo = saida / "catalogo"
        publicar_catalogo(args.catalogo)

    def baixar():
        app = cli._app_da_web(args, cli.ligar_execucao_web(saida))
        with TestClient(app) as c:
            return c.get("/api/fila/exportar.csv")

    antes = baixar()
    assert EMAIL in antes.text and antes.headers["X-Sift-Contatos-Bloqueados"] == "0"

    bloquear(saida, TipoDeBloqueio.COMPANY, company_id)

    depois = baixar()
    assert EMAIL not in depois.text and OUTRO_EMAIL in depois.text
    assert depois.headers["X-Sift-Contatos-Bloqueados"] == "1"


def test_issue_467_o_dominio_lido_nao_aparece_na_pagina_na_lista_nem_no_dossie(lido):
    saida, company_id = lido
    args = argumentos(saida, ler_sites=False)
    base = f"/api/empresas/{company_id}"

    def ler():
        app = cli._app_da_web(args, cli.ligar_execucao_web(saida))
        with TestClient(app) as c:
            respostas = [c.get(u) for u in ("/api/empresas", base, f"{base}/dossie")]
        assert [r.status_code for r in respostas] == [200, 200, 200]
        return [r.json() for r in respostas]

    lista, pagina, dossie = ler()
    assert A not in json.dumps([lista, pagina])
    assert pagina["recursos"] == []
    # No dossiê, o endereço só aparece na prova, como antes do bloqueio por ele.
    sem_provas = [{**a, "evidencias": []} for a in dossie["afirmacoes"]]
    assert A not in json.dumps(sem_provas)

    assert "551155550177" in json.dumps(dossie)

    bloquear(saida, TipoDeBloqueio.COMPANY, company_id)

    # #431: a empresa bloqueada perde o contato no dossiê, e o endereço lido segue fora.
    lista_depois, pagina_depois, dossie_depois = ler()
    assert [lista_depois, pagina_depois] == [lista, pagina]
    sem_provas = [{**a, "evidencias": []} for a in dossie_depois["afirmacoes"]]
    assert A not in json.dumps(sem_provas)
    texto = json.dumps(dossie_depois)
    assert "551155550177" not in texto and "5555-0177" not in texto


def test_issue_467_lista_de_pesquisa_marca_e_recusa_o_site_lido(lido):
    saida, company_id = lido
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        arm.empresas.inserir_estabelecimento(
            WS, "loja-1", company_id, None, None, "2026-12-01T00:00:00+00:00"
        )
        ServicoEmpresas(arm.empresas, novo_id=lambda: "sem-uso").registrar_company(
            WS, "Outra Sintética", company_id="outra"
        )
    args = argumentos(saida, ler_sites=False)
    leads = [
        {"alvo_tipo": tipo, "alvo_id": alvo_id, "escopo": "geral"}
        for tipo, alvo_id in (
            ("company", company_id),
            ("establishment", "loja-1"),
            ("company", "outra"),
        )
    ]
    lista = "/api/listas/lista-1"

    with TestClient(cli._app_da_web(args, cli.ligar_execucao_web(saida))) as c:

        def marcados():
            itens = c.get(f"{lista}/pesquisa").json()["itens"]
            return {x["alvo_id"] for x in itens if x["bloqueado"]}

        nova = {"list_id": "lista-1", "nome": "Lista", "oferta_id": "oferta-1"}
        assert c.post("/api/listas", json=nova).status_code == 200
        pedido = {"motivo": "selecao", "leads": leads}
        assert c.post(f"{lista}/leads", json=pedido).status_code == 200
        assert marcados() == set()

        pedido = {"tipo": "dominio", "valor": A, "motivo": "pedido_do_contato"}
        bloqueio = c.post("/api/bloqueios", json=pedido).json()["bloqueio_id"]

        assert marcados() == {company_id, "loja-1"}
        recusa = c.post(f"{lista}/entregas", json={"leads": leads})
        assert recusa.status_code == 409 and A not in recusa.text
        assert [x["alvo_id"] for x in recusa.json()["detail"]["leads"]] == [
            company_id,
            "loja-1",
        ]

        assert c.post(f"/api/bloqueios/{bloqueio}/desfazer").status_code == 200
        assert marcados() == set()
        assert c.post(f"{lista}/entregas", json={"leads": leads}).status_code == 200
