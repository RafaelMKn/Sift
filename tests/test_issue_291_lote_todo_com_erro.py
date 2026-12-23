"""Lote em que todos os sites falham por erro inesperado não parece sucesso (#291). Só dados sintéticos."""

import logging
import traceback

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from raio_x import cli, coleta  # noqa: E402
from raio_x.arquivos import ler_json_resultado  # noqa: E402
from raio_x.coleta import ERRO_INESPERADO  # noqa: E402
from raio_x.observabilidade import NOME_LOGGER  # noqa: E402
from raio_x.site import conector, transporte  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402

from test_coleta_isolamento_caminhos import (  # noqa: E402
    MARCADOR,
    URLS,
    _textos_da_pasta,
)
from test_pipeline import VerificadorFalso, escrever_csv, ok  # noqa: E402
from test_web import _esperar  # noqa: E402

BLOQUEADA = "http://127.0.0.1/"
REVISAR = "https://example-login.com.br/"
TODOS = "3 de 3 sites acessados falharam por erro inesperado."
UM = "1 de 3 sites acessados falhou por erro inesperado."


def _fora_do_ar(url: str) -> dict:
    return {
        "status": 0,
        "url_final": url,
        "evidencia_loja": False,
        "markdown": "",
        "erro": "erro_de_rede",
    }


class _Buscador:
    """Buscador falso: levanta para as URLs em `ruins`; `fora` responde como site fora do ar."""

    def __init__(self, ruins=(), fora=False):
        self.ruins, self.fora = set(ruins), fora

    def __call__(self):
        return self

    def __enter__(self):
        return self.buscar

    def __exit__(self, *_):
        return None

    def buscar(self, url: str) -> dict:
        if url in self.ruins:
            raise RuntimeError(MARCADOR)
        return _fora_do_ar(url) if self.fora else ok(url)


@pytest.fixture(autouse=True)
def _logger_restaurado():
    logger = logging.getLogger(NOME_LOGGER)
    antes, nivel = list(logger.handlers), logger.level
    yield
    logger.handlers[:] = antes
    logger.setLevel(nivel)


def _planilha(tmp_path, urls=URLS):
    return escrever_csv(tmp_path, list(enumerate(urls, 1)))


# ------------------------------------------------------------------ comandos
def _comando(comando, tmp_path, monkeypatch, buscador, urls=URLS):
    monkeypatch.setattr(conector, "BuscadorSite", buscador)
    saida = tmp_path / "saida"
    args = [str(_planilha(tmp_path, urls)), str(saida)]
    if comando == "direto":
        return coleta.main(args), saida
    return cli.main([comando, *args]), saida


@pytest.mark.parametrize("comando", ["coletar", "rodar", "direto"])
def test_issue_291_comando_com_todos_os_sites_em_erro_sai_com_1_e_mantem_os_arquivos(
    comando, tmp_path, monkeypatch, capsys, caplog
):
    def verificar(*_):
        raise AssertionError("não segue para a verificação")

    monkeypatch.setattr(cli, "verificar_pasta", verificar)
    with caplog.at_level(logging.INFO, logger=NOME_LOGGER):
        codigo, saida = _comando(comando, tmp_path, monkeypatch, _Buscador(URLS))

    escrito = capsys.readouterr()
    assert codigo == 1
    assert TODOS in escrito.out
    assert len(ler_json_resultado(saida / "resultado.json")) == 3
    assert MARCADOR not in escrito.out + escrito.err + caplog.text
    assert MARCADOR not in _textos_da_pasta(saida)


@pytest.mark.parametrize("comando", ["coletar", "direto"])
def test_issue_291_comando_com_um_de_tres_em_erro_conclui_com_a_contagem(
    comando, tmp_path, monkeypatch, capsys
):
    codigo, _ = _comando(comando, tmp_path, monkeypatch, _Buscador(URLS[:1]))

    assert codigo == 0
    assert UM in capsys.readouterr().out


@pytest.mark.parametrize("comando", ["coletar", "direto"])
def test_issue_291_comando_com_sites_fora_do_ar_nao_muda(
    comando, tmp_path, monkeypatch, capsys
):
    codigo, saida = _comando(comando, tmp_path, monkeypatch, _Buscador(fora=True))

    assert codigo == 0
    assert "erro inesperado" not in capsys.readouterr().out
    registros = ler_json_resultado(saida / "resultado.json")
    assert [(r["status_coleta"], r["pendencia"]) for r in registros] == [
        ("inconclusiva", "erro_de_rede")
    ] * 3


