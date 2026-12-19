"""Coleta externa só conecta a endereço público (experiments/scrapers/transporte.py).

Sem rede: o DNS e o socket são falsos. O DNS devolve o que o teste manda e o "socket" só anota a
conexão que lhe pedem e serve uma resposta HTTP pronta. Assim os testes provam, para cada destino
recusado, que NENHUMA conexão chegou a ser aberta (a lista de conexões do socket falso fica vazia).
Nenhum teste aqui usa a rede, nem o loopback (pytest-socket bloqueia qualquer socket real).
"""

import ipaddress
import socket

import httpcore
import pytest
from scrapers.amostra import Candidato
from scrapers.cache import Cache
from scrapers.coleta import Coletor, Conector
from scrapers.limite import LimitadorPorDominio
from scrapers.sintetico import Pagina, ServidorSintetico, SiteSintetico
from scrapers.transporte import (
    BackendPublico,
    DestinoNaoPublico,
    TransportePublico,
    endereco_publico,
)

PUBLICO = "93.184.216.34"
RECUSADOS = [
    "127.0.0.1",
    "127.1.2.3",
    "10.0.0.1",
    "10.255.255.254",
    "172.16.0.1",
    "172.31.255.255",
    "192.168.1.1",
    "169.254.169.254",
    "0.0.0.0",  # noqa: S104 — endereço recusado, não é bind.
    "0.1.2.3",
    "100.64.0.1",
    "100.127.255.255",
    "192.0.0.1",
    "192.0.2.1",
    "198.18.0.1",
    "198.51.100.1",
    "203.0.113.1",
    "224.0.0.1",
    "239.255.255.250",
    "240.0.0.1",
    "255.255.255.255",
    "::",
    "::1",
    "::2",
    "fe80::1",
    "fc00::1",
    "fd12:3456::1",
    "fec0::1",
    "ff02::1",
    "::ffff:127.0.0.1",
    "::ffff:10.0.0.1",
    "::ffff:169.254.169.254",
    "::ffff:0.0.0.0",
    "::ffff:100.64.0.1",
    "::7f00:1",
    "2001:db8::1",
    "2001:0:4136:e378:8000:63bf:3fff:fdd2",
    "2002:7f00:1::1",
    "2002:0a00:1::1",
    "64:ff9b::7f00:1",
    "100::1",
]
ACEITOS = [
    PUBLICO,
    "8.8.8.8",
    "1.1.1.1",
    "172.32.0.1",
    "100.128.0.1",
    "2606:4700:4700::1111",
    "2a00:1450:4001::200e",
    "::ffff:8.8.8.8",
    "2002:0808:0808::1",
]


@pytest.mark.parametrize("texto", RECUSADOS)
def test_endereco_nao_publico_e_recusado(texto):
    assert not endereco_publico(ipaddress.ip_address(texto))


@pytest.mark.parametrize("texto", ACEITOS)
def test_endereco_publico_e_aceito(texto):
    assert endereco_publico(ipaddress.ip_address(texto))


# ------------------------------------------------------------------ DNS e socket falsos
class FluxoFalso(httpcore.NetworkStream):
    """Entende uma requisição HTTP/1.1 (linha e `Host`) e devolve a resposta combinada."""

    def __init__(self, rede, endereco):
        self.rede, self.endereco = rede, endereco
        self.pendente = b""
        self.escrito = b""

    def write(self, buffer, timeout=None):
        self.escrito += buffer
        linhas = self.escrito.decode("latin-1").split("\r\n")
        caminho = linhas[0].split(" ")[1]
        host = next(
            (
                x.split(":", 1)[1].strip()
                for x in linhas
                if x.lower().startswith("host:")
            ),
            "",
        )
        self.rede.pedidos.append((self.endereco, host, caminho))
        self.pendente = self.rede.resposta(host, caminho)

    def read(self, max_bytes, timeout=None):
        dados, self.pendente = self.pendente[:max_bytes], self.pendente[max_bytes:]
        return dados

    def close(self):
        pass

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        self.rede.sni.append(server_hostname)
        return self

    def get_extra_info(self, info):
        return None


