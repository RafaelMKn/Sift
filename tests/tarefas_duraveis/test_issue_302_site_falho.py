"""Na web durável, o item que gasta as tentativas não derruba o lote (#302). Só dados sintéticos."""

import asyncio
import json
import logging
import os
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from stat import S_ISREG
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from raio_x import pipeline  # noqa: E402
from raio_x.arquivos import ler_json_resultado  # noqa: E402
from raio_x.coleta import ERRO_INESPERADO  # noqa: E402
from raio_x.db.backup_sqlite import ARQUIVOS_BANCO, PASTA_BANCO  # noqa: E402
from raio_x.erros import ErroPersistencia  # noqa: E402
from raio_x.execucao.fila import Fila  # noqa: E402
from raio_x.observabilidade import ARQUIVO_METRICAS, NOME_LOGGER  # noqa: E402
from raio_x.site import conector, transporte  # noqa: E402
from raio_x.web import processamento, tarefas_duraveis  # noqa: E402
from raio_x.web.app import criar_app  # noqa: E402
from raio_x.web.tarefas import Tarefas  # noqa: E402

from apoio import (  # noqa: E402
    URL_A,
    URL_B,
    URL_C,
    Queda,
    Relogio,
    csv_de,
    esperar,
    esperar_estado,
    execucao_do_banco,
    itens_do_banco,
    ligar,
    montar,
)
from test_pipeline import VerificadorFalso, ok  # noqa: E402
from test_web import _esperar  # noqa: E402

URLS = [URL_A, URL_B, URL_C]
MARCADOR = "marcador-sintetico-da-excecao"
TODOS = "3 de 3 sites acessados falharam por erro inesperado. O lote não foi ativado."
UM = "1 de 3 sites acessados falhou por erro inesperado."
SEM_CLIENTE = (
    "A coleta não começou: confira a configuração de rede do computador onde "
    "o Sift roda e envie de novo."
)


@pytest.fixture(autouse=True)
def _logger_restaurado():
    logger = logging.getLogger(NOME_LOGGER)
    antes, nivel = list(logger.handlers), logger.level
    yield
    logger.handlers[:] = antes
    logger.setLevel(nivel)


def _fora_do_ar(url: str) -> dict:
    return {
        "status": 0,
        "url_final": url,
        "evidencia_loja": False,
        "markdown": "",
        "erro": "erro_de_rede",
    }


class _Sites:
    """Buscador falso: as primeiras `falhas[url]` leituras levantam; `fora` responde fora do ar."""

    def __init__(self, falhas=None, *, fora=False):
        self.falhas, self.fora = dict(falhas or {}), fora
        self.pedidas: list[str] = []

    @contextmanager
    def __call__(self):
        yield self.buscar

    def buscar(self, url: str) -> dict:
        self.pedidas.append(url)
        if self.falhas.get(url, 0) >= self.pedidas.count(url):
            raise RuntimeError(MARCADOR)
        return _fora_do_ar(url) if self.fora else ok(url)


def _app(tmp_path, tarefas):
    return TestClient(
        criar_app(tmp_path / "saida", dist=tmp_path / "sem-dist", tarefas=tarefas)
    )


def _enviar(cliente, tmp_path, urls=URLS):
    envio = cliente.post(
        "/api/tarefas/lote/upload",
        files={"arquivo": ("leads.csv", csv_de(tmp_path, urls).read_bytes())},
    )
    assert envio.status_code == 202, envio.text
    return _esperar(cliente, envio.json()["id"])


def _memoria(tmp_path, sites, verificar=None):
    return Tarefas(
        tmp_path / "saida",
        fabrica_buscador=sites,
        verificar_fn=verificar or VerificadorFalso(),
    )


def _linhas(tmp_path, lote_id) -> list[dict]:
    """As linhas gravadas, sem o que muda de uma rodada para outra."""
    [arquivo] = (tmp_path / "saida").glob(f"lotes/{lote_id}/resultado.json")

    def estavel(valor):
        if isinstance(valor, dict):
            fora = ("coletado_em", "rodada")
            return {k: estavel(v) for k, v in valor.items() if k not in fora}
        return [estavel(v) for v in valor] if isinstance(valor, list) else valor

    return [estavel(r) for r in ler_json_resultado(arquivo)]


