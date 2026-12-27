"""A prévia de um rascunho de limiar, ICP ou pesos sobre Leads gravados (#440).

Todos os dados são inventados para o teste.
"""

import json
import time
from dataclasses import replace

import pytest
from duravel_sintetico import WS
from fastapi.testclient import TestClient
from test_analise_duravel import OFERTAS, Ia, correr
from test_qualificacao_execucao import DUAS_OFERTAS, IaDeDuas, analise_de
from test_qualificacao_servico import CNPJ, TELEFONE, TRECHO, Cenario

from raio_x import cli
from raio_x.catalogo.rfb import CPF_MASCARA
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.execucao.qualificacao import TETO_DA_PREVIA
from raio_x.qualificacao import Icp, QualificationPolicy
from raio_x.ranking.servico import HistoricoDeRankings
from raio_x.ranking.tipos import Pesos, RankingPolicy
from raio_x.web.app import criar_app

pytestmark = pytest.mark.integracao

MUITAS = tuple(
    replace(OFERTAS[0], oferta_id=f"oferta-{n:02}", nome=f"Oferta sintética {n:02}")
    for n in range(TETO_DA_PREVIA + 1)
)
SO_FIT = Pesos(fit=100, icp_opcional=0, forca_da_oportunidade=0, cobertura=0)


class IaDeMuitas(Ia):
    """Pontua todas as ofertas de `MUITAS`."""

    def fit(self, *args):
        lido = json.loads(super().fit(*args))
        lido["fit"] = [
            {**lido["fit"][0], "produto": f"Oferta {n}: {o.nome}"}
            for n, o in enumerate(MUITAS, 1)
        ]
        return json.dumps(lido)


def retrato(arm):
    """Quantas linhas há em cada tabela do banco."""
    tabelas = [
        linha[0]
        for linha in arm.tx.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
    ]
    return {
        t: arm.tx.execute(f"SELECT count(*) FROM {t}").fetchone()[0]  # noqa: S608
        for t in tabelas
    }


def qualificado(arm, **opcoes):
    """Um Workspace com ICP ativo e os Leads já qualificados e ordenados pelo worker."""
    c = Cenario(arm, icp_antes=True, **opcoes)
    analise = analise_de(c)
    correr(analise)
    return c, analise


def limiar(c, versao, valor):
    politica = QualificationPolicy(WS, "politica", versao, valor)
    c.historico.gravar_politica(politica)
    return politica


def ativar_limiar(c, versao):
    c.historico.ativar_politica(WS, "politica", versao, autor="pessoa")


def estados(previa):
    return [
        (p["oferta_id"], p["estado_atual"], p["estado_novo"]) for p in previa["estados"]
    ]


def estados_gravados(c):
    return [
        (o.oferta_id, c.servico.situacao_vigente(c.alvo, o.oferta_id).estado.value)
        for o in sorted(c.ofertas, key=lambda o: o.oferta_id)
    ]


def test_issue_440_previa_do_limiar_bate_lead_por_lead_depois_de_ativar(arm):
    c, analise = qualificado(arm, ofertas=DUAS_OFERTAS, ia=IaDeDuas())
    rascunho = limiar(c, 2, 10)
    antes = retrato(arm)
    correr(analise)  # o rascunho sozinho não requalifica ninguém
    previa = c.servico.previa_de_rascunho(politica=rascunho)
    assert retrato(arm) == antes
    assert previa["total_de_pares"] == 2
    assert previa["versoes"] == {"icp": 1, "politica": 1, "pesos": 1}
    assert estados(previa) == [
        ("oferta", "actionable", "ineligible"),
        ("outra", "actionable", "ineligible"),
    ]
    assert {e for _, e in estados_gravados(c)} == {"actionable"}
    ativar_limiar(c, 2)
    correr(analise)
    assert estados_gravados(c) == [
        (p["oferta_id"], p["estado_novo"]) for p in previa["estados"]
    ]

    # O caminho de volta: quem não era acionável passa a ser.
    volta = limiar(c, 3, 3)
    previa = c.servico.previa_de_rascunho(politica=volta)
    assert {(a, n) for _, a, n in estados(previa)} == {("ineligible", "actionable")}
    ativar_limiar(c, 3)
    correr(analise)
    assert {e for _, e in estados_gravados(c)} == {"actionable"}


def test_issue_440_previa_do_icp_bate_depois_de_ativar(arm):
    c, analise = qualificado(arm)
    rascunho = Icp(WS, "icp", 2, ("uf:um_de:SP",))
    c.historico.gravar_icp(rascunho)
    antes = retrato(arm)
    correr(analise)
    previa = c.servico.previa_de_rascunho(icp=rascunho)
    assert retrato(arm) == antes
    assert estados(previa) == [("oferta", "actionable", "ineligible")]
    assert c.estado().value == "actionable"
    c.historico.ativar_icp(WS, "icp", 2, autor="pessoa")
    correr(analise)
    assert c.estado().value == "ineligible"


