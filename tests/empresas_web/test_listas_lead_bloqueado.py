"""O Lead diz se está bloqueado e a entrega de bloqueado é recusada (#468). Só dados sintéticos."""

import logging
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import replace

import pytest
from base_sintetica import AGORA, OUTRO_WS, Base, company
from base_sintetica import unidade as alvo_unidade
from fastapi.testclient import TestClient

from raio_x import cli
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_listas import ListasSqlite
from raio_x.erros import ErroPersistencia
from raio_x.listas import ContatosDoAlvo
from raio_x.web import empresas as rotas
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao

LISTAS, BLOQUEIOS = "/api/listas", "/api/bloqueios"
LISTA = LISTAS + "/lista-1"
# Fictícios: o prefixo 555 não é distribuído.
TELEFONE, EMAIL = "(11) 5555-0468", "contato.sintetico@example.com"
DOMINIO = "example.com"


def leva_o_telefone(texto: str, telefone: str) -> bool:
    """Procura o telefone inteiro, só pelos dígitos: um id com "5555" não é telefone."""
    return re.sub(r"\D", "", telefone) in re.sub(r"\D", "", texto)


class Situacao:
    estado = "actionable"


class Mundo:
    """Qualificação e contatos de mentira."""

    def __init__(self) -> None:
        self.donas: dict[str, str] = {}
        self.contatos: dict[str, ContatosDoAlvo] = {}
        self.ao_conferir = lambda: None

    def ligar(self, _armazenamento):
        def contatos(_ws, alvo):
            self.ao_conferir()
            return self.donas.get(alvo.id), self.contatos.get(alvo.id, ContatosDoAlvo())

        return lambda *_: Situacao(), contatos


@pytest.fixture
def mundo():
    return Mundo()


def cliente_de(tmp_path, mundo, workspace="beta"):
    ligadas = cli.ligar_listas(tmp_path / "saida", workspace, qualificacao=mundo.ligar)
    return TestClient(
        criar_app(
            tmp_path / "saida",
            dist=tmp_path / "sem-dist",
            empresas=cli.ligar_empresas(tmp_path / "saida"),
            listas=replace(ligadas, agora=lambda: AGORA),
        )
    )


def criar_lista(cliente, list_id="lista-1", oferta_id="oferta-1"):
    pedido = {"list_id": list_id, "nome": "Lista sintética", "oferta_id": oferta_id}
    return cliente.post(LISTAS, json=pedido)


@pytest.fixture
def cliente(tmp_path, mundo, monkeypatch):
    monkeypatch.setattr(rotas, "_agora", lambda: AGORA)
    with cliente_de(tmp_path, mundo) as c:
        assert criar_lista(c).status_code == 200
        yield c


def lead(alvo, escopo="geral"):
    return {"alvo_tipo": alvo.tipo, "alvo_id": alvo.id, "escopo": escopo}


def incluir(cliente, *alvos):
    pedido = {"motivo": "selecao", "leads": [lead(a) for a in alvos]}
    assert cliente.post(LISTA + "/leads", json=pedido).status_code == 200


def entregar(cliente, *alvos):
    return cliente.post(LISTA + "/entregas", json={"leads": [lead(a) for a in alvos]})


def pedir_bloqueio(cliente, tipo, valor):
    pedido = {"tipo": tipo, "valor": valor, "motivo": "pedido_do_contato"}
    return cliente.post(BLOQUEIOS, json=pedido)


def bloquear(cliente, tipo, valor):
    resposta = pedir_bloqueio(cliente, tipo, valor)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()["bloqueio_id"]


def pesquisa(cliente):
    resposta = cliente.get(LISTA + "/pesquisa")
    assert resposta.status_code == 200, resposta.text
    return {x["alvo_id"]: x for x in resposta.json()["itens"]}


def bloqueados(cliente):
    return {id_: x["bloqueado"] for id_, x in pesquisa(cliente).items()}


def recusado(alvo, motivo="bloqueio_ativo"):
    return lead(alvo) | {"motivo_do_bloqueio": motivo}


def entregues(cliente):
    return {id_ for id_, x in pesquisa(cliente).items() if x["ja_entregue"]}


@pytest.fixture
def leads(base, cliente, mundo):
    """Uma empresa bloqueável, uma unidade dela e uma empresa sem nada."""
    dona = base.empresa("Dona Exemplo")
    unidade = base.unidade(dona)
    livre = base.empresa("Livre Exemplo")
    mundo.donas[unidade] = dona
    alvos = company(dona), alvo_unidade(unidade), company(livre)
    incluir(cliente, *alvos)
    return alvos


