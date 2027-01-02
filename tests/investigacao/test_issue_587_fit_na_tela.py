"""#587: o resultado por critério até a tela e o que foi gravado no formato antigo."""

import json
from dataclasses import replace

import pytest
from analise_sintetica import TRECHO
from duravel_sintetico import WS
from test_analise_duravel import PAGINA, Queda, correr
from test_analise_reanalise import B2, TOKENS, Cena, Ia, Portfolio, aplicacao, esperar
from test_investigacao_servico import Servidor
from test_investigacao_web import pedido, selecionar

from raio_x import cli
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.execucao import analise_passos
from raio_x.oportunidades import OfertaAnalisada
from raio_x.portfolio import Portfolio as PortfolioDoApp

pytestmark = pytest.mark.integracao

# Quantos critérios cada oferta atende; `None` é a oferta sem nenhuma resposta.
ATENDIDOS = (6, 4, 0, None)


class PorCriterio(Ia):
    def fit(self, sistema, usuario):
        self._anotar("fit", usuario)
        contexto = usuario.split("(gerado pelo sistema):\n")[1]
        produtos = json.JSONDecoder().raw_decode(contexto)[0]["produtos"]
        resposta = json.loads(super().fit(sistema, usuario))
        self.pedidos.pop()
        for fit, produto, atendidos in zip(
            resposta["fit"], produtos, ATENDIDOS, strict=True
        ):
            fit["criterios"] = [
                {
                    "numero": c["numero"],
                    "situacao": "sem_informacao"
                    if atendidos is None
                    else ("atende" if c["numero"] <= atendidos else "nao_atende"),
                    "trecho": None if atendidos is None else TRECHO,
                    "motivo": None,
                }
                for c in produto["criterios"]
            ]
        return json.dumps(resposta)


def test_quatro_ofertas_de_dez_criterios_chegam_a_tela_com_uma_chamada(tmp_path):
    rede = Servidor(**{"example.com": PAGINA})
    portfolio, ia = Portfolio(cli.WORKSPACE_BETA), PorCriterio()
    with aplicacao(tmp_path, portfolio, ia, rede) as c:
        # A tela mostra as ofertas do portfólio do app: a análise recebe as mesmas quatro.
        ids_das_ofertas = [o["id"] for o in PortfolioDoApp(tmp_path).listar()]
        portfolio.ofertas = [
            OfertaAnalisada(
                cli.WORKSPACE_BETA,
                oid,
                f"Produto {i}",
                "",
                "Ordenar",
                tuple(f"Critério {i}-{n}" for n in range(1, 11)),
                "v1",
            )
            for i, oid in enumerate(ids_das_ofertas)
        ]
        base, ids = selecionar(c)
        limites = c.get(base + "/investigacao").json()["sugestao"] | {"tokens": TOKENS}
        candidato, run = next(iter(ids.items()))
        envio = pedido(limites, (candidato, "example.com"))
        assert c.post(base + "/investigacao", json=envio).status_code == 201

        def analisada():
            bloco = c.get("/api/tarefas/" + run).json()["investigacao"]["analise"]
            return bloco and bloco["estado"] == "concluida"

        esperar(analisada)
        assert [t for t, _ in ia.pedidos].count("fit") == 1
        (empresa,) = c.get("/api/empresas").json()["itens"]
        dossie = c.get(f"/api/empresas/{empresa['company_id']}/dossie").json()

    feitas = {o["oferta_id"]: o["analises"][0] for o in dossie["ofertas"]}
    assert set(feitas) == set(ids_das_ofertas)
    assert sum(len(a["fit_criterios"]) for a in feitas.values()) == 40
    for i, (oid, atendidos) in enumerate(zip(ids_das_ofertas, ATENDIDOS, strict=True)):
        criterios = feitas[oid]["fit_criterios"]
        assert [(c["posicao"], c["criterio"]) for c in criterios] == [
            (n, f"Critério {i}-{n}") for n in range(1, 11)
        ]
        soma = [c["situacao"] for c in criterios].count("atende")
        assert soma == (atendidos or 0)
        # Na tela, cada resposta mostra o trecho e o endereço; sem resposta, não há prova.
        for c in criterios:
            if c["situacao"] == "sem_informacao":
                assert c["evidencia"] is None
            else:
                prova = c["evidencia"]
                assert (prova["trecho"], prova["restrita"]) == (TRECHO, False)
                assert prova["endereco"].startswith("https://example.com")
                assert (prova["sustenta"], prova["substituida"]) == (True, False)
        assert feitas[oid]["fit_nota"] == atendidos
    # Os 40 resultados gravados: com evidência quando há resposta, sem ela quando não há.
    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path)) as arm:
        gravados = [
            tuple(linha)
            for linha in arm.tx.execute(
                "SELECT situacao,evidence_id IS NOT NULL FROM oportunidade_fit_criterio"
            )
        ]
    assert len(gravados) == 40
    assert all(bool(tem) is (s != "sem_informacao") for s, tem in gravados)


