"""Sem IA e sem rede: os contatos válidos continuam disponíveis (#170)."""

import ast
import collections.abc
import subprocess
import sys
from importlib.util import resolve_name
from pathlib import Path

import pytest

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
# O transporte (#169) busca a página: fala com a rede e com o Policy Gate por definição.
DO_TRANSPORTE = {"corpo.py", "rede.py", "ritmo.py", "robots.py", "transporte.py"}
# A extração (#170) recebe o HTML já buscado: guarda ESTRITA, sem isenção para o prefixo
# `raio_x.site`. Ela não importa transporte, rede, conector nem IA (ressalva do QA no PR #179).
DA_EXTRACAO = {"extracao.py", "__init__.py"}
# O conector (#171) junta transporte e extração (e o Policy Gate). Pode usar `httpx` para o cliente
# injetado, mas não abre socket, não roda processo, não toca banco e não chama IA nem navegador.
DO_CONECTOR = {"conector.py", "manifesto.py", "texto.py"}
DE_AGREGADORES = {"agregadores.py"}
DO_LEITOR = {"leitor_busca.py"}
DA_BUSCA = {"busca_transitoria.py"}
DO_REUSO = {"reuso.py"}
# A consulta avulsa (#253) tem os imports conferidos em `test_consulta_brasilapi.py`.
DA_CONSULTA = {"consulta_brasilapi.py"}
PROIBIDOS_DO_CONECTOR = (PROIBIDOS - {"httpx", "http"}) | {
    "crawl4ai",
    "playwright",
    "selenium",
    "raio_x.provedores_ia",
}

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


def _importacoes(codigo: str) -> collections.abc.Iterator[tuple[str | None, str]]:
    """Origem do from (None no import direto) e nome completo antes do alias."""
    for no in ast.walk(ast.parse(codigo)):
        if isinstance(no, ast.Import):
            for item in no.names:
                yield None, item.name
        elif isinstance(no, ast.ImportFrom):
            caminho = "." * no.level + (no.module or "")
            try:
                origem = resolve_name(caminho, "raio_x.site")
            except ImportError as erro:
                raise ValueError(f"importação relativa inválida: {caminho}") from erro
            for item in no.names:
                yield origem, f"{origem}.{item.name}"


def _importados(arquivo: Path) -> set[str]:
    nomes: set[str] = set()
    for origem, nome in _importacoes(arquivo.read_text(encoding="utf-8")):
        if origem:
            nomes.add(origem)
        nomes.add(nome)
    return nomes


def _de_raio_x(importados: set[str]) -> set[str]:
    return {n for n in importados if n.startswith("raio_x.")}


def test_todo_modulo_do_pacote_esta_classificado():
    nomes = {arquivo.name for arquivo in PACOTE.glob("*.py")}
    assert (
        nomes
        == DO_TRANSPORTE
        | DA_EXTRACAO
        | DO_CONECTOR
        | DA_BUSCA
        | DO_REUSO
        | DE_AGREGADORES
        | DO_LEITOR
        | DA_CONSULTA
    )


def _verificar_reuso(codigo: str) -> None:
    """O reuso remonta páginas em memória. Banco e transporte ficam fora."""
    modulos = {
        collections.abc.__name__,
        "dataclasses",
        "datetime",
        "typing",
        "raio_x.erros",
        "raio_x.frescor",
        "raio_x.site.manifesto",
    }
    simbolos = {
        "raio_x.site.transporte.Pagina",
        "raio_x.site.conector.LeituraDoSite",
        "raio_x.site.conector.PaginaDoSite",
        "raio_x.site.conector.pagina_do_site",
    }
    for origem, nome in _importacoes(codigo):
        assert origem in modulos or nome in simbolos, nome


def test_reuso_so_remonta_paginas_sem_rede_banco_ou_ia():
    for nome in DO_REUSO:
        _verificar_reuso((PACOTE / nome).read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "codigo",
    [
        "import socket",
        "from .conector import ler_site",
        "from .transporte import Transporte",
        "from raio_x import db",
        "from .. import provedores_ia",
    ],
)
def test_reuso_recusa_dependencia_externa(codigo):
    with pytest.raises(AssertionError):
        _verificar_reuso(codigo)


def test_agregadores_so_importa_tipos_e_contrato_de_pistas():
    permitidos = {collections.abc.__name__, "dataclasses", "typing", "raio_x.pistas"}
    for nome in DE_AGREGADORES:
        for modulo in _importados(PACOTE / nome):
            assert modulo in permitidos or modulo.rpartition(".")[0] in permitidos


