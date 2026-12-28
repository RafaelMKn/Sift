"""O alvo com contato apagado não é acionável nem sai por nenhum caminho de leitura (#477).

A ligação real da `cli` sobre uma análise com site e IA simulados. Todos os dados são inventados.
"""

import csv
import io
import shutil
from contextlib import contextmanager

import pytest
import test_acionaveis_api as acionaveis_api
from duravel_sintetico import WS
from fastapi.testclient import TestClient
from test_acionaveis_api import CNPJS, Varios, incluir, lidos, prontos
from test_analise_duravel import OFERTAS
from test_investigacao_servico import P

from raio_x import cli
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.db.sqlite_exclusao import registrar
from raio_x.empresas import Alvo
from raio_x.execucao.exclusao_contato import apagar_contato, desfazer_exclusao
from raio_x.execucao.qualificacao import ServicoQualificacao
from raio_x.qualificacao import Estado, Icp
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao

# O 1º e o 2º dividem o telefone; o 3º tem o mesmo número em outro DDD: é outro telefone.
TELEFONES = {1: "(11) 5555-0101", 2: "(11) 5555-0101", 3: "(21) 5555-0101"}


@pytest.fixture(scope="module")
def semente(tmp_path_factory):
    """Três Leads qualificados e no ranking. Montar é o que custa: uma vez só (L-042)."""
    saida = tmp_path_factory.mktemp("semente") / "saida"
    base = acionaveis_api.pagina

    def com_o_telefone(**campos):
        n = int(campos["legalName"].split()[-1])
        return base(**{**campos, "telephone": TELEFONES[n]})

    with (
        pytest.MonkeyPatch.context() as monkeypatch,
        ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm,
    ):
        monkeypatch.setattr(acionaveis_api, "pagina", com_o_telefone)
        c = Varios(arm)
        prontos(c)
        c.servico.ranquear("oferta")
        alvos = [
            Alvo(
                "establishment",
                arm.empresas.obter_estabelecimento_por_cnpj(WS, cnpj)[
                    "establishment_id"
                ],
            )
            for cnpj in CNPJS
        ]
    assert sorted(alvos, key=lambda a: a.id) == sorted(c.alvos, key=lambda a: a.id)
    return saida, c, alvos


class Copia:
    """Os três Leads numa cópia da semente, lidos por cada caminho que os dá como acionáveis."""

    def __init__(self, semente, tmp_path, monkeypatch):
        saida, self.c, self.alvos = semente
        self.saida = tmp_path / "saida"
        shutil.copytree(saida, self.saida)
        monkeypatch.setattr(
            cli, "_ofertas_do_portfolio", lambda *_: lambda: list(OFERTAS)
        )
        ligacao = cli._qualificacao_das_listas(self.saida, WS, agora=self.c.agora)
        app = criar_app(
            self.saida,
            dist=self.saida / "dist",
            listas=cli.ligar_listas(self.saida, WS, **ligacao),
            exportacoes=cli.ligar_exportacoes(self.saida, WS, agora=self.c.agora),
        )
        self.cliente = TestClient(app)
        nova = {"list_id": "lista-1", "nome": "Lista sintética", "oferta_id": "oferta"}
        assert self.cliente.post("/api/listas", json=nova).status_code == 200
        incluir(self.cliente, self.alvos)

    @contextmanager
    def servico(self):
        with ArmazenamentoSqlite.abrir(pasta_do_banco(self.saida)) as arm:
            yield (
                arm,
                ServicoQualificacao(
                    arm,
                    WS,
                    ofertas=lambda: list(OFERTAS),
                    fonte_restrita=lambda _: False,
                    agora=self.c.agora,
                ),
            )

    def previa(self):
        pedido = {"list_id": "lista-1", "leads": None}
        resposta = self.cliente.post("/api/exportacoes/previa", json=pedido)
        assert resposta.status_code == 200, resposta.text
        por_alvo = {x["alvo_id"]: x for x in resposta.json()["itens"]}
        return [por_alvo[a.id] for a in self.alvos]

    def exportar(self, itens):
        campos = ("alvo_tipo", "alvo_id", "oferta_id", "assinatura")
        pedido = {
            "list_id": "lista-1",
            "finalidade": "prospeccao_comercial",
            "confirmado": True,
            "leads": [{k: x[k] for k in campos} for x in itens],
            "marcar_entregue": False,
        }
        resposta = self.cliente.post("/api/exportacoes", json=pedido)
        assert resposta.status_code == 200, resposta.text
        return resposta.json()

    def acionaveis(self):
        """Quais dos três (1, 2, 3) cada caminho dá como acionáveis; todos têm de concordar."""
        ids = [a.id for a in self.alvos]
        with self.servico() as (_, servico):
            um_a_um = [
                n
                for n, alvo in enumerate(self.alvos, 1)
                if servico.situacao_vigente(alvo, "oferta").estado.value == "actionable"
            ]
            contados = servico.acionaveis(P)
            previa = servico.previa_de_rascunho(
                icp=Icp(WS, "icp", 2, ("uf:um_de:RJ,SP",))
            )
        por_alvo = {p["alvo_id"]: p for p in previa["estados"]}
        estados = [
            (por_alvo[i]["estado_atual"], por_alvo[i]["estado_novo"]) for i in ids
        ]
        na_lista = sorted(
            ids.index(x["alvo_id"]) + 1 for x in lidos(self.cliente)["acionaveis"]
        )
        na_exportacao = [n for n, x in enumerate(self.previa(), 1) if x["incluido"]]
        pela_previa = [n for n, (a, _) in enumerate(estados, 1) if a == "actionable"]
        assert contados.unidades_acionaveis == len(um_a_um)
        assert na_lista == na_exportacao == pela_previa == um_a_um
        return um_a_um, estados

    def qualificacoes(self):
        """A qualificação gravada de cada um, conferida agora, e quem entra num ranking novo."""
        with self.servico() as (_, servico):
            estados = [servico.situacao_vigente(a, "oferta").estado for a in self.alvos]
            ranking = servico.ranquear("oferta").ranking
        return estados, sorted(self.alvos.index(a) + 1 for a in ranking.qualificacoes)


