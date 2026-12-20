"""Orquestrador: o laço sobre `iniciar`, `receber` e `instantaneo` do roteador (#196)."""

import pytest
from orquestracao_sinteticas import (
    CNPJ,
    FONTE_RFB,
    FONTE_SITES,
    LIMITE_FOLGADO,
    OUTRO_SITE,
    PERFIL,
    SITE,
    AdaptadorFalso,
    EstimadorFalso,
    GatesFalsos,
    MedidorFalso,
    consulta_rfb,
    gerador,
    heuristica,
    leitor_site,
    montar,
    objetivo_cnpj,
    objetivo_inalcancavel,
)

from raio_x.orquestracao import (
    BudgetLedger,
    Dimensoes,
    MotivoDeParada,
    Objetivo,
    OrquestracaoInvalida,
    VeredictoDeGate,
)
from raio_x.pistas import Action, Motivo, Node, PistaInvalida


def chaves(acoes: tuple[Action, ...] | list[Action]) -> list[tuple[str, str]]:
    return [(a.acao, a.recurso.valor) for a in acoes]


# ---------------------------------------------------------------- meta atingida
def test_meta_atingida_no_meio_da_fila_interrompe_a_admissao() -> None:
    site, rfb = leitor_site(), consulta_rfb()
    orq = montar([site, rfb])
    retrato = orq.executar([SITE, OUTRO_SITE])

    assert retrato.motivo is MotivoDeParada.META_ATINGIDA
    # A primeira Action preencheu a meta; a segunda já estava na fila e não foi admitida.
    assert site.chamadas == [Action("ler_site", SITE, "completo", "leitor_site")]
    assert rfb.chamadas == []
    assert chaves(retrato.acoes_executadas) == [("ler_site", "example.com")]
    # O que terminou foi absorvido: o CNPJ está no grafo do roteador.
    assert CNPJ in retrato.roteamento.nos
    assert "cnpj" in retrato.campos_conhecidos
    assert retrato.lacunas == ()
    # O que estava na fila ficou sem executar, em ordem determinística.
    assert chaves(retrato.nao_executadas) == [
        ("consultar_cnpj", CNPJ.valor),
        ("ler_site", "example.com.br"),
    ]
    assert not retrato.reprovado
    assert not retrato.parou_sem_achar


def test_sem_admitir_depois_da_meta_mesmo_com_orcamento_sobrando() -> None:
    orcamento = BudgetLedger(LIMITE_FOLGADO)
    orq = montar([leitor_site(), consulta_rfb()], orcamento=orcamento)
    retrato = orq.executar([SITE, OUTRO_SITE])
    assert orcamento.confirmado == Dimensoes(acoes=1)
    assert orcamento.reservado == Dimensoes()
    assert retrato.gasto == Dimensoes(acoes=1)


def test_meta_ja_preenchida_pelo_que_se_sabe_nao_executa_nada() -> None:
    site = leitor_site()
    retrato = montar([site], conhecidos_iniciais={"cnpj"}).executar([SITE])
    assert retrato.motivo is MotivoDeParada.META_ATINGIDA
    assert retrato.passos == ()
    assert site.chamadas == []
    assert chaves(retrato.nao_executadas) == [("ler_site", "example.com")]


def test_campo_opcional_nao_segura_a_meta() -> None:
    objetivo = Objetivo(
        gates=frozenset(),
        comerciais=frozenset({"cnpj"}),
        opcionais=frozenset({"campo_inalcancavel"}),
    )
    retrato = montar([leitor_site()], objetivo=objetivo).executar([SITE])
    assert retrato.motivo is MotivoDeParada.META_ATINGIDA
    assert [lac.campo for lac in retrato.lacunas] == ["campo_inalcancavel"]


# ---------------------------------------------------------------- pistas esgotadas
def test_fila_que_acaba_sem_achar_e_pistas_esgotadas_e_nao_reprovacao() -> None:
    site = leitor_site(achar_cnpj_em=())
    retrato = montar([site], objetivo=objetivo_cnpj()).executar([SITE])
    assert retrato.motivo is MotivoDeParada.PISTAS_ESGOTADAS
    assert retrato.parou_sem_achar
    assert not retrato.reprovado
    assert retrato.gates_reprovados == ()
    assert retrato.nao_executadas == ()
    assert [lac.campo for lac in retrato.lacunas] == ["cnpj"]
    assert len(site.chamadas) == 1


