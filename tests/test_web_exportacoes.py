"""Rotas da exportação de Leads (#504). Só dados sintéticos, sem rede e sem IA."""

import csv
import hashlib
import io
import json
import logging
import re
import sys
from contextlib import contextmanager
from datetime import timedelta
from itertools import count
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent / "exportacao"))

from exportacao_suporte import EMAIL, OFERTA, TELEFONE, VALORES, Banco

from raio_x.catalogo.modelo import fonte_osm, fonte_rfb
from raio_x.cli import ligar_listas
from raio_x.empresas import ServicoEmpresas
from raio_x.exportar.servico import LIMITE
from raio_x.listas import ContatosDoAlvo
from raio_x.listas.lista import MotivoDoHistorico
from raio_x.migracao_beta import WORKSPACE_BETA as WS
from raio_x.oportunidades import Proposicao
from raio_x.web.app import criar_app
from raio_x.web.exportacoes import ExportacoesDaWeb

pytestmark = pytest.mark.integracao
ROTA, PREVIA = "/api/exportacoes", "/api/exportacoes/previa"
LISTA, OUTRO_WS = "lista-1", "outro-ws"


class Situacao:
    """A qualificação que a rota de listas lê; a da exportação é a do banco."""

    estado = "actionable"


class Mundo:
    """O banco sintético da entrega (#331) com as rotas por cima e um relógio parado."""

    def __init__(self, pasta: Path) -> None:
        self.saida = pasta / "saida"
        self.usos = count(1)
        self.banco = Banco(self.saida / "banco")
        self.alvos = {
            nome: self.banco.semear(WS, nome, dominio=f"{nome}.example.com")
            for nome in ("a", "b")
        }
        self.listas = ligar_listas(
            self.saida,
            qualificacao=lambda arm: (
                lambda ws, alvo, oferta: Situacao(),
                lambda ws, alvo: (None, ContatosDoAlvo()),
            ),
        )
        self.base = ExportacoesDaWeb(self.listas, self.abrir)
        self.cliente = TestClient(
            criar_app(
                self.saida,
                dist=self.saida / "dist",
                listas=self.listas,
                exportacoes=self.base,
            )
        )
        self.criar_lista()

    @contextmanager
    def abrir(self):
        # Uma conexão por uso, como na `cli`: a rota roda em outra thread.
        banco = Banco(self.saida / "banco", f"rota-{next(self.usos)}")
        banco.agora = self.banco.agora
        try:
            yield banco.exportacoes
        finally:
            banco.arm.fechar()

    def criar_lista(self, *nomes, list_id=LISTA, escopos=("geral",)):
        self.banco.listas.criar_lista(WS, list_id, OFERTA, "Lista sintética")
        for escopo in escopos:
            self.banco.listas.incluir_varios(
                WS,
                list_id,
                [(self.alvos[n], escopo) for n in nomes or ("a", "b")],
                motivo=MotivoDoHistorico.SELECAO,
            )

    def lead(self, nome="a", oferta=OFERTA):
        alvo = self.alvos[nome]
        return {"alvo_tipo": alvo.tipo, "alvo_id": alvo.id, "oferta_id": oferta}

    def previa(self, leads=None, list_id=LISTA):
        return self.cliente.post(PREVIA, json={"list_id": list_id, "leads": leads})

    def pedido(self, *nomes, **trocas):
        itens = self.previa().json()["itens"]
        ids = {self.alvos[n].id for n in nomes or ("a", "b")}
        return {
            "list_id": LISTA,
            "finalidade": "prospeccao_comercial",
            "confirmado": True,
            "leads": [
                {k: i[k] for k in ("alvo_tipo", "alvo_id", "oferta_id", "assinatura")}
                for i in itens
                if i["alvo_id"] in ids
            ],
            "marcar_entregue": False,
        } | trocas

    def gerar(self, *nomes, **trocas):
        resposta = self.cliente.post(ROTA, json=self.pedido(*nomes, **trocas))
        assert resposta.status_code == 200, resposta.text
        return resposta.json()

    def repetir(self, export_id):
        resposta = self.cliente.post(f"{ROTA}/{export_id}/repetir")
        assert resposta.status_code == 200, resposta.text
        return resposta.json()

    def registros(self):
        return self.banco.contar("export_run"), self.banco.contar("export_member")

    def entregues(self):
        with self.listas.abrir() as servico:
            pagina = servico.pesquisa(WS, LISTA, limite=100)
        return {
            (x.vinculo.chave.alvo.id, x.vinculo.chave.escopo): x.ja_entregue
            for x in pagina.itens
        }

    def bloquear_contato(self, valor=TELEFONE, tipo="telefone"):
        resposta = self.cliente.post(
            "/api/bloqueios",
            json={"tipo": tipo, "valor": valor, "motivo": "pedido_do_contato"},
        )
        assert resposta.status_code in (200, 201), resposta.text


