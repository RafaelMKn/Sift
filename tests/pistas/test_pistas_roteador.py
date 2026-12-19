"""Roteador de pistas (#150): critérios de aceite da issue, só com adaptadores falsos."""

import dataclasses
from collections.abc import Iterable

import pytest

from raio_x.pistas import (
    Action,
    Clue,
    Decisao,
    Edge,
    FONTES_DE_POLITICA,
    Manifesto,
    ManifestoInvalido,
    Motivo,
    Node,
    Origem,
    PistaInvalida,
    Relacao,
    Result,
    ResultadoInvalido,
    Roteador,
    Roteamento,
)

from pistas_sinteticas import (
    ALVO,
    CNPJ,
    CNPJ_DV_ERRADO,
    FONTE_AGREGADOR,
    FONTE_SITES,
    MANIFESTO_AGREGADOR,
    MANIFESTO_RFB,
    MANIFESTO_SITE,
    OUTRO_SITE,
    PERFIL,
    SITE,
    AdaptadorFalso,
    AvaliadorSintetico,
    aresta,
    gerador_infinito,
    roteiro_site_agregador_site,
    roteiro_site_cnpj_rfb,
)


def _rotear(adaptadores, sementes=(SITE,), negar=(), limite=20) -> Roteamento:
    roteador = Roteador(
        alvo=ALVO,
        adaptadores=adaptadores,
        avaliador=AvaliadorSintetico(negar),
        limite_de_acoes=limite,
    )
    return roteador.executar(sementes)


def _motivos(rota: Roteamento) -> list[Motivo]:
    return [d.motivo for d in rota.descartes]


def _site_com(*arestas_do_site):
    """Adaptador de site que devolve as arestas montadas a partir da Action recebida."""

    def roteiro(acao: Action) -> Iterable[Edge]:
        if acao.recurso == SITE:
            yield from (montar(acao) for montar in arestas_do_site)

    return AdaptadorFalso(MANIFESTO_SITE, roteiro)


# ---------------------------------------------------------------- critério 1: sem loop
def test_site_cnpj_rfb_termina_sem_loop() -> None:
    site, rfb = roteiro_site_cnpj_rfb()
    rota = _rotear([site, rfb])
    assert [(a.acao, a.recurso) for a in rota.acoes] == [
        ("ler_site", SITE),
        ("consultar_cnpj", CNPJ),
        ("ler_site", OUTRO_SITE),
    ]
    assert rota.completo
    assert rota.custo_total == 2 + 1 + 2
    assert _motivos(rota) == []  # a RFB só corrobora o site: não amplia nem repete
    assert {e.relacao for e in rota.arestas} == {
        Relacao.DECLARA,
        Relacao.CORROBORATES,
    }


def test_site_agregador_site_termina_sem_loop_e_mantem_a_aresta_de_volta() -> None:
    site, agregador = roteiro_site_agregador_site()
    rota = _rotear([site, agregador])
    assert [a.acao for a in rota.acoes] == ["ler_site", "ler_perfil"]
    assert len(site.chamadas) == len(agregador.chamadas) == 1
    assert _motivos(rota) == [Motivo.DUPLICADA]
    assert {(e.de, e.para) for e in rota.arestas} == {(SITE, PERFIL), (PERFIL, SITE)}
    assert rota.completo


def test_cadeia_sem_fim_para_no_limite_de_passos_e_marca_incompleto() -> None:
    gerador = gerador_infinito()
    rota = _rotear(
        [gerador], sementes=[Node("perfil_plataforma", "cadeia/n0")], limite=5
    )
    assert len(rota.acoes) == len(gerador.chamadas) == 5
    assert Motivo.LIMITE_DE_PASSOS in _motivos(rota)
    assert not rota.completo


def test_limite_do_adaptador_corta_so_aquele_adaptador() -> None:
    gerador = gerador_infinito(limite_do_adaptador=3)
    rota = _rotear([gerador], sementes=[Node("perfil_plataforma", "cadeia/n0")])
    assert len(rota.acoes) == 3
    assert _motivos(rota) == [Motivo.LIMITE_DO_ADAPTADOR]
    assert not rota.completo


