"""A nota mínima inicial vem de `qualificacao.json` e só cria a primeira política (#584).

Todos os dados são inventados para o teste.
"""

import pytest
from duravel_sintetico import WS
from fastapi.testclient import TestClient
from test_analise_duravel import OFERTAS
from test_qualificacao_execucao import analise_de
from test_qualificacao_servico import Cenario, NotaCinco

from raio_x import cli
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.execucao import qualificacao
from raio_x.orquestracao import ConfiguracaoInvalida
from raio_x.qualificacao import QualificationPolicy
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao


def politica_pela_rota(saida, monkeypatch):
    """O que a tela da Estratégia lê, pela rota ligada como na `cli`."""
    monkeypatch.setattr(cli, "_ofertas_do_portfolio", lambda *_: lambda: OFERTAS)
    estrategia = cli.ligar_estrategia(saida, WS)
    cliente = TestClient(criar_app(saida, dist=saida / "dist", estrategia=estrategia))
    return cliente.get("/api/estrategia").json()["politica"]


def qualificar(saida, antes=lambda _: None):
    """Um Lead qualificado no banco de `saida`; devolve a nota mínima usada."""
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida.resolve())) as arm:
        c = Cenario(arm)
        c.ativar_icp()
        antes(c)
        return c.qualificar().qualificacao.politica.limiar_de_fit


def configuracao_com(tmp_path, monkeypatch, nota: str):
    caminho = tmp_path / "qualificacao.json"
    caminho.write_text(
        '{"teto_de_sinais": 5, "hipotese": true' + nota + "}", encoding="utf-8"
    )
    monkeypatch.setattr(qualificacao, "_CONFIGURACAO", caminho)


def test_issue_584_workspace_novo_comeca_com_nota_minima_5(tmp_path, monkeypatch):
    saida = tmp_path / "saida"
    assert qualificar(saida) == 5
    politica = politica_pela_rota(saida, monkeypatch)
    assert politica["ativa"] == {"versao": 1, "limiar_de_fit": 5}
    assert len(politica["ativacoes"]) == 1


def test_issue_584_politica_7_que_ja_existe_continua_7(tmp_path, monkeypatch):
    def como_a_regra_antiga_gravou(c):
        c.historico.gravar_politica(QualificationPolicy(WS, "politica", 1, 7))
        c.historico.ativar_politica(
            WS, "politica", 1, autor=qualificacao.AUTOR_DO_SISTEMA
        )

    saida = tmp_path / "saida"
    assert qualificar(saida, como_a_regra_antiga_gravou) == 7
    politica = politica_pela_rota(saida, monkeypatch)
    assert politica["ativa"] == {"versao": 1, "limiar_de_fit": 7}
    assert politica["rascunhos"] == [] and len(politica["ativacoes"]) == 1


def test_issue_584_nota_minima_inicial_vem_da_configuracao(tmp_path, monkeypatch):
    configuracao_com(tmp_path, monkeypatch, ', "nota_minima_inicial": 9')
    assert qualificar(tmp_path / "saida") == 9


def test_issue_584_previa_sem_icp_usa_a_nota_minima_da_configuracao(
    arm, tmp_path, monkeypatch
):
    c = Cenario(arm, ia=NotaCinco())
    configuracao_com(tmp_path, monkeypatch, ', "nota_minima_inicial": 10')
    [oferta] = analise_de(c).qualificacao_de(c.run)["ofertas"]
    assert {g["gate"]: g["resultado"] for g in oferta["gates"]}["fit"] == "falhou"


def test_issue_584_configuracao_versionada_traz_nota_minima_5():
    assert qualificacao.nota_minima_inicial() == 5


@pytest.mark.parametrize(
    "nota",
    [
        "",
        ', "nota_minima_inicial": 0',
        ', "nota_minima_inicial": 11',
        ', "nota_minima_inicial": true',
        ', "nota_minima_inicial": 7.0',
        ', "nota_minima_inicial": "5"',
        ', "nota_minima_inicial": null',
        ", nada",
    ],
)
def test_issue_584_nota_minima_inicial_invalida_e_recusada(tmp_path, monkeypatch, nota):
    configuracao_com(tmp_path, monkeypatch, nota)
    with pytest.raises(ConfiguracaoInvalida, match="nota_minima_inicial"):
        qualificacao.nota_minima_inicial()
