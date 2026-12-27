"""O número de consultas da leitura não cresce com o número de alvos (#471).

Sem dublê na leitura: conta o que o SQLite de verdade executa. Todos os dados são inventados.
"""

import pytest
import test_acionaveis_api as acionaveis_api
from catalogo_sintetico import cnpj_sintetico
from duravel_sintetico import WS
from test_acionaveis_api import (
    Varios,
    cliente_com_varios,
    lidos,
    ofertas_do_cenario,  # noqa: F401 — fixture
    prontos,
)
from test_investigacao_servico import P
from test_qualificacao_servico import Cenario

from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.execucao.confirmacao_de_site import ServicoDeConfirmacao
from raio_x.execucao.investigacao import ServicoInvestigacao
from raio_x.execucao.investigacao_modelo import OrcamentoDaInvestigacao

pytestmark = pytest.mark.integracao


def test_issue_471_o_lote_responde_como_a_leitura_alvo_por_alvo(arm):
    c = Cenario(arm, icp_antes=True)
    [p] = arm.tx.execute("SELECT prospecting_run_id FROM prospecting_run").fetchone()
    ids_ = arm.qualificacoes.listar_vigentes(WS, p)
    assert ids_
    with arm.execucao.leitura():
        um = c.servico._situacao(c.alvo, "oferta", c.servico._bloqueios())
        lote = c.servico.em_lote([c.alvo])
        assert lote._situacao(c.alvo, "oferta", lote._bloqueios()) == um
    assert um.estado.value == "actionable"


def muitos(arm, monkeypatch, cenarios, quantos):
    """`quantos` alvos investigados e analisados de verdade, cada um com o seu site."""
    monkeypatch.setattr(
        acionaveis_api,
        "DOMINIOS",
        tuple(f"sintetico-{n}.com" for n in range(quantos)),
    )
    monkeypatch.setattr(
        acionaveis_api,
        "CNPJS",
        tuple(cnpj_sintetico(374 + n) for n in range(quantos)),
    )
    # A sugestão de orçamento é por prospecção e não é o que se mede aqui.
    monkeypatch.setattr(
        ServicoInvestigacao,
        "_abrir",
        lambda s, chave, _, o: s._livro(chave).abrir({**o.como_dict(), "ms": 1}),
    )
    # O orçamento do cenário base só paga a leitura de poucos sites: aqui, todos são lidos.
    monkeypatch.setattr(
        acionaveis_api,
        "OrcamentoDaInvestigacao",
        lambda paginas, bytes_, tokens: OrcamentoDaInvestigacao(
            paginas * quantos, bytes_ * quantos, tokens * quantos
        ),
    )
    c = Varios(arm, ufs=("RJ",) * quantos)
    [lidos_do_site] = arm.tx.execute(
        "SELECT count(DISTINCT url_origem) FROM claim_evidence"
        " WHERE workspace_id=? AND url_origem LIKE 'https://sintetico-%'",
        (WS,),
    ).fetchone()
    assert lidos_do_site >= quantos, f"{lidos_do_site} sites lidos de {quantos}"
    cenarios.append(c)
    prontos(c)
    c.servico.ranquear("oferta")
    return c


def confirmar_todos(arm, c):
    """Uma pessoa confirma o site de cada Lead, com um trecho que a análise dele leu."""
    confirmacoes = ServicoDeConfirmacao(
        arm,
        WS,
        site_lido=c.servico.site_lido,
        fonte_restrita=lambda _: False,
        agora=c.agora,
    )
    for alvo in c.alvos:
        lido = arm.tx.execute(
            "SELECT e.evidence_id FROM claim_evidence e"
            " JOIN claim_evidence_ref r USING (workspace_id, evidence_id)"
            " JOIN claim k USING (workspace_id, claim_id)"
            " WHERE e.workspace_id=? AND k.alvo_tipo=? AND k.alvo_id=?"
            " AND e.url_origem LIKE 'https://sintetico-%' LIMIT 1",
            (WS, alvo.tipo, alvo.id),
        ).fetchone()
        if lido is not None:  # nem todo site do cenário tem um trecho lido
            confirmacoes.confirmar(alvo.id, lido[0], nome="Pessoa", motivo="Conferi")
    # Requalificados, os gates passam a citar o trecho com a marca da confirmação.
    c.qualificar()


