"""Coleta direta (`python -m raio_x.coleta`) grava `resultado.json` com envelope v2.

A escrita usa o helper de envelope e a escrita atômica de `raio_x.arquivos`. Os testes
rodam o ponto de entrada real num subprocesso, com um pacote `crawl4ai` sintético no
`PYTHONPATH` no lugar do navegador: sem rede, sem Chromium.
"""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from raio_x import arquivos

VERSAO_FUTURA = 99
URL = "https://www.example.com/"
TEXTO_LOJA = "Camiseta básica R$ 59,90. Frete grátis acima de R$ 199. " * 20

# Pacote sintético: mesmas classes que `Crawl4AIBuscador` importa, resposta fixa.
CRAWL4AI_SINTETICO = textwrap.dedent(
    f"""
    from types import SimpleNamespace

    TEXTO = {TEXTO_LOJA!r}


    class BrowserConfig:
        def __init__(self, **kwargs):
            pass


    class CrawlerRunConfig:
        def __init__(self, **kwargs):
            pass


    class CacheMode:
        BYPASS = "bypass"


    class AsyncWebCrawler:
        def __init__(self, config=None):
            pass

        async def start(self):
            pass

        async def close(self):
            pass

        async def arun(self, url, config=None):
            return SimpleNamespace(
                status_code=200,
                redirected_url=None,
                redirected_status_code=None,
                markdown=SimpleNamespace(fit_markdown=TEXTO, raw_markdown=TEXTO),
                success=True,
                error_message="",
            )
    """
)


@pytest.fixture
def ambiente(tmp_path_factory):
    falso = tmp_path_factory.mktemp("crawl4ai_sintetico")
    (falso / "crawl4ai.py").write_text(CRAWL4AI_SINTETICO, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(falso)}
    env.pop("CI", None)
    env.pop("GITHUB_ACTIONS", None)
    return env


def _entrada(tmp_path):
    caminho = tmp_path / "entrada.csv"
    caminho.write_text(f"url_bruta\n{URL}\n", encoding="utf-8")
    return caminho


def _coletar_direto(tmp_path, ambiente, *args):
    return subprocess.run(  # noqa: S603 — interpretador do próprio teste, sem shell.
        [sys.executable, "-m", "raio_x.coleta", *args],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=ambiente,
        cwd=tmp_path,
    )


def _bruto(caminho: Path):
    return json.loads(caminho.read_text(encoding="utf-8"))


def _arvore(pasta: Path):
    return {
        str(p.relative_to(pasta)): p.read_bytes()
        for p in pasta.rglob("*")
        if p.is_file()
    }


def _mensagem_versao_futura():
    # A recusa da guarda de gravação não repete a versão recebida (#68).
    return (
        "resultado.json: versão de esquema não suportada por esta versão do Sift "
        "(suportada: 2). O arquivo não foi alterado."
    )


def test_issue_28_coleta_direta_grava_envelope_v2_e_volta_pela_leitura(
    tmp_path, ambiente
):
    saida = tmp_path / "saida"

    proc = _coletar_direto(tmp_path, ambiente, str(_entrada(tmp_path)), str(saida))

    assert proc.returncode == 0, proc.stderr
    bruto = _bruto(saida / "resultado.json")
    assert next(iter(bruto)) == "versao_esquema"
    assert bruto["versao_esquema"] == arquivos.VERSAO_ESQUEMA_RESULTADO == 2
    assert set(bruto) == {"versao_esquema", "dados"}
    registros = arquivos.ler_json_resultado(saida / "resultado.json")
    assert registros == bruto["dados"]
    assert [r["status_coleta"] for r in registros] == ["ok"]
    assert registros[0]["url_bruta"] == URL
    assert registros[0]["evidencia"]["arquivo"] == "001.md"
    assert (saida / "001.md").read_text(encoding="utf-8") == TEXTO_LOJA
    assert "ok" in proc.stdout  # resumo por status segue no stdout


def test_issue_28_coleta_direta_sem_temporario_atomico_sobrando(tmp_path, ambiente):
    saida = tmp_path / "saida"
    proc = _coletar_direto(tmp_path, ambiente, str(_entrada(tmp_path)), str(saida))

    assert proc.returncode == 0, proc.stderr
    assert sorted(p.name for p in saida.iterdir()) == ["001.md", "resultado.json"]


def test_issue_28_resultado_legado_v1_segue_legivel_e_e_regravado_com_envelope(
    tmp_path, ambiente
):
    saida = tmp_path / "saida"
    saida.mkdir()
    legado = [{"id": "antigo", "url_bruta": "https://antiga.example/"}]
    (saida / "resultado.json").write_text(json.dumps(legado), encoding="utf-8")
    assert arquivos.ler_json_resultado(saida / "resultado.json") == legado  # v1 lido

    proc = _coletar_direto(tmp_path, ambiente, str(_entrada(tmp_path)), str(saida))

    assert proc.returncode == 0, proc.stderr
    bruto = _bruto(saida / "resultado.json")
    assert bruto["versao_esquema"] == 2
    registros = arquivos.ler_json_resultado(saida / "resultado.json")
    assert [r["url_bruta"] for r in registros] == [URL]


