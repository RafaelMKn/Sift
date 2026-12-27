"""Cada Lead e cada bloqueio de empresa ou unidade diz de quem é (#461). Só dados sintéticos."""

import logging
from argparse import Namespace
from contextlib import contextmanager
from dataclasses import dataclass, replace

import pytest
from base_sintetica import AGORA, CNPJ_FILIAL, CNPJ_MATRIZ, OUTRO_WS, Base, company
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
CADASTRO = "Dados abertos RFB/CNPJ"
FECHADA = "Busca web"
CAMPOS = ("company_id", "nome", "municipio", "uf")
# Fictícios: o prefixo 555 não é distribuído.
TELEFONE = "(11) 5555-0461"


@dataclass
class Situacao:
    estado: str = "actionable"


class Mundo:
    """Qualificação e contatos de mentira: todos acionáveis."""

    def __init__(self) -> None:
        self.donas: dict[str, str] = {}
        self.sem_conferir: set[str] = set()

    def ligar(self, _armazenamento):
        def contatos(_ws, alvo):
            ruins = ("555-marcador",) if alvo.id in self.sem_conferir else ()
            return self.donas.get(alvo.id), ContatosDoAlvo(telefones=ruins)

        return lambda *_: Situacao(), contatos


@pytest.fixture
def mundo():
    return Mundo()


def app_das_listas(tmp_path, mundo, **outros):
    ligadas = cli.ligar_listas(tmp_path / "saida", qualificacao=mundo.ligar)
    return criar_app(
        tmp_path / "saida",
        dist=tmp_path / "sem-dist",
        empresas=cli.ligar_empresas(tmp_path / "saida"),
        listas=replace(ligadas, agora=lambda: AGORA),
        **outros,
    )


@pytest.fixture
def cliente(tmp_path, mundo, monkeypatch):
    monkeypatch.setattr(rotas, "_agora", lambda: AGORA)
    with TestClient(app_das_listas(tmp_path, mundo)) as c:
        criar_lista(c)
        yield c


def criar_lista(cliente, nome="Lista sintética", list_id="lista-1"):
    return cliente.post(
        LISTAS, json={"list_id": list_id, "nome": nome, "oferta_id": "oferta-1"}
    )


def lead(alvo):
    return {"alvo_tipo": alvo.tipo, "alvo_id": alvo.id, "escopo": "geral"}


def incluir(cliente, *alvos):
    pedido = {"motivo": "selecao", "leads": [lead(a) for a in alvos]}
    resposta = cliente.post(LISTA + "/leads", json=pedido)
    assert resposta.status_code == 200, resposta.text


def por_alvo(itens):
    return {x["alvo_id"]: x["empresa"] for x in itens}


def ler(cliente, caminho, chave="itens"):
    resposta = cliente.get(f"{LISTA}/{caminho}")
    assert resposta.status_code == 200, resposta.text
    return por_alvo(resposta.json()[chave])


def bloquear(cliente, tipo, valor):
    pedido = {"tipo": tipo, "valor": valor, "motivo": "pedido_do_contato"}
    resposta = cliente.post(BLOQUEIOS, json=pedido)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def duas_unidades(base):
    """Uma empresa e duas unidades em municípios diferentes."""
    dona = base.empresa("Dona Exemplo")
    norte = base.unidade(dona, cnpj_completo=CNPJ_MATRIZ)
    sul = base.unidade(dona, cnpj_completo=CNPJ_FILIAL)
    for id_, municipio, uf in (
        (norte, "Marcador Norte", "SC"),
        (sul, "Marcador Sul", "PR"),
    ):
        base.ler(
            alvo_unidade(id_),
            "rfb",
            politica=CADASTRO,
            municipio_nome=municipio,
            uf=uf,
        )
    return dona, norte, sul


def valores(campo):
    return [x["valor"] for x in campo["leituras"]]


def da_tela_de_empresas(cliente, company_id):
    """O que `/api/empresas` mostra: da empresa e de cada unidade, só os campos do Lead."""
    detalhe = cliente.get(f"/api/empresas/{company_id}").json()
    esperado = {company_id: {k: detalhe[k] for k in CAMPOS}}
    for u in detalhe["unidades"]:
        esperado[u["establishment_id"]] = {
            "company_id": company_id,
            "nome": detalhe["nome"],
            "municipio": u["municipio"],
            "uf": u["uf"],
        }
    return esperado


