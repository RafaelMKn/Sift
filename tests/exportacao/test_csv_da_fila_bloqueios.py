"""CSV da fila com bloqueios (#331): o bloqueado sai vazio e contado; o livre sai igual."""

import json

import pytest
from exportacao_suporte import EMAIL, INICIO, TELEFONE, WS_A, WS_B, Banco
from fastapi.testclient import TestClient

from raio_x.cli import ligar_bloqueios
from raio_x.listas.bloqueio import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.web.app import criar_app

ROTA = "/api/fila/exportar.csv"
SITE = "example.com"
NUMERO = "+551155550101"
OUTRO = "+551155550202"


def _registro(id_, site, numero=NUMERO, email=EMAIL):
    return {
        "id": id_,
        "url_bruta": f"https://{site}/",
        "status": "coletada",
        "contatos": {
            "telefones": [
                {"numero": TELEFONE if numero == NUMERO else numero, "e164": numero}
            ],
            "emails": [{"email": email}],
        },
    }


@pytest.fixture
def saida(tmp_path):
    (tmp_path / "resultado.json").write_text(
        json.dumps(
            [
                _registro("1", SITE),
                _registro("2", "example.org", OUTRO, "contato@example.org"),
            ]
        ),
        encoding="utf-8",
    )
    return tmp_path


def _baixar(saida, workspace=WS_A, **parametros):
    app = criar_app(
        saida,
        dist=saida / "sem-dist",
        sem_bloqueados=ligar_bloqueios(saida, workspace),
    )
    return TestClient(app).get(ROTA, params=parametros)


def _sem_ligacao(saida):
    return TestClient(criar_app(saida, dist=saida / "sem-dist")).get(ROTA).content


def _bloquear(saida, tipo, valor, ws=WS_A):
    banco = Banco(saida / "banco")
    banco.listas.bloquear(ws, tipo, valor, MotivoDoBloqueio.RECLAMACAO, autor="Pessoa")
    banco.arm.fechar()


def test_sem_banco_o_arquivo_e_identico_byte_a_byte(saida):
    resposta = _baixar(saida)

    assert resposta.content == _sem_ligacao(saida)
    assert resposta.headers["X-Sift-Contatos-Bloqueados"] == "0"
    assert not (saida / "banco").exists()


def test_bloqueio_de_outro_workspace_nao_altera_o_arquivo(saida):
    _bloquear(saida, TipoDeBloqueio.TELEFONE, TELEFONE, WS_B)

    assert _baixar(saida).content == _sem_ligacao(saida)


@pytest.mark.parametrize(
    ("tipo", "valor", "fora"),
    [
        (TipoDeBloqueio.TELEFONE, TELEFONE, {"5555-0101", "555550101"}),
        (TipoDeBloqueio.EMAIL, EMAIL, {EMAIL}),
        (TipoDeBloqueio.DOMINIO, SITE, {"5555-0101", "555550101", EMAIL}),
    ],
)
def test_contato_bloqueado_sai_vazio_e_contado_e_o_livre_sai(
    saida, caplog, tipo, valor, fora
):
    _bloquear(saida, tipo, valor)

    resposta = _baixar(saida)

    assert resposta.status_code == 200
    assert int(resposta.headers["X-Sift-Contatos-Bloqueados"]) >= 1
    for marcador in fora:
        assert marcador not in resposta.text and marcador not in caplog.text
    assert "55550202" in resposta.text and "contato@example.org" in resposta.text


def test_bloqueio_de_empresa_vale_pelos_dominios_dela(saida):
    banco = Banco(saida / "banco")
    alvo = banco.semear(WS_A)
    banco.arm.fechar()
    _bloquear(saida, TipoDeBloqueio.COMPANY, alvo.id)

    resposta = _baixar(saida)

    assert EMAIL not in resposta.text and "contato@example.org" in resposta.text
    assert resposta.headers["X-Sift-Contatos-Bloqueados"] == "2"


def test_bloqueio_desfeito_volta_a_sair(saida):
    banco = Banco(saida / "banco")
    feito = banco.listas.bloquear(
        WS_A, TipoDeBloqueio.EMAIL, EMAIL, MotivoDoBloqueio.RECLAMACAO, autor="Pessoa"
    )
    banco.agora = INICIO.replace(hour=13)
    banco.listas.desfazer(WS_A, feito.bloqueio_id, autor="Pessoa")
    banco.arm.fechar()

    assert _baixar(saida).content == _sem_ligacao(saida)


def test_banco_que_nao_abre_nao_exporta_sem_conferir(saida):
    (saida / "banco").mkdir()
    (saida / "banco" / "sift.sqlite3").write_bytes(b"isto nao e um banco")

    app = criar_app(
        saida, dist=saida / "sem-dist", sem_bloqueados=ligar_bloqueios(saida)
    )
    resposta = TestClient(app, raise_server_exceptions=False).get(ROTA)

    assert resposta.status_code >= 400
    assert EMAIL not in resposta.text


@pytest.mark.parametrize(
    ("parametros", "status", "detalhe"),
    [
        ({"filtro": "marcador-recebido"}, 422, "Filtro inválido."),
        ({"porte": "marcador-recebido"}, 422, "Porte inválido."),
        ({"lote_id": "marcador-recebido"}, 404, "Lote não encontrado."),
    ],
)
def test_erro_da_exportacao_nao_repete_o_valor_recebido(
    saida, parametros, status, detalhe
):
    resposta = _baixar(saida, **parametros)

    assert resposta.status_code == status
    assert resposta.json() == {"detail": detalhe}
