"""Grafo de pistas persistido (#152): arestas com evidência e origem, Actions ligadas a WorkItems,
RunEvent das decisões e reprocessamento sem duplicar.

Relógio e ids injetados; nenhum teste dorme. Só dados sintéticos (domínios reservados).
"""

import hashlib
import json

import pytest
from ciclo_sintetico import CapturaLog
from execucao_sintetica import WS_A, levar_a
from grafo_sintetico import (
    CNPJ,
    SITE,
    Contagens,
    contar,
    criar_run,
    novo_servico,
    rotear,
    so_a_semente,
)

from raio_x.db import sqlite_grafo
from raio_x.erros import (
    ConflitoDeIdentidade,
    ErroPersistencia,
    ExecucaoInvalida,
    ReferenciaInexistente,
)
from raio_x.execucao.fila import Fila
from raio_x.execucao.grafo import (
    sha256_do_recurso,
    NEGACAO_NAO_CLASSIFICADA,
    EVENTO_ACEITA,
    EVENTO_ATUALIZADO,
    EVENTO_DESCARTADA,
    EVENTO_NEGADA,
)
from raio_x.pistas import Action, Motivo, MotivoNegacao, Roteamento

RUN = "run-1"


@pytest.fixture
def mundo(arm):
    criar_run(arm)
    return arm, novo_servico(arm)


def _eventos(arm, ws=WS_A, run=RUN):
    return arm.execucao.listar_eventos(ws, "investigation_run", run)


def _nomes(arm, **kw):
    return [e["evento"] for e in _eventos(arm, **kw)]


# ---------------------------------------------------------------------- critério 1
def test_cada_aresta_fica_no_banco_com_origem_e_evidencia(mundo):
    arm, servico = mundo
    roteamento = rotear()
    servico.gravar(RUN, roteamento)

    linhas = arm.tx.execute(
        "SELECT relacao, de_tipo, de_valor, para_tipo, para_valor, origem_adaptador, origem_fonte,"
        " origem_recurso_tipo, origem_recurso_valor, evidence_id, escopo, identidades"
        " FROM grafo_aresta WHERE workspace_id = ? AND investigation_run_id = ?",
        (WS_A, RUN),
    ).fetchall()
    esperado = {
        (
            a.relacao.value,
            a.de.tipo,
            a.de.valor,
            a.para.tipo,
            a.para.valor,
            a.origem.adaptador,
            a.origem.fonte,
            a.origem.recurso.tipo,
            a.origem.recurso.valor,
            a.evidencia.evidence_id,
            a.escopo,
            json.dumps(list(a.identidades), separators=(",", ":")),
        )
        for a in roteamento.arestas
    }
    assert len(linhas) == len(roteamento.arestas) > 0
    assert set(linhas) == esperado
    # Nenhuma aresta sem origem nem sem evidência.
    assert all(all(c[5:10]) for c in linhas)


def test_duas_fontes_na_mesma_relacao_sao_duas_arestas_cada_uma_com_a_sua_evidencia(
    mundo,
):
    arm, servico = mundo
    servico.gravar(RUN, rotear())
    evidencias = {
        r[0]
        for r in arm.tx.execute(
            "SELECT evidence_id FROM grafo_aresta WHERE workspace_id = ? AND para_valor = ?"
            " AND relacao = 'declara' AND de_tipo = 'cnpj'",
            (WS_A, "example.com.br"),
        )
    }
    assert evidencias == {"ev-rfb-2", "ev-rfb-3"}


def test_ler_devolve_o_mesmo_grafo_que_o_roteador_produziu(mundo):
    _, servico = mundo
    roteamento = rotear()
    servico.gravar(RUN, roteamento)
    grafo = servico.ler(RUN)
    assert grafo.nos == roteamento.nos
    assert grafo.arestas == roteamento.arestas
    assert tuple(a.acao for a in grafo.acoes) == tuple(
        sorted(roteamento.acoes, key=lambda a: (a.acao, a.recurso, a.escopo))
    )


