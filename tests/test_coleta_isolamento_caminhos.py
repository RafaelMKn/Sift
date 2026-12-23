"""Erro inesperado num site no comando `coletar`, na web e no uso direto (#278). Só dados sintéticos."""

import asyncio
import csv
import json
import logging
import subprocess
import sys
import textwrap
from contextlib import contextmanager

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from raio_x import cli, coleta, pipeline  # noqa: E402
from raio_x.arquivos import ler_json_resultado  # noqa: E402
from raio_x.coleta import ERRO_INESPERADO, coletar_linha  # noqa: E402
from raio_x.observabilidade import NOME_LOGGER  # noqa: E402
from raio_x.site import conector  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.processamento import avaliar_itens  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402

from test_pipeline import VerificadorFalso, escrever_csv, ok  # noqa: E402
from test_web import _esperar  # noqa: E402

URLS = [f"https://example-{letra}.com.br/" for letra in "abc"]
RUIM = URLS[1]
MARCADOR = "marcador-sintetico-da-excecao"


def _fabrica(erro: BaseException | None = None):
    """Fábrica de buscador; com `erro`, a leitura do segundo site o levanta."""

    def buscar(url: str) -> dict:
        if erro is not None and url == RUIM:
            raise erro
        return ok(url)

    @contextmanager
    def abrir():
        yield buscar

    return abrir


def _planilha(tmp_path):
    return escrever_csv(tmp_path, list(enumerate(URLS, 1)))


def _como_antes() -> list[dict]:
    """O que `coletar_linha`, chamada direto como antes da #278, produz para o mesmo lote."""
    itens = avaliar_itens(
        [{"id": str(n), "url_bruta": url} for n, url in enumerate(URLS, 1)]
    )
    with _fabrica()() as buscar:
        return [_estavel(coletar_linha(item, buscar)) for item in itens]


def _estavel(registro: dict) -> dict:
    fora = ("coletado_em", "rodada", "evidencia")
    return {k: v for k, v in registro.items() if k not in fora}


def _status(registros: list[dict]) -> list[tuple[str, str]]:
    return [(r["status_coleta"], r["pendencia"]) for r in registros]


FALHA = [("ok", ""), ("inconclusiva", ERRO_INESPERADO), ("ok", "")]


def _textos_da_pasta(pasta) -> str:
    return "".join(
        p.read_text(encoding="utf-8", errors="replace")
        for p in pasta.rglob("*")
        if p.is_file()
    )


@pytest.fixture(autouse=True)
def _logger_restaurado():
    logger = logging.getLogger(NOME_LOGGER)
    antes, nivel = list(logger.handlers), logger.level
    yield
    logger.handlers[:] = antes
    logger.setLevel(nivel)


def _rodar_comando(tmp_path, monkeypatch, fabrica, planilha=None):
    monkeypatch.setattr(conector, "BuscadorSite", fabrica)
    saida = tmp_path / "saida"
    codigo = cli.main(["coletar", str(planilha or _planilha(tmp_path)), str(saida)])
    return codigo, saida


# ------------------------------------------------------------------ comando `coletar`
def test_issue_278_comando_coletar_entrega_o_lote_com_a_segunda_linha_como_falha(
    tmp_path, monkeypatch, capsys, caplog
):
    with caplog.at_level(logging.INFO, logger=NOME_LOGGER):
        codigo, saida = _rodar_comando(
            tmp_path, monkeypatch, _fabrica(RuntimeError(MARCADOR))
        )

    registros = ler_json_resultado(saida / "resultado.json")
    assert codigo == 0
    assert _status(registros) == FALHA
    assert registros[1]["evidencia"] is None
    escrito = capsys.readouterr()
    assert MARCADOR not in escrito.out + escrito.err + caplog.text
    assert MARCADOR not in _textos_da_pasta(saida)
    avisos = [r for r in caplog.records if r.getMessage() == ERRO_INESPERADO]
    assert [(r.item, r.tipo_erro, r.exc_info) for r in avisos] == [
        ("2", "RuntimeError", None)
    ]


def test_issue_278_comando_coletar_sem_erro_entrega_o_mesmo_de_antes(
    tmp_path, monkeypatch
):
    _, saida = _rodar_comando(tmp_path, monkeypatch, _fabrica())

    registros = ler_json_resultado(saida / "resultado.json")
    assert [_estavel(r) for r in registros] == _como_antes()