def _coleta(linha: dict) -> dict:
    return linha.get("coleta", linha)


def _textos(pasta: Path) -> str:
    # Ao fechar a última conexão, o SQLite incorpora o WAL ao banco e remove
    # os auxiliares. Leia o banco depois deles para cobrir também essa transição.
    auxiliares = {
        pasta / PASTA_BANCO / f"{nome}{sufixo}"
        for nome in ARQUIVOS_BANCO
        for sufixo in ("-wal", "-shm")
    }
    textos = []
    for arquivo in sorted(pasta.rglob("*"), key=lambda p: p not in auxiliares):
        try:
            if S_ISREG(arquivo.stat().st_mode):
                textos.append(arquivo.read_text(encoding="utf-8", errors="replace"))
        except FileNotFoundError:
            if arquivo not in auxiliares:
                raise
    return "".join(textos)


def _textos_da_saida(tarefas, pasta: Path, prazo=10.0) -> str:
    """`_textos` depois que o executor terminar o que já recebeu.

    O estado terminal sai antes de a rodada gravar `metricas_rodada.json`. O executor
    tem uma thread só: uma tarefa vazia só roda depois da que ainda está gravando.
    """
    assert tarefas._exec._max_workers == 1
    tarefas._exec.submit(lambda: None).result(timeout=prazo)
    return _textos(pasta)


@pytest.mark.parametrize("anterior", [False, True], ids=["sem-json", "com-json"])
@pytest.mark.parametrize("valor", ["limpo", MARCADOR])
def test_issue_413_varredura_espera_a_publicacao_das_metricas(
    tmp_path, monkeypatch, valor, anterior
):
    chegou, liberar, publicado = (threading.Event() for _ in range(3))
    publicacao = {}
    substituir, consultar = os.replace, Path.stat

    def segurar(origem, destino):
        if Path(destino).name != ARQUIVO_METRICAS:
            return substituir(origem, destino)
        publicacao.update(temporario=Path(origem), destino=Path(destino))
        if anterior:
            Path(destino).write_text('{"versao": "anterior"}', encoding="utf-8")
        chegou.set()
        publicacao["liberada"] = liberar.wait(10)
        Path(origem).write_text(json.dumps({"valor": valor}), encoding="utf-8")
        substituir(origem, destino)
        publicado.set()

    def consultar_apos_publicar(arquivo, **opcoes):
        # Sem a espera, a varredura lista o temporário e a publicação o leva antes da consulta.
        if arquivo == publicacao.get("temporario") and not liberar.is_set():
            liberar.set()
            assert publicado.wait(10), "a publicação não terminou"
        return consultar(arquivo, **opcoes)

    monkeypatch.setattr(os, "replace", segurar)
    tarefas = montar(tmp_path)
    try:
        with _app(tmp_path, tarefas) as cliente:
            assert _enviar(cliente, tmp_path)["estado"] == "concluida"
            assert chegou.wait(10), "a publicação não começou"
            destino = publicacao["destino"]
            assert publicacao["temporario"].exists() and not publicado.is_set()
            assert destino.exists() is anterior

            submeter = tarefas._exec.submit

            def submeter_e_liberar(*args, **opcoes):
                futuro = submeter(*args, **opcoes)
                liberar.set()
                return futuro

            monkeypatch.setattr(tarefas._exec, "submit", submeter_e_liberar)
            monkeypatch.setattr(Path, "stat", consultar_apos_publicar)
            textos = _textos_da_saida(tarefas, tmp_path / "saida")
    finally:
        liberar.set()

    assert publicacao["liberada"] and publicado.is_set()
    assert json.loads(destino.read_text(encoding="utf-8")) == {"valor": valor}
    assert valor in textos
    assert (MARCADOR in textos) == (valor == MARCADOR)


