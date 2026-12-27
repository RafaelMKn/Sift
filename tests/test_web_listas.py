"""Rotas de listas e bloqueios (#451). Só dados sintéticos, sem rede."""

import base64
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient

from raio_x.cli import ligar_listas
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.listas import ContatosDoAlvo
from raio_x.migracao_beta import WORKSPACE_BETA
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao
LISTAS, BLOQUEIOS = "/api/listas", "/api/bloqueios"
LISTA = LISTAS + "/lista-1"
TELEFONE, TELEFONE_GRAVADO = "(11) 5555-0101", "+551155550101"
EMAIL = "contato.sintetico@example.com"
AGORA = "2026-01-15T12:00:00+00:00"


@dataclass
class Situacao:
    estado: str


class Mundo:
    """Qualificação e contatos de mentira, no lugar dos que a `cli` ainda não liga."""

    def __init__(self) -> None:
        self.estados: dict[str, str] = {}
        self.contatos: dict[str, ContatosDoAlvo] = {}

    def ligar(self, _armazenamento):
        def vigente(_ws, alvo, _oferta):
            return Situacao(self.estados.get(alvo.id, "actionable"))

        def contatos(_ws, alvo):
            return None, self.contatos.get(alvo.id, ContatosDoAlvo())

        return vigente, contatos


def semear(saida, ws, *empresas):
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        for empresa in empresas:
            arm.empresas.inserir_company(ws, empresa, "Empresa Sintética", None, AGORA)


@pytest.fixture
def saida(tmp_path):
    pasta = tmp_path / "saida"
    semear(pasta, WORKSPACE_BETA, "e1", "e2", "e3", "e4", "e5")
    semear(pasta, "outro-ws", "de-fora")
    return pasta


@pytest.fixture
def mundo():
    return Mundo()


def cliente_de(saida, base) -> TestClient:
    return TestClient(criar_app(saida, dist=saida / "dist", listas=base))


@pytest.fixture
def cliente(saida, mundo):
    cliente = cliente_de(saida, ligar_listas(saida, qualificacao=mundo.ligar))
    criar(cliente)
    return cliente


def criar(cliente, list_id="lista-1", nome="Lista sintética"):
    return cliente.post(
        LISTAS, json={"list_id": list_id, "nome": nome, "oferta_id": "oferta-1"}
    )


def leads(*ids):
    return [{"alvo_tipo": "company", "alvo_id": i, "escopo": "geral"} for i in ids]


def incluir(cliente, *ids, lista=LISTA):
    return cliente.post(
        lista + "/leads", json={"motivo": "selecao", "leads": leads(*ids)}
    )


def retirar(cliente, *ids):
    return cliente.post(
        LISTA + "/retiradas", json={"motivo": "retirada_manual", "leads": leads(*ids)}
    )


def bloquear(cliente, tipo, valor):
    return cliente.post(
        BLOQUEIOS,
        json={"tipo": tipo, "valor": valor, "motivo": "pedido_do_contato"},
    )


def desfazer(cliente, bloqueio_id):
    return cliente.post(f"{BLOQUEIOS}/{bloqueio_id}/desfazer")


def acionaveis(cliente):
    return [
        x["alvo_id"] for x in cliente.get(LISTA + "/acionaveis").json()["acionaveis"]
    ]


def pesquisa(cliente):
    return [x["alvo_id"] for x in cliente.get(LISTA + "/pesquisa").json()["itens"]]


def historico(cliente):
    return cliente.get(LISTA + "/historico").json()["itens"]


def codigo(resposta):
    return resposta.status_code, resposta.json()["detail"]["codigo"]


@pytest.mark.parametrize("estado", ["pending", "ineligible", "blocked", "stale"])
def test_issue_451_so_actionable_aparece_nos_acionaveis(cliente, mundo, estado):
    mundo.estados["e2"] = estado
    assert incluir(cliente, "e1", "e2").status_code == 200
    assert acionaveis(cliente) == ["e1"]
    assert pesquisa(cliente) == ["e1", "e2"]


def test_issue_451_bloquear_tira_na_leitura_seguinte_e_desfazer_devolve(cliente, mundo):
    mundo.contatos["e1"] = ContatosDoAlvo(telefones=(TELEFONE,))
    incluir(cliente, "e1")
    assert acionaveis(cliente) == ["e1"]
    bloqueio = bloquear(cliente, "telefone", TELEFONE).json()
    assert acionaveis(cliente) == []
    assert pesquisa(cliente) == ["e1"]
    assert desfazer(cliente, bloqueio["bloqueio_id"]).json()["ativo"] is False
    assert acionaveis(cliente) == ["e1"]


