"""Rotas da estratégia (#329): limiar de Fit, pesos e ICP em uso. Só dados sintéticos, sem rede."""

import json
import re
import sqlite3
import time
from argparse import Namespace
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from raio_x import cli
from raio_x.cli import ligar_estrategia
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.erros import BancoOcupado, ErroPersistencia
from raio_x.migracao_beta import WORKSPACE_BETA
from raio_x.qualificacao.servico import HistoricoDeQualificacoes
from raio_x.qualificacao.tipos import Icp, QualificationPolicy
from raio_x.ranking.servico import HistoricoDeRankings
from raio_x.web.app import criar_app
from raio_x.web.estrategia import Estrategia, _agora

pytestmark = pytest.mark.integracao
RAIZ = "/api/estrategia"
RASCUNHO = RAIZ + "/politica/rascunho"
ATIVACAO = RAIZ + "/politica/ativacao"
PESOS = RAIZ + "/pesos/conferencia"
ICP = RAIZ + "/icp/rascunho"
ICP_ATIVACAO = RAIZ + "/icp/ativacao"
PESOS_RASCUNHO = RAIZ + "/pesos/rascunho"
PESOS_ATIVACAO = RAIZ + "/pesos/ativacao"
VALIDOS = {
    "fit": 40,
    "icp_opcional": 25,
    "forca_da_oportunidade": 20,
    "cobertura": 15,
}
OUTROS = VALIDOS | {"fit": 35, "cobertura": 20}


@pytest.fixture
def saida(tmp_path):
    return tmp_path / "saida"


def cliente_de(saida, **extra) -> TestClient:
    base = extra.pop("base", None) or ligar_estrategia(saida)
    return TestClient(criar_app(saida, dist=saida / "dist", estrategia=base))


@pytest.fixture
def cliente(saida):
    return cliente_de(saida)


def rascunhar(cliente, limiar):
    return cliente.post(RASCUNHO, json={"limiar_de_fit": limiar})


def ativar(cliente, versao, versao_ativa=None, autor="Pessoa Sintética"):
    return cliente.post(
        ATIVACAO,
        json={"versao": versao, "versao_ativa": versao_ativa, "autor": autor},
    )


def politica(cliente):
    return cliente.get(RAIZ).json()["politica"]


def codigo(resposta):
    return resposta.status_code, resposta.json()["detail"]["codigo"]


def test_issue_329_workspace_novo_nao_tem_nada_em_uso(cliente):
    corpo = cliente.get(RAIZ).json()
    assert corpo == {
        "politica": {"ativa": None, "rascunhos": [], "ativacoes": []},
        "icp": {"ativa": None, "rascunhos": [], "ativacoes": []},
        "pesos": {"ativa": None, "rascunhos": [], "ativacoes": []},
        "limiares": list(range(1, 11)),
        "pesos_iniciais": VALIDOS,
    }


def test_issue_329_rascunho_nao_muda_o_que_esta_em_uso_e_ativar_muda(cliente):
    assert rascunhar(cliente, 7).json() == {
        "versao": 1,
        "limiar_de_fit": 7,
        "criada": True,
    }
    assert politica(cliente)["ativa"] is None
    assert ativar(cliente, 1).status_code == 200
    assert rascunhar(cliente, 3).json()["versao"] == 2
    antes = politica(cliente)
    assert antes["ativa"] == {"versao": 1, "limiar_de_fit": 7}
    assert antes["rascunhos"] == [{"versao": 2, "limiar_de_fit": 3}]
    assert ativar(cliente, 2, 1).status_code == 200
    depois = politica(cliente)
    assert depois["ativa"] == {"versao": 2, "limiar_de_fit": 3}
    assert depois["rascunhos"] == []


def test_issue_329_ativacao_registra_quem_e_quando(cliente):
    rascunhar(cliente, 7)
    ativar(cliente, 1, autor="  Pessoa Sintética  ")
    (registro,) = politica(cliente)["ativacoes"]
    assert registro["autor"] == "Pessoa Sintética"
    assert registro["em"].endswith("Z") or registro["em"].endswith("+00:00")


@pytest.mark.parametrize("autor", ["", "   ", "a" * 201, "\ud800"])
def test_issue_329_ativar_sem_autor_valido_e_recusado(cliente, autor):
    rascunhar(cliente, 7)
    # `json.dumps` escreve o substituto solto como escape; o cliente não o codifica sozinho.
    resposta = cliente.post(
        ATIVACAO,
        content=json.dumps({"versao": 1, "versao_ativa": None, "autor": autor}),
        headers={"Content-Type": "application/json"},
    )
    assert resposta.status_code == 422
    assert politica(cliente)["ativa"] is None