def _para_o_formato_antigo(arm, plano_ids):
    """Regrava o plano e o Fit como a versão anterior os gravava: o par e a lista por posição."""
    # O item concluído é imutável no banco: o gatilho sai só enquanto o teste regrava.
    gatilhos = [
        tuple(linha)
        for linha in arm.tx.execute(
            "SELECT name,sql FROM sqlite_master"
            " WHERE type='trigger' AND tbl_name='work_item'"
        )
    ]
    for nome, _ in gatilhos:
        arm.tx.execute(f"DROP TRIGGER {nome}")
    linhas = arm.tx.execute(
        "SELECT work_item_id,acao,escopo,resultado_parcial FROM work_item"
        " WHERE acao IN ('preparar_analise','avaliar_fit')"
        " AND resultado_parcial IS NOT NULL"
    ).fetchall()
    for wid, acao, escopo, gravado in map(tuple, linhas):
        dados = json.loads(gravado)
        if acao == "preparar_analise":
            for oferta in dados["conteudo"]["ofertas"]:
                oferta["criterio_3"], oferta["criterio_7"] = oferta.pop("criterios")
        else:
            dados["conteudo"] = [
                [
                    c["oferta_id"],
                    c["estado"],
                    c["nota"],
                    c["chave_do_fit"],
                    c["codigo"],
                    c["evidence_ids"],
                ]
                for c in dados["conteudo"]
            ]
            escopo = analise_passos._sha(plano_ids)
        arm.tx.execute(
            "UPDATE work_item SET resultado_parcial=?,escopo=? WHERE work_item_id=?",
            (json.dumps(dados), escopo, wid),
        )
    for _, sql in gatilhos:
        arm.tx.execute(sql)


def _notas(arm):
    return sorted(
        tuple(linha)
        for linha in arm.tx.execute(
            "SELECT v.oferta_id,json_extract(o.entrada,'$.fit.nota')"
            " FROM oportunidade_vigente v JOIN oportunidade o"
            " USING(workspace_id,oportunidade_id)"
        )
    )


def test_plano_gravado_no_formato_antigo_abre_e_a_reanalise_refaz_a_nota(
    arm: ArmazenamentoSqlite,
) -> None:
    cena = Cena(arm)
    _para_o_formato_antigo(arm, ["a", "b"])
    lida = cena.analise().ler(cena.run)
    assert lida.estado == "concluida"
    assert [o.oferta_id for o in lida.ofertas] == ["a", "b"]

    cena.portfolio.mudar(1, B2)
    (execucao,) = cena.reanalisar().execucoes
    assert execucao.ofertas == ("b",)
    cena.correr()
    assert [t for t, _ in cena.ia.pedidos] == ["fit", "proposta"]
    assert cena.reanalisar().execucoes == ()


def test_analise_retomada_com_o_fit_antigo_faz_o_fit_de_novo(
    arm: ArmazenamentoSqlite,
) -> None:
    cena = Cena(arm, analisar=False)
    propor = cena.ia.propor

    def cair(*args, **kwargs):
        raise Queda

    cena.ia.ia = replace(cena.ia.ia, executar=cair)
    with pytest.raises(Queda):
        correr(cena.analise())
    _para_o_formato_antigo(arm, ["a", "b"])
    cena.ia.ia = replace(cena.ia.ia, executar=propor)
    cena.ia.pedidos.clear()
    cena.agora.avancar(seconds=421)
    outro = cena.analise()
    outro.ciclo.recuperar_apos_reinicio([WS])
    correr(outro)
    lida = outro.ler(cena.run)
    assert lida.estado == "concluida", lida
    assert [t for t, _ in cena.ia.pedidos].count("fit") == 1
    assert {o.codigo_da_ia for o in lida.ofertas} == {"proposta"}
    fits = arm.tx.execute(
        "SELECT count(*) FROM work_item WHERE acao='avaliar_fit'"
    ).fetchone()[0]
    assert fits == 2
