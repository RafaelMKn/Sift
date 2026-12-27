"""A leitura de sites no app instalado (#447): desligada por padrão e protegida quando ligada.

Só dados sintéticos. O site é um servidor local; a ligação troca apenas o socket (`rede`) e o
DNS (`resolvedor_dns`), e qualquer conexão fora do endereço local reprova o teste.
"""

import socket
import threading
import time
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import httpcore
import pytest
import uvicorn
from duravel_sintetico import Relogio
from fastapi.testclient import TestClient
from prospeccao_sintetica import identidade, publicar_catalogo
from test_investigacao_servico import (
    LIM,
    A,
    P,
    dados_do_candidato,
    gravar_prospeccao,
    novo_servico,
    site,
)
from test_investigacao_web import pedido
from test_investigacao_web import selecionar as selecionar_pela_api

from raio_x import cli
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.erros import ErroSift
from raio_x.execucao.investigacao import (
    ServicoInvestigacao,
    TransporteDeTeste,
    TransporteReal,
)

pytestmark = [pytest.mark.integracao, pytest.mark.enable_socket]

PUBLICO, INTERNO = "93.184.216.34", "10.0.0.7"
TEXTO_DA_PAGINA = "Atendimento sintético"
LOCAIS = {"127.0.0.1", "::1", "localhost"}
WS = cli.WORKSPACE_BETA


def selecionar(arm):
    """Como em `test_investigacao_servico`, no Workspace que a `cli` serve."""
    candidatos = [(f"osm:node:{n}", dados_do_candidato(n)) for n in (1, 2, 3)]
    candidatos[0][1]["candidato"].update(dominio=A)
    gravar_prospeccao(arm, WS, candidatos=candidatos)
    selecao = novo_servico(arm, None, WS).selecionar(
        P, modo="automatica", identidades=None
    )
    return [run for _, run in selecao.execucoes]


@pytest.fixture(autouse=True)
def sem_conexao_externa(monkeypatch):
    """Falha o teste se um socket tentar sair do endereço local ou resolver nome externo."""
    externas: list[object] = []
    conectar, resolver = socket.socket.connect, socket.getaddrinfo

    def conectar_local(self, destino):
        if self.family != socket.AF_UNIX and destino[0] not in LOCAIS:
            externas.append(destino)
            raise OSError("conexão externa em teste")
        return conectar(self, destino)

    def resolver_local(host, *args, **kwargs):
        if host not in LOCAIS:
            externas.append(host)
            raise OSError("DNS externo em teste")
        return resolver(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", conectar_local)
    monkeypatch.setattr(socket, "getaddrinfo", resolver_local)
    yield externas
    assert externas == []


class Site:
    """Servidor HTTP local. `rotas[(host, caminho)]` devolve `(status, cabeçalhos, corpo)`."""

    def __init__(self):
        self.rotas = {}
        self.pedidos: list[tuple[str, str]] = []
        site_ = self

        class Tratador(BaseHTTPRequestHandler):
            def do_GET(self):
                host = self.headers["Host"].split(":")[0]
                site_.pedidos.append((host, self.path))
                status, cabecalhos, corpo = site_.responder(host, self.path)
                self.send_response(status)
                for nome, valor in cabecalhos.items():
                    self.send_header(nome, valor)
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)

            def log_message(self, *args):
                pass

        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), Tratador)
        self.porta = self.servidor.server_address[1]

    def responder(self, host, caminho):
        if (host, caminho) in self.rotas:
            return self.rotas[host, caminho]
        if caminho == "/robots.txt":
            return 404, {}, b""
        html = f"<html><body>{TEXTO_DA_PAGINA}</body></html>".encode()
        return 200, {"Content-Type": "text/html; charset=utf-8"}, html


@pytest.fixture
def site_local():
    local = Site()
    fio = threading.Thread(target=local.servidor.serve_forever, daemon=True)
    fio.start()
    yield local
    local.servidor.shutdown()
    local.servidor.server_close()


class _SemTLS(httpcore.NetworkStream):
    """O servidor local fala HTTP puro: o TLS do nome público não acontece no teste."""

    def __init__(self, base):
        self._base = base

    def read(self, max_bytes, timeout=None):
        return self._base.read(max_bytes, timeout)

    def write(self, buffer, timeout=None):
        self._base.write(buffer, timeout)

    def close(self):
        self._base.close()

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        return self

    def get_extra_info(self, info):
        return self._base.get_extra_info(info)


class RedeLocal(httpcore.NetworkBackend):
    def __init__(self, porta):
        self.porta = porta
        self.destinos: list[str] = []

    def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):
        self.destinos.append(host)
        base = httpcore.SyncBackend().connect_tcp("127.0.0.1", self.porta, timeout)
        return _SemTLS(base)


