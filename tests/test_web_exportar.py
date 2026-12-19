"""Contrato HTTP de exportação da fila, sem executar coleta ou verificação."""

import csv
import io
import json
from datetime import datetime, UTC

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from raio_x.lotes import HistoricoLotes  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402

ROTA = "/api/fila/exportar.csv"
CABECALHO = (
    "id;dominio;url_bruta;url_final;status;tipo_negocio;potencial;segmento;porte;"
    "dimensoes_liberadas;telefones;whatsapps;emails;top_fit;pendencias;motivo_status\r\n"
)


@pytest.fixture
def cliente(tmp_path):
    with TestClient(criar_app(tmp_path, dist=tmp_path / "sem-dist")) as c:
        yield c


def _gravar_resultado(pasta, *registros):
    (pasta / "resultado.json").write_text(json.dumps(registros), encoding="utf-8")


def test_exporta_fila_da_raiz_com_formato_de_download(cliente, tmp_path):
    _gravar_resultado(
        tmp_path,
        {"id": "2", "url_bruta": "https://b.example/", "status_coleta": "duplicada"},
        {
            "id": "1",
            "url_bruta": "https://a.example/",
            "status_coleta": "ok",
            "liberacao": {"liberadas": ["comercial"]},
        },
    )
    antes = datetime.now(UTC).date()
    resposta = cliente.get(ROTA)
    depois = datetime.now(UTC).date()

    assert resposta.status_code == 200, resposta.text
    assert resposta.headers["Content-Type"] == "text/csv; charset=utf-8"
    assert resposta.headers["Content-Disposition"] in {
        f'attachment; filename="sift-resultado-{dia:%Y%m%d}.csv"'
        for dia in (antes, depois)
    }
    assert resposta.content == b"\xef\xbb\xbf" + (
        CABECALHO
        + "1;a.example;https://a.example/;;liberada;;;;;;;;;;;\r\n"
        + "2;b.example;https://b.example/;;duplicada;;;;;;;;;;;\r\n"
    ).encode("utf-8")


def _linhas(resposta):
    assert resposta.status_code == 200, resposta.text
    texto = resposta.content.decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(texto), delimiter=";"))


def test_combina_filtros_da_fila(cliente, tmp_path):
    def registro(
        id_, *, dominio="loja.example", segmento="Varejo", porte="medio", liberada=True
    ):
        return {
            "id": id_,
            "url_bruta": f"https://{dominio}/{id_}",
            "status_coleta": "ok" if liberada else "duplicada",
            "liberacao": {"liberadas": ["comercial"]} if liberada else {},
            "analise": {"segmento_porte": {"segmento": segmento, "porte": porte}},
        }

    _gravar_resultado(
        tmp_path,
        registro("1"),
        registro("2", liberada=False),
        registro("3", dominio="outra.example"),
        registro("4", segmento="Saúde"),
        registro("5", porte="micro"),
    )
    resposta = cliente.get(
        ROTA,
        params={
            "filtro": "liberadas",
            "q": " LOJA.EXAMPLE ",
            "segmento": "varejo",
            "porte": "medio",
        },
    )

    assert [linha["id"] for linha in _linhas(resposta)] == ["1"]

    sem_correspondencias = cliente.get(ROTA, params={"q": "não existe"})
    assert sem_correspondencias.status_code == 200
    assert sem_correspondencias.content == b"\xef\xbb\xbf" + CABECALHO.encode("utf-8")


@pytest.mark.parametrize(
    ("campo", "valor", "detail"),
    [
        ("filtro", "inventado", "Filtro inválido: 'inventado'"),
        ("porte", "gigante", "Porte inválido: 'gigante'"),
    ],
)
def test_rejeita_filtro_invalido_mesmo_com_fila_vazia(cliente, campo, valor, detail):
    resposta = cliente.get(ROTA, params={campo: valor})

    assert resposta.status_code == 422
    assert resposta.json() == {"detail": detail}


