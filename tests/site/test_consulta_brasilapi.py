"""Consulta avulsa de CNPJ (#253): transporte, relógio e espera falsos, dados sintéticos."""

import ast
import builtins
import json
import logging
import sqlite3
import threading
from dataclasses import asdict, fields
from pathlib import Path

import pytest
from catalogo_sintetico import cnpj_sintetico

from raio_x.empresas import IdentidadeInvalida
from raio_x.evidencias.servico import ServicoEvidencias
from raio_x.guardrails_url import avaliar_url
from raio_x.pistas import (
    Action,
    Clue,
    Edge,
    Manifesto,
    Node,
    Origem,
    PistaInvalida,
    PolicyGate,
    Relacao,
)
from raio_x.site import consulta_brasilapi as consulta
from raio_x.site.consulta_brasilapi import Codigo, Motivo, consultar_cnpj

CNPJ = cnpj_sintetico(253)
OUTRO = cnpj_sintetico(254)
# Valores que nunca podem sair da consulta.
DESCARTADOS = (
    "Socia Sintetica",
    "2133334444",
    "contato@empresa.example",
    "Rua Inventada",
    "REGIME INVENTADO",
)


def resposta(**sobre):
    corpo = {
        "cnpj": CNPJ,
        "razao_social": "Empresa Sintetica Ltda",
        "nome_fantasia": "Sintetica",
        "descricao_situacao_cadastral": "ATIVA",
        "cnae_fiscal": 111301,
        "municipio": "CIDADE INVENTADA",
        "uf": "SP",
        "qsa": [{"nome_socio": DESCARTADOS[0], "uf": DESCARTADOS[0]}],
        "ddd_telefone_1": DESCARTADOS[1],
        "email": DESCARTADOS[2],
        "logradouro": DESCARTADOS[3],
        "regime_tributario": [{"forma_de_tributacao": DESCARTADOS[4]}],
    }
    corpo.update(sobre)
    return json.dumps(corpo).encode()


class Relogio:
    def __init__(self):
        self.agora = 100.0
        self.esperas = []

    def __call__(self):
        return self.agora

    def dormir(self, segundos):
        self.esperas.append(segundos)
        self.agora += segundos


class Transporte:
    def __init__(self, relogio, status=200, partes=None, erro=None, demora=0.0):
        self.relogio = relogio
        self.status = status
        self.partes = [resposta()] if partes is None else partes
        self.erro = erro
        self.demora = demora
        self.pedidos = []
        self.inicios = []

    def __call__(self, url, prazo_s):
        self.pedidos.append((url, prazo_s))
        self.inicios.append(self.relogio.agora)
        self.relogio.agora += self.demora
        if self.erro is not None:
            raise self.erro
        return self.status, self.partes


@pytest.fixture(autouse=True)
def ritmo_novo(monkeypatch):
    # O ritmo é do processo; cada teste usa um relógio falso próprio.
    monkeypatch.setattr(consulta, "_RITMO", consulta._RitmoDoProcesso())


def chamar(transporte, relogio, cnpj=CNPJ, ativada=True):
    return consultar_cnpj(
        cnpj,
        transporte=transporte,
        relogio=relogio,
        dormir=relogio.dormir,
        ativada=ativada,
    )


def proibido(*_args, **_kwargs):
    raise AssertionError("não deveria ser chamado")


@pytest.mark.parametrize("ativada", [False, None, 0, 1, "true", "false"])
@pytest.mark.parametrize("cnpj", [CNPJ, "invalido", [CNPJ, OUTRO]])
def test_sem_ativacao_nao_ha_chamada_nenhuma(ativada, cnpj):
    resultado = consultar_cnpj(
        cnpj,
        transporte=proibido,
        relogio=proibido,
        dormir=proibido,
        ativada=ativada,
    )
    assert resultado.motivo is Motivo.DESLIGADA
    assert resultado.codigo is None and resultado.dados is None