def test_issue_461_empresa_e_unidade_saem_com_a_dona_nas_quatro_leituras(
    base, cliente, mundo
):
    dona, norte, sul = duas_unidades(base)
    mundo.donas = {norte: dona, sul: dona}
    incluir(cliente, company(dona), alvo_unidade(norte), alvo_unidade(sul))
    esperado = da_tela_de_empresas(cliente, dona)

    assert ler(cliente, "pesquisa") == esperado
    assert ler(cliente, "historico") == esperado
    assert ler(cliente, "acionaveis", "acionaveis") == esperado
    mundo.sem_conferir = set(esperado)
    assert ler(cliente, "acionaveis", "nao_conferidos") == esperado

    assert {x["nome"]["valor"] for x in esperado.values()} == {"Dona Exemplo"}
    assert valores(esperado[norte]["municipio"]) == ["Marcador Norte"]
    assert valores(esperado[sul]["municipio"]) == ["Marcador Sul"]
    assert valores(esperado[sul]["uf"]) == ["PR"]


def test_issue_461_unidade_sem_leitura_nao_herda_o_municipio_da_empresa(base, cliente):
    dona = base.empresa("Dona Exemplo")
    vazia = base.unidade(dona)
    base.ler(company(dona), "rfb", politica=CADASTRO, municipio_nome="Marcador Norte")
    incluir(cliente, alvo_unidade(vazia))

    empresa = ler(cliente, "pesquisa")[vazia]
    assert empresa["municipio"] == {"estado": "ausente", "leituras": []}


@pytest.mark.parametrize(
    ("politica", "estado"),
    [
        (CADASTRO, "presente"),
        (FECHADA, "restrito"),
        ("politica-que-ninguem-conhece", "restrito"),
    ],
)
def test_issue_461_fonte_restrita_sai_como_na_tela_de_empresas(
    base, cliente, politica, estado
):
    dona = base.empresa("Dona Exemplo")
    filial = base.unidade(dona)
    for alvo in (company(dona), alvo_unidade(filial)):
        base.ler(alvo, "osm", politica=politica, municipio_nome="Marcador Sul", uf="SC")
    incluir(cliente, company(dona), alvo_unidade(filial))
    bloquear(cliente, "company", dona)

    esperado = da_tela_de_empresas(cliente, dona)
    assert ler(cliente, "pesquisa") == esperado
    assert esperado[dona]["municipio"]["estado"] == estado
    assert esperado[filial]["municipio"]["estado"] == estado
    for caminho in (LISTA + "/pesquisa", LISTA + "/historico", BLOQUEIOS):
        assert ("Marcador Sul" in cliente.get(caminho).text) is (estado == "presente")


def test_issue_461_bloqueio_diz_a_empresa_so_para_empresa_e_unidade(base, cliente):
    dona, norte, _sul = duas_unidades(base)
    esperado = da_tela_de_empresas(cliente, dona)
    criados = {
        "company": bloquear(cliente, "company", dona),
        "establishment": bloquear(cliente, "establishment", norte),
        "dominio": bloquear(cliente, "dominio", "example.com"),
        "telefone": bloquear(cliente, "telefone", TELEFONE),
        "email": bloquear(cliente, "email", "contato.sintetico@example.com"),
    }
    donos = {"company": esperado[dona], "establishment": esperado[norte]}

    itens = cliente.get(BLOQUEIOS).json()["itens"]
    assert {x["tipo"]: x["empresa"] for x in itens} == {
        t: donos.get(t) for t in criados
    }
    for tipo, bloqueio in criados.items():
        assert bloqueio["empresa"] == donos.get(tipo)
        desfeito = cliente.post(f"{BLOQUEIOS}/{bloqueio['bloqueio_id']}/desfazer")
        assert desfeito.json()["empresa"] == donos.get(tipo)


def test_issue_461_nada_vem_de_outro_workspace(tmp_path, base, cliente):
    mesmo = "mesmo-id"
    base.empresa("Daqui Exemplo", id_=mesmo)
    with Base(tmp_path / "saida", ws=OUTRO_WS) as outra:
        outra.empresa("Alheia Exemplo", id_=mesmo)
        outra.ler(company(mesmo), "rfb", politica=CADASTRO, municipio_nome="Alheio")
        unidade_alheia = outra.unidade(mesmo)
    incluir(cliente, company(mesmo))
    bloquear(cliente, "company", mesmo)

    for caminho in (LISTA + "/pesquisa", LISTA + "/historico", BLOQUEIOS):
        texto = cliente.get(caminho).text
        assert "Daqui Exemplo" in texto
        assert "Alheia" not in texto and "Alheio" not in texto
    with ArmazenamentoSqlite.abrir(tmp_path / "saida" / "banco") as arm:
        linhas = arm.listas.ler_empresas_dos_alvos(
            "beta", [("establishment", unidade_alheia)], ["uf"], lambda _: False
        )
    assert linhas["companies"] == [] and linhas["leituras"] == []


