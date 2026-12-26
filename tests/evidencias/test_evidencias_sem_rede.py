"""Sem IA, sem rede e sem banco: fronteiras do pacote de evidências (#200, critério 8)."""

import ast
import socket
from pathlib import Path

import pytest
from evidencias_sinteticas import PRAZO, WS_A, claim_telefone, evidencia, montar
from pytest_socket import SocketBlockedError

PACOTE = Path(__file__).resolve().parents[2] / "src" / "raio_x" / "evidencias"
PERMITIDOS_DE_RAIO_X = {
    "raio_x.erros",
    "raio_x.empresas",
    "raio_x.observacoes",
    "raio_x.verificacao_evidencia",
}
# Biblioteca padrão: nada de rede, processo nem arquivo.
PERMITIDOS_DA_BIBLIOTECA_PADRAO = {
    "contextlib",
    "copy",
    "dataclasses",
    "datetime",
    "enum",
    "hashlib",
    "re",
    "threading",
    "typing",
    "unicodedata",
    "uuid",
}


def _importados(arquivo: Path) -> set[str]:
    nomes: set[str] = set()
    for no in ast.walk(ast.parse(arquivo.read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            nomes.update(alias.name for alias in no.names)
        elif isinstance(no, ast.ImportFrom):
            nomes.add(("." * no.level) + (no.module or ""))
    return nomes


def test_o_ambiente_de_teste_bloqueia_a_rede():
    with pytest.raises(SocketBlockedError):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM)


def test_o_pacote_so_importa_o_que_o_contrato_permite():
    arquivos = sorted(PACOTE.glob("*.py"))
    assert len(arquivos) >= 7
    for arquivo in arquivos:
        for nome in _importados(arquivo):
            assert (
                nome in PERMITIDOS_DE_RAIO_X
                or (
                    arquivo.name in {"servico.py", "tipos.py"}
                    and nome == "raio_x.frescor"
                )
                or (
                    arquivo.name == "servico.py"
                    and nome in {"raio_x.site.extracao", "raio_x.mascara_cpf"}
                )
                or nome in PERMITIDOS_DA_BIBLIOTECA_PADRAO
                or nome.split(".") == ["collections", "abc"]
                or nome == "raio_x.evidencias"
                or nome.startswith("raio_x.evidencias.")
            ), f"{arquivo.name} importa {nome}"


def test_nenhum_modulo_de_ia_banco_web_coleta_ou_rede_e_importado():
    proibidos = (
        "raio_x.provedores_ia",
        "raio_x.db",
        "raio_x.web",
        "raio_x.coleta",
        "raio_x.catalogo",
        "anthropic",
        "httpx",
        "socket",
        "sqlite3",
        "subprocess",
    )
    for arquivo in PACOTE.glob("*.py"):
        for nome in _importados(arquivo):
            assert not nome.startswith(proibidos), f"{arquivo.name} importa {nome}"


def test_a_funcao_literal_vem_de_verificacao_evidencia():
    importados = _importados(PACOTE / "servico.py")
    assert "raio_x.verificacao_evidencia" in importados


def test_o_fluxo_inteiro_roda_sem_abrir_um_socket(monkeypatch):
    abertos: list[object] = []

    def espiar(*args: object, **kwargs: object) -> None:
        abertos.append(args)
        raise AssertionError("o serviço de evidências não deve abrir socket")

    monkeypatch.setattr(socket, "socket", espiar)
    monkeypatch.setattr(socket, "getaddrinfo", espiar)
    c = montar()
    claim = claim_telefone(c)
    ev = evidencia(c)
    c.servico.vincular(WS_A, claim.claim_id, ev.evidence_id)
    assert c.servico.situacao(WS_A, claim.claim_id, prazo=PRAZO).evidencias
    assert abertos == []
