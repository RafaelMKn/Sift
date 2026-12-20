"""A confirmação do orçamento vem antes da primeira leitura da prospecção (#154, ADR 0009 seção 1).

Criar e duplicar exigem a `meta` e o `orcamento` do plano. Sem a confirmação, a resposta é uma recusa
curta: o catálogo não é aberto, nada é gravado e nenhum evento é emitido. A seleção não repete a
confirmação (a prospecção só existe depois dela). L-093: conta as aberturas do catálogo e os eventos.
"""

from contextlib import contextmanager

import pytest
from execucao_sintetica import WS_A
from fastapi.testclient import TestClient
from prospeccao_sintetica import (
    CONFIRMACAO,
    PLANO,
    identidade,
    novo_servico,
    preparar_workspace,
    publicar_catalogo,
)

from raio_x import catalogo as pacote_catalogo
from raio_x.cli import ligar_prospeccao
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.execucao.prospeccao_modelo import OrcamentoNaoConfirmado
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao
CANDIDATOS = [identidade(n) for n in (1, 3, 4, 5, 6)]
INVALIDAS = [
    None,
    {},
    {"meta": 10},
    {"orcamento": 100},
    {"meta": 10, "orcamento": 101},
    {"meta": 11, "orcamento": 100},
    {"meta": "10", "orcamento": 100},
    {"meta": 10.5, "orcamento": 100},
    {"meta": True, "orcamento": 100},
    {"meta": 10, "orcamento": 100, "extra": 1},
    [10, 100],
    "10/100",
]


def _gravado(tx):
    return {
        tabela: tx.execute(f"SELECT count(*) FROM {tabela}").fetchone()[0]  # noqa: S608
        for tabela in ("prospecting_run", "prospecting_candidate", "run_event")
    }


@pytest.fixture
def catalogo(tmp_path):
    raiz = tmp_path / "catalogo"
    publicar_catalogo(raiz)
    return raiz


@pytest.fixture
def aberturas(monkeypatch):
    """Quantas vezes o catálogo foi aberto: a descoberta é a única que o abre."""
    contagem = {"n": 0}
    original = pacote_catalogo.abrir

    @contextmanager
    def contando(raiz):
        contagem["n"] += 1
        with original(raiz) as versao:
            yield versao

    monkeypatch.setattr(pacote_catalogo, "abrir", contando)
    return contagem


@pytest.fixture
def servico(arm, catalogo, aberturas):
    preparar_workspace(arm, WS_A)
    # `novo_servico` importa `abrir` na hora de montar a fábrica: o contador já está no lugar.
    return novo_servico(arm, catalogo, WS_A)


# ------------------------------------------------------------------ serviço
def test_criar_sem_confirmacao_nao_abre_o_catalogo_nem_emite_evento(
    arm, servico, aberturas
):
    antes = _gravado(arm.tx)
    with pytest.raises(OrcamentoNaoConfirmado):
        servico.criar(PLANO)
    assert aberturas["n"] == 0
    assert _gravado(arm.tx) == antes
    assert antes["run_event"] == 0


@pytest.mark.parametrize("confirmacao", INVALIDAS)
def test_criar_com_confirmacao_que_nao_e_a_do_plano_e_recusado_sem_ler_nem_gravar(
    arm, servico, aberturas, confirmacao
):
    antes = _gravado(arm.tx)
    with pytest.raises(OrcamentoNaoConfirmado) as erro:
        servico.criar(PLANO, confirmacao)
    assert "SEGREDO" not in str(erro.value)
    assert aberturas["n"] == 0 and _gravado(arm.tx) == antes


def test_criar_com_a_confirmacao_certa_descobre_uma_vez_e_registra_o_evento(
    arm, servico, aberturas
):
    p = servico.criar(PLANO, CONFIRMACAO)
    assert aberturas["n"] == 1
    assert (p.estado, p.total_candidatos) == ("previa_pronta", 5)
    (evento,) = arm.execucao.listar_eventos(
        WS_A, "prospecting_run", p.prospecting_run_id
    )
    assert evento["evento"] == "prospeccao_criada"
    assert evento["carga"]["confirmacao"] == CONFIRMACAO


def test_a_confirmacao_confere_com_o_plano_normalizado_e_nao_com_o_texto_cru(
    servico, aberturas
):
    # `meta` e `orcamento` vêm do QueryPlan, que valida os dois: plano inválido nunca chega a ler.
    with pytest.raises(Exception, match="meta"):
        servico.criar(
            {"ufs": ["RJ"], "meta": 0, "orcamento": 100}, {"meta": 0, "orcamento": 100}
        )
    assert aberturas["n"] == 0


