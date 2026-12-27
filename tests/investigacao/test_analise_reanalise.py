"""Reanálise quando o Portfólio muda (#326) e ressalvas 1, 3 e 6 do laudo do #423."""

import json
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace

import pytest
from analise_sintetica import TRECHO
from duravel_sintetico import WS
from fastapi.testclient import TestClient
from prospeccao_sintetica import publicar_catalogo
from test_analise_duravel import (
    PAGINA,
    Queda,
    contar,
    correr,
    investigar,
    relogio,
)
from test_investigacao_servico import P, Servidor, servico
from test_investigacao_web import pedido, selecionar

from raio_x import cli, proposicao_ia
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.erros import ConteudoVencido
from raio_x.execucao import reanalise
from raio_x.execucao.analise import ServicoAnalise
from raio_x.execucao.analise_passos import IA
from raio_x.execucao.investigacao import ServicoInvestigacao, TransporteDeTeste
from raio_x.execucao.prospeccao_modelo import ProspeccaoInexistente
from raio_x.oportunidades import OfertaAnalisada
from raio_x.web.app import criar_app
from raio_x.web.investigacoes import FabricaDeInvestigacao

pytestmark = pytest.mark.integracao

TOKENS = 400_000
A, B = "marca-oferta-a", "marca-oferta-b"
B2 = "marca-oferta-b-nova"


def oferta(oferta_id, marca, ws=WS):
    return OfertaAnalisada(
        ws, oferta_id, f"Produto {oferta_id}", "", "Ordenar", marca, "Pedidos", "v1"
    )


class Portfolio:
    def __init__(self, ws=WS):
        self.ofertas = [oferta("a", A, ws), oferta("b", B, ws)]

    def mudar(self, indice, marca):
        self.ofertas[indice] = replace(self.ofertas[indice], criterio_3=marca)


class Ia:
    """IA simulada: anota, por chamada, quais ofertas foram no pedido."""

    def __init__(self):
        self.pedidos = []
        self.ia = IA("anthropic", "simulado", self.fit, self.propor)

    def _anotar(self, tipo, texto):
        marcas = tuple(m for m in (A, B2, B) if f'"{m}"' in texto)
        self.pedidos.append((tipo, marcas))

    def fit(self, sistema, usuario):
        self._anotar("fit", usuario)
        contexto = usuario.split("(gerado pelo sistema):\n")[1]
        produtos = json.JSONDecoder().raw_decode(contexto)[0]["produtos"]
        return json.dumps(
            {
                "tipo_negocio": "saas",
                "potencial": {"nota": 30, "justificativa": "Equipe sintética"},
                "segmento_porte": {
                    "segmento": "Teste",
                    "porte": "micro",
                    "justificativa": "Exemplo",
                    "trecho": TRECHO,
                },
                "fit": [
                    {
                        "produto": p["nome"],
                        "estado": "pontuado",
                        "nota": 7,
                        "evidencias": [{"trecho": TRECHO}] * 2,
                    }
                    for p in produtos
                ],
            }
        )

    def propor(self, sistema, usuario, esquema, *args, **kwargs):
        self._anotar("proposta", usuario)
        return esquema.model_validate(
            {
                "hipotese": {
                    "texto": "A equipe pode organizar melhor os pedidos",
                    "claims": ["c1"],
                },
                "pergunta": {
                    "texto": "Como a equipe organiza os pedidos?",
                    "claims": ["c1"],
                },
                "condicoes": [],
                "contraindicacoes": [],
            }
        )


class Cena:
    """Uma investigação analisada com duas ofertas e a porta que reanalisa."""

    def __init__(self, arm, *, analisar=True):
        self.arm = arm
        self.agora = relogio()
        self.portfolio = Portfolio()
        self.ia = Ia()
        self.restrita = False
        self.rede = Servidor()
        self.run = investigar(arm, self.agora, tokens=TOKENS)
        if analisar:
            correr(self.analise())
            self.ia.pedidos.clear()

    def analise(self, arm=None, ws=WS):
        return ServicoAnalise(
            arm or self.arm,
            ws,
            ofertas=lambda: tuple(self.portfolio.ofertas),
            fonte_restrita=lambda _: self.restrita,
            ia=lambda: self.ia.ia,
            agora=self.agora,
        )

    def porta(self, arm=None):
        return servico(
            arm or self.arm,
            self.rede,
            agora=self.agora,
            analise=self.analise(arm),
        )

    def reanalisar(self, tokens=TOKENS):
        return self.porta().reanalisar(P, tokens=tokens)

    def correr(self):
        correr(self.analise())