def test_desligada_e_o_padrao():
    resultado = consultar_cnpj(
        CNPJ, transporte=proibido, relogio=proibido, dormir=proibido
    )
    assert resultado.motivo is Motivo.DESLIGADA


@pytest.mark.parametrize(
    "cnpj",
    [
        "",
        None,
        CNPJ[:-1],
        CNPJ[:-1] + str((int(CNPJ[-1]) + 1) % 10),
        "0" * 14,
        CNPJ + OUTRO,
        f"{CNPJ},{OUTRO}",
        [CNPJ],
        (CNPJ, OUTRO),
        int(CNPJ),
    ],
)
def test_lote_e_cnpj_invalido_sao_recusados_antes_de_qualquer_efeito(cnpj):
    with pytest.raises(IdentidadeInvalida, match="CNPJ inválido") as erro:
        consultar_cnpj(
            cnpj, transporte=proibido, relogio=proibido, dormir=proibido, ativada=True
        )
    assert CNPJ not in str(erro.value)


def test_consulta_ativada_devolve_so_os_seis_campos(caplog):
    caplog.set_level(logging.DEBUG)
    relogio = Relogio()
    transporte = Transporte(relogio)
    formatado = f"{CNPJ[:2]}.{CNPJ[2:5]}.{CNPJ[5:8]}/{CNPJ[8:12]}-{CNPJ[12:]}"

    resultado = chamar(transporte, relogio, cnpj=formatado)

    assert transporte.pedidos == [(consulta.URL_BASE + CNPJ, consulta.PRAZO_S)]
    assert resultado.motivo is None and resultado.codigo is None
    assert asdict(resultado.dados) == {
        "razao_social": "Empresa Sintetica Ltda",
        "nome_fantasia": "Sintetica",
        "situacao_cadastral": "ATIVA",
        "cnae_principal": "0111301",
        "municipio": "CIDADE INVENTADA",
        "uf": "SP",
    }
    visivel = f"{resultado!r} {asdict(resultado)} {caplog.text}"
    assert not [v for v in DESCARTADOS if v in visivel]
    assert CNPJ not in repr(resultado)
    assert "Sintetica" not in repr(resultado) + repr(resultado.dados)
    assert caplog.records == []


def test_os_campos_descartados_nao_chegam_a_objeto_nenhum(monkeypatch):
    lidos = []
    original = consulta._so_campos_usados

    def espiar(pares):
        lidos.append(original(pares))
        return lidos[-1]

    monkeypatch.setattr(consulta, "_so_campos_usados", espiar)
    relogio = Relogio()
    chamar(Transporte(relogio), relogio)
    assert lidos
    # A `uf` do sócio sobrevive dentro do objeto dele, que é descartado junto com o `qsa`.
    assert set(lidos[-1]) <= consulta._CHAVES
    assert not [v for v in DESCARTADOS[1:] if v in str(lidos)]


def test_nomes_saem_com_cpf_mascarado():
    relogio = Relogio()
    corpo = resposta(
        razao_social="Fulana Ficticia 11122233344",
        nome_fantasia="Loja 111.222.333-44",
    )
    dados = chamar(Transporte(relogio, partes=[corpo]), relogio).dados
    assert "11122233344" not in dados.razao_social
    assert "111.222.333-44" not in dados.nome_fantasia
    assert dados.razao_social.startswith("Fulana Ficticia ")