@pytest.fixture
def mundo(tmp_path):
    m = Mundo(tmp_path)
    yield m
    m.banco.arm.fechar()


def codigo(resposta):
    return resposta.status_code, resposta.json()["detail"]["codigo"]


def ids(leads):
    return [x["alvo_id"] for x in leads]


def linhas(arquivo):
    return arquivo["conteudo"].lstrip("\ufeff").strip().split("\r\n")[1:]


# ---------------------------------------------------------------------- prévia e geração
def test_previa_confere_e_nao_grava(mundo):
    resposta = mundo.previa()

    assert resposta.status_code == 200, resposta.text
    assert resposta.headers["cache-control"] == "no-store"
    corpo = resposta.json()
    assert (corpo["incluidos"], corpo["excluidos"]) == (2, 0)
    item = corpo["itens"][0]
    assert item["oferta_id"] == OFERTA
    assert "escopo" not in item
    assert list(item["celulas"]) == corpo["colunas"]
    texto = json.dumps(item["celulas"], ensure_ascii=False, separators=(",", ":"))
    assert item["assinatura"] == hashlib.sha256(texto.encode()).hexdigest()
    assert mundo.registros() == (0, 0)


def test_gera_o_arquivo_so_com_os_pedidos(mundo):
    corpo = mundo.gerar("a")

    assert corpo["arquivo"]["conteudo"].startswith("\ufeff")
    assert corpo["arquivo"]["nome"].endswith(".csv")
    assert len(linhas(corpo["arquivo"])) == 1
    assert corpo["exportacao"]["criado_por"] == "sift-web"
    assert corpo["exportacao"]["incluidos"] == 1
    assert corpo["diferenca"] == {"sairam": [], "mudaram": []}
    assert corpo["entrega"] == {"pedida": False, "marcados": 0, "falha": None}
    assert mundo.registros() == (1, 1)


def test_lead_que_passa_a_ser_acionavel_depois_do_pedido_nao_sai(mundo):
    mundo.banco.qualificar(WS, mundo.alvos["b"], valida_ate=mundo.banco.agora)
    mundo.banco.agora += timedelta(seconds=1)
    pedido = mundo.pedido("a")
    mundo.banco.qualificar(WS, mundo.alvos["b"])

    corpo = mundo.cliente.post(ROTA, json=pedido).json()

    assert len(linhas(corpo["arquivo"])) == 1
    assert mundo.registros() == (1, 1)


def test_lead_que_deixou_de_passar_entra_em_sairam(mundo):
    pedido = mundo.pedido()
    mundo.banco.qualificar(WS, mundo.alvos["b"], valida_ate=mundo.banco.agora)
    mundo.banco.agora += timedelta(seconds=1)

    corpo = mundo.cliente.post(ROTA, json=pedido).json()

    assert ids(corpo["diferenca"]["sairam"]) == [mundo.alvos["b"].id]
    assert corpo["diferenca"]["sairam"][0]["motivo"]
    assert corpo["diferenca"]["mudaram"] == []
    assert len(linhas(corpo["arquivo"])) == 1