class RedeFalsa(httpcore.NetworkBackend):
    """`conexoes`: (endereço, porta) de cada conexão aberta; `sni`: nomes do TLS."""

    def __init__(self, sites=None):
        self.sites = sites or {}
        self.conexoes, self.pedidos, self.sni = [], [], []

    def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):
        self.conexoes.append((host, port))
        return FluxoFalso(self, host)

    def resposta(self, host, caminho):
        status, corpo, extras = self.sites.get(host, {}).get(
            caminho, (404, "ausente", {})
        )
        cabecalhos = {
            "Content-Type": "text/html",
            "Content-Length": str(len(corpo.encode())),
            "Connection": "close",
            **extras,
        }
        linhas = [f"HTTP/1.1 {status} X"] + [f"{k}: {v}" for k, v in cabecalhos.items()]
        return ("\r\n".join(linhas) + "\r\n\r\n" + corpo).encode()


class DnsFalso:
    def __init__(self, tabela):
        self.tabela, self.chamadas = tabela, []

    def __call__(self, host, porta):
        self.chamadas.append((host, porta))
        if host not in self.tabela:
            raise socket.gaierror(socket.EAI_NONAME, "sem nome")
        return list(self.tabela[host])


def _coletor(tmp_path, dns, rede):
    return Coletor(
        Conector(None),
        Cache(tmp_path / "cache"),
        LimitadorPorDominio(dormir=lambda _: None),
        lambda corpo, tipo, url: {"nome": ["x"]},
        resolvedor=dns,
        rede=rede,
    )


def _coletar(tmp_path, tabela, sites, url, termos_url=None):
    dns, rede = DnsFalso(tabela), RedeFalsa(sites)
    with _coletor(tmp_path, dns, rede) as coletor:
        resultado = coletor.coletar(Candidato("outro", url, termos_url), None)
    return resultado, dns, rede


def _pagina(corpo="<html><body>olá</body></html>", status=200, **extras):
    return (status, corpo, extras)


# ------------------------------------------------------------------ nome resolvido para destino não público
@pytest.mark.parametrize(
    "respostas",
    [
        ["127.0.0.1"],
        ["10.1.2.3"],
        ["169.254.169.254"],
        ["::1"],
        ["::ffff:127.0.0.1"],
        ["0.0.0.0"],  # noqa: S104
        ["100.64.0.1"],
        ["fe80::1"],
        ["224.0.0.1"],
        ["2001:db8::1"],
        [
            PUBLICO,
            "10.0.0.5",
        ],  # vários endereços, um deles privado: o nome inteiro cai.
        ["10.0.0.5", PUBLICO],
        ["2606:4700:4700::1111", "::1"],
    ],
    ids=lambda r: ",".join(r),
)
def test_nome_que_resolve_para_destino_nao_publico_nao_abre_conexao(
    tmp_path, respostas
):
    resultado, dns, rede = _coletar(
        tmp_path,
        {"loja.example.com": respostas},
        {"loja.example.com": {"/": _pagina()}},
        "http://loja.example.com/",
    )
    assert (resultado.status, resultado.motivo) == (
        "nao_testavel",
        "destino_nao_publico",
    )
    assert rede.conexoes == []  # nenhuma conexão, para nenhum endereço.
    assert rede.pedidos == []
    assert resultado.requisicoes == 0
    assert dns.chamadas == [("loja.example.com", 80)]  # uma resolução e fim.


def test_nome_publico_conecta_ao_endereco_validado_e_mantem_host_e_sni(tmp_path):
    sites = {"loja.example.com": {"/": _pagina()}}
    resultado, dns, rede = _coletar(
        tmp_path, {"loja.example.com": [PUBLICO]}, sites, "https://loja.example.com/"
    )
    assert resultado.status == "coletado"
    # Cada conexão vai ao IP conferido, nunca ao nome (que seria resolvido de novo).
    assert rede.conexoes and {c for c in rede.conexoes} == {(PUBLICO, 443)}
    assert {h for _, h, _ in rede.pedidos} == {"loja.example.com"}  # Host original.
    assert set(rede.sni) == {"loja.example.com"}  # SNI e certificado do nome original.
    assert len(dns.chamadas) == len(rede.conexoes)  # uma resolução por conexão.