@pytest.mark.parametrize("valor", [None, "", "   "])
def test_campo_ausente_ou_em_branco_vira_none(valor):
    relogio = Relogio()
    chaves = (
        "razao_social",
        "nome_fantasia",
        "descricao_situacao_cadastral",
        "cnae_fiscal",
        "municipio",
        "uf",
    )
    corpo = resposta(**dict.fromkeys(chaves, valor))
    for partes in ([corpo], [json.dumps({"cnpj": CNPJ}).encode()]):
        resultado = chamar(Transporte(relogio, partes=partes), relogio)
        assert [getattr(resultado.dados, c.name) for c in fields(resultado.dados)] == (
            [None] * 6
        )


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [(1, "0000001"), (9_999_999, "9999999"), ("0111301", "0111301")],
)
def test_cnae_nos_limites(valor, esperado):
    relogio = Relogio()
    transporte = Transporte(relogio, partes=[resposta(cnae_fiscal=valor)])
    assert chamar(transporte, relogio).dados.cnae_principal == esperado


@pytest.mark.parametrize(
    ("montagem", "codigo"),
    [
        ({"erro": OSError(f"falhou em {CNPJ}")}, Codigo.FALHA_NO_TRANSPORTE),
        ({"erro": RuntimeError(CNPJ)}, Codigo.FALHA_NO_TRANSPORTE),
        ({"erro": TimeoutError(CNPJ)}, Codigo.TEMPO_ESGOTADO),
        ({"demora": consulta.PRAZO_S + 0.001}, Codigo.TEMPO_ESGOTADO),
        ({"status": 404}, Codigo.NAO_ENCONTRADO),
        ({"status": 429}, Codigo.LIMITE_EXCEDIDO),
        ({"status": 503}, Codigo.SERVICO_INDISPONIVEL),
        ({"status": 301}, Codigo.STATUS_INESPERADO),
        ({"status": 500}, Codigo.STATUS_INESPERADO),
        ({"partes": []}, Codigo.CORPO_INVALIDO),
        ({"partes": [b"<html>" + CNPJ.encode()]}, Codigo.CORPO_INVALIDO),
        ({"partes": [resposta()[:-1]]}, Codigo.CORPO_INVALIDO),
        ({"partes": [b"\xff\xfe"]}, Codigo.CORPO_INVALIDO),
        ({"partes": [b"[" * 100_000]}, Codigo.CORPO_INVALIDO),
        ({"partes": [b"[]"]}, Codigo.CORPO_INVALIDO),
        ({"partes": [b"{}"]}, Codigo.CORPO_INVALIDO),
        ({"partes": ["texto"]}, Codigo.CORPO_INVALIDO),
        ({"partes": [resposta(cnpj=None)]}, Codigo.CORPO_INVALIDO),
        ({"partes": [resposta(cnpj=int(CNPJ))]}, Codigo.CORPO_INVALIDO),
        ({"partes": [resposta(cnpj="123")]}, Codigo.CORPO_INVALIDO),
        ({"partes": [resposta(razao_social=["a"])]}, Codigo.CORPO_INVALIDO),
        ({"partes": [resposta(uf={"email": "x"})]}, Codigo.CORPO_INVALIDO),
        ({"partes": [resposta(cnae_fiscal=True)]}, Codigo.CORPO_INVALIDO),
        ({"partes": [resposta(cnae_fiscal=0)]}, Codigo.CORPO_INVALIDO),
        ({"partes": [resposta(cnae_fiscal=10_000_000)]}, Codigo.CORPO_INVALIDO),
        ({"partes": [resposta(cnae_fiscal="111301")]}, Codigo.CORPO_INVALIDO),
        ({"partes": [resposta(cnpj=OUTRO)]}, Codigo.CNPJ_DIVERGENTE),
    ],
)
def test_cada_falha_vira_indisponivel_com_codigo_e_sem_repeticao(
    montagem, codigo, caplog
):
    caplog.set_level(logging.DEBUG)
    relogio = Relogio()
    transporte = Transporte(relogio, **montagem)

    resultado = chamar(transporte, relogio)

    assert (resultado.motivo, resultado.codigo) == (Motivo.INDISPONIVEL, codigo)
    assert resultado.dados is None
    assert len(transporte.pedidos) == 1
    assert CNPJ not in f"{resultado!r} {caplog.text}"
    assert caplog.records == []