def test_issue_329_autor_no_limite_e_aceito(cliente):
    rascunhar(cliente, 7)
    assert ativar(cliente, 1, autor="a" * 200).status_code == 200


def test_issue_329_pedido_repetido_nao_duplica(cliente):
    rascunhar(cliente, 7)
    assert rascunhar(cliente, 7).json() == {
        "versao": 1,
        "limiar_de_fit": 7,
        "criada": False,
    }
    assert ativar(cliente, 1).status_code == 200
    assert ativar(cliente, 1).status_code == 200
    assert len(politica(cliente)["ativacoes"]) == 1
    assert codigo(rascunhar(cliente, 7)) == (409, "limiar_ja_em_uso")


def test_issue_329_confirmacao_velha_e_recusada(cliente):
    for limiar in (7, 3, 10):
        rascunhar(cliente, limiar)
    ativar(cliente, 1)
    ativar(cliente, 2, 1)
    assert codigo(ativar(cliente, 3, 1)) == (409, "estrategia_mudou")
    assert politica(cliente)["ativa"]["versao"] == 2


def test_issue_329_voltar_a_um_limiar_antigo_cria_versao_nova(cliente):
    rascunhar(cliente, 7)
    ativar(cliente, 1)
    rascunhar(cliente, 3)
    ativar(cliente, 2, 1)
    assert rascunhar(cliente, 7).json()["versao"] == 3


@pytest.mark.parametrize("limiar", [0, 11, -1])
def test_issue_329_limiar_fora_da_escala_e_recusado(cliente, limiar):
    resposta = rascunhar(cliente, limiar)
    assert codigo(resposta) == (422, "limiar_invalido")
    assert "1 a 10" in resposta.json()["detail"]["mensagem"]
    assert politica(cliente)["rascunhos"] == []


@pytest.mark.parametrize("limiar", [1, 2, 5, 9, 10])
def test_issue_584_nota_minima_de_1_a_10_e_aceita_e_entra_em_uso(cliente, limiar):
    assert rascunhar(cliente, limiar).json()["limiar_de_fit"] == limiar
    assert ativar(cliente, 1).status_code == 200
    assert politica(cliente)["ativa"] == {"versao": 1, "limiar_de_fit": limiar}


@pytest.mark.parametrize(
    ("rota", "corpo"),
    [
        (RASCUNHO, {}),
        (RASCUNHO, {"limiar_de_fit": "7"}),
        (RASCUNHO, {"limiar_de_fit": True}),
        (ATIVACAO, {"versao": 1, "autor": "x"}),
        (PESOS, {**VALIDOS, "extra": "segredo-sintetico"}),
    ],
)
def test_issue_329_corpo_invalido_nao_repete_o_valor(cliente, rota, corpo):
    resposta = cliente.post(rota, json=corpo)
    assert codigo(resposta) == (422, "pedido_invalido")
    assert "segredo-sintetico" not in resposta.text


def test_issue_329_versao_inexistente(cliente):
    assert codigo(ativar(cliente, 9)) == (404, "versao_inexistente")


def test_issue_329_versao_nao_e_editavel(cliente):
    rascunhar(cliente, 7)
    ativar(cliente, 1)
    for metodo in ("put", "patch", "delete"):
        assert getattr(cliente, metodo)(RAIZ + "/politica/1").status_code in (404, 405)
    caminhos = cliente.app.openapi()["paths"]
    do_recurso = [m for c, v in caminhos.items() if c.startswith(RAIZ) for m in v]
    assert set(do_recurso) == {"get", "post"}


@pytest.mark.parametrize(
    "mudanca",
    [{"fit": 39}, {"fit": 41}, {"fit": -10, "icp_opcional": 75}],
)
def test_issue_329_pesos_que_nao_somam_100_sao_recusados(cliente, mudanca):
    resposta = cliente.post(PESOS, json=VALIDOS | mudanca)
    assert codigo(resposta) == (422, "pesos_invalidos")


def test_issue_329_pesos_que_somam_100_sao_aceitos(cliente):
    assert cliente.post(PESOS, json=VALIDOS).json() == VALIDOS


def test_issue_329_mostra_o_icp_em_uso_e_usa_o_id_da_politica_ativa(saida, cliente):
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida.resolve())) as arm:
        servico = HistoricoDeQualificacoes(
            arm.qualificacoes, lambda _ws, _refs: (), agora=_agora
        )
        servico.gravar_icp(Icp(WORKSPACE_BETA, "i1", 1, ("uf:um_de:RJ",)))
        servico.ativar_icp(WORKSPACE_BETA, "i1", 1, autor="sistema")
        servico.gravar_politica(QualificationPolicy(WORKSPACE_BETA, "outra", 1, 7))
        servico.ativar_politica(WORKSPACE_BETA, "outra", 1, autor="sistema")
    corpo = cliente.get(RAIZ).json()
    assert corpo["icp"]["ativa"]["obrigatorios"] == ["uf:um_de:RJ"]
    assert corpo["icp"]["ativacoes"][0]["autor"] == "sistema"
    assert rascunhar(cliente, 3).json()["versao"] == 2
    assert ativar(cliente, 2, 1).status_code == 200
    assert politica(cliente)["ativa"] == {"versao": 2, "limiar_de_fit": 3}