def dns(mapa=None):
    enderecos = mapa or {}

    def resolver(host, _porta=443):
        return [enderecos.get(host, PUBLICO)]

    return resolver


def real(site_local, mapa=None):
    rede = RedeLocal(site_local.porta)
    return TransporteReal(rede=rede, resolvedor_dns=dns(mapa)), rede


def fila(saida, *, sites=(A,), orcamento=LIM):
    """Uma investigação confirmada na fila por site, na saída que o servidor usa."""
    cli.ligar_execucao_web(saida)
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        runs = selecionar(arm)
        ServicoInvestigacao(arm, WS).iniciar(
            P,
            orcamento=orcamento,
            sites=[site(n, d) for n, d in enumerate(sites, 1)],
        )
    return runs


def contar(saida, sql):
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        return arm.tx.execute(sql).fetchone()[0]


def ler_pela_cli(saida, transporte):
    """A leitura pela ligação de `cli`, no fio do teste."""
    with cli.ligar_investigacao(saida, transporte=transporte).abrir() as porta:
        while (run := porta.proxima()) is not None:
            porta.executar(run)


def aguardar_fim(saida, run, prazo=30, *, com_analise=False):
    """A análise é criada depois da conclusão: quem vai lê-la espera por ela também."""
    fim = time.monotonic() + prazo
    with cli.ligar_investigacao(saida).abrir() as porta:
        while True:
            lida = porta.ler(run)
            if lida.estado == "concluida" and (lida.analise or not com_analise):
                return lida
            assert time.monotonic() < fim, (lida.estado, lida.analise)
            time.sleep(0.05)


def argumentos(saida, **extra):
    return SimpleNamespace(saida=saida, host="127.0.0.1", catalogo=None, **extra)


def app_da_cli(saida, **extra):
    return cli._app_da_web(argumentos(saida, **extra), cli.ligar_execucao_web(saida))


def trocar_rede(monkeypatch, site_local, mapa=None):
    """O transporte que a `cli` cria, só com o socket e o DNS trocados."""
    rede = RedeLocal(site_local.porta)
    monkeypatch.setattr(
        TransporteReal.__init__,
        "__kwdefaults__",
        {"rede": rede, "resolvedor_dns": dns(mapa)},
    )
    return rede


# ------------------------------------------------------------------- ligar e desligar
def test_sem_a_opcao_nada_e_lido(tmp_path, monkeypatch, site_local):
    monkeypatch.delenv("SIFT_LER_SITES", raising=False)
    rede = trocar_rede(monkeypatch, site_local)
    run, *_ = fila(tmp_path)
    with TestClient(app_da_cli(tmp_path)) as c:
        assert c.get(f"/api/prospeccoes/{P}/investigacao").json()["leitura_ativa"] is (
            False
        )
        assert "sift-investigacoes" not in {t.name for t in threading.enumerate()}
    assert rede.destinos == [] and site_local.pedidos == []
    assert contar(tmp_path, "SELECT COUNT(*) FROM snapshot") == 0
    with cli.ligar_investigacao(tmp_path).abrir() as porta:
        assert porta.ler(run).estado == "na_fila"


@pytest.mark.parametrize(
    ("opcao", "variavel"), [(True, None), (False, "1"), (True, "1")]
)
def test_com_a_opcao_a_fila_e_lida(tmp_path, monkeypatch, site_local, opcao, variavel):
    monkeypatch.delenv("SIFT_LER_SITES", raising=False)
    if variavel:
        monkeypatch.setenv("SIFT_LER_SITES", variavel)
    rede = trocar_rede(monkeypatch, site_local)
    run, *_ = fila(tmp_path)
    with TestClient(app_da_cli(tmp_path, ler_sites=opcao)) as c:
        rota = f"/api/prospeccoes/{P}/investigacao"
        assert c.get(rota).json()["leitura_ativa"] is True
        lida = aguardar_fim(tmp_path, run, com_analise=True)
    assert (A, "/robots.txt") in site_local.pedidos and (A, "/") in site_local.pedidos
    assert set(rede.destinos) == {PUBLICO}
    assert contar(tmp_path, "SELECT COUNT(*) FROM snapshot") >= 1
    assert lida.analise is not None, "a análise começa depois da leitura"