def test_issue_28_coleta_direta_recusa_resultado_de_versao_futura(tmp_path, ambiente):
    saida = tmp_path / "saida"
    saida.mkdir()
    futuro = {"versao_esquema": VERSAO_FUTURA, "dados": [{"id": "a-preservar"}]}
    (saida / "resultado.json").write_text(json.dumps(futuro), encoding="utf-8")
    (saida / "001.md").write_text("evidência da versão futura", encoding="utf-8")
    entrada = _entrada(tmp_path)
    antes = _arvore(tmp_path)

    proc = _coletar_direto(tmp_path, ambiente, str(entrada), str(saida))

    assert proc.returncode == 1
    assert f"Execução recusada: {_mensagem_versao_futura()}\n" in proc.stderr
    assert "Traceback" not in proc.stderr
    assert _arvore(tmp_path) == antes  # nem resultado.json nem 001.md foram tocados


def test_issue_28_recusa_de_versao_futura_vem_antes_de_abrir_o_navegador(
    tmp_path, ambiente, tmp_path_factory
):
    # Pacote que explode ao ser importado: o navegador só é importado em `__enter__`.
    explosivo = tmp_path_factory.mktemp("crawl4ai_explosivo")
    (explosivo / "crawl4ai.py").write_text(
        "raise RuntimeError('NAVEGADOR-ABERTO')\n", encoding="utf-8"
    )
    saida = tmp_path / "saida"
    saida.mkdir()
    futuro = {"versao_esquema": VERSAO_FUTURA, "dados": []}
    (saida / "resultado.json").write_text(json.dumps(futuro), encoding="utf-8")
    entrada = _entrada(tmp_path)
    env = {**ambiente, "PYTHONPATH": str(explosivo)}

    proc = _coletar_direto(tmp_path, env, str(entrada), str(saida))

    assert proc.returncode == 1
    assert f"Execução recusada: {_mensagem_versao_futura()}\n" in proc.stderr
    assert "NAVEGADOR-ABERTO" not in proc.stderr


def test_issue_28_salvar_recusa_versao_futura_antes_de_gravar_md(tmp_path):
    from raio_x.coleta import _salvar

    saida = tmp_path / "saida"
    saida.mkdir()
    futuro = {"versao_esquema": VERSAO_FUTURA, "dados": []}
    (saida / "resultado.json").write_text(json.dumps(futuro), encoding="utf-8")
    antes = _arvore(saida)
    registros = [{"id": 1, "evidencia": {"fonte": URL, "markdown": "novo"}}]

    with pytest.raises(arquivos.VersaoEsquemaNaoSuportada) as erro:
        _salvar(registros, saida)

    assert str(erro.value) == _mensagem_versao_futura()
    assert _arvore(saida) == antes


@pytest.mark.parametrize(
    ("args", "motivo"),
    [
        ([], "Uso: python -m raio_x.coleta entrada.csv pasta_saida"),
        (["so-a-entrada.csv"], "Uso: python -m raio_x.coleta entrada.csv pasta_saida"),
        (
            ["a.csv", "b", "c"],
            "Uso: python -m raio_x.coleta entrada.csv pasta_saida",
        ),
    ],
    ids=["sem-argumentos", "sem-saida", "argumento-extra"],
)
def test_issue_28_argumentos_invalidos_recusam_com_uso(
    tmp_path, ambiente, args, motivo
):
    proc = _coletar_direto(tmp_path, ambiente, *args)

    assert proc.returncode == 2
    assert motivo in proc.stderr
    assert "Traceback" not in proc.stderr
    assert _arvore(tmp_path) == {}


def test_issue_28_entrada_inexistente_recusa_sem_criar_a_saida(tmp_path, ambiente):
    saida = tmp_path / "saida"

    proc = _coletar_direto(
        tmp_path, ambiente, str(tmp_path / "nao-existe.csv"), str(saida)
    )

    assert proc.returncode == 2
    assert "Entrada não encontrada: nao-existe.csv" in proc.stderr
    assert "Traceback" not in proc.stderr
    assert not saida.exists()


def test_issue_28_entrada_sem_coluna_url_bruta_recusa_sem_criar_a_saida(
    tmp_path, ambiente
):
    entrada = tmp_path / "entrada.csv"
    entrada.write_text(f"url\n{URL}\n", encoding="utf-8")
    saida = tmp_path / "saida"

    proc = _coletar_direto(tmp_path, ambiente, str(entrada), str(saida))

    assert proc.returncode == 2
    assert "entrada.csv: falta a coluna url_bruta" in proc.stderr
    assert "Traceback" not in proc.stderr
    assert not saida.exists()