def _verificar_busca(codigo: str) -> None:
    proibidos = (
        PROIBIDOS
        | PROIBIDOS_DO_CONECTOR
        | {
            "raio_x.db",
            "raio_x.arquivos",
            "raio_x.execucao",
            "raio_x.exportar",
            *(f"raio_x.site.{m[:-3]}" for m in DO_TRANSPORTE),
        }
    )
    conector = "raio_x.site.conector"
    permitidos = {
        "LIMITE_DE_CANDIDATOS",
        "Indicio",
        "Situacao",
        "decidir_dominio_oficial",
    }
    prefixos = tuple(f"{p}." for p in proibidos)
    for origem, nome in _importacoes(codigo):
        if nome in proibidos or nome.startswith(prefixos):
            raise AssertionError(f"dependência proibida na busca: {nome}")
        if origem == conector and nome.removeprefix(f"{conector}.") in permitidos:
            continue
        if nome == conector or nome.startswith(f"{conector}."):
            raise AssertionError(f"acesso proibido ao conector: {nome}")


def test_busca_usa_decisao_do_conector_sem_importar_transporte_ia_ou_gravacao():
    for nome in DA_BUSCA:
        _verificar_busca((PACOTE / nome).read_text(encoding="utf-8"))


@pytest.mark.parametrize("arquivo", sorted(DO_TRANSPORTE))
def test_varredura_dos_modulos_reais_de_transporte(arquivo):
    assert _importados(PACOTE / arquivo)


@pytest.mark.parametrize(
    ("absoluta", "relativa"),
    [
        ("from raio_x.site import conector", "from . import conector"),
        ("from raio_x import db", "from .. import db"),
        ("from raio_x.site import conector as c", "from ..site import conector as c"),
        ("from raio_x.contatos import LIMITE", "from ..contatos import LIMITE as teto"),
        (
            "from raio_x.site.conector import decidir_dominio_oficial",
            "from .conector import decidir_dominio_oficial",
        ),
    ],
)
def test_issue_235_importacoes_equivalentes(absoluta, relativa):
    esperado = list(_importacoes(absoluta))
    assert esperado and list(_importacoes(relativa)) == esperado


@pytest.mark.parametrize(
    "codigo", ["from ... import db", "from ...site import conector"]
)
def test_issue_235_nivel_invalido(codigo):
    with pytest.raises(ValueError, match="importação relativa inválida"):
        _verificar_busca(codigo)


@pytest.mark.parametrize(
    "origem", ["raio_x.site.conector", ".conector", "..site.conector"]
)
@pytest.mark.parametrize(
    "simbolo",
    ["LIMITE_DE_CANDIDATOS", "Indicio", "Situacao", "decidir_dominio_oficial"],
)
@pytest.mark.parametrize("alias", ["", " as permitido"])
def test_issue_235_busca_aceita_por_nome(origem, simbolo, alias):
    _verificar_busca(f"from {origem} import {simbolo}{alias}")


@pytest.mark.parametrize(
    "codigo",
    [
        "import raio_x.site.conector",
        "import raio_x.site.conector.Indicio",
        "from raio_x.site import conector",
        "from . import conector",
        "from ..site import conector",
    ],
)
@pytest.mark.parametrize("alias", ["", " as Indicio"])
def test_issue_235_busca_recusa_namespace(codigo, alias):
    with pytest.raises(
        AssertionError, match="acesso proibido ao conector: raio_x[.]site[.]conector"
    ):
        _verificar_busca(codigo + alias)


@pytest.mark.parametrize(
    "origem", ["raio_x.site.conector", ".conector", "..site.conector"]
)
@pytest.mark.parametrize("simbolo", ["*", "outro", "Indicio, outro as Situacao"])
def test_issue_235_busca_recusa_simbolo(origem, simbolo):
    with pytest.raises(AssertionError, match="acesso proibido ao conector"):
        _verificar_busca(f"from {origem} import {simbolo}")


@pytest.mark.parametrize(
    ("absoluta", "relativa", "proibido"),
    [
        (
            "from raio_x.site import transporte",
            "from . import transporte",
            "raio_x.site.transporte",
        ),
        (
            "from raio_x.site.rede import Prazo",
            "from .rede import Prazo as P",
            "raio_x.site.rede.Prazo",
        ),
        ("from raio_x import db", "from .. import db", "raio_x.db"),
        (
            "from raio_x import provedores_ia",
            "from .. import provedores_ia as ia",
            "raio_x.provedores_ia",
        ),
    ],
)
def test_issue_235_busca_recusa_dependencia(absoluta, relativa, proibido):
    for codigo in (absoluta, relativa):
        with pytest.raises(AssertionError) as erro:
            _verificar_busca(codigo)
        assert str(erro.value) == f"dependência proibida na busca: {proibido}"


