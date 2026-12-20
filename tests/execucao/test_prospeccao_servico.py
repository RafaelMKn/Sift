"""Serviço da ProspectingRun (#154): plano congelado, prévia paginada idempotente e seleção.

Catálogo sintético publicado de verdade, Workspace em SQLite real e `AdaptadorCatalogo`: nada de rede
nem de dado real. Cobre L-005 (matrizes), L-011 e L-012 (recusa sem efeito), L-052, L-067 e L-068.
"""

import pytest
from catalogo_sintetico import cnpj_sintetico
from execucao_sintetica import WS_A, WS_B
from prospeccao_sintetica import (
    AMBIGUO,
    CONFIRMACAO,
    CONHECIDO,
    NOVOS,
    PLANO,
    identidade,
    novo_servico,
    preparar_workspace,
    publicar_catalogo,
)

from raio_x.catalogo.erros import SemVersaoAtual
from raio_x.discovery import QueryPlan
from raio_x.erros import ErroSift
from raio_x.execucao.prospeccao_modelo import (
    CursorInvalidoNaPrevia,
    FonteIndisponivel,
    OrcamentoNaoConfirmado,
    PlanoRecusado,
    ProspeccaoInexistente,
    SelecaoInvalida,
    SelecaoJaFeita,
)

pytestmark = pytest.mark.integracao
CANDIDATOS = [identidade(n) for n in sorted((CONHECIDO, *NOVOS), key=cnpj_sintetico)]


@pytest.fixture
def catalogo(tmp_path):
    raiz = tmp_path / "catalogo"
    publicar_catalogo(raiz)
    return raiz


@pytest.fixture
def servico(arm, catalogo):
    preparar_workspace(arm, WS_A)
    return novo_servico(arm, catalogo, WS_A)


def _tabelas(arm):
    """Tudo o que o serviço grava, para provar que uma recusa não deixou rastro (L-011)."""
    return {
        tabela: arm.tx.execute(f"SELECT * FROM {tabela} ORDER BY 1, 2, 3, 4").fetchall()  # noqa: S608
        for tabela in (
            "prospecting_run",
            "prospecting_candidate",
            "investigation_run",
            "work_item",
            "run_event",
        )
    }


def _eventos(arm, tipo, execucao, ws=WS_A):
    return arm.execucao.listar_eventos(ws, tipo, execucao)


# ------------------------------------------------------------------ criar: plano congelado e prévia
def test_criar_congela_o_plano_com_o_hash_da_parte_1_e_grava_a_previa(arm, servico):
    p = servico.criar(PLANO)
    esperado = QueryPlan(ufs=["RJ"], meta=10, orcamento=100)
    assert p.plano_sha256 == esperado.sha256
    assert p.plano == esperado.como_dict()
    assert (p.estado, p.duplicada_de) == ("previa_pronta", None)
    assert (p.total_candidatos, p.total_ambiguos) == (5, 1)
    assert p.contagens["lidos"] == 6 and p.orcamento_esgotado is False
    assert [v["adaptador"] for v in p.versoes] == ["catalogo"]
    assert (p.modo_selecao, p.total_selecionados, p.selecionada_em) == (
        None,
        None,
        None,
    )
    pagina = servico.previa(p.prospecting_run_id, tamanho=100)
    assert [i.identidade for i in pagina.itens] == CANDIDATOS
    assert [i.identidade for i in pagina.ambiguos] == [identidade(AMBIGUO)]
    # A prospecção nasce com a execução dela no RunEvent, na sequência 1.
    (evento,) = _eventos(arm, "prospecting_run", p.prospecting_run_id)
    assert (evento["sequencia"], evento["evento"]) == (1, "prospeccao_criada")
    assert evento["carga"] == {
        "estado_novo": "previa_pronta",
        "plano_sha256": p.plano_sha256,
        "total": 5,
        "total_ambiguos": 1,
        "orcamento_esgotado": False,
    }


