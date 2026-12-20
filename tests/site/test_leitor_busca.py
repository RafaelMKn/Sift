"""Composição da busca com o conector real e respostas HTTP sintéticas (#240)."""

import logging
import sqlite3
from dataclasses import asdict, replace
from unittest.mock import Mock, call

import httpx
import pytest
from site_conector import CNPJ, CNPJ_OUTRO, ambiente, dns_publico, formatado, html
from transporte_falso import HTML, FluxoQuebrado, pagina, redirect

from raio_x import arquivos, exportar
from raio_x.db.sqlite_execucao import ExecucaoSqlite
from raio_x.db.sqlite_grafo import GrafoSqlite
from raio_x.guardrails_url import avaliar_url
from raio_x.pistas import DIREITOS_PADRAO, Clue, Direitos, Node, Roteador
from raio_x.site.busca_transitoria import Confirmacao, Desconhecido, buscar_dominio
from raio_x.site.conector import LeituraDoSite, abrir_transporte, ler_site
from raio_x.site.leitor_busca import leitor_busca
from raio_x.site.manifesto import FONTE_SITES

DOMINIO = "example.com"
RAIZ = "https://example.com/"
ROBOTS = RAIZ + "robots.txt"
OUTRA = "https://example.org/"
MARCA = "pista-exclusiva-240"
PISTA = f"https://www.example.com/{MARCA}?termo={MARCA}"
DIREITOS = {
    **DIREITOS_PADRAO,
    "Busca web": Direitos("permitido", executar=True, repassar=True),
}
TEXTO = f"<p>CNPJ {formatado(CNPJ)}</p>"
CORPO = html(TEXTO)
CONFIRMADO = Confirmacao(DOMINIO, RAIZ, FONTE_SITES)
INDISPONIVEL = Desconhecido("site_indisponivel")


class Cenario:
    def __init__(self, rotas, pistas=(PISTA,)):
        self.amb = ambiente(rotas)
        self.servidor = self.amb.servidor
        self.dns = Mock(side_effect=dns_publico)
        self.consultar = Mock(return_value=pistas)
        self.ler = Mock()
        self.leituras = []

    def executar(self, direitos=DIREITOS):
        with (
            self.servidor.cliente() as cliente,
            abrir_transporte(
                cliente=cliente,
                relogio=self.amb.relogio.agora,
                dormir=self.amb.relogio.dormir,
                resolvedor_dns=self.dns,
            ) as transporte,
        ):

            def ler(url):
                leitura = ler_site(transporte, url)
                self.leituras.append(leitura)
                return leitura

            self.ler.side_effect = ler
            return buscar_dominio(
                Clue(Node("cnpj", CNPJ), "completo"),
                consultar=self.consultar,
                ler_site=leitor_busca(self.ler),
                resolvedor=self.dns,
                guardrail_url=avaliar_url,
                direitos=direitos,
            )


def test_direitos_antes_de_consulta_dns_e_leitura():
    caso = Cenario({})
    assert caso.executar(DIREITOS_PADRAO) == Desconhecido("destino_sem_direito")
    caso.consultar.assert_not_called()
    negado = replace(DIREITOS[FONTE_SITES], executar=False)
    assert caso.executar({**DIREITOS, FONTE_SITES: negado}) == Desconhecido(
        "destino_sem_direito"
    )
    caso.consultar.assert_called_once_with(CNPJ)
    caso.ler.assert_not_called()
    caso.dns.assert_not_called()
    assert caso.servidor.urls() == []


def test_raiz_unica_robots_e_origem_final():
    final = RAIZ + "inicio"
    caso = Cenario({RAIZ: redirect(final), final: pagina(CORPO)}, (PISTA, RAIZ, PISTA))
    assert caso.executar() == Confirmacao(DOMINIO, final, FONTE_SITES)
    caso.consultar.assert_called_once_with(CNPJ)
    caso.ler.assert_called_once_with(RAIZ)
    assert caso.servidor.urls() == [ROBOTS, RAIZ, final]
    assert caso.dns.called
    assert {c.args[0] for c in caso.dns.call_args_list} == {"www.example.com", DOMINIO}
    (campo,) = caso.leituras[0].inicial.dados.cnpjs
    assert (campo.valor, campo.origem.url) == (CNPJ, final)


def test_robots_nega_antes_da_inicial():
    caso = Cenario({ROBOTS: httpx.Response(200, text="User-agent: *\nDisallow: /\n")})
    assert caso.executar() == INDISPONIVEL
    assert caso.servidor.urls() == [ROBOTS]
    assert caso.leituras[0].inicial.pagina.motivo.value == "robots_proibe"