def test_issue_451_retirar_nao_apaga_empresa_nem_historico(cliente, saida):
    incluir(cliente, "e1")
    assert retirar(cliente, "e1").json()["alterados"] == 1
    assert pesquisa(cliente) == []
    assert [(x["presente"], x["motivo"]) for x in historico(cliente)] == [
        (True, "selecao"),
        (False, "retirada_manual"),
    ]
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        total = arm.tx.execute(
            "SELECT count(*) FROM company WHERE company_id = 'e1'"
        ).fetchone()[0]
    assert total == 1


def test_issue_451_pedidos_simultaneos_nao_perdem_nem_duplicam(cliente):
    pedidos = [("e1", "e2"), ("e2", "e3")] * 4
    with ThreadPoolExecutor(max_workers=4) as turma:
        respostas = list(turma.map(lambda ids: incluir(cliente, *ids), pedidos))
    assert {r.status_code for r in respostas} == {200}
    assert sum(r.json()["alterados"] for r in respostas) == 3
    assert pesquisa(cliente) == ["e1", "e2", "e3"]
    assert len(historico(cliente)) == 3


def test_issue_451_repetir_o_pedido_nao_cria_evento(cliente):
    assert incluir(cliente, "e1", "e1").json()["alterados"] == 1
    assert incluir(cliente, "e1").json()["alterados"] == 0
    assert len(historico(cliente)) == 1
    retirar(cliente, "e1")
    assert retirar(cliente, "e1").json()["alterados"] == 0
    assert len(historico(cliente)) == 2


@pytest.mark.parametrize("invalido", ["nao-existe", "de-fora"])
def test_issue_451_um_lead_invalido_nao_deixa_gravar_nenhum(cliente, invalido):
    assert codigo(incluir(cliente, "e1", invalido, "e2")) == (404, "lead_inexistente")
    assert pesquisa(cliente) == []
    assert historico(cliente) == []


def test_issue_451_retirada_e_entrega_tambem_sao_tudo_ou_nada(cliente):
    incluir(cliente, "e1")
    assert codigo(retirar(cliente, "e1", "e2")) == (404, "vinculo_ausente")
    assert pesquisa(cliente) == ["e1"]
    pedido = {"leads": leads("e1", "e2")}
    assert codigo(cliente.post(LISTA + "/entregas", json=pedido)) == (
        404,
        "vinculo_ausente",
    )
    assert cliente.get(LISTA + "/pesquisa").json()["itens"][0]["ja_entregue"] is False


def test_issue_451_entrega_fica_marcada_e_repetir_guarda_a_primeira(cliente):
    incluir(cliente, "e1", "e2")
    pedido = {"leads": leads("e1")}
    primeira = cliente.post(LISTA + "/entregas", json=pedido).json()
    assert cliente.post(LISTA + "/entregas", json=pedido).json() == primeira
    marcas = cliente.get(LISTA + "/acionaveis").json()["acionaveis"]
    assert [x["ja_entregue"] for x in marcas] == [True, False]


def paginas(cliente, rota, campo="itens", entre=None):
    """Percorre as páginas de um em um; `entre` cria um item depois da primeira."""
    vistos, depois = [], None
    for numero in range(20):
        parametros = {"limite": 1} | ({"depois": depois} if depois else {})
        corpo = cliente.get(rota, params=parametros).json()
        assert len(corpo[campo]) <= 1
        vistos += corpo[campo]
        depois = corpo["proxima"]
        if numero == 0 and entre:
            entre()
        if depois is None:
            return vistos
    raise AssertionError("as páginas não acabam")


def test_issue_451_listas_paginam_sem_repetir_nem_pular(cliente):
    criar(cliente, "lista-2")
    vistos = paginas(cliente, LISTAS, entre=lambda: criar(cliente, "lista-3"))
    assert [x["list_id"] for x in vistos] == ["lista-1", "lista-2", "lista-3"]


def test_issue_451_leads_da_lista_paginam(cliente):
    incluir(cliente, "e2", "e3")
    vistos = paginas(
        cliente, LISTA + "/pesquisa", entre=lambda: incluir(cliente, "e1", "e4")
    )
    # `e1` entrou antes do ponto já lido: não repete nada e não desloca o resto.
    assert [x["alvo_id"] for x in vistos] == ["e2", "e3", "e4"]