@pytest.mark.parametrize(
    "erro", [KeyboardInterrupt(), SystemExit(3), asyncio.CancelledError()]
)
def test_issue_278_comando_coletar_propaga_interrupcao_e_cancelamento(
    tmp_path, monkeypatch, erro
):
    with pytest.raises(type(erro)):
        _rodar_comando(tmp_path, monkeypatch, _fabrica(erro))

    assert not (tmp_path / "saida" / "resultado.json").exists()


@pytest.mark.parametrize(
    ("conteudo", "erro"),
    [(None, FileNotFoundError), (b"id,url_bruta\n1,\xff\xfe\n", UnicodeDecodeError)],
)
def test_issue_278_comando_coletar_para_com_planilha_ilegivel(
    tmp_path, monkeypatch, conteudo, erro
):
    planilha = tmp_path / "entrada.csv"
    if conteudo is not None:
        planilha.write_bytes(conteudo)

    with pytest.raises(erro):
        _rodar_comando(tmp_path, monkeypatch, _fabrica(), planilha)

    assert not (tmp_path / "saida" / "resultado.json").exists()


def test_issue_278_comando_coletar_para_quando_a_gravacao_falha(tmp_path, monkeypatch):
    def gravar(*_):
        raise OSError("disco cheio")

    monkeypatch.setattr(pipeline, "gravar_json_resultado", gravar)

    with pytest.raises(OSError, match="disco cheio"):
        _rodar_comando(tmp_path, monkeypatch, _fabrica(RuntimeError(MARCADOR)))


def test_issue_278_comando_coletar_para_quando_o_buscador_nao_abre(
    tmp_path, monkeypatch
):
    def fabrica():
        raise RuntimeError("buscador não abriu")

    with pytest.raises(RuntimeError, match="buscador não abriu"):
        _rodar_comando(tmp_path, monkeypatch, fabrica)

    assert not (tmp_path / "saida" / "resultado.json").exists()


# ------------------------------------------------------------------ web em memória
def _lote_web(tmp_path, fabrica):
    """Roda o lote pela web e devolve a tarefa e o que as rotas de leitura respondem."""
    saida = tmp_path / "saida"
    tarefas = Tarefas(saida, fabrica_buscador=fabrica, verificar_fn=VerificadorFalso())
    with TestClient(
        criar_app(saida, dist=tmp_path / "sem-dist", tarefas=tarefas)
    ) as cliente:
        envio = cliente.post(
            "/api/tarefas/lote/upload",
            files={"arquivo": ("leads.csv", _planilha(tmp_path).read_bytes())},
        )
        assert envio.status_code == 202, envio.text
        tarefa = _esperar(cliente, envio.json()["id"])
        rotas = ["/api/fila", "/api/fila/exportar.csv", "/api/fit"]
        rotas += [f"/api/lojas/{n}" for n in (1, 2, 3)]
        lidas = {rota: cliente.get(rota) for rota in rotas}
    return tarefa, lidas, saida


def _loja(resposta) -> dict:
    """A loja sem o que muda entre duas rodadas ou depende das outras linhas (a posição)."""
    fora = ("posicao", "rodada", "coletado_em", "lote_id")
    return {k: v for k, v in resposta.json().items() if k not in fora}


def test_issue_278_tarefa_web_termina_e_as_rotas_leem_a_linha_com_falha(
    tmp_path, caplog
):
    (tmp_path / "bom").mkdir()
    (tmp_path / "ruim").mkdir()
    _, sem_erro, _ = _lote_web(tmp_path / "bom", _fabrica())

    with caplog.at_level(logging.INFO, logger=NOME_LOGGER):
        tarefa, lidas, saida = _lote_web(
            tmp_path / "ruim", _fabrica(RuntimeError(MARCADOR))
        )

    assert (tarefa["estado"], tarefa["erro"]) == ("concluida", None)
    assert {r.status_code for r in lidas.values()} == {200}
    for n in (1, 3):
        assert _loja(lidas[f"/api/lojas/{n}"]) == _loja(sem_erro[f"/api/lojas/{n}"])
    fila = lidas["/api/fila"].json()
    assert sorted(loja["id"] for loja in fila["lojas"]) == ["1", "2", "3"]
    linhas = csv.DictReader(lidas["/api/fila/exportar.csv"].text.splitlines())
    assert len(list(linhas)) == 3
    assert ERRO_INESPERADO in lidas["/api/lojas/2"].text
    assert MARCADOR not in "".join(r.text for r in lidas.values()) + caplog.text
    assert MARCADOR not in _textos_da_pasta(saida)
    assert ERRO_INESPERADO in caplog.messages


