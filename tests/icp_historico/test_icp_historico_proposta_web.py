"""#544: a proposta de cliente ideal pela web, sobre o histórico guardado. IA só simulada."""

import json
import logging
import threading
from dataclasses import fields, replace

import pytest
from catalogo_sintetico import FONTE_RFB, cnpj_sintetico, estabelecimento
from fastapi.testclient import TestClient
from icp_historico_suporte import PARAMETROS, Cenario, csv
from test_icp_historico_web import conferir

from raio_x import catalogo, cli, proposta_icp_ia
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_historico import HistoricoSqlite
from raio_x.erros import BancoOcupado, ErroPersistencia
from raio_x.execucao.analise_passos import IA
from raio_x.execucao.proposta_icp import HistoricoComProposta
from raio_x.icp_historico import ler_parametros, validar_versao
from raio_x.proposta_icp_ia import Escolha, RespostaDaPropostaICP
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao

ROTA = "/api/icp/historico/proposta"
OFERTA = "oferta-marcadora-9k3"
DOMINIO = "dominio-marcador.com"
FONE = "(11) 90000-7777"
EMAIL = "marcadora@dominio-marcador.com"
DA_BASE, DO_CATALOGO, SP_1, SP_2 = (cnpj_sintetico(n) for n in (1, 3, 5, 6))
JUSTIFICATIVA = "Separa quem comprou de quem recusou."
MODELO = "modelo-simulado"
LIMITE = 75000


def parametros():
    oficiais = ler_parametros()
    return type(PARAMETROS)(
        versao="h1",
        hipotese=True,
        parametros=type(PARAMETROS)(
            minimo_amostra=2,
            topo=3,
            maximo_de_linhas=10,
            limite_de_tokens=LIMITE,
            tentativas=oficiais.parametros.tentativas,
            prazo_s=oficiais.parametros.prazo_s,
        ),
    )


class Simulada:
    """A IA de teste: escolhe candidatos pelo texto do critério e guarda o que recebeu."""

    def __init__(self):
        self.escolhas = [("uf:um_de:RJ", "obrigatorio"), ("uf:um_de:SP", "impeditivo")]
        self.enviado = []
        self.antes = lambda: None
        self.resposta = None

    def __call__(self, sistema, usuario, esquema, modelo, **pedido):
        self.enviado.append(sistema + usuario)
        self.antes()
        if self.resposta is not None:
            return self.resposta
        bloco = usuario.split(proposta_icp_ia.TAG_ABRE)[1]
        dados = json.loads(bloco.split(proposta_icp_ia.TAG_FECHA)[0])
        ids = {c["criterio"]: c["id"] for c in dados["candidatos"]}
        return RespostaDaPropostaICP(
            criterios=[
                Escolha(candidato=ids[t], papel=p, justificativa=JUSTIFICATIVA)
                for t, p in self.escolhas
            ]
        )


def proibida(*_args, **_pedido):
    raise AssertionError("a IA não podia ser chamada")