def test_prazo_e_corpo_exatamente_no_limite_passam():
    relogio = Relogio()
    corpo = resposta()
    cheio = corpo + b" " * (consulta.MAX_BYTES_DO_CORPO - len(corpo))
    transporte = Transporte(relogio, partes=[cheio], demora=consulta.PRAZO_S)
    assert chamar(transporte, relogio).motivo is None


class Partes:
    """Corpo em partes que conta o que foi lido e se foi fechado."""

    def __init__(self, partes, relogio=None):
        self.partes = partes
        self.relogio = relogio
        self.lidas = 0
        self.fechado = False

    def __iter__(self):
        for parte in self.partes:
            self.lidas += 1
            if self.relogio is not None:
                self.relogio.agora += 4
            yield parte

    def close(self):
        self.fechado = True


def test_corpo_acima_do_limite_para_de_ler_e_fecha():
    relogio = Relogio()
    partes = Partes([b" " * consulta.MAX_BYTES_DO_CORPO, b" ", b"nunca lida"])
    resultado = chamar(Transporte(relogio, partes=partes), relogio)
    assert resultado.codigo is Codigo.CORPO_ACIMA_DO_LIMITE
    assert (partes.lidas, partes.fechado) == (2, True)


def test_corpo_lento_para_no_prazo_e_fecha():
    relogio = Relogio()
    partes = Partes([b""] * 100, relogio=relogio)
    resultado = chamar(Transporte(relogio, partes=partes), relogio)
    assert resultado.codigo is Codigo.TEMPO_ESGOTADO
    assert (partes.lidas, partes.fechado) == (3, True)


def test_status_recusado_nao_le_o_corpo_e_fecha():
    relogio = Relogio()
    partes = Partes([b"x"])
    chamar(Transporte(relogio, status=503, partes=partes), relogio)
    assert (partes.lidas, partes.fechado) == (0, True)


@pytest.mark.parametrize(
    "primeira", [{}, {"status": 503}, {"erro": OSError("sem rede")}]
)
def test_duas_consultas_seguidas_respeitam_um_segundo(primeira):
    relogio = Relogio()
    antes = Transporte(relogio, **primeira)
    depois = Transporte(relogio)

    chamar(antes, relogio)
    relogio.agora += 0.25
    chamar(depois, relogio)

    # Falha não repete o pedido; a segunda ação do usuário espera o resto do segundo.
    assert (len(antes.pedidos), len(depois.pedidos)) == (1, 1)
    assert relogio.esperas == [0.75]
    assert depois.inicios[0] - antes.inicios[0] == 1.0


def test_com_um_segundo_passado_nao_ha_espera_e_nao_ha_cache():
    relogio = Relogio()
    transporte = Transporte(relogio)
    chamar(transporte, relogio)
    relogio.agora += 1.0
    chamar(transporte, relogio)
    assert relogio.esperas == []
    assert len(transporte.pedidos) == 2