# ---------------------------------------------------------------- critério 2: origem e evidência
@pytest.mark.parametrize("cenario", ["site_cnpj_rfb", "site_agregador_site"])
def test_toda_aresta_do_grafo_tem_origem_e_evidencia(cenario: str) -> None:
    montar = {
        "site_cnpj_rfb": roteiro_site_cnpj_rfb,
        "site_agregador_site": roteiro_site_agregador_site,
    }[cenario]
    rota = _rotear(list(montar()))
    assert rota.arestas
    nos = set(rota.nos)
    for e in rota.arestas:
        assert e.origem.adaptador and e.origem.fonte in FONTES_DE_POLITICA
        assert e.origem.recurso in nos
        assert e.evidencia.evidence_id
        assert {e.de, e.para} <= nos


# ---------------------------------------------------------------- critério 3: o que não vira Action
def test_pista_duplicada_por_acao_recurso_e_escopo_nao_gera_segunda_action() -> None:
    site = _site_com(
        lambda a: aresta(a, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ, "ev-1"),
        lambda a: aresta(a, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ, "ev-2"),
        lambda a: aresta(a, MANIFESTO_SITE, Relacao.LINKS_TO, SITE, CNPJ, "ev-3"),
    )
    rfb = AdaptadorFalso(MANIFESTO_RFB)
    rota = _rotear([site, rfb])
    assert [a.acao for a in rota.acoes] == ["ler_site", "consultar_cnpj"]
    assert len(rfb.chamadas) == 1
    assert _motivos(rota) == [Motivo.DUPLICADA, Motivo.DUPLICADA]
    assert len(rota.arestas) == 3  # as três evidências ficam; só a ação não se repete


def test_o_mesmo_recurso_com_outro_escopo_nao_e_duplicata() -> None:
    site = _site_com(
        lambda a: aresta(a, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ, "ev-1"),
        lambda a: aresta(
            a, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ, "ev-2", escopo="cadastro"
        ),
    )
    rota = _rotear([site, AdaptadorFalso(MANIFESTO_RFB)])
    chaves = [(a.acao, a.escopo) for a in rota.acoes]
    assert chaves == [
        ("ler_site", "completo"),
        ("consultar_cnpj", "completo"),
        ("consultar_cnpj", "cadastro"),
    ]
    assert Motivo.DUPLICADA not in _motivos(rota)


def test_identidade_ambigua_nao_vira_action_nem_entra_no_grafo() -> None:
    site = _site_com(
        lambda a: aresta(
            a, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ, identidades=("alvo_b", ALVO)
        )
    )
    rfb = AdaptadorFalso(MANIFESTO_RFB)
    rota = _rotear([site, rfb])
    assert [a.acao for a in rota.acoes] == ["ler_site"]
    assert not rfb.chamadas
    assert _motivos(rota) == [Motivo.IDENTIDADE_AMBIGUA]
    assert rota.arestas == ()


@pytest.mark.parametrize("relacao", [Relacao.DECLARA, Relacao.CORROBORATES])
def test_cnpj_com_digito_verificador_errado_e_descartado_e_nao_paralisa_as_outras(
    relacao: Relacao,
) -> None:
    site = _site_com(
        lambda a: aresta(a, MANIFESTO_SITE, relacao, SITE, CNPJ_DV_ERRADO, "ev-1"),
        lambda a: aresta(a, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ, "ev-2"),
        lambda a: aresta(a, MANIFESTO_SITE, Relacao.LINKS_TO, SITE, PERFIL, "ev-3"),
    )
    rfb = AdaptadorFalso(MANIFESTO_RFB)
    rota = _rotear([site, rfb])
    assert [(a.acao, a.recurso) for a in rota.acoes if a.recurso.tipo == "cnpj"] == [
        ("consultar_cnpj", CNPJ)
    ]
    assert [c.recurso for c in rfb.chamadas] == [CNPJ]
    assert CNPJ_DV_ERRADO not in rota.nos
    assert all(CNPJ_DV_ERRADO not in (e.de, e.para) for e in rota.arestas)
    assert {CNPJ, PERFIL} <= set(rota.nos)
    erro = [d for d in rota.descartes if d.motivo is Motivo.CNPJ_INVALIDO]
    assert [d.recurso for d in erro] == [CNPJ_DV_ERRADO]