def test_issue_329_outro_workspace_nao_aparece(saida, cliente):
    outro = cliente_de(saida, base=ligar_estrategia(saida, "outro-workspace"))
    rascunhar(outro, 7)
    ativar(outro, 1)
    assert politica(cliente) == {"ativa": None, "rascunhos": [], "ativacoes": []}


def test_issue_329_sem_banco_ligado_responde_503(saida):
    cliente = TestClient(criar_app(saida, dist=saida / "dist"))
    assert codigo(cliente.get(RAIZ)) == (503, "estrategia_indisponivel")
    assert codigo(rascunhar(cliente, 7)) == (503, "estrategia_indisponivel")


@pytest.mark.parametrize(
    ("erro", "esperado"),
    [
        (BancoOcupado("x"), (503, "banco_ocupado")),
        (ErroPersistencia("caminho/sintetico"), (500, "estrategia_falhou")),
    ],
)
def test_issue_329_falha_do_banco_sai_no_contrato(saida, erro, esperado):
    @contextmanager
    def abrir():
        raise erro
        yield

    cliente = cliente_de(saida, base=Estrategia(WORKSPACE_BETA, abrir))
    for resposta in (
        cliente.get(RAIZ),
        rascunhar(cliente, 7),
        ativar(cliente, 1),
    ):
        assert codigo(resposta) == esperado
        assert "caminho/sintetico" not in resposta.text


def test_issue_329_openapi_declara_as_respostas_das_rotas(cliente):
    paths = cliente.app.openapi()["paths"]
    declarado = {
        (rota, metodo): set(operacao["responses"])
        for rota, operacoes in paths.items()
        if rota.startswith(RAIZ)
        for metodo, operacao in operacoes.items()
    }
    assert declarado == {
        (RAIZ, "get"): {"200", "500", "503"},
        (RASCUNHO, "post"): {"200", "409", "422", "500", "503"},
        (ATIVACAO, "post"): {"200", "404", "409", "422", "500", "503"},
        (PESOS, "post"): {"200", "422"},
        (ICP, "post"): {"200", "409", "422", "500", "503"},
        (ICP_ATIVACAO, "post"): {"200", "404", "409", "422", "500", "503"},
        (PESOS_RASCUNHO, "post"): {"200", "409", "422", "500", "503"},
        (PESOS_ATIVACAO, "post"): {"200", "404", "409", "422", "500", "503"},
        (RAIZ + "/politica/previa", "get"): {"200", "404", "422", "500", "503"},
        (RAIZ + "/icp/previa", "get"): {"200", "404", "422", "500", "503"},
        (RAIZ + "/pesos/previa", "get"): {"200", "404", "422", "500", "503"},
    }


def test_issue_329_o_servidor_liga_a_estrategia_com_e_sem_catalogo(tmp_path):
    for catalogo in (None, str(tmp_path / "catalogo")):
        a = Namespace(saida=tmp_path / "saida", host="127.0.0.1", catalogo=catalogo)
        with TestClient(cli._app_da_web(a, None)) as c:
            assert c.get(RAIZ).status_code == 200


def rascunhar_icp(cliente, obrigatorios=("uf:um_de:RJ",), **listas):
    corpo = {"obrigatorios": list(obrigatorios), "impeditivos": [], "opcionais": []}
    return cliente.post(ICP, json=corpo | listas)


def ativar_icp(cliente, versao, versao_ativa=None):
    return cliente.post(
        ICP_ATIVACAO,
        json={"versao": versao, "versao_ativa": versao_ativa, "autor": "Pessoa"},
    )


def icp(cliente):
    return cliente.get(RAIZ).json()["icp"]


def test_issue_329_rascunho_do_icp_nao_muda_o_que_esta_em_uso_e_ativar_muda(cliente):
    assert rascunhar_icp(cliente).json()["criada"] is True
    assert icp(cliente)["ativa"] is None
    assert ativar_icp(cliente, 1).status_code == 200
    assert rascunhar_icp(cliente, ["uf:um_de:SP"]).json()["versao"] == 2
    assert icp(cliente)["ativa"]["obrigatorios"] == ["uf:um_de:RJ"]
    assert ativar_icp(cliente, 2, 1).status_code == 200
    depois = icp(cliente)
    assert depois["ativa"]["obrigatorios"] == ["uf:um_de:SP"]
    assert depois["rascunhos"] == []
    assert [a["versao"] for a in depois["ativacoes"]] == [2, 1]
    # A política não é tocada pelo ICP.
    assert politica(cliente)["ativa"] is None