@pytest.mark.parametrize(
    "colunas",
    [
        {"evidence_id": ""},
        {"origem_fonte": ""},
        {"origem_adaptador": "Adaptador Com Espaço"},
        {"relacao": "inventada"},
        {"identidades": "{}"},
        {"para_tipo": "dominio", "para_valor": "example.com"},  # aresta de si para si
    ],
)
def test_o_banco_recusa_a_aresta_sem_origem_ou_sem_evidencia_ou_malformada(
    mundo, colunas
):
    arm, servico = mundo
    servico.gravar(RUN, so_a_semente())
    aresta = {
        "relacao": "declara",
        "de_tipo": "dominio",
        "de_valor": "example.com",
        "para_tipo": "dominio",
        "para_valor": "example.com",
        "origem_adaptador": "leitor_site",
        "origem_fonte": "fonte",
        "origem_recurso_tipo": "dominio",
        "origem_recurso_valor": "example.com",
        "evidence_id": "ev-x",
        "escopo": "completo",
        "identidades": [],
    }
    if "para_valor" not in colunas:
        aresta["para_valor"] = "example.com.br"
    aresta.update(colunas)
    antes = contar(arm)
    with pytest.raises(ErroPersistencia):
        arm.grafo.gravar_arestas(WS_A, RUN, [aresta], em="2026-12-01T12:00:00+00:00")
    assert contar(arm) == antes


def test_aresta_cujo_no_nao_esta_gravado_e_recusada(mundo):
    arm, servico = mundo
    servico.gravar(RUN, so_a_semente())
    aresta = {
        "relacao": "declara",
        "de_tipo": "dominio",
        "de_valor": "example.com",
        "para_tipo": "dominio",
        "para_valor": "example.org",  # nó que nunca foi gravado
        "origem_adaptador": "leitor_site",
        "origem_fonte": "fonte",
        "origem_recurso_tipo": "dominio",
        "origem_recurso_valor": "example.com",
        "evidence_id": "ev-x",
        "escopo": "completo",
        "identidades": [],
    }
    with pytest.raises(ReferenciaInexistente):
        arm.grafo.gravar_arestas(WS_A, RUN, [aresta], em="2026-12-01T12:00:00+00:00")


# ---------------------------------------------------------------------- WorkItem
def test_cada_action_aprovada_vira_um_workitem_com_a_chave_de_idempotencia(mundo):
    arm, servico = mundo
    roteamento = rotear()
    resultado = servico.gravar(RUN, roteamento)

    itens = arm.execucao.listar_work_items(WS_A, RUN)
    assert len(roteamento.acoes) == 3
    assert {(i["acao"], i["recurso"], i["escopo"]) for i in itens} == {
        (a.acao, f"{a.recurso.tipo}:{a.recurso.valor}", a.escopo)
        for a in roteamento.acoes
    }
    assert {i["estado"] for i in itens} == {"pendente"}
    assert resultado.itens_novos == resultado.acoes_novas == 3
    ligadas = {
        (r["acao"], r["recurso_tipo"], r["recurso_valor"], r["escopo"]): (
            r["adaptador"],
            r["work_item_id"],
        )
        for r in arm.grafo.listar_acoes(WS_A, RUN)
    }
    por_chave = {
        (i["acao"], i["recurso"], i["escopo"]): i["work_item_id"] for i in itens
    }
    for a in roteamento.acoes:
        chave = (a.acao, a.recurso.tipo, a.recurso.valor, a.escopo)
        assert ligadas[chave] == (
            a.adaptador,
            por_chave[(a.acao, f"{a.recurso.tipo}:{a.recurso.valor}", a.escopo)],
        )


def test_a_fila_reconhece_o_item_pela_mesma_chave_e_nao_cria_outro(mundo):
    arm, servico = mundo
    servico.gravar(RUN, rotear())
    fila = Fila(arm.execucao, WS_A)
    item, criado = fila.enfileirar(RUN, "ler_site", f"dominio:{SITE.valor}", "completo")
    assert criado is False
    assert item.work_item_id in {
        r["work_item_id"] for r in arm.grafo.listar_acoes(WS_A, RUN)
    }
    assert len(arm.execucao.listar_work_items(WS_A, RUN)) == 3


def test_o_workitem_ja_existente_e_reaproveitado_sem_duplicar(mundo):
    arm, servico = mundo
    Fila(arm.execucao, WS_A).enfileirar(
        RUN, "ler_site", f"dominio:{SITE.valor}", "completo"
    )
    resultado = servico.gravar(RUN, rotear())
    assert len(arm.execucao.listar_work_items(WS_A, RUN)) == 3
    assert resultado.acoes_novas == 3
    assert resultado.itens_novos == 2  # o do site já existia
    aceita = [e for e in _eventos(arm) if e["evento"] == EVENTO_ACEITA]
    assert sorted(e["carga"]["item_criado"] for e in aceita) == [False, True, True]