@pytest.mark.parametrize(
    ("status", "esperado"), [(200, CONFIRMADO), (206, INDISPONIVEL)]
)
def test_mesmo_html_inteiro_e_parcial(status, esperado):
    caso = Cenario({RAIZ: httpx.Response(status, headers=HTML, content=CORPO)})
    assert caso.executar() == esperado
    inicial = caso.leituras[0].inicial
    assert inicial.pagina.status == status and inicial.pagina.corpo == CORPO
    assert inicial.dados.identidade_completa is True
    assert [c.valor for c in inicial.dados.cnpjs] == [CNPJ]
    assert caso.servidor.urls() == [ROBOTS, RAIZ]


@pytest.mark.parametrize(
    "resposta",
    [
        pagina(b""),
        httpx.Response(403, headers=HTML, content=CORPO),
        httpx.Response(500, headers=HTML, content=CORPO),
        httpx.Response(200, headers={"content-type": "text/plain"}, content=CORPO),
        pagina(html(TEXTO + "<script>montar()</script>")),
        pagina(html(TEXTO + '<script type="application/ld+json">{</script>')),
        redirect(OUTRA),
        httpx.Response(
            200, headers=HTML, stream=FluxoQuebrado([CORPO], httpx.ReadError(MARCA))
        ),
    ],
    ids=[
        "vazia",
        "bloqueio",
        "erro",
        "midia",
        "renderizar",
        "incompleta",
        "alheia",
        "interrompida",
    ],
)
def test_recusa_sem_repetir(resposta):
    caso = Cenario({RAIZ: resposta})
    assert caso.executar() == INDISPONIVEL
    caso.ler.assert_called_once_with(RAIZ)
    assert caso.servidor.urls() == [ROBOTS, RAIZ]


@pytest.mark.parametrize("dominio", ["", PISTA, "www.example.com", "example.com/rota"])
def test_entrada_fora_do_contrato(dominio):
    ler = Mock()
    assert leitor_busca(ler)(dominio) is None
    ler.assert_not_called()


def test_leitura_vazia_erro_e_origem_incoerente():
    caso = Cenario({RAIZ: pagina(CORPO), OUTRA: pagina(CORPO)}, (PISTA, OUTRA))
    assert caso.executar() == Desconhecido("mais_de_um_dominio_com_o_cnpj")
    primeira, outra = caso.leituras
    inicial = primeira.inicial
    for item in (
        replace(inicial, erro="html_ilegivel"),
        replace(inicial, lida=None),
        replace(inicial, pagina=replace(inicial.pagina, tipo_conteudo="text/plain")),
        replace(inicial, dados=replace(inicial.dados, identidade_completa=1)),
        replace(inicial, pagina=replace(inicial.pagina, bytes_lidos=len(CORPO) + 1)),
        replace(inicial, lida=outra.inicial.lida),
        replace(inicial, dados=outra.inicial.dados),
        replace(inicial, dados=replace(inicial.dados, cnpjs=outra.inicial.dados.cnpjs)),
    ):
        for paginas in [(item,), (inicial, item)]:
            assert leitor_busca(lambda _, p=paginas: LeituraDoSite(p))(DOMINIO) is None
    ler = Mock(side_effect=[LeituraDoSite(()), outra, primeira])
    leitor = leitor_busca(ler)
    assert leitor(DOMINIO) is None
    assert leitor(DOMINIO) is None
    assert leitor(DOMINIO) is inicial.dados
    assert ler.call_args_list == [call(RAIZ)] * 3


MENU = '<a href="/sobre">Sobre</a><a href="/contato">Contato</a>'


def test_cnpj_so_na_prioritaria_nao_muda_a_origem():
    caso = Cenario(
        {
            RAIZ: pagina(html(MENU)),
            RAIZ + "sobre": pagina(CORPO),
            RAIZ + "contato": pagina(CORPO),
        }
    )
    assert caso.executar() == Desconhecido("sem_evidencia")
    (leitura,) = caso.leituras
    assert leitura.paginas[1].dados.cnpjs[0].origem.url == RAIZ + "sobre"
    assert not leitura.inicial.dados.cnpjs
    assert leitor_busca(lambda _: leitura)(DOMINIO) is leitura.inicial.dados


def taxid(cnpj):
    return (
        '<script type="application/ld+json">{"@type":"Organization","taxID":"'
        + cnpj
        + '"}</script>'
    )