def test_semente_cnpj_com_digito_verificador_errado_e_recusada() -> None:
    roteador = Roteador(
        alvo=ALVO,
        adaptadores=[AdaptadorFalso(MANIFESTO_RFB)],
        avaliador=AvaliadorSintetico(),
        limite_de_acoes=5,
    )
    with pytest.raises(PistaInvalida, match="dígitos verificadores"):
        roteador.iniciar([CNPJ_DV_ERRADO])
    assert roteador.instantaneo().acoes == ()


@pytest.mark.parametrize(
    "montar",
    [
        # resolve outro alvo
        lambda a: aresta(
            a, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ, identidades=("outro_alvo",)
        ),
        # a origem da aresta não pertence ao grafo do alvo
        lambda a: aresta(a, MANIFESTO_SITE, Relacao.DECLARA, OUTRO_SITE, CNPJ),
    ],
    ids=["resolve_outro_alvo", "origem_fora_do_grafo"],
)
def test_pista_sem_vinculo_com_o_alvo_e_descartada_com_motivo(montar) -> None:
    rfb = AdaptadorFalso(MANIFESTO_RFB)
    rota = _rotear([_site_com(montar), rfb])
    assert [a.acao for a in rota.acoes] == ["ler_site"]
    assert not rfb.chamadas
    assert _motivos(rota) == [Motivo.SEM_VINCULO]
    assert rota.descartes[0].recurso == CNPJ
    assert rota.arestas == ()


def test_identidade_igual_ao_alvo_e_aceita() -> None:
    site = _site_com(
        lambda a: aresta(
            a, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ, identidades=(ALVO,)
        )
    )
    rota = _rotear([site, AdaptadorFalso(MANIFESTO_RFB)])
    assert [a.acao for a in rota.acoes] == ["ler_site", "consultar_cnpj"]


def test_a_ordem_das_arestas_do_resultado_nao_muda_o_vinculo() -> None:
    # `declara` ordena antes de `links_to`: a aresta do perfil ao CNPJ chega antes de o
    # perfil entrar no grafo, e só deve ser aceita depois dele.
    site = _site_com(
        lambda a: aresta(a, MANIFESTO_SITE, Relacao.LINKS_TO, SITE, PERFIL, "ev-1"),
        lambda a: aresta(a, MANIFESTO_SITE, Relacao.DECLARA, PERFIL, CNPJ, "ev-2"),
    )
    rota = _rotear(
        [site, AdaptadorFalso(MANIFESTO_RFB), AdaptadorFalso(MANIFESTO_AGREGADOR)]
    )
    assert {(e.de, e.para) for e in rota.arestas} == {(SITE, PERFIL), (PERFIL, CNPJ)}
    assert Motivo.SEM_VINCULO not in _motivos(rota)


def test_recurso_sem_adaptador_que_o_aceite_e_descartado() -> None:
    rota = _rotear([AdaptadorFalso(MANIFESTO_RFB)], sementes=[SITE])
    assert rota.acoes == ()
    assert _motivos(rota) == [Motivo.SEM_ADAPTADOR]
    assert rota.descartes[0].detalhe == "dominio"


@pytest.mark.parametrize("relacao", [Relacao.CORROBORATES, Relacao.CONFLICTS])
def test_corroborar_ou_contradizer_entra_no_grafo_sem_ampliar_a_investigacao(
    relacao: Relacao,
) -> None:
    site = _site_com(lambda a: aresta(a, MANIFESTO_SITE, relacao, SITE, CNPJ))
    rfb = AdaptadorFalso(MANIFESTO_RFB)
    rota = _rotear([site, rfb])
    assert [a.acao for a in rota.acoes] == ["ler_site"]
    assert not rfb.chamadas
    assert [e.relacao for e in rota.arestas] == [relacao]
    assert CNPJ in rota.nos