def test_issue_278_tarefa_web_sem_erro_entrega_o_mesmo_de_antes(tmp_path):
    _, _, saida = _lote_web(tmp_path, _fabrica())

    [resultado] = saida.glob("lotes/*/resultado.json")
    coletados = [_estavel(r["coleta"]) for r in ler_json_resultado(resultado)]
    assert coletados == _como_antes()


def _tarefas_sincronas(tmp_path, monkeypatch, fabrica):
    """O executor vira chamada direta: o que a thread engoliria chega ao teste."""
    tarefas = Tarefas(
        tmp_path / "saida", fabrica_buscador=fabrica, verificar_fn=VerificadorFalso()
    )
    monkeypatch.setattr(tarefas, "_submeter", lambda trabalho: trabalho())
    return tarefas


@pytest.mark.parametrize(
    "erro", [KeyboardInterrupt(), SystemExit(3), asyncio.CancelledError()]
)
def test_issue_278_tarefa_web_propaga_interrupcao_e_cancelamento(
    tmp_path, monkeypatch, erro
):
    tarefas = _tarefas_sincronas(tmp_path, monkeypatch, _fabrica(erro))

    with pytest.raises(type(erro)):
        tarefas.processar_planilha(_planilha(tmp_path))

    assert not list((tmp_path / "saida").glob("lotes/*/resultado.json"))


def test_issue_278_tarefa_web_falha_quando_a_gravacao_falha(tmp_path, monkeypatch):
    def gravar(*_):
        raise OSError("disco cheio")

    monkeypatch.setattr(pipeline, "gravar_json_resultado", gravar)
    tarefas = _tarefas_sincronas(
        tmp_path, monkeypatch, _fabrica(RuntimeError(MARCADOR))
    )

    tarefa = tarefas.obter(tarefas.processar_planilha(_planilha(tmp_path))["id"])

    assert (tarefa["estado"], tarefa["erro"]) == ("falhou", "OSError: disco cheio")


def test_issue_278_tarefa_web_falha_quando_o_buscador_nao_abre(tmp_path, monkeypatch):
    def fabrica():
        raise RuntimeError("buscador não abriu")

    tarefas = _tarefas_sincronas(tmp_path, monkeypatch, fabrica)

    tarefa = tarefas.obter(tarefas.processar_planilha(_planilha(tmp_path))["id"])

    assert tarefa["estado"] == "falhou"
    assert tarefa["erro"] == "RuntimeError: buscador não abriu"


# ------------------------------------------------------------------ uso direto
EXECUTOR = textwrap.dedent(
    """
    import runpy
    import sys
    from contextlib import contextmanager

    import raio_x.site.conector as conector

    @contextmanager
    def buscador():
        def buscar(url):
            if url == "https://example-b.com.br/":
                raise RuntimeError("marcador-sintetico-da-excecao")
            return {"status": 200, "url_final": url, "evidencia_loja": True,
                    "markdown": "loja sintetica", "erro": ""}

        yield buscar

    conector.BuscadorSite = buscador
    runpy.run_module("raio_x.coleta", run_name="__main__", alter_sys=True)
    """
)


def test_issue_278_uso_direto_mostra_o_aviso_no_terminal(tmp_path):
    executor = tmp_path / "apoio" / "executor.py"
    executor.parent.mkdir()
    executor.write_text(EXECUTOR, encoding="utf-8")

    rodada = subprocess.run(  # noqa: S603 — interpretador do próprio teste, sem shell.
        [sys.executable, str(executor), str(_planilha(tmp_path)), "saida"],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=tmp_path,
    )

    assert rodada.returncode == 0, rodada.stderr
    linhas = [json.loads(linha) for linha in rodada.stderr.splitlines() if linha]
    [aviso] = [x for x in linhas if x["nivel"] == "WARNING"]
    assert (aviso["evento"], aviso["tipo_erro"], aviso["item"]) == (
        ERRO_INESPERADO,
        "RuntimeError",
        2,
    )
    assert "excecao" not in aviso
    assert MARCADOR not in rodada.stdout + rodada.stderr


def test_issue_278_main_da_coleta_configura_o_log(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(conector, "BuscadorSite", _fabrica(RuntimeError(MARCADOR)))

    codigo = coleta.main([str(_planilha(tmp_path)), str(tmp_path / "saida")])

    erro = capsys.readouterr().err
    assert codigo == 0
    assert ERRO_INESPERADO in erro and MARCADOR not in erro
