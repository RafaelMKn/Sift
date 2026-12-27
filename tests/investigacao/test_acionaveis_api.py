"""Acionáveis na ordem do ranking, sobre uma análise real com site simulado (#481).

Todos os dados são inventados para o teste.
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from catalogo_sintetico import cnpj_sintetico, estabelecimento
from duravel_sintetico import WS
from fastapi.testclient import TestClient
from prospeccao_sintetica import dados_do_candidato, gravar_prospeccao
from test_analise_duravel import OFERTAS, Ia, relogio
from test_investigacao_servico import A, B, C, P, Servidor, novo_servico, servico, site
from test_qualificacao_servico import CASOS, TELEFONE, Cenario, pagina

from raio_x.catalogo import Estabelecimento, fonte_rfb
from raio_x.cli import _app_da_web, _qualificacao_das_listas, ligar_listas
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.empresas import Alvo
from raio_x.execucao.analise import ServicoAnalise
from raio_x.execucao.cadastro import LinhaDoCadastro
from raio_x.execucao.investigacao_modelo import OrcamentoDaInvestigacao
from raio_x.execucao.qualificacao import ServicoQualificacao
from raio_x.listas.servico import ProspeccaoCongelada
from raio_x.qualificacao import Icp
from raio_x.qualificacao.servico import HistoricoDeQualificacoes
from raio_x.ranking.servico import HistoricoDeRankings
from raio_x.ranking.tipos import Pesos, RankingPolicy
from raio_x.web.app import criar_app
from raio_x.web.listas import MAXIMO_DE_LEADS

pytestmark = pytest.mark.integracao

ROTA = "/api/listas/lista-1"


@pytest.fixture
def saida(tmp_path):
    return tmp_path / "saida"


@pytest.fixture
def arm(saida):
    armazenamento = ArmazenamentoSqlite.abrir(pasta_do_banco(saida))
    yield armazenamento
    armazenamento.fechar()


def app_ligada(saida, c):
    """A aplicação com a ligação real da `cli`, no relógio do cenário."""
    ligacao = _qualificacao_das_listas(saida, WS, agora=c.agora)
    base = ligar_listas(saida, WS, **ligacao)
    return criar_app(saida, dist=saida / "dist", listas=base)


def cliente_com_lista(saida, c) -> TestClient:
    cliente = TestClient(app_ligada(saida, c))
    nova = {"list_id": "lista-1", "nome": "Lista sintética", "oferta_id": "oferta"}
    assert cliente.post("/api/listas", json=nova).status_code == 200
    lead = {"alvo_tipo": c.alvo.tipo, "alvo_id": c.alvo.id, "escopo": "geral"}
    pedido = {"motivo": "selecao", "leads": [lead]}
    assert cliente.post(ROTA + "/leads", json=pedido).status_code == 200
    return cliente


def lidos(cliente, **filtros):
    resposta = cliente.get(ROTA + "/acionaveis", params=filtros)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


@pytest.fixture(autouse=True)
def ofertas_do_cenario(monkeypatch):
    """A `cli` passa a ler as ofertas do cenário, no lugar das do Portfólio."""
    cenarios: list[Cenario] = []
    monkeypatch.setattr(
        "raio_x.cli._ofertas_do_portfolio",
        lambda *_: lambda: list(cenarios[-1].ofertas),
    )
    return cenarios


@pytest.fixture
def montar(arm, ofertas_do_cenario):
    def montar(**opcoes):
        c = Cenario(arm, **opcoes)
        ofertas_do_cenario.append(c)
        return c

    return montar


def test_issue_481_com_os_oito_gates_o_lead_aparece_com_posicao(saida, montar):
    c = montar()
    c.ativar_icp()
    c.qualificar()
    c.servico.ranquear("oferta")
    corpo = lidos(cliente_com_lista(saida, c))
    [lead] = corpo["acionaveis"]
    assert (lead["alvo_id"], lead["posicao"], corpo["total"]) == (c.alvo.id, 1, 1)


@pytest.mark.parametrize("caso", CASOS)
def test_issue_481_um_gate_sem_passar_nao_aparece_nem_conta(saida, montar, caso):
    opcoes, preparar, _gate, _esperado = CASOS[caso]
    if "ia" in opcoes:
        opcoes = {**opcoes, "ia": opcoes["ia"]()}
    c = montar(**opcoes)
    preparar(c)
    c.qualificar()
    corpo = lidos(cliente_com_lista(saida, c))
    assert (corpo["acionaveis"], corpo["total"]) == ([], 0)


def test_issue_481_sem_icp_ativo_a_lista_fica_vazia(saida, montar):
    c = montar()
    corpo = lidos(cliente_com_lista(saida, c))
    assert (corpo["acionaveis"], corpo["total"]) == ([], 0)


def test_issue_481_sem_ranking_o_lead_vem_sem_posicao(saida, montar):
    c = montar()
    c.ativar_icp()
    c.qualificar()
    [lead] = lidos(cliente_com_lista(saida, c))["acionaveis"]
    assert lead["posicao"] is None


def test_issue_481_icp_novo_tira_o_antigo_ate_requalificar(saida, montar):
    c = montar()
    c.ativar_icp()
    c.qualificar()
    c.servico.ranquear("oferta")
    cliente = cliente_com_lista(saida, c)
    assert lidos(cliente)["total"] == 1
    c.ativar_icp("uf:um_de:RJ", "uf:um_de:RJ,SP", versao=2)
    assert lidos(cliente)["total"] == 0
    c.qualificar()
    [lead] = lidos(cliente)["acionaveis"]
    # O ranking gravado é da qualificação anterior: a posição não vale mais.
    assert lead["posicao"] is None


def _valor_do_bloqueio(arm, c, tipo):
    if tipo == "company":
        if c.alvo.tipo == "company":
            return c.alvo.id
        return arm.empresas.obter_estabelecimento(WS, c.alvo.id)["company_id"]
    if tipo == "establishment":
        return c.alvo.id
    return {
        "telefone": TELEFONE,
        "email": "contato@empresa.example",
        "dominio": "example.com",
    }[tipo]


@pytest.mark.parametrize(
    "tipo", ["company", "establishment", "telefone", "email", "dominio"]
)
def test_issue_481_bloquear_tira_e_desfazer_devolve(saida, arm, montar, tipo):
    c = montar(pag=pagina(email="contato@empresa.example"))
    c.ativar_icp()
    c.qualificar()
    cliente = cliente_com_lista(saida, c)
    assert lidos(cliente)["total"] == 1
    if tipo == "establishment" and c.alvo.tipo != "establishment":
        pytest.fail("o cenário não tem unidade")
    valor = _valor_do_bloqueio(arm, c, tipo)
    pedido = {"tipo": tipo, "valor": valor, "motivo": "pedido_do_contato"}
    feito = cliente.post("/api/bloqueios", json=pedido)
    assert feito.status_code == 200, feito.text
    corpo = lidos(cliente)
    assert (corpo["acionaveis"], corpo["nao_conferidos"], corpo["total"]) == ([], [], 0)
    url = f"/api/bloqueios/{feito.json()['bloqueio_id']}/desfazer"
    assert cliente.post(url).status_code == 200
    c.qualificar()  # o que o worker faz depois de um desbloqueio
    assert lidos(cliente)["total"] == 1


def test_issue_481_resposta_e_log_sem_valor_de_contato(saida, montar, caplog):
    c = montar(pag=pagina(email="contato@empresa.example"))
    c.ativar_icp()
    c.qualificar()
    cliente = cliente_com_lista(saida, c)
    with caplog.at_level("DEBUG"):
        texto = cliente.get(ROTA + "/acionaveis").text
    assert '"total":1' in texto
    for marca in (TELEFONE, "+551155550101", "contato@empresa.example"):
        assert marca not in texto + caplog.text


@pytest.mark.parametrize("com_catalogo", [False, True])
def test_issue_481_o_app_da_web_responde_os_acionaveis(
    tmp_path, monkeypatch, com_catalogo
):
    """Falha se a ligação da `cli` sair de um dos dois ramos de `_app_da_web`."""
    monkeypatch.undo()
    monkeypatch.delenv("SIFT_CATALOGO_RAIZ", raising=False)
    saida = tmp_path / "web"
    catalogo = str(tmp_path / "catalogo") if com_catalogo else None
    a = SimpleNamespace(
        saida=str(saida), catalogo=catalogo, host="127.0.0.1", ler_sites=False
    )
    cliente = TestClient(_app_da_web(a, None), base_url="http://127.0.0.1")
    nova = {"list_id": "lista-1", "nome": "Lista sintética", "oferta_id": "oferta"}
    assert cliente.post("/api/listas", json=nova).status_code == 200
    assert lidos(cliente)["total"] == 0


def test_issue_481_os_erros_da_lista_de_prospeccao_usam_o_corpo_das_listas(
    saida, montar
):
    esquema = app_ligada(saida, montar()).openapi()
    respostas = esquema["paths"]["/api/listas/de-prospeccao"]["post"]["responses"]
    assert set(respostas) == {"200", "404", "409", "422", "500", "503"}
    for status, resposta in respostas.items():
        if status == "200":
            continue
        corpo = resposta["content"]["application/json"]["schema"]
        assert corpo == {"$ref": "#/components/schemas/RespostaDeErroDasListas"}


DOMINIOS = (A, B, C)
CNPJS = tuple(cnpj_sintetico(n) for n in (374, 375, 376))


class Varios(Cenario):
    """Três alvos com CNPJ e site, investigados e analisados de verdade."""

    def __init__(self, arm, *, ufs=("RJ", "RJ", "RJ"), analisar=True, extras=()):
        self.arm, self.ofertas = arm, OFERTAS
        self.agora = agora = relogio()
        self.linhas, candidatos, paginas = {}, [], {}
        for n, (cnpj, dominio, uf) in enumerate(
            zip(CNPJS, DOMINIOS, ufs, strict=True), 1
        ):
            nome = f"Oficina Modelo {n}"
            self.linhas[cnpj] = LinhaDoCadastro(
                Estabelecimento(
                    **estabelecimento(
                        373 + n,
                        nome_empresarial=nome,
                        uf=uf,
                        situacao_cadastral="ativa",
                    )
                ),
                fonte=fonte_rfb("").fonte,
                versao_fonte="2026-11",
            )
            dados = dados_do_candidato(n)
            dados["candidato"].update(cnpj=cnpj, dominio=dominio, uf=uf, nome=nome)
            candidatos.append((f"osm:node:{n}", dados))
            paginas[dominio] = pagina(
                legalName=nome,
                taxID=cnpj,
                telephone=f"(11) 5555-010{n}",
                **dict(extras).get(n, {}),
            )
        gravar_prospeccao(arm, WS, candidatos=candidatos)
        self.runs = [
            run
            for _, run in novo_servico(arm, None, WS)
            .selecionar(P, modo="automatica", identidades=None)
            .execucoes
        ]
        s = servico(arm, Servidor(**paginas), agora=agora, ia_com_limite=True)
        s.iniciar(
            P,
            orcamento=OrcamentoDaInvestigacao(8, 30 * 1024**2, 400_000),
            sites=[site(n, d) for n, d in enumerate(DOMINIOS, 1)],
        )
        for run in self.runs:
            s.executar(run)
        self.ia = Ia()
        if analisar:
            self.analisar()
        self.servico = ServicoQualificacao(
            arm,
            WS,
            ofertas=lambda: self.ofertas,
            fonte_restrita=lambda _: False,
            agora=agora,
        )
        self.historico = HistoricoDeQualificacoes(
            arm.qualificacoes, lambda _ws, r: r, agora=agora
        )
        self.alvos = sorted(
            (
                Alvo(*linha)
                for linha in arm.tx.execute(
                    "SELECT DISTINCT alvo_tipo, alvo_id FROM claim"
                )
            ),
            key=lambda a: (a.tipo, a.id),
        )

    def analisador(self):
        return ServicoAnalise(
            self.arm,
            WS,
            ofertas=lambda: self.ofertas,
            fonte_restrita=lambda _: False,
            ia=lambda: self.ia.ia,
            agora=self.agora,
            ler_cadastro=lambda: nullcontext(self.linhas.get),
        )

    def analisar(self):
        analise = self.analisador()
        for _ in range(10 * len(CNPJS)):
            if (run := analise.pendente()) is None:
                return
            analise.executar(run)
        raise AssertionError("a análise não termina")

    def qualificar(self):
        return [self.servico.qualificar(a, "oferta") for a in self.alvos]


@pytest.fixture
def tres(arm, ofertas_do_cenario):
    def tres(**opcoes):
        c = Varios(arm, **opcoes)
        ofertas_do_cenario.append(c)
        return c

    return tres


def cliente_com_varios(saida, c, alvos=None) -> TestClient:
    cliente = TestClient(app_ligada(saida, c))
    nova = {"list_id": "lista-1", "nome": "Lista sintética", "oferta_id": "oferta"}
    assert cliente.post("/api/listas", json=nova).status_code == 200
    incluir(cliente, c.alvos if alvos is None else alvos)
    return cliente


def incluir(cliente, alvos):
    leads = [{"alvo_tipo": a.tipo, "alvo_id": a.id, "escopo": "geral"} for a in alvos]
    pedido = {"motivo": "selecao", "leads": leads}
    assert cliente.post(ROTA + "/leads", json=pedido).status_code == 200


def prontos(c):
    c.ativar_icp("uf:um_de:RJ,SP")
    c.qualificar()


def ids(corpo):
    return [lead["alvo_id"] for lead in corpo["acionaveis"]]


def paginas(cliente, **filtros):
    """Todas as páginas, de um em um."""
    leads, totais, cursor = [], set(), None
    while True:
        extra = {} if cursor is None else {"depois": cursor}
        corpo = lidos(cliente, limite=1, **filtros, **extra)
        leads += ids(corpo)
        totais.add(corpo["total"])
        cursor = corpo["proxima"]
        if cursor is None:
            return leads, totais


def test_issue_481_a_ordem_e_a_do_ranking_vigente_com_empate(saida, tres):
    c = tres()
    prontos(c)
    ordem = c.servico.ranquear("oferta").ranking.resultado.ordem
    assert len(ordem) == 3
    corpo = lidos(cliente_com_varios(saida, c))
    assert ids(corpo) == [x.unidade.alvo.id for x in ordem]
    assert [lead["posicao"] for lead in corpo["acionaveis"]] == [1, 2, 3]


@pytest.mark.parametrize("filtros", [{}, {"uf": "rj"}])
def test_issue_481_total_e_a_soma_das_paginas(saida, tres, filtros):
    c = tres(ufs=("RJ", "SP", "RJ"))
    prontos(c)
    c.servico.ranquear("oferta")
    cliente = cliente_com_varios(saida, c)
    inteira = ids(lidos(cliente, **filtros))
    leads, totais = paginas(cliente, **filtros)
    assert leads == inteira
    assert totais == {len(inteira)} == {2 if filtros else 3}


def test_issue_481_filtros_de_nome_uf_e_entrega(saida, tres):
    c = tres(ufs=("RJ", "SP", "RJ"))
    prontos(c)
    cliente = cliente_com_varios(saida, c)
    todos = lidos(cliente)["acionaveis"]
    assert len(todos) == 3
    [de_sp] = lidos(cliente, uf="SP")["acionaveis"]
    [dois] = lidos(cliente, q="modélo  2")["acionaveis"]
    assert de_sp["alvo_id"] == dois["alvo_id"]
    assert lidos(cliente, q="inexistente")["total"] == 0
    assert lidos(cliente, q="...")["total"] == 0
    assert lidos(cliente, uf="AC")["total"] == 0
    lead = {k: dois[k] for k in ("alvo_tipo", "alvo_id", "escopo")}
    feito = cliente.post(ROTA + "/entregas", json={"leads": [lead]})
    assert feito.status_code == 200, feito.text
    assert ids(lidos(cliente, ja_entregue=True)) == [dois["alvo_id"]]
    assert lidos(cliente, ja_entregue=False)["total"] == 2
    assert lidos(cliente, ja_entregue=False, uf="SP")["total"] == 0
    assert cliente.get(ROTA + "/acionaveis?uf=Rio").status_code == 422


@pytest.mark.parametrize("mudanca", ["lista", "ranking", "filtro"])
def test_issue_481_cursor_de_antes_de_uma_mudanca_e_recusado(saida, tres, mudanca):
    c = tres()
    prontos(c)
    cliente = cliente_com_varios(saida, c, c.alvos)
    primeira = lidos(cliente, limite=1)
    cursor = primeira["proxima"]
    filtros = {"limite": 1, "depois": cursor}
    if mudanca == "lista":
        lead = primeira["acionaveis"][0]
        pedido = {
            "motivo": "correcao",
            "leads": [{k: lead[k] for k in ("alvo_tipo", "alvo_id", "escopo")}],
        }
        assert cliente.post(ROTA + "/retiradas", json=pedido).status_code == 200
    elif mudanca == "ranking":
        c.servico.ranquear("oferta")
    else:
        filtros["uf"] = "RJ"
    resposta = cliente.get(ROTA + "/acionaveis", params=filtros)
    assert resposta.status_code == 409, resposta.text
    assert resposta.json()["detail"]["codigo"] == "cursor_desatualizado"


def test_issue_481_outro_workspace_nao_aparece_nem_conta(saida, tres):
    c = tres()
    prontos(c)
    cliente_com_varios(saida, c)
    outro = TestClient(
        criar_app(
            saida,
            dist=saida / "dist",
            listas=ligar_listas(
                saida,
                "ws-outro",
                **_qualificacao_das_listas(saida, "ws-outro", agora=c.agora),
            ),
        )
    )
    assert outro.get(ROTA + "/acionaveis").status_code == 404
    nova = {"list_id": "lista-1", "nome": "Lista sintética", "oferta_id": "oferta"}
    assert outro.post("/api/listas", json=nova).status_code == 200
    corpo = lidos(outro)
    assert (corpo["acionaveis"], corpo["total"]) == ([], 0)


def test_issue_481_o_limite_nao_muda_as_consultas(saida, tres, monkeypatch):
    c = tres()
    prontos(c)
    c.servico.ranquear("oferta")
    cliente = cliente_com_varios(saida, c)
    consultas: list[str] = []
    abrir = ArmazenamentoSqlite.abrir

    def contando(pasta):
        armazenamento = abrir(pasta)
        armazenamento.tx.set_trace_callback(consultas.append)
        return armazenamento

    monkeypatch.setattr(ArmazenamentoSqlite, "abrir", contando)
    medidas = {}
    for limite in (1, 3):
        consultas.clear()
        assert len(lidos(cliente, limite=limite)["acionaveis"]) == limite
        medidas[limite] = len(consultas)
    assert medidas[1] == medidas[3]
    # Os bloqueios têm uma leitura a mais, fixa por página: a do nome da empresa (#463).
    for tabela, teto in (("contact_block", 3), ("ranking_result", 2)):
        vezes = [s for s in consultas if f"FROM {tabela} " in s]
        assert len(vezes) <= teto, vezes


ROTA_DE_PROSPECCAO = "/api/listas/de-prospeccao"
PEDIDO = {
    "list_id": "lista-p",
    "nome": "Lista da prospecção",
    "oferta_id": "oferta",
    "prospecting_run_id": P,
}


def de_prospeccao(cliente, **troca):
    return cliente.post(ROTA_DE_PROSPECCAO, json={**PEDIDO, **troca})


def recusa(resposta, status, codigo):
    assert resposta.status_code == status, resposta.text
    assert resposta.json()["detail"]["codigo"] == codigo


def listas_gravadas(arm):
    return [x[0] for x in arm.tx.execute("SELECT list_id FROM lead_list")]


def test_issue_481_lista_de_prospeccao_concluida_tem_os_mesmos_leads(saida, tres):
    c = tres()
    prontos(c)
    c.analisar()  # a requalificação que o ICP pede
    cliente = TestClient(app_ligada(saida, c))
    resposta = de_prospeccao(cliente)
    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    assert (corpo["criada"], corpo["leads"], corpo["sem_qualificacao"]) == (True, 3, 0)
    leads = cliente.get("/api/listas/lista-p/acionaveis").json()["acionaveis"]
    assert sorted(x["alvo_id"] for x in leads) == [a.id for a in c.alvos]
    assert {x["escopo"] for x in leads} == {"padrao"}
    repetida = de_prospeccao(cliente).json()
    assert (repetida["criada"], repetida["leads"]) == (False, 3)

    # Retirado não volta, e o pedido igual continua valendo, mesmo com o bloqueio
    # pedindo uma requalificação.
    lead = {"alvo_tipo": c.alvos[0].tipo, "alvo_id": c.alvos[0].id, "escopo": "padrao"}
    retirada = {"motivo": "correcao", "leads": [lead]}
    url = "/api/listas/lista-p/retiradas"
    assert cliente.post(url, json=retirada).status_code == 200
    bloqueio = {"tipo": "telefone", "valor": "(11) 5555-0199", "motivo": "correcao"}
    bloqueio["motivo"] = "pedido_do_contato"
    assert cliente.post("/api/bloqueios", json=bloqueio).status_code == 200
    assert de_prospeccao(cliente).json()["criada"] is False
    corpo = cliente.get("/api/listas/lista-p/acionaveis").json()
    assert lead["alvo_id"] not in ids(corpo)

    recusa(de_prospeccao(cliente, nome="Outro nome"), 409, "lista_ja_existe")
    recusa(de_prospeccao(cliente, oferta_id="outra"), 409, "lista_ja_existe")
    recusa(
        de_prospeccao(cliente, prospecting_run_id="p-nao"),
        404,
        "prospeccao_inexistente",
    )


def test_issue_481_mesmo_id_com_outra_lista_nao_grava(saida, tres, arm):
    c = tres()
    prontos(c)
    c.analisar()
    cliente = cliente_com_varios(saida, c)  # os mesmos alvos, entrados por seleção
    recusa(
        de_prospeccao(cliente, list_id="lista-1", nome="Lista sintética"),
        409,
        "lista_ja_existe",
    )


def test_issue_481_prospeccao_por_terminar_nao_vira_lista(saida, tres, arm):
    c = tres(analisar=False)
    cliente = TestClient(app_ligada(saida, c))
    # Investigação final, análise ainda por fazer.
    recusa(de_prospeccao(cliente), 409, "prospeccao_nao_concluida")
    analise = c.analisador()
    analise.executar(analise.pendente())
    recusa(de_prospeccao(cliente), 409, "prospeccao_nao_concluida")
    c.analisar()
    # Sem perfil ideal ativo não há qualificação gravada.
    recusa(de_prospeccao(cliente), 409, "prospeccao_sem_leads")
    c.ativar_icp("uf:um_de:RJ,SP")
    # A requalificação que o worker ainda vai criar.
    recusa(de_prospeccao(cliente), 409, "prospeccao_nao_concluida")
    assert c.analisador().pendente() is not None  # agora criada, na fila
    recusa(de_prospeccao(cliente), 409, "prospeccao_nao_concluida")
    assert listas_gravadas(arm) == []
    c.analisar()
    assert de_prospeccao(cliente).status_code == 200


def test_issue_481_dois_pedidos_iguais_ao_mesmo_tempo_criam_uma_lista(saida, tres, arm):
    c = tres()
    prontos(c)
    c.analisar()
    clientes = [TestClient(app_ligada(saida, c)) for _ in range(2)]
    with ThreadPoolExecutor(2) as juntos:
        respostas = list(juntos.map(de_prospeccao, clientes))
    assert [r.status_code for r in respostas] == [200, 200]
    assert sorted(r.json()["criada"] for r in respostas) == [False, True]
    assert listas_gravadas(arm) == ["lista-p"]


def test_issue_481_troca_de_pesos_muda_a_ordem(saida, tres):
    ufs = ("RJ", "SP", "MG")
    c = tres(ufs=ufs)
    cliente = cliente_com_varios(saida, c)

    def com_icp(versao, *opcionais):
        icp = Icp(WS, "icp", versao, ("uf:um_de:MG,RJ,SP",), opcionais=opcionais)
        c.historico.gravar_icp(icp)
        c.historico.ativar_icp(WS, "icp", versao, autor="pessoa")
        c.qualificar()
        c.servico.ranquear("oferta")

    # No empate a ordem é a do id: o critério opcional favorece os dois do fim.
    com_icp(1)
    empate = sorted(a.id for a in c.alvos)
    uf_de = {i: uf for uf in ufs for i in ids(lidos(cliente, uf=uf))}
    com_icp(2, f"uf:um_de:{uf_de[empate[1]]},{uf_de[empate[2]]}")
    rankings = HistoricoDeRankings(c.arm.rankings, agora=c.agora)
    nomes = ("fit", "icp_opcional", "forca_da_oportunidade", "cobertura")

    def com_pesos(versao, *pesos):
        politica = RankingPolicy(
            WS, "da-pessoa", versao, Pesos(**dict(zip(nomes, pesos, strict=True)))
        )
        rankings.gravar_pesos(politica)
        rankings.ativar_pesos(WS, "da-pessoa", versao, autor="pessoa")
        c.servico.ranquear("oferta")
        return ids(lidos(cliente))

    assert com_pesos(1, 0, 100, 0, 0) == [empate[1], empate[2], empate[0]]
    assert com_pesos(2, 100, 0, 0, 0) == empate


def _empresas(arm, numeros):
    """Empresas sintéticas sem qualificação: só servem para encher a lista."""
    alvos = []
    for n in numeros:
        id_ = f"empresa-{n:04d}"
        arm.empresas.inserir_company(
            WS, id_, "Empresa Sintética", None, "2026-01-01T00:00:00"
        )
        alvos.append(Alvo("company", id_))
    return alvos


def _cliente_com_prospeccoes(saida, arm, monkeypatch, alvos_por_prospeccao):
    """A rota e a transação reais; só a leitura da prospecção é de mentira."""

    def ler(_arm, _ws, p, _oferta_id, _agora):
        return ProspeccaoCongelada(True, tuple(alvos_por_prospeccao[p]), 0)

    monkeypatch.setattr("raio_x.cli._prospeccao_congelada", ler)
    monkeypatch.setattr(
        "raio_x.cli._ofertas_do_portfolio", lambda *_: lambda: ["oferta"]
    )
    base = ligar_listas(saida, WS, **_qualificacao_das_listas(saida, WS))
    return TestClient(criar_app(saida, dist=saida / "dist", listas=base))


def _chaves(cliente, list_id):
    ids_, depois = [], None
    while True:
        params = {"limite": 500} | ({"depois": depois} if depois else {})
        corpo = cliente.get(f"/api/listas/{list_id}/pesquisa", params=params).json()
        ids_ += [x["alvo_id"] for x in corpo["itens"]]
        if not (depois := corpo.get("proxima")):
            return set(ids_)


def test_issue_481_outra_prospeccao_no_mesmo_id_de_lista_recusada(
    saida, arm, monkeypatch
):
    alvos = {
        "p1": _empresas(arm, range(2)),
        "p2": _empresas(arm, range(2, 4)),
    }
    cliente = _cliente_com_prospeccoes(saida, arm, monkeypatch, alvos)
    pedido = {"list_id": "l", "nome": "Lista", "oferta_id": "oferta"}
    rota = "/api/listas/de-prospeccao"

    assert (
        cliente.post(rota, json=pedido | {"prospecting_run_id": "p1"}).status_code
        == 200
    )
    outra = cliente.post(rota, json=pedido | {"prospecting_run_id": "p2"})

    assert (outra.status_code, outra.json()["detail"]["codigo"]) == (
        409,
        "lista_ja_existe",
    )
    assert _chaves(cliente, "l") == {a.id for a in alvos["p1"]}


def test_issue_481_prospeccao_acima_do_limite_por_pedido_entra_inteira(
    saida, arm, monkeypatch
):
    alvos = {"p1": _empresas(arm, range(MAXIMO_DE_LEADS + 1))}
    cliente = _cliente_com_prospeccoes(saida, arm, monkeypatch, alvos)

    resposta = cliente.post(
        "/api/listas/de-prospeccao",
        json={
            "list_id": "l",
            "nome": "Lista",
            "oferta_id": "oferta",
            "prospecting_run_id": "p1",
        },
    )

    assert resposta.status_code == 200, resposta.text
    assert resposta.json()["leads"] == MAXIMO_DE_LEADS + 1
    assert len(_chaves(cliente, "l")) == MAXIMO_DE_LEADS + 1
