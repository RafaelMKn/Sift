"""A lista de acionáveis depois da leitura em lote (#471).

Inclui as regras que a ressalva 5 do laudo do PR #488 achou sem teste. Dados inventados.
"""

from types import SimpleNamespace

import pytest
from duravel_sintetico import WS
from fastapi.testclient import TestClient
from prospeccao_sintetica import dados_do_candidato, gravar_prospeccao
from test_acionaveis_api import (
    PEDIDO,
    ROTA,
    app_ligada,
    arm,  # noqa: F401 — fixture
    cliente_com_varios,
    de_prospeccao,
    ids,
    lidos,
    listas_gravadas,
    ofertas_do_cenario,  # noqa: F401 — fixture
    prontos,
    recusa,
    saida,  # noqa: F401 — fixture
    tres,  # noqa: F401 — fixture
)
from test_analise_duravel import OFERTAS, relogio

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.execucao.qualificacao import ServicoQualificacao
from raio_x.listas.servico import ContatosDoAlvo, ListasGravadas

pytestmark = pytest.mark.integracao


def test_issue_471_lead_sem_posicao_vem_depois_dos_posicionados(saida, tres):  # noqa: F811
    c = tres()
    c.ativar_icp("uf:um_de:RJ,SP")
    primeiro, *demais = c.alvos
    for alvo in demais:
        c.servico.qualificar(alvo, "oferta")
    c.servico.ranquear("oferta")
    c.servico.qualificar(primeiro, "oferta")  # entrou depois do ranking
    corpo = lidos(cliente_com_varios(saida, c))
    assert [lead["posicao"] for lead in corpo["acionaveis"]] == [1, 2, None]
    assert ids(corpo)[-1] == primeiro.id


def test_issue_471_mudar_so_os_nao_conferidos_recusa_o_cursor(
    saida,  # noqa: F811
    tres,  # noqa: F811
    monkeypatch,
):
    c = tres()
    prontos(c)
    ilegivel = c.alvos[2]
    original = ListasGravadas._contatos_dos

    def com_contato_ilegivel(servico, ws, alvos):
        lidos_ = dict(original(servico, ws, alvos))
        if ilegivel in lidos_:
            empresa, _ = lidos_[ilegivel]
            lidos_[ilegivel] = empresa, ContatosDoAlvo(telefones=("555-marcador",))
        return lidos_

    monkeypatch.setattr(ListasGravadas, "_contatos_dos", com_contato_ilegivel)
    cliente = cliente_com_varios(saida, c)
    primeira = lidos(cliente, limite=1)
    assert primeira["total"] == 2
    lead = {"alvo_tipo": ilegivel.tipo, "alvo_id": ilegivel.id, "escopo": "geral"}
    retirada = {"motivo": "correcao", "leads": [lead]}
    assert cliente.post(ROTA + "/retiradas", json=retirada).status_code == 200
    assert lidos(cliente, limite=1)["total"] == 2
    recusa(
        cliente.get(
            ROTA + "/acionaveis", params={"limite": 1, "depois": primeira["proxima"]}
        ),
        409,
        "cursor_desatualizado",
    )


def test_issue_471_prospeccao_sem_selecao_nao_vira_lista(
    saida,  # noqa: F811
    arm,  # noqa: F811
    ofertas_do_cenario,  # noqa: F811
):
    c = SimpleNamespace(agora=relogio(), ofertas=OFERTAS)
    ofertas_do_cenario.append(c)
    gravar_prospeccao(arm, WS, candidatos=[("osm:node:1", dados_do_candidato(1))])
    cliente = TestClient(app_ligada(saida, c))
    recusa(de_prospeccao(cliente), 409, "prospeccao_nao_concluida")
    assert listas_gravadas(arm) == []


def test_issue_471_prospeccao_sem_lead_da_oferta_pedida(saida, tres, arm):  # noqa: F811
    c = tres()
    prontos(c)
    c.analisar()
    cliente = TestClient(app_ligada(saida, c))
    recusa(de_prospeccao(cliente, oferta_id="outra"), 409, "prospeccao_sem_leads")
    assert listas_gravadas(arm) == []


def test_issue_471_lista_por_selecao_no_mesmo_escopo_nao_e_a_congelada(
    saida,  # noqa: F811
    tres,  # noqa: F811
):
    c = tres()
    prontos(c)
    c.analisar()
    cliente = TestClient(app_ligada(saida, c))
    nova = {k: PEDIDO[k] for k in ("list_id", "nome", "oferta_id")}
    assert cliente.post("/api/listas", json=nova).status_code == 200
    leads = [
        {"alvo_tipo": a.tipo, "alvo_id": a.id, "escopo": "padrao"} for a in c.alvos
    ]
    pedido = {"motivo": "selecao", "leads": leads}
    url = f"/api/listas/{PEDIDO['list_id']}/leads"
    assert cliente.post(url, json=pedido).status_code == 200
    recusa(de_prospeccao(cliente), 409, "lista_ja_existe")


def test_issue_471_o_limite_nao_muda_a_leitura_de_contatos(
    saida,  # noqa: F811
    tres,  # noqa: F811
    monkeypatch,
):
    c = tres()
    prontos(c)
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
        lidos(cliente, limite=limite)
        medidas[limite] = len([s for s in consultas if "claim_do_alvo" in s])
    assert 0 < medidas[1] == medidas[3] <= 2, medidas


def test_issue_471_bloquear_durante_a_leitura_responde_e_nao_mistura(
    saida,  # noqa: F811
    tres,  # noqa: F811
    monkeypatch,
):
    c = tres()
    prontos(c)
    cliente = cliente_com_varios(saida, c)
    outro = TestClient(app_ligada(saida, c))
    original, respostas = ServicoQualificacao._coletar, []

    def coletar(*args):
        if not respostas:
            bloqueio = {
                "tipo": "telefone",
                "valor": "(11) 5555-0101",
                "motivo": "pedido_do_contato",
            }
            respostas.append(None)
            respostas[0] = outro.post("/api/bloqueios", json=bloqueio).status_code
        return original(*args)

    monkeypatch.setattr(ServicoQualificacao, "_coletar", coletar)
    assert lidos(cliente)["total"] == 3
    assert respostas == [200]
    assert lidos(cliente)["total"] == 2