def test_issue_481_lista_que_muda_entre_paginas_recusa_o_cursor_dos_acionaveis(cliente):
    incluir(cliente, "e2", "e3")
    rota = LISTA + "/acionaveis"
    cursor = cliente.get(rota, params={"limite": 1}).json()["proxima"]
    incluir(cliente, "e1")

    resposta = cliente.get(rota, params={"limite": 1, "depois": cursor})

    assert codigo(resposta) == (409, "cursor_desatualizado")


def test_issue_451_historico_da_lista_pagina(cliente):
    incluir(cliente, "e1", "e2")
    vistos = paginas(
        cliente, LISTA + "/historico", entre=lambda: retirar(cliente, "e1")
    )
    assert [(x["alvo_id"], x["presente"]) for x in vistos] == [
        ("e1", True),
        ("e2", True),
        ("e1", False),
    ]


def test_issue_451_bloqueios_paginam(cliente):
    for empresa in ("e1", "e2"):
        bloquear(cliente, "company", empresa)
    vistos = paginas(
        cliente, BLOQUEIOS, entre=lambda: bloquear(cliente, "company", "e3")
    )
    assert [x["valor"] for x in vistos] == ["e1", "e2", "e3"]


@pytest.mark.parametrize("limite", [0, 501, "x"])
def test_issue_451_limite_fora_da_faixa_e_recusado(cliente, limite):
    assert codigo(cliente.get(LISTAS, params={"limite": limite})) == (
        422,
        "pedido_invalido",
    )
    assert cliente.get(LISTAS, params={"limite": 500}).status_code == 200


def test_issue_451_cursor_de_outra_leitura_e_recusado(cliente):
    incluir(cliente, "e1", "e2")
    criar(cliente, "lista-2")
    cursor = cliente.get(LISTA + "/pesquisa", params={"limite": 1}).json()["proxima"]
    for rota in (LISTAS, BLOQUEIOS, LISTA + "/historico", LISTAS + "/lista-2/pesquisa"):
        resposta = cliente.get(rota, params={"depois": cursor})
        assert codigo(resposta) == (422, "cursor_invalido"), rota
    for texto in ("lixo", "W10", "é"):
        resposta = cliente.get(LISTAS, params={"depois": texto})
        assert codigo(resposta) == (422, "cursor_invalido"), texto


@pytest.mark.parametrize(
    "chave",
    [["outro", "e1", "geral"], ["company", " ", "geral"], ["company", "e1", "x" * 201]],
)
def test_issue_451_cursor_montado_a_mao_e_recusado(cliente, chave):
    texto = json.dumps(["acionaveis:lista-1", *chave])
    cursor = base64.urlsafe_b64encode(texto.encode()).decode()
    resposta = cliente.get(LISTA + "/acionaveis", params={"depois": cursor})
    assert codigo(resposta) == (422, "cursor_invalido")


@pytest.mark.parametrize(
    ("tipo", "valor", "gravado", "mascarado"),
    [
        ("telefone", TELEFONE, TELEFONE_GRAVADO, "***01"),
        ("email", EMAIL, EMAIL, "***@example.com"),
    ],
)
def test_issue_451_contato_bloqueado_nao_sai_em_resposta_nem_log(
    cliente, mundo, caplog, tipo, valor, gravado, mascarado
):
    caplog.set_level(logging.DEBUG)
    incluir(cliente, "e1")
    criado = bloquear(cliente, tipo, valor)
    assert criado.json()["valor"] == mascarado
    respostas = [
        criado,
        bloquear(cliente, tipo, valor),
        cliente.get(BLOQUEIOS),
        cliente.get(LISTA + "/acionaveis"),
        desfazer(cliente, criado.json()["bloqueio_id"]),
        cliente.post(BLOQUEIOS, json={"tipo": tipo, "valor": valor}),
        cliente.post(
            BLOQUEIOS,
            json={"tipo": tipo, "valor": valor, "motivo": "reclamacao", "autor": "x"},
        ),
    ]
    for resposta in respostas:
        assert valor not in resposta.text
        assert gravado not in resposta.text
    assert valor not in caplog.text
    assert gravado not in caplog.text


@pytest.mark.parametrize("tipo", ["telefone", "email", "dominio"])
def test_issue_451_contato_invalido_e_recusado_sem_repetir_o_valor(cliente, tipo):
    resposta = bloquear(cliente, tipo, "555-marcador-sintetico@@")
    assert codigo(resposta) == (422, tipo + "_invalido")
    assert "marcador" not in resposta.text
    assert cliente.get(BLOQUEIOS).json()["itens"] == []