def test_issue_413_gravacao_que_nao_termina_falha_no_prazo(tmp_path):
    liberar = threading.Event()
    with ThreadPoolExecutor(max_workers=1) as executor:
        gravando = executor.submit(liberar.wait, 10)
        try:
            with pytest.raises(TimeoutError):
                _textos_da_saida(SimpleNamespace(_exec=executor), tmp_path, prazo=0.05)
            assert not gravando.done()
        finally:
            liberar.set()


@pytest.mark.parametrize("fechar", [False, True], ids=["presente", "removido"])
@pytest.mark.parametrize("valor", ["limpo", MARCADOR])
def test_issue_398_leitura_do_wal(tmp_path, monkeypatch, fechar, valor):
    pasta = tmp_path / "banco"
    pasta.mkdir()
    banco = pasta / "sift.sqlite3"
    wal = pasta / "sift.sqlite3-wal"
    ler = Path.read_text

    with closing(sqlite3.connect(banco)) as conexao:
        assert conexao.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        conexao.execute("CREATE TABLE dados (valor TEXT)")
        conexao.execute("INSERT INTO dados VALUES (?)", (valor,))
        conexao.commit()
        assert valor.encode() in wal.read_bytes()
        assert valor.encode() not in banco.read_bytes()

        def ler_apos_fechamento(arquivo, **opcoes):
            if arquivo == wal and fechar:
                conexao.close()
                assert not wal.exists()
            return ler(arquivo, **opcoes)

        monkeypatch.setattr(Path, "read_text", ler_apos_fechamento)
        textos = _textos(tmp_path)
        assert wal.exists() is not fechar
        assert valor in textos
        assert (MARCADOR in textos) == (valor == MARCADOR)


def test_issue_398_marcador_em_arquivo_estavel(tmp_path):
    arquivo = tmp_path / "resultado.json"
    arquivo.write_text("{}", encoding="utf-8")
    assert MARCADOR not in _textos(tmp_path)
    arquivo.write_text(f'["{MARCADOR}"]', encoding="utf-8")
    assert MARCADOR in _textos(tmp_path)


@pytest.mark.parametrize(
    ("nome", "erro"),
    [("resultado.json", FileNotFoundError), ("sift.sqlite3-wal", PermissionError)],
)
def test_issue_398_propaga_erro_de_leitura(tmp_path, monkeypatch, nome, erro):
    pasta = tmp_path / "banco"
    pasta.mkdir()
    alvo = pasta / nome
    alvo.touch()
    ler = Path.read_text

    def falhar(arquivo, **opcoes):
        if arquivo == alvo:
            raise erro("falha de leitura")
        return ler(arquivo, **opcoes)

    monkeypatch.setattr(Path, "read_text", falhar)
    with pytest.raises(erro, match="falha de leitura"):
        _textos(tmp_path)


def _coletas_do_banco(tmp_path, run_id) -> dict:
    return {
        i["recurso"]: (i["estado"], i["tentativas"])
        for i in itens_do_banco(tmp_path, run_id)
        if i["acao"] == "coletar"
    }


def _rodar(tmp_path, sites, verificar=None, urls=URLS):
    """Um lote pela API, na execução durável; devolve a tarefa terminada."""
    tarefas = montar(
        tmp_path, buscador=sites, verificar_fn=verificar or VerificadorFalso()
    )
    with _app(tmp_path, tarefas) as cliente:
        return _enviar(cliente, tmp_path, urls)


