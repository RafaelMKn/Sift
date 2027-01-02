"""O número de consultas da leitura não cresce com o número de alvos (#471).

Sem dublê na leitura: conta o que o SQLite de verdade executa. Todos os dados são inventados.
"""

import json
from collections import Counter
from dataclasses import replace

import pytest
import test_acionaveis_api as acionaveis_api
from analise_sintetica import Simulador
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

from raio_x.db import sqlite_grafo
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.db.sqlite_em_lote import ArmazenamentoEmLote, _Memoria
from raio_x.erros import ErroPersistencia
from raio_x.evidencias.servico import ServicoEvidencias
from raio_x.execucao.analise import ServicoAnalise
from raio_x.execucao.analise_modelo import Passo
from raio_x.execucao.confirmacao_de_site import ServicoDeConfirmacao
from raio_x.execucao.investigacao import ServicoInvestigacao
from raio_x.execucao.investigacao_modelo import OrcamentoDaInvestigacao
from raio_x.execucao.qualificacao import ServicoQualificacao
from raio_x.listas import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.listas.servico import ListasGravadas
from raio_x.oportunidades.servico import ServicoOportunidades
from raio_x.ranking.servico import HistoricoDeRankings

pytestmark = pytest.mark.integracao


def telefone(n):
    """Um telefone válido e só dele para o n-ésimo alvo: o cenário base só numera até 9."""
    return f"(11) 5555-{100 + n:04d}"


def investigados(arm, monkeypatch, cenarios, quantos, ufs=None):
    """`quantos` alvos investigados e analisados de verdade, cada um com o seu site."""
    base = acionaveis_api.pagina

    def com_telefone(**campos):
        n = int(campos["legalName"].split()[-1])
        return base(**{**campos, "telephone": telefone(n)})

    monkeypatch.setattr(acionaveis_api, "pagina", com_telefone)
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
    c = Varios(arm, ufs=ufs or ("RJ",) * quantos)
    [lidos_do_site] = arm.tx.execute(
        "SELECT count(DISTINCT url_origem) FROM claim_evidence"
        " WHERE workspace_id=? AND url_origem LIKE 'https://sintetico-%'",
        (WS,),
    ).fetchone()
    assert lidos_do_site == quantos, f"{lidos_do_site} sites lidos de {quantos}"
    cenarios.append(c)
    return c


def muitos(arm, monkeypatch, cenarios, quantos):
    """`investigados`, já qualificados e no ranking."""
    c = investigados(arm, monkeypatch, cenarios, quantos)
    prontos(c)
    c.servico.ranquear("oferta")
    return c


def confirmacoes_de(arm, c):
    return ServicoDeConfirmacao(
        arm,
        WS,
        site_lido=c.servico.site_lido,
        fonte_restrita=lambda _: False,
        agora=c.agora,
    )


def unidade_do_site(arm, n):
    """A unidade do n-ésimo alvo e um trecho lido no site dela, ou `None`."""
    return arm.tx.execute(
        "SELECT k.alvo_id, e.evidence_id FROM claim_evidence e"
        " JOIN claim_evidence_ref r USING (workspace_id, evidence_id)"
        " JOIN claim k USING (workspace_id, claim_id)"
        " WHERE e.workspace_id=? AND k.alvo_tipo='establishment'"
        " AND e.url_origem LIKE ? ORDER BY k.rowid LIMIT 1",
        (WS, f"https://sintetico-{n - 1}.com%"),
    ).fetchone()


def confirmar_todos(arm, c):
    """Uma pessoa confirma o site de cada Lead, com um trecho que a análise dele leu."""
    confirmacoes = confirmacoes_de(arm, c)
    for n in range(1, len(c.alvos) + 1):
        if (lido := unidade_do_site(arm, n)) is not None:
            confirmacoes.confirmar(*lido, nome="Pessoa", motivo="Conferi")
    # Requalificados, os gates passam a citar o trecho com a marca da confirmação.
    c.qualificar()