def test_issue_471_10_e_100_alvos_fazem_o_mesmo_numero_de_consultas(
    tmp_path,
    monkeypatch,
    ofertas_do_cenario,  # noqa: F811
):
    """Um cenário por tamanho serve às três leituras: montá-lo é o que custa (L-042)."""
    consultas: list[str] = []
    abrir = ArmazenamentoSqlite.abrir

    def contando_ao_abrir(pasta):
        armazenamento = abrir(pasta)
        armazenamento.tx.set_trace_callback(consultas.append)
        return armazenamento

    medidas, achados = {}, {}
    for quantos in (10, 100):
        saida = tmp_path / f"saida-{quantos}"
        with abrir(pasta_do_banco(saida)) as arm:
            c = muitos(arm, monkeypatch, ofertas_do_cenario, quantos)
            arm.tx.set_trace_callback(consultas.append)
            consultas.clear()
            meta = c.servico.acionaveis(P).leads_acionaveis
            medidas["meta", quantos] = len(consultas)

            servico = ServicoInvestigacao(
                arm, WS, analise=c.analisador(), agora=c.agora
            )
            consultas.clear()
            pagina = servico.listar(P, depois=None, limite=100)
            medidas["investigacoes", quantos] = len(consultas)
            arm.tx.set_trace_callback(None)
            assert len(pagina.itens) == quantos
            assert all(i.analise and i.qualificacao for i in pagina.itens)
            assert servico.ler(pagina.itens[0].investigation_run_id) == pagina.itens[0]

            cliente = cliente_com_varios(saida, c)
            with monkeypatch.context() as m:
                m.setattr(ArmazenamentoSqlite, "abrir", contando_ao_abrir)
                consultas.clear()
                lista = lidos(cliente, limite=1)["total"]
                medidas["lista", quantos] = len(consultas)
            achados[quantos] = (meta, pagina.resumo_da_meta.leads_acionaveis, lista)
    assert min(*achados[10], *achados[100]) >= 5, achados
    for rota in ("meta", "investigacoes", "lista"):
        assert medidas[rota, 10] == medidas[rota, 100], medidas


def test_issue_471_site_sem_cnpj_nao_faz_a_listagem_consultar_por_alvo(
    tmp_path,
    monkeypatch,
    ofertas_do_cenario,  # noqa: F811
):
    """A confirmação de site (#372) só entra em jogo quando o site não mostra o CNPJ.

    A leitura é medida com as confirmações pendentes e, no mesmo cenário, depois delas.
    Aqui bastam 10 e 30 alvos: já mostram consulta por alvo, e cada um custa caro (L-042).
    """
    com_cnpj = acionaveis_api.pagina
    monkeypatch.setattr(
        acionaveis_api, "pagina", lambda **campos: com_cnpj(**{**campos, "taxID": None})
    )
    consultas: list[str] = []
    medidas = {}
    for quantos in (10, 30):
        saida = tmp_path / f"saida-{quantos}"
        with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
            c = muitos(arm, monkeypatch, ofertas_do_cenario, quantos)
            for momento in ("pendentes", "confirmados"):
                if momento == "confirmados":
                    confirmar_todos(arm, c)
                servico = ServicoInvestigacao(
                    arm, WS, analise=c.analisador(), agora=c.agora
                )
                arm.tx.set_trace_callback(consultas.append)
                consultas.clear()
                pagina = servico.listar(P, depois=None, limite=100)
                arm.tx.set_trace_callback(None)
                medidas[momento, quantos] = len(consultas)
                lidas = [i.qualificacao for i in pagina.itens]
                assert len(lidas) == quantos
                if momento == "confirmados":
                    assert sum("confirmacao" in lida for lida in lidas) >= 5
                else:
                    assert sum("confirmar_site" in str(x) for x in lidas) >= 5
                # Lido um por um, sem lote, cada item diz o mesmo.
                for item in pagina.itens[:10]:
                    assert servico.ler(item.investigation_run_id) == item
    for momento in ("pendentes", "confirmados"):
        assert medidas[momento, 10] == medidas[momento, 30], medidas