def test_issue_440_previa_dos_pesos_bate_e_o_ranking_anterior_continua_legivel(arm):
    c, analise = qualificado(arm)
    rankings = HistoricoDeRankings(arm.rankings, agora=c.agora)
    primeiro = rankings.vigente(WS, "oferta")
    rascunho = RankingPolicy(WS, "pesos", 2, SO_FIT)
    ativos = rankings.pesos_ativos(WS)
    rascunho = replace(rascunho, policy_id=ativos.policy_id)
    rankings.gravar_pesos(rascunho)
    antes = retrato(arm)
    correr(analise)
    previa = c.servico.previa_de_rascunho(pesos=rascunho)
    assert retrato(arm) == antes
    assert rankings.vigente(WS, "oferta") == primeiro
    assert previa["rankings"] == [{"oferta_id": "oferta", "situacao": "comparado"}]
    [par] = previa["posicoes"]
    assert (par["posicao_atual"], par["posicao_nova"]) == (1, 1)
    assert par["nota_atual"] == str(primeiro.resultado.ordem[0].nota)
    assert par["nota_nova"] != par["nota_atual"]
    rankings.ativar_pesos(WS, rascunho.policy_id, 2, autor="operador-local")
    correr(analise)
    [colocado] = rankings.vigente(WS, "oferta").resultado.ordem
    assert (colocado.posicao, str(colocado.nota)) == (
        par["posicao_nova"],
        par["nota_nova"],
    )
    assert rankings.obter(WS, primeiro.ranking_id) == primeiro


def test_issue_440_ranking_de_versao_antiga_nao_e_comparado(arm):
    c, _ = qualificado(arm)
    rankings = HistoricoDeRankings(arm.rankings, agora=c.agora)
    rascunho = replace(rankings.pesos_ativos(WS), versao=2, pesos=SO_FIT)
    rankings.gravar_pesos(rascunho)
    limiar(c, 2, 3)
    ativar_limiar(c, 2)  # sem requalificar: o ranking gravado ficou para trás
    previa = c.servico.previa_de_rascunho(pesos=rascunho)
    assert previa["rankings"] == [{"oferta_id": "oferta", "situacao": "desatualizado"}]
    assert previa["total_de_pares"] == 0 and previa["posicoes"] == []


def test_issue_440_pesos_que_nao_se_aplicam_ao_icp_sao_ditos(arm):
    c, _ = qualificado(arm)
    rankings = HistoricoDeRankings(arm.rankings, agora=c.agora)
    so_opcional = Pesos(fit=0, icp_opcional=100, forca_da_oportunidade=0, cobertura=0)
    rascunho = replace(rankings.pesos_ativos(WS), versao=2, pesos=so_opcional)
    previa = c.servico.previa_de_rascunho(pesos=rascunho)
    assert previa["rankings"] == [
        {"oferta_id": "oferta", "situacao": "pesos_sem_aplicacao"}
    ]
    assert previa["posicoes"] == []


def test_issue_440_sem_lead_qualificado_a_previa_nao_cria_chave_politica_nem_pesos(
    arm,
):
    c = Cenario(arm)
    c.ativar_icp()
    antes = retrato(arm)
    assert antes["chave_de_marca"] == antes["qualification_policy"] == 0
    assert antes["ranking_policy"] == 0
    for rascunho in (
        {"politica": QualificationPolicy(WS, "politica", 1, 3)},
        {"icp": Icp(WS, "icp", 2, ("uf:um_de:SP",))},
        {"pesos": RankingPolicy(WS, "pesos", 1, SO_FIT)},
    ):
        previa = c.servico.previa_de_rascunho(**rascunho)
        assert previa["total_de_pares"] == 0
        assert previa["estados"] == previa["posicoes"] == []
    assert retrato(arm) == antes


def test_issue_440_com_51_pares_calcula_50_sempre_os_mesmos(arm):
    c, _ = qualificado(arm, ofertas=MUITAS, ia=IaDeMuitas())
    rascunho = limiar(c, 2, 10)
    antes = retrato(arm)
    inicio = time.perf_counter()
    previa = c.servico.previa_de_rascunho(politica=rascunho)
    duracao = time.perf_counter() - inicio
    print(f"prévia com {TETO_DA_PREVIA} pares: {duracao:.2f} s")
    assert retrato(arm) == antes
    assert previa["total_de_pares"] == 51 and len(previa["estados"]) == 50
    assert [p["oferta_id"] for p in previa["estados"]] == [
        o.oferta_id for o in MUITAS[:50]
    ]
    atuais = [p["estado_atual"] for p in previa["estados"]]
    print(f"acionáveis: {atuais.count('actionable')} de {len(atuais)}")
    assert c.servico.previa_de_rascunho(politica=rascunho) == previa