@pytest.mark.parametrize(
    "tipo", ["company", "establishment", "telefone", "email", "dominio"]
)
def test_issue_468_cada_tipo_de_bloqueio_marca_e_recusa(cliente, mundo, leads, tipo):
    empresa, unidade, livre = leads
    alvo = unidade if tipo == "establishment" else empresa
    mundo.contatos[alvo.id] = ContatosDoAlvo(
        telefones=(TELEFONE,), emails=(EMAIL,), dominios=(DOMINIO,)
    )
    valor = {"telefone": TELEFONE, "email": EMAIL, "dominio": DOMINIO}.get(
        tipo, alvo.id
    )
    bloquear(cliente, tipo, valor)

    assert pesquisa(cliente)[alvo.id]["bloqueado"] is True
    assert pesquisa(cliente)[livre.id]["bloqueado"] is False
    resposta = entregar(cliente, alvo)
    assert resposta.status_code == 409
    assert resposta.json()["detail"]["codigo"] == "lead_bloqueado"
    assert resposta.json()["detail"]["leads"] == [recusado(alvo)]
    assert entregues(cliente) == set()


def test_issue_468_pedido_com_varios_recusa_inteiro_e_diz_quais(cliente, leads):
    empresa, unidade, livre = leads
    bloquear(cliente, "company", empresa.id)

    resposta = entregar(cliente, livre, empresa, unidade, empresa)

    assert resposta.status_code == 409
    assert resposta.json()["detail"]["leads"] == [recusado(empresa), recusado(unidade)]
    assert entregues(cliente) == set()


def test_issue_468_sem_bloqueio_entrega_e_desfazer_libera(cliente, leads):
    empresa, _, livre = leads
    assert entregar(cliente, livre).status_code == 200
    bloqueio = bloquear(cliente, "company", empresa.id)
    assert entregar(cliente, empresa).status_code == 409
    assert cliente.post(f"{BLOQUEIOS}/{bloqueio}/desfazer").status_code == 200

    assert entregar(cliente, empresa).status_code == 200
    assert entregues(cliente) == {empresa.id, livre.id}


def test_issue_468_entrega_anterior_ao_bloqueio_fica_e_repetir_devolve(cliente, leads):
    empresa, _, _ = leads
    primeira = entregar(cliente, empresa).json()
    bloquear(cliente, "company", empresa.id)

    assert entregar(cliente, empresa).json() == primeira
    assert pesquisa(cliente)[empresa.id]["ja_entregue"] is True


def test_issue_468_bloqueio_de_outro_workspace_nao_influencia(
    tmp_path, cliente, mundo, leads
):
    empresa, _, _ = leads
    mundo.contatos[empresa.id] = ContatosDoAlvo(telefones=(TELEFONE,))
    with Base(tmp_path / "saida", ws=OUTRO_WS):
        pass
    with cliente_de(tmp_path, mundo, OUTRO_WS) as outro:
        bloquear(outro, "telefone", TELEFONE)

    assert not any(bloqueados(cliente).values())
    assert entregar(cliente, empresa).status_code == 200


def test_issue_468_contato_que_nao_da_para_conferir_conta_como_bloqueado(
    cliente, mundo, leads
):
    empresa, _, _ = leads
    mundo.contatos[empresa.id] = ContatosDoAlvo(telefones=("555-marcador",))

    item = pesquisa(cliente)[empresa.id]
    assert item["bloqueado"] is True
    assert item["motivo_do_bloqueio"] == "contato_nao_conferido"
    resposta = entregar(cliente, empresa)
    assert resposta.status_code == 409
    assert resposta.json()["detail"]["leads"] == [
        recusado(empresa, "contato_nao_conferido")
    ]
    assert "marcador" not in resposta.text


def test_issue_468_bloqueio_que_chega_depois_da_leitura_e_respeitado(
    tmp_path, cliente, mundo, leads
):
    empresa, _, _ = leads
    assert not pesquisa(cliente)[empresa.id]["bloqueado"]
    with cliente_de(tmp_path, mundo) as outro:
        bloquear(outro, "company", empresa.id)

    assert entregar(cliente, empresa).status_code == 409