def test_pistas_esgotadas_com_gate_desconhecido_continua_sem_reprovar() -> None:
    gates = GatesFalsos(lambda gate, conhecidos: VeredictoDeGate.DESCONHECIDO)
    objetivo = Objetivo(gates=frozenset({"gate_a"}), comerciais=frozenset({"cnpj"}))
    retrato = montar(
        [leitor_site(achar_cnpj_em=())], objetivo=objetivo, avaliador_de_gates=gates
    ).executar([SITE])
    assert retrato.motivo is MotivoDeParada.PISTAS_ESGOTADAS
    assert not retrato.reprovado
    assert [lac.campo for lac in retrato.lacunas] == ["gate_a", "cnpj"]
    # Desconhecido é reavaliado a cada passo (início, depois da leitura).
    assert [c[0] for c in gates.chamadas] == ["gate_a", "gate_a"]


# ---------------------------------------------------------------- gates
def regra_gate_a(gate: str, conhecidos: object) -> VeredictoDeGate:
    return (
        VeredictoDeGate.REPROVADO
        if "cnpj" in conhecidos  # type: ignore[operator]
        else VeredictoDeGate.DESCONHECIDO
    )


def test_gate_reprovado_para_com_gate_impeditivo_e_marca_reprovado() -> None:
    gates = GatesFalsos(regra_gate_a)
    objetivo = Objetivo(
        gates=frozenset({"gate_a"}), comerciais=frozenset({"campo_inalcancavel"})
    )
    site, rfb = leitor_site(), consulta_rfb()
    retrato = montar([site, rfb], objetivo=objetivo, avaliador_de_gates=gates).executar(
        [SITE]
    )
    assert retrato.motivo is MotivoDeParada.GATE_IMPEDITIVO
    assert retrato.reprovado
    assert not retrato.parou_sem_achar
    assert retrato.gates_reprovados == ("gate_a",)
    assert rfb.chamadas == []  # o gate reprovou antes da próxima admissão.


def test_gate_aprovado_conta_como_campo_conhecido_e_ajuda_a_fechar_a_meta() -> None:
    gates = GatesFalsos(lambda gate, conhecidos: VeredictoDeGate.APROVADO)
    objetivo = Objetivo(gates=frozenset({"gate_a"}), comerciais=frozenset({"cnpj"}))
    retrato = montar(
        [leitor_site()], objetivo=objetivo, avaliador_de_gates=gates
    ).executar([SITE])
    assert retrato.motivo is MotivoDeParada.META_ATINGIDA
    assert "gate_a" in retrato.campos_conhecidos
    # Gate aprovado não é reavaliado.
    assert [g for g, _ in gates.chamadas] == ["gate_a"]


def test_gate_so_conta_quando_o_avaliador_aprova_mesmo_que_o_grafo_tenha_o_campo() -> (
    None
):
    objetivo = Objetivo(gates=frozenset({"cnpj"}), comerciais=frozenset())
    gates = GatesFalsos(lambda gate, conhecidos: VeredictoDeGate.DESCONHECIDO)
    retrato = montar(
        [leitor_site()], objetivo=objetivo, avaliador_de_gates=gates
    ).executar([SITE])
    assert CNPJ in retrato.roteamento.nos
    assert retrato.motivo is not MotivoDeParada.META_ATINGIDA
    assert [lac.campo for lac in retrato.lacunas] == ["cnpj"]


def test_gate_nao_recebe_o_proprio_campo_como_conhecido_antes_de_aprovar() -> None:
    gates = GatesFalsos(lambda gate, conhecidos: VeredictoDeGate.DESCONHECIDO)
    objetivo = Objetivo(
        gates=frozenset({"gate_a", "gate_b"}), comerciais=frozenset({"x"})
    )
    montar([leitor_site()], objetivo=objetivo, avaliador_de_gates=gates).executar(
        [SITE]
    )
    assert all(
        "gate_a" not in conhecidos and "gate_b" not in conhecidos
        for _, conhecidos in gates.chamadas
    )
    assert "dominio" in gates.chamadas[0][1]


