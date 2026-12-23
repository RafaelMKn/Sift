"""`stale`, datas e isolamento do pacote (#306). Só dados sintéticos."""

import json
import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from qualificacao_sintetica import (
    EM,
    ICP,
    OFERTA,
    POLITICA,
    VENCE,
    avaliar,
    entrada,
    ref,
)

from raio_x.qualificacao import (
    CodigoDeRecusa,
    Estado,
    MotivoDeStale,
    QualificacaoRecusada,
    conferir_validade,
    qualificar,
)

UM_SEGUNDO = timedelta(seconds=1)


def conferir(q, **trocas):
    atuais = {"icp": ICP, "politica": POLITICA, "referencias": q.referencias, "em": EM}
    return conferir_validade(q, **(atuais | trocas))


@pytest.mark.parametrize("situacao", [{}, {"fit": None}])
def test_issue_306_nada_mudou_o_estado_e_o_mesmo(situacao):
    q = avaliar(entrada(**situacao))
    assert conferir(q) is q
    # No limite da validade ainda vale; referência nova que ela não cita não muda nada.
    assert conferir(q, em=VENCE, referencias=(*q.referencias, ref("nova"))) is q


@pytest.mark.parametrize(
    ("trocas", "motivo"),
    [
        ({"icp": replace(ICP, versao=2)}, MotivoDeStale.ICP_MUDOU),
        ({"icp": replace(ICP, icp_id="icp-2")}, MotivoDeStale.ICP_MUDOU),
        ({"politica": replace(POLITICA, versao=2)}, MotivoDeStale.POLITICA_MUDOU),
        (
            {"politica": replace(POLITICA, policy_id="politica-2")},
            MotivoDeStale.POLITICA_MUDOU,
        ),
        ({"referencias": ()}, MotivoDeStale.REFERENCIA_MUDOU),
        ({"em": VENCE + UM_SEGUNDO}, MotivoDeStale.VENCIDA),
    ],
)
def test_issue_306_mudanca_ou_vencimento_deixa_stale(trocas, motivo):
    q = avaliar()
    velha = conferir(q, **trocas)
    assert velha.estado is Estado.STALE
    assert velha.motivos_de_stale == (motivo,)
    assert velha.gates == q.gates
    # Não volta ao que era, e conferir de novo não repete o motivo.
    assert conferir(velha, referencias=q.referencias) is velha


def test_issue_306_marca_nova_deixa_stale_e_motivos_saem_em_ordem():
    q = avaliar()
    atuais = tuple(replace(r, marca="m2") for r in q.referencias)
    velha = conferir(q, referencias=atuais, em=VENCE + UM_SEGUNDO)
    depois = conferir(velha, icp=replace(ICP, versao=2))
    assert depois.motivos_de_stale == (
        MotivoDeStale.ICP_MUDOU,
        MotivoDeStale.REFERENCIA_MUDOU,
        MotivoDeStale.VENCIDA,
    )


def test_issue_306_sem_validade_nao_vence():
    q = qualificar(entrada(), ICP, POLITICA, qualification_id="q", em=EM)
    assert conferir(q, em=EM + timedelta(days=9999)) is q


@pytest.mark.parametrize(
    "chamada",
    [
        lambda q: conferir(q, em=EM - UM_SEGUNDO),
        lambda q: conferir(q, em=datetime(2026, 2, 1)),
        lambda q: replace(q, valida_ate=EM - UM_SEGUNDO),
        lambda q: qualificar(
            entrada(), ICP, POLITICA, qualification_id="q", em=datetime(2026, 2, 1)
        ),
    ],
)
def test_issue_306_data_invalida_e_recusada(chamada):
    with pytest.raises(QualificacaoRecusada) as erro:
        chamada(avaliar())
    assert erro.value.codigo is CodigoDeRecusa.DATA_INVALIDA


@pytest.mark.parametrize(
    ("trocas", "codigo"),
    [
        (
            {"icp": replace(ICP, workspace_id="outro")},
            CodigoDeRecusa.WORKSPACE_DIVERGENTE,
        ),
        ({"referencias": ("claim-x",)}, CodigoDeRecusa.ENTRADA_INVALIDA),
        (
            {"referencias": (ref("x"), ref("x", "m2"))},
            CodigoDeRecusa.REFERENCIA_DIVERGENTE,
        ),
    ],
)
def test_issue_306_conferencia_invalida_e_recusada(trocas, codigo):
    q = avaliar()
    with pytest.raises(QualificacaoRecusada) as erro:
        conferir(q, **trocas)
    assert erro.value.codigo is codigo
    assert q.estado is Estado.ACTIONABLE


def test_issue_306_o_pacote_nao_importa_banco_web_nem_rede():
    programa = "import json, sys\nimport raio_x.qualificacao\nprint(json.dumps(list(sys.modules)))"
    saida = subprocess.run(  # noqa: S603
        [sys.executable, "-c", programa], capture_output=True, text=True, check=True
    )
    carregados = set(json.loads(saida.stdout))
    proibidos = (
        "sqlite3",
        "requests",
        "httpx",
        "http.client",
        "urllib.request",
        "fastapi",
        "raio_x.db",
        "raio_x.web",
        "raio_x.coleta",
        "raio_x.catalogo",
        "raio_x.provedores_ia",
    )
    assert "raio_x.qualificacao.regras" in carregados
    assert carregados.isdisjoint(proibidos)


def test_issue_306_oferta_da_qualificacao_e_a_da_entrada():
    assert avaliar().oferta_id == OFERTA