def test_issue_235_importacao_permitida_nao_oculta_namespace():
    permitido = "from .conector import Indicio"
    _verificar_busca(permitido)
    with pytest.raises(AssertionError, match="acesso proibido ao conector"):
        _verificar_busca(permitido + "\nfrom . import conector as c")
    _verificar_busca(permitido)


def test_a_extracao_nao_importa_ia_nem_rede_nem_banco_nem_o_transporte():
    for nome in sorted(DA_EXTRACAO):
        importados = _importados(PACOTE / nome)
        assert not (importados & PROIBIDOS), nome
        # Sem prefixo isento: nada de `raio_x.site.*` (transporte, rede, conector) na extração.
        assert _de_raio_x(importados) <= (
            PERMITIDOS_DE_RAIO_X
            | {"raio_x.contatos.LIMITE", "raio_x.contatos.extrair_contatos"}
            | {"raio_x.empresas.IdentidadeInvalida", "raio_x.empresas.normalizar_cnpj"}
            | {"raio_x.erros.ErroSift"}
            # Máscara pura, sem E/S, para CPF em razão social e descrição (#293).
            | {
                "raio_x.mascara_cpf",
                "raio_x.mascara_cpf.CPF_MASCARA",
                "raio_x.mascara_cpf.mascarar_cpf_no_nome",
            }
        ), nome


def test_o_conector_nao_importa_ia_navegador_socket_nem_banco():
    for nome in sorted(DO_CONECTOR):
        importados = _importados(PACOTE / nome)
        proibidos = {
            n
            for n in importados
            if n in PROIBIDOS_DO_CONECTOR
            or any(n.startswith(f"{p}.") for p in PROIBIDOS_DO_CONECTOR)
        }
        assert not proibidos, (nome, proibidos)


def test_so_o_conector_junta_transporte_e_extracao():
    for nome in sorted(DA_EXTRACAO | DO_CONECTOR - {"conector.py"}):
        irmaos = {n for n in _importados(PACOTE / nome) if n.startswith("raio_x.site.")}
        assert not (irmaos & {f"raio_x.site.{m[:-3]}" for m in DO_TRANSPORTE}), nome
        assert not any(n.startswith("raio_x.site.conector") for n in irmaos), nome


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


def _verificar_leitor(codigo: str) -> None:
    permitidos = {
        "collections.abc.Callable",
        "urllib.parse.urlsplit",
        "raio_x.empresas.normalizar_cnpj",
        "raio_x.empresas.normalizar_recurso",
        "raio_x.site.conector.TIPOS_HTML",
        "raio_x.site.conector.LeituraDoSite",
        "raio_x.site.conector.PaginaDoSite",
        "raio_x.site.extracao.DadosDoSite",
    }
    for origem, nome in _importacoes(codigo):
        assert origem and nome in permitidos, f"dependência proibida no leitor: {nome}"


def test_leitor_so_importa_contratos_e_normalizadores():
    for nome in DO_LEITOR:
        _verificar_leitor((PACOTE / nome).read_text(encoding="utf-8"))


@pytest.mark.parametrize("prefixo", ["raio_x.site", "", "..site"])
def test_leitor_recusa_juncao_de_transporte_e_extracao(prefixo):
    base = prefixo + "."
    contrato = f"from {base}conector import LeituraDoSite as Leitura"
    _verificar_leitor(contrato)
    for caminho in (
        "conector import ler_site as ler",
        "conector import abrir_transporte",
        "conector import *",
        "transporte import Transporte",
        "extracao import extrair",
        "busca_transitoria import buscar_dominio",
    ):
        with pytest.raises(AssertionError, match="dependência proibida no leitor"):
            _verificar_leitor(f"{contrato}\nfrom {base}{caminho}")


@pytest.mark.parametrize(
    "codigo",
    [
        "import raio_x.site.conector as c",
        "from . import conector",
        "from raio_x.site import transporte",
        "from .. import db",
        "from raio_x import exportar",
        "from .. import provedores_ia",
        "import httpx",
        "import socket",
        "import sqlite3",
    ],
)
def test_leitor_recusa_namespace_e_infraestrutura(codigo):
    with pytest.raises(AssertionError, match="dependência proibida no leitor"):
        _verificar_leitor(codigo)