class Ambiente:
    """Três ganhos (base, domínio, só catálogo) e dois perdidos; a oferta tem duas linhas."""

    def __init__(self, raiz):
        self.c = Cenario(raiz)
        self.c.publicar(estabelecimento(3, cnpj=DO_CATALOGO, uf="RJ"))
        for id_, empresa, cnpj, uf in (
            ("u-rj", "emp-a", DA_BASE, "RJ"),
            ("u-sp1", "emp-c", SP_1, "SP"),
            ("u-sp2", "emp-d", SP_2, "SP"),
        ):
            self.c.empresa(empresa)
            unidade = self.c.unidade(id_, empresa=empresa, cnpj=cnpj)
            self.c.cadastro(unidade, cnpj, uf=uf)
        do_site = self.c.empresa("emp-b")
        self.c.dominio_da(do_site, DOMINIO)
        self.c.claim_do_site(do_site, "telefone", FONE)
        self.c.claim_do_site(do_site, "email", EMAIL)
        self.ia = Simulada()
        self.servico = self.novo_servico(lambda: IA("anthropic", MODELO, None, self.ia))
        self.app = criar_app(
            raiz / "saida", dist=raiz / "dist", historico_icp=self.servico
        )
        self.web = TestClient(self.app)
        self.historico_id = self.enviar()

    def novo_servico(self, ia):
        base = self.c.servico(parametros=parametros(), validar=validar_versao)
        campos = {f.name: getattr(base, f.name) for f in fields(base)}
        return HistoricoComProposta(**campos, ia=ia)

    def enviar(self, *linhas, substitui=None):
        linhas = linhas or (
            f"{DA_BASE},,ganho,,",
            f",https://{DOMINIO}/,ganho,,",
            f"{DO_CATALOGO},,ganho,,",
            f"{SP_1},,perdido,,",
            f"{SP_2},,perdido,,",
            f"{DA_BASE},,ganho,{OFERTA},",
            f"{SP_1},,perdido,{OFERTA},",
        )
        situacao = self.servico.enviar(csv(*linhas), substitui)
        return situacao.historico.id

    def ler(self, **consulta):
        return self.web.get(ROTA, params=consulta)

    def pedir(self, oferta=None, limite=LIMITE):
        return self.web.post(ROTA, json={"oferta": oferta, "limite_de_tokens": limite})

    def banco(self, *, menos=()):
        """Todas as tabelas, para provar o que um pedido mudou."""
        with ArmazenamentoSqlite.abrir(self.c.pasta) as arm:
            nomes = [
                x[0]
                for x in arm.tx.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
                )
            ]
            return {
                nome: sorted(
                    repr(tuple(x))
                    for x in arm.tx.execute(f"SELECT * FROM {nome}")  # noqa: S608
                )
                for nome in nomes
                if nome not in menos
            }

    def gravadas(self):
        return len(self.banco()["icp_historico_proposta"])


@pytest.fixture
def amb(tmp_path):
    return Ambiente(tmp_path)


def por_criterio(lista):
    return {c["criterio"]: c for c in lista}


def contagem(presentes, ausentes, sem_dado, linhas=None):
    saida = {"presentes": presentes, "ausentes": ausentes, "sem_dado": sem_dado}
    return saida if linhas is None else {**saida, "linhas": linhas}


def recusa(resposta, status, codigo):
    assert resposta.status_code == status, resposta.text
    assert resposta.json()["detail"]["codigo"] == codigo
    assert set(resposta.json()["detail"]) == {"codigo", "mensagem"}


def test_proposta_web_get_traz_contagens_e_empresas_sem_chamar_a_ia(amb):
    amb.ia = None
    corpo = amb.ler().json()

    assert (corpo["historico_id"], corpo["oferta"]) == (amb.historico_id, None)
    assert (corpo["ganhos"], corpo["perdidos"], corpo["aviso"]) == (3, 2, None)
    assert corpo["limite_de_tokens"] == LIMITE
    assert corpo["candidatos_omitidos"] == 0
    assert corpo["ultima"] is None
    contagens = por_criterio(corpo["contagens"])
    assert contagens["uf:um_de:RJ"] == {
        "criterio": "uf:um_de:RJ",
        "aviso": None,
        "ganhos": contagem(2, 0, 1),
        "perdidos": contagem(0, 2, 0),
    }
    assert contagens["uf:um_de:SP"]["ganhos"] == contagem(0, 2, 1)
    assert contagens["uf:um_de:SP"]["perdidos"] == contagem(2, 0, 0)
    assert contagens["telefone:presente"]["ganhos"]["presentes"] == 1
    assert corpo["empresas"] == [
        {
            "linha": 2,
            "resultado": "ganho",
            "referencia": DA_BASE,
            "company_id": "emp-a",
        },
        {
            "linha": 3,
            "resultado": "ganho",
            "referencia": DOMINIO,
            "company_id": "emp-b",
        },
        {
            "linha": 4,
            "resultado": "ganho",
            "referencia": DO_CATALOGO,
            "company_id": None,
        },
        {"linha": 5, "resultado": "perdido", "referencia": SP_1, "company_id": "emp-c"},
        {"linha": 6, "resultado": "perdido", "referencia": SP_2, "company_id": "emp-d"},
    ]


def test_proposta_web_site_de_empresa_com_unidade_leva_o_id_da_empresa(amb):
    amb.c.unidade("u-b", empresa="emp-b")

    empresas = amb.ler().json()["empresas"]

    assert [e["company_id"] for e in empresas if e["linha"] == 3] == ["emp-b"]