def test_477_o_registro_sozinho_ja_tira_o_alvo_de_todo_caminho(
    semente, tmp_path, monkeypatch
):
    # Nada é apagado aqui: o que barra é o registro em vigor, e não a falta do contato.
    copia = Copia(semente, tmp_path, monkeypatch)
    um = copia.alvos[0]
    antes = copia.previa()
    assert copia.acionaveis() == ([1, 2, 3], [("actionable", "actionable")] * 3)
    with copia.servico() as (arm, _):
        registrar(arm.tx, WS, (um.tipo, um.id), "Pessoa", copia.c.agora().isoformat())

    acionaveis, estados = copia.acionaveis()

    assert acionaveis == [2, 3]
    assert estados[0] == ("blocked", "blocked")
    assert estados[1:] == [("actionable", "actionable")] * 2
    # A escolha feita na prévia de antes não leva o alvo para o arquivo.
    corpo = copia.exportar(antes)
    assert [x["alvo_id"] for x in corpo["diferenca"]["sairam"]] == [um.id]
    texto = corpo["arquivo"]["conteudo"].removeprefix("\ufeff")
    linhas = list(csv.DictReader(io.StringIO(texto, newline=""), delimiter=";"))
    assert sorted(x["alvo_id"] for x in linhas) == sorted(a.id for a in copia.alvos[1:])


def test_477_apagar_tira_de_todo_caminho_quem_dividia_o_telefone(
    semente, tmp_path, monkeypatch
):
    copia = Copia(semente, tmp_path, monkeypatch)
    um, dois, tres = copia.alvos
    antes = copia.previa()
    assert [x["incluido"] for x in antes] == [True] * 3
    assert all("5555" in x["celulas"]["telefones"] for x in antes)
    assert copia.qualificacoes() == ([Estado.ACTIONABLE] * 3, [1, 2, 3])

    relatorio = apagar_contato(copia.saida, WS, um, autor="Pessoa", confirmar=True)

    assert relatorio.outros_alvos == (dois,)
    acionaveis, estados = copia.acionaveis()
    assert acionaveis == [3]
    assert [novo for _, novo in estados] == ["blocked", "blocked", "actionable"]
    # O de outro DDD fica como estava. Conferido antes do ranking novo, que muda a posição.
    assert copia.previa()[2]["celulas"] == antes[2]["celulas"]
    # A mudança de contato invalida a qualificação antiga (ADR 0009, seção 3).
    invalidadas = ([Estado.STALE, Estado.STALE, Estado.ACTIONABLE], [3])
    assert copia.qualificacoes() == invalidadas

    desfazer_exclusao(copia.saida, WS, um, autor="Pessoa")

    acionaveis, estados = copia.acionaveis()
    # Liberado, o 1º não está bloqueado, mas o contato não voltou. O 2º continua fora.
    assert acionaveis == [3]
    assert [novo for _, novo in estados] == ["pending", "blocked", "actionable"]
    # Desfazer não devolve a qualificação antiga ao uso.
    assert copia.qualificacoes() == invalidadas