def test_lead_que_mudou_sai_com_o_valor_de_agora(mundo):
    pedido = mundo.pedido()
    nova = Proposicao(
        hipotese="Atendimento por formulário.", pergunta="Quem responde os pedidos?"
    )
    # Outra citação é outra entrada da análise: a nova passa a valer, com o texto novo.
    mundo.banco.analisar(
        WS, mundo.alvos["b"], nova, citar=("canal_de_atendimento", "cadastro")
    )

    corpo = mundo.cliente.post(ROTA, json=pedido).json()

    assert ids(corpo["diferenca"]["mudaram"]) == [mundo.alvos["b"].id]
    assert corpo["diferenca"]["sairam"] == []
    assert len(linhas(corpo["arquivo"])) == 2
    assert corpo["arquivo"]["conteudo"].count(nova.hipotese) == 1


def test_sem_ninguem_que_passe_nao_ha_arquivo_nem_entrega(mundo):
    pedido = mundo.pedido("a", marcar_entregue=True)
    mundo.bloquear_contato()
    mundo.bloquear_contato(EMAIL, "email")

    corpo = mundo.cliente.post(ROTA, json=pedido).json()

    assert corpo["arquivo"] is None
    assert corpo["entrega"] == {"pedida": True, "marcados": 0, "falha": None}
    assert not any(mundo.entregues().values())


@pytest.mark.parametrize("confirmado", [False, None, 1, "true", "sem o campo"])
def test_sem_confirmacao_nada_e_gravado(mundo, confirmado):
    pedido = mundo.pedido(confirmado=confirmado)
    if confirmado == "sem o campo":
        del pedido["confirmado"]

    resposta = mundo.cliente.post(ROTA, json=pedido)

    assert codigo(resposta) == (422, "pedido_invalido")
    assert resposta.headers["cache-control"] == "no-store"
    assert mundo.registros() == (0, 0)


# ---------------------------------------------------------------------- recusas
@pytest.mark.parametrize(
    ("trocar", "esperado"),
    [
        (lambda m, p: p.update(extra=1), (422, "pedido_invalido")),
        (lambda m, p: p["leads"][0].update(escopo="geral"), (422, "pedido_invalido")),
        (lambda m, p: p["leads"][0].update(assinatura="x"), (422, "pedido_invalido")),
        (lambda m, p: p.update(leads=[]), (422, "pedido_invalido")),
        (lambda m, p: p.update(list_id="nao-ha"), (404, "lista_inexistente")),
        (
            lambda m, p: p["leads"][0].update(oferta_id="outra"),
            (422, "oferta_divergente"),
        ),
        (lambda m, p: p["leads"][0].update(alvo_id="fora"), (404, "vinculo_ausente")),
        (lambda m, p: p["leads"].append(p["leads"][0]), (422, "unidade_repetida")),
        (lambda m, p: p.update(leads=p["leads"][:1] * 2001), (422, "limite_excedido")),
    ],
)
def test_recusa_sem_gravar_nem_citar_o_pedido(mundo, trocar, esperado):
    pedido = mundo.pedido(marcar_entregue=True)
    trocar(mundo, pedido)

    resposta = mundo.cliente.post(ROTA, json=pedido)

    assert codigo(resposta) == esperado
    assert set(resposta.json()["detail"]) == {"codigo", "mensagem"}
    assert resposta.headers["cache-control"] == "no-store"
    assert mundo.registros() == (0, 0)
    assert not any(mundo.entregues().values())


def test_limite_exato_nao_e_recusado_pelo_tamanho(mundo):
    pedido = mundo.pedido()
    pedido["leads"] = pedido["leads"][:1] * 500

    assert codigo(mundo.cliente.post(ROTA, json=pedido)) == (422, "unidade_repetida")


@pytest.mark.parametrize("rota", [ROTA, PREVIA])
def test_issue_509_um_lead_acima_do_limite_e_recusado_e_o_erro_diz_o_numero(
    mundo, rota
):
    pedido = (
        mundo.pedido() if rota == ROTA else {"list_id": LISTA, "leads": [mundo.lead()]}
    )
    pedido["leads"] = pedido["leads"][:1] * 501

    resposta = mundo.cliente.post(rota, json=pedido)

    assert codigo(resposta) == (422, "limite_excedido")
    assert "500 Leads" in resposta.json()["detail"]["mensagem"]
    assert mundo.registros() == (0, 0)


