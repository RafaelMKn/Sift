"""Pontos de escrita do workspace/lotes usam o helper atômico (EF.15)."""

import errno
import json
import os

import pytest

from raio_x import lotes
from raio_x.portfolio import Portfolio
from raio_x.provedores_ia import ConfigIA


def _historico(tmp_path):
    return tmp_path / "lotes" / "historico.json"


def _sobras(*pastas):
    return [
        p.name for pasta in pastas for p in pasta.iterdir() if p.name.endswith(".tmp")
    ]


def _falhar_fsync(monkeypatch):
    def falha(*_a, **_k):
        raise OSError(errno.ENOSPC, "sem espaço (simulado)")

    monkeypatch.setattr(os, "fsync", falha)


def test_historico_grava_versao_esquema_1(tmp_path):
    lotes.HistoricoLotes(tmp_path).registrar("leads.csv", 1, 0, "url")

    dados = json.loads(_historico(tmp_path).read_text(encoding="utf-8"))
    assert dados["versao_esquema"] == 1
    assert next(iter(dados)) == "versao_esquema"


def test_historico_legado_sem_versao_continua_legivel_e_ganha_a_versao(tmp_path):
    historico = lotes.HistoricoLotes(tmp_path)
    historico.registrar("leads.csv", 1, 0, "url")
    arquivo = _historico(tmp_path)
    legado = json.loads(arquivo.read_text(encoding="utf-8"))
    del legado["versao_esquema"]
    arquivo.write_text(json.dumps(legado), encoding="utf-8")

    reaberto = lotes.HistoricoLotes(tmp_path)
    assert len(reaberto.listar()) == 1
    reaberto.registrar("outro.csv", 1, 0, "url")

    assert json.loads(arquivo.read_text(encoding="utf-8"))["versao_esquema"] == 1


def test_historico_de_versao_futura_nao_e_lido_nem_sobrescrito(tmp_path):
    arquivo = _historico(tmp_path)
    arquivo.parent.mkdir()
    conteudo = json.dumps({"versao_esquema": 2, "ativo": None, "lotes": []}).encode()
    arquivo.write_bytes(conteudo)
    historico = lotes.HistoricoLotes(tmp_path)

    with pytest.raises(lotes.HistoricoCorrompido):
        historico.listar()
    with pytest.raises(lotes.HistoricoCorrompido):
        historico.registrar("leads.csv", 1, 0, "url")
    assert arquivo.read_bytes() == conteudo


def test_historico_preserva_o_anterior_se_a_escrita_falhar(tmp_path, monkeypatch):
    historico = lotes.HistoricoLotes(tmp_path)
    historico.registrar("primeiro.csv", 1, 0, "url")
    antes = _historico(tmp_path).read_bytes()

    _falhar_fsync(monkeypatch)
    with pytest.raises(OSError, match="simulado"):
        historico.registrar("segundo.csv", 1, 0, "url")
    monkeypatch.undo()

    assert _historico(tmp_path).read_bytes() == antes
    assert len(lotes.HistoricoLotes(tmp_path).listar()) == 1
    assert _sobras(_historico(tmp_path).parent) == []


def test_portfolio_preserva_o_anterior_se_a_escrita_falhar(tmp_path, monkeypatch):
    portfolio = Portfolio(tmp_path)
    arquivo = tmp_path / "workspace" / "portfolio.json"
    antes = arquivo.read_bytes()

    _falhar_fsync(monkeypatch)
    with pytest.raises(OSError, match="simulado"):
        portfolio.criar("Oferta nova", "Categoria", "critério 3", "critério 7")
    monkeypatch.undo()

    assert arquivo.read_bytes() == antes
    assert json.loads(antes)["versao_esquema"] == 1
    assert _sobras(arquivo.parent) == []


def test_config_ia_preserva_o_anterior_se_a_escrita_falhar(tmp_path, monkeypatch):
    config = ConfigIA(tmp_path)
    config.atualizar(provedor_ativo="anthropic")
    arquivo = tmp_path / "workspace" / "config_ia.json"
    antes = arquivo.read_bytes()

    _falhar_fsync(monkeypatch)
    with pytest.raises(OSError, match="simulado"):
        config.atualizar(provedor_ativo="openai")
    monkeypatch.undo()

    assert arquivo.read_bytes() == antes
    assert ConfigIA(tmp_path).ler()["provedor_ativo"] == "anthropic"
    assert _sobras(arquivo.parent) == []


def test_resultado_json_da_saida_e_gravado_atomicamente(tmp_path, monkeypatch):
    from raio_x import pipeline

    alvo = tmp_path / "resultado.json"
    pipeline._gravar(alvo, [{"id": 1}])
    antes = alvo.read_bytes()

    _falhar_fsync(monkeypatch)
    with pytest.raises(OSError, match="simulado"):
        pipeline._gravar(alvo, [{"id": 1}, {"id": 2}])
    monkeypatch.undo()

    assert alvo.read_bytes() == antes
    assert json.loads(antes) == {"versao_esquema": 2, "dados": [{"id": 1}]}
