"""#562, regra 2: com a leitura de sites desligada, a subida do app retoma o descarte.

Só dados sintéticos, sem rede.
"""

import logging
import threading
from contextlib import contextmanager
from dataclasses import replace

import pytest
from duravel_sintetico import WS
from fastapi.testclient import TestClient
from test_issue_477_leitura import preparar
from test_issue_477_pagina_apagada import apagadas, guardadas
from test_issue_477_porta import abrir, estado
from test_issue_562_descarte import (
    SITUACOES,
    com_o_telefone,
    falha,
    na_leitura,
    no_log,
    nos_arquivos,
)

from raio_x import cli
from raio_x.db import sqlite_exclusao
from raio_x.db.sqlite_observacoes import ObservacoesSqlite
from raio_x.execucao.investigacao import ServicoInvestigacao
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao


@contextmanager
def app_no_ar(saida, investigacao=None):
    """O app como o servidor o entrega com a leitura de sites desligada."""
    app = criar_app(
        saida,
        execucao=cli.ligar_execucao_web(saida),
        investigacao=investigacao or cli.ligar_investigacao(saida, WS),
    )
    with TestClient(app) as cliente:
        assert cliente.get("/api/status").status_code == 200
        assert "sift-investigacoes" not in {t.name for t in threading.enumerate()}
        yield cliente


def estados(arm):
    consulta = "SELECT investigation_run_id, estado FROM investigation_run ORDER BY 1"
    return [tuple(linha) for linha in arm.tx.execute(consulta)]


def pendentes(arm):
    """As páginas anotadas numa exclusão que ainda estão guardadas, com os bytes."""
    paginas = arm.snap.execute("SELECT sha256, dados FROM conteudo")
    return {sha: dados for sha, dados in paginas if sha in apagadas(arm)}


@pytest.mark.parametrize("situacao", SITUACOES)
def test_issue_562_com_a_leitura_desligada_a_subida_retoma_o_descarte(
    tmp_path, monkeypatch, situacao
):
    chegar = SITUACOES[situacao][0]
    chegar(tmp_path, monkeypatch)
    with abrir(tmp_path) as arm:
        sobra, antes = pendentes(arm), estados(arm)
    assert sobra
    executadas = []
    monkeypatch.setattr(
        ServicoInvestigacao, "executar", lambda *a: executadas.append(a)
    )

    with app_no_ar(tmp_path), abrir(tmp_path) as arm:
        assert not sobra.keys() & guardadas(arm)
        assert not com_o_telefone(arm)
        assert not [d for d in sobra.values() if d in nos_arquivos(tmp_path)]
        assert estados(arm) == antes
        depois = estado(arm)

    with app_no_ar(tmp_path), abrir(tmp_path) as arm:
        assert estado(arm) == depois
    assert executadas == []


@pytest.mark.parametrize("onde", ["na-abertura", "no-descarte"])
def test_issue_562_falha_na_subida_nao_impede_o_app_nem_leva_o_contato_ao_log(
    tmp_path, monkeypatch, caplog, onde
):
    na_leitura(tmp_path, monkeypatch)
    with abrir(tmp_path) as arm:
        sobra = pendentes(arm)
    investigacao = cli.ligar_investigacao(tmp_path, WS)
    if onde == "na-abertura":
        investigacao = replace(investigacao, abrir=falha)
    else:
        monkeypatch.setattr(ObservacoesSqlite, "descartar_por_exclusao", falha)

    caplog.set_level(logging.WARNING, logger="sift")
    with app_no_ar(tmp_path, investigacao), abrir(tmp_path) as arm:
        assert sobra.keys() <= guardadas(arm)

    avisos = [
        r for r in caplog.records if r.getMessage() == "descarte_por_exclusao_pendente"
    ]
    assert [r.__dict__.get("tipo_erro") for r in avisos] == ["ErroPersistencia"]
    assert not no_log(caplog.records)


def test_issue_562_sem_nada_pendente_a_subida_nao_le_o_workspace(tmp_path, monkeypatch):
    preparar(tmp_path)  # alvo apagado pelo comando: há anotação e nada guardado dela
    with abrir(tmp_path) as arm:
        assert apagadas(arm)
        assert not pendentes(arm)
    ler, leituras = sqlite_exclusao.ler, []
    monkeypatch.setattr(
        sqlite_exclusao, "ler", lambda *a: leituras.append(a) or ler(*a)
    )

    with app_no_ar(tmp_path):
        pass

    assert leituras == []