def test_exporta_lote_ativo_ou_lote_especifico_sem_trocar_o_ativo(cliente, tmp_path):
    historico = HistoricoLotes(tmp_path)
    lotes = {}
    for id_ in ("antigo", "atual"):
        lote = historico.registrar(f"{id_}.csv", 1, 0, "url")
        _gravar_resultado(
            tmp_path / lote["pasta"], {"id": id_, "status_coleta": "duplicada"}
        )
        historico.concluir(lote["lote_id"])
        lotes[id_] = lote["lote_id"]

    for id_, params in (
        ("atual", {}),
        ("antigo", {"lote_id": lotes["antigo"]}),
        ("atual", {}),
    ):
        antes = datetime.now(UTC).date()
        resposta = cliente.get(ROTA, params=params)
        depois = datetime.now(UTC).date()
        assert [linha["id"] for linha in _linhas(resposta)] == [id_]
        assert resposta.headers["Content-Disposition"] in {
            f'attachment; filename="sift-{lotes[id_]}-{dia:%Y%m%d}.csv"'
            for dia in (antes, depois)
        }

    inexistente = cliente.get(ROTA, params={"lote_id": "inexistente"})
    assert inexistente.status_code == 404
    assert inexistente.json() == {"detail": "Lote não encontrado: inexistente."}


def test_exporta_detalhes_do_lead_e_sanitiza_celula(cliente, tmp_path):
    historico = HistoricoLotes(tmp_path)
    lote = historico.registrar("leads.csv", 2, 0, "url")
    pasta = tmp_path / lote["pasta"]
    (pasta / "md").mkdir()
    (pasta / "md/lead.md").write_text(
        "Comercial: (11) 3333-4444, vendas@loja-a.example",
        encoding="utf-8",
    )
    _gravar_resultado(
        pasta,
        {
            "id": "1",
            "url_bruta": "https://example-a.com.br/",
            "status_coleta": "ok",
            "hil": True,
            "evidencia": {"arquivo": "md/lead.md"},
            "liberacao": {
                "liberadas": ["comercial", "suporte"],
                "dimensoes": {
                    "suporte": {"aprovada": True},
                    "comercial": {"aprovada": True},
                },
            },
            "analise": {"segmento_porte": {"segmento": "=1+1"}},
            "fit": [{"produto": "Integração", "estado": "pontuado", "nota": 7}],
            "pendencias": [{"dimensao": "cs", "motivo": "Sem política; revisar"}],
        },
        {
            "id": "2",
            "url_bruta": "https://example-b.com.br/",
            "status_coleta": "ok",
            "contatos": {"telefones": [], "emails": [{"email": "sac@loja-b.example"}]},
        },
    )
    historico.concluir(lote["lote_id"])

    legado, gravado = _linhas(cliente.get(ROTA))
    assert legado["id"] == "1"
    assert legado["segmento"] == "'=1+1"
    assert legado["dimensoes_liberadas"] == "comercial | suporte"
    assert legado["top_fit"] == "Integração (7)"
    assert legado["pendencias"] == "cs: Sem política; revisar"
    assert legado["telefones"] == "(11) 3333-4444"
    assert legado["whatsapps"] == "551133334444"
    assert legado["emails"] == "vendas@loja-a.example"
    assert gravado["id"] == "2"
    assert gravado["emails"] == "sac@loja-b.example"


def test_exporta_apenas_cabecalho_com_fila_vazia(cliente):
    resposta = cliente.get(ROTA)

    assert resposta.status_code == 200
    assert resposta.content == b"\xef\xbb\xbf" + CABECALHO.encode("utf-8")


def test_exportacao_retorna_500_com_historico_corrompido(cliente, tmp_path):
    pasta = tmp_path / "lotes"
    pasta.mkdir()
    (pasta / "historico.json").write_text("{", encoding="utf-8")
    resposta = cliente.get(ROTA)

    assert resposta.status_code == 500
    assert resposta.json() == {
        "detail": "Histórico de lotes corrompido: lotes/historico.json não foi alterado.",
    }