def test_veredito_fora_do_contrato_e_recusado() -> None:
    gates = GatesFalsos(lambda gate, conhecidos: "talvez")  # type: ignore[arg-type,return-value]
    objetivo = Objetivo(gates=frozenset({"gate_a"}), comerciais=frozenset({"cnpj"}))
    with pytest.raises(OrquestracaoInvalida, match="VeredictoDeGate"):
        montar([leitor_site()], objetivo=objetivo, avaliador_de_gates=gates).executar(
            [SITE]
        )


@pytest.mark.parametrize("texto", ["aprovado", "reprovado", "desconhecido", "talvez"])
def test_texto_igual_a_um_veredito_nao_vale_como_veredito(texto: str) -> None:
    # StrEnum compara igual ao texto: so o tipo VeredictoDeGate cumpre o contrato.
    assert texto == "talvez" or VeredictoDeGate(texto) == texto
    gates = GatesFalsos(lambda gate, conhecidos: texto)  # type: ignore[arg-type,return-value]
    site = leitor_site()
    objetivo = Objetivo(gates=frozenset({"gate_a"}), comerciais=frozenset({"cnpj"}))
    orq = montar([site], objetivo=objetivo, avaliador_de_gates=gates)
    with pytest.raises(OrquestracaoInvalida, match="VeredictoDeGate"):
        orq.executar([SITE])
    assert site.chamadas == []  # falha fechado: nada foi executado.


def test_objetivo_com_gate_exige_o_avaliador_de_gates() -> None:
    objetivo = Objetivo(gates=frozenset({"gate_a"}), comerciais=frozenset())
    with pytest.raises(OrquestracaoInvalida, match="avaliador_de_gates"):
        montar([leitor_site()], objetivo=objetivo)


# ---------------------------------------------------------------- cancelamento
def test_cancelamento_antes_de_comecar_nao_executa_nada() -> None:
    site = leitor_site()
    retrato = montar([site], cancelada=lambda: True).executar([SITE])
    assert retrato.motivo is MotivoDeParada.CANCELADA
    assert site.chamadas == []
    assert not retrato.reprovado


def test_cancelamento_no_meio_deixa_terminar_o_que_rodou_e_nao_admite_mais() -> None:
    site = leitor_site(achar_cnpj_em=())
    chamadas = {"n": 0}

    def sinal() -> bool:
        chamadas["n"] += 1
        return chamadas["n"] > 1  # a 1ª verificação deixa passar; a 2ª cancela.

    retrato = montar(
        [site], objetivo=objetivo_inalcancavel(), cancelada=sinal
    ).executar([SITE, OUTRO_SITE])
    assert retrato.motivo is MotivoDeParada.CANCELADA
    assert len(site.chamadas) == 1
    assert len(retrato.passos) == 1
    assert len(retrato.nao_executadas) == 1


def test_cancelamento_tem_precedencia_sobre_a_meta() -> None:
    retrato = montar(
        [leitor_site()], cancelada=lambda: True, conhecidos_iniciais={"cnpj"}
    ).executar([SITE])
    assert retrato.motivo is MotivoDeParada.CANCELADA


# ---------------------------------------------------------------- orçamento
def test_orcamento_esgotado_para_com_o_que_sobrou_na_fila() -> None:
    site = leitor_site(achar_cnpj_em=())
    orcamento = BudgetLedger(Dimensoes(acoes=1, ms=10**6, bytes=10**6, tokens=0))
    retrato = montar(
        [site], objetivo=objetivo_inalcancavel(), orcamento=orcamento
    ).executar([SITE, OUTRO_SITE])
    assert retrato.motivo is MotivoDeParada.ORCAMENTO_ESGOTADO
    assert len(site.chamadas) == 1
    assert orcamento.confirmado == Dimensoes(acoes=1)
    assert len(retrato.nao_executadas) == 1
    assert retrato.gasto == Dimensoes(acoes=1)
    assert retrato.limites == orcamento.limites