# ---------------------------------------------------------------------- critério 2
def test_reprocessar_a_mesma_investigacao_nao_duplica_nada(mundo):
    arm, servico = mundo
    roteamento = rotear()
    primeira = servico.gravar(RUN, roteamento)
    depois_da_primeira = contar(arm)
    assert depois_da_primeira.nos == len(roteamento.nos)
    assert depois_da_primeira.arestas == len(roteamento.arestas)
    assert depois_da_primeira.itens == 3

    for _ in range(2):
        outra = servico.gravar(RUN, roteamento)
        assert not outra.alterou
        assert (
            outra.nos_novos,
            outra.arestas_novas,
            outra.acoes_novas,
            outra.itens_novos,
            outra.descartadas_novas,
            outra.negadas_novas,
        ) == (0, 0, 0, 0, 0, 0)
    assert primeira.alterou
    assert contar(arm) == depois_da_primeira  # inclusive os RunEvents


def test_retratos_crescentes_da_mesma_investigacao_so_acrescentam(mundo):
    arm, servico = mundo
    parcial = so_a_semente()
    completo = rotear()
    servico.gravar(RUN, parcial)
    antes = contar(arm)
    assert antes.itens == 1 and antes.acoes == 1
    servico.gravar(RUN, completo)
    depois = contar(arm)
    assert depois.nos == len(completo.nos) and depois.arestas == len(completo.arestas)
    assert depois.itens == 3
    sozinho = novo_servico(arm, WS_A, prefixo="x")
    assert not sozinho.gravar(RUN, completo).alterou
    assert contar(arm) == depois


def test_o_mesmo_recurso_com_outra_acao_ou_outro_escopo_e_outro_item(mundo):
    arm, servico = mundo
    servico.gravar(RUN, rotear())
    fila = Fila(arm.execucao, WS_A)
    _, criado = fila.enfileirar(
        RUN, "ler_site", f"dominio:{SITE.valor}", "outro_escopo"
    )
    assert criado is True


# ---------------------------------------------------------------------- RunEvent
def test_um_evento_por_pista_aceita_descartada_e_negada_so_com_codigos_e_hash(mundo):
    arm, servico = mundo
    roteamento = rotear(motivo=MotivoNegacao.HOST_PRIVADO.value)
    servico.gravar(RUN, roteamento)
    eventos = _eventos(arm)
    nomes = [e["evento"] for e in eventos]
    assert nomes.count(EVENTO_ACEITA) == 3
    assert nomes[-1] == EVENTO_ATUALIZADO
    descartadas = {
        e["carga"]["codigo"] for e in eventos if e["evento"] == EVENTO_DESCARTADA
    }
    assert descartadas == {
        Motivo.CNPJ_INVALIDO.value,
        Motivo.SEM_ADAPTADOR.value,
        Motivo.DUPLICADA.value,
    }
    negadas = [e for e in eventos if e["evento"] == EVENTO_NEGADA]
    assert [e["carga"]["codigo"] for e in negadas] == [MotivoNegacao.HOST_PRIVADO.value]
    assert [e["sequencia"] for e in eventos] == list(range(1, len(eventos) + 1))

    por_nome = {
        EVENTO_ACEITA: {
            "work_item_id",
            "acao",
            "adaptador",
            "escopo",
            "recurso_tipo",
            "recurso_sha256",
            "item_criado",
        },
        EVENTO_DESCARTADA: {"codigo", "recurso_tipo", "recurso_sha256", "ocorrencias"},
        EVENTO_NEGADA: {"codigo", "recurso_tipo", "recurso_sha256", "ocorrencias"},
        EVENTO_ATUALIZADO: {
            "nos_novos",
            "arestas_novas",
            "acoes_novas",
            "itens_novos",
            "descartadas_novas",
            "negadas_novas",
            "total_nos",
            "total_arestas",
        },
    }
    for e in eventos:
        assert set(e["carga"]) - {"request_id", "rodada_id"} == por_nome[e["evento"]]
    hash_do_site = hashlib.sha256(f"dominio:{SITE.valor}".encode()).hexdigest()
    assert any(e["carga"].get("recurso_sha256") == hash_do_site for e in eventos)