def test_o_ritmo_vale_entre_threads_do_processo():
    relogio = Relogio()
    transporte = Transporte(relogio)
    threads = [
        threading.Thread(target=chamar, args=(transporte, relogio)) for _ in range(5)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(transporte.pedidos) == 5
    assert sum(relogio.esperas) == 4.0


def test_consulta_nao_grava_em_disco_nem_em_banco(monkeypatch):
    relogio = Relogio()
    transporte = Transporte(relogio)
    with monkeypatch.context() as sem_disco:
        sem_disco.setattr(builtins, "open", proibido)
        sem_disco.setattr(sqlite3, "connect", proibido)
        for nome in ("open", "write_text", "write_bytes", "mkdir", "touch"):
            sem_disco.setattr(Path, nome, proibido)
        resultado = chamar(transporte, relogio)
    assert resultado.dados is not None


def test_o_modulo_nao_importa_banco_exportacao_nem_log():
    codigo = Path(consulta.__file__).read_text(encoding="utf-8")
    nomes = set()
    for no in ast.walk(ast.parse(codigo)):
        if isinstance(no, ast.Import):
            nomes.update(item.name for item in no.names)
        elif isinstance(no, ast.ImportFrom):
            assert no.level == 0
            nomes.add(no.module)
            nomes.update(f"{no.module}.{item.name}" for item in no.names)
    assert {n for n in nomes if n.startswith("raio_x.")} == {
        "raio_x.empresas",
        "raio_x.empresas.IdentidadeInvalida",
        "raio_x.empresas.normalizar_cnpj",
        "raio_x.mascara_cpf",
        "raio_x.mascara_cpf.mascarar_cpf_no_nome",
        "raio_x.site.ritmo",
        "raio_x.site.ritmo.Ritmo",
    }
    assert not nomes & {"logging", "sqlite3", "pathlib", "os", "io", "shutil", "csv"}
    chamadas = {
        no.func.id
        for no in ast.walk(ast.parse(codigo))
        if isinstance(no, ast.Call) and isinstance(no.func, ast.Name)
    }
    assert not chamadas & {"open", "print"}


def test_o_resultado_nao_e_aceito_como_evidencia():
    relogio = Relogio()
    resultado = chamar(Transporte(relogio), relogio)
    empresa = Node("cnpj", CNPJ)
    for candidato in (resultado, resultado.dados):
        with pytest.raises(PistaInvalida, match="Toda aresta precisa de evidência"):
            Edge(
                Relacao.DECLARA,
                Node("dominio", "example.com"),
                empresa,
                Origem("consulta_brasilapi", "BrasilAPI: CNPJ", empresa),
                candidato,
            )

    class Intocavel:
        def __getattr__(self, nome):
            raise AssertionError(f"nada deveria ser lido nem gravado: {nome}")

    servico = ServicoEvidencias(Intocavel(), Intocavel(), fonte_restrita=proibido)
    with pytest.raises(Exception, match="trecho"):
        servico.registrar_evidencia(
            "ws-exemplo",
            snapshot_id="snapshot-1",
            trecho=resultado,
            url_origem="https://example.com/",
            tipo="texto",
        )


def test_consulta_ativada_funciona_e_o_gate_continua_negando_a_mesma_fonte():
    relogio = Relogio()
    assert chamar(Transporte(relogio), relogio).dados is not None

    alvo = Manifesto(
        nome="consulta_brasilapi",
        accepts=("cnpj",),
        emits=("cnpj",),
        capabilities=("consultar",),
        custo=1,
        limite=1,
        politica="BrasilAPI: CNPJ",
    )
    pista = Clue(Node("cnpj", CNPJ), "completo")
    acao = Action("consultar", pista.recurso, pista.escopo, alvo.nome)
    gate = PolicyGate(resolvedor=proibido, guardrail_url=avaliar_url)
    decisao = gate.avaliar(acao, alvo, pista)
    assert (decisao.aprovada, str(decisao.motivo)) == (
        False,
        "fonte_condicional_sem_contexto",
    )


def test_issue_313_consulta_mascara_sem_eco_na_falha(caplog):
    relogio = Relogio()
    cpf = "111\u200b222\u200b333–44"  # mesma sequência sintética inválida do teste dos nomes
    corpo = resposta(razao_social=f"Exemplo {cpf}", nome_fantasia=cpf)
    resultado = chamar(Transporte(relogio, partes=[corpo]), relogio)
    assert resultado.dados.razao_social == "Exemplo ***.***.***-**"
    assert resultado.dados.nome_fantasia == "***.***.***-**"
    falha = chamar(Transporte(relogio, erro=ValueError(cpf)), relogio)
    assert falha.codigo == Codigo.FALHA_NO_TRANSPORTE
    assert cpf not in repr(falha) + repr(resultado.dados) + caplog.text