def test_orcamento_zerado_nao_executa_nada() -> None:
    site = leitor_site()
    retrato = montar([site], orcamento=BudgetLedger(Dimensoes())).executar([SITE])
    assert retrato.motivo is MotivoDeParada.ORCAMENTO_ESGOTADO
    assert site.chamadas == []


def test_a_melhor_acao_que_nao_cabe_cede_a_vez_a_uma_que_cabe() -> None:
    site, rfb = leitor_site(achar_cnpj_em=()), consulta_rfb()
    # `ler_site` é a de melhor qualidade, mas estima 900 ms; só sobram 500.
    estimador = EstimadorFalso(
        {
            "leitor_site": Dimensoes(acoes=1, ms=900),
            "consulta_rfb": Dimensoes(acoes=1, ms=100),
        }
    )
    orcamento = BudgetLedger(Dimensoes(acoes=10, ms=500, bytes=0, tokens=0))
    retrato = montar(
        [site, rfb],
        objetivo=objetivo_inalcancavel(),
        orcamento=orcamento,
        estimador=estimador,
        heur=heuristica(
            {"leitor_site": 0.9, "consulta_rfb": 0.1},
            custo=0,
            novidade=0,
            utilidade=0,
            qualidade=1,
        ),
    ).executar([SITE, CNPJ])
    assert chaves(retrato.acoes_executadas) == [("consultar_cnpj", CNPJ.valor)]
    assert site.chamadas == []
    assert retrato.motivo is MotivoDeParada.ORCAMENTO_ESGOTADO
    assert chaves(retrato.nao_executadas) == [("ler_site", "example.com")]


def test_gasto_acima_do_reservado_fecha_a_admissao_e_aparece_no_retrato() -> None:
    site = leitor_site(achar_cnpj_em=())
    medidor = MedidorFalso({"leitor_site": Dimensoes(acoes=1, ms=777)})
    orcamento = BudgetLedger(LIMITE_FOLGADO)
    retrato = montar(
        [site], objetivo=objetivo_inalcancavel(), orcamento=orcamento, medidor=medidor
    ).executar([SITE, OUTRO_SITE])
    assert retrato.motivo is MotivoDeParada.ORCAMENTO_ESGOTADO
    assert len(site.chamadas) == 1
    assert [(v.dimensao, v.reservado, v.gasto) for v in retrato.violacoes] == [
        ("ms", 0, 777)
    ]
    assert retrato.gasto == Dimensoes(acoes=1, ms=777)
    assert len(retrato.nao_executadas) == 1


def test_o_tempo_vem_do_medidor_injetado_e_soma_por_dimensao() -> None:
    medidor = MedidorFalso(
        {"leitor_site": Dimensoes(acoes=1, ms=40, bytes=300, tokens=0)}
    )
    estimador = EstimadorFalso({"leitor_site": Dimensoes(acoes=1, ms=100, bytes=500)})
    retrato = montar(
        [leitor_site(achar_cnpj_em=())],
        objetivo=objetivo_inalcancavel(),
        medidor=medidor,
        estimador=estimador,
    ).executar([SITE, OUTRO_SITE])
    assert retrato.gasto == Dimensoes(acoes=2, ms=80, bytes=600)
    assert [p.gasto for p in retrato.passos] == [
        Dimensoes(acoes=1, ms=40, bytes=300)
    ] * 2
    assert len(medidor.medidas) == 2
    assert retrato.violacoes == ()


def test_falha_do_adaptador_libera_a_reserva_e_propaga() -> None:
    class Quebrado(AdaptadorFalso):
        def executar(self, acao: Action):  # type: ignore[no-untyped-def]
            raise RuntimeError("falha sintética")

    orcamento = BudgetLedger(LIMITE_FOLGADO)
    adaptador = Quebrado(leitor_site().manifesto)
    with pytest.raises(RuntimeError, match="falha sintética"):
        montar([adaptador], orcamento=orcamento).executar([SITE])
    assert orcamento.reservado == Dimensoes()
    assert orcamento.confirmado == Dimensoes()