@pytest.mark.parametrize("valor", ["0", "true", "sim", "", " 1"])
def test_outro_valor_da_variavel_recusa_a_subida(tmp_path, monkeypatch, capsys, valor):
    monkeypatch.setenv("SIFT_LER_SITES", valor)
    with pytest.raises(ErroSift):
        cli._ler_sites(argumentos(tmp_path, ler_sites=True))
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: pytest.fail("subiu"))
    assert cli.main(["web", "--saida", str(tmp_path)]) == 1
    erro = capsys.readouterr().err
    assert "Servidor recusado" in erro and "SIFT_LER_SITES aceita só o valor 1" in erro


@pytest.mark.parametrize("tipo", ["de_outro_tipo", "subclasse"])
def test_transporte_de_outro_tipo_e_recusado(tmp_path, arm, tipo):
    class Outro(TransporteReal):
        pass

    transporte = Outro() if tipo == "subclasse" else object()
    with pytest.raises(ValueError, match="não permitido"):
        cli.ligar_investigacao(tmp_path, transporte=transporte)
    with pytest.raises(ValueError, match="transporte protegido"):
        ServicoInvestigacao(arm, WS, transporte=transporte)


@pytest.mark.parametrize(
    "transporte", [TransporteReal(), TransporteDeTeste(lambda r: None)]
)
def test_os_dois_tipos_permitidos_sao_aceitos(tmp_path, transporte):
    assert cli.ligar_investigacao(tmp_path, transporte=transporte).ativa


def test_a_subida_informa_so_a_contagem_da_fila(
    tmp_path, monkeypatch, capsys, site_local
):
    monkeypatch.delenv("SIFT_LER_SITES", raising=False)
    trocar_rede(monkeypatch, site_local)
    fila(tmp_path, sites=(A, "example.org"))
    capsys.readouterr()
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: None)
    assert cli.main(["web", "--saida", str(tmp_path), "--ler-sites"]) == 0
    saida = capsys.readouterr()
    assert "Investigações confirmadas na fila que serão lidas: 2." in saida.out
    for valor in (A, "example.org", "osm:node", "p-1"):
        assert valor not in saida.out + saida.err
    assert cli.main(["web", "--saida", str(tmp_path)]) == 0
    assert "Leitura de sites" not in capsys.readouterr().out


def test_fila_sem_site_ou_sem_confirmacao_nao_entra_na_contagem(tmp_path):
    fila(tmp_path, sites=())
    with cli.ligar_investigacao(tmp_path).abrir() as porta:
        assert porta.a_ler() == 0


def test_falha_na_retencao_nao_sobe_nem_le(tmp_path, monkeypatch, capsys, site_local):
    trocar_rede(monkeypatch, site_local)
    fila(tmp_path)

    def falhar(*_args, **_kwargs):
        raise ErroSift("retenção sintética")

    monkeypatch.setattr(cli, "_reter_paginas", falhar)
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: pytest.fail("subiu"))
    assert cli.main(["web", "--saida", str(tmp_path), "--ler-sites"]) == 1
    assert "Servidor recusado" in capsys.readouterr().err
    assert site_local.pedidos == []


# --------------------------------------------------------- as proteções no transporte real
def test_endereco_interno_nao_e_conectado(tmp_path, site_local):
    fila(tmp_path)
    transporte, rede = real(site_local, {A: INTERNO})
    ler_pela_cli(tmp_path, transporte)
    assert rede.destinos == [] and site_local.pedidos == []
    assert contar(tmp_path, "SELECT COUNT(*) FROM snapshot") == 0


def test_redirecionamento_para_endereco_interno_nao_e_seguido(tmp_path, site_local):
    fila(tmp_path)
    alvo = "interno." + A
    site_local.rotas[A, "/"] = 302, {"Location": f"https://{alvo}/"}, b""
    transporte, rede = real(site_local, {alvo: INTERNO})
    ler_pela_cli(tmp_path, transporte)
    assert INTERNO not in rede.destinos and (A, "/") in site_local.pedidos
    assert [p for p in site_local.pedidos if p[0] == alvo] == []
    assert contar(tmp_path, "SELECT COUNT(*) FROM snapshot") == 0


def test_robots_que_proibe_impede_a_pagina(tmp_path, site_local):
    fila(tmp_path)
    site_local.rotas[A, "/robots.txt"] = 200, {}, b"User-agent: *\nDisallow: /\n"
    transporte, _ = real(site_local)
    ler_pela_cli(tmp_path, transporte)
    assert site_local.pedidos == [(A, "/robots.txt")]
    assert contar(tmp_path, "SELECT COUNT(*) FROM snapshot") == 0