def test_issue_302_um_site_sempre_com_erro_conclui_ativa_e_as_rotas_respondem(
    tmp_path, caplog
):
    bons, ruins = tmp_path / "bom", tmp_path / "ruim"
    bons.mkdir()
    ruins.mkdir()
    bom = _rodar(bons, _Sites())
    sites = _Sites({URL_B: 99})
    tarefas = montar(ruins, buscador=sites)

    with (
        caplog.at_level(logging.INFO, logger=NOME_LOGGER),
        _app(ruins, tarefas) as cliente,
    ):
        tarefa = _enviar(cliente, ruins)
        rotas = ["/api/fila", "/api/fila/exportar.csv", "/api/fit", "/api/lotes"]
        rotas += [f"/api/lojas/{n}" for n in (1, 2, 3)]
        rotas += [f"/api/tarefas/{tarefa['id']}", f"/api/tarefas/{tarefa['id']}/itens"]
        rotas += [f"/api/tarefas/{tarefa['id']}/eventos", "/api/tarefas"]
        lidas = {rota: cliente.get(rota) for rota in rotas}

    assert (tarefa["estado"], tarefa["erro"], tarefa["aviso"]) == (
        "concluida",
        None,
        UM,
    )
    assert {r.status_code for r in lidas.values()} == {200}
    assert lidas["/api/lotes"].json()["ativo"] == tarefa["lote_id"]
    linhas, sem_erro = _linhas(ruins, tarefa["lote_id"]), _linhas(bons, bom["lote_id"])
    assert [linhas[0], linhas[2]] == [sem_erro[0], sem_erro[2]]
    falha = _coleta(linhas[1])
    assert (falha["id"], falha["status_coleta"], falha["pendencia"]) == (
        "2",
        "inconclusiva",
        ERRO_INESPERADO,
    )
    assert _coletas_do_banco(ruins, tarefa["id"])[URL_B] == ("falhou", 2)
    assert lidas[f"/api/tarefas/{tarefa['id']}"].json()["funil"]["falhou"] == 1
    itens = lidas[f"/api/tarefas/{tarefa['id']}/itens"].json()["itens"]
    assert [i["recurso"] for i in itens if i["estado"] == "falhou"] == [URL_B]
    [listada] = lidas["/api/tarefas"].json()
    assert listada["aviso"] == UM
    assert len(lidas["/api/fila"].json()["lojas"]) == 3
    assert ERRO_INESPERADO in caplog.messages
    assert MARCADOR not in "".join(r.text for r in lidas.values()) + caplog.text
    assert MARCADOR not in _textos_da_saida(tarefas, ruins / "saida")


def test_issue_302_erro_so_na_primeira_tentativa_nao_tem_aviso(tmp_path):
    tarefa = _rodar(tmp_path, _Sites({URL_B: 1}))

    assert (tarefa["estado"], tarefa["erro"]) == ("concluida", None)
    assert "aviso" not in tarefa
    assert _coletas_do_banco(tmp_path, tarefa["id"])[URL_B] == ("concluido", 2)
    assert [
        _coleta(x)["status_coleta"] for x in _linhas(tmp_path, tarefa["lote_id"])
    ] == ["ok"] * 3


def test_issue_302_os_tres_com_erro_falha_e_mantem_o_lote_anterior(tmp_path, caplog):
    buscadores = iter([_Sites(), _Sites(dict.fromkeys(URLS, 99))])
    verificador = VerificadorFalso()
    tarefas = montar(
        tmp_path, buscador=lambda: next(buscadores)(), verificar_fn=verificador
    )

    with (
        caplog.at_level(logging.INFO, logger=NOME_LOGGER),
        _app(tmp_path, tarefas) as cliente,
    ):
        bom = _enviar(cliente, tmp_path)
        chamadas = len(verificador.chamadas)
        ruim = _enviar(cliente, tmp_path)
        lotes = cliente.get("/api/lotes")

    assert (ruim["estado"], ruim["erro"]) == ("falhou", TODOS)
    assert "aviso" not in ruim
    assert execucao_do_banco(tmp_path, ruim["id"])["motivo"] == "limite_de_tentativas"
    assert lotes.json()["ativo"] == bom["lote_id"]
    [falho] = [x for x in lotes.json()["lotes"] if x["lote_id"] == ruim["lote_id"]]
    assert (falho["estado"], falho["erro"]) == ("falhou", TODOS)
    assert [r["pendencia"] for r in _linhas(tmp_path, ruim["lote_id"])] == [
        ERRO_INESPERADO
    ] * 3
    assert len(verificador.chamadas) == chamadas
    assert MARCADOR not in str(ruim) + lotes.text + caplog.text
    assert MARCADOR not in _textos_da_saida(tarefas, tmp_path / "saida")