def test_issue_329_icp_repetido_nao_duplica(cliente):
    criterios = ["uf:um_de:RJ", "email:presente"]
    rascunhar_icp(cliente, criterios)
    repetido = rascunhar_icp(cliente, criterios[::-1]).json()
    assert (repetido["versao"], repetido["criada"]) == (1, False)
    assert ativar_icp(cliente, 1).status_code == 200
    assert ativar_icp(cliente, 1).status_code == 200
    assert len(icp(cliente)["ativacoes"]) == 1
    assert codigo(rascunhar_icp(cliente, criterios)) == (409, "icp_ja_em_uso")


@pytest.mark.parametrize("grupo", ["obrigatorios", "impeditivos", "opcionais"])
@pytest.mark.parametrize(
    "texto",
    ["", "uf", "cor:um_de:azul", "uf:um_de:RJ, SP", "a" * 2001, "uf:um_de:\ud800"],
)
def test_issue_329_criterio_fora_da_forma_e_recusado(cliente, grupo, texto):
    listas = {"obrigatorios": ["uf:um_de:RJ"]} | {grupo: [texto]}
    resposta = cliente.post(
        ICP,
        content=json.dumps({"impeditivos": [], "opcionais": []} | listas),
        headers={"Content-Type": "application/json"},
    )
    assert codigo(resposta) == (422, "criterio_invalido")
    assert icp(cliente)["rascunhos"] == []


@pytest.mark.parametrize(
    "listas",
    [
        {"obrigatorios": []},
        {"obrigatorios": ["email:presente", "email:presente"]},
        {"impeditivos": ["uf:um_de:RJ"]},
    ],
)
def test_issue_329_icp_vazio_ou_repetido_e_recusado(cliente, listas):
    corpo = {"obrigatorios": ["uf:um_de:RJ"]} | listas
    assert codigo(rascunhar_icp(cliente, **corpo)) == (422, "icp_invalido")


def test_issue_329_icp_no_teto_de_criterios(cliente):
    criterios = [f"municipio_codigo:um_de:{n}" for n in range(51)]
    assert rascunhar_icp(cliente, criterios[:50]).status_code == 200
    assert codigo(rascunhar_icp(cliente, criterios)) == (422, "pedido_invalido")


@pytest.mark.parametrize(
    "texto", ["tipo_negocio:presente", "tipo_negocio:um_de:clinica"]
)
def test_issue_329_tipo_negocio_obrigatorio_e_recusado(cliente, texto):
    resposta = rascunhar_icp(cliente, [texto])
    assert codigo(resposta) == (422, "tipo_negocio_obrigatorio")
    assert "cnae_principal" in resposta.json()["detail"]["mensagem"]
    assert icp(cliente)["rascunhos"] == []


def test_issue_329_tipo_negocio_impeditivo_ou_opcional_e_aceito(cliente):
    resposta = rascunhar_icp(
        cliente,
        impeditivos=["tipo_negocio:um_de:clinica"],
        opcionais=["tipo_negocio:presente"],
    )
    assert resposta.status_code == 200


def test_issue_329_ativar_icp_gravado_por_fora_confere_os_criterios(saida, cliente):
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida.resolve())) as arm:
        servico = HistoricoDeQualificacoes(
            arm.qualificacoes, lambda _ws, _refs: (), agora=_agora
        )
        servico.gravar_icp(Icp(WORKSPACE_BETA, "icp", 1, ("tipo_negocio:presente",)))
    assert codigo(ativar_icp(cliente, 1)) == (422, "tipo_negocio_obrigatorio")
    assert icp(cliente)["ativa"] is None


def test_issue_329_confirmacao_velha_do_icp_e_versao_inexistente(cliente):
    assert codigo(ativar_icp(cliente, 9)) == (404, "versao_inexistente")
    for uf in ("RJ", "SP", "MG"):
        rascunhar_icp(cliente, [f"uf:um_de:{uf}"])
    ativar_icp(cliente, 1)
    ativar_icp(cliente, 2, 1)
    assert codigo(ativar_icp(cliente, 3, 1)) == (409, "estrategia_mudou")