def test_issue_509_a_tela_diz_o_mesmo_limite_que_a_api():
    """A tela tem a própria frase para a recusa; o número dela não pode ficar para trás."""
    arquivo = Path(__file__).parents[1] / "web/src/exportacoes/fonte.ts"
    tela = arquivo.read_text(encoding="utf-8")

    [numero] = re.findall(r'limite_excedido:\s*"[^"]*o limite é (\d+)\.', tela)

    assert int(numero) == LIMITE


@pytest.mark.parametrize(
    ("leads", "esperado"),
    [
        ([], (422, "pedido_invalido")),
        ("oferta", (422, "oferta_divergente")),
        ("fora", (404, "vinculo_ausente")),
    ],
)
def test_previa_recusa(mundo, leads, esperado):
    if leads == "oferta":
        leads = [mundo.lead(oferta="outra")]
    elif leads == "fora":
        leads = [mundo.lead() | {"alvo_id": "fora"}]

    assert codigo(mundo.previa(leads)) == esperado


def test_previa_exige_o_campo_leads_e_lista_vazia_recusa(mundo):
    resposta = mundo.cliente.post(PREVIA, json={"list_id": LISTA})
    assert codigo(resposta) == (422, "pedido_invalido")
    mundo.banco.listas.criar_lista(WS, "vazia", OFERTA, "Vazia")

    assert codigo(mundo.previa(list_id="vazia")) == (422, "pedido_invalido")


# ---------------------------------------------------------------------- escopos e marcação
def test_dois_escopos_saem_em_uma_linha_e_ficam_entregues_nos_dois(mundo):
    mundo.banco.listas.incluir_varios(
        WS, LISTA, [(mundo.alvos["a"], "segundo")], motivo=MotivoDoHistorico.SELECAO
    )
    assert len(mundo.previa().json()["itens"]) == 2

    corpo = mundo.gerar("a", marcar_entregue=True)

    assert len(linhas(corpo["arquivo"])) == 1
    assert corpo["entrega"] == {"pedida": True, "marcados": 1, "falha": None}
    a, b = mundo.alvos["a"].id, mundo.alvos["b"].id
    assert mundo.entregues() == {
        (a, "geral"): True,
        (a, "segundo"): True,
        (b, "geral"): False,
    }


def test_falha_ao_marcar_nao_desfaz_a_exportacao(mundo, monkeypatch):
    pedido = mundo.pedido(marcar_entregue=True)

    def falhar(*_):
        raise ValueError(TELEFONE)

    monkeypatch.setattr(
        "raio_x.listas.servico.ListasGravadas.registrar_entregas", falhar
    )
    corpo = mundo.cliente.post(ROTA, json=pedido).json()

    assert corpo["entrega"] == {
        "pedida": True,
        "marcados": 0,
        "falha": "listas_falharam",
    }
    assert len(linhas(corpo["arquivo"])) == 2
    assert mundo.registros() == (1, 2)


# ---------------------------------------------------------------------- bloqueio e repetição
def test_contato_bloqueado_depois_nao_sai_ao_repetir(mundo):
    original = mundo.gerar()
    mundo.bloquear_contato()

    corpo = mundo.repetir(original["exportacao"]["export_id"])

    assert TELEFONE not in json.dumps(corpo)
    assert corpo["diferenca"]["mudaram"] == []
    assert corpo["entrega"] == {"pedida": False, "marcados": 0, "falha": None}
    assert mundo.banco.contar("export_run") == 2


def test_contato_bloqueado_depois_nao_sai_numa_geracao_nova(mundo):
    mundo.gerar()
    pedido = mundo.pedido()
    mundo.bloquear_contato()

    corpo = mundo.cliente.post(ROTA, json=pedido).json()

    assert ids(corpo["diferenca"]["sairam"]) == ids(pedido["leads"])
    assert corpo["arquivo"] is None
    assert TELEFONE not in json.dumps(corpo)