def test_issue_451_dominio_sai_inteiro(cliente):
    assert bloquear(cliente, "dominio", "www.example.com").json()["valor"] == (
        "example.com"
    )
    assert cliente.get(BLOQUEIOS).json()["itens"][0]["valor"] == "example.com"


def test_issue_451_contato_que_nao_da_para_conferir_sai_sem_o_valor(cliente, mundo):
    mundo.contatos["e1"] = ContatosDoAlvo(telefones=("555-marcador",))
    incluir(cliente, "e1")
    resposta = cliente.get(LISTA + "/acionaveis")
    assert [x["alvo_id"] for x in resposta.json()["nao_conferidos"]] == ["e1"]
    assert "marcador" not in resposta.text


def test_issue_451_autor_e_do_sistema_e_o_do_corpo_e_recusado(cliente):
    bloqueio = bloquear(cliente, "company", "e1").json()
    assert bloqueio["criado_por"] == "sift-web"
    rota = f"{BLOQUEIOS}/{bloqueio['bloqueio_id']}/desfazer"
    assert codigo(cliente.post(rota, json={"autor": "x"})) == (422, "pedido_invalido")
    assert cliente.get(BLOQUEIOS).json()["itens"][0]["ativo"] is True
    assert cliente.post(rota, json={}).json()["desfeito_por"] == "sift-web"


def test_issue_451_outro_workspace_responde_como_inexistente(cliente, saida, mundo):
    incluir(cliente, "e1")
    bloqueio = bloquear(cliente, "company", "e2").json()["bloqueio_id"]
    outro = cliente_de(saida, ligar_listas(saida, "outro-ws", qualificacao=mundo.ligar))
    nada = (404, "lista_inexistente")
    for rota in ("", "/pesquisa", "/acionaveis", "/historico"):
        assert codigo(outro.get(LISTA + rota)) == nada, rota
    assert codigo(incluir(outro, "de-fora")) == nada
    assert codigo(retirar(outro, "de-fora")) == nada
    assert codigo(outro.post(LISTA + "/entregas", json={"leads": leads("e1")})) == nada
    assert codigo(desfazer(outro, bloqueio)) == (404, "bloqueio_inexistente")
    assert codigo(bloquear(outro, "company", "e1")) == (404, "lead_inexistente")
    assert outro.get(LISTAS).json()["itens"] == []
    assert outro.get(BLOQUEIOS).json()["itens"] == []


def test_issue_451_sem_qualificacao_ligada_os_acionaveis_avisam(saida):
    cliente = cliente_de(saida, ligar_listas(saida))
    criar(cliente)
    incluir(cliente, "e1")
    assert codigo(cliente.get(LISTA + "/acionaveis")) == (
        503,
        "qualificacao_indisponivel",
    )
    assert pesquisa(cliente) == ["e1"]


def test_issue_451_sem_banco_ligado_as_rotas_avisam(tmp_path):
    cliente = TestClient(criar_app(tmp_path, dist=tmp_path / "dist"))
    for rota in (LISTAS, BLOQUEIOS):
        assert codigo(cliente.get(rota)) == (503, "listas_indisponiveis")


def test_issue_451_criar_de_novo_nao_duplica_e_outro_conteudo_e_recusado(cliente):
    assert criar(cliente).json()["criada"] is False
    assert codigo(criar(cliente, nome="Outro nome")) == (409, "lista_ja_existe")
    assert cliente.get(LISTA).json()["nome"] == "Lista sintética"
    sem_id = cliente.post(LISTAS, json={"nome": "Nova", "oferta_id": "oferta-1"})
    assert sem_id.json()["criada"] is True
    assert len(cliente.get(LISTAS).json()["itens"]) == 2


@pytest.mark.parametrize(
    "pedido",
    [
        {"motivo": "selecao", "leads": []},
        {"motivo": "selecao", "leads": leads(*["e1"] * 501)},
        {"motivo": "selecao"},
        {"motivo": "selecao", "leads": leads("e1"), "autor": "x"},
    ],
)
def test_issue_451_pedido_vazio_grande_ou_com_campo_a_mais(cliente, pedido):
    assert codigo(cliente.post(LISTA + "/leads", json=pedido)) == (
        422,
        "pedido_invalido",
    )
    assert pesquisa(cliente) == []


@pytest.mark.parametrize("motivo", ["retirada_manual", "correcao"])
def test_issue_451_motivo_de_saida_nao_serve_para_incluir(cliente, motivo):
    pedido = {"motivo": motivo, "leads": leads("e1")}
    assert codigo(cliente.post(LISTA + "/leads", json=pedido)) == (
        422,
        "entrada_invalida",
    )