def test_robots_txt_recusado_nao_abre_conexao(tmp_path):
    # O `robots.txt` é a primeira requisição: nada é pedido ao destino não público.
    resultado, _, rede = _coletar(
        tmp_path, {"loja.example.com": ["10.0.0.9"]}, {}, "http://loja.example.com/"
    )
    assert resultado.motivo == "destino_nao_publico"
    assert resultado.detalhe == "robots_destino_nao_publico"
    assert rede.conexoes == []


def test_termos_em_nome_nao_publico_nao_abre_conexao_e_encerra_o_site(tmp_path):
    tabela = {"loja.example.com": [PUBLICO], "termos.loja.example.com": ["192.168.0.7"]}
    sites = {"loja.example.com": {"/": _pagina()}}
    resultado, _, rede = _coletar(
        tmp_path,
        tabela,
        sites,
        "http://loja.example.com/",
        "http://termos.loja.example.com/",
    )
    assert (resultado.status, resultado.motivo) == ("nao_testavel", "termos_bloqueados")
    assert resultado.termos == "bloqueados"
    assert "192.168.0.7" not in {e for e, _ in rede.conexoes}
    assert {e for e, _ in rede.conexoes} <= {PUBLICO}
    assert "/" not in {c for _, _, c in rede.pedidos}  # a página nem foi pedida.


# ------------------------------------------------------------------ depois de um redirecionamento
def test_redirecionamento_para_nome_nao_publico_nao_abre_conexao(tmp_path):
    tabela = {"loja.example.com": [PUBLICO], "www.loja.example.com": ["127.0.0.1"]}
    sites = {
        "loja.example.com": {
            "/": _pagina("", 302, Location="http://www.loja.example.com/interno")
        }
    }
    resultado, _, rede = _coletar(tmp_path, tabela, sites, "http://loja.example.com/")
    assert (resultado.status, resultado.motivo) == (
        "nao_testavel",
        "destino_nao_publico",
    )
    assert {e for e, _ in rede.conexoes} == {
        PUBLICO
    }  # só o nome original; 127.0.0.1 nunca.
    assert [c for _, h, c in rede.pedidos if h == "www.loja.example.com"] == []


def test_redirecionamento_do_robots_para_nome_nao_publico_nao_abre_conexao(tmp_path):
    tabela = {"loja.example.com": [PUBLICO], "www.loja.example.com": ["::1"]}
    sites = {
        "loja.example.com": {
            "/robots.txt": _pagina(
                "", 301, Location="http://www.loja.example.com/robots.txt"
            ),
            "/": _pagina(),
        }
    }
    resultado, _, rede = _coletar(tmp_path, tabela, sites, "http://loja.example.com/")
    assert (resultado.status, resultado.motivo) == (
        "nao_testavel",
        "destino_nao_publico",
    )
    assert resultado.detalhe == "robots_destino_nao_publico"
    assert {e for e, _ in rede.conexoes} == {PUBLICO}
    assert "/" not in {c for _, _, c in rede.pedidos}


def test_redirecionamento_dos_termos_para_nome_nao_publico_nao_abre_conexao(tmp_path):
    tabela = {"loja.example.com": [PUBLICO], "www.loja.example.com": ["10.9.9.9"]}
    sites = {
        "loja.example.com": {
            "/termos": _pagina("", 302, Location="http://www.loja.example.com/termos"),
            "/": _pagina(),
        }
    }
    resultado, _, rede = _coletar(
        tmp_path,
        tabela,
        sites,
        "http://loja.example.com/",
        "http://loja.example.com/termos",
    )
    assert (resultado.status, resultado.motivo) == ("nao_testavel", "termos_bloqueados")
    assert {e for e, _ in rede.conexoes} == {PUBLICO}
    assert "/" not in {c for _, _, c in rede.pedidos}


def test_redirecionamento_para_nome_publico_do_mesmo_dominio_segue(tmp_path):
    tabela = {"loja.example.com": [PUBLICO], "www.loja.example.com": ["8.8.8.8"]}
    sites = {
        "loja.example.com": {
            "/": _pagina("", 302, Location="http://www.loja.example.com/x")
        },
        "www.loja.example.com": {"/x": _pagina()},
    }
    resultado, _, rede = _coletar(tmp_path, tabela, sites, "http://loja.example.com/")
    assert resultado.status == "coletado"
    assert {e for e, _ in rede.conexoes} == {PUBLICO, "8.8.8.8"}


