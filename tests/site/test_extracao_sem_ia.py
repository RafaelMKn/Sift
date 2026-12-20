"""Sem IA e sem rede: os contatos válidos continuam disponíveis (#170)."""

import ast
import subprocess
import sys
from pathlib import Path

from raio_x.site.extracao import extrair

from site_sintetico import URL_COMPLETA, ler

PACOTE = Path(__file__).resolve().parents[2] / "src" / "raio_x" / "site"
RAIZ_DE_TESTES = Path(__file__).resolve().parents[1]
PROIBIDOS = {
    "anthropic",
    "openai",
    "socket",
    "ssl",
    "http",
    "httpx",
    "requests",
    "subprocess",
    "sqlite3",
    "urllib.request",
}
PERMITIDOS_DE_RAIO_X = {"raio_x.contatos", "raio_x.empresas", "raio_x.erros"}
# O transporte (#169) busca a página: fala com a rede e com o Policy Gate por definição. Esta guarda
# vale para a extração (#170), que recebe o HTML já buscado.
DO_TRANSPORTE = {"corpo.py", "rede.py", "ritmo.py", "robots.py", "transporte.py"}

SCRIPT = """
import sys
sys.modules["anthropic"] = None
sys.modules["openai"] = None
sys.modules["raio_x.provedores_ia"] = None
from raio_x.site.extracao import extrair

html = open(sys.argv[1], encoding="utf-8").read()
dados = extrair(sys.argv[2], html)
print(sorted(c.valor for c in dados.emails))
print(sorted(c.valor for c in dados.telefones))
print(sorted(c.valor for c in dados.whatsapps))
"""


def _importados(arquivo: Path) -> set[str]:
    nomes: set[str] = set()
    for no in ast.walk(ast.parse(arquivo.read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            nomes.update(a.name for a in no.names)
        elif isinstance(no, ast.ImportFrom) and no.module:
            nomes.add(no.module)
            nomes.update(f"{no.module}.{a.name}" for a in no.names)
    return nomes


def test_o_pacote_nao_importa_ia_nem_rede_nem_banco():
    for arquivo in PACOTE.glob("*.py"):
        if arquivo.name in DO_TRANSPORTE:
            continue
        importados = _importados(arquivo)
        assert not (importados & PROIBIDOS), arquivo.name
        de_raio_x = {n for n in importados if n.startswith("raio_x.")}
        assert {n for n in de_raio_x if not n.startswith("raio_x.site")} <= (
            PERMITIDOS_DE_RAIO_X
            | {"raio_x.contatos.LIMITE", "raio_x.contatos.extrair_contatos"}
            | {"raio_x.empresas.IdentidadeInvalida", "raio_x.empresas.normalizar_cnpj"}
            | {"raio_x.erros.ErroSift"}
        ), arquivo.name


def test_sem_provedor_de_ia_os_contatos_validos_continuam(tmp_path):
    pagina = tmp_path / "pagina.html"
    pagina.write_text(ler("pagina_completa.html"), encoding="utf-8")
    ambiente = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(PACOTE.parents[1])}
    resultado = subprocess.run(  # noqa: S603 - interpretador atual, argumentos fixos
        [sys.executable, "-I", "-c", SCRIPT, str(pagina), URL_COMPLETA],
        capture_output=True,
        text=True,
        check=False,
        env=ambiente,
        timeout=60,
    )
    assert resultado.returncode == 0, resultado.stderr[-500:]
    emails, telefones, whatsapps = resultado.stdout.splitlines()
    assert emails == "['contato@clinica.example', 'json@clinica.example']"
    assert telefones == "['552133334444', '552133335555', '5521988887777']"
    assert whatsapps == "['5521977776666', '5521988887777']"


def test_a_extracao_nao_abre_conexao(monkeypatch):
    import socket

    def _proibido(*_args, **_kwargs):
        raise AssertionError("a extração tentou usar a rede")

    for nome in ("socket", "create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, nome, _proibido)
    dados = extrair(URL_COMPLETA, ler("pagina_completa.html"))
    assert dados.emails and dados.telefones
