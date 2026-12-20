"""CLI `raio-x`: subcomandos delegam para o pipeline sem abrir navegador nem chamar a API."""

import sys

import pytest

from raio_x import cli


def test_coletar_chama_coletar_csv_com_entrada_e_saida(monkeypatch, tmp_path):
    chamadas = []
    monkeypatch.setattr(cli, "_coletar", lambda e, s: chamadas.append((e, s)) or [])
    assert cli.main(["coletar", "entrada.csv", str(tmp_path)]) == 0
    assert chamadas == [("entrada.csv", str(tmp_path))]


def test_verificar_chama_verificar_pasta(monkeypatch, tmp_path):
    chamadas = []
    monkeypatch.setattr(cli, "verificar_pasta", lambda p: chamadas.append(p) or [])
    assert cli.main(["verificar", str(tmp_path)]) == 0
    assert chamadas == [str(tmp_path)]


def test_rodar_coleta_e_depois_verifica(monkeypatch, tmp_path):
    ordem = []
    monkeypatch.setattr(cli, "_coletar", lambda e, s: ordem.append("coletar") or [])
    monkeypatch.setattr(
        cli, "verificar_pasta", lambda p: ordem.append("verificar") or []
    )
    assert cli.main(["rodar", "entrada.csv", str(tmp_path)]) == 0
    assert ordem == ["coletar", "verificar"]


def test_web_repassa_host_para_app_e_uvicorn(monkeypatch, tmp_path):
    pytest.importorskip("fastapi")
    uvicorn = pytest.importorskip("uvicorn")
    from raio_x.web import app

    chamadas = []
    aplicacao = object()

    def criar_app(saida, *, host=None, **_ligacoes):
        chamadas.append((saida, host))
        return aplicacao

    monkeypatch.setattr(app, "criar_app", criar_app)
    monkeypatch.setattr(
        uvicorn, "run", lambda app, **opcoes: chamadas.append((app, opcoes))
    )
    assert (
        cli.main(
            ["web", "--saida", str(tmp_path), "--host", "0.0.0.0", "--porta", "8080"]  # noqa: S104 — endereço usado como dado de teste; não inicia servidor.
        )
        == 0
    )
    assert chamadas == [
        (str(tmp_path), "0.0.0.0"),  # noqa: S104 — endereço usado como dado de teste; não inicia servidor.
        (aplicacao, {"host": "0.0.0.0", "port": 8080, "log_level": "warning"}),  # noqa: S104 — endereço usado como dado de teste; não inicia servidor.
    ]


def test_zona_repassa_os_argumentos(monkeypatch):
    recebidos = []
    monkeypatch.setattr(cli, "_zona", lambda args: recebidos.append(args) or 0)
    assert cli.main(["zona", "example-a.com.br", "example-b.com.br", "--web"]) == 0
    assert recebidos == [["example-a.com.br", "example-b.com.br", "--web"]]


def test_sem_subcomando_falha(capsys):
    with pytest.raises(SystemExit):
        cli.main([])


def test_help_reflete_comando_invocado(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["sift", "--help"])
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "usage: sift" in out
    assert "usage: raio-x" not in out


@pytest.mark.parametrize("comando", ["analisar", "verificar", "rodar"])
def test_ajuda_da_analise_informa_portfolio_ativo_da_saida(comando, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main([comando, "--help"])
    assert exc.value.code == 0
    assert "portfólio ativo da saída" in " ".join(capsys.readouterr().out.split())