@pytest.mark.parametrize("grupo", ["obrigatorios", "impeditivos", "opcionais"])
@pytest.mark.parametrize(
    ("texto", "formato"),
    [
        ("uf:um_de:sp", "duas letras maiúsculas, como SP"),
        ("uf:um_de:RJ,sp", "duas letras maiúsculas"),
        ("uf:um_de:SPX", "duas letras maiúsculas"),
        ("uf:comeca_com:9x", "duas letras maiúsculas"),
        ("cnae_principal:comeca_com:86.30", "até 7 dígitos, sem ponto, como 8630"),
        ("cnae_principal:comeca_com:86301234", "até 7 dígitos"),
        ("cnae_principal:um_de:4781", "7 dígitos, sem ponto, como 8630503"),
        ("cnae_principal:um_de:8630503,86.30-5-03", "7 dígitos"),
        ("municipio_codigo:um_de:33.04", "só letras e números"),
        ("municipio_codigo:um_de:" + "1" * 17, "até 16"),
        ("telefone:um_de:+5511900000000", "presente ou comeca_com com 1 a 4 dígitos"),
        ("telefone:um_de:4321", "presente ou comeca_com com 1 a 4 dígitos"),
        ("telefone:comeca_com:(11)", "1 a 4 dígitos"),
        ("telefone:comeca_com:55219", "1 a 4 dígitos"),
        ("email:um_de:Contato@loja.example", "letras minúsculas"),
        ("email:um_de:vendas", "só com a parte antes do @"),
        ("email:comeca_com:Contato", "letras minúsculas"),
        ("email:comeca_com:vendas@loja", "como contato@."),
        ("email:comeca_com:vendas12345678", "até 7 dígitos"),
        ("municipio_codigo:um_de:6001,12345678", "até 7 dígitos"),
        ("perfil_social:um_de:instagram/1.2-3_45678", "até 7 dígitos"),
        ("perfil_social:comeca_com:instagram/12345678", "até 7 dígitos"),
        ("perfil_social:um_de:@loja", "como instagram/loja"),
        ("perfil_social:comeca_com:Instagram/", "como instagram/loja"),
        ("tipo_negocio:um_de:industria", "ecommerce, b2b_servicos, clinica"),
        ("tipo_negocio:comeca_com:x", "ecommerce, b2b_servicos, clinica"),
    ],
)
def test_issue_329_valor_fora_do_formato_e_recusado(cliente, grupo, texto, formato):
    listas = {"obrigatorios": ["email:presente"]} | {grupo: [texto]}
    if grupo == "obrigatorios" and texto.startswith("tipo_negocio"):
        pytest.skip("obrigatório já é recusado por outro motivo")
    resposta = rascunhar_icp(cliente, **listas)
    assert codigo(resposta) == (422, "criterio_invalido")
    detalhe = resposta.json()["detail"]
    assert detalhe["campo"] == grupo
    assert formato in detalhe["mensagem"]
    # O valor recebido não volta na resposta.
    assert texto.split(":", 2)[2] not in resposta.text
    assert icp(cliente)["rascunhos"] == []


@pytest.mark.parametrize(
    "texto",
    [
        "uf:um_de:SP",
        "uf:comeca_com:S",
        "cnae_principal:comeca_com:8630",
        "cnae_principal:comeca_com:8630503",
        "cnae_principal:um_de:8630503",
        "municipio_codigo:um_de:6001,3304557",
        "municipio_codigo:um_de:" + "A" * 9 + "1" * 7,
        "telefone:presente",
        "telefone:comeca_com:55",
        "telefone:comeca_com:5521",
        "email:presente",
        "email:comeca_com:contato",
        "email:comeca_com:contato@",
        "email:comeca_com:contato1234567",
        "perfil_social:um_de:instagram/loja",
        "perfil_social:um_de:instagram/1.2-3_4567",
        "perfil_social:comeca_com:instagram/",
    ],
)
def test_issue_329_valor_no_formato_e_aceito(cliente, texto):
    assert rascunhar_icp(cliente, [texto]).status_code == 200


def test_issue_329_ativar_icp_gravado_por_fora_confere_o_formato(saida, cliente):
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida.resolve())) as arm:
        servico = HistoricoDeQualificacoes(
            arm.qualificacoes, lambda _ws, _refs: (), agora=_agora
        )
        servico.gravar_icp(Icp(WORKSPACE_BETA, "icp", 1, ("uf:um_de:sp",)))
    assert codigo(ativar_icp(cliente, 1)) == (422, "criterio_invalido")
    assert icp(cliente)["ativa"] is None


# Versão salva não se reescreve: a exclusão a pedido (#477) não tiraria o contato dela.
_CONTATOS_INTEIROS = ("5511900000000", "11900000000", "contato@loja.example")
_GRUPOS = ("obrigatorios", "impeditivos", "opcionais")
_CAMPOS = ("uf", "municipio_codigo", "cnae_principal", "telefone", "email")
_CAMPOS += ("perfil_social", "tipo_negocio")