def alvo_por_alvo(monkeypatch):
    """Sem lote e sem memória: cada leitura vai ao banco na hora, como antes da #471."""
    monkeypatch.setattr(ServicoQualificacao, "em_lote", lambda servico, _: servico)
    monkeypatch.setattr(ServicoAnalise, "em_lote", lambda servico, _: servico)
    monkeypatch.setattr(ServicoInvestigacao, "_em_lote", lambda servico, _: servico)


def ler_tudo(arm, c, cliente):
    """A meta, a listagem em duas páginas e os acionáveis da lista."""
    servico = ServicoInvestigacao(arm, WS, analise=c.analisador(), agora=c.agora)
    primeira = servico.listar(P, depois=None, limite=4)
    segunda = servico.listar(P, depois=primeira.proximo, limite=4)
    return (
        c.servico.acionaveis(P),
        primeira.resumo_da_meta,
        primeira.itens + segunda.itens,
        lidos(cliente),
    )


def duas_ofertas(monkeypatch):
    """Uma segunda oferta no cenário, com a IA simulada respondendo o Fit das duas."""
    [oferta] = acionaveis_api.OFERTAS
    ambas = (oferta, replace(oferta, oferta_id="oferta-b", nome="Outra oferta"))
    monkeypatch.setattr(acionaveis_api, "OFERTAS", ambas)
    fit_de_uma = Simulador.fit

    def fit_das_duas(simulador, sistema, usuario):
        resposta = json.loads(fit_de_uma(simulador, sistema, usuario))
        [fit] = resposta["fit"]
        resposta["fit"] = [
            {**fit, "produto": f"Oferta {i}: {o.nome}"} for i, o in enumerate(ambas, 1)
        ]
        return json.dumps(resposta)

    monkeypatch.setattr(Simulador, "fit", fit_das_duas)


# Colunas de conteúdo que a cópia marca: uma linha que vaze de lá muda o que se lê.
MARCADAS = {
    "criada_em",
    "motivo",
    "recurso_valor",
    "trecho",
    "url_origem",
    "valor",
    "valor_corrigido",
    "valor_evidenciado",
}


def copiar_para_outro_workspace(arm):
    """Todo o Workspace do cenário repetido noutro, com os mesmos ids."""
    arm.tx.execute("PRAGMA foreign_keys = OFF")
    arm.tx.execute("PRAGMA ignore_check_constraints = ON")
    # Sem os gatilhos, que recusam a cópia linha a linha; eles não mudam o que se lê.
    gatilhos = arm.tx.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='trigger'"
    ).fetchall()
    for nome, _ in gatilhos:
        arm.tx.execute(f"DROP TRIGGER {nome}")
    for (tabela,) in arm.tx.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall():
        colunas = [x[1] for x in arm.tx.execute(f"PRAGMA table_info({tabela})")]
        if "workspace_id" not in colunas:
            continue
        valores = {k: k for k in colunas} | {k: "'vazou'" for k in MARCADAS}
        valores |= {
            # Depois do deste na ordem: onde a última linha vale, vale a de lá.
            "workspace_id": "'ws-zz-outro'",
            "chave": "x'00'",
            "resultado_parcial": "json_set(resultado_parcial, '$.vazou', 1)",
        }
        arm.tx.execute(
            f"INSERT INTO {tabela} ({', '.join(colunas)})"  # noqa: S608
            f" SELECT {', '.join(valores[k] for k in colunas)} FROM {tabela}"
            " WHERE workspace_id = ?",
            (WS,),
        )
    # E uma qualificação a mais para as mesmas unidades, a mais nova de todas, que só existe lá.
    outras = {
        "qualification_id": "'vazou-' || qualification_id",
        "chave_da_entrada": "'vazou-' || substr(chave_da_entrada, 7)",
        "sequencia": "sequencia + 1000",
    }
    for tabela in ("qualification", "qualification_vigencia"):
        colunas = [x[1] for x in arm.tx.execute(f"PRAGMA table_info({tabela})")]
        valores = {k: outras.get(k, k) for k in colunas}
        arm.tx.execute(
            f"INSERT INTO {tabela} ({', '.join(colunas)})"  # noqa: S608
            f" SELECT {', '.join(valores[k] for k in colunas)} FROM {tabela}"
            " WHERE workspace_id = 'ws-zz-outro'"
        )
    for _, sql in gatilhos:
        arm.tx.execute(sql)