def test_issue_302_os_tres_fora_do_ar_saem_como_na_memoria(tmp_path):
    duravel, memoria = tmp_path / "duravel", tmp_path / "memoria"
    duravel.mkdir()
    memoria.mkdir()
    tarefa = _rodar(duravel, _Sites(fora=True))
    with _app(memoria, _memoria(memoria, _Sites(fora=True))) as cliente:
        outra = _enviar(cliente, memoria)

    assert (tarefa["estado"], tarefa["erro"]) == ("concluida", None)
    assert "aviso" not in tarefa
    assert _linhas(duravel, tarefa["lote_id"]) == _linhas(memoria, outra["lote_id"])


@pytest.mark.parametrize(
    "falhas", [{URL_B: 99}, {URL_A: 99, URL_C: 99}, {URL_A: 99}, {}]
)
def test_issue_302_duravel_e_memoria_dao_as_mesmas_linhas(tmp_path, falhas):
    duravel, memoria = tmp_path / "duravel", tmp_path / "memoria"
    duravel.mkdir()
    memoria.mkdir()
    # Na memória não há nova tentativa: a mesma fábrica de sites falha na única leitura.
    tarefa = _rodar(duravel, _Sites(falhas))
    with _app(memoria, _memoria(memoria, _Sites(falhas))) as cliente:
        outra = _enviar(cliente, memoria)

    assert (tarefa["estado"], tarefa.get("aviso")) == (
        outra["estado"],
        outra.get("aviso"),
    )
    assert _linhas(duravel, tarefa["lote_id"]) == _linhas(memoria, outra["lote_id"])


def test_issue_302_consulta_de_um_site_em_erro_conclui_com_o_aviso(tmp_path):
    tarefas = montar(tmp_path, buscador=_Sites({URL_A: 99}))
    with _app(tmp_path, tarefas) as cliente:
        envio = cliente.post("/api/tarefas/consulta", json={"url": URL_A})
        tarefa = _esperar(cliente, envio.json()["id"])
        loja = cliente.get(f"/api/lojas/{tarefa['resultado_id']}")

    assert tarefa["estado"] == "concluida"
    assert tarefa["aviso"] == "1 de 1 site acessado falhou por erro inesperado."
    assert loja.status_code == 200


# ------------------------------------------------------------------ verificação
class _Verificador(VerificadorFalso):
    """Levanta nas primeiras `falhas` chamadas da linha 2."""

    def __init__(self, falhas):
        super().__init__()
        self.falhas, self.da_linha_2 = falhas, 0

    def __call__(self, entrada):
        if entrada["id"] == "2":
            self.da_linha_2 += 1
            if self.da_linha_2 <= self.falhas:
                raise TimeoutError(MARCADOR)
        return super().__call__(entrada)


@pytest.mark.parametrize(("falhas", "sem_verificacao"), [(99, True), (1, False)])
def test_issue_302_falha_na_verificacao_so_afeta_a_linha_dela(
    tmp_path, caplog, falhas, sem_verificacao
):
    verificador = _Verificador(falhas)
    tarefas = montar(tmp_path, buscador=_Sites(), verificar_fn=verificador)
    with (
        caplog.at_level(logging.INFO, logger=NOME_LOGGER),
        _app(tmp_path, tarefas) as cliente,
    ):
        tarefa = _enviar(cliente, tmp_path)

    linhas = _linhas(tmp_path, tarefa["lote_id"])
    assert (tarefa["estado"], tarefa["erro"]) == ("concluida", None)
    assert "aviso" not in tarefa
    assert ["liberacao" in x for x in linhas] == [True, not sem_verificacao, True]
    assert verificador.da_linha_2 == 2
    if sem_verificacao:
        assert linhas[1]["status_coleta"] == "ok"
        assert linhas[1]["evidencia"]["arquivo"]
        assert linhas[1]["motivo_sem_verificacao"] == (
            processamento.MOTIVO_FALHA_NA_VERIFICACAO
        )
        assert "erro_na_verificacao_da_linha" in caplog.messages
    assert MARCADOR not in str(tarefa) + caplog.text
    assert MARCADOR not in _textos_da_saida(tarefas, tmp_path / "saida")