@pytest.mark.parametrize("inverter", [False, True])
@pytest.mark.parametrize(
    ("status", "conteudo", "esperado"),
    [
        (200, taxid(CNPJ), CONFIRMADO),
        (200, f"CNPJ {CNPJ_OUTRO}", INDISPONIVEL),
        (200, taxid(CNPJ_OUTRO), INDISPONIVEL),
        (200, taxid("incompleto"), INDISPONIVEL),
        (206, TEXTO, INDISPONIVEL),
        (500, TEXTO, INDISPONIVEL),
    ],
)
def test_prioritarias_nas_duas_ordens(status, conteudo, esperado, inverter):
    a, b = RAIZ + "sobre", RAIZ + "contato"
    variavel = httpx.Response(status, headers=HTML, content=html(conteudo))
    rotas = {a: pagina(CORPO), b: variavel}
    if inverter:
        rotas[a], rotas[b] = rotas[b], rotas[a]
    caso = Cenario({RAIZ: pagina(html(TEXTO + MENU)), **rotas})
    assert caso.executar() == esperado
    assert caso.servidor.urls() == [ROBOTS, RAIZ, a, b]
    (leitura,) = caso.leituras
    dados = leitor_busca(lambda _: leitura)(DOMINIO)
    assert dados is (leitura.inicial.dados if esperado == CONFIRMADO else None)


@pytest.mark.parametrize("inverter", [False, True])
def test_dois_candidatos_sem_confirmacao_parcial(inverter):
    pistas = (OUTRA, PISTA) if inverter else (PISTA, OUTRA)
    caso = Cenario(
        {RAIZ: pagina(CORPO), OUTRA: httpx.Response(206, headers=HTML, content=CORPO)},
        pistas,
    )
    assert caso.executar() == INDISPONIVEL
    esperadas = [OUTRA] if inverter else [RAIZ, OUTRA]
    assert caso.ler.call_args_list == [call(url) for url in esperadas]
    assert caso.servidor.urls() == [
        u for base in esperadas for u in (base + "robots.txt", base)
    ]


@pytest.mark.parametrize(("total", "esperado"), [(20, CONFIRMADO), (21, INDISPONIVEL)])
def test_limite_de_blocos_de_identidade(total, esperado):
    caso = Cenario({RAIZ: pagina(html(TEXTO + taxid(CNPJ) * total))})
    assert caso.executar() == esperado
    assert caso.leituras[0].inicial.dados.identidade_completa is (total == 20)


@pytest.mark.parametrize("falha", ["nenhuma", "busca", "leitura", "parcial"])
def test_sem_repasse_nem_escrita(falha, monkeypatch, caplog, capsys, tmp_path):
    escritas = Mock()
    for destino, metodo in [
        (sqlite3, "connect"),
        (GrafoSqlite, "gravar_nos"),
        (GrafoSqlite, "gravar_arestas"),
        (GrafoSqlite, "vincular_acao"),
        (GrafoSqlite, "registrar_descarte"),
        (Roteador, "receber"),
        (Roteador, "iniciar"),
        (ExecucaoSqlite, "inserir_work_item"),
        (ExecucaoSqlite, "acrescentar_evento"),
        (arquivos, "gravar_bytes_atomico"),
        (exportar, "gerar_csv"),
    ]:
        monkeypatch.setattr(destino, metodo, escritas)
    monkeypatch.chdir(tmp_path)
    caplog.set_level(logging.DEBUG)
    resposta = httpx.Response(
        206 if falha == "parcial" else 200, headers=HTML, content=CORPO
    )
    caso = Cenario({RAIZ: resposta})
    esperado = CONFIRMADO
    if falha == "busca":
        caso.consultar.side_effect = RuntimeError(PISTA)
        esperado = Desconhecido("falha_na_verificacao")
    elif falha == "leitura":
        caso.servidor.rotas[RAIZ] = Mock(side_effect=RuntimeError(PISTA))
        esperado = INDISPONIVEL
    elif falha == "parcial":
        esperado = INDISPONIVEL
    resultado = caso.executar()
    assert resultado == esperado
    assert caso.servidor.urls() == ([] if falha == "busca" else [ROBOTS, RAIZ])
    assert MARCA not in repr(
        (
            asdict(resultado),
            caso.ler.call_args_list,
            caso.dns.call_args_list,
            caso.servidor.pedidos,
            caso.servidor.cabecalhos,
            caplog.text,
            [vars(registro) for registro in caplog.records],
            capsys.readouterr(),
        )
    )
    escritas.assert_not_called()
    assert not list(tmp_path.iterdir())


def test_interrupcao_do_leitor_descarta_mensagem_e_nao_repete():
    ler = Mock(side_effect=RuntimeError(PISTA))
    assert leitor_busca(ler)(DOMINIO) is None
    ler.assert_called_once_with(RAIZ)


def test_conflito_entre_prioritarias_sem_cnpj_na_inicial():
    caso = Cenario(
        {
            RAIZ: pagina(html(MENU)),
            RAIZ + "sobre": pagina(CORPO),
            RAIZ + "contato": pagina(html(taxid(CNPJ_OUTRO))),
        }
    )
    assert caso.executar() == INDISPONIVEL
    assert caso.servidor.urls() == [ROBOTS, RAIZ, RAIZ + "sobre", RAIZ + "contato"]