# ------------------------------------------------- `main` no próprio processo
class _BuscadorFalso:
    """Substitui `Crawl4AIBuscador`: contexto síncrono com resposta fixa, sem navegador."""

    abertos = 0

    def __enter__(self):
        type(self).abertos += 1
        return self

    def __exit__(self, *exc):
        return False

    def __call__(self, url):
        return {
            "status": 200,
            "url_final": url,
            "evidencia_loja": True,
            "markdown": TEXTO_LOJA,
            "erro": "",
        }


@pytest.fixture
def buscador_falso(monkeypatch):
    from raio_x import coleta

    _BuscadorFalso.abertos = 0
    monkeypatch.setattr(coleta, "Crawl4AIBuscador", _BuscadorFalso)
    # A CLI `coletar` abre o buscador do conector de site (#171); `coleta.main` segue no Crawl4AI.
    monkeypatch.setattr("raio_x.site.conector.BuscadorSite", _BuscadorFalso)
    return _BuscadorFalso


def test_issue_28_main_grava_envelope_v2_e_resume_por_status(
    tmp_path, buscador_falso, capsys
):
    from raio_x import coleta

    saida = tmp_path / "saida"

    codigo = coleta.main([str(_entrada(tmp_path)), str(saida)])

    assert codigo == 0
    assert buscador_falso.abertos == 1
    bruto = _bruto(saida / "resultado.json")
    assert next(iter(bruto)) == "versao_esquema"
    assert bruto["versao_esquema"] == 2
    assert [
        r["status_coleta"]
        for r in arquivos.ler_json_resultado(saida / "resultado.json")
    ] == ["ok"]
    assert "Counter({'ok': 1})" in capsys.readouterr().out


def test_issue_28_main_substitui_resultado_legado_v1_por_envelope(
    tmp_path, buscador_falso
):
    from raio_x import coleta

    saida = tmp_path / "saida"
    saida.mkdir()
    (saida / "resultado.json").write_text('[{"id": "antigo"}]', encoding="utf-8")

    assert coleta.main([str(_entrada(tmp_path)), str(saida)]) == 0

    assert _bruto(saida / "resultado.json")["versao_esquema"] == 2


def test_issue_28_main_recusa_versao_futura_sem_abrir_o_navegador(
    tmp_path, buscador_falso, capsys
):
    from raio_x import coleta

    saida = tmp_path / "saida"
    saida.mkdir()
    futuro = {"versao_esquema": VERSAO_FUTURA, "dados": [{"id": "a-preservar"}]}
    (saida / "resultado.json").write_text(json.dumps(futuro), encoding="utf-8")
    entrada = _entrada(tmp_path)
    antes = _arvore(tmp_path)

    assert coleta.main([str(entrada), str(saida)]) == 1

    assert buscador_falso.abertos == 0
    err = capsys.readouterr().err
    assert err == f"Execução recusada: {_mensagem_versao_futura()}\n"
    assert _arvore(tmp_path) == antes


@pytest.mark.parametrize(
    ("args", "saida_esperada"),
    [
        ([], "Uso: python -m raio_x.coleta entrada.csv pasta_saida\n"),
        (["a.csv"], "Uso: python -m raio_x.coleta entrada.csv pasta_saida\n"),
        (["a.csv", "b", "c"], "Uso: python -m raio_x.coleta entrada.csv pasta_saida\n"),
    ],
    ids=["sem-argumentos", "sem-saida", "argumento-extra"],
)
def test_issue_28_main_argumentos_invalidos_recusam_com_uso(
    buscador_falso, capsys, args, saida_esperada
):
    from raio_x import coleta

    assert coleta.main(args) == 2

    assert capsys.readouterr().err == saida_esperada
    assert buscador_falso.abertos == 0


def test_issue_28_main_entrada_inexistente_e_sem_coluna_recusam_antes_da_saida(
    tmp_path, buscador_falso, capsys
):
    from raio_x import coleta

    saida = tmp_path / "saida"
    assert coleta.main([str(tmp_path / "nao-existe.csv"), str(saida)]) == 2
    assert capsys.readouterr().err == (
        "Entrada inválida: Entrada não encontrada: nao-existe.csv\n"
    )

    sem_coluna = tmp_path / "sem-coluna.csv"
    sem_coluna.write_text(f"url\n{URL}\n", encoding="utf-8")
    assert coleta.main([str(sem_coluna), str(saida)]) == 2
    assert capsys.readouterr().err == (
        "Entrada inválida: sem-coluna.csv: falta a coluna url_bruta.\n"
    )

    assert buscador_falso.abertos == 0
    assert not saida.exists()