# ---------------------------------------------------------------- critério 4: política
def test_acao_negada_pela_politica_nao_vira_action_e_nao_paralisa_as_outras() -> None:
    def no_site(acao: Action) -> Iterable[Edge]:
        yield aresta(acao, MANIFESTO_SITE, Relacao.LINKS_TO, SITE, PERFIL, "ev-1")
        yield aresta(acao, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ, "ev-2")

    site = AdaptadorFalso(MANIFESTO_SITE, no_site)
    _, rfb = roteiro_site_cnpj_rfb()
    _, agregador = roteiro_site_agregador_site()
    avaliador = AvaliadorSintetico(negar=[FONTE_AGREGADOR])
    roteador = Roteador(
        alvo=ALVO,
        adaptadores=[site, rfb, agregador],
        avaliador=avaliador,
        limite_de_acoes=20,
    )
    rota = roteador.executar([SITE])

    assert "ler_perfil" not in [a.acao for a in rota.acoes]
    assert not agregador.chamadas
    assert rfb.chamadas and [a.acao for a in rota.acoes][:2] == [
        "ler_site",
        "consultar_cnpj",
    ]
    negada = [d for d in rota.descartes if d.motivo is Motivo.POLITICA_NEGADA]
    # o perfil chega por duas origens (o site e o outro site); cada origem é avaliada uma vez
    assert [(d.recurso, d.detalhe) for d in negada] == 2 * [
        (PERFIL, f"fonte negada: {FONTE_AGREGADOR}")
    ]
    assert any(
        a.acao == "ler_perfil" for a in avaliador.avaliadas
    )  # foi avaliada e negada
    assert rota.completo


def _investigar_com_duas_origens(
    negar_origem: Iterable[str],
) -> tuple[Roteamento, AvaliadorSintetico, AdaptadorFalso]:
    """O site e o agregador declaram o mesmo CNPJ: duas origens para a mesma tríade."""
    manifesto = dataclasses.replace(MANIFESTO_AGREGADOR, emits=("cnpj", "dominio"))
    site = _site_com(
        lambda a: aresta(a, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ, "ev-site")
    )
    agregador = AdaptadorFalso(
        manifesto,
        lambda a: [aresta(a, manifesto, Relacao.DECLARA, PERFIL, CNPJ, "ev-agr")],
    )
    rfb = AdaptadorFalso(MANIFESTO_RFB)
    avaliador = AvaliadorSintetico(negar_origem=negar_origem)
    roteador = Roteador(
        alvo=ALVO,
        adaptadores=[site, agregador, rfb],
        avaliador=avaliador,
        limite_de_acoes=20,
    )
    return roteador.executar([SITE, PERFIL]), avaliador, rfb


@pytest.mark.parametrize(
    ("negar_origem", "avaliacoes", "motivos"),
    [
        # a primeira origem é negada e a segunda ainda é avaliada e aprovada
        ({FONTE_SITES}, 2, [Motivo.POLITICA_NEGADA]),
        # a primeira origem é aprovada; a segunda cai na tríade já aprovada, sem nova avaliação
        ({FONTE_AGREGADOR}, 1, [Motivo.DUPLICADA]),
    ],
    ids=["primeira_origem_negada", "primeira_origem_aprovada"],
)
def test_duas_origens_para_a_mesma_triade_dao_uma_unica_action_aprovada(
    negar_origem: set[str], avaliacoes: int, motivos: list[Motivo]
) -> None:
    rota, avaliador, rfb = _investigar_com_duas_origens(negar_origem)
    assert [a.recurso for a in rota.acoes if a.acao == "consultar_cnpj"] == [CNPJ]
    assert [c.recurso for c in rfb.chamadas] == [CNPJ]
    assert [a.acao for a in avaliador.avaliadas].count("consultar_cnpj") == avaliacoes
    assert _motivos(rota) == motivos
    assert {e.origem.adaptador for e in rota.arestas if e.para == CNPJ} == {
        "leitor_site",
        "leitor_agregador",
    }