def test_proposta_web_post_grava_so_os_criterios_e_refaz_o_resto(amb):
    antes = amb.banco(menos=("icp_historico_proposta",))

    resposta = amb.pedir()

    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    tentativa = corpo.pop("tentativa")
    assert (tentativa["codigo"], tentativa["tentativas"]) == ("proposta", 1)
    assert 0 < tentativa["tokens_reservados"] <= LIMITE
    assert corpo == amb.ler().json()
    ultima = corpo["ultima"]
    assert ultima["modelo"] == MODELO
    assert ultima["parametros_versao"] == "h1"
    assert ultima["criado_em"] == "2026-12-28T12:00:00+00:00"
    criterios = por_criterio(ultima["criterios"])
    assert criterios["uf:um_de:RJ"] == {
        "criterio": "uf:um_de:RJ",
        "papel": "obrigatorio",
        "justificativa": JUSTIFICATIVA,
        "aviso": None,
        "ganhos": contagem(2, 0, 1, [2, 4]),
        "perdidos": contagem(0, 2, 0, []),
    }
    assert criterios["uf:um_de:SP"]["perdidos"] == contagem(2, 0, 0, [5, 6])
    fracos = [c for c in ultima["criterios"] if c["aviso"] == "insuficiente"]
    assert fracos == ultima["criterios"][2:]
    assert all(c["papel"] is None and c["justificativa"] is None for c in fracos)
    assert ultima["teste"] == {
        "aviso": None,
        "ganhos": {"total": 3, "passam": 2, "barrados": 0, "sem_dado": 1},
        "perdidos": {"total": 2, "passam": 0, "barrados": 2, "sem_dado": 0},
    }
    with ArmazenamentoSqlite.abrir(amb.c.pasta) as arm:
        gravado = arm.tx.execute(
            "SELECT numero, criterios FROM icp_historico_proposta"
        ).fetchall()
    assert [x[0] for x in gravado] == [1]
    assert [set(c) for c in json.loads(gravado[0][1])] == [
        {"criterio", "papel", "justificativa"}
    ] * 2
    # Nenhuma versão de ICP nasce nem muda: fora da tabela da proposta, o banco é o mesmo.
    assert amb.banco(menos=("icp_historico_proposta",)) == antes


def test_proposta_web_teste_e_o_mesmo_de_uma_versao_salva_com_os_criterios(amb):
    teste = amb.pedir().json()["ultima"]["teste"]
    amb.c.icp("uf:um_de:RJ", impeditivos=("uf:um_de:SP",))

    salva = amb.web.get("/api/icp/historico/teste", params={"versao": 1}).json()

    for grupo in ("ganhos", "perdidos"):
        assert teste[grupo] == {k: salva[grupo][k] for k in teste[grupo]}


def test_proposta_web_teste_aplica_o_impeditivo_sozinho(amb):
    # Sem obrigatório, só o impeditivo barra os perdidos: tirá-lo da conta muda o teste.
    amb.ia.escolhas = [("uf:um_de:SP", "impeditivo")]

    resposta = amb.pedir()

    assert resposta.status_code == 200, resposta.text
    assert resposta.json()["ultima"]["teste"] == {
        "aviso": None,
        "ganhos": {"total": 3, "passam": 2, "barrados": 0, "sem_dado": 1},
        "perdidos": {"total": 2, "passam": 0, "barrados": 2, "sem_dado": 0},
    }


def test_proposta_web_base_mudou_refaz_contagens_e_mantem_a_proposta(amb):
    antes = amb.pedir().json()["ultima"]

    amb.c.empresa("emp-e")
    unidade = amb.c.unidade("u-e", empresa="emp-e", cnpj=DO_CATALOGO)
    amb.c.cadastro(unidade, DO_CATALOGO, uf="SP")
    corpo = amb.ler().json()
    depois = corpo["ultima"]

    sp = por_criterio(depois["criterios"])["uf:um_de:RJ"]
    assert (sp["ganhos"], sp["perdidos"]) == (
        contagem(1, 1, 1, [2]),
        contagem(0, 2, 0, []),
    )
    assert por_criterio(corpo["contagens"])["uf:um_de:RJ"]["ganhos"] == contagem(
        1, 1, 1
    )
    assert [e["company_id"] for e in corpo["empresas"] if e["linha"] == 4] == ["emp-e"]
    assert depois["teste"]["ganhos"] == {
        "total": 3,
        "passam": 1,
        "barrados": 1,
        "sem_dado": 1,
    }
    texto = ("criterio", "papel", "justificativa")
    assert [
        [c[k] for k in texto] for c in depois["criterios"] if c["papel"] is not None
    ] == [[c[k] for k in texto] for c in antes["criterios"] if c["papel"] is not None]