# ------------------------------------------------------------------ queda e pausa
@pytest.mark.parametrize("quedas", ["depois_de_esgotar", "duas_vezes_no_site"])
def test_issue_302_retomada_nao_repete_o_site_esgotado_nem_duplica_a_linha(
    tmp_path, quedas
):
    relogio = Relogio()

    class Sites(_Sites):
        def buscar(self, url):
            caiu = url == URL_C and quedas == "depois_de_esgotar"
            caiu = caiu or (url == URL_B and quedas == "duas_vezes_no_site")
            if caiu:
                self.pedidas.append(url)
                raise Queda
            return super().buscar(url)

    primeiros = Sites({URL_B: 99})
    antes = montar(tmp_path, ligar(tmp_path, relogio), primeiros)
    tarefa = antes.processar_planilha(csv_de(tmp_path, URLS))
    alvo = URL_C if quedas == "depois_de_esgotar" else URL_B
    esperar(lambda: alvo in primeiros.pedidas)
    antes._exec.shutdown(wait=True)
    if quedas == "duas_vezes_no_site":
        relogio.avancar(120)
        segundos = Sites()
        meio = montar(tmp_path, ligar(tmp_path, relogio), segundos)
        meio.na_subida()
        esperar(lambda: URL_B in segundos.pedidas)
        meio._exec.shutdown(wait=True)

    relogio.avancar(120)
    depois_sites = _Sites()
    depois = montar(tmp_path, ligar(tmp_path, relogio), depois_sites)
    depois.na_subida()
    fim = esperar_estado(depois, tarefa["id"])

    assert (fim["estado_execucao"], fim["aviso"]) == ("concluida", UM)
    assert URL_B not in depois_sites.pedidas
    linhas = _linhas(tmp_path, fim["lote_id"])
    assert [_coleta(x)["id"] for x in linhas] == ["1", "2", "3"]
    assert _coleta(linhas[1])["pendencia"] == ERRO_INESPERADO


def test_issue_302_pausa_e_retomada_nao_repetem_o_site_esgotado(tmp_path):
    tarefas_de = {}

    class Sites(_Sites):
        def buscar(self, url):
            if url == URL_C and "id" in tarefas_de and not tarefas_de.get("pausou"):
                tarefas_de["pausou"] = True
                tarefas_de["tarefas"].pausar(tarefas_de["id"])
            return super().buscar(url)

    sites = Sites({URL_B: 99})
    tarefas = montar(tmp_path, buscador=sites)
    submeter = []
    tarefas._duravel._submeter = submeter.append
    tarefas_de.update(
        tarefas=tarefas, id=tarefas.processar_planilha(csv_de(tmp_path, URLS))["id"]
    )
    submeter.pop()()
    assert tarefas.obter(tarefas_de["id"])["estado_execucao"] == "pausada"
    tarefas.retomar(tarefas_de["id"])
    submeter.pop()()

    fim = tarefas.obter(tarefas_de["id"])
    assert (fim["estado_execucao"], fim["aviso"]) == ("concluida", UM)
    assert sites.pedidas.count(URL_B) == 2
    assert len(_linhas(tmp_path, fim["lote_id"])) == 3


# ------------------------------------------------------------------ o que ainda derruba
def _derrubou(tmp_path, tarefas) -> dict:
    tarefa = tarefas.processar_planilha(csv_de(tmp_path, URLS))
    fim = esperar_estado(tarefas, tarefa["id"])
    assert fim["estado_execucao"] == "falhou", fim
    assert tarefas.historico.listar()[0]["estado"] == "falhou"
    assert not [x for x in tarefas.historico.listar() if x["ativo"]]
    return fim


def test_issue_302_falha_no_preparo_derruba(tmp_path, monkeypatch):
    def preparar(*_):
        raise ValueError("configuração ilegível")

    monkeypatch.setattr(tarefas_duraveis, "preparar_processamento", preparar)
    fim = _derrubou(tmp_path, montar(tmp_path))

    assert fim["erro"] == "ValueError: configuração ilegível"