def test_negadas_as_duas_origens_nenhuma_action_sai_e_as_duas_sao_registradas() -> None:
    rota, avaliador, rfb = _investigar_com_duas_origens({FONTE_SITES, FONTE_AGREGADOR})
    assert not any(a.acao == "consultar_cnpj" for a in rota.acoes)
    assert not rfb.chamadas
    assert _motivos(rota) == [Motivo.POLITICA_NEGADA, Motivo.POLITICA_NEGADA]
    assert [d.detalhe for d in rota.descartes] == [
        f"origem negada: {FONTE_SITES}",
        f"origem negada: {FONTE_AGREGADOR}",
    ]


def test_negada_por_uma_origem_nao_e_reavaliada_para_a_mesma_origem() -> None:
    site = _site_com(
        lambda a: aresta(a, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ, "ev-1"),
        lambda a: aresta(a, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ, "ev-2"),
    )
    avaliador = AvaliadorSintetico(negar_origem={FONTE_SITES})
    rota = Roteador(
        alvo=ALVO,
        adaptadores=[site, AdaptadorFalso(MANIFESTO_RFB)],
        avaliador=avaliador,
        limite_de_acoes=20,
    ).executar([SITE])
    assert [a.acao for a in avaliador.avaliadas].count("consultar_cnpj") == 1
    assert _motivos(rota) == [Motivo.POLITICA_NEGADA, Motivo.DUPLICADA]


def test_o_avaliador_distingue_a_semente_da_pista_descoberta_e_ve_a_origem() -> None:
    avaliador = AvaliadorSintetico()
    site, rfb = roteiro_site_cnpj_rfb()
    Roteador(
        alvo=ALVO,
        adaptadores=[site, rfb],
        avaliador=avaliador,
        limite_de_acoes=20,
    ).executar([SITE])
    pistas = {
        (a.acao, a.recurso): p
        for a, p in zip(avaliador.avaliadas, avaliador.pistas, strict=True)
    }
    semente = pistas[("ler_site", SITE)]
    assert semente.semente and semente.origem is None
    descoberta = pistas[("consultar_cnpj", CNPJ)]
    assert not descoberta.semente
    assert descoberta.origem == Origem("leitor_site", FONTE_SITES, SITE)


def test_o_avaliador_recebe_acao_manifesto_e_pista_e_o_roteador_so_emite_o_aprovado() -> (
    None
):
    chamadas: list[tuple[Action, Manifesto, Clue]] = []

    class Avaliador:
        def avaliar(self, acao: Action, manifesto: Manifesto, pista: Clue) -> Decisao:
            chamadas.append((acao, manifesto, pista))
            return Decisao(False, "tudo negado")

    roteador = Roteador(
        alvo=ALVO,
        adaptadores=[AdaptadorFalso(MANIFESTO_SITE)],
        avaliador=Avaliador(),
        limite_de_acoes=5,
    )
    assert roteador.iniciar([SITE]) == ()
    assert chamadas == [
        (
            Action("ler_site", SITE, "completo", "leitor_site"),
            MANIFESTO_SITE,
            Clue(SITE, "completo"),
        )
    ]
    assert chamadas[0][2].semente and chamadas[0][2].origem is None
    assert roteador.instantaneo().acoes == ()


def test_avaliador_que_nao_devolve_decisao_falha_sem_emitir_a_acao() -> None:
    class Avaliador:
        def avaliar(self, acao: Action, manifesto: Manifesto, pista: Clue) -> bool:
            return True

    roteador = Roteador(
        alvo=ALVO,
        adaptadores=[AdaptadorFalso(MANIFESTO_SITE)],
        avaliador=Avaliador(),  # type: ignore[arg-type]
        limite_de_acoes=5,
    )
    with pytest.raises(PistaInvalida, match="deve devolver uma Decisao"):
        roteador.iniciar([SITE])
    assert roteador.instantaneo().acoes == ()