def test_proposta_web_criterio_escolhido_que_perde_amostra_aparece_uma_vez(amb):
    amb.pedir()
    muitos = parametros()
    muitos.parametros.minimo_amostra = 50
    servico = amb.novo_servico(lambda: None)
    servico = replace(servico, parametros=muitos)

    criterios = servico.ler_proposta(None).ultima.criterios

    textos = [c.criterio for c in criterios]
    assert len(textos) == len(set(textos))
    assert [(c.papel, c.aviso) for c in criterios[:2]] == [
        ("obrigatorio", "insuficiente"),
        ("impeditivo", "insuficiente"),
    ]


def test_proposta_web_ultima_e_por_oferta_e_a_mais_nova(amb):
    amb.pedir()
    amb.ia.escolhas = [("uf:um_de:RJ", "opcional")]
    amb.pedir()

    assert [
        (c["criterio"], c["papel"])
        for c in amb.ler().json()["ultima"]["criterios"]
        if c["papel"] is not None
    ] == [("uf:um_de:RJ", "opcional")]
    da_oferta = amb.ler(oferta=OFERTA).json()
    assert da_oferta["ultima"] is None
    assert (da_oferta["ganhos"], da_oferta["perdidos"]) == (1, 1)
    assert [e["linha"] for e in da_oferta["empresas"]] == [7, 8]


@pytest.mark.parametrize(
    ("resposta", "codigo"),
    [
        (
            RespostaDaPropostaICP(
                criterios=[
                    Escolha(candidato="c999", papel="opcional", justificativa="Ok.")
                ]
            ),
            "candidato_desconhecido",
        ),
        ({"criterios": [], "ganhos": 99}, "resposta_invalida"),
        (
            {
                "criterios": [
                    {
                        "candidato": "c1",
                        "papel": "opcional",
                        "justificativa": "Ok.",
                        "empresa": "emp-z",
                    }
                ]
            },
            "resposta_invalida",
        ),
    ],
    ids=["candidato-inexistente", "contagem-da-ia", "empresa-da-ia"],
)
def test_proposta_web_resposta_recusada_nao_grava(amb, resposta, codigo):
    anterior = amb.pedir().json()["ultima"]
    amb.ia.resposta = resposta

    corpo = amb.pedir().json()

    assert corpo["tentativa"]["codigo"] == codigo
    assert corpo["ultima"] == anterior
    assert amb.gravadas() == 1


def test_proposta_web_uma_por_vez_e_a_trava_solta(amb):
    entrou, soltar = threading.Event(), threading.Event()

    def segurar():
        entrou.set()
        assert soltar.wait(30)

    amb.ia.antes = segurar
    primeira = []
    fio = threading.Thread(target=lambda: primeira.append(amb.pedir()))
    fio.start()
    try:
        assert entrou.wait(30)
        recusa(amb.pedir(), 409, "proposta_em_andamento")
        # A leitura não espera a proposta: nada do banco fica preso durante a chamada.
        assert amb.ler().status_code == 200
    finally:
        soltar.set()
        fio.join(30)
    assert primeira[0].json()["tentativa"]["codigo"] == "proposta"
    amb.ia.antes = lambda: None
    assert amb.pedir().status_code == 200


def test_proposta_web_falha_do_provedor_solta_a_trava(amb):
    def cair():
        raise TimeoutError("sintético")

    amb.ia.antes = cair
    assert amb.pedir().json()["tentativa"]["codigo"] == "falha_do_provedor"
    assert amb.gravadas() == 0
    amb.ia.antes = lambda: None
    assert amb.pedir().json()["tentativa"]["codigo"] == "proposta"


def test_proposta_web_falha_ao_ler_a_resposta_sai_como_historico_falhou(
    amb, monkeypatch
):
    def quebrar(*_args, **_pedido):
        raise RuntimeError("detalhe-interno-marcado")

    with monkeypatch.context() as troca:
        troca.setattr(proposta_icp_ia, "validar_versao", quebrar)
        resposta = amb.pedir()

    recusa(resposta, 500, "historico_falhou")
    assert "detalhe-interno-marcado" not in resposta.text
    assert amb.gravadas() == 0
    assert amb.pedir().json()["tentativa"]["codigo"] == "proposta"