@pytest.mark.parametrize("status", [403, 429])
def test_bloqueio_encerra_o_dominio(tmp_path, site_local, status):
    run, *_ = fila(tmp_path)
    site_local.rotas[A, "/"] = status, {}, b""
    transporte, _ = real(site_local)
    ler_pela_cli(tmp_path, transporte)
    assert site_local.pedidos == [(A, "/robots.txt"), (A, "/")]
    assert contar(tmp_path, "SELECT COUNT(*) FROM snapshot") == 0
    with cli.ligar_investigacao(tmp_path).abrir() as porta:
        assert porta.ler(run).estado == "concluida"


def test_estado_por_dominio_vence_em_um_dia(monkeypatch):
    transporte = TransporteReal()
    estado = transporte._estado
    with transporte.abrir(None, _limites()):
        assert transporte._estado is estado
    agora = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: agora + 24 * 60 * 60)
    with transporte.abrir(None, _limites()):
        assert transporte._estado is not estado


def _limites():
    from raio_x.site.transporte import Limites

    return Limites()


# ------------------------------------------------------- pausar, cancelar e reiniciar
def test_pausar_e_cancelar_com_a_leitura_ligada(tmp_path, site_local):
    primeira, segunda, _ = fila(tmp_path, sites=(A, "example.org"))
    transporte, rede = real(site_local)
    with cli.ligar_investigacao(tmp_path, transporte=transporte).abrir() as porta:
        porta.pausar(primeira)
        porta.cancelar(segunda)
        while (run := porta.proxima()) is not None:
            porta.executar(run)
        assert rede.destinos == [] and porta.ler(primeira).orcamento.acoes.gasto == 0
        porta.retomar(primeira)
        while (run := porta.proxima()) is not None:
            porta.executar(run)
        assert porta.ler(primeira).estado == "concluida"
        assert porta.ler(segunda).estado == "cancelada"
        assert porta.ler(primeira).orcamento.acoes.gasto == 1
    assert {host for host, _ in site_local.pedidos} == {A}


def test_queda_no_meio_da_leitura_nao_perde_nem_repete_gasto(tmp_path, site_local):
    class Queda(BaseException):
        pass

    run, *_ = fila(tmp_path)
    transporte, rede = real(site_local)
    agora = Relogio(passo=timedelta())
    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path)) as arm:
        antes = ServicoInvestigacao(arm, WS, transporte=transporte, agora=agora)
        guardar = antes.arm.observacoes.gravar_snapshot

        def cair(*args, **kwargs):
            guardar(*args, **kwargs)
            raise Queda

        antes.arm.observacoes.gravar_snapshot = cair
        with pytest.raises(Queda):
            antes.executar(run)
        antes.arm.observacoes.gravar_snapshot = guardar
        gravadas = arm.tx.execute("SELECT COUNT(*) FROM snapshot").fetchone()[0]
        # "Reinício": outro serviço e outro transporte sobre o mesmo banco.
        novo, _ = real(site_local)
        depois = ServicoInvestigacao(arm, WS, transporte=novo, agora=agora)
        agora.avancar(seconds=421)
        assert depois.proxima() == run
        depois.executar(run)
        lida = depois.ler(run)
        assert lida.estado == "concluida"
        assert lida.orcamento.acoes.gasto == 1
        assert lida.orcamento.acoes.reservado == 0
        total = arm.tx.execute("SELECT COUNT(*) FROM snapshot").fetchone()[0]
        assert total >= max(gravadas, 1)


# ----------------------------------------------------------------------- saída e logs
def test_saida_e_logs_sem_dominio_url_cnpj_ou_nome(
    tmp_path, monkeypatch, capfd, caplog, site_local
):
    from raio_x.observabilidade import configurar_logging

    configurar_logging(nivel="DEBUG")
    monkeypatch.delenv("SIFT_LER_SITES", raising=False)
    trocar_rede(monkeypatch, site_local)
    raiz = tmp_path / "catalogo"
    publicar_catalogo(raiz)
    args = argumentos(tmp_path, ler_sites=True)
    args.catalogo = raiz
    app = cli._app_da_web(args, cli.ligar_execucao_web(tmp_path))
    with TestClient(app) as c:
        base, ids = selecionar_pela_api(c)
        sugestao = c.get(base + "/investigacao").json()["sugestao"]
        capfd.readouterr()
        caplog.clear()
        corpo = pedido(sugestao, (identidade(3), A), (identidade(4), "example.org"))
        assert c.post(base + "/investigacao", json=corpo).status_code == 201
        for run in ids.values():
            aguardar_fim(tmp_path, run)
    saida = capfd.readouterr()
    nossos = [r for r in caplog.records if r.name.startswith("sift")]
    texto = saida.out + saida.err + " ".join(str(vars(r)) for r in nossos)
    assert site_local.pedidos
    for valor in (A, "example.org", "https://", TEXTO_DA_PAGINA, identidade(3)):
        assert valor not in texto
