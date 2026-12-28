"""Nome ou apelido com contato bloqueado na listagem e na busca da base de empresas (#529).

Só dados sintéticos: o prefixo 555 não é distribuído e os domínios são os reservados.
"""

from contextlib import contextmanager

import pytest
from base_sintetica import AGORA, CNPJ_MATRIZ, CPF_SINTETICO, OUTRO_WS, company
from fastapi.testclient import TestClient

from raio_x import cli
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.empresas import normalizar_nome
from raio_x.erros import BancoOcupado, ErroPersistencia
from raio_x.listas import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.listas.servico import ListasGravadas
from raio_x.web import empresas as rotas
from raio_x.web import empresas_leitura
from raio_x.web.app import criar_app
from raio_x.web.empresas_contatos import TEXTO_BLOQUEADO

pytestmark = pytest.mark.integracao

EMPRESAS, BLOQUEIOS = "/api/empresas", "/api/bloqueios"
TELEFONE, OUTRO_TELEFONE = "(11) 5555-0529", "(11) 5555-0530"
EMAIL = "contato@example.com"
DOMINIO = "example.net"
SITE = "example.org"


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    monkeypatch.setattr(rotas, "_agora", lambda: AGORA)
    app = criar_app(
        tmp_path / "saida",
        dist=tmp_path / "sem-dist",
        empresas=cli.ligar_empresas(
            tmp_path / "saida", fonte_restrita=lambda _politica: False
        ),
        listas=cli.ligar_listas(tmp_path / "saida"),
    )
    with TestClient(app) as c:
        yield c


def bloquear(cliente, tipo, valor):
    pedido = {"tipo": tipo, "valor": valor, "motivo": "pedido_do_contato"}
    resposta = cliente.post(BLOQUEIOS, json=pedido)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()["bloqueio_id"]


def desfazer(cliente, bloqueio_id):
    resposta = cliente.post(f"{BLOQUEIOS}/{bloqueio_id}/desfazer")
    assert resposta.status_code == 200, resposta.text


def listar(cliente, **params):
    resposta = cliente.get(EMPRESAS, params=params)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def nomes(pagina):
    return {i["company_id"]: i["nome"]["valor"] for i in pagina["itens"]}


def ids(pagina):
    return [i["company_id"] for i in pagina["itens"]]


def _empresa(base, nome, *, site=None, cnpj=None):
    """Uma empresa com uma unidade e, se pedido, um site lido."""
    dona = base.empresa(nome)
    unidade = base.unidade(dona, **({} if cnpj is None else {"cnpj_completo": cnpj}))
    if site:
        base.ler(company(dona), dominio=site, telefone="(11) 5555-0540")
    return dona, unidade


@pytest.mark.parametrize(
    ("nome", "bloqueio"),
    [
        pytest.param(
            f"Oficina Exemplo {TELEFONE}", ("telefone", TELEFONE), id="telefone"
        ),
        pytest.param(f"Oficina Exemplo {EMAIL}", ("email", EMAIL), id="email"),
        pytest.param(f"Oficina Exemplo {DOMINIO}", ("dominio", DOMINIO), id="dominio"),
        pytest.param(
            f"Oficina Exemplo {OUTRO_TELEFONE}", ("dominio", SITE), id="dominio-do-site"
        ),
        pytest.param(
            f"Oficina Exemplo {OUTRO_TELEFONE}", ("company", None), id="empresa"
        ),
        pytest.param(
            f"Oficina Exemplo {OUTRO_TELEFONE}", ("establishment", None), id="unidade"
        ),
    ],
)
def test_issue_529_listagem_mostra_o_mesmo_nome_da_ficha(base, cliente, nome, bloqueio):
    dona, unidade = _empresa(base, nome, site=SITE)
    tipo, valor = bloqueio
    valor = valor or {"company": dona, "establishment": unidade}[tipo]

    def lidos():
        [item] = listar(cliente)["itens"]
        ficha = cliente.get(f"{EMPRESAS}/{dona}").json()
        assert item["nome"] == ficha["nome"]
        return item["nome"]["valor"]

    assert lidos() == nome
    bloquear(cliente, tipo, valor)
    assert lidos() == TEXTO_BLOQUEADO


