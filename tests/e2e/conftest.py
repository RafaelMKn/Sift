"""Fixtures isoladas do harness; cada jornada recebe um workspace novo."""

import os
import socket
import subprocess
import sys
from contextlib import contextmanager
from functools import partial
from http.client import HTTPConnection
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from urllib.parse import urlsplit

import pytest

PASTA = Path(__file__).resolve().parent
HOST = "127.0.0.1"


@pytest.fixture(scope="session")
def porta_sites():
    handler = partial(SimpleHTTPRequestHandler, directory=str(PASTA / "sites"))
    with ThreadingHTTPServer((HOST, 0), handler) as servidor:
        thread = Thread(target=servidor.serve_forever, name="e2e-sites")
        thread.start()
        try:
            yield servidor.server_port
        finally:
            servidor.shutdown()
            thread.join()


ESPERA_PADRAO_S = 180


def _espera_do_app():
    """Segundos até o servidor responder: SIFT_SMOKE_ESPERA_S, de 1 a 3600 (scripts/implantar.sh)."""
    valor = os.environ.get("SIFT_SMOKE_ESPERA_S", str(ESPERA_PADRAO_S))
    if not (valor.isascii() and valor.isdigit() and 1 <= int(valor) <= 3600):
        pytest.fail(
            "SIFT_SMOKE_ESPERA_S inválida (use um número inteiro de segundos, de 1 a 3600)."
        )
    return int(valor)


def _aguardar_app(processo, workspace):
    limite = monotonic() + _espera_do_app()
    while processo.poll() is None and monotonic() < limite:
        try:
            porta = int((workspace / "porta-app").read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            sleep(0.05)
            continue
        conexao = HTTPConnection(HOST, porta, timeout=0.5)
        try:
            conexao.request("GET", "/api/status")
            if conexao.getresponse().status == 200:
                return f"http://{HOST}:{porta}"
        except OSError:
            pass  # socket reservado, mas uvicorn ainda não está escutando
        finally:
            conexao.close()
        sleep(0.05)
    pytest.fail(
        "FastAPI de teste não ficou pronto:\n"
        + (workspace / "uvicorn.log").read_text(encoding="utf-8")
    )


@contextmanager
def _app(tmp_path, porta_sites, *opcoes):
    # Não herda credenciais, configuração da aplicação ou proxies do desenvolvedor.
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
    env["PYTHONUNBUFFERED"] = "1"
    with (
        (tmp_path / "uvicorn.log").open("wb") as log,
        subprocess.Popen(  # noqa: S603 — Python, entrypoint versionado, diretório e porta do harness.
            [
                sys.executable,
                str(PASTA / "servidor_app.py"),
                str(tmp_path),
                str(porta_sites),
                *opcoes,
            ],
            cwd=tmp_path,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
        ) as processo,
    ):
        try:
            yield _aguardar_app(processo, tmp_path)
        finally:
            if processo.poll() is None:
                processo.terminate()
                try:
                    processo.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    processo.kill()
                    processo.wait()


@pytest.fixture
def navegador(app_url, porta_sites):
    # O CI padrão coleta estes testes sem instalar o extra e2e.
    from playwright.sync_api import sync_playwright

    # Reserva uma porta sem listener: o proxy não tem como encaminhar tráfego.
    with socket.socket() as bloqueio, sync_playwright() as playwright:
        bloqueio.bind((HOST, 0))
        porta = bloqueio.getsockname()[1]
        browser = playwright.chromium.launch(
            proxy={
                "server": f"http://{HOST}:{porta}",
                "bypass": f"<-loopback>,{urlsplit(app_url).netloc},{HOST}:{porta_sites}",
            },
            args=[
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                "--disable-quic",
                "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            ],
        )
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture
def pagina(navegador, app_url, porta_sites):
    sites = f"http://{HOST}:{porta_sites}"
    permitidas = {app_url, sites}
    contexto = navegador.new_context(service_workers="block", accept_downloads=True)
    contexto.set_default_timeout(5000)
    contexto.set_default_navigation_timeout(8000)

    def filtrar(rota):
        url = urlsplit(rota.request.url)
        if f"{url.scheme}://{url.netloc}" in permitidas:
            rota.continue_()
        else:
            rota.abort("blockedbyclient")

    try:
        contexto.route("**/*", filtrar)
        contexto.route_web_socket("**/*", lambda rota: rota.close())
        yield contexto.new_page()
    finally:
        contexto.close()


@pytest.fixture
def app_url(request, tmp_path, porta_sites):
    """A aplicação da jornada. Com `indirect`, o parâmetro são opções do servidor_app.py."""
    with _app(tmp_path, porta_sites, *getattr(request, "param", ())) as url:
        yield url