def test_falha_do_medidor_libera_a_reserva_e_propaga() -> None:
    class MedidorQuebrado:
        def medir(self, acao: Action, resultado: object) -> Dimensoes:
            raise RuntimeError("medidor sintético")

    orcamento = BudgetLedger(LIMITE_FOLGADO)
    with pytest.raises(RuntimeError, match="medidor sintético"):
        montar(
            [leitor_site()], orcamento=orcamento, medidor=MedidorQuebrado()
        ).executar([SITE])
    assert orcamento.reservado == Dimensoes()


# ---------------------------------------------------------------- limites de passos
def test_limite_de_passos_do_orquestrador() -> None:
    gera = gerador()
    semente = Node("perfil_plataforma", "cadeia/n0")
    retrato = montar([gera], objetivo=objetivo_cnpj(), limite_de_passos=3).executar(
        [semente]
    )
    assert retrato.motivo is MotivoDeParada.LIMITE_DE_PASSOS
    assert len(retrato.passos) == 3
    assert len(gera.chamadas) == 3
    assert len(retrato.nao_executadas) == 1


def test_limite_de_acoes_do_roteador_tambem_e_limite_de_passos() -> None:
    semente = Node("perfil_plataforma", "cadeia/n0")
    retrato = montar([gerador()], objetivo=objetivo_cnpj(), limite_de_acoes=2).executar(
        [semente]
    )
    assert retrato.motivo is MotivoDeParada.LIMITE_DE_PASSOS
    assert len(retrato.passos) == 2
    assert not retrato.roteamento.completo
    assert any(d.motivo is Motivo.LIMITE_DE_PASSOS for d in retrato.descartes)
    assert not retrato.parou_sem_achar


def test_a_meta_no_ultimo_passo_permitido_vence_o_limite() -> None:
    retrato = montar([leitor_site()], limite_de_passos=1).executar([SITE])
    assert retrato.motivo is MotivoDeParada.META_ATINGIDA


@pytest.mark.parametrize("valor", [0, -1, 1.5, "3", None, True])
def test_limite_de_passos_invalido_e_recusado(valor: object) -> None:
    with pytest.raises(OrquestracaoInvalida, match="limite_de_passos"):
        montar([leitor_site()], limite_de_passos=valor)  # type: ignore[arg-type]


# ---------------------------------------------------------------- descartes e política
def test_os_descartes_do_roteador_aparecem_no_retrato() -> None:
    from orquestracao_sinteticas import PoliticaSintetica

    retrato = montar(
        [leitor_site(), consulta_rfb()],
        politica=PoliticaSintetica(negar={FONTE_RFB}),
        objetivo=objetivo_inalcancavel(),
    ).executar([SITE])
    assert [d.motivo for d in retrato.descartes] == [Motivo.POLITICA_NEGADA]
    assert retrato.descartes == retrato.roteamento.descartes
    assert chaves(retrato.acoes_executadas) == [("ler_site", "example.com")]
    assert retrato.motivo is MotivoDeParada.PISTAS_ESGOTADAS


def test_politica_que_nega_o_site_deixa_a_fila_vazia_sem_reprovar() -> None:
    from orquestracao_sinteticas import PoliticaSintetica

    retrato = montar(
        [leitor_site()], politica=PoliticaSintetica(negar={FONTE_SITES})
    ).executar([SITE])
    assert retrato.motivo is MotivoDeParada.PISTAS_ESGOTADAS
    assert not retrato.reprovado
    assert retrato.passos == ()


# ---------------------------------------------------------------- ordem determinística
def roda(heur: object, sementes: list[Node]) -> tuple[list[str], str]:
    site, rfb = leitor_site(achar_cnpj_em=()), consulta_rfb()
    retrato = montar([site, rfb], objetivo=objetivo_inalcancavel(), heur=heur).executar(
        sementes
    )  # type: ignore[arg-type]
    return [a.acao for a in retrato.acoes_executadas], retrato.versao_da_heuristica


def test_a_versao_da_heuristica_esta_no_retrato() -> None:
    retrato = montar([leitor_site()]).executar([SITE])
    assert retrato.versao_da_heuristica == "teste-1"
    assert all(p.pontuacao.versao == "teste-1" for p in retrato.passos)