# ------------------------------------------------------------------ o backend, direto
class BaseQueAnota(httpcore.NetworkBackend):
    def __init__(self):
        self.conexoes = []

    def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):
        self.conexoes.append((host, port))
        return object()


def test_resolve_uma_vez_e_conecta_ao_endereco_ja_conferido():
    # DNS rebinding: a 2ª resposta do nome seria privada. A conexão usa a 1ª, sem perguntar de novo.
    respostas = iter([[PUBLICO], ["127.0.0.1"]])
    chamadas = []

    def dns(host, porta):
        chamadas.append(host)
        return next(respostas)

    base = BaseQueAnota()
    BackendPublico(dns, base).connect_tcp("loja.example.com", 443)
    assert base.conexoes == [(PUBLICO, 443)]
    assert chamadas == ["loja.example.com"]


@pytest.mark.parametrize(
    "literal", ["127.0.0.1", "10.0.0.1", "[::1]", "::ffff:10.0.0.1"]
)
def test_ip_literal_nao_publico_e_recusado_sem_consultar_o_dns(literal):
    base = BaseQueAnota()

    def dns(host, porta):
        raise AssertionError("não resolve literal")

    with pytest.raises(DestinoNaoPublico):
        BackendPublico(dns, base).connect_tcp(literal, 80)
    assert base.conexoes == []


def test_nome_que_nao_resolve_e_erro_de_rede_e_nao_recusa_de_destino(tmp_path):
    resultado, _, rede = _coletar(tmp_path, {}, {}, "http://sumiu.example.com/")
    assert (
        resultado.status == "nao_testavel"
    )  # robots inacessível = proibido (RFC 9309).
    assert resultado.motivo == "robots_proibe"
    assert resultado.detalhe == "robots_erro_de_rede_ConnectError"
    assert rede.conexoes == []


def test_modo_externo_sempre_usa_o_transporte_publico_e_o_loopback_nao(tmp_path):
    def novo(porta):
        return Coletor(
            Conector(porta),
            Cache(tmp_path / f"c{porta}"),
            LimitadorPorDominio(),
            lambda c, t, u: {},
        )

    with novo(None) as externo, novo(8080) as sintetico:
        assert isinstance(externo.cliente._transport, TransportePublico)
        assert not isinstance(sintetico.cliente._transport, TransportePublico)


def test_url_com_ip_literal_na_pagina_nao_vira_conexao(tmp_path):
    resultado, _, rede = _coletar(tmp_path, {}, {}, "http://10.0.0.1/")
    assert resultado.motivo == "destino_nao_publico"
    assert rede.conexoes == []


# ------------------------------------------------------------------ o fio de verdade, sem sair do loopback
class RedeParaOServidorLocal(httpcore.SyncBackend):
    """Socket de verdade, mas a conexão que o transporte pede ao IP público vai ao servidor local."""

    def __init__(self, porta):
        self.porta, self.pedidos = porta, []

    def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):
        self.pedidos.append((host, port))
        return super().connect_tcp("127.0.0.1", self.porta, timeout=timeout)


@pytest.mark.integracao
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_transporte_publico_fala_http_de_verdade_com_o_host_do_nome(tmp_path):
    site = SiteSintetico(
        "outro", "loja.example.com", {"/": Pagina(200, "<html><body>olá</body></html>")}
    )
    with ServidorSintetico([site]) as servidor:
        rede = RedeParaOServidorLocal(servidor.porta)
        dns = DnsFalso({"loja.example.com": [PUBLICO]})
        with _coletor(tmp_path, dns, rede) as coletor:
            resultado = coletor.coletar(Candidato("outro", site.url, None), None)
    assert resultado.status == "coletado"
    assert {h for h, _ in rede.pedidos} == {
        PUBLICO
    }  # o transporte pediu o IP, não o nome.
    assert {h for _, h, _ in servidor.requisicoes} == {"loja.example.com"}