@pytest.mark.parametrize(
    ("urls", "ruins", "codigo", "texto"),
    [
        (URLS[:1], URLS[:1], 1, "1 de 1 site acessado falhou"),
        # Linha bloqueada e duplicada não são sites acessados.
        ([BLOQUEADA, *URLS[:2], URLS[0]], URLS[:2], 1, "2 de 2 sites acessados"),
        ([BLOQUEADA], [], 0, ""),
        # Linha que espera revisão também não é site acessado.
        ([REVISAR, URLS[0]], URLS[:1], 1, "1 de 1 site acessado falhou"),
    ],
)
def test_issue_291_conta_so_os_sites_acessados(
    urls, ruins, codigo, texto, tmp_path, monkeypatch, capsys
):
    obtido, _ = _comando("coletar", tmp_path, monkeypatch, _Buscador(ruins), urls)

    saida = capsys.readouterr().out
    assert obtido == codigo
    assert texto in saida if texto else "erro inesperado" not in saida


def test_issue_291_fora_do_ar_junto_de_erro_conclui(tmp_path, monkeypatch, capsys):
    codigo, _ = _comando(
        "coletar", tmp_path, monkeypatch, _Buscador(URLS[:2], fora=True)
    )

    assert codigo == 0
    assert "2 de 3 sites acessados falharam" in capsys.readouterr().out


# ------------------------------------------------------------------ web em memória
def _enviar(cliente, tmp_path):
    envio = cliente.post(
        "/api/tarefas/lote/upload",
        files={"arquivo": ("leads.csv", _planilha(tmp_path).read_bytes())},
    )
    assert envio.status_code == 202, envio.text
    return _esperar(cliente, envio.json()["id"])


def _dois_lotes(tmp_path, segundo: _Buscador):
    """Um lote bom e depois o lote `segundo`; devolve as duas tarefas e o histórico."""
    saida = tmp_path / "saida"
    buscadores = iter([_Buscador(), segundo])
    tarefas = Tarefas(
        saida,
        fabrica_buscador=lambda: next(buscadores),
        verificar_fn=VerificadorFalso(),
    )
    with TestClient(
        criar_app(saida, dist=tmp_path / "sem-dist", tarefas=tarefas)
    ) as cliente:
        bom = _enviar(cliente, tmp_path)
        outro = _enviar(cliente, tmp_path)
        lotes = cliente.get("/api/lotes")
    return bom, outro, lotes, saida


def test_issue_291_tarefa_web_com_todos_em_erro_falha_e_mantem_o_lote_anterior(
    tmp_path, caplog
):
    with caplog.at_level(logging.INFO, logger=NOME_LOGGER):
        bom, ruim, lotes, saida = _dois_lotes(tmp_path, _Buscador(URLS))

    esperado = f"{TODOS} O lote não foi ativado."
    assert (ruim["estado"], ruim["erro"]) == ("falhou", esperado)
    historico = lotes.json()
    assert historico["ativo"] == bom["lote_id"]
    [falho] = [x for x in historico["lotes"] if x["lote_id"] == ruim["lote_id"]]
    assert (falho["estado"], falho["erro"]) == ("falhou", esperado)
    arquivos = saida / "lotes" / ruim["lote_id"]
    assert len(ler_json_resultado(arquivos / "resultado.json")) == 3
    respostas = str(ruim) + lotes.text
    assert ERRO_INESPERADO not in respostas
    assert MARCADOR not in respostas + caplog.text
    assert MARCADOR not in _textos_da_pasta(saida)


def test_issue_291_tarefa_web_com_um_de_tres_conclui_ativa_e_conta(tmp_path):
    _, outro, lotes, _ = _dois_lotes(tmp_path, _Buscador(URLS[:1]))

    assert (outro["estado"], outro["erro"], outro["aviso"]) == ("concluida", None, UM)
    assert lotes.json()["ativo"] == outro["lote_id"]


def test_issue_291_tarefa_web_com_sites_fora_do_ar_nao_muda(tmp_path):
    bom, outro, lotes, _ = _dois_lotes(tmp_path, _Buscador(fora=True))

    assert (outro["estado"], outro["erro"]) == ("concluida", None)
    assert "aviso" not in outro and "aviso" not in bom
    assert lotes.json()["ativo"] == outro["lote_id"]


def test_issue_291_consulta_em_erro_conclui_com_o_aviso(tmp_path):
    saida = tmp_path / "saida"
    tarefas = Tarefas(
        saida, fabrica_buscador=_Buscador(URLS), verificar_fn=VerificadorFalso()
    )
    with TestClient(
        criar_app(saida, dist=tmp_path / "sem-dist", tarefas=tarefas)
    ) as cliente:
        envio = cliente.post("/api/tarefas/consulta", json={"url": URLS[0]})
        tarefa = _esperar(cliente, envio.json()["id"])

    assert tarefa["estado"] == "concluida"
    assert tarefa["aviso"] == "1 de 1 site acessado falhou por erro inesperado."