def test_planos_equivalentes_tem_o_mesmo_hash_e_o_aceite_da_versao_e_opcional(servico):
    a = servico.criar({"ufs": ["RJ"], "meta": 10, "orcamento": 100})
    b = servico.criar(
        {
            "versao_plano": 1,
            "orcamento": 100,
            "meta": 10,
            "ufs": ["RJ", "RJ"],
            "texto": "  ",
        }
    )
    assert a.plano_sha256 == b.plano_sha256
    assert (
        a.prospecting_run_id != b.prospecting_run_id
    )  # duas execuções, um mesmo plano


def test_o_plano_congelado_e_a_previa_nao_mudam_quando_o_mundo_muda(
    arm, servico, catalogo
):
    p = servico.criar(PLANO)
    antes = servico.previa(p.prospecting_run_id, tamanho=2)
    # O catálogo publica uma versão nova e o Workspace passa a conhecer outro candidato.
    from catalogo_sintetico import FONTE_RFB, estabelecimento

    from raio_x.catalogo import publicar
    from raio_x.empresas import ServicoEmpresas

    publicar(
        catalogo,
        estabelecimentos=[estabelecimento(n) for n in (1, 2, 3, 9)],
        fonte_estabelecimentos=FONTE_RFB,
    )
    ServicoEmpresas(arm.empresas).registrar_company(
        WS_A, "Outra", cnpj_raiz=cnpj_sintetico(4)[:8]
    )
    depois = servico.previa(p.prospecting_run_id, tamanho=2)
    assert depois == antes
    assert servico.obter(p.prospecting_run_id) == p
    # Uma prospecção nova vê o mundo novo; a antiga continua como estava.
    nova = servico.criar(PLANO)
    assert nova.plano_sha256 == p.plano_sha256 and nova.contagens != p.contagens