def test_nenhum_evento_nem_registro_de_descarte_nem_log_traz_o_recurso_ou_texto_livre(
    mundo,
):
    arm, servico = mundo
    marcador = "SEGREDO-NA-NEGACAO-https://example.com/contato"
    roteamento = rotear(motivo=marcador)
    with CapturaLog() as log:
        servico.gravar(RUN, roteamento)
    cargas = [e["carga"] for e in _eventos(arm)]
    negada = [c for c in cargas if c.get("codigo") == NEGACAO_NAO_CLASSIFICADA]
    assert len(negada) == 1
    saidas = json.dumps(cargas) + json.dumps(log.linhas)
    saidas += json.dumps(arm.grafo.listar_descartes(WS_A, RUN))
    for proibido in (
        marcador,
        "SEGREDO",
        "example.com",
        "example.com.br",
        CNPJ.valor,
        "agregador/exemplo",
        "ev-",
    ):
        assert proibido not in saidas, proibido
    assert log.linhas  # o log existe e também está limpo


def test_o_evento_da_decisao_sai_uma_vez_por_recurso_com_o_total_de_ocorrencias(mundo):
    arm, servico = mundo
    roteamento = rotear()
    servico.gravar(RUN, roteamento)
    duplicadas = [
        e
        for e in _eventos(arm)
        if e["evento"] == EVENTO_DESCARTADA
        and e["carga"]["codigo"] == Motivo.DUPLICADA.value
    ]
    esperadas = [d for d in roteamento.descartes if d.motivo is Motivo.DUPLICADA]
    distintos = {sha256_do_recurso(d.recurso) for d in esperadas}
    assert len(duplicadas) == len(distintos) >= 1
    assert sum(e["carga"]["ocorrencias"] for e in duplicadas) == len(esperadas)


def test_codigo_de_negacao_fora_do_vocabulario_vira_negacao_nao_classificada(mundo):
    arm, servico = mundo
    servico.gravar(RUN, rotear(motivo="Texto livre do avaliador"))
    linhas = arm.grafo.listar_descartes(WS_A, RUN)
    assert [d["codigo"] for d in linhas if d["decisao"] == "negada"] == [
        NEGACAO_NAO_CLASSIFICADA
    ]


def test_o_log_so_sai_depois_do_commit_e_uma_linha_por_evento(mundo):
    arm, servico = mundo
    original = arm.grafo.registrar_descarte

    def quebrar(*args, **kwargs):
        raise ErroPersistencia("falha injetada")

    arm.grafo.registrar_descarte = quebrar
    with CapturaLog() as log, pytest.raises(ErroPersistencia):
        servico.gravar(RUN, rotear())
    arm.grafo.registrar_descarte = original
    assert log.linhas == []  # a gravação desfeita não deixa linha de log
    with CapturaLog() as log:
        servico.gravar(RUN, rotear())
    assert len(log.linhas) == len(_eventos(arm)) > 0


# ---------------------------------------------------------------------- recusa sem efeito
def test_execucao_que_nao_existe_no_workspace_nao_grava_nada(arm):
    servico = novo_servico(arm)
    with pytest.raises(ReferenciaInexistente):
        servico.gravar("nao-existe", rotear())
    for tabela in (
        "grafo_no",
        "grafo_aresta",
        "grafo_acao",
        "grafo_descarte",
        "work_item",
        "run_event",
    ):
        assert arm.tx.execute(f"SELECT count(*) FROM {tabela}").fetchone()[0] == 0  # noqa: S608


@pytest.mark.parametrize("estado", ["cancelando", "cancelada", "concluida", "falhou"])
def test_execucao_terminada_ou_cancelando_recusa_grafo_novo_sem_gravar_nada(
    arm, estado
):
    levar_a(arm, WS_A, RUN, estado)
    servico = novo_servico(arm)
    antes = contar(arm)
    with pytest.raises(ExecucaoInvalida):
        servico.gravar(RUN, rotear())
    assert contar(arm) == antes == Contagens(0, 0, 0, 0, 0, 0)


def test_repetir_numa_execucao_terminada_e_no_op(arm):
    criar_run(arm)
    servico = novo_servico(arm)
    roteamento = rotear()
    servico.gravar(RUN, roteamento)
    arm.execucao.transicionar_execucao(
        WS_A,
        RUN,
        estado_anterior="na_fila",
        estado_novo="cancelada",
        em="2026-12-01T13:00:00+00:00",
        motivo="pedido do operador",
    )
    antes = contar(arm)
    assert not servico.gravar(RUN, roteamento).alterou
    assert contar(arm) == antes
    assert servico.ler(RUN).arestas == roteamento.arestas


