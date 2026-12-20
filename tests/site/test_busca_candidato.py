"""Catálogo e Policy Gate reais, busca e rede simuladas (#244)."""

import logging
import sqlite3
from dataclasses import asdict, replace
from unittest.mock import Mock, call

import httpx
import pytest
from catalogo_sintetico import cnpj_sintetico, estabelecimento
from site_conector import ambiente, dns_publico, formatado, html
from transporte_falso import HTML, pagina

from raio_x import arquivos, exportar
from raio_x.catalogo import Estabelecimento
from raio_x.db.sqlite_execucao import ExecucaoSqlite
from raio_x.db.sqlite_grafo import GrafoSqlite
from raio_x.discovery import AdaptadorCatalogo
from raio_x.discovery import Origem as OrigemCandidato
from raio_x.guardrails_url import avaliar_url
from raio_x.pistas import (
    DIREITOS_PADRAO,
    Clue,
    Direitos,
    Edge,
    EvidenciaRef,
    Node,
    Origem,
    PolicyGate,
    Relacao,
    Roteador,
)
from raio_x.site.busca_transitoria import (
    Confirmacao,
    ConfirmacaoComPerfis,
    ConsultaCandidato,
    Desconhecido,
    buscar_dominio_do_candidato,
)
from raio_x.site.conector import LIMITE_DE_CANDIDATOS, abrir_transporte, ler_site
from raio_x.site.extracao import Campo
from raio_x.site.extracao import Origem as OrigemCampo
from raio_x.site.leitor_busca import leitor_busca

CNPJ = cnpj_sintetico(244)
OUTRO = cnpj_sintetico(245)
NOME = "Loja Sintética 244"
MUNICIPIO = "Município Sintético 244"
RFB = "Dados abertos RFB/CNPJ"
BUSCA = "Busca web"
LIVRE = Direitos("permitido", executar=True, repassar=True)
DIREITOS = {**DIREITOS_PADRAO, BUSCA: LIVRE}
DE = Node("dominio", "example.net")
NO = Node("cnpj", CNPJ)
EVIDENCIA = "referencia-exclusiva-244"
ARESTA = Edge(
    Relacao.DECLARA, DE, NO, Origem("catalogo", RFB, DE), EvidenciaRef(EVIDENCIA)
)
ALVO = Clue(NO, "completo", ARESTA)
RAIZ = "https://example.com/"
OUTRA = "https://example.org/"
MARCA = "pista-exclusiva-244"
URL = f"https://www.example.com/{MARCA}?via={MARCA}"
PERFIL = '<a href="https://instagram.com/loja244/">Perfil</a>'
CORPO = html(f"<p>CNPJ {formatado(CNPJ)}</p>{PERFIL}")
CONFIRMADA = ConfirmacaoComPerfis(
    Confirmacao("example.com", RAIZ),
    (Campo("instagram/loja244", OrigemCampo(RAIZ, "(//a)[1]/@href", "loja244")),),
)


def normalizado():
    linha = estabelecimento(244, nome_fantasia=NOME, municipio_nome=MUNICIPIO)
    linha["cnaes_secundarios"] = tuple(linha["cnaes_secundarios"])
    catalogo = Mock()
    candidato = AdaptadorCatalogo(catalogo).normalize(Estabelecimento(**linha))
    assert not catalogo.mock_calls
    return candidato


class Simulacao:
    def __init__(self, rotas, urls=(URL,)):
        self.amb = ambiente(rotas)
        self.consultar = Mock(return_value=urls)
        self.dns = Mock(side_effect=dns_publico)
        self.ler = Mock()

    def executar(self, candidato, alvo=ALVO, **opcoes):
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
            return buscar_dominio_do_candidato(
                candidato,
                alvo,
                consultar=self.consultar,
                ler_site=leitor_busca(self.ler),
                resolvedor=self.dns,
                guardrail_url=avaliar_url,
                **opcoes,
            )

    def sem_leitura(self):
        self.dns.assert_not_called()
        self.ler.assert_not_called()
        assert self.amb.servidor.urls() == []


def test_consulta_minima_apos_gate_com_pista_original(monkeypatch):
    caso = Simulacao({RAIZ: pagina(CORPO)})
    avaliar = PolicyGate.avaliar
    eventos = []

    def observar(gate, acao, manifesto, pista):
        decisao = avaliar(gate, acao, manifesto, pista)
        eventos.append((pista, decisao.aprovada))
        return decisao

    monkeypatch.setattr(PolicyGate, "avaliar", observar)
    caso.consultar.side_effect = lambda dados: eventos.append(dados) or [URL]
    assert caso.executar(normalizado(), direitos=DIREITOS) == CONFIRMADA
    assert eventos[0][0] is ALVO and eventos[0][1]
    caso.consultar.assert_called_once_with(ConsultaCandidato(NOME, CNPJ, MUNICIPIO))
    assert asdict(eventos[1]) == {
        "nome": NOME,
        "cnpj": CNPJ,
        "municipio_nome": MUNICIPIO,
    }
    caso.ler.assert_called_once_with(RAIZ)
    assert caso.amb.servidor.urls() == [RAIZ + "robots.txt", RAIZ]
    assert {c.args[0] for c in caso.dns.call_args_list} == {
        "www.example.com",
        "example.com",
    }