# ------------------------------------------- aninhamento além do limite (#30)
def _resultado_aninhado(saida: Path, forma: str) -> bytes:
    """Grava um `resultado.json` bem mais fundo que o limite de recursão (sintético)."""
    n = max(sys.getrecursionlimit(), 1000) * 20
    if forma == "lista":
        texto = "[" * n + "]" * n
    elif forma == "objeto":
        texto = '{"a":' * n + "1" + "}" * n
    else:
        texto = '{"versao_esquema": 2, "dados": ' + "[" * n + "]" * n + "}"
    with pytest.raises(RecursionError):  # guarda: a fixture precisa estourar o json
        json.loads(texto)
    saida.mkdir(parents=True, exist_ok=True)
    (saida / "resultado.json").write_text(texto, encoding="utf-8")
    return (saida / "resultado.json").read_bytes()


FORMAS_ANINHADAS = ["lista", "objeto", "envelope"]


@pytest.mark.parametrize("forma", FORMAS_ANINHADAS)
def test_issue_30_coleta_direta_substitui_resultado_aninhado(tmp_path, ambiente, forma):
    saida = tmp_path / "saida"
    _resultado_aninhado(saida, forma)

    proc = _coletar_direto(tmp_path, ambiente, str(_entrada(tmp_path)), str(saida))

    assert proc.returncode == 0, proc.stderr
    assert "Traceback" not in proc.stderr
    assert "RecursionError" not in proc.stderr
    assert "ok" in proc.stdout
    bruto = _bruto(saida / "resultado.json")
    assert next(iter(bruto)) == "versao_esquema"
    assert bruto["versao_esquema"] == 2
    registros = arquivos.ler_json_resultado(saida / "resultado.json")
    assert [r["url_bruta"] for r in registros] == [URL]
    assert sorted(p.name for p in saida.iterdir()) == ["001.md", "resultado.json"]


@pytest.mark.parametrize("forma", FORMAS_ANINHADAS)
def test_issue_30_main_substitui_resultado_aninhado(
    tmp_path, buscador_falso, capsys, forma
):
    from raio_x import coleta

    saida = tmp_path / "saida"
    _resultado_aninhado(saida, forma)

    assert coleta.main([str(_entrada(tmp_path)), str(saida)]) == 0

    captura = capsys.readouterr()
    assert buscador_falso.abertos == 1
    assert "Traceback" not in captura.err
    assert "RecursionError" not in captura.err
    assert "Counter({'ok': 1})" in captura.out
    assert _bruto(saida / "resultado.json")["versao_esquema"] == 2
    assert [
        r["url_bruta"] for r in arquivos.ler_json_resultado(saida / "resultado.json")
    ] == [URL]


@pytest.mark.parametrize("forma", FORMAS_ANINHADAS)
def test_issue_30_salvar_substitui_resultado_aninhado(tmp_path, forma):
    from raio_x.coleta import _salvar

    saida = tmp_path / "saida"
    _resultado_aninhado(saida, forma)
    registros = [{"id": 1, "evidencia": {"fonte": URL, "markdown": "novo"}}]

    _salvar(registros, saida)

    assert (saida / "001.md").read_text(encoding="utf-8") == "novo"
    assert _bruto(saida / "resultado.json")["versao_esquema"] == 2


def test_issue_30_cli_coletar_substitui_resultado_aninhado(
    tmp_path, buscador_falso, capsys
):
    from raio_x import cli

    saida = tmp_path / "saida"
    _resultado_aninhado(saida, "lista")

    assert cli.main(["coletar", str(_entrada(tmp_path)), str(saida)]) == 0

    captura = capsys.readouterr()
    assert "Traceback" not in captura.err
    assert "RecursionError" not in captura.err
    assert "Coleta: {'ok': 1}" in captura.out
    assert [
        r["url_bruta"] for r in arquivos.ler_json_resultado(saida / "resultado.json")
    ] == [URL]


def test_issue_30_versao_futura_continua_recusada_apos_o_tratamento(
    tmp_path, buscador_falso, capsys
):
    # O `except` novo não pode engolir a recusa de versão futura (matriz da #28).
    from raio_x import coleta

    saida = tmp_path / "saida"
    saida.mkdir()
    futuro = {"versao_esquema": VERSAO_FUTURA, "dados": [{"id": "a-preservar"}]}
    (saida / "resultado.json").write_text(json.dumps(futuro), encoding="utf-8")
    entrada = _entrada(tmp_path)
    antes = _arvore(tmp_path)

    assert coleta.main([str(entrada), str(saida)]) == 1

    assert capsys.readouterr().err == (
        f"Execução recusada: {_mensagem_versao_futura()}\n"
    )
    assert buscador_falso.abertos == 0
    assert _arvore(tmp_path) == antes