@pytest.mark.parametrize("acao", ["trocar", "remover", "trocar-com-falha"])
def test_proposta_web_historico_mudou_na_chamada_nao_grava(amb, acao):
    def mexer():
        if acao == "remover":
            amb.servico.remover(amb.historico_id)
            return
        amb.enviar(f"{DA_BASE},,ganho,outra,", substitui=amb.historico_id)
        if acao == "trocar-com-falha":
            raise TimeoutError("sintético")

    amb.ia.antes = mexer

    recusa(amb.pedir(), 409, "historico_mudou")
    assert amb.gravadas() == 0


def test_proposta_web_sem_ia_conta_e_recusa_o_pedido(amb, tmp_path):
    servico = amb.novo_servico(lambda: None)
    app = criar_app(tmp_path / "outra", dist=tmp_path / "dist", historico_icp=servico)
    web = TestClient(app)

    assert web.get(ROTA).json()["contagens"]
    recusa(web.post(ROTA, json={"limite_de_tokens": LIMITE}), 503, "ia_indisponivel")


@pytest.mark.parametrize("limite", [LIMITE + 1, 0, -1])
def test_proposta_web_limite_invalido_nao_chama_a_ia(amb, limite):
    amb.ia.antes = proibida

    recusa(amb.pedir(limite=limite), 422, "limite_invalido")
    assert amb.ia.enviado == []


@pytest.mark.parametrize(
    "corpo",
    [
        {"limite_de_tokens": "valor-marcado-1"},
        {"limite_de_tokens": True},
        {"limite_de_tokens": 10, "extra": "valor-marcado-1"},
        {"oferta": 7, "limite_de_tokens": 10},
        {},
    ],
)
def test_proposta_web_pedido_invalido_nao_repete_o_valor(amb, corpo):
    resposta = amb.web.post(ROTA, json=corpo)

    recusa(resposta, 422, "pedido_invalido")
    assert "valor-marcado-1" not in resposta.text
    assert amb.ia.enviado == []


def test_proposta_web_outra_origem_nao_pede_proposta_sem_preflight(amb):
    resposta = amb.web.post(
        ROTA,
        content=json.dumps({"limite_de_tokens": LIMITE}),
        headers={"content-type": "text/plain"},
    )

    assert resposta.status_code in (415, 422), resposta.text
    assert amb.ia.enviado == []


@pytest.mark.parametrize("metodo", ["get", "post"])
def test_proposta_web_historico_e_oferta_inexistentes(amb, metodo):
    def chamar():
        if metodo == "get":
            return amb.ler(oferta="valor-marcado-2")
        return amb.pedir(oferta="valor-marcado-2")

    resposta = chamar()
    recusa(resposta, 404, "oferta_inexistente")
    assert "valor-marcado-2" not in resposta.text
    amb.servico.remover(amb.historico_id)
    recusa(chamar(), 404, "historico_inexistente")


def test_proposta_web_sem_banco_ligado(tmp_path):
    web = TestClient(criar_app(tmp_path / "saida", dist=tmp_path / "dist"))

    recusa(web.get(ROTA), 503, "historico_indisponivel")
    recusa(web.post(ROTA, json={"limite_de_tokens": 1}), 503, "historico_indisponivel")


def test_proposta_web_oferta_sem_linha_ligada_nao_chama_a_ia(amb):
    amb.enviar(f"{cnpj_sintetico(99)},,ganho,solta,", substitui=amb.historico_id)
    amb.ia.antes = proibida

    resposta = amb.pedir(oferta="solta")
    corpo = resposta.json()
    assert resposta.status_code == 200, resposta.text

    assert corpo["tentativa"]["codigo"] == "sem_candidato"
    assert (corpo["oferta"], corpo["ganhos"], corpo["contagens"]) == ("solta", 0, [])
    assert corpo["empresas"] == []


def test_proposta_web_texto_da_ia_e_logs_sem_dado_de_identificacao(amb, caplog):
    caplog.set_level(logging.DEBUG)

    amb.pedir()
    amb.pedir(oferta=OFERTA)

    enviado = "".join(amb.ia.enviado)
    marcas = (DA_BASE, DO_CATALOGO, SP_1, SP_2, DOMINIO, OFERTA, FONE, EMAIL, "emp-a")
    assert amb.ia.enviado
    for marca in marcas:
        assert marca not in enviado
        assert marca not in caplog.text
    assert '"linha' not in enviado
    bloco = amb.ia.enviado[0].rsplit(proposta_icp_ia.TAG_ABRE, 1)[1]
    dados = json.loads(bloco.split(proposta_icp_ia.TAG_FECHA)[0])
    assert set(dados) == {"ganhos", "perdidos", "candidatos"}
    assert {k for c in dados["candidatos"] for k in c} == {
        "id",
        "criterio",
        "ganhos",
        "perdidos",
        "papeis_permitidos",
    }