# ---------------------------------------------------------------- critério 5: determinismo
def test_duas_execucoes_dao_o_mesmo_grafo_e_a_mesma_ordem() -> None:
    rotas = [_rotear(list(roteiro_site_cnpj_rfb())) for _ in range(2)]
    assert rotas[0] == rotas[1]
    assert rotas[0].nos == tuple(sorted(rotas[0].nos))
    assert rotas[0].arestas == tuple(sorted(rotas[0].arestas))


def test_a_ordem_das_sementes_e_das_arestas_do_adaptador_nao_muda_a_saida() -> None:
    def invertido(adaptador: AdaptadorFalso) -> AdaptadorFalso:
        original = adaptador.executar

        def executar(acao: Action) -> Result:
            resultado = original(acao)
            return Result(acao, tuple(reversed(resultado.arestas)))

        adaptador.executar = executar  # type: ignore[method-assign]
        return adaptador

    site, rfb = roteiro_site_cnpj_rfb()
    normal = _rotear([site, rfb], sementes=[SITE, PERFIL])
    site2, rfb2 = roteiro_site_cnpj_rfb()
    outra = _rotear([invertido(rfb2), invertido(site2)], sementes=[PERFIL, SITE])
    assert (
        normal == outra
    )  # retrato completo: ações, resultados, nós, arestas e descartes
    assert any(len(r.arestas) == 2 for r in normal.resultados)  # a resposta da RFB
    assert all(r.arestas == tuple(sorted(r.arestas)) for r in normal.resultados)


def test_a_selecao_do_adaptador_empata_pelo_menor_custo_e_depois_pelo_nome() -> None:
    def clone(nome: str, custo: int) -> AdaptadorFalso:
        return AdaptadorFalso(
            dataclasses.replace(MANIFESTO_SITE, nome=nome, custo=custo)
        )

    caro, barato_b, barato_a = (
        clone("a_caro", 5),
        clone("b_barato", 1),
        clone("a_barato", 1),
    )
    rota = _rotear([caro, barato_b, barato_a])
    assert [a.adaptador for a in rota.acoes] == ["a_barato"]
    assert not caro.chamadas and not barato_b.chamadas


# ---------------------------------------------------------------- contrato do adaptador
def test_resultado_com_origem_fora_da_action_e_recusado() -> None:
    erradas = [
        lambda a: aresta(
            a, MANIFESTO_RFB, Relacao.DECLARA, SITE, CNPJ
        ),  # outro adaptador
        lambda a: _com_origem(
            a, fonte=FONTE_AGREGADOR
        ),  # fonte que não é a do manifesto
        lambda a: _com_origem(a, recurso=OUTRO_SITE),  # recurso que não foi consultado
    ]
    for errada in erradas:
        with pytest.raises(ResultadoInvalido, match="origem da aresta"):
            _rotear([_site_com(errada), AdaptadorFalso(MANIFESTO_RFB)])


def _com_origem(acao: Action, **mudancas: object) -> Edge:
    base = aresta(acao, MANIFESTO_SITE, Relacao.DECLARA, SITE, CNPJ)
    origem = dataclasses.replace(base.origem, **mudancas)
    return dataclasses.replace(base, origem=origem)


def test_resultado_que_emite_tipo_fora_do_manifesto_e_recusado() -> None:
    manifesto = dataclasses.replace(MANIFESTO_SITE, emits=("perfil_plataforma",))
    site = AdaptadorFalso(
        manifesto, lambda a: [aresta(a, manifesto, Relacao.DECLARA, SITE, CNPJ)]
    )
    with pytest.raises(ResultadoInvalido, match="não declara"):
        _rotear([site])