def test_ordem_identica_em_execucoes_repetidas_e_trocar_os_pesos_muda_a_ordem() -> None:
    fonte_confiavel = heuristica(
        {"leitor_site": 0.9, "consulta_rfb": 0.1},
        custo=0,
        novidade=0,
        utilidade=0,
        qualidade=1,
    )
    fonte_barata = heuristica(custo=1, novidade=0, utilidade=0, qualidade=0)
    sementes = [SITE, CNPJ]
    a = roda(fonte_confiavel, sementes)
    assert roda(fonte_confiavel, sementes) == a
    assert roda(fonte_confiavel, list(reversed(sementes))) == a
    b = roda(fonte_barata, sementes)
    assert a[0] == ["ler_site", "consultar_cnpj"]
    assert b[0] == ["consultar_cnpj", "ler_site"]
    assert a[0] != b[0]


def test_dois_retratos_da_mesma_entrada_sao_iguais() -> None:
    def uma_vez() -> object:
        return montar([leitor_site(), consulta_rfb()]).executar([SITE, OUTRO_SITE])

    assert uma_vez() == uma_vez()


def test_o_desempate_entre_acoes_de_mesma_pontuacao_e_a_chave() -> None:
    neutro = heuristica(custo=0, novidade=0, utilidade=0, qualidade=1)
    site = leitor_site(achar_cnpj_em=())
    retrato = montar([site], objetivo=objetivo_inalcancavel(), heur=neutro).executar(
        [OUTRO_SITE, SITE]
    )
    assert [a.recurso for a in retrato.acoes_executadas] == [SITE, OUTRO_SITE]
    totais = {p.pontuacao.total for p in retrato.passos if p.acao.recurso == SITE}
    assert len(totais) == 1


def test_a_novidade_faz_o_adaptador_menos_usado_passar_na_frente() -> None:
    # Três Actions do leitor e uma da consulta: depois do 1º uso do leitor, a consulta passa.
    site, rfb = leitor_site(achar_cnpj_em=()), consulta_rfb()
    h = heuristica(custo=0, novidade=1, utilidade=0, qualidade=0)
    outro = Node("dominio", "example.net")
    retrato = montar([site, rfb], objetivo=objetivo_inalcancavel(), heur=h).executar(
        [SITE, OUTRO_SITE, outro, CNPJ]
    )
    assert [a.adaptador for a in retrato.acoes_executadas][:2] == [
        "consulta_rfb",
        "leitor_site",
    ]


# ---------------------------------------------------------------- contrato do roteador
def test_semente_invalida_vem_do_roteador_e_nada_roda() -> None:
    site = leitor_site()
    orq = montar([site])
    with pytest.raises(PistaInvalida):
        orq.executar([])
    assert site.chamadas == []


def test_um_orquestrador_roda_uma_vez() -> None:
    orq = montar([leitor_site()])
    orq.executar([SITE])
    with pytest.raises(PistaInvalida, match="já foi iniciado"):
        orq.executar([SITE])


def test_perfil_do_agregador_segue_o_fluxo_completo_ate_a_meta() -> None:
    from orquestracao_sinteticas import MANIFESTO_AGREGADOR
    from raio_x.pistas import Edge, Relacao
    from orquestracao_sinteticas import aresta

    def site_aponta_perfil(acao: Action) -> list[Edge]:
        return [aresta(acao, leitor_site().manifesto, Relacao.LINKS_TO, SITE, PERFIL)]

    def agregador_acha_dominio(acao: Action) -> list[Edge]:
        return [aresta(acao, MANIFESTO_AGREGADOR, Relacao.CORROBORATES, PERFIL, SITE)]

    site = AdaptadorFalso(leitor_site().manifesto, site_aponta_perfil)
    agregador = AdaptadorFalso(MANIFESTO_AGREGADOR, agregador_acha_dominio)
    retrato = montar([site, agregador], objetivo=objetivo_inalcancavel()).executar(
        [SITE]
    )
    assert chaves(retrato.acoes_executadas) == [
        ("ler_site", "example.com"),
        ("ler_perfil", "agregador/exemplo"),
    ]
    assert retrato.motivo is MotivoDeParada.PISTAS_ESGOTADAS