def vigentes(arm):
    return {
        v["oferta_id"]: v["oportunidade_id"]
        for v in arm.oportunidades.listar_vigentes(WS)
    }


def livros(arm, prefixo):
    return [
        tuple(linha)
        for linha in arm.tx.execute(
            "SELECT limite_tokens,confirmado_tokens FROM orcamento"
            " WHERE orcamento_id LIKE ? ORDER BY orcamento_id",
            (prefixo + ":%",),
        )
    ]


def reservas(arm):
    return contar(arm, "orcamento_reserva")


def estados(arm, run):
    (estado,) = arm.tx.execute(
        "SELECT estado FROM investigation_run WHERE investigation_run_id=?", (run,)
    ).fetchone()
    return estado


def passos(arm, run):
    return [
        acao
        for (acao,) in arm.tx.execute(
            "SELECT acao FROM work_item WHERE investigation_run_id=? ORDER BY rowid",
            (run,),
        )
    ]


def test_so_a_oferta_mudada_e_refeita_sem_rede_e_com_orcamento_proprio(
    arm: ArmazenamentoSqlite,
) -> None:
    cena = Cena(arm)
    antes, da_prospeccao = vigentes(arm), livros(arm, "prospeccao")
    observacoes = contar(arm, "snapshot"), contar(arm, "source_occurrence")
    claims = contar(arm, "claim")
    cena.portfolio.mudar(1, B2)
    pedido_feito = cena.reanalisar()
    assert pedido_feito.criada
    (execucao,) = pedido_feito.execucoes
    assert execucao.ofertas == ("b",) and execucao.estado == "na_fila"
    assert execucao.investigation_run_id.startswith("ana-")
    assert not cena.ia.pedidos
    cena.correr()
    assert cena.ia.pedidos == [("fit", (B2,)), ("proposta", (B2,))]
    assert not cena.rede.pedidos
    depois = vigentes(arm)
    assert depois["a"] == antes["a"] and depois["b"] != antes["b"]
    assert (contar(arm, "snapshot"), contar(arm, "source_occurrence")) == observacoes
    assert contar(arm, "claim") == claims
    assert estados(arm, execucao.investigation_run_id) == "concluida"
    assert passos(arm, execucao.investigation_run_id) == [
        "preparar_analise",
        "avaliar_cobertura",
        "avaliar_fit",
        "montar_oportunidade",
    ]
    assert livros(arm, "prospeccao") == da_prospeccao
    ((limite, gasto),) = livros(arm, "reanalise")
    assert limite == TOKENS and 0 < gasto <= TOKENS
    assert reservas(arm) == 0


def test_voltar_a_oferta_anterior_reanalisa_de_novo(arm: ArmazenamentoSqlite) -> None:
    cena = Cena(arm)
    original = vigentes(arm)["b"]
    cena.portfolio.mudar(1, B2)
    cena.reanalisar()
    cena.correr()
    cena.portfolio.mudar(1, B)
    assert cena.reanalisar().criada
    cena.correr()
    assert vigentes(arm)["b"] == original


def test_portfolio_igual_nao_refaz_nem_cobra(arm: ArmazenamentoSqlite) -> None:
    cena = Cena(arm)
    antes = [contar(arm, t) for t in ("investigation_run", "work_item", "orcamento")]
    feito = cena.reanalisar()
    assert not feito.criada and feito.execucoes == ()
    cena.correr()
    assert not cena.ia.pedidos
    assert antes == [
        contar(arm, t) for t in ("investigation_run", "work_item", "orcamento")
    ]


def test_oferta_arquivada_ou_nova_nao_e_reanalisada(arm: ArmazenamentoSqlite) -> None:
    cena = Cena(arm)
    cena.portfolio.ofertas = [cena.portfolio.ofertas[0], oferta("c", "marca-c")]
    assert cena.reanalisar().execucoes == ()


