"""A base de empresas pelo ponto de entrada de verdade (#322): `raio-x web`, OpenAPI e falhas do banco."""

import json
import re
from argparse import Namespace

import jsonschema
import pytest
from base_sintetica import CPF_SINTETICO, MASCARA, company
from fastapi.testclient import TestClient

from raio_x import cli
from raio_x.db import sqlite_empresas
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.erros import BancoOcupado, ErroPersistencia
from raio_x.migracao_beta import POLITICA_FONTE, WORKSPACE_BETA, migrar
from raio_x.pistas import politica as politica_das_pistas
from raio_x.web.app import criar_app
from raio_x.web.empresas_leitura import BaseDeEmpresas

pytestmark = pytest.mark.integracao
LISTA, DETALHE = "/api/empresas", "/api/empresas/{company_id}"


@pytest.fixture
def servido(tmp_path, monkeypatch):
    """O app que `raio-x web` entrega ao servidor, com a subida do servidor trocada por uma captura."""
    import uvicorn

    apps = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **_: apps.append(app))
    monkeypatch.delenv("SIFT_CATALOGO_RAIZ", raising=False)
    monkeypatch.setenv("RAIO_X_WEB_DIST", str(tmp_path / "sem-dist"))

    def abrir(*extras):
        assert cli.main(["web", "--saida", str(tmp_path / "saida"), *extras]) == 0
        return TestClient(apps[-1])

    return abrir


def test_raio_x_web_le_as_empresas_gravadas_no_banco_da_saida(base, servido):
    id_ = base.empresa(f"Servida Exemplo {CPF_SINTETICO}")
    base.ler(company(id_), uf="SP")
    with servido() as c:
        lista, detalhe = c.get(LISTA), c.get(f"{LISTA}/{id_}")
    assert lista.json()["total"] == 1
    assert detalhe.json()["nome"]["valor"] == f"Servida Exemplo {MASCARA}"
    assert CPF_SINTETICO not in lista.text + detalhe.text


def test_com_catalogo_configurado_a_base_continua_ligada(base, servido, tmp_path):
    base.empresa("Servida Exemplo")
    with servido("--catalogo", str(tmp_path / "catalogo")) as c:
        assert c.get(LISTA).json()["total"] == 1


def test_raio_x_web_sem_nada_gravado_abre_a_base_vazia(servido):
    with servido() as c:
        assert c.get(LISTA).json()["total_na_base"] == 0


def test_lead_migrado_do_beta_chega_a_base_com_o_dominio_e_a_origem(tmp_path, servido):
    """A migração é o caminho que grava Company hoje: o que ela grava aparece na leitura."""
    saida = tmp_path / "saida"
    saida.mkdir()
    (saida / "md").mkdir()
    (saida / "md" / "001.md").write_text(
        "# Exemplo\nLigue (11) 5555-0101\n", encoding="utf-8"
    )
    url = "https://www.example.com/"
    registro = {
        "id": "1",
        "url_bruta": url,
        "url_limpa": url,
        "status_coleta": "ok",
        "evidencia": {"fonte": url, "arquivo": "md/001.md"},
        "coletado_em": "2026-12-01T10:05:00+00:00",
    }
    (saida / "resultado.json").write_text(json.dumps([registro]), encoding="utf-8")
    migrar(saida, backup=tmp_path / "antes.tar.gz")
    with servido() as c:
        (item,) = c.get(LISTA).json()["itens"]
        corpo = c.get(f"{LISTA}/{item['company_id']}").json()
        assert c.get(LISTA, params={"origem": "migracao_beta"}).json()["total"] == 1
    # O id vai no caminho da rota: é um hash, sem domínio nem contato do Lead.
    assert re.fullmatch(r"[0-9a-f]{32}", item["company_id"])
    assert "migracao_beta" in item["origens"]
    assert item["nome"]["fonte"] == "migracao_beta"
    assert [(x["tipo"], x["valor"]) for x in corpo["recursos"]] == [
        ("dominio", "example.com")
    ]
    # A migração só dá alvo ao contato quando a Evidence cita um apelido: sem alvo, ele não é da empresa.
    assert corpo["contatos"] == []