def test_duplicar_sem_confirmacao_nao_abre_o_catalogo_nem_emite_evento(
    arm, servico, aberturas
):
    p = servico.criar(PLANO, CONFIRMACAO)
    assert aberturas["n"] == 1
    antes = _gravado(arm.tx)
    for confirmacao in INVALIDAS:
        with pytest.raises(OrcamentoNaoConfirmado):
            servico.duplicar(p.prospecting_run_id, confirmacao)
    assert aberturas["n"] == 1 and _gravado(arm.tx) == antes


def test_duplicar_confirma_o_orcamento_do_plano_congelado_da_origem(
    arm, servico, aberturas
):
    p = servico.criar(PLANO, CONFIRMACAO)
    copia = servico.duplicar(p.prospecting_run_id, CONFIRMACAO)
    assert aberturas["n"] == 2 and copia.duplicada_de == p.prospecting_run_id
    (evento,) = arm.execucao.listar_eventos(
        WS_A, "prospecting_run", copia.prospecting_run_id
    )
    assert evento["carga"]["confirmacao"] == CONFIRMACAO


def test_a_selecao_nao_pede_mais_a_confirmacao(servico):
    p = servico.criar(PLANO, CONFIRMACAO)
    r = servico.selecionar(p.prospecting_run_id, modo="automatica", identidades=None)
    assert r.criada and [i for i, _ in r.execucoes] == sorted(CANDIDATOS)


# ------------------------------------------------------------------ HTTP
@pytest.fixture
def cliente(tmp_path, catalogo, aberturas):
    banco = tmp_path / "dados"
    arm = ArmazenamentoSqlite.abrir(banco)
    preparar_workspace(arm, "beta")
    arm.fechar()
    app = criar_app(
        tmp_path / "saida",
        dist=tmp_path / "sem-dist",
        prospeccao=ligar_prospeccao(banco, catalogo, "beta"),
    )
    with TestClient(app) as c:
        c.banco = banco
        yield c


def _linhas(banco):
    arm = ArmazenamentoSqlite.abrir(banco)
    try:
        return _gravado(arm.tx)
    finally:
        arm.fechar()


def test_post_sem_confirmacao_e_422_sem_abrir_o_catalogo_nem_gravar(cliente, aberturas):
    r = cliente.post("/api/prospeccoes", json={"plano": PLANO})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["codigo"] == "orcamento_nao_confirmado"
    assert aberturas["n"] == 0
    assert _linhas(cliente.banco) == {
        "prospecting_run": 0,
        "prospecting_candidate": 0,
        "run_event": 0,
    }


def test_post_com_confirmacao_cria_a_previa(cliente, aberturas):
    r = cliente.post(
        "/api/prospeccoes",
        json={"plano": PLANO, "confirmacao_orcamento": CONFIRMACAO},
    )
    assert r.status_code == 201, r.text
    assert r.json()["estado"] == "previa_pronta" and aberturas["n"] == 1


def test_duplicar_sem_corpo_ou_sem_confirmacao_e_422_e_com_ela_e_201(
    cliente, aberturas
):
    p = cliente.post(
        "/api/prospeccoes",
        json={"plano": PLANO, "confirmacao_orcamento": CONFIRMACAO},
    ).json()
    url = f"/api/prospeccoes/{p['prospecting_run_id']}/duplicar"
    antes = _linhas(cliente.banco)
    for corpo in (None, {}, {"confirmacao_orcamento": {"meta": 10, "orcamento": 1}}):
        r = cliente.post(url, **({} if corpo is None else {"json": corpo}))
        assert r.status_code == 422, r.text
        assert r.json()["detail"]["codigo"] == "orcamento_nao_confirmado"
    assert aberturas["n"] == 1 and _linhas(cliente.banco) == antes
    r = cliente.post(url, json={"confirmacao_orcamento": CONFIRMACAO})
    assert r.status_code == 201 and aberturas["n"] == 2


def test_selecao_pelo_http_nao_leva_confirmacao(cliente):
    p = cliente.post(
        "/api/prospeccoes",
        json={"plano": PLANO, "confirmacao_orcamento": CONFIRMACAO},
    ).json()
    r = cliente.post(
        f"/api/prospeccoes/{p['prospecting_run_id']}/selecao",
        json={"modo": "automatica"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["criada"] is True