def test_acao_ja_ligada_a_outro_adaptador_e_conflito_e_desfaz_tudo(mundo):
    arm, servico = mundo
    servico.gravar(RUN, so_a_semente())
    antes = contar(arm)
    roteamento = rotear()
    # A mesma tríade do site, agora com outro adaptador, junto de nós e arestas novos que não podem ficar.
    acoes = tuple(
        Action(a.acao, a.recurso, a.escopo, "outro_adaptador")
        if a.recurso == SITE
        else a
        for a in roteamento.acoes
    )
    trocado = Roteamento(
        acoes=acoes,
        resultados=roteamento.resultados,
        nos=roteamento.nos,
        arestas=roteamento.arestas,
        descartes=roteamento.descartes,
        custo_total=roteamento.custo_total,
        completo=roteamento.completo,
    )
    with pytest.raises(ConflitoDeIdentidade):
        servico.gravar(RUN, trocado)
    assert contar(arm) == antes


def test_roteamento_incoerente_e_recusado_antes_de_gravar(mundo):
    arm, servico = mundo
    roteamento = rotear()
    sem_um_no = Roteamento(
        acoes=roteamento.acoes,
        resultados=roteamento.resultados,
        nos=tuple(n for n in roteamento.nos if n != CNPJ),
        arestas=roteamento.arestas,
        descartes=roteamento.descartes,
        custo_total=roteamento.custo_total,
        completo=roteamento.completo,
    )
    antes = contar(arm)
    with pytest.raises(ExecucaoInvalida) as erro:
        servico.gravar(RUN, sem_um_no)
    assert CNPJ.valor not in str(erro.value)
    assert contar(arm) == antes


@pytest.mark.parametrize("invalido", [None, "texto", object(), [rotear()]])
def test_so_aceita_o_roteamento_do_roteador(mundo, invalido):
    arm, servico = mundo
    with pytest.raises(ExecucaoInvalida):
        servico.gravar(RUN, invalido)
    assert contar(arm) == Contagens(0, 0, 0, 0, 0, 0)


@pytest.mark.parametrize("run", ["", None, 7])
def test_id_da_execucao_obrigatorio(mundo, run):
    _, servico = mundo
    with pytest.raises(ExecucaoInvalida):
        servico.gravar(run, rotear())
    with pytest.raises(ExecucaoInvalida):
        servico.ler(run)


def test_falha_do_banco_no_meio_desfaz_o_grafo_os_itens_e_os_eventos(mundo):
    arm, servico = mundo
    antes = contar(arm)
    original = arm.grafo.registrar_descarte

    def quebrar(*args, **kwargs):
        raise ErroPersistencia("falha injetada")

    arm.grafo.registrar_descarte = quebrar
    try:
        with pytest.raises(ErroPersistencia):
            servico.gravar(RUN, rotear())
    finally:
        arm.grafo.registrar_descarte = original
    assert contar(arm) == antes == Contagens(0, 0, 0, 0, 0, 0)
    # E depois da falha a gravação completa funciona, uma só vez.
    servico.gravar(RUN, rotear())
    assert servico.gravar(RUN, rotear()).alterou is False


def test_o_limite_de_tentativas_do_item_vem_do_chamador(mundo):
    arm, servico = mundo
    servico.gravar(RUN, rotear(), limite_tentativas=5)
    assert {
        i["limite_tentativas"] for i in arm.execucao.listar_work_items(WS_A, RUN)
    } == {5}
    with pytest.raises(ExecucaoInvalida):
        servico.gravar(RUN, rotear(), limite_tentativas=0)


def test_a_leitura_recusa_o_que_passa_do_limite_em_vez_de_truncar(mundo, monkeypatch):
    arm, servico = mundo
    servico.gravar(RUN, rotear())
    monkeypatch.setattr(sqlite_grafo, "LIMITE_DA_LEITURA", 2)
    with pytest.raises(ErroPersistencia):
        servico.ler(RUN)
    for listar in (
        arm.grafo.listar_nos,
        arm.grafo.listar_arestas,
        arm.grafo.listar_acoes,
        arm.grafo.listar_descartes,
    ):
        with pytest.raises(ErroPersistencia):
            listar(WS_A, RUN)
