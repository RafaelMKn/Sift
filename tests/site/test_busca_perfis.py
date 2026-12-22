"""Perfis da inicial confirmada com busca, leitor e cliente sintético (#242)."""

import logging
import sqlite3
from dataclasses import FrozenInstanceError, asdict, replace
from unittest.mock import Mock, call

import httpx
import pytest
from site_conector import CNPJ, CNPJ_OUTRO, ambiente, dns_publico, formatado, html
from transporte_falso import HTML, pagina, redirect

from raio_x import arquivos, exportar
from raio_x.db.sqlite_execucao import ExecucaoSqlite
from raio_x.db.sqlite_grafo import GrafoSqlite
from raio_x.guardrails_url import avaliar_url
from raio_x.pistas import DIREITOS_PADRAO, Clue, Direitos, Node, Roteador
from raio_x.site.busca_transitoria import (
    Confirmacao,
    ConfirmacaoComPerfis,
    Desconhecido,
    buscar_dominio,
    buscar_dominio_com_perfis,
)
from raio_x.site.conector import abrir_transporte, ler_site
from raio_x.site.extracao import Campo, Origem, extrair
from raio_x.site.leitor_busca import leitor_busca

RAIZ = "https://example.com/"
OUTRA = "https://example.org/"
FINAL = RAIZ + "inicio"
MARCA = "pista-exclusiva-242"
PISTA = f"https://www.example.com/{MARCA}?busca={MARCA}"
ALVO = Clue(Node("cnpj", CNPJ), "completo")
DIREITOS = {
    **DIREITOS_PADRAO,
    "Busca web": Direitos("permitido", executar=True, repassar=True),
}
IDENTIDADE = f"<p>CNPJ {formatado(CNPJ)}</p>"
CONFIRMADA = Confirmacao("example.com", RAIZ)


def perfil(nome):
    return f'<a href="https://instagram.com/{nome}/?via=teste#fim">Perfil</a>'


class Busca:
    def __init__(self, rotas, pistas=(PISTA,)):
        self.amb = ambiente(rotas)
        self.dns = Mock(side_effect=dns_publico)
        self.consultar = Mock(return_value=pistas)
        self.ler = Mock()

    def executar(self, entrada=buscar_dominio_com_perfis, **opcoes):
        with (
            self.amb.servidor.cliente() as cliente,
            abrir_transporte(
                cliente=cliente,
                relogio=self.amb.relogio.agora,
                dormir=self.amb.relogio.dormir,
                resolvedor_dns=self.dns,
            ) as transporte,
        ):
            self.ler.side_effect = lambda url: ler_site(transporte, url)
            return entrada(
                ALVO,
                consultar=self.consultar,
                ler_site=leitor_busca(self.ler),
                resolvedor=self.dns,
                guardrail_url=avaliar_url,
                **opcoes,
            )


def comparar(rotas, pistas=(PISTA,)):
    nova = Busca(rotas, pistas)
    resultado = nova.executar(direitos=DIREITOS)
    anterior = Busca(rotas, pistas)
    decisao = anterior.executar(buscar_dominio, direitos=DIREITOS)
    if isinstance(resultado, Desconhecido):
        assert decisao == resultado
    else:
        assert decisao == resultado.confirmacao
    assert nova.amb.servidor.urls() == anterior.amb.servidor.urls()
    assert nova.dns.call_args_list == anterior.dns.call_args_list
    return resultado


def test_inicial_redirecionada_preserva_primeira_origem():
    links = perfil("Z_Loja") + perfil("z_loja") + perfil("A.Loja")
    rotas = {RAIZ: redirect(FINAL), FINAL: pagina(html(IDENTIDADE + links))}
    resultado = comparar(rotas)
    assert resultado == ConfirmacaoComPerfis(
        Confirmacao("example.com", FINAL),
        (
            Campo("instagram/z_loja", Origem(FINAL, "(//a)[1]/@href", "Z_Loja")),
            Campo("instagram/a.loja", Origem(FINAL, "(//a)[3]/@href", "A.Loja")),
        ),
    )
    with pytest.raises(FrozenInstanceError):
        resultado.perfis_declarados = ()


@pytest.mark.parametrize("total", [0, 20, 21])
def test_ausencia_e_limite_da_extracao(total):
    links = "".join(perfil(f"loja_{i}") for i in range(total))
    resultado = comparar({RAIZ: pagina(html(IDENTIDADE + links))})
    assert resultado.confirmacao == CONFIRMADA
    assert resultado.perfis_declarados == tuple(
        Campo(f"instagram/loja_{i}", Origem(RAIZ, f"(//a)[{i + 1}]/@href", f"loja_{i}"))
        for i in range(min(total, 20))
    )


@pytest.mark.parametrize("pistas", [(PISTA, OUTRA), (OUTRA, PISTA)])
@pytest.mark.parametrize("na_inicial", [False, True])
def test_apenas_inicial_vencedora(pistas, na_inicial):
    inicio = IDENTIDADE + (perfil("Loja") if na_inicial else "")
    rotas = {
        RAIZ: pagina(html(inicio + '<a href="/sobre">Sobre</a>')),
        RAIZ + "sobre": pagina(html(perfil("Secundaria"))),
        OUTRA: pagina(
            html(f"CNPJ {CNPJ_OUTRO}" + (perfil("Outra") if na_inicial else ""))
        ),
    }
    caso = Busca(rotas, pistas)
    resultado = caso.executar(direitos=DIREITOS)
    campo = Campo("instagram/loja", Origem(RAIZ, "(//a)[1]/@href", "Loja"))
    assert resultado == ConfirmacaoComPerfis(CONFIRMADA, (campo,) if na_inicial else ())
    ordem = [RAIZ, OUTRA] if pistas[0] == PISTA else [OUTRA, RAIZ]
    caso.consultar.assert_called_once_with(CNPJ)
    assert caso.ler.call_args_list == [call(url) for url in ordem]
    assert caso.amb.servidor.urls().count(RAIZ + "sobre") == 1
    assert (
        Busca(rotas, pistas).executar(buscar_dominio, direitos=DIREITOS) == CONFIRMADA
    )


