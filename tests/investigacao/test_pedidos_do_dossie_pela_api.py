"""Os pedidos de Atualizar e Reanalisar que o dossiê faz, com o socket bloqueado (#492).

O coletor é o simulado: ele anota cada pedido de rede que receberia.
"""

import pytest
from test_analise_duravel import PAGINA
from test_analise_reanalise import B2, TOKENS, Ia, Portfolio, aplicacao, esperar
from test_investigacao_servico import Servidor
from test_investigacao_web import pedido, selecionar

from raio_x import cli

pytestmark = pytest.mark.integracao


def test_reanalisar_nao_le_sites_e_atualizar_le_pelo_coletor_simulado(tmp_path):
    rede = Servidor(**{"example.com": PAGINA})
    portfolio, ia = Portfolio(cli.WORKSPACE_BETA), Ia()
    with aplicacao(tmp_path, portfolio, ia, rede) as c:
        base, ids = selecionar(c)
        consulta = c.get(base + "/investigacao").json()
        limites = consulta["sugestao"] | {"tokens": TOKENS}
        candidato, run = next(iter(ids.items()))
        envio = pedido(limites, (candidato, "example.com"))
        assert c.post(base + "/investigacao", json=envio).status_code == 201

        def analisada():
            bloco = c.get("/api/tarefas/" + run).json()["investigacao"]["analise"]
            return bloco and bloco["estado"] == "concluida"

        esperar(analisada)

        # Como na tela, o que reanalisar e o que atualizar saem do dossiê.
        (empresa,) = c.get("/api/empresas").json()["itens"]
        dossie = c.get(f"/api/empresas/{empresa['company_id']}/dossie").json()
        (feita,) = dossie["investigacoes"]
        prospeccao = feita["prospecting_run_id"]
        assert feita["original_id"] == run

        portfolio.mudar(1, B2)
        lidos = list(rede.pedidos)
        assert lidos
        reanalise = f"/api/prospeccoes/{prospeccao}/reanalise"
        corpo = {"confirmacao_orcamento": {"tokens": TOKENS}}
        assert c.post(reanalise, json=corpo).status_code == 201
        esperar(lambda: c.post(reanalise, json=corpo).json()["execucoes"] == [])
        assert rede.pedidos == lidos

        parte = {k: v // len(ids) for k, v in limites.items()}
        atualizacao = c.post(
            f"/api/prospeccoes/{prospeccao}/atualizacao",
            json={"investigation_run_id": run, "confirmacao_orcamento": parte},
        )
        assert atualizacao.status_code == 201, atualizacao.text
        nova = atualizacao.json()["investigation_run_id"]
        esperar(
            lambda: (
                c.get("/api/tarefas/" + nova).json()["estado_execucao"] == "concluida"
            )
        )
        novos = rede.pedidos[len(lidos) :]
        assert novos and all("//example.com/" in url for url in novos)