@pytest.mark.parametrize(
    ("caminho", "chave"),
    [
        ("pesquisa", "itens"),
        ("historico", "itens"),
        ("acionaveis", "acionaveis"),
        ("bloqueios", "itens"),
    ],
)
def test_issue_461_consultas_nao_crescem_com_os_leads_da_pagina(
    tmp_path, base, cliente, mundo, monkeypatch, caminho, chave
):
    url = BLOQUEIOS if caminho == "bloqueios" else f"{LISTA}/{caminho}"
    alvos = []
    for n in range(50):
        dona = base.empresa(f"Exemplo {n:03d}")
        unidade = base.unidade(dona)
        mundo.donas[unidade] = dona
        alvos += [company(dona), alvo_unidade(unidade)]
    consultas: list[str] = []
    abrir = ArmazenamentoSqlite.abrir

    @contextmanager
    def contando(pasta):
        with abrir(pasta) as armazenamento:
            armazenamento.tx.set_trace_callback(consultas.append)
            yield armazenamento

    def medir(quantos):
        with monkeypatch.context() as m:
            m.setattr(ArmazenamentoSqlite, "abrir", contando)
            consultas.clear()
            resposta = cliente.get(url, params={"limite": 100})
        assert len(resposta.json()[chave]) == quantos
        assert all(x["empresa"] for x in resposta.json()[chave])
        return len(consultas)

    def povoar(novos):
        incluir(cliente, *novos)
        if caminho == "bloqueios":
            for alvo in novos:
                bloquear(cliente, alvo.tipo, alvo.id)

    povoar(alvos[:2])
    com_dois = medir(2)
    povoar(alvos[2:])
    assert medir(100) == com_dois > 0


@pytest.mark.parametrize(
    ("metodo", "caminho", "quebrado"),
    [
        ("get", LISTA + "/pesquisa", "listar_presentes"),
        ("get", LISTA + "/pesquisa", "ler_empresas_dos_alvos"),
        ("post", BLOQUEIOS, "inserir_bloqueio"),
    ],
)
def test_issue_461_a_causa_do_500_vai_para_o_log_sem_o_valor(
    base, cliente, monkeypatch, caplog, metodo, caminho, quebrado
):
    incluir(cliente, company(base.empresa("Dona Exemplo")))

    def falhar(*_args, **_outros):
        try:
            raise ValueError("Marcador Secreto " + TELEFONE)
        except ValueError as causa:
            raise ErroPersistencia("Marcador Secreto") from causa

    monkeypatch.setattr(ListasSqlite, quebrado, falhar)
    corpo = {"tipo": "telefone", "valor": TELEFONE, "motivo": "pedido_do_contato"}
    with caplog.at_level(logging.ERROR, logger="sift.listas"):
        resposta = (
            cliente.post(caminho, json=corpo)
            if metodo == "post"
            else cliente.get(caminho)
        )

    assert resposta.status_code == 500
    assert resposta.json()["detail"]["codigo"] == "listas_falharam"
    assert "ErroPersistencia <- ValueError" in caplog.text
    assert "falhar" in caplog.text
    for valor in ("Marcador", "5555", "pedido_do_contato"):
        assert valor not in caplog.text


def test_issue_461_nome_com_caractere_nulo_e_recusado(cliente):
    resposta = criar_lista(cliente, nome="Marcador\x00oculto", list_id="lista-2")
    assert resposta.status_code == 422
    assert resposta.json()["detail"]["codigo"] == "pedido_invalido"
    assert "Marcador" not in resposta.text
    assert cliente.get(LISTAS + "/lista-2").status_code == 404


def test_issue_461_nome_com_acento_continua_aceito(cliente):
    nome = "Prospecção São João ção"
    assert criar_lista(cliente, nome=nome, list_id="lista-2").json()["nome"] == nome


@pytest.mark.parametrize("com_catalogo", [False, True])
def test_issue_461_raio_x_web_liga_as_listas(tmp_path, base, com_catalogo):
    dona = base.empresa("Dona Exemplo")
    catalogo = str(tmp_path / "catalogo") if com_catalogo else None
    a = Namespace(saida=tmp_path / "saida", host="127.0.0.1", catalogo=catalogo)
    with TestClient(cli._app_da_web(a, None)) as c:
        assert criar_lista(c).status_code == 200
        incluir(c, company(dona))
        assert ler(c, "pesquisa")[dona]["nome"]["valor"] == "Dona Exemplo"