def test_issue_468_ninguem_bloqueia_entre_a_conferencia_e_a_gravacao(
    tmp_path, cliente, mundo, leads
):
    empresa, _, _ = leads
    with ArmazenamentoSqlite.abrir(tmp_path / "saida" / "banco") as arm:
        arquivo = arm.tx.execute("PRAGMA database_list").fetchone()[2]
    tentativas: list[str] = []

    def outra_conexao_tenta_escrever():
        outra = sqlite3.connect(arquivo, timeout=0, isolation_level=None)
        try:
            outra.execute("BEGIN IMMEDIATE")
            tentativas.append("entrou")
        except sqlite3.OperationalError:
            tentativas.append("esperou")
        finally:
            outra.close()

    mundo.ao_conferir = outra_conexao_tenta_escrever

    assert entregar(cliente, empresa).status_code == 200
    assert tentativas == ["esperou"]


def test_issue_468_bloqueios_nao_sao_lidos_por_lead(cliente, leads, monkeypatch):
    bloquear(cliente, "company", leads[0].id)
    leituras = []
    original = ListasSqlite.listar_bloqueios

    def contando(*args, **outros):
        leituras.append(1)
        return original(*args, **outros)

    monkeypatch.setattr(ListasSqlite, "listar_bloqueios", contando)

    # Duas leituras por página, qualquer que seja o número de Leads: a marca de bloqueado
    # e o nome da empresa (#463).
    assert len(pesquisa(cliente)) == 3 and len(leituras) == 2
    leituras.clear()
    assert entregar(cliente, *leads).status_code == 409
    assert len(leituras) == 1


def test_issue_468_resposta_e_log_nao_trazem_contato(cliente, mundo, leads, caplog):
    empresa, _, _ = leads
    mundo.contatos[empresa.id] = ContatosDoAlvo(telefones=(TELEFONE,), emails=(EMAIL,))
    bloquear(cliente, "telefone", TELEFONE)

    with caplog.at_level(logging.DEBUG):
        textos = [
            entregar(cliente, empresa).text,
            cliente.get(LISTA + "/pesquisa").text,
            caplog.text,
        ]

    for texto in textos:
        assert not leva_o_telefone(texto, TELEFONE) and "sintetico@" not in texto


def test_issue_553_o_telefone_e_procurado_inteiro_nao_um_pedaco():
    com_id = '{"id": "lead-7f5555c2", "telefone": "(11) 4000-0468"}'
    assert not leva_o_telefone(com_id, TELEFONE)
    for formato in (TELEFONE, "1155550468", "+55 11 5555-0468"):
        assert leva_o_telefone(f'{{"contato": "{formato}"}}', TELEFONE)


@contextmanager
def empresa_ilegivel(monkeypatch):
    def falhar(*_args, **_outros):
        raise ErroPersistencia("falha sintética")

    with monkeypatch.context() as m:
        m.setattr(ListasSqlite, "ler_empresas_dos_alvos", falhar)
        yield


@pytest.mark.parametrize("tipo", ["company", "establishment"])
def test_issue_468_falha_ao_ler_a_empresa_nao_deixa_bloquear(
    cliente, monkeypatch, leads, tipo
):
    alvo = leads[0] if tipo == "company" else leads[1]
    with empresa_ilegivel(monkeypatch):
        assert pedir_bloqueio(cliente, tipo, alvo.id).status_code == 500

    assert cliente.get(BLOQUEIOS).json()["itens"] == []


def test_issue_468_falha_ao_ler_a_empresa_nao_desfaz(cliente, monkeypatch, leads):
    bloqueio = bloquear(cliente, "company", leads[0].id)
    with empresa_ilegivel(monkeypatch):
        resposta = cliente.post(f"{BLOQUEIOS}/{bloqueio}/desfazer")
        assert resposta.status_code == 500

    assert [x["ativo"] for x in cliente.get(BLOQUEIOS).json()["itens"]] == [True]


@pytest.mark.parametrize("campo", ["oferta_id", "escopo"])
def test_issue_468_caractere_nulo_e_recusado(cliente, leads, campo):
    if campo == "oferta_id":
        resposta = criar_lista(cliente, "lista-2", "oferta\x00oculta")
    else:
        pedido = {"motivo": "selecao", "leads": [lead(leads[0], "g\x00oculto")]}
        resposta = cliente.post(LISTA + "/leads", json=pedido)

    assert resposta.status_code == 422
    assert resposta.json()["detail"]["codigo"] == "pedido_invalido"
    assert "ocult" not in resposta.text