def preparacao_que_falhou(arm, unidade):
    """Uma preparação mais nova da unidade que falhou no meio: não é a que vale."""
    colunas = [x[1] for x in arm.tx.execute("PRAGMA table_info(work_item)")]
    valores = {k: k for k in colunas} | {
        "work_item_id": "'falhou-no-meio'",
        "recurso": "recurso || '-de-novo'",
        "estado": "'falhou'",
        "resultado_parcial": "json_set(resultado_parcial,"
        " '$.conteudo.snapshot_ids', json_array())",
    }
    arm.tx.execute(
        f"INSERT INTO work_item ({', '.join(colunas)})"  # noqa: S608
        f" SELECT {', '.join(valores[k] for k in colunas)} FROM work_item"
        " WHERE workspace_id=? AND acao=? AND estado='concluido'"
        " AND json_extract(resultado_parcial,'$.conteudo.resolucao.alvo[1]')=?"
        " ORDER BY rowid DESC LIMIT 1",
        (WS, Passo.PREPARAR, unidade),
    )


def lotes_abertos(monkeypatch):
    abertos = []
    iniciar = ArmazenamentoEmLote.__init__

    def guardando(lote, *args):
        iniciar(lote, *args)
        abertos.append(lote)

    monkeypatch.setattr(ArmazenamentoEmLote, "__init__", guardando)
    return abertos


def conferir_o_que_o_lote_guardou(lotes):
    """A regra do lote: cada resposta guardada é a que a porta daria, lida na hora."""
    conferidas = Counter()
    for lote in lotes:
        for nome_da_porta, porta in vars(lote).items():
            if not isinstance(porta, _Memoria):
                continue
            for (operacao, args), guardado in porta._lidas.items():
                lido = getattr(porta._porta, operacao)(*args)
                assert lido == guardado, (nome_da_porta, operacao, args)
                conferidas[operacao] += 1
    return conferidas


def em_lote_igual_a_alvo_por_alvo(arm, c, cliente, monkeypatch):
    em_lote = ler_tudo(arm, c, cliente)
    with monkeypatch.context() as m:
        alvo_por_alvo(m)
        assert ler_tudo(arm, c, cliente) == em_lote
    return em_lote