def test_issue_529_busca_nao_confirma_o_que_foi_escondido(base, cliente):
    dona, _ = _empresa(base, f"Padaria Sintética {TELEFONE}", cnpj=CNPJ_MATRIZ)
    alvo = company(dona)
    base.empresas.registrar_alias(base.ws, alvo, f"Letreiro {EMAIL}", "rfb")
    base.empresas.registrar_alias(base.ws, alvo, "Vitrine Norte", "rfb")
    # A ficha também não mostra o apelido cuja origem tem contato bloqueado.
    base.empresas.registrar_alias(base.ws, alvo, "Galpão Leste", DOMINIO)
    base.empresa("Mercearia Sintética")
    escondidos = ["5555-0529", "padaria", "letreiro", "contato@example", "galpao"]
    for q in escondidos:
        assert ids(listar(cliente, q=q)) == [dona], q

    bloquear(cliente, "telefone", TELEFONE)
    bloquear(cliente, "email", EMAIL)
    bloquear(cliente, "dominio", DOMINIO)

    for q in escondidos:
        pagina = listar(cliente, q=q)
        assert (pagina["itens"], pagina["total"]) == ([], 0), q
    for q in (CNPJ_MATRIZ, CNPJ_MATRIZ[:8], "vitrine norte"):
        pagina = listar(cliente, q=q)
        assert (ids(pagina), pagina["total"]) == ([dona], 1), q
    assert listar(cliente)["total_na_base"] == 2


def test_issue_529_ficha_mostra_o_apelido_bloqueado_com_o_texto_de_substituicao(
    base, cliente
):
    dona, _ = _empresa(base, "Mercearia Sintética")
    alvo = company(dona)
    base.empresas.registrar_alias(base.ws, alvo, f"Letreiro {EMAIL}", "rfb")
    base.empresas.registrar_alias(base.ws, alvo, "Vitrine Norte", "rfb")
    base.empresas.registrar_alias(base.ws, alvo, "Galpão Leste", DOMINIO)

    def apelidos():
        ficha = cliente.get(f"{EMPRESAS}/{dona}").json()
        return sorted((a["origem"], a["nome"]) for a in ficha["apelidos"])

    antes = apelidos()
    assert antes == [
        (DOMINIO, "Galpão Leste"),
        ("rfb", f"Letreiro {EMAIL}"),
        ("rfb", "Vitrine Norte"),
    ]
    bloqueios = [
        bloquear(cliente, "email", EMAIL),
        bloquear(cliente, "dominio", DOMINIO),
    ]
    # O nome com contato sai com o texto; a origem com contato bloqueado não sai.
    assert apelidos() == [("rfb", TEXTO_BLOQUEADO), ("rfb", "Vitrine Norte")]

    for bloqueio_id in bloqueios:
        desfazer(cliente, bloqueio_id)
    assert apelidos() == antes


def test_issue_529_paginacao_com_nomes_ocultos_nao_repete_nem_pula(base, cliente):
    gravados = [
        base.empresa(nome)
        for nome in (
            "Alfa",
            f"Beta {TELEFONE}",
            "Gama",
            f"Delta {TELEFONE}",
            "Ômega",
            f"Zeta {TELEFONE}",
            "Épsilon",
        )
    ]
    bloquear(cliente, "telefone", TELEFONE)

    vistos, apos = [], None
    for _ in gravados:
        pagina = listar(cliente, tamanho=2, **({} if apos is None else {"apos": apos}))
        assert pagina["total"] == len(gravados)
        vistos += [(i["nome"]["valor"], i["company_id"]) for i in pagina["itens"]]
        apos = pagina["proximo"]
        if apos is None:
            break

    assert sorted(i for _, i in vistos) == sorted(gravados)
    assert vistos == sorted(vistos, key=lambda v: (normalizar_nome(v[0]), v[1]))
    assert [n for n, _ in vistos].count(TEXTO_BLOQUEADO) == 3


def test_issue_529_desfazer_o_bloqueio_devolve_o_nome(base, cliente):
    nome = f"Oficina Exemplo {TELEFONE}"
    dona = base.empresa(nome)
    bloqueio = bloquear(cliente, "telefone", TELEFONE)
    assert nomes(listar(cliente)) == {dona: TEXTO_BLOQUEADO}
    assert listar(cliente, q="oficina")["total"] == 0

    desfazer(cliente, bloqueio)

    assert nomes(listar(cliente)) == {dona: nome}
    assert listar(cliente, q="oficina")["total"] == 1


def test_issue_529_bloqueio_de_outro_workspace_nao_esconde(base, cliente):
    nome = f"Oficina Exemplo {TELEFONE}"
    dona = base.empresa(nome)
    ListasGravadas(base._arm.listas, vigente=lambda *_: None).bloquear(
        OUTRO_WS,
        TipoDeBloqueio.TELEFONE,
        TELEFONE,
        MotivoDoBloqueio.PEDIDO_DO_CONTATO,
        autor="teste",
    )
    assert nomes(listar(cliente)) == {dona: nome}
    assert listar(cliente, q="oficina")["total"] == 1