class _Falha:
    def __init__(self, erro):
        self.erro = erro

    def ler_proposta(self, oferta):
        raise self.erro

    def propor(self, oferta, limite_de_tokens):
        raise self.erro


def test_proposta_web_cada_rota_responde_o_que_o_openapi_declara(amb, tmp_path):
    spec = amb.app.openapi()
    vistos = {}

    def ver(metodo, resposta, codigo):
        assert resposta.status_code == codigo, resposta.text
        conferir(spec, resposta, metodo, ROTA, vistos)

    ver("get", amb.ler(), 200)
    ver("post", amb.pedir(), 200)
    ver("get", amb.ler(), 200)
    ver("get", amb.ler(oferta="nenhuma"), 404)
    ver("post", amb.pedir(oferta="nenhuma"), 404)
    ver("post", amb.pedir(limite=0), 422)
    amb.ia.antes = lambda: amb.servico.remover(amb.historico_id)
    ver("post", amb.pedir(), 409)
    for erro, codigo in ((ErroPersistencia("x"), 500), (BancoOcupado("x"), 503)):
        app = criar_app(
            tmp_path / "falha", dist=tmp_path / "dist", historico_icp=_Falha(erro)
        )
        web = TestClient(app)
        ver("get", web.get(ROTA), codigo)
        ver("post", web.post(ROTA, json={"limite_de_tokens": 1}), codigo)

    declarados = {
        (metodo, ROTA): set(operacao["responses"])
        for metodo, operacao in spec["paths"][ROTA].items()
    }
    # A oferta é texto livre: o 422 do GET só existe no lugar do formato padrão do FastAPI.
    declarados["get", ROTA] -= {"422"}
    assert vistos == declarados


def test_proposta_web_raio_x_web_liga_a_ia_da_analise(tmp_path, monkeypatch):
    chamadas = []

    def simulada(sistema, usuario, esquema, modelo, **pedido):
        chamadas.append(modelo)
        return RespostaDaPropostaICP(criterios=[])

    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-sintetica-de-teste")
    monkeypatch.setattr("raio_x.provedores_ia.executar_estruturado", simulada)
    monkeypatch.setattr("raio_x.analise.cliente_anthropic", lambda: None)
    raiz = tmp_path / "catalogo"
    catalogo.publicar(
        raiz,
        estabelecimentos=tuple(
            estabelecimento(n, cnpj=cnpj_sintetico(n), uf="RJ") for n in range(1, 21)
        ),
        fonte_estabelecimentos=FONTE_RFB,
    )
    saida = tmp_path / "saida"
    servico = cli.ligar_historico(saida, catalogo=str(raiz))
    assert isinstance(servico, HistoricoComProposta)
    linhas = [
        f"{cnpj_sintetico(n)},,{'ganho' if n <= 10 else 'perdido'},,"
        for n in range(1, 21)
    ]
    servico.enviar(csv(*linhas), None)
    web = TestClient(criar_app(saida, dist=saida / "dist", historico_icp=servico))

    corpo = web.post(ROTA, json={"limite_de_tokens": LIMITE}).json()

    assert corpo["tentativa"]["codigo"] == "sem_proposta"
    assert corpo["ia_configurada"] is True
    assert len(chamadas) == 1 and chamadas[0]


def test_proposta_web_outro_workspace_nao_le_nem_grava(amb):
    amb.pedir()

    with ArmazenamentoSqlite.abrir(amb.c.pasta) as arm:
        repositorio = HistoricoSqlite(arm)
        assert (
            repositorio.ler_ultima_proposta("ws-outro", amb.historico_id, None) is None
        )
        gravada = repositorio.gravar_proposta(
            "ws-outro",
            amb.historico_id,
            None,
            criado_em="2026-12-28T12:00:00+00:00",
            modelo=MODELO,
            parametros_versao="h1",
            criterios=[],
        )
    assert gravada is False
    assert amb.gravadas() == 1
