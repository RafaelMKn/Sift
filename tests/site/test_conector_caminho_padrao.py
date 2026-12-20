"""O caminho padrão da coleta usa o conector e nunca chama o Crawl4AI (#171)."""

import sys

import pytest
from site_conector import ambiente, site_completo

from raio_x import cli
from raio_x.arquivos import ler_json_resultado
from raio_x.site.conector import BuscadorSite
from raio_x.web.tarefas import Tarefas, buscador_padrao

BASE = "https://example.com.br"
URL = f"{BASE}/"


class Crawl4AIProibido:
    def __init__(self, *_args: object, **_kwargs: object) -> None:
        raise AssertionError("o caminho padrão chamou o Crawl4AI")


@pytest.fixture
def sem_crawl4ai(monkeypatch):
    """Falha se o Crawl4AI (ou o navegador) for importado ou instanciado."""
    for modulo in (
        "crawl4ai",
        "playwright",
        "playwright.async_api",
        "playwright.sync_api",
    ):
        monkeypatch.setitem(sys.modules, modulo, None)
    monkeypatch.setattr("raio_x.coleta.Crawl4AIBuscador", Crawl4AIProibido)


@pytest.fixture
def servidor_falso(monkeypatch):
    amb = ambiente(site_completo(BASE))
    monkeypatch.setattr(
        "raio_x.site.conector.abrir_transporte",
        lambda limites=None, **_ignorado: amb.transporte(limites),
    )
    return amb


def test_o_buscador_padrao_da_web_e_o_do_conector(sem_crawl4ai):
    assert isinstance(buscador_padrao(), BuscadorSite)


def test_as_tarefas_da_web_nascem_com_o_buscador_do_conector(tmp_path):
    assert Tarefas(tmp_path).fabrica_buscador is buscador_padrao


def test_cli_coletar_le_o_site_sem_chamar_o_crawl4ai(
    tmp_path, sem_crawl4ai, servidor_falso, capsys
):
    entrada = tmp_path / "entrada.csv"
    entrada.write_text(f"id,url_bruta\n1,{URL}\n", encoding="utf-8")
    saida = tmp_path / "saida"

    assert cli.main(["coletar", str(entrada), str(saida)]) == 0

    assert "Coleta: {'ok': 1}" in capsys.readouterr().out
    (registro,) = ler_json_resultado(saida / "resultado.json")
    assert registro["status_coleta"] == "ok"
    assert registro["evidencia"]["fonte"] == URL
    assert URL in servidor_falso.servidor.urls()


def test_o_conector_nao_importa_o_crawl4ai_nem_o_navegador():
    import subprocess

    codigo = (
        "import sys\n"
        "import raio_x.site.conector, raio_x.cli, raio_x.web.tarefas\n"
        "from raio_x.web.tarefas import buscador_padrao\n"
        "buscador_padrao()\n"
        "assert 'crawl4ai' not in sys.modules and 'playwright' not in sys.modules, sorted(\n"
        "    m for m in sys.modules if m.split('.')[0] in ('crawl4ai', 'playwright'))\n"
    )
    resultado = subprocess.run(  # noqa: S603 - interpretador atual, código fixo
        [sys.executable, "-I", "-c", codigo],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(_src())},
        timeout=120,
    )
    assert resultado.returncode == 0, resultado.stderr[-800:]


def _src():
    from pathlib import Path

    return Path(__file__).resolve().parents[2] / "src"