@pytest.mark.parametrize("operador", ["um_de", "comeca_com"])
@pytest.mark.parametrize("campo", _CAMPOS)
def test_issue_477_criterio_nao_aceita_contato_inteiro(saida, cliente, campo, operador):
    # tipo_negocio obrigatório é recusado antes, por outro motivo
    grupos = _GRUPOS[1:] if campo == "tipo_negocio" else _GRUPOS
    rede = "instagram/" if campo == "perfil_social" else ""
    criterios = [
        f"{campo}:{operador}:{rede}{contato}" for contato in _CONTATOS_INTEIROS
    ]

    def listas(grupo, texto):
        return {"obrigatorios": ["uf:presente"]} | {grupo: [texto]}

    for texto in criterios:
        for grupo in grupos:
            resposta = rascunhar_icp(cliente, **listas(grupo, texto))
            assert codigo(resposta) == (422, "criterio_invalido")
            # Nem o valor recebido nem um contato inteiro de exemplo voltam na frase.
            assert not re.search(
                r"[0-9]{8}|@[a-z]+\.", resposta.json()["detail"]["mensagem"]
            )
    assert icp(cliente)["rascunhos"] == []

    # A versão gravada por fora não entra em uso.
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida.resolve())) as arm:
        servico = HistoricoDeQualificacoes(
            arm.qualificacoes, lambda _ws, _refs: (), agora=_agora
        )
        for versao, texto in enumerate(criterios, 1):
            grupo = grupos[versao % len(grupos)]
            gravadas = {g: tuple(v) for g, v in listas(grupo, texto).items()}
            servico.gravar_icp(Icp(WORKSPACE_BETA, "icp", versao, **gravadas))
    for versao in range(1, len(criterios) + 1):
        assert codigo(ativar_icp(cliente, versao)) == (422, "criterio_invalido")
    assert icp(cliente)["ativa"] is None


def rascunhar_pesos(cliente, **mudanca):
    return cliente.post(PESOS_RASCUNHO, json=OUTROS | mudanca)


def ativar_pesos(cliente, versao, versao_ativa=None):
    return cliente.post(
        PESOS_ATIVACAO, json={"versao": versao, "versao_ativa": versao_ativa}
    )


def pesos(cliente):
    return cliente.get(RAIZ).json()["pesos"]


@contextmanager
def rankings_de(saida):
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida.resolve())) as arm:
        yield HistoricoDeRankings(arm.rankings, agora=_agora)


def test_issue_440_rascunho_de_pesos_nao_muda_o_que_esta_em_uso_e_ativar_muda(
    saida, cliente
):
    assert rascunhar_pesos(cliente).json() == {**OUTROS, "versao": 2, "criada": True}
    antes = pesos(cliente)
    assert antes == {
        "ativa": None,
        "rascunhos": [{**OUTROS, "versao": 2}],
        "ativacoes": [],
    }
    with rankings_de(saida) as servico:
        # Nada em uso mudou: o worker continua criando os iniciais na primeira ordenação.
        assert servico.pesos_ativos(WORKSPACE_BETA) is None
        assert servico.garantir_pesos_iniciais(WORKSPACE_BETA).versao == 1
    assert ativar_pesos(cliente, 2, 1).status_code == 200
    depois = pesos(cliente)
    assert depois["ativa"] == {**OUTROS, "versao": 2}
    assert depois["rascunhos"] == []
    assert [a["versao"] for a in depois["ativacoes"]] == [2, 1]


def test_issue_440_autor_dos_pesos_e_fixo_e_o_corpo_com_autor_e_recusado(
    saida, cliente
):
    rascunhar_pesos(cliente)
    corpo = {"versao": 2, "versao_ativa": None, "autor": "nome-sintetico"}
    resposta = cliente.post(PESOS_ATIVACAO, json=corpo)
    assert codigo(resposta) == (422, "pedido_invalido")
    assert "nome-sintetico" not in resposta.text
    assert pesos(cliente)["ativacoes"] == []
    assert ativar_pesos(cliente, 2).status_code == 200
    with rankings_de(saida) as servico:
        (registro,) = servico.ativacoes_dos_pesos(WORKSPACE_BETA)
    assert registro.autor == "operador-local"


@pytest.mark.parametrize(
    "mudanca",
    [{"fit": 34}, {"fit": 36}, {"fit": -10, "icp_opcional": 70}],
)
def test_issue_440_pesos_que_nao_somam_100_nao_sao_gravados(cliente, mudanca):
    assert codigo(rascunhar_pesos(cliente, **mudanca)) == (422, "pesos_invalidos")
    assert pesos(cliente)["rascunhos"] == []


def test_issue_440_par_oposto_que_soma_100_e_gravado(cliente):
    extremos = {
        "fit": 100,
        "icp_opcional": 0,
        "forca_da_oportunidade": 0,
        "cobertura": 0,
    }
    assert cliente.post(PESOS_RASCUNHO, json=extremos).json()["criada"] is True