@pytest.mark.parametrize(
    ("opcoes", "motivo"),
    [
        ({}, "destino_sem_direito"),
        ({"direitos": {BUSCA: LIVRE}}, "origem_desconhecida"),
        *[
            (
                {"direitos": {**DIREITOS, fonte: replace(LIVRE, repassar=False)}},
                "origem_sem_direito",
            )
            for fonte in (RFB, BUSCA)
        ],
        *[
            (
                {
                    "direitos": {
                        **DIREITOS,
                        fonte: replace(LIVRE, condicao="consulta_avulsa"),
                    }
                },
                "fonte_condicional_sem_contexto",
            )
            for fonte in (RFB, BUSCA)
        ],
    ],
)
def test_direitos_antes_da_consulta(opcoes, motivo):
    caso = Simulacao({})
    assert caso.executar(normalizado(), **opcoes) == Desconhecido(motivo)
    caso.consultar.assert_not_called()
    caso.sem_leitura()


@pytest.mark.parametrize(
    ("campos", "motivo"),
    [
        ({"fonte": "osm"}, "candidato_invalido"),
        ({"chave": OUTRO, "origens": ()}, "candidato_invalido"),
        ({"cnpj": OUTRO}, "candidato_invalido"),
        ({"cnpj": OUTRO, "chave": OUTRO, "origens": ()}, "candidato_invalido"),
        ({"origens": (OrigemCandidato("rfb", OUTRO),)}, "candidato_invalido"),
        ({"origens": (OrigemCandidato("osm", CNPJ),)}, "candidato_invalido"),
        (
            {"origens": (OrigemCandidato("rfb", CNPJ), OrigemCandidato("osm", "k"))},
            "candidato_invalido",
        ),
        ({"origens": (OrigemCandidato("rfb", CNPJ),) * 2}, "candidato_invalido"),
        ({"nome": None}, "candidato_incompleto"),
        ({"cnpj": None}, "candidato_invalido"),
        ({"municipio_nome": None}, "candidato_incompleto"),
    ],
)
def test_linha_invalida_sem_consulta_reduzida(campos, motivo):
    caso = Simulacao({})
    linha = replace(normalizado(), **campos)
    assert caso.executar(linha, direitos=DIREITOS) == Desconhecido(motivo)
    caso.consultar.assert_not_called()
    caso.sem_leitura()


@pytest.mark.parametrize(
    "alvo",
    [
        replace(ALVO, aresta=None),
        replace(ALVO, recurso=Node("cnpj", OUTRO)),
        replace(ALVO, aresta=replace(ARESTA, para=Node("cnpj", OUTRO))),
        replace(ALVO, escopo="outro"),
        replace(ALVO, aresta=replace(ARESTA, relacao=Relacao.CONFLICTS)),
        replace(
            ALVO,
            aresta=replace(ARESTA, origem=Origem("catalogo", "Sites das empresas", DE)),
        ),
    ],
)
def test_pista_invalida_sem_efeitos(alvo):
    caso = Simulacao({})
    assert caso.executar(normalizado(), alvo, direitos=DIREITOS) == Desconhecido(
        "pista_rfb_invalida"
    )
    caso.consultar.assert_not_called()
    caso.sem_leitura()


@pytest.mark.parametrize(
    ("resposta", "urls", "motivo"),
    [
        (pagina(html(NOME + PERFIL)), (URL,), "sem_evidencia"),
        (pagina(html(f"{NOME} CNPJ {formatado(OUTRO)}")), (URL,), "cnpj_divergente"),
        (pagina(CORPO), (URL, OUTRA), "mais_de_um_dominio_com_o_cnpj"),
        (httpx.Response(206, headers=HTML, content=CORPO), (URL,), "site_indisponivel"),
    ],
)
def test_incerteza_descarta_perfis(resposta, urls, motivo):
    caso = Simulacao({RAIZ: resposta, OUTRA: pagina(CORPO)}, urls)
    assert caso.executar(normalizado(), direitos=DIREITOS) == Desconhecido(motivo)
    caso.consultar.assert_called_once()
    assert caso.ler.call_count == len(urls)


def test_limite_duplicatas_e_repeticao():
    caso = Simulacao({RAIZ: pagina(CORPO)}, (URL,) * LIMITE_DE_CANDIDATOS)
    linha = normalizado()
    primeira = caso.executar(linha, direitos=DIREITOS)
    caso.consultar.return_value += (URL,)
    assert caso.executar(linha, direitos=DIREITOS) == Desconhecido(
        "limite_de_candidatos"
    )
    assert primeira == CONFIRMADA
    assert caso.consultar.call_count == 2
    assert caso.ler.call_args_list == [call(RAIZ)]


@pytest.mark.parametrize("falha", ["nenhuma", "consulta", "iteracao"])
def test_sem_vazamento_ou_persistencia(falha, monkeypatch, tmp_path, caplog, capsys):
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
    marcas = (NOME, CNPJ, MUNICIPIO, EVIDENCIA, DE.valor, MARCA)
    erro = RuntimeError(" ".join(marcas))

    def interromper():
        yield URL
        raise erro

    caso = Simulacao({RAIZ: pagina(CORPO)})
    if falha == "consulta":
        caso.consultar.side_effect = erro
    elif falha == "iteracao":
        caso.consultar.return_value = interromper()
    resultado = caso.executar(normalizado(), direitos=DIREITOS)
    caso.consultar.assert_called_once()
    if falha == "nenhuma":
        assert resultado == CONFIRMADA
    else:
        assert resultado == Desconhecido("falha_na_verificacao")
        caso.sem_leitura()
    saidas = repr(
        (
            asdict(resultado),
            caso.dns.call_args_list,
            caso.ler.call_args_list,
            caso.amb.servidor.pedidos,
            caso.amb.servidor.cabecalhos,
            caplog.text,
            [vars(r) for r in caplog.records],
            capsys.readouterr(),
        )
    )
    assert all(marca not in saidas for marca in marcas)
    efeitos.assert_not_called()
    assert not list(tmp_path.iterdir())