def test_issue_440_tempo_com_50_pares_todos_acionaveis(arm, monkeypatch):
    """O caso mais caro: cada par acionável é conferido hoje e recalculado com o rascunho."""
    c, _ = qualificado(arm)
    rascunho = limiar(c, 2, 10)
    par = (c.alvo.tipo, c.alvo.id)
    monkeypatch.setattr(
        arm.qualificacoes,
        "listar_alvos_da_oferta",
        lambda *_: [par] * TETO_DA_PREVIA,
    )
    inicio = time.perf_counter()
    previa = c.servico.previa_de_rascunho(politica=rascunho)
    duracao = time.perf_counter() - inicio
    print(f"prévia com {TETO_DA_PREVIA} pares acionáveis: {duracao:.2f} s")
    assert [p["estado_atual"] for p in previa["estados"]] == ["actionable"] * 50


def test_issue_440_a_rota_entrega_a_previa_ligada_pelo_cli(tmp_path, monkeypatch):
    saida = tmp_path / "saida"
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida.resolve())) as arm:
        qualificado(arm)
    monkeypatch.setattr(cli, "_ofertas_do_portfolio", lambda *_: lambda: OFERTAS)
    cliente = TestClient(
        criar_app(
            saida, dist=saida / "dist", estrategia=cli.ligar_estrategia(saida, WS)
        )
    )
    rascunho = cliente.post(
        "/api/estrategia/politica/rascunho", json={"limiar_de_fit": 10}
    ).json()
    resposta = cliente.get(
        "/api/estrategia/politica/previa", params={"versao": rascunho["versao"]}
    )
    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    assert corpo["versao"] == rascunho["versao"] and corpo["total_de_pares"] == 1
    assert corpo["versoes"]["politica"] == 1
    assert set(corpo["estados"][0]) == {
        "alvo_tipo",
        "alvo_id",
        "oferta_id",
        "estado_atual",
        "estado_novo",
        "nome_da_empresa",
        "nome_da_oferta",
    }


def rota_da_previa(saida, monkeypatch):
    monkeypatch.setattr(cli, "_ofertas_do_portfolio", lambda *_: lambda: OFERTAS)
    estrategia = cli.ligar_estrategia(saida, WS)
    return TestClient(criar_app(saida, dist=saida / "dist", estrategia=estrategia))


def test_issue_486_nome_e_o_da_lista_e_a_resposta_nao_traz_contato_nem_trecho(
    tmp_path, monkeypatch
):
    saida = tmp_path / "saida"
    # Dígitos verificadores errados de propósito: não é o CPF de ninguém.
    cpf = "27182800099"
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida.resolve())) as arm:
        c, _ = qualificado(arm)
        arm.tx.execute("UPDATE company SET nome = ?", (f"Oficina Modelo {cpf}",))
    cliente = rota_da_previa(saida, monkeypatch)
    rascunho = cliente.post(
        "/api/estrategia/politica/rascunho", json={"limiar_de_fit": 10}
    ).json()
    resposta = cliente.get(
        "/api/estrategia/politica/previa", params={"versao": rascunho["versao"]}
    )
    [par] = resposta.json()["estados"]
    assert par["nome_da_oferta"] == OFERTAS[0].nome
    assert par["nome_da_empresa"] == f"Oficina Modelo {CPF_MASCARA}"
    for proibido in (cpf, CNPJ, TELEFONE, TRECHO):
        assert proibido not in resposta.text


@pytest.mark.parametrize("bloquear", [False, True])
def test_issue_486_lead_bloqueado_depois_do_ranking_vem_marcado(
    tmp_path, monkeypatch, bloquear
):
    saida = tmp_path / "saida"
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida.resolve())) as arm:
        c, _ = qualificado(arm)
        if bloquear:
            c.bloquear()
    cliente = rota_da_previa(saida, monkeypatch)
    rascunho = cliente.post(
        "/api/estrategia/pesos/rascunho",
        json={
            "fit": 100,
            "icp_opcional": 0,
            "forca_da_oportunidade": 0,
            "cobertura": 0,
        },
    ).json()
    resposta = cliente.get(
        "/api/estrategia/pesos/previa", params={"versao": rascunho["versao"]}
    )
    [par] = resposta.json()["posicoes"]
    assert par["bloqueado"] is bloquear
    assert par["posicao_atual"] == 1
    assert TELEFONE not in resposta.text


def test_issue_486_previa_com_leads_nao_cria_a_chave_de_marca_que_falta(arm):
    c, _ = qualificado(arm)
    arm.tx.execute("DELETE FROM chave_de_marca")
    antes = retrato(arm)
    assert antes["chave_de_marca"] == 0
    for rascunho in (
        {"politica": limiar(c, 2, 10)},
        {"icp": Icp(WS, "icp", 2, ("uf:um_de:SP",))},
    ):
        antes = retrato(arm)
        previa = c.servico.previa_de_rascunho(**rascunho)
        assert previa["total_de_pares"] == 1
        assert retrato(arm) == antes