def test_repetir_diz_quem_saiu_desde_a_original(mundo):
    original = mundo.gerar()
    mundo.banco.qualificar(WS, mundo.alvos["b"], valida_ate=mundo.banco.agora)
    mundo.banco.agora += timedelta(seconds=1)

    corpo = mundo.repetir(original["exportacao"]["export_id"])

    assert ids(corpo["diferenca"]["sairam"]) == [mundo.alvos["b"].id]
    # Quem já não saiu na original não "sai" de novo.
    de_novo = mundo.repetir(corpo["exportacao"]["export_id"])
    assert de_novo["diferenca"]["sairam"] == []


def test_repetir_recusa_corpo_e_exportacao_desconhecida(mundo):
    export_id = mundo.gerar()["exportacao"]["export_id"]

    com_corpo = mundo.cliente.post(f"{ROTA}/{export_id}/repetir", json={"a": 1})

    assert codigo(com_corpo) == (422, "pedido_invalido")
    assert codigo(mundo.cliente.post(f"{ROTA}/nao-ha/repetir")) == (
        404,
        "exportacao_desconhecida",
    )
    assert codigo(mundo.cliente.get(f"{ROTA}/nao-ha")) == (
        404,
        "exportacao_desconhecida",
    )
    assert mundo.banco.contar("export_run") == 1


# ---------------------------------------------------------------------- histórico
def test_historico_pagina_sem_repetir_nem_pular_no_mesmo_instante(mundo):
    criadas = [mundo.gerar()["exportacao"]["export_id"] for _ in range(2)]
    mundo.banco.agora += timedelta(seconds=1)
    criadas.append(mundo.gerar()["exportacao"]["export_id"])

    vistas, cursor = [], None
    while True:
        params = {"limite": 1} | ({"cursor": cursor} if cursor else {})
        pagina = mundo.cliente.get(ROTA, params=params).json()
        vistas += [x["export_id"] for x in pagina["itens"]]
        cursor = pagina["proxima"]
        if cursor is None:
            break

    assert vistas[0] == criadas[2]
    assert sorted(vistas) == sorted(criadas)
    assert len(vistas) == 3


@pytest.mark.parametrize(
    ("params", "esperado"),
    [
        ({"cursor": "lixo"}, (422, "cursor_invalido")),
        ({"limite": 0}, (422, "pedido_invalido")),
    ],
)
def test_historico_recusa(mundo, params, esperado):
    assert codigo(mundo.cliente.get(ROTA, params=params)) == esperado


def test_detalhe_nao_traz_valor_exportado(mundo):
    export_id = mundo.gerar()["exportacao"]["export_id"]

    resposta = mundo.cliente.get(f"{ROTA}/{export_id}")

    assert resposta.status_code == 200, resposta.text
    assert resposta.headers["cache-control"] == "no-store"
    item = resposta.json()["itens"][0]
    assert item["oferta_id"] == OFERTA
    assert item["empresa"]["nome"]
    assert "celulas" not in item
    assert TELEFONE not in resposta.text
    assert EMAIL not in resposta.text


# ---------------------------------------------------------------------- atribuição das fontes
RECEITA = fonte_rfb("sintetica").atribuicao
MAPA = fonte_osm("sintetica").atribuicao


def apelidar(mundo, origem, lead="a"):
    ServicoEmpresas(mundo.banco.arm.empresas).registrar_alias(
        WS, mundo.alvos[lead], "Padaria Sintética", origem
    )


def creditos(arquivo):
    texto = arquivo["conteudo"].lstrip("\ufeff")
    return [x["atribuicao"] for x in csv.DictReader(io.StringIO(texto), delimiter=";")]