def test_issue_440_pedido_repetido_de_pesos_nao_duplica(cliente):
    assert codigo(cliente.post(PESOS_RASCUNHO, json=VALIDOS)) == (
        409,
        "pesos_ja_em_uso",
    )
    rascunhar_pesos(cliente)
    repetido = rascunhar_pesos(cliente).json()
    assert (repetido["versao"], repetido["criada"]) == (2, False)
    assert ativar_pesos(cliente, 2).status_code == 200
    assert ativar_pesos(cliente, 2).status_code == 200
    assert len(pesos(cliente)["ativacoes"]) == 1
    assert codigo(rascunhar_pesos(cliente)) == (409, "pesos_ja_em_uso")


def test_issue_440_confirmacao_velha_dos_pesos_e_versao_inexistente(cliente):
    assert codigo(ativar_pesos(cliente, 9)) == (404, "versao_inexistente")
    rascunhar_pesos(cliente)
    rascunhar_pesos(cliente, fit=30, cobertura=25)
    ativar_pesos(cliente, 2)
    assert codigo(ativar_pesos(cliente, 3)) == (409, "estrategia_mudou")
    assert pesos(cliente)["ativa"]["versao"] == 2


def test_issue_440_falha_no_meio_da_ativacao_nao_deixa_nada_pela_metade(saida, cliente):
    rascunhar_pesos(cliente)
    banco = pasta_do_banco(saida.resolve())
    (arquivo,) = [
        a
        for a in banco.rglob("*")
        if a.is_file()
        and a.read_bytes()[:15] == b"SQLite format 3"
        and _tem_tabela(a, "ranking_policy_ativacao")
    ]
    with sqlite3.connect(arquivo) as con:
        con.execute(
            "CREATE TRIGGER falha_sintetica AFTER INSERT ON ranking_policy_ativacao"
            " BEGIN SELECT RAISE(ABORT, 'falha sintetica'); END"
        )
    resposta = ativar_pesos(cliente, 2)
    assert codigo(resposta) == (500, "estrategia_falhou")
    assert "sintetica" not in resposta.text
    assert pesos(cliente)["ativacoes"] == []
    assert pesos(cliente)["rascunhos"] == [{**OUTROS, "versao": 2}]


def _tem_tabela(arquivo, tabela):
    with sqlite3.connect(arquivo) as con:
        return bool(
            con.execute(
                "SELECT 1 FROM sqlite_master WHERE name = ?", (tabela,)
            ).fetchone()
        )


def test_issue_440_icp_de_um_workspace_nao_muda_o_do_outro(saida, cliente):
    outro = cliente_de(saida, base=ligar_estrategia(saida, "outro-workspace"))
    rascunhar_icp(outro, ["uf:um_de:SP"])
    ativar_icp(outro, 1)
    assert icp(cliente) == {"ativa": None, "rascunhos": [], "ativacoes": []}
    rascunhar_icp(cliente)
    assert ativar_icp(cliente, 1).status_code == 200
    assert icp(cliente)["ativa"]["obrigatorios"] == ["uf:um_de:RJ"]
    assert icp(outro)["ativa"]["obrigatorios"] == ["uf:um_de:SP"]


def test_issue_440_duas_ativacoes_ao_mesmo_tempo_so_uma_vale(cliente):
    for limiar in (7, 3, 10):
        rascunhar(cliente, limiar)
    ativar(cliente, 1)
    with ThreadPoolExecutor(2) as fios:
        respostas = list(fios.map(lambda versao: ativar(cliente, versao, 1), (2, 3)))
    assert sorted(r.status_code for r in respostas) == [200, 409]
    assert len(politica(cliente)["ativacoes"]) == 2


def test_issue_486_duas_ativacoes_de_pesos_ao_mesmo_tempo_so_uma_vale(
    cliente, monkeypatch
):
    for fit in (40, 35, 30):
        rascunhar_pesos(cliente, fit=fit, cobertura=55 - fit)
    ativar_pesos(cliente, 1)
    lido = HistoricoDeRankings.pesos_ativos

    def devagar(self, ws):
        ativos = lido(self, ws)
        time.sleep(0.2)  # sem a trava, os dois pedidos leem a mesma versão em uso
        return ativos

    monkeypatch.setattr(HistoricoDeRankings, "pesos_ativos", devagar)
    with ThreadPoolExecutor(2) as fios:
        respostas = list(fios.map(lambda v: ativar_pesos(cliente, v, 1), (2, 3)))
    assert sorted(r.status_code for r in respostas) == [200, 409]
    monkeypatch.undo()
    assert len(pesos(cliente)["ativacoes"]) == 2