def test_issue_471_o_lote_responde_como_a_leitura_alvo_por_alvo(
    tmp_path,
    monkeypatch,
    ofertas_do_cenario,  # noqa: F811
):
    """Vários estados e duas ofertas: o que vem do lote e da memória é o que está no banco."""
    duas_ofertas(monkeypatch)
    com_cnpj = acionaveis_api.pagina

    def sem_cnpj_no_3_e_no_4(**campos):
        if campos["legalName"].split()[-1] in ("3", "4"):
            campos["taxID"] = None
        return com_cnpj(**campos)

    monkeypatch.setattr(acionaveis_api, "pagina", sem_cnpj_no_3_e_no_4)
    saida = tmp_path / "saida"
    with ArmazenamentoSqlite.abrir(pasta_do_banco(saida)) as arm:
        ufs = ("RJ", "MG", "RJ", "RJ", "RJ", "RJ")
        c = investigados(arm, monkeypatch, ofertas_do_cenario, 6, ufs)
        cliente = cliente_com_varios(saida, c)
        # Sem ICP ativo: a prévia.
        em_lote_igual_a_alvo_por_alvo(arm, c, cliente, monkeypatch)

        # No 4º, uma confirmação desfeita e outra depois: vale a mais nova.
        confirmacoes = confirmacoes_de(arm, c)
        confirmada = unidade_do_site(arm, 4)
        antiga = confirmacoes.confirmar(*confirmada, nome="Pessoa", motivo="Conferi")
        confirmacoes.desfazer(antiga.confirmacao_id, nome="Pessoa", motivo="Engano")
        confirmacoes.confirmar(*confirmada, nome="Pessoa", motivo="Conferi de novo")
        # Uma ainda mais nova, mas de outro site da mesma unidade, não vale para este.
        arm.tx.execute(
            "INSERT INTO confirmacao_de_site SELECT workspace_id, establishment_id,"
            " 'outro.example', 99, 'de-outro-site', evidence_id, confirmado_por,"
            " 'Outro site', criado_em, leitura FROM confirmacao_de_site"
            " WHERE workspace_id=? AND ordem=1",
            (WS,),
        )
        # As ofertas mudam de critério: cada alvo ganha uma segunda análise (#326). O saldo dá
        # para todas: com pouco, quem fica sem a sua varia de uma rodada para outra.
        c.ofertas = tuple(replace(o, criterios=("Outro critério",)) for o in c.ofertas)
        assert len(c.analisador().reanalisar(P, tokens=10_000_000).execucoes) == 6
        c.analisar()
        c.ativar_icp("uf:um_de:RJ,SP")
        for oferta_id in ("oferta", "oferta-b"):
            for alvo in c.alvos:
                c.servico.qualificar(alvo, oferta_id)
            c.servico.ranquear(oferta_id)
        # Depois de qualificar: o 5º é bloqueado e o CNPJ do 6º é corrigido.
        ListasGravadas(
            arm.listas,
            vigente=lambda *_: None,
            contatos=lambda *_: None,
            agora=c.agora,
        ).bloquear(
            WS,
            TipoDeBloqueio.TELEFONE,
            telefone(5),
            MotivoDoBloqueio.PEDIDO_DO_CONTATO,
            autor="pessoa",
        )
        # Nada fica de uma leitura para a outra: a correção a seguir tem de aparecer.
        em_lote_igual_a_alvo_por_alvo(arm, c, cliente, monkeypatch)
        [claim_do_cnpj] = arm.tx.execute(
            "SELECT claim_id FROM claim WHERE workspace_id=? AND alvo_id=?"
            " AND campo='cnpj' LIMIT 1",
            (WS, unidade_do_site(arm, 6)[0]),
        ).fetchone()
        evidencias = ServicoEvidencias(
            arm.evidencias,
            arm.observacoes,
            fonte_restrita=lambda _: False,
            agora=c.agora,
        )
        evidencias.registrar_revisao(
            WS,
            claim_do_cnpj,
            revisor="pessoa",
            motivo="teste",
            valor_corrigido=cnpj_sintetico(999),
        )
        # Uma pessoa edita os briefings, e uma preparação do 1º falha no meio.
        oportunidades = ServicoOportunidades(
            arm.oportunidades, evidencias, agora=c.agora
        )
        for (oportunidade_id,) in arm.tx.execute(
            "SELECT oportunidade_id FROM oportunidade WHERE workspace_id=?", (WS,)
        ).fetchall():
            oportunidades.editar_briefing(
                WS,
                oportunidade_id,
                autor="pessoa",
                motivo="teste",
                texto_da_pessoa="Anotação inventada",
            )
        preparacao_que_falhou(arm, unidade_do_site(arm, 1)[0])

        _, _, itens, _ = em_lote_igual_a_alvo_por_alvo(arm, c, cliente, monkeypatch)
        estados = Counter(o["estado"] for i in itens for o in i.qualificacao["ofertas"])
        assert estados == {
            "actionable": 4,  # 1º e 4º, nas duas ofertas
            "ineligible": 2,  # 2º: fora do ICP
            "pending": 2,  # 3º: sem CNPJ no site
            "blocked": 2,  # 5º
            "stale": 2,  # 6º
        }
        confirmados = [i for i in itens if "confirmacao" in i.qualificacao]
        assert [i.qualificacao["confirmacao"]["motivo"] for i in confirmados] == [
            "Conferi de novo"
        ]
        com_posicao = Counter(
            o["oferta_id"]
            for i in itens
            for o in i.qualificacao["ofertas"]
            if o["ranking"] is not None and o["ranking"]["posicao"] is not None
        )
        assert com_posicao == {"oferta": 2, "oferta-b": 2}

        # Dois Workspaces no mesmo banco: a leitura deste não muda.
        antes = ler_tudo(arm, c, cliente)
        copiar_para_outro_workspace(arm)
        assert ler_tudo(arm, c, cliente) == antes
        lotes = lotes_abertos(monkeypatch)
        c.servico.acionaveis(P)
        ServicoInvestigacao(arm, WS, analise=c.analisador(), agora=c.agora).listar(
            P, depois=None, limite=100
        )
        conferidas = conferir_o_que_o_lote_guardou(lotes)
        assert len(conferidas) >= 30, conferidas