def test_resultado_de_action_que_o_roteador_nao_emitiu_ou_ja_respondida_e_recusado() -> (
    None
):
    roteador = Roteador(
        alvo=ALVO,
        adaptadores=[AdaptadorFalso(MANIFESTO_SITE), AdaptadorFalso(MANIFESTO_RFB)],
        avaliador=AvaliadorSintetico(),
        limite_de_acoes=5,
    )
    (acao,) = roteador.iniciar([SITE])
    intrusa = Action("consultar_cnpj", CNPJ, "completo", "consulta_rfb")
    with pytest.raises(ResultadoInvalido, match="não emitiu"):
        roteador.receber(
            Result(intrusa)
        )  # um adaptador não dispara outro por conta própria
    roteador.receber(Result(acao))
    with pytest.raises(ResultadoInvalido, match="já foi respondida"):
        roteador.receber(Result(acao))
    with pytest.raises(ResultadoInvalido, match="não é um Result"):
        roteador.receber("resultado")  # type: ignore[arg-type]


def test_receber_nao_consome_a_action_quando_o_resultado_e_recusado() -> None:
    roteador = Roteador(
        alvo=ALVO,
        adaptadores=[AdaptadorFalso(MANIFESTO_SITE)],
        avaliador=AvaliadorSintetico(),
        limite_de_acoes=5,
    )
    (acao,) = roteador.iniciar([SITE])
    ruim = Result(acao, (aresta(acao, MANIFESTO_RFB, Relacao.DECLARA, SITE, CNPJ),))
    with pytest.raises(ResultadoInvalido):
        roteador.receber(ruim)
    assert roteador.instantaneo().resultados == ()
    assert roteador.receber(Result(acao)) == ()


def test_adaptadores_so_recebem_actions_que_o_roteador_emitiu() -> None:
    site, rfb = roteiro_site_cnpj_rfb()
    rota = _rotear([site, rfb])
    recebidas = site.chamadas + rfb.chamadas
    assert sorted(map(repr, recebidas)) == sorted(map(repr, rota.acoes))


# ---------------------------------------------------------------- configuração do roteador
@pytest.mark.parametrize(
    ("mudanca", "erro", "motivo"),
    [
        ({"alvo": " "}, PistaInvalida, "alvo é obrigatório"),
        ({"limite_de_acoes": 0}, PistaInvalida, "limite_de_acoes"),
        ({"limite_de_acoes": True}, PistaInvalida, "limite_de_acoes"),
        ({"adaptadores": []}, PistaInvalida, "ao menos um adaptador"),
        (
            {
                "adaptadores": [
                    AdaptadorFalso(MANIFESTO_SITE),
                    AdaptadorFalso(MANIFESTO_SITE),
                ]
            },
            ManifestoInvalido,
            "mesmo nome",
        ),
        ({"adaptadores": [object()]}, AttributeError, "manifesto"),
    ],
)
def test_configuracao_invalida_do_roteador_e_recusada(mudanca, erro, motivo) -> None:
    dados = {
        "alvo": ALVO,
        "adaptadores": [AdaptadorFalso(MANIFESTO_SITE)],
        "avaliador": AvaliadorSintetico(),
        "limite_de_acoes": 5,
    }
    with pytest.raises(erro, match=motivo):
        Roteador(**{**dados, **mudanca})


def test_adaptador_com_manifesto_que_nao_e_manifesto_e_recusado() -> None:
    adaptador = AdaptadorFalso(MANIFESTO_SITE)
    adaptador.manifesto = {"nome": "x"}  # type: ignore[assignment]
    with pytest.raises(ManifestoInvalido, match="não declara um Manifesto"):
        Roteador(
            alvo=ALVO,
            adaptadores=[adaptador],
            avaliador=AvaliadorSintetico(),
            limite_de_acoes=5,
        )


def test_iniciar_exige_sementes_node_e_so_roda_uma_vez() -> None:
    roteador = Roteador(
        alvo=ALVO,
        adaptadores=[AdaptadorFalso(MANIFESTO_SITE)],
        avaliador=AvaliadorSintetico(),
        limite_de_acoes=5,
    )
    with pytest.raises(PistaInvalida, match="ao menos uma semente"):
        roteador.iniciar([])
    with pytest.raises(PistaInvalida, match="deve ser um Node"):
        roteador.iniciar(["example.com"])  # type: ignore[list-item]
    roteador.iniciar([SITE])
    with pytest.raises(PistaInvalida, match="já foi iniciado"):
        roteador.iniciar([SITE])
