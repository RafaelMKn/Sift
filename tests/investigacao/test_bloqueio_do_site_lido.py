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
from raio_x.empresas import Alvo
from raio_x.evidencias import ServicoEvidencias
from raio_x.execucao.analise import fonte_restrita_por_politica
from raio_x.exportar import Exportacoes, Unidade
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
    return membro.motivo.value, membro.detalhe


def test_issue_467_dominio_bloqueado_aparece_bloqueado_na_previa(lido):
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