def test_issue_471_o_lote_nao_le_claim_de_outro_workspace(arm):
    c = Cenario(arm, icp_antes=True)
    alvo = (WS, c.alvo.tipo, c.alvo.id)
    so_deste = arm.evidencias.listar_claims_do_alvo(*alvo)
    # O mesmo alvo, com os mesmos ids, noutro Workspace.
    arm.tx.execute(
        "INSERT INTO claim SELECT 'outro-workspace', claim_id, alvo_tipo, alvo_id,"
        " campo, valor, dimensao, natureza, criado_em FROM claim WHERE workspace_id=?",
        (WS,),
    )
    with arm.execucao.leitura():
        lote = c.servico.em_lote([c.alvo])
        assert lote.arm.evidencias.listar_claims_do_alvo(*alvo) == so_deste


def test_issue_471_o_teto_do_grafo_vale_na_leitura_em_lote(
    arm,
    monkeypatch,
    ofertas_do_cenario,  # noqa: F811
):
    """O lote não passa do teto de linhas de uma leitura: nem devolve o que a leitura sem lote
    recusaria, nem recusa o que ela devolveria."""
    c = Varios(arm)
    ofertas_do_cenario.append(c)
    sem_lote = {
        (operacao, tabela): [getattr(arm.grafo, operacao)(WS, run) for run in c.runs]
        for operacao, tabela in (
            ("listar_nos", "grafo_no"),
            ("listar_arestas", "grafo_aresta"),
        )
    }
    consultas: list[str] = []
    arm.tx.set_trace_callback(consultas.append)

    def adiantado(teto):
        monkeypatch.setattr(sqlite_grafo, "LIMITE_DA_LEITURA", teto)
        lote = ArmazenamentoEmLote(arm, WS)
        consultas.clear()
        lote.adiantar_monitor(c.runs, [])
        return lote.grafo

    for (operacao, tabela), esperado in sem_lote.items():
        maior, total = max(map(len, esperado)), sum(map(len, esperado))
        assert 0 < maior < total, (tabela, maior, total)
        # No teto da página inteira, adiantado; um abaixo, lido por investigação.
        for teto, leituras in ((total, 0), (total - 1, len(c.runs))):
            grafo = adiantado(teto)
            assert any(
                f"FROM {tabela} " in x and x.endswith(f"LIMIT {teto + 1}")
                for x in consultas
            )
            consultas.clear()
            assert [getattr(grafo, operacao)(WS, run) for run in c.runs] == esperado
            assert len(consultas) == leituras
        # Uma investigação que sozinha passa do teto é recusada, com ou sem o lote.
        grafo = adiantado(maior - 1)
        with pytest.raises(ErroPersistencia):
            [getattr(grafo, operacao)(WS, run) for run in c.runs]