def test_vence_a_lista_congelada_no_passo_um(arm: ArmazenamentoSqlite) -> None:
    cena = Cena(arm)
    cena.portfolio.mudar(1, B2)
    cena.reanalisar()
    cena.portfolio.mudar(0, "marca-mudou-depois")
    cena.correr()
    assert cena.ia.pedidos == [("fit", (B2,)), ("proposta", (B2,))]


def test_pedido_repetido_antes_e_depois_nao_duplica(arm: ArmazenamentoSqlite) -> None:
    cena = Cena(arm)
    cena.portfolio.mudar(1, B2)
    primeiro = cena.reanalisar()
    repetido = cena.reanalisar()
    assert not repetido.criada and repetido.execucoes == primeiro.execucoes
    assert len(livros(arm, "reanalise")) == 1
    cena.correr()
    depois = cena.reanalisar()
    assert not depois.criada and depois.execucoes == ()
    assert len(cena.ia.pedidos) == 2 and len(livros(arm, "reanalise")) == 1


def test_dois_pedidos_concorrentes_criam_uma_analise_dentro_do_limite(
    arm: ArmazenamentoSqlite, tmp_path
) -> None:
    cena = Cena(arm)
    cena.portfolio.mudar(1, B2)
    (arquivo,) = [r[2] for r in arm.tx.execute("PRAGMA database_list") if r[2]]
    pasta = type(tmp_path)(arquivo).parent
    barreira = threading.Barrier(2)
    feitos, erros = [], []

    def pedir():
        try:
            with ArmazenamentoSqlite.abrir(pasta) as outro:
                porta = cena.porta(outro)
                barreira.wait(timeout=10)
                feitos.append(porta.reanalisar(P, tokens=TOKENS))
        except Exception as erro:  # noqa: BLE001 — a thread devolve a falha ao teste
            erros.append(erro)

    threads = [threading.Thread(target=pedir) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not erros, erros
    assert sorted(f.criada for f in feitos) == [False, True]
    assert feitos[0].execucoes == feitos[1].execucoes
    cena.correr()
    assert cena.ia.pedidos == [("fit", (B2,)), ("proposta", (B2,))]
    ((limite, gasto),) = livros(arm, "reanalise")
    assert gasto <= limite == TOKENS


def test_sem_saldo_no_pedido_nao_chama_a_ia(arm: ArmazenamentoSqlite) -> None:
    cena = Cena(arm)
    cena.portfolio.mudar(1, B2)
    cena.reanalisar(tokens=10)
    cena.correr()
    assert not cena.ia.pedidos
    assert livros(arm, "reanalise") == [(10, 0)]


def _nao_sustentada(cena, run):
    (dados,) = cena.arm.tx.execute(
        "SELECT resultado_parcial FROM work_item WHERE investigation_run_id=?"
        " AND acao='montar_oportunidade'",
        (run,),
    ).fetchone()
    oferta_gravada = json.loads(dados)["oferta"]
    assert oferta_gravada["codigo_da_ia"] != str(
        proposicao_ia.CodigoDaProposicao.PROPOSTA
    )
    assert oferta_gravada["estado"] != "qualificada", oferta_gravada


def test_evidencia_vencida_nao_sustenta_a_reanalise(arm: ArmazenamentoSqlite) -> None:
    cena = Cena(arm)
    cena.portfolio.mudar(1, B2)
    cena.agora.avancar(days=200)
    (execucao,) = cena.reanalisar().execucoes
    cena.correr()
    assert not cena.ia.pedidos
    _nao_sustentada(cena, execucao.investigation_run_id)
    assert livros(arm, "reanalise") == [(TOKENS, 0)]


def test_fonte_restrita_nao_sustenta_a_reanalise(arm: ArmazenamentoSqlite) -> None:
    cena = Cena(arm)
    cena.portfolio.mudar(1, B2)
    cena.restrita = True
    (execucao,) = cena.reanalisar().execucoes
    cena.correr()
    assert not cena.ia.pedidos
    _nao_sustentada(cena, execucao.investigation_run_id)
    assert livros(arm, "reanalise") == [(TOKENS, 0)]


@pytest.mark.parametrize("acao", ["preparar", "avaliar_fit", "montar_oportunidade"])
def test_queda_entre_passos_conclui_sem_linha_repetida(
    arm: ArmazenamentoSqlite, acao: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    cena = Cena(arm)
    cena.portfolio.mudar(1, B2)
    (execucao,) = cena.reanalisar().execucoes
    original = ServicoAnalise._fazer

    def cair(passos_, item):
        if item.acao == acao:
            raise Queda
        return original(passos_, item)

    if acao == "preparar":

        def cair_ao_preparar(*_):
            raise Queda

        monkeypatch.setattr(ServicoAnalise, "_preparar_reanalise", cair_ao_preparar)
    else:
        monkeypatch.setattr(ServicoAnalise, "_fazer", staticmethod(cair))
    with pytest.raises(Queda):
        cena.correr()
    monkeypatch.undo()
    cena.agora.avancar(seconds=421)
    outro = cena.analise()
    outro.ciclo.recuperar_apos_reinicio([WS])
    correr(outro)
    run = execucao.investigation_run_id
    assert estados(arm, run) == "concluida"
    assert passos(arm, run) == [
        "preparar_analise",
        "avaliar_cobertura",
        "avaliar_fit",
        "montar_oportunidade",
    ]
    assert contar(arm, "oportunidade") == 3
    assert cena.ia.pedidos == [("fit", (B2,)), ("proposta", (B2,))]


def test_outro_workspace_e_prospeccao_inexistente_sao_iguais(
    arm: ArmazenamentoSqlite,
) -> None:
    cena = Cena(arm)
    cena.portfolio.mudar(1, B2)
    outro = ServicoInvestigacao(
        arm, "outro", analise=cena.analise(ws="outro"), agora=cena.agora
    )
    antes = contar(arm, "investigation_run"), contar(arm, "orcamento")
    for porta, prospeccao in ((outro, P), (cena.porta(), "nao-existe")):
        with pytest.raises(ProspeccaoInexistente):
            porta.reanalisar(prospeccao, tokens=TOKENS)
    assert antes == (contar(arm, "investigation_run"), contar(arm, "orcamento"))


# ------------------------------------------------------------- ressalvas 1 e 3 do #423
def _falhar_depois_da_resposta(servico_, erro):
    """Falha só na evidência do fit, que é gravada depois de a IA responder."""
    original = servico_._evidencias.registrar_evidencia

    def falhar(*args, **kwargs):
        if str(kwargs.get("evidence_id", "")).startswith("fit-"):
            raise erro("texto que não deve sair")
        return original(*args, **kwargs)

    servico_._evidencias.registrar_evidencia = falhar


def test_conteudo_que_vence_depois_da_resposta_cobra_o_que_estava_em_voo(
    arm: ArmazenamentoSqlite,
) -> None:
    cena = Cena(arm, analisar=False)
    s = cena.analise()
    _falhar_depois_da_resposta(s, ConteudoVencido)
    voo = []
    original = s._cobrar

    def cobrar(dono, reserva_id, valor):
        voo.append(valor)
        original(dono, reserva_id, valor)

    s._cobrar = cobrar
    correr(s)
    lida = s.ler(cena.run)
    assert lida.estado == "falhou"
    assert [t for t, _ in cena.ia.pedidos] == ["fit"]
    ((_, gasto),) = livros(arm, "prospeccao")
    assert voo and gasto == voo[-1] > 0
    assert reservas(arm) == 0
    # Ressalva 3: cobrar o valor em voo não apaga o código fixo da falha.
    (falho,) = [p for p in lida.passos if p.estado == "falhou"]
    assert (falho.passo, falho.codigo) == ("avaliar_fit", "conteudo_vencido")


def test_conteudo_vencido_antes_da_chamada_nao_cobra_nada(
    arm: ArmazenamentoSqlite,
) -> None:
    cena = Cena(arm, analisar=False)
    s = cena.analise()

    def vencido(*_):
        raise ConteudoVencido("texto que não deve sair")

    s._observacoes.ler_conteudo = vencido
    correr(s)
    assert s.ler(cena.run).estado == "falhou"
    assert not cena.ia.pedidos
    ((_, gasto),) = livros(arm, "prospeccao")
    assert gasto == 0 and reservas(arm) == 0


def test_cobrar_o_que_ficou_em_voo_preserva_o_codigo_da_falha(
    arm: ArmazenamentoSqlite,
) -> None:
    cena = Cena(arm, analisar=False)
    s = cena.analise()
    _falhar_depois_da_resposta(s, RuntimeError)
    correr(s)
    (checkpoint,) = arm.tx.execute(
        "SELECT checkpoint FROM work_item WHERE acao='avaliar_fit'"
    ).fetchone()
    assert json.loads(checkpoint) == {"codigo": "avaliar_fit_falhou"}
    assert reservas(arm) == 0


# ------------------------------------------------------------- pela API
@contextmanager
def aplicacao(tmp_path, portfolio, ia, rede, workspace=cli.WORKSPACE_BETA):
    pasta = pasta_do_banco(tmp_path)
    raiz = tmp_path / "catalogo"
    if not raiz.exists():
        publicar_catalogo(raiz)

    @contextmanager
    def abrir():
        with ArmazenamentoSqlite.abrir(pasta) as arm:
            yield ServicoInvestigacao(
                arm,
                workspace,
                transporte=TransporteDeTeste(rede),
                ia_com_limite=True,
                analise=ServicoAnalise(
                    arm,
                    workspace,
                    ofertas=lambda: tuple(portfolio.ofertas),
                    fonte_restrita=lambda _: False,
                    ia=lambda: ia.ia,
                ),
            )

    app = criar_app(
        SimpleNamespace(saida=tmp_path).saida,
        prospeccao=cli.ligar_prospeccao(pasta, raiz),
        investigacao=FabricaDeInvestigacao(abrir, lambda porta, ws: None, True),
        execucao=cli.ligar_execucao_web(tmp_path),
        empresas=cli.ligar_empresas(tmp_path),
    )
    with TestClient(app) as cliente:
        yield cliente


def esperar(condicao):
    limite = time.monotonic() + 30
    while not (achado := condicao()):
        assert time.monotonic() < limite
        time.sleep(0.05)
    return achado


def test_reanalise_pela_api(tmp_path) -> None:
    portfolio, ia = Portfolio(cli.WORKSPACE_BETA), Ia()
    rede = Servidor(**{"example.com": PAGINA})
    with aplicacao(tmp_path, portfolio, ia, rede) as c:
        base, ids = selecionar(c)
        rota = base + "/investigacao"
        limites = c.get(rota).json()["sugestao"] | {"tokens": TOKENS}
        candidato, run = next(iter(ids.items()))
        r = c.post(rota, json=pedido(limites, (candidato, "example.com")))
        assert r.status_code == 201

        def analisada():
            bloco = c.get("/api/tarefas/" + run).json()["investigacao"]["analise"]
            return bloco if bloco and bloco["estado"] == "concluida" else None

        original = esperar(analisada)["investigation_run_id"]
        reanalise = base + "/reanalise"
        corpo = {"confirmacao_orcamento": {"tokens": TOKENS}}
        r = c.post(reanalise, json=corpo)
        assert (r.status_code, r.json()["execucoes"]) == (200, [])
        pedidos_de_rede = list(rede.pedidos)
        ia.pedidos.clear()
        portfolio.mudar(1, B2)
        r = c.post(reanalise, json=corpo)
        assert r.status_code == 201, r.text
        (execucao,) = r.json()["execucoes"]
        assert r.json()["criada"] and execucao["ofertas"] == ["b"]
        esperar(lambda: c.post(reanalise, json=corpo).json()["execucoes"] == [])
        assert ia.pedidos == [("fit", (B2,)), ("proposta", (B2,))]
        assert rede.pedidos == pedidos_de_rede

        for invalido in ({}, {"confirmacao_orcamento": {"tokens": -1}}):
            assert c.post(reanalise, json=invalido).status_code == 422

        # Ressalva 6: a análise não é tarefa; a investigação continua sendo.
        for analise in (original, execucao["investigation_run_id"]):
            for sufixo in ("", "/itens", "/eventos"):
                resposta = c.get(f"/api/tarefas/{analise}{sufixo}")
                assert resposta.status_code == 404, (sufixo, resposta.text)
        for sufixo in ("", "/itens", "/eventos"):
            assert c.get(f"/api/tarefas/{run}{sufixo}").status_code == 200, sufixo

        inexistente = c.post("/api/prospeccoes/nao-existe/reanalise", json=corpo)
    with aplicacao(tmp_path, Portfolio("outro"), ia, rede, "outro") as c:
        alheia = c.post(reanalise, json=corpo)
    assert inexistente.status_code == alheia.status_code == 404
    assert inexistente.json() == alheia.json()


# ------------------------------------------------- refazer depois de falha passageira (#447)
def _codigo_vigente(cena, oferta_id):
    (vigente,) = [
        v
        for v in cena.arm.oportunidades.listar_vigentes(WS)
        if v["oferta_id"] == oferta_id
    ]
    lida = cena.analise()._oportunidades.obter(WS, vigente["oportunidade_id"])
    return lida.codigo_da_proposicao


def _quebrar(cena, chamada):
    """A IA simulada passa a falhar nesta chamada; devolve como consertar."""
    boa = cena.ia.ia

    def falhar(*_args, **_kwargs):
        raise RuntimeError("provedor sintético fora do ar")

    campo = {"fit": "cliente_fit", "proposta": "executar"}[chamada]
    cena.ia.ia = replace(boa, **{campo: falhar})
    return lambda: setattr(cena.ia, "ia", boa)


@pytest.mark.parametrize("chamada", ["fit", "proposta"])
def test_falha_do_provedor_entra_no_proximo_pedido_e_conclui(
    arm: ArmazenamentoSqlite, chamada: str
) -> None:
    cena = Cena(arm)
    boas = vigentes(arm)
    anterior = cena.analise()._oportunidades.obter(WS, boas["b"])
    cena.portfolio.mudar(1, B2)
    consertar = _quebrar(cena, chamada)
    cena.reanalisar()
    cena.correr()
    assert _codigo_vigente(cena, "b") == "falha_do_provedor"
    consertar()
    cena.ia.pedidos.clear()
    feito = cena.reanalisar()
    assert feito.criada
    assert [e.ofertas for e in feito.execucoes] == [("b",)]
    cena.correr()
    assert _codigo_vigente(cena, "b") == "proposta"
    # O Fit que já tinha concluído não é pedido nem cobrado outra vez.
    esperado = ["fit", "proposta"] if chamada == "fit" else ["proposta"]
    assert [t for t, _ in cena.ia.pedidos] == esperado
    assert vigentes(arm)["a"] == boas["a"]
    # A hipótese anterior continua legível no histórico (#321).
    assert cena.analise()._oportunidades.obter(WS, boas["b"]) == anterior
    cena.ia.pedidos.clear()
    gasto = livros(arm, "reanalise")
    assert cena.reanalisar().execucoes == ()
    cena.correr()
    assert not cena.ia.pedidos and livros(arm, "reanalise") == gasto


def test_sem_saldo_entra_no_proximo_pedido_e_conclui(arm: ArmazenamentoSqlite) -> None:
    cena = Cena(arm)
    boas = vigentes(arm)
    anterior = cena.analise()._oportunidades.obter(WS, boas["b"])
    cena.portfolio.mudar(1, B2)
    cena.reanalisar(tokens=10)
    cena.correr()
    assert _codigo_vigente(cena, "b") == "sem_orcamento_de_tokens"
    feito = cena.reanalisar()
    assert feito.criada
    assert [e.ofertas for e in feito.execucoes] == [("b",)]
    cena.correr()
    assert _codigo_vigente(cena, "b") == "proposta"
    assert cena.ia.pedidos == [("fit", (B2,)), ("proposta", (B2,))]
    assert cena.reanalisar().execucoes == ()
    assert cena.analise()._oportunidades.obter(WS, boas["b"]) == anterior


def test_pendente_por_falta_de_evidencia_nao_entra(arm: ArmazenamentoSqlite) -> None:
    cena = Cena(arm)
    cena.portfolio.mudar(1, B2)
    cena.agora.avancar(days=200)
    cena.reanalisar()
    cena.correr()
    assert _codigo_vigente(cena, "b") not in (
        "falha_do_provedor",
        "sem_orcamento_de_tokens",
    )
    assert cena.reanalisar().execucoes == ()


def test_analise_que_falhou_antes_dos_claims_nao_vira_origem(
    arm: ArmazenamentoSqlite,
) -> None:
    cena = Cena(arm)
    ((boa, investigacao),) = arm.tx.execute(
        "SELECT investigation_run_id,escopo FROM work_item"
        " WHERE acao='preparar_analise'"
    ).fetchall()
    (plano,) = arm.tx.execute(
        "SELECT resultado_parcial FROM work_item WHERE investigation_run_id=?"
        " AND acao='preparar_analise'",
        (boa,),
    ).fetchone()
    # Uma segunda análise do mesmo alvo, que falhou com o plano feito e sem Claims.
    falha = "ana-falhou-sintetica"
    s = cena.analise()
    with arm.execucao.transacao():
        arm.execucao.inserir_execucao(
            WS, falha, "prospeccao", P, "2026-01-01T00:00:00Z"
        )
        s._enfileirar(falha, "preparar_analise", investigacao + "-outra")
        arm.tx.execute(
            "UPDATE work_item SET estado='concluido', resultado_parcial=?"
            " WHERE investigation_run_id=?",
            (plano, falha),
        )
        for mudanca in (
            "estado='rodando'",
            "estado='falhou', terminada_em=criada_em, motivo='erro_interno'",
        ):
            arm.tx.execute(
                f"UPDATE investigation_run SET {mudanca}"  # noqa: S608
                " WHERE investigation_run_id=?",
                (falha,),
            )
    cena.portfolio.mudar(1, B2)
    (execucao,) = cena.reanalisar().execucoes
    (escopo,) = arm.tx.execute(
        "SELECT escopo FROM work_item WHERE investigation_run_id=?",
        (execucao.investigation_run_id,),
    ).fetchone()
    assert reanalise.ler_escopo(escopo).origem == boa
    cena.correr()
    assert _codigo_vigente(cena, "b") == "proposta"


def test_analise_de_outra_prospeccao_nao_entra(arm: ArmazenamentoSqlite) -> None:
    cena = Cena(arm)
    ((run,),) = arm.tx.execute(
        "SELECT investigation_run_id FROM work_item WHERE acao='preparar_analise'"
    ).fetchall()
    base = cena.analise()._db
    assert [
        linha["investigation_run_id"]
        for linha in base.analises_da_prospeccao(P, "preparar_analise")
    ] == [run]
    assert base.analises_da_prospeccao("outra-prospeccao", "preparar_analise") == []


def test_execucao_aberta_cobre_so_a_lista_congelada(
    arm: ArmazenamentoSqlite,
) -> None:
    cena = Cena(arm)
    cena.portfolio.mudar(1, B2)
    (primeira,) = cena.reanalisar().execucoes
    run = primeira.investigation_run_id
    # A oferta muda entre o pedido e o passo 1: o congelado é o texto novo.
    cena.portfolio.mudar(1, "marca-congelada")
    s = cena.analise()

    def cair(*_args):
        raise Queda

    # A reanálise não usa `_fazer` no passo 1: a primeira chamada é a do passo seguinte.
    s._fazer = cair
    with pytest.raises(Queda):
        s.executar(run)
    item, *_ = arm.execucao.listar_work_items(WS, run)
    assert item["estado"] == "concluido" and item["resultado_parcial"]
    repetido = cena.reanalisar()
    assert not repetido.criada
    assert [e.investigation_run_id for e in repetido.execucoes] == [run]
    # Mudou depois do congelamento: a execução aberta não cobre.
    cena.portfolio.mudar(1, "marca-depois-do-congelamento")
    assert cena.reanalisar().criada


@pytest.mark.parametrize(
    ("ultima", "entra"),
    [("proposta", False), ("provedor_sem_teto", True), ("ia_nao_configurada", True)],
)
def test_tentativa_posterior_decide_se_a_oferta_ainda_entra(
    arm: ArmazenamentoSqlite, ultima: str, entra: bool
) -> None:
    cena = Cena(arm)
    cena.portfolio.mudar(1, B2)
    _quebrar(cena, "proposta")
    cena.reanalisar()
    cena.correr()
    assert _codigo_vigente(cena, "b") == "falha_do_provedor"
    s = cena.analise()
    origens, tentativas, _ = s._analises_anteriores(P)
    (chave,) = [c for c in tentativas if c[1] == "b"]
    atuais = {o.oferta_id: o for o in cena.portfolio.ofertas}
    falharam = s._que_falharam(origens, atuais, {**tentativas, chave: ultima})
    assert (chave in falharam) is entra