def test_issue_529_bloqueio_de_outra_empresa_nao_esconde_nome_comum(base, cliente):
    nome = f"Mercado Exemplo {OUTRO_TELEFONE}"
    comum = base.empresa(nome)
    outra, _ = _empresa(base, "Vizinha Exemplo", site=SITE)
    bloquear(cliente, "company", outra)
    bloquear(cliente, "dominio", SITE)
    bloquear(cliente, "telefone", TELEFONE)
    assert nomes(listar(cliente))[comum] == nome
    assert ids(listar(cliente, q="mercado")) == [comum]


@pytest.mark.parametrize(
    ("falha", "status", "codigo"),
    [
        (BancoOcupado("detalhe interno"), 503, "banco_ocupado"),
        (ErroPersistencia("detalhe interno"), 500, "leitura_falhou"),
    ],
)
def test_issue_529_falha_ao_ler_os_bloqueios_nao_entrega_a_listagem(
    base, cliente, monkeypatch, falha, status, codigo
):
    _empresa(base, f"Oficina Exemplo {TELEFONE}")
    bloquear(cliente, "telefone", TELEFONE)

    def quebrar(*_, **__):
        raise falha

    monkeypatch.setattr(ListasGravadas, "bloqueios_ativos", quebrar)

    resposta = cliente.get(EMPRESAS)

    assert resposta.status_code == status, resposta.text
    assert resposta.json()["detail"]["codigo"] == codigo
    assert TELEFONE not in resposta.text
    assert "detalhe interno" not in resposta.text


def test_issue_529_memoria_da_mascara_vale_so_para_um_pedido(
    base, cliente, monkeypatch
):
    nome = f"Oficina Exemplo {CPF_SINTETICO}"
    for _ in range(3):
        base.empresa(nome)
    padaria, _ = _empresa(base, "Padaria Sintética", site=SITE, cnpj=CNPJ_MATRIZ)
    letreiro = f"Letreiro {CPF_SINTETICO}"
    base.empresas.registrar_alias(base.ws, company(padaria), letreiro, "rfb")
    mascarados: list[str] = []
    original = empresas_leitura.mascarar_cpf_no_nome

    def contando(texto):
        mascarados.append(texto)
        return original(texto)

    monkeypatch.setattr(empresas_leitura, "mascarar_cpf_no_nome", contando)

    def um_pedido():
        mascarados.clear()
        respostas = [listar(cliente), listar(cliente, q="letreiro")]
        return respostas, mascarados.count(nome)

    com_memoria, vezes = um_pedido()
    assert vezes == 2  # três empresas com o mesmo nome, uma máscara em cada pedido
    repetidas, vezes = um_pedido()
    assert (repetidas, vezes) == (com_memoria, 2)  # nada ficou de um pedido para outro
    assert CPF_SINTETICO not in str(com_memoria)
    assert ids(com_memoria[1]) == [padaria]

    with monkeypatch.context() as m:
        m.setattr(empresas_leitura.functools, "cache", lambda funcao: funcao)
        sem_memoria, vezes = um_pedido()
    assert vezes == 6
    assert sem_memoria == com_memoria


def test_issue_529_consultas_nao_crescem_com_as_empresas(
    base, cliente, monkeypatch, tmp_path
):
    consultas: list[str] = []
    abrir = ArmazenamentoSqlite.abrir

    @contextmanager
    def contando(pasta):
        with abrir(pasta) as armazenamento:
            armazenamento.tx.set_trace_callback(consultas.append)
            yield armazenamento

    def medir(acao):
        with monkeypatch.context() as m:
            m.setattr(ArmazenamentoSqlite, "abrir", contando)
            consultas.clear()
            acao()
        return len(consultas)

    def so_a_base():
        empresas_leitura.ler_base(cli.ligar_empresas(tmp_path / "saida"))

    def a_listagem():
        listar(cliente, tamanho=100)

    def povoar(de, ate):
        for n in range(de, ate):
            _empresa(base, f"Exemplo {n:03d} {OUTRO_TELEFONE}")

    povoar(0, 10)
    sem_bloqueio = medir(a_listagem)
    # Sem bloqueio ativo, a única consulta a mais é a que descobre que não há bloqueio.
    assert sem_bloqueio == medir(so_a_base) + 1
    bloquear(cliente, "telefone", TELEFONE)
    com_dez = medir(a_listagem)
    povoar(10, 100)
    assert medir(a_listagem) == com_dez > sem_bloqueio
    assert len(listar(cliente, tamanho=100)["itens"]) == 100