def test_previa_arquivo_e_baixar_de_novo_trazem_a_mesma_atribuicao(mundo):
    apelidar(mundo, "rfb")
    apelidar(mundo, "osm")
    esperado = f"{RECEITA} (nome) | {MAPA} (nome)"

    previa = mundo.previa().json()
    corpo = mundo.gerar("a")
    de_novo = mundo.repetir(corpo["exportacao"]["export_id"])

    assert previa["colunas"][-1] == "atribuicao"
    (item,) = (x for x in previa["itens"] if x["alvo_id"] == mundo.alvos["a"].id)
    assert item["celulas"]["atribuicao"] == esperado
    assert creditos(corpo["arquivo"]) == [esperado]
    assert creditos(de_novo["arquivo"]) == [esperado]


def test_atribuicao_que_mudou_depois_da_previa_entra_em_mudaram(mundo):
    pedido = mundo.pedido()
    apelidar(mundo, "osm")

    corpo = mundo.cliente.post(ROTA, json=pedido).json()

    assert ids(corpo["diferenca"]["mudaram"]) == [mundo.alvos["a"].id]
    assert sorted(creditos(corpo["arquivo"])) == ["", f"{MAPA} (nome)"]


# ---------------------------------------------------------------------- dados e Workspace
def test_valor_exportado_nao_vai_para_o_banco_nem_para_o_log(mundo, caplog):
    def valores_no_banco():
        arm = mundo.banco.arm
        tabelas = [
            x[0]
            for x in arm.tx.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND (name LIKE 'export%' OR name LIKE 'list%')"
            ).fetchall()
        ]
        assert len(tabelas) >= 4
        return repr(
            [arm.tx.execute(f"SELECT * FROM {t}").fetchall() for t in tabelas]  # noqa: S608
        )

    with caplog.at_level(logging.DEBUG):
        corpo = mundo.gerar(marcar_entregue=True)
        export_id = corpo["exportacao"]["export_id"]
        mundo.repetir(export_id)
    gravado = valores_no_banco()

    for valor in (TELEFONE, EMAIL, VALORES["canal_de_atendimento"]):
        assert valor not in gravado
        assert valor not in caplog.text


def test_falha_interna_nao_cita_valor(mundo, monkeypatch, caplog):
    def falhar(*_, **__):
        raise ValueError(TELEFONE)

    monkeypatch.setattr("raio_x.exportar.Exportacoes.previa", falhar)
    with caplog.at_level(logging.DEBUG):
        resposta = mundo.previa()

    assert codigo(resposta) == (500, "exportacoes_falharam")
    assert TELEFONE not in resposta.text
    assert TELEFONE not in caplog.text


def test_outro_workspace_nao_aparece(mundo):
    banco = mundo.banco
    banco.semear(OUTRO_WS)
    banco.listas.criar_lista(OUTRO_WS, "de-fora", OFERTA, "De fora")
    alheia = banco.gerar(ws=OUTRO_WS).export_id

    assert mundo.cliente.get(ROTA).json()["itens"] == []
    assert codigo(mundo.cliente.get(f"{ROTA}/{alheia}")) == (
        404,
        "exportacao_desconhecida",
    )
    assert codigo(mundo.cliente.post(f"{ROTA}/{alheia}/repetir")) == (
        404,
        "exportacao_desconhecida",
    )
    assert codigo(mundo.previa(list_id="de-fora")) == (404, "lista_inexistente")


# ---------------------------------------------------------------------- montagem
def test_sem_base_as_rotas_respondem_indisponivel(tmp_path):
    cliente = TestClient(criar_app(tmp_path, dist=tmp_path / "dist"))

    resposta = cliente.get(ROTA)

    assert codigo(resposta) == (503, "exportacoes_indisponiveis")
    assert resposta.headers["cache-control"] == "no-store"


def test_falha_no_meio_da_gravacao_nao_deixa_registro(mundo, monkeypatch):
    pedido = mundo.pedido(marcar_entregue=True)

    def falhar(*_, **__):
        raise ValueError(TELEFONE)

    monkeypatch.setattr(
        "raio_x.db.sqlite_exportacoes.ExportacoesSqlite.inserir_campo",
        falhar,
    )
    resposta = mundo.cliente.post(ROTA, json=pedido)

    assert codigo(resposta) == (500, "exportacoes_falharam")
    assert mundo.registros() == (0, 0)
    assert not any(mundo.entregues().values())