def test_chamadas_seguidas_nao_reutilizam_perfis():
    caso = Busca({RAIZ: pagina(html(IDENTIDADE + perfil("Loja")))})
    primeira = caso.executar(direitos=DIREITOS)
    caso.amb.servidor.rotas[RAIZ] = pagina(html(IDENTIDADE))
    assert caso.executar(direitos=DIREITOS) == ConfirmacaoComPerfis(CONFIRMADA, ())
    assert primeira.perfis_declarados[0].valor == "instagram/loja"
    assert caso.ler.call_args_list == [call(RAIZ), call(RAIZ)]


def test_origem_alheia_na_mesma_inicial():
    dados = extrair(RAIZ, html(IDENTIDADE + perfil("Loja")).decode())
    alheia = extrair(RAIZ + "sobre", html(perfil("Outra")).decode())
    misto = replace(
        dados, perfis_declarados=alheia.perfis_declarados + dados.perfis_declarados
    )
    assert len(misto.perfis_declarados) == 2
    resultado = buscar_dominio_com_perfis(
        ALVO,
        consultar=lambda _: [PISTA],
        ler_site=lambda _: misto,
        resolvedor=dns_publico,
        guardrail_url=avaliar_url,
        direitos=DIREITOS,
    )
    assert resultado == ConfirmacaoComPerfis(CONFIRMADA, dados.perfis_declarados)


@pytest.mark.parametrize("pistas", [(PISTA, OUTRA), (OUTRA, PISTA)])
@pytest.mark.parametrize(
    ("status", "motivo"),
    [
        (200, "mais_de_um_dominio_com_o_cnpj"),
        (206, "site_indisponivel"),
        (500, "site_indisponivel"),
    ],
)
def test_conflito_ou_falha_descarta_todos_os_perfis(pistas, status, motivo):
    corpo = html(IDENTIDADE + perfil("Loja"))
    rotas = {
        RAIZ: pagina(corpo),
        OUTRA: httpx.Response(status, headers=HTML, content=corpo),
    }
    assert comparar(rotas, pistas) == Desconhecido(motivo)


def test_perfil_sem_cnpj_nao_confirma():
    assert comparar({RAIZ: pagina(html(perfil("Loja")))}) == Desconhecido(
        "sem_evidencia"
    )
    assert comparar({}, ()) == Desconhecido("sem_candidato")


def test_sem_direitos_por_padrao():
    caso = Busca({})
    assert caso.executar() == Desconhecido("destino_sem_direito")
    caso.consultar.assert_not_called()
    caso.ler.assert_not_called()
    caso.dns.assert_not_called()
    assert caso.amb.servidor.urls() == []


@pytest.mark.parametrize("falha", ["nenhuma", "consulta", "leitura"])
def test_tentativa_unica_sem_escrita_ou_vazamento(
    falha, monkeypatch, tmp_path, caplog, capsys
):
    efeitos = Mock()
    for objeto, metodo in [
        (sqlite3, "connect"),
        (GrafoSqlite, "gravar_nos"),
        (GrafoSqlite, "gravar_arestas"),
        (GrafoSqlite, "vincular_acao"),
        (GrafoSqlite, "registrar_descarte"),
        (Roteador, "iniciar"),
        (Roteador, "receber"),
        (ExecucaoSqlite, "inserir_work_item"),
        (ExecucaoSqlite, "acrescentar_evento"),
        (arquivos, "gravar_bytes_atomico"),
        (exportar, "gerar_csv"),
    ]:
        monkeypatch.setattr(objeto, metodo, efeitos)
    monkeypatch.chdir(tmp_path)
    caplog.set_level(logging.DEBUG)
    caso = Busca(
        {RAIZ: pagina(html(IDENTIDADE + perfil("Loja")))}, (PISTA, RAIZ, PISTA)
    )
    servidor = caso.amb.servidor
    if falha == "consulta":
        caso.consultar.side_effect = RuntimeError(PISTA)
    elif falha == "leitura":
        servidor.rotas[RAIZ] = Mock(side_effect=RuntimeError(PISTA))
    resultado = caso.executar(direitos=DIREITOS)
    caso.consultar.assert_called_once_with(CNPJ)
    if falha == "consulta":
        assert resultado == Desconhecido("falha_na_verificacao")
        caso.ler.assert_not_called()
        caso.dns.assert_not_called()
        assert servidor.urls() == []
    else:
        caso.ler.assert_called_once_with(RAIZ)
        assert servidor.urls() == [RAIZ + "robots.txt", RAIZ]
        assert {c.args[0] for c in caso.dns.call_args_list} == {
            "www.example.com",
            "example.com",
        }
        if falha == "leitura":
            assert resultado == Desconhecido("site_indisponivel")
        else:
            assert resultado.confirmacao == CONFIRMADA
            assert len(resultado.perfis_declarados) == 1
    assert MARCA not in repr(
        (
            asdict(resultado),
            caso.ler.call_args_list,
            caso.dns.call_args_list,
            servidor.pedidos,
            servidor.cabecalhos,
            caplog.text,
            [vars(r) for r in caplog.records],
            capsys.readouterr(),
        )
    )
    efeitos.assert_not_called()
    assert not list(tmp_path.iterdir())