@pytest.mark.parametrize("tipo", ["politica", "icp", "pesos"])
def test_issue_440_previa_recusa_versao_invalida_ou_inexistente(cliente, saida, tipo):
    rota = f"{RAIZ}/{tipo}/previa"
    assert cliente.get(rota).status_code == 422
    inexistente = cliente.get(rota, params={"versao": 99})
    assert codigo(inexistente) == (404, "versao_inexistente")

    base = replace(ligar_estrategia(saida), previa=None)
    sem_servico = cliente_de(saida, base=base).get(rota, params={"versao": 1})
    assert codigo(sem_servico) == (503, "estrategia_indisponivel")


TIPOS = ("politica", "icp", "pesos")
ROTAS = {"politica": ATIVACAO, "icp": ICP_ATIVACAO, "pesos": PESOS_ATIVACAO}
NADA_EM_USO = dict.fromkeys(TIPOS)


def ativar_com_previa(cliente, tipo, versao, versao_ativa, vistas):
    corpo = {"versao": versao, "versao_ativa": versao_ativa}
    if tipo != "pesos":
        corpo["autor"] = "Pessoa Sintética"
    if vistas is not None:
        corpo["versoes_da_previa"] = vistas
    return cliente.post(ROTAS[tipo], json=corpo)


def com_as_tres_em_uso(cliente):
    """A versão 1 em uso e as versões 2 e 3 em rascunho, nos três tipos."""
    for limiar in (7, 3, 10):
        rascunhar(cliente, limiar)
    for uf in ("RJ", "SP", "MG"):
        rascunhar_icp(cliente, (f"uf:um_de:{uf}",))
    for fit in (35, 30):
        rascunhar_pesos(cliente, fit=fit, cobertura=55 - fit)
    for tipo in TIPOS:
        assert ativar_com_previa(cliente, tipo, 1, None, None).status_code == 200
    return dict.fromkeys(TIPOS, 1)


@pytest.mark.parametrize("mudou", TIPOS)
@pytest.mark.parametrize("tipo", TIPOS)
def test_issue_486_previa_vencida_recusa_a_ativacao_sem_gravar(cliente, tipo, mudou):
    vistas = com_as_tres_em_uso(cliente)
    assert ativar_com_previa(cliente, mudou, 3, 1, None).status_code == 200
    antes = cliente.get(RAIZ).json()
    # `versao_ativa` em dia: só as versões da prévia estão vencidas.
    ativa = 3 if tipo == mudou else 1
    resposta = ativar_com_previa(cliente, tipo, 2, ativa, vistas)
    assert codigo(resposta) == (409, "estrategia_mudou")
    assert cliente.get(RAIZ).json() == antes


@pytest.mark.parametrize("tipo", TIPOS)
def test_issue_486_previa_em_dia_ativa_e_repetir_nao_da_erro(cliente, tipo):
    vistas = com_as_tres_em_uso(cliente)
    for _ in range(2):
        resposta = ativar_com_previa(cliente, tipo, 2, 1, vistas)
        assert resposta.status_code == 200
    assert len(cliente.get(RAIZ).json()[tipo]["ativacoes"]) == 2


@pytest.mark.parametrize("tipo", TIPOS)
def test_issue_486_sem_versoes_da_previa_ativa_como_antes(cliente, tipo):
    com_as_tres_em_uso(cliente)
    outro = TIPOS[TIPOS.index(tipo) - 1]
    ativar_com_previa(cliente, outro, 3, 1, None)
    assert ativar_com_previa(cliente, tipo, 2, 1, None).status_code == 200


def test_issue_486_nulo_quer_dizer_nenhuma_versao_em_uso(cliente):
    rascunhar(cliente, 7)
    rascunhar(cliente, 3)
    rascunhar_pesos(cliente)
    resposta = ativar_com_previa(cliente, "politica", 1, None, NADA_EM_USO)
    assert resposta.status_code == 200
    # Os pesos entraram em uso depois da prévia (nulo virou 1): recusa.
    assert ativar_pesos(cliente, 1).status_code == 200
    vistas = NADA_EM_USO | {"politica": 1}
    resposta = ativar_com_previa(cliente, "politica", 2, 1, vistas)
    assert codigo(resposta) == (409, "estrategia_mudou")


@pytest.mark.parametrize(
    "vistas",
    [{"icp": 1, "politica": 1}, NADA_EM_USO | {"icp": "1"}, NADA_EM_USO | {"x": 1}],
)
def test_issue_486_versoes_da_previa_incompletas_sao_recusadas(cliente, vistas):
    rascunhar(cliente, 7)
    resposta = ativar_com_previa(cliente, "politica", 1, None, vistas)
    assert codigo(resposta) == (422, "pedido_invalido")
    assert politica(cliente)["ativa"] is None