@pytest.mark.parametrize("quebra", [1, 2, 3, 5, 100])
def test_a_previa_pagina_sem_repetir_nem_perder_e_e_idempotente(servico, quebra):
    p = servico.criar(PLANO)
    vistos, apos, paginas = [], None, 0
    while True:
        pagina = servico.previa(p.prospecting_run_id, tamanho=quebra, apos=apos)
        assert pagina == servico.previa(p.prospecting_run_id, tamanho=quebra, apos=apos)
        vistos += [i.identidade for i in pagina.itens]
        paginas += 1
        apos = pagina.proximo
        if apos is None:
            break
    assert vistos == CANDIDATOS
    assert paginas == -(-5 // quebra)


@pytest.mark.parametrize("tamanho", [0, -1, 1001, True, "2", 2.0, None])
def test_tamanho_de_pagina_invalido_e_recusado(servico, tamanho):
    p = servico.criar(PLANO)
    with pytest.raises(CursorInvalidoNaPrevia, match="entre 1 e 1000"):
        servico.previa(p.prospecting_run_id, tamanho=tamanho)


def test_cursor_de_outra_prospeccao_malformado_ou_alem_do_fim_e_recusado_sem_ecoar_o_valor(
    servico,
):
    a = servico.criar(PLANO)
    b = servico.criar(PLANO)  # o mesmo plano, outra execução
    cursor_a = servico.previa(a.prospecting_run_id, tamanho=2).proximo
    assert servico.previa(a.prospecting_run_id, tamanho=2, apos=cursor_a).itens
    for ruim in (
        cursor_a,  # de outra prospecção
        "lixo-SEGREDO-154",
        "",
        "0123456789abcdef.1",
        "0123456789abcdef.-1",
        42,
    ):
        alvo = b.prospecting_run_id if ruim == cursor_a else a.prospecting_run_id
        with pytest.raises(CursorInvalidoNaPrevia) as erro:
            servico.previa(alvo, tamanho=2, apos=ruim)
        assert "SEGREDO" not in str(erro.value)
        assert not ruim or str(ruim) not in str(erro.value)
    # Além do fim: o prefixo é o certo, a posição não.
    prefixo = cursor_a.split(".")[0]
    with pytest.raises(CursorInvalidoNaPrevia, match="além do fim"):
        servico.previa(a.prospecting_run_id, tamanho=2, apos=f"{prefixo}.6")
    assert (
        servico.previa(a.prospecting_run_id, tamanho=2, apos=f"{prefixo}.5").itens == ()
    )


@pytest.mark.parametrize(
    ("plano", "campo"),
    [
        ({"ufs": ["rj"], "meta": 10, "orcamento": 100}, "ufs"),
        ({"ufs": ["RJ"], "meta": 0, "orcamento": 100}, "meta"),
        ({"ufs": ["RJ"], "meta": 10}, "orcamento"),
        ({"ufs": ["RJ"], "meta": 10, "orcamento": 5}, "orcamento"),
        ({"meta": 10, "orcamento": 100}, "texto"),
        ({"ufs": ["RJ"], "meta": 10, "orcamento": 100, "x": 1}, "plano"),
        (
            {"ufs": ["RJ"], "meta": 10, "orcamento": 100, "versao_plano": 2},
            "versao_plano",
        ),
        ({"ufs": ["RJ"], "meta": True, "orcamento": 100}, "meta"),
        ({"ufs": ["RJ"], "meta": 10, "orcamento": 100, "cnaes": ["١٢٣٤٥٦٧"]}, "cnaes"),
        (
            {"texto": "MARCADOR-SENSIVEL-154" + "x" * 200, "meta": 1, "orcamento": 1},
            "texto",
        ),
        ([1, 2], "plano"),
        (None, "plano"),
        ("texto", "plano"),
    ],
)
def test_plano_invalido_e_recusado_com_o_campo_e_sem_o_valor_e_nada_e_gravado(
    arm, servico, plano, campo
):
    antes = _tabelas(arm)
    with pytest.raises(PlanoRecusado, match=campo) as erro:
        servico.criar(plano)
    assert "MARCADOR" not in str(erro.value) and "١٢٣" not in str(erro.value)
    assert _tabelas(arm) == antes


def test_cnae_fora_do_mapa_do_catalogo_e_plano_recusado_sem_gravar(arm, servico):
    antes = _tabelas(arm)
    with pytest.raises(PlanoRecusado, match="catálogo recusou"):
        servico.criar({"cnaes": ["9999999"], "meta": 1, "orcamento": 1})
    assert _tabelas(arm) == antes


def test_fonte_indisponivel_nao_grava_nada(arm, tmp_path):
    preparar_workspace(arm, WS_A)
    servico = novo_servico(arm, tmp_path / "catalogo-que-nunca-foi-publicado", WS_A)
    antes = _tabelas(arm)
    with pytest.raises(FonteIndisponivel) as erro:
        servico.criar(PLANO)
    assert isinstance(erro.value.__cause__, SemVersaoAtual)
    assert "catalogo-que-nunca" not in str(erro.value)  # sem caminho
    assert _tabelas(arm) == antes


# ------------------------------------------------------------------ selecionar
def _selecionar(servico, p, **sobre):
    args = {
        "modo": "manual",
        "identidades": [CANDIDATOS[0], CANDIDATOS[2]],
        "confirmacao": CONFIRMACAO,
    }
    args.update(sobre)
    return servico.selecionar(p.prospecting_run_id, **args)


def test_selecao_manual_cria_uma_execucao_na_fila_por_escolhido_e_persiste(
    arm, servico
):
    p = servico.criar(PLANO)
    r = _selecionar(
        servico, p, identidades=[CANDIDATOS[2], CANDIDATOS[0]]
    )  # fora da ordem
    assert r.criada and r.modo == "manual"
    assert [i for i, _ in r.execucoes] == [
        CANDIDATOS[0],
        CANDIDATOS[2],
    ]  # na ordem da prévia
    for _, execucao in r.execucoes:
        linha = arm.execucao.obter_execucao(WS_A, execucao)
        assert (linha["estado"], linha["tipo_origem"], linha["prospecting_run_id"]) == (
            "na_fila",
            "prospeccao",
            p.prospecting_run_id,
        )
        assert (
            arm.execucao.listar_work_items(WS_A, execucao) == []
        )  # quem monta o trabalho é o orquestrador
        (criada,) = _eventos(arm, "investigation_run", execucao)
        assert criada["evento"] == "execucao_criada"
        assert criada["carga"]["prospecting_run_id"] == p.prospecting_run_id
    # A prospecção fechou, com o plano intacto, e a prévia mostra a marca.
    depois = servico.obter(p.prospecting_run_id)
    assert (depois.estado, depois.modo_selecao, depois.total_selecionados) == (
        "selecionada",
        "manual",
        2,
    )
    assert (depois.plano_sha256, depois.plano) == (p.plano_sha256, p.plano)
    pagina = servico.previa(p.prospecting_run_id, tamanho=100)
    assert [(i.identidade, i.selecionado) for i in pagina.itens] == [
        (c, c in (CANDIDATOS[0], CANDIDATOS[2])) for c in CANDIDATOS
    ]
    assert {i.investigation_run_id for i in pagina.itens if i.selecionado} == {
        e for _, e in r.execucoes
    }
    assert all(
        i.investigation_run_id is None for i in pagina.itens if not i.selecionado
    )
    # O RunEvent da prospecção: criada (1) e selecionada (2), sem plano nem identidade.
    criada, selecionada = _eventos(arm, "prospecting_run", p.prospecting_run_id)
    assert (criada["sequencia"], selecionada["sequencia"], selecionada["evento"]) == (
        1,
        2,
        "prospeccao_selecionada",
    )
    assert selecionada["carga"] == {
        "estado_anterior": "previa_pronta",
        "estado_novo": "selecionada",
        "modo": "manual",
        "total_selecionados": 2,
        "plano_sha256": p.plano_sha256,
    }


def test_selecao_automatica_escolhe_todos_os_candidatos_e_nenhum_ambiguo(arm, servico):
    p = servico.criar(PLANO)
    r = servico.selecionar(
        p.prospecting_run_id,
        modo="automatica",
        identidades=None,
        confirmacao=CONFIRMACAO,
    )
    assert [i for i, _ in r.execucoes] == CANDIDATOS
    assert identidade(AMBIGUO) not in [i for i, _ in r.execucoes]
    assert arm.tx.execute("SELECT count(*) FROM investigation_run").fetchone()[0] == 5
    assert servico.obter(p.prospecting_run_id).modo_selecao == "automatica"


def test_a_meta_limita_a_selecao_porque_a_previa_ja_vem_cortada_nela(arm, servico):
    p = servico.criar({"ufs": ["RJ"], "meta": 2, "orcamento": 100})
    assert p.total_candidatos == 2
    r = servico.selecionar(
        p.prospecting_run_id,
        modo="automatica",
        identidades=None,
        confirmacao={"meta": 2, "orcamento": 100},
    )
    assert len(r.execucoes) == 2
    q = servico.criar({"ufs": ["RJ"], "meta": 2, "orcamento": 100})
    with pytest.raises(SelecaoInvalida):  # um terceiro candidato não existe na prévia
        servico.selecionar(
            q.prospecting_run_id,
            modo="manual",
            identidades=CANDIDATOS[:3],
            confirmacao={"meta": 2, "orcamento": 100},
        )


@pytest.mark.parametrize(
    "confirmacao",
    [
        None,
        {},
        {"meta": 10},
        {"orcamento": 100},
        {"meta": 10, "orcamento": 101},
        {"meta": 11, "orcamento": 100},
        {"meta": "10", "orcamento": 100},
        {"meta": 10.5, "orcamento": 100},
        {"meta": True, "orcamento": 100},
        {"meta": 10, "orcamento": 100, "extra": 1},
        [10, 100],
        "10/100",
    ],
)
def test_sem_a_confirmacao_do_orcamento_certo_nada_e_criado(arm, servico, confirmacao):
    p = servico.criar(PLANO)
    antes = _tabelas(arm)
    with pytest.raises(OrcamentoNaoConfirmado):
        _selecionar(servico, p, confirmacao=confirmacao)
    assert _tabelas(arm) == antes


@pytest.mark.parametrize(
    ("sobre", "motivo"),
    [
        ({"identidades": []}, "1 a 10.000"),
        ({"identidades": None}, "1 a 10.000"),
        ({"identidades": [CANDIDATOS[0], CANDIDATOS[0]]}, "repetida"),
        (
            {"identidades": [identidade(AMBIGUO)]},
            "não é candidato",
        ),  # ambíguo não se escolhe
        ({"identidades": ["osm:node:9999"]}, "não é candidato"),
        ({"identidades": [CANDIDATOS[0], "cnpj:00000000000000"]}, "não é candidato"),
        ({"identidades": [CANDIDATOS[0], 7]}, "1 a 10.000"),
        ({"identidades": [CANDIDATOS[0], ""]}, "1 a 10.000"),
        ({"identidades": "cnpj:abc"}, "1 a 10.000"),
        ({"identidades": ["x"] * 10_001}, "1 a 10.000"),
        ({"modo": "talvez"}, "modo"),
        ({"modo": None}, "modo"),
        ({"modo": "automatica"}, "automática"),  # com identidades
    ],
)
def test_selecao_invalida_nao_cria_execucao_nem_evento_e_nao_ecoa_o_valor(
    arm, servico, sobre, motivo
):
    p = servico.criar(PLANO)
    antes = _tabelas(arm)
    with pytest.raises(SelecaoInvalida, match=motivo) as erro:
        _selecionar(servico, p, **sobre)
    assert "9999" not in str(erro.value) and "cnpj:" not in str(erro.value)
    assert _tabelas(arm) == antes
    assert servico.obter(p.prospecting_run_id).estado == "previa_pronta"


def test_a_automatica_sem_candidato_e_recusada(arm, servico):
    p = servico.criar(
        {
            "ufs": ["RJ"],
            "meta": 1,
            "orcamento": 1,
            "escopo": "conhecidas",
            "exclusoes": [identidade(CONHECIDO)],
        }
    )
    assert p.total_candidatos == 0
    antes = _tabelas(arm)
    with pytest.raises(SelecaoInvalida, match="não tem candidato"):
        servico.selecionar(
            p.prospecting_run_id,
            modo="automatica",
            identidades=None,
            confirmacao={"meta": 1, "orcamento": 1},
        )
    assert _tabelas(arm) == antes


def test_repetir_a_mesma_selecao_devolve_a_que_existe_e_outra_e_recusada(arm, servico):
    p = servico.criar(PLANO)
    primeira = _selecionar(servico, p)
    antes = _tabelas(arm)
    de_novo = _selecionar(
        servico,
        p,
        identidades=list(
            reversed(primeira.execucoes and [i for i, _ in primeira.execucoes])
        ),
    )
    assert not de_novo.criada and de_novo.execucoes == primeira.execucoes
    assert _tabelas(arm) == antes
    for sobre in (
        {"identidades": [CANDIDATOS[0]]},  # outro subconjunto
        {"identidades": CANDIDATOS},  # mais candidatos
        {"modo": "automatica", "identidades": None},  # outro modo
    ):
        with pytest.raises(SelecaoJaFeita):
            _selecionar(servico, p, **sobre)
        assert _tabelas(arm) == antes
    # Mesmo repetida, o orçamento tem de ser confirmado.
    with pytest.raises(OrcamentoNaoConfirmado):
        _selecionar(servico, p, confirmacao=None)
    assert _tabelas(arm) == antes


# ------------------------------------------------------------------ Workspace (L-068)
def test_outro_workspace_nao_ve_nem_seleciona_nem_duplica_nem_pagina(
    arm, catalogo, servico
):
    preparar_workspace(arm, WS_B)
    de_b = novo_servico(arm, catalogo, WS_B)
    p = servico.criar(PLANO)
    cursor = servico.previa(p.prospecting_run_id, tamanho=2).proximo
    antes = _tabelas(arm)
    id_ = p.prospecting_run_id
    for chamada in (
        lambda: de_b.obter(id_),
        lambda: de_b.previa(id_, tamanho=2),
        lambda: de_b.previa(id_, tamanho=2, apos=cursor),
        lambda: de_b.duplicar(id_),
        lambda: _selecionar(de_b, p),
        lambda: de_b.selecionar(
            id_, modo="automatica", identidades=None, confirmacao=CONFIRMACAO
        ),
    ):
        with pytest.raises(ProspeccaoInexistente):
            chamada()
    assert _tabelas(arm) == antes
    # O que B cria é de B.
    proprio = de_b.criar(PLANO)
    assert arm.prospeccao.obter_prospeccao(WS_A, proprio.prospecting_run_id) is None
    assert arm.prospeccao.obter_prospeccao(WS_B, id_) is None


@pytest.mark.parametrize("id_", ["", "p-nao-existe", None, 7])
def test_prospeccao_inexistente_e_recusada_em_todas_as_operacoes(arm, servico, id_):
    antes = _tabelas(arm)
    for chamada in (
        lambda: servico.obter(id_),
        lambda: servico.previa(id_),
        lambda: servico.duplicar(id_),
        lambda: servico.selecionar(
            id_, modo="automatica", identidades=None, confirmacao=CONFIRMACAO
        ),
    ):
        with pytest.raises(ProspeccaoInexistente):
            chamada()
    assert _tabelas(arm) == antes


# ------------------------------------------------------------------ duplicar
def test_duplicar_cria_execucao_nova_com_o_plano_congelado_e_nao_copia_a_selecao(
    arm, servico
):
    p = servico.criar(PLANO)
    selecionada = _selecionar(servico, p)
    antes_da_origem = (
        servico.obter(p.prospecting_run_id),
        servico.previa(p.prospecting_run_id, tamanho=100),
    )
    copia = servico.duplicar(p.prospecting_run_id)
    assert copia.prospecting_run_id != p.prospecting_run_id
    assert (copia.plano_sha256, copia.plano, copia.duplicada_de) == (
        p.plano_sha256,
        p.plano,
        p.prospecting_run_id,
    )
    assert (copia.estado, copia.modo_selecao, copia.total_selecionados) == (
        "previa_pronta",
        None,
        None,
    )
    pagina = servico.previa(copia.prospecting_run_id, tamanho=100)
    assert [i.identidade for i in pagina.itens] == CANDIDATOS
    assert not any(i.selecionado or i.investigation_run_id for i in pagina.itens)
    # A origem não mudou, nem a seleção e as execuções dela.
    assert (
        servico.obter(p.prospecting_run_id),
        servico.previa(p.prospecting_run_id, tamanho=100),
    ) == antes_da_origem
    assert len(selecionada.execucoes) == 2
    assert arm.tx.execute("SELECT count(*) FROM investigation_run").fetchone()[0] == 2
    (evento,) = _eventos(arm, "prospecting_run", copia.prospecting_run_id)
    assert evento["carga"]["duplicada_de"] == p.prospecting_run_id
    # A cópia seleciona por conta própria.
    segunda = _selecionar(servico, copia, identidades=[CANDIDATOS[1]])
    assert (
        segunda.criada
        and arm.tx.execute("SELECT count(*) FROM investigation_run").fetchone()[0] == 3
    )


def test_duplicar_refaz_a_descoberta_com_o_mundo_de_agora(arm, servico, catalogo):
    p = servico.criar(PLANO)
    from catalogo_sintetico import FONTE_RFB, estabelecimento

    from raio_x.catalogo import publicar

    publicar(
        catalogo,
        estabelecimentos=[estabelecimento(n) for n in (*NOVOS, 7, 8)],
        fonte_estabelecimentos=FONTE_RFB,
    )
    copia = servico.duplicar(p.prospecting_run_id)
    assert copia.total_candidatos == 6 and p.total_candidatos == 5
    assert copia.versoes != p.versoes


def test_duplicar_recusa_o_plano_gravado_que_nao_confere_com_o_hash(arm, servico):
    p = servico.criar(PLANO)
    # Adulteração por fora (o banco recusa a alteração; aqui o gatilho é removido para simulá-la).
    arm.tx.execute("DROP TRIGGER prospecting_run_identidade_imutavel")
    arm.tx.execute("UPDATE prospecting_run SET plano_sha256 = ?", ("f" * 64,))
    antes = _tabelas(arm)
    with pytest.raises(PlanoRecusado, match="hash"):
        servico.duplicar(p.prospecting_run_id)
    assert _tabelas(arm) == antes


# ------------------------------------------------------------------ diagnóstico seguro (L-067)
def test_evento_log_e_erro_nao_carregam_o_texto_do_plano_nem_identidade(
    arm, servico, caplog
):
    import logging

    marcador = "MARCADOR-SENSIVEL-154"
    caplog.set_level(logging.INFO)
    p = servico.criar({"texto": marcador, "ufs": ["RJ"], "meta": 10, "orcamento": 100})
    _selecionar(servico, p)
    with pytest.raises(ErroSift) as erro:
        _selecionar(servico, p, identidades=[CANDIDATOS[1]])
    textos = [str(erro.value)]
    textos += [
        str(linha) for linha in arm.tx.execute("SELECT carga FROM run_event").fetchall()
    ]
    textos += [r.getMessage() + repr(r.__dict__) for r in caplog.records]
    assert textos and not any(marcador in t or "cnpj:" in t for t in textos)
    # O diagnóstico seguro continua: os ids, o hash e os contadores estão no evento.
    eventos = _eventos(arm, "prospecting_run", p.prospecting_run_id)
    assert [e["evento"] for e in eventos] == [
        "prospeccao_criada",
        "prospeccao_selecionada",
    ]
    assert any(r.getMessage() == "prospeccao_selecionada" for r in caplog.records)


def test_o_evento_leva_o_request_id_do_contexto_em_que_foi_registrado(arm, servico):
    from raio_x.observabilidade import contexto_log

    p = servico.criar(PLANO)
    with contexto_log(request_id="req-154-a"):
        _selecionar(servico, p)
    selecionada = _eventos(arm, "prospecting_run", p.prospecting_run_id)[1]
    assert selecionada["carga"]["request_id"] == "req-154-a"
    for _, execucao in servico.selecionar(
        p.prospecting_run_id,
        modo="manual",
        identidades=[CANDIDATOS[0], CANDIDATOS[2]],
        confirmacao=CONFIRMACAO,
    ).execucoes:
        assert (
            _eventos(arm, "investigation_run", execucao)[0]["carga"]["request_id"]
            == "req-154-a"
        )


# ------------------------------------------------------------------ atomicidade (L-047)
def test_falha_no_meio_da_selecao_desfaz_as_execucoes_os_eventos_e_as_marcas(
    arm, servico, monkeypatch
):
    p = servico.criar(PLANO)
    antes = _tabelas(arm)
    original = arm.prospeccao.registrar_selecao

    def falha(*args, **kwargs):
        original(*args, **kwargs)  # grava, e só depois a falha
        raise RuntimeError("falha depois de marcar")

    monkeypatch.setattr(arm.prospeccao, "registrar_selecao", falha)
    with pytest.raises(RuntimeError):
        _selecionar(servico, p)
    assert _tabelas(arm) == antes
    monkeypatch.undo()
    assert _selecionar(servico, p).criada  # e a seleção ainda pode ser feita


def test_falha_ao_registrar_o_evento_desfaz_a_criacao_da_prospeccao(
    arm, servico, monkeypatch
):
    antes = _tabelas(arm)

    def falha(*args, **kwargs):
        raise RuntimeError("falha ao gravar o evento")

    monkeypatch.setattr(arm.execucao, "acrescentar_evento", falha)
    with pytest.raises(RuntimeError):
        servico.criar(PLANO)
    assert _tabelas(arm) == antes