def conferencias(monkeypatch):
    """Quantas vezes cada Claim e cada ranking são conferidos."""
    vezes: Counter[tuple[str, str]] = Counter()
    do_claim = ServicoEvidencias.situacao_por_politica
    do_ranking = HistoricoDeRankings.vigente

    def claim(servico, ws, claim_id, **opcoes):
        vezes["claim", claim_id] += 1
        return do_claim(servico, ws, claim_id, **opcoes)

    def ranking(historico, ws, oferta_id):
        vezes["ranking", oferta_id] += 1
        return do_ranking(historico, ws, oferta_id)

    monkeypatch.setattr(ServicoEvidencias, "situacao_por_politica", claim)
    monkeypatch.setattr(HistoricoDeRankings, "vigente", ranking)
    return vezes


def test_issue_471_10_e_100_alvos_fazem_o_mesmo_numero_de_consultas(
    tmp_path,
    monkeypatch,
    ofertas_do_cenario,  # noqa: F811
):
    """Um cenário por tamanho serve às três leituras: montá-lo é o que custa (L-042).

    Todos os alvos são acionáveis, o estado que mais custa, e a listagem confere cada Claim e
    o ranking uma vez só. A página com parte dos alvos lê um segundo lote, o da meta: por isso
    meia página se compara com meia página (com 100 alvos, a de 50 da tela).
    """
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
            na_pagina = {}
            for recorte, limite in (("meia página", quantos // 2), ("tudo", 1000)):
                with monkeypatch.context() as m:
                    vezes = conferencias(m)
                    consultas.clear()
                    pagina = servico.listar(P, depois=None, limite=limite)
                    medidas[recorte, quantos] = len(consultas)
                na_pagina[recorte] = len(pagina.itens)
                assert all(i.analise and i.qualificacao for i in pagina.itens)
                estados = Counter(
                    o["estado"] for i in pagina.itens for o in i.qualificacao["ofertas"]
                )
                assert estados == {"actionable": len(pagina.itens)}
                assert pagina.resumo_da_meta.leads_acionaveis == quantos
                assert vezes["ranking", "oferta"] == 1
                assert set(vezes.values()) == {1}, vezes.most_common(3)
            arm.tx.set_trace_callback(None)
            assert servico.ler(pagina.itens[0].investigation_run_id) == pagina.itens[0]

            cliente = cliente_com_varios(saida, c)
            with monkeypatch.context() as m:
                m.setattr(ArmazenamentoSqlite, "abrir", contando_ao_abrir)
                consultas.clear()
                lista = lidos(cliente, limite=1)["total"]
                medidas["lista", quantos] = len(consultas)
            achados[quantos] = (meta, *na_pagina.values(), lista)
    # Acionáveis na meta, na meia página, na página com todos e na lista.
    assert achados == {10: (10, 5, 10, 10), 100: (100, 50, 100, 100)}
    for rota in ("meta", "meia página", "tudo", "lista"):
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
    medidas, achados = {}, {}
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
                achados[momento, quantos] = (
                    sum("confirmar_site" in str(x) for x in lidas),
                    sum("confirmacao" in x for x in lidas),
                )
                # Lido um por um, sem lote, cada item diz o mesmo.
                for item in pagina.itens[:10]:
                    assert servico.ler(item.investigation_run_id) == item
    assert achados == {  # (com a confirmação oferecida, com o site confirmado)
        ("pendentes", 10): (10, 0),
        ("confirmados", 10): (0, 10),
        ("pendentes", 30): (30, 0),
        ("confirmados", 30): (0, 30),
    }
    for momento in ("pendentes", "confirmados"):
        assert medidas[momento, 10] == medidas[momento, 30], medidas