def test_a_politica_da_migracao_e_a_mesma_nos_dois_lados():
    assert sqlite_empresas.POLITICA_DA_MIGRACAO == POLITICA_FONTE
    assert politica_das_pistas.POLITICA_DA_MIGRACAO == POLITICA_FONTE
    assert cli.ligar_empresas("saida-que-nao-existe").workspace_id == WORKSPACE_BETA


def test_ler_a_base_nao_grava_nada(base, cliente, tmp_path):
    id_ = base.empresa("Leitura Exemplo")
    base.ler(company(id_), uf="SP")

    def linhas():
        with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path / "saida")) as arm:
            return list(arm.tx.iterdump())

    antes = linhas()
    assert cliente.get(LISTA).status_code == 200
    assert cliente.get(f"{LISTA}/{id_}").status_code == 200
    assert linhas() == antes


# ---------------------------------------------------------------------- contrato
def _conferir(spec, resposta, modelo, vistos):
    codigo = str(resposta.status_code)
    respostas = spec["paths"][modelo]["get"]["responses"]
    assert codigo in respostas, f"{modelo} devolveu {codigo}, que o OpenAPI não declara"
    esquema = respostas[codigo]["content"]["application/json"]["schema"]
    jsonschema.validate(resposta.json(), {**esquema, "components": spec["components"]})
    vistos.setdefault(modelo, set()).add(codigo)


def _que_falha(erro):
    def abrir():
        raise erro

    return BaseDeEmpresas(WORKSPACE_BETA, abrir)


def test_toda_resposta_esta_no_openapi_e_todo_codigo_declarado_acontece(
    base, cliente, tmp_path
):
    id_ = base.empresa("Contrato Exemplo")
    base.ler(company(id_), uf="SP", email="contato@example.com")
    spec = cliente.app.openapi()
    vistos = {}
    _conferir(spec, cliente.get(LISTA), LISTA, vistos)
    _conferir(spec, cliente.get(LISTA, params={"uf": "ZZ"}), LISTA, vistos)
    _conferir(spec, cliente.get(LISTA, params={"tamanho": "x"}), LISTA, vistos)
    _conferir(spec, cliente.get(f"{LISTA}/{id_}"), DETALHE, vistos)
    _conferir(spec, cliente.get(f"{LISTA}/nao-existe"), DETALHE, vistos)
    for ligacao, codigo in (
        (None, (503, "empresas_indisponiveis")),
        (_que_falha(BancoOcupado("detalhe interno")), (503, "banco_ocupado")),
        (_que_falha(ErroPersistencia("detalhe interno")), (500, "leitura_falhou")),
    ):
        app = criar_app(tmp_path / "s", dist=tmp_path / "sem-dist", empresas=ligacao)
        with TestClient(app) as c:
            for caminho, modelo in ((LISTA, LISTA), (f"{LISTA}/{id_}", DETALHE)):
                r = c.get(caminho)
                assert (r.status_code, r.json()["detail"]["codigo"]) == codigo
                assert "detalhe interno" not in r.text
                _conferir(spec, r, modelo, vistos)
    for modelo, codigos in vistos.items():
        assert codigos == set(spec["paths"][modelo]["get"]["responses"])


def test_a_rota_so_aceita_leitura(cliente):
    for metodo in ("post", "put", "patch", "delete"):
        assert getattr(cliente, metodo)(LISTA).status_code == 405


def test_app_da_web_liga_o_mesmo_workspace_nos_dois_ramos(tmp_path):
    for catalogo in (None, str(tmp_path / "catalogo")):
        a = Namespace(saida=tmp_path / "saida", host="127.0.0.1", catalogo=catalogo)
        with TestClient(cli._app_da_web(a, None)) as c:
            assert c.get(LISTA).status_code == 200