# ------------------------------------------------------- cliente HTTP do BuscadorSite
SEM_CLIENTE = (
    "Não foi possível abrir o cliente HTTP da coleta. Confira a configuração "
    "de rede ou de proxy de onde o Sift roda."
)


def _cliente_que_nao_abre(*_args, **_kwargs):
    raise RuntimeError(MARCADOR)


@pytest.mark.parametrize("comando", ["coletar", "direto"])
def test_issue_291_cliente_http_que_nao_abre_para_antes_do_primeiro_site(
    comando, tmp_path, monkeypatch, capsys, caplog
):
    lidos: list[str] = []
    monkeypatch.setattr(transporte, "cliente_publico", _cliente_que_nao_abre)
    monkeypatch.setattr(conector, "ler_site", lambda _t, url: lidos.append(url))

    with (
        caplog.at_level(logging.INFO, logger=NOME_LOGGER),
        pytest.raises(conector.ColetaNaoIniciada) as falha,
    ):
        _comando(comando, tmp_path, monkeypatch, conector.BuscadorSite)

    # O traceback é o que o terminal mostra quando ninguém trata a exceção.
    terminal = "".join(traceback.format_exception(falha.value))
    escrito = capsys.readouterr()
    assert str(falha.value) == SEM_CLIENTE
    assert MARCADOR not in terminal + escrito.out + escrito.err + caplog.text
    assert lidos == []
    assert not (tmp_path / "saida" / "resultado.json").exists()


def test_issue_291_tarefa_web_falha_quando_o_cliente_http_nao_abre(
    tmp_path, monkeypatch, caplog
):
    monkeypatch.setattr(transporte, "cliente_publico", _cliente_que_nao_abre)
    saida = tmp_path / "saida"
    tarefas = Tarefas(saida, verificar_fn=VerificadorFalso())
    with (
        caplog.at_level(logging.INFO, logger=NOME_LOGGER),
        TestClient(
            criar_app(saida, dist=tmp_path / "sem-dist", tarefas=tarefas)
        ) as cliente,
    ):
        tarefa = _enviar(cliente, tmp_path)
        lotes = cliente.get("/api/lotes")

    esperado = f"ColetaNaoIniciada: {SEM_CLIENTE}"
    assert (tarefa["estado"], tarefa["erro"]) == ("falhou", esperado)
    [lote] = lotes.json()["lotes"]
    assert (lote["estado"], lote["erro"], lote["ativo"]) == ("falhou", esperado, False)
    assert not list(saida.glob("lotes/*/resultado.json"))
    assert MARCADOR not in str(tarefa) + lotes.text + caplog.text
    assert MARCADOR not in _textos_da_pasta(saida)
    assert "cliente_http_nao_abriu" in caplog.messages


def test_issue_291_cliente_criado_e_um_site_em_erro_o_lote_continua(
    tmp_path, monkeypatch
):
    """`BuscadorSite` real, com o cliente real; só a leitura do site é trocada (sem rede)."""
    criados = []
    real = transporte.cliente_publico

    def criar(*args, **kwargs):
        criados.append(real(*args, **kwargs))
        return criados[-1]

    def ler(_transporte, url):
        if url == URLS[0]:
            raise RuntimeError(MARCADOR)
        return url

    monkeypatch.setattr(transporte, "cliente_publico", criar)
    monkeypatch.setattr(conector, "ler_site", ler)
    monkeypatch.setattr(conector, "resposta_do_site", ok)

    codigo, saida = _comando("coletar", tmp_path, monkeypatch, conector.BuscadorSite)

    registros = ler_json_resultado(saida / "resultado.json")
    assert codigo == 0
    assert [r["status_coleta"] for r in registros] == ["inconclusiva", "ok", "ok"]
    # Um cliente por site (o primeiro é o da entrada), todos fechados.
    assert len(criados) == 3
    assert all(c.is_closed for c in criados)


def test_issue_291_cliente_da_entrada_e_fechado_sem_nenhum_site(monkeypatch):
    criados = []
    real = transporte.cliente_publico

    def criar(*args, **kwargs):
        criados.append(real(*args, **kwargs))
        return criados[-1]

    monkeypatch.setattr(transporte, "cliente_publico", criar)

    with conector.BuscadorSite():
        pass

    assert [c.is_closed for c in criados] == [True]
