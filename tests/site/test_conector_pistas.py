"""Conector de site no contrato de pistas (#171): manifesto, arestas e páginas prioritárias."""

import pytest
from site_conector import (
    CNPJ,
    CNPJ_OUTRO,
    OUTRO,
    PUBLICO,
    SITE,
    ambiente,
    aprova_tudo,
    formatado,
    html,
    site_completo,
)
from transporte_falso import pagina

from raio_x.pistas import (
    Action,
    Manifesto,
    Motivo,
    Node,
    PistaInvalida,
    PolicyGate,
    Relacao,
    Roteador,
)
from raio_x.site.conector import ConectorSite
from raio_x.site.manifesto import ACAO_LER, ADAPTADOR, FONTE_SITES, MANIFESTO

DOMINIO = Node("dominio", "example.com")
ACAO = Action(ACAO_LER, DOMINIO, "completo", ADAPTADOR)


def test_manifesto_segue_o_contrato_de_pistas():
    assert (
        Manifesto.carregar(
            {
                "nome": "leitor_site",
                "accepts": ["dominio"],
                "emits": ["cnpj"],
                "capabilities": ["ler_site"],
                "custo": 2,
                "limite": 10,
                "politica": FONTE_SITES,
            }
        )
        == MANIFESTO
    )
    assert ConectorSite.manifesto is MANIFESTO


def test_executar_devolve_o_cnpj_declarado_com_origem_e_evidencia():
    resultado = ambiente().conector().executar(ACAO)

    (aresta,) = resultado.arestas
    assert resultado.acao == ACAO
    assert aresta.relacao is Relacao.DECLARA
    assert aresta.de == DOMINIO and aresta.para == Node("cnpj", CNPJ)
    assert (aresta.origem.adaptador, aresta.origem.fonte, aresta.origem.recurso) == (
        ADAPTADOR,
        FONTE_SITES,
        DOMINIO,
    )
    assert aresta.evidencia.evidence_id.startswith("site:")
    assert str(CNPJ) not in aresta.evidencia.evidence_id


def test_a_evidencia_e_estavel_e_distingue_os_cnpjs():
    a = ambiente().conector().executar(ACAO).arestas[0].evidencia
    b = ambiente().conector().executar(ACAO).arestas[0].evidencia
    rotas = site_completo(cnpj=CNPJ_OUTRO)
    c = ambiente(rotas).conector().executar(ACAO).arestas[0].evidencia
    assert a == b and a != c


def test_busca_a_inicial_e_uma_pagina_por_categoria_do_mesmo_site():
    amb = ambiente()
    amb.conector().executar(ACAO)

    paginas = [u for u in amb.servidor.urls() if not u.endswith("robots.txt")]
    assert paginas == [
        f"{SITE}/",
        f"{SITE}/sobre",
        f"{SITE}/servicos",
        f"{SITE}/contato",
        f"{SITE}/agendamento",
    ]


def test_nao_segue_link_de_outro_site_nem_pagina_sem_categoria():
    amb = ambiente()
    amb.conector().executar(ACAO)

    visitadas = amb.servidor.urls()
    assert not any(u.startswith(OUTRO) for u in visitadas)
    assert f"{SITE}/blog" not in visitadas


def test_pagina_prioritaria_que_falha_nao_derruba_a_leitura():
    rotas = site_completo()
    rotas[f"{SITE}/sobre"] = pagina(b"")
    del rotas[f"{SITE}/servicos"]  # 404
    resultado = ambiente(rotas).conector().executar(ACAO)
    assert [a.para for a in resultado.arestas] == [Node("cnpj", CNPJ)]


def test_cnpj_repetido_em_varias_paginas_vira_uma_aresta():
    rotas = site_completo()
    rotas[f"{SITE}/sobre"] = pagina(
        html(f"<h1>Sobre</h1><p>CNPJ {formatado(CNPJ)}</p><p>{'texto ' * 80}</p>")
    )
    assert len(ambiente(rotas).conector().executar(ACAO).arestas) == 1


@pytest.mark.parametrize(
    "acao",
    [
        Action("buscar_pagina", DOMINIO, "completo", ADAPTADOR),
        Action(ACAO_LER, DOMINIO, "completo", "outro_adaptador"),
        Action(
            ACAO_LER,
            Node("url_canonica", "https://example.com/"),
            "completo",
            ADAPTADOR,
        ),
    ],
)
def test_acao_fora_do_contrato_e_recusada(acao):
    amb = ambiente()
    with pytest.raises(PistaInvalida):
        amb.conector().executar(acao)
    assert amb.servidor.pedidos == []


def test_o_roteador_executa_o_conector_e_o_cnpj_declarado_entra_no_grafo():
    transporte = ambiente().transporte()
    gate = PolicyGate(resolvedor=lambda _host: [PUBLICO], guardrail_url=aprova_tudo)
    conector = ConectorSite(transporte)
    roteador = Roteador(
        alvo="alvo_exemplo",
        adaptadores=[conector],
        avaliador=gate,
        limite_de_acoes=5,
    )

    (acao,) = roteador.iniciar([DOMINIO])
    assert acao.acao == ACAO_LER
    novas = roteador.receber(conector.executar(acao))
    retrato = roteador.instantaneo()

    assert novas == ()  # nenhum adaptador aceita `cnpj`: nada novo a executar
    assert Node("cnpj", CNPJ) in retrato.nos
    assert [d.motivo for d in retrato.descartes] == [Motivo.SEM_ADAPTADOR]