@pytest.mark.parametrize("onde", ["md_da_linha", "resultado_final"])
def test_issue_302_falha_de_gravacao_derruba(tmp_path, monkeypatch, onde):
    def gravar(*_):
        raise OSError("disco cheio")

    if onde == "md_da_linha":
        monkeypatch.setattr(pipeline, "gravar_json_resultado", gravar)
    else:
        monkeypatch.setattr(tarefas_duraveis, "_gravar", gravar)
    fim = _derrubou(tmp_path, montar(tmp_path, buscador=_Sites({URL_B: 99})))

    assert fim["erro"] == "OSError: disco cheio"


@pytest.mark.parametrize("acao", ["preparar", "coletar", "verificar"])
def test_issue_302_falha_ao_gravar_o_item_na_fila_derruba(tmp_path, monkeypatch, acao):
    real = Fila.concluir

    def concluir(fila, item, *, resultado):
        if item.acao == acao:
            raise ErroPersistencia("banco indisponível")
        return real(fila, item, resultado=resultado)

    monkeypatch.setattr(Fila, "concluir", concluir)
    fim = _derrubou(tmp_path, montar(tmp_path))

    assert fim["erro"] == "ErroPersistencia: banco indisponível"
    assert execucao_do_banco(tmp_path, fim["id"])["motivo"] == "limite_de_tentativas"


# ------------------------------------------------------------------ coleta que não começa
def _cliente(monkeypatch, erro):
    def criar(*_args, **_kwargs):
        raise erro

    monkeypatch.setattr(transporte, "cliente_publico", criar)


@pytest.mark.parametrize("modo", ["duravel", "memoria"])
def test_issue_302_cliente_que_nao_abre_mostra_frase_sem_nome_de_classe(
    tmp_path, monkeypatch, caplog, modo
):
    _cliente(monkeypatch, RuntimeError(MARCADOR))
    if modo == "duravel":
        tarefas = montar(tmp_path, buscador=conector.BuscadorSite)
    else:
        tarefas = _memoria(tmp_path, conector.BuscadorSite)

    with (
        caplog.at_level(logging.INFO, logger=NOME_LOGGER),
        _app(tmp_path, tarefas) as cliente,
    ):
        tarefa = _enviar(cliente, tmp_path)
        lotes = cliente.get("/api/lotes")

    assert (tarefa["estado"], tarefa["erro"]) == ("falhou", SEM_CLIENTE)
    assert "aviso" not in tarefa
    assert lotes.json()["lotes"][0]["erro"] == SEM_CLIENTE
    assert MARCADOR not in str(tarefa) + lotes.text + caplog.text


@pytest.mark.parametrize(
    "erro", [KeyboardInterrupt(), SystemExit(3), asyncio.CancelledError()]
)
def test_issue_302_interrupcao_na_abertura_do_cliente_se_propaga(
    monkeypatch, caplog, erro
):
    _cliente(monkeypatch, erro)

    registro = caplog.at_level(logging.INFO, logger=NOME_LOGGER)
    with registro, pytest.raises(type(erro)):
        conector.BuscadorSite().__enter__()

    assert "cliente_http_nao_abriu" not in caplog.messages


def test_issue_302_queda_na_abertura_do_cliente_e_retomada(tmp_path):
    relogio = Relogio()
    chegou = []

    def cai():
        chegou.append(True)
        raise Queda

    antes = montar(tmp_path, ligar(tmp_path, relogio), cai)
    tarefa = antes.processar_planilha(csv_de(tmp_path, URLS))
    esperar(lambda: chegou)
    antes._exec.shutdown(wait=True)

    relogio.avancar(120)
    depois = montar(tmp_path, ligar(tmp_path, relogio), _Sites())
    depois.na_subida()
    fim = esperar_estado(depois, tarefa["id"])

    assert (fim["estado_execucao"], fim["erro"]) == ("concluida", None)
    # A queda gastou uma tentativa da linha 1; a segunda deu certo.
    assert _coletas_do_banco(tmp_path, tarefa["id"])[URL_A] == ("concluido", 2)
