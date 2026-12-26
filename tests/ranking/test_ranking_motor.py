"""Ordem, explicação e recusas do ranking (#316)."""

from decimal import Context, Decimal, localcontext
from itertools import permutations
from typing import Any

import pytest
from ranking_sintetico import (
    ICP,
    ICP_SEM_OPCIONAL,
    PESOS,
    POLITICA,
    QUALIFICACAO,
    WS,
    candidato,
    recusa,
    unidade,
    valor,
)

from raio_x.ranking import (
    CodigoDeRecusa,
    Componente,
    EstadoDaQualificacao,
    Pesos,
    RankingPolicy,
    RankingResult,
    ValorDoComponente,
    VersaoDaQualificacao,
    VersaoDoIcp,
    ranquear,
)

MAXIMO = ("100", "100", "100", "100")
MINIMO = ("0", "0", "0", "0")


def nomes(resultado: RankingResult) -> list[str]:
    return [c.unidade.alvo.id for c in resultado.ordem]


# ------------------------------------------------------------------ só os acionáveis
@pytest.mark.parametrize("estado", ["ineligible", "blocked", "pending", "stale"])
def test_issue_316_nota_maxima_fora_de_actionable_nao_entra_na_ordem(
    estado: str,
) -> None:
    alto = candidato("alto", MAXIMO, estado=EstadoDaQualificacao(estado))
    baixo = candidato("baixo", MINIMO)
    resultado = ranquear(POLITICA, [alto, baixo])
    assert nomes(resultado) == ["baixo"]
    assert resultado.ordem[0].nota == 0
    assert resultado.incompletos == ()
    [fora] = resultado.fora_da_ordem
    assert (fora.unidade, fora.motivo.value) == (alto.unidade, estado)
    assert not hasattr(fora, "nota")


def test_issue_316_mesmos_valores_com_actionable_entram_em_primeiro() -> None:
    resultado = ranquear(
        POLITICA, [candidato("baixo", MINIMO), candidato("alto", MAXIMO)]
    )
    assert nomes(resultado) == ["alto", "baixo"]
    assert resultado.ordem[0].nota == 100
    assert resultado.fora_da_ordem == ()


def test_issue_316_estados_sao_os_do_contrato() -> None:
    assert {e.value for e in EstadoDaQualificacao} == {
        "actionable",
        "pending",
        "ineligible",
        "blocked",
        "stale",
    }


# ------------------------------------------------------------------ ausente e zero
@pytest.mark.parametrize("componente", list(Componente))
def test_issue_316_componente_ausente_e_zero_dao_resultados_diferentes(
    componente: Componente,
) -> None:
    com_zero = candidato("x", MAXIMO, **{componente.value: valor("0")})
    sem_valor = candidato("x", MAXIMO, **{componente.value: None})
    outro = candidato("outro", MINIMO)

    zero = ranquear(POLITICA, [com_zero, outro])
    assert nomes(zero) == ["x", "outro"]
    assert zero.ordem[0].nota == 100 - PESOS.de(componente)
    assert zero.incompletos == ()

    ausente = ranquear(POLITICA, [sem_valor, outro])
    assert nomes(ausente) == ["outro"]
    [incompleto] = ausente.incompletos
    assert incompleto.faltam == (componente,)
    assert componente not in {c.componente for c in incompleto.contribuicoes}
    assert len(incompleto.contribuicoes) == 3
    assert not hasattr(incompleto, "nota")


def test_issue_316_sem_nenhum_componente_faltam_os_quatro() -> None:
    resultado = ranquear(POLITICA, [candidato("x", (None, None, None, None))])
    [incompleto] = resultado.incompletos
    assert incompleto.faltam == tuple(Componente)
    assert incompleto.contribuicoes == ()
    assert resultado.ordem == ()


def test_issue_316_componente_de_peso_zero_ausente_tambem_deixa_incompleto() -> None:
    pesos = Pesos(fit=60, icp_opcional=25, forca_da_oportunidade=0, cobertura=15)
    politica = RankingPolicy(WS, "ranking-1", 2, pesos)
    falta = ranquear(politica, [candidato("x", ("70", "50", None, "80"))])
    assert falta.incompletos[0].faltam == (Componente.FORCA_DA_OPORTUNIDADE,)
    tem = ranquear(politica, [candidato("x", ("70", "50", "0", "80"))])
    assert nomes(tem) == ["x"]


# ------------------------------------------------------------------ ordem e empate
def test_issue_316_qualquer_ordem_de_entrada_da_o_mesmo_resultado() -> None:
    candidatos = [
        candidato("a"),
        candidato("b"),  # empata em tudo com `a`: decide a chave
        candidato("e", ("100", "50", "0", "80")),  # mesmos pontos, Fit maior
        candidato("c", ("100", None, "60", "80")),
        candidato("d", MAXIMO, estado=EstadoDaQualificacao.STALE),
    ]
    resultados = [ranquear(POLITICA, p) for p in permutations(candidatos)]
    assert len(resultados) == 120
    assert all(r == resultados[0] for r in resultados)
    assert nomes(resultados[0]) == ["e", "a", "b"]
    assert [c.posicao for c in resultados[0].ordem] == [1, 2, 3]


def test_issue_316_listas_a_parte_seguem_a_chave_da_unidade() -> None:
    sem_fit = (None, "50", "60", "80")
    stale = EstadoDaQualificacao.STALE
    entrada = [candidato(n, sem_fit) for n in "cab"]
    entrada += [candidato(n, estado=stale) for n in "fde"]
    resultado = ranquear(POLITICA, entrada)
    assert [i.unidade.alvo.id for i in resultado.incompletos] == ["a", "b", "c"]
    assert [f.unidade.alvo.id for f in resultado.fora_da_ordem] == ["d", "e", "f"]


def test_issue_316_desempate_por_fit_antes_da_cobertura() -> None:
    # 40 x 100 = 25 x 100 + 15 x 100: um tem o Fit maior; o outro, a cobertura e a chave.
    cobertura_maior = candidato("a", ("0", "100", "0", "100"))
    fit_maior = candidato("b", ("100", "0", "0", "0"))
    for entrada in permutations([cobertura_maior, fit_maior]):
        resultado = ranquear(POLITICA, entrada)
        assert [c.pontos for c in resultado.ordem] == [4000, 4000]
        assert nomes(resultado) == ["b", "a"]


def test_issue_316_desempate_por_cobertura_depois_do_fit() -> None:
    # Fit igual; 15 x 80 = 20 x 60: a força de um compensa a cobertura do outro.
    menor = candidato("a", ("70", "50", "60", "0"))
    maior = candidato("b", ("70", "50", "0", "80"))
    resultado = ranquear(POLITICA, [menor, maior])
    assert resultado.ordem[0].pontos == resultado.ordem[1].pontos
    assert nomes(resultado) == ["b", "a"]


def test_issue_316_desempate_final_por_tipo_id_e_oferta() -> None:
    chaves = [
        unidade("a", oferta="oferta-1"),
        unidade("a", oferta="oferta-2"),
        unidade("b", oferta="oferta-1"),
        unidade("a", tipo="establishment", oferta="oferta-1"),
    ]
    for entrada in permutations(chaves):
        resultado = ranquear(POLITICA, [candidato(unidade=u) for u in entrada])
        assert [c.unidade for c in resultado.ordem] == chaves


def test_issue_316_ordem_usa_os_pontos_exatos_e_nao_a_nota_arredondada() -> None:
    # Diferença de 0,0001 no componente: a nota mostrada é igual, os pontos não.
    a = candidato("a", ("70", "50", "60", "80"))
    b = candidato("b", ("70", "50", "60", "80.0001"))
    resultado = ranquear(POLITICA, [a, b])
    assert resultado.ordem[0].nota == resultado.ordem[1].nota == Decimal("64.50")
    assert nomes(resultado) == ["b", "a"]


def test_issue_316_conta_nao_depende_do_contexto_decimal_de_quem_chama() -> None:
    # Só a força difere: se os pontos fossem arredondados, a chave poria `a` na frente.
    candidatos = [
        candidato("a", ("70.1234", "50.4321", "60.1111", "80.0001")),
        candidato("b", ("70.1234", "50.4321", "60.1112", "80.0001")),
    ]
    esperado = ranquear(POLITICA, candidatos)
    with localcontext(Context(prec=2)):
        assert ranquear(POLITICA, candidatos) == esperado
    assert nomes(esperado) == ["b", "a"]


def test_issue_316_duas_casas_arredondam_o_meio_para_cima() -> None:
    # 20 x 0,025 = 0,5 ponto; 0,5 / 100 = 0,005.
    exato = ranquear(POLITICA, [candidato("a", ("0", "0", "0.025", "0"))]).ordem[0]
    assert (exato.pontos, exato.nota) == (Decimal("0.5"), Decimal("0.01"))
    abaixo = ranquear(POLITICA, [candidato("a", ("0", "0", "0.0249", "0"))]).ordem[0]
    assert abaixo.nota == 0


# ------------------------------------------------------------------ explicação
def test_issue_316_resultado_traz_contribuicoes_referencias_e_versoes() -> None:
    x = candidato("x", fit=valor("70", "c-2", "c-1", "c-2"))
    resultado = ranquear(POLITICA, [x])
    assert (resultado.politica, resultado.icp) == (POLITICA, ICP)
    assert resultado.qualificacao == QUALIFICACAO
    assert resultado.componentes == tuple(Componente)
    assert resultado.soma_dos_pesos == 100
    [colocado] = resultado.ordem
    assert [
        (c.componente.value, c.valor, c.peso, c.pontos) for c in colocado.contribuicoes
    ] == [
        ("fit", 70, 40, 2800),
        ("icp_opcional", 50, 25, 1250),
        ("forca_da_oportunidade", 60, 20, 1200),
        ("cobertura", 80, 15, 1200),
    ]
    assert [r.id for r in colocado.contribuicoes[0].referencias] == ["c-1", "c-2"]
    assert sum(c.pontos for c in colocado.contribuicoes) == colocado.pontos


def test_issue_316_mudar_o_peso_muda_a_ordem_e_o_resultado_diz_a_versao() -> None:
    a = candidato("a", ("100", "0", "0", "0"))
    b = candidato("b", ("0", "100", "0", "0"))
    assert nomes(ranquear(POLITICA, [a, b])) == ["a", "b"]
    outra = RankingPolicy(
        WS,
        "ranking-1",
        2,
        Pesos(fit=25, icp_opcional=40, forca_da_oportunidade=20, cobertura=15),
    )
    resultado = ranquear(outra, [a, b])
    assert nomes(resultado) == ["b", "a"]
    assert resultado.politica.versao == 2


# ------------------------------------------------------------------ ICP sem opcional
def test_issue_316_icp_sem_opcional_refaz_os_pesos_de_todos() -> None:
    maximo = candidato("a", ("100", None, "100", "100"), icp=ICP_SEM_OPCIONAL)
    metade = candidato("b", ("50", None, "50", "50"), icp=ICP_SEM_OPCIONAL)
    resultado = ranquear(POLITICA, [maximo, metade])
    assert Componente.ICP_OPCIONAL not in resultado.componentes
    assert resultado.soma_dos_pesos == 75
    assert resultado.incompletos == ()
    assert [c.nota for c in resultado.ordem] == [100, 50]
    assert all(len(c.contribuicoes) == 3 for c in resultado.ordem)


def test_issue_316_icp_com_opcional_sem_valor_fica_incompleto() -> None:
    resultado = ranquear(POLITICA, [candidato("a", ("100", None, "100", "100"))])
    assert resultado.soma_dos_pesos == 100
    assert resultado.incompletos[0].faltam == (Componente.ICP_OPCIONAL,)


@pytest.mark.parametrize("numero", ["0", "50"])
def test_issue_316_valor_de_opcional_para_icp_sem_opcional_e_recusado(
    numero: str,
) -> None:
    recusa(
        CodigoDeRecusa.COMPONENTE_NAO_APLICAVEL,
        lambda: candidato("a", ("70", numero, "60", "80"), icp=ICP_SEM_OPCIONAL),
    )


def test_issue_316_politica_so_de_icp_opcional_exige_icp_com_opcional() -> None:
    so_icp = Pesos(fit=0, icp_opcional=100, forca_da_oportunidade=0, cobertura=0)
    politica = RankingPolicy(WS, "ranking-1", 3, so_icp)
    assert ranquear(politica, [candidato("a")]).ordem[0].nota == 50
    sem = candidato("a", ("70", None, "60", "80"), icp=ICP_SEM_OPCIONAL)
    recusa(CodigoDeRecusa.PESOS_SEM_APLICACAO, lambda: ranquear(politica, [sem]))


# ------------------------------------------------------------------ mistura e repetição
@pytest.mark.parametrize(
    "troca",
    [
        {"icp": VersaoDoIcp("icp-1", 2, True)},
        {"icp": VersaoDoIcp("icp-2", 1, True)},
        {"icp": ICP_SEM_OPCIONAL, "icp_opcional": None},
        {"qualificacao": VersaoDaQualificacao("politica-1", 2)},
        {"qualificacao": VersaoDaQualificacao("politica-2", 1)},
        {
            "icp": VersaoDoIcp("icp-1", 2, True),
            "estado": EstadoDaQualificacao.STALE,
        },
    ],
)
def test_issue_316_mistura_de_versoes_e_recusada(troca: dict[str, Any]) -> None:
    a = candidato("a")
    for nome in ("b", "a"):  # outra unidade e a mesma unidade
        b = candidato(nome, **troca)
        for entrada in ([a, b], [b, a]):
            recusa(
                CodigoDeRecusa.VERSAO_DIVERGENTE,
                lambda entrada=entrada: ranquear(POLITICA, entrada),  # type: ignore[misc]
            )


def test_issue_316_mesma_versao_em_todos_e_aceita() -> None:
    nova = VersaoDoIcp("icp-1", 2, True)
    resultado = ranquear(POLITICA, [candidato("a", icp=nova), candidato("b", icp=nova)])
    assert nomes(resultado) == ["a", "b"]
    assert resultado.icp == nova


def test_issue_316_mistura_de_workspace_e_recusada() -> None:
    fora = candidato(unidade=unidade("a", ws="ws-segredo"))
    recusa(CodigoDeRecusa.WORKSPACE_DIVERGENTE, lambda: ranquear(POLITICA, [fora]))
    recusa(
        CodigoDeRecusa.WORKSPACE_DIVERGENTE,
        lambda: ranquear(POLITICA, [candidato("a"), fora]),
    )


def test_issue_316_candidato_repetido_igual_conta_uma_vez() -> None:
    a = candidato("a", fit=valor("70", "c-1", "c-2"))
    igual = candidato("a", fit=valor("70.00", "c-2", "c-1"))
    assert ranquear(POLITICA, [a, igual]) == ranquear(POLITICA, [a])


@pytest.mark.parametrize(
    "troca",
    [
        {"fit": valor("71")},
        {"fit": None},
        {"estado": EstadoDaQualificacao.BLOCKED},
        {"cobertura": valor("80", "c-9")},
    ],
)
def test_issue_316_candidato_repetido_diferente_e_recusado(
    troca: dict[str, Any],
) -> None:
    a, b = candidato("a"), candidato("a", **troca)
    for entrada in ([a, b], [b, a]):
        recusa(
            CodigoDeRecusa.CANDIDATO_DIVERGENTE,
            lambda entrada=entrada: ranquear(POLITICA, entrada),  # type: ignore[misc]
        )


# ------------------------------------------------------------------ entrada vazia e inválida
def test_issue_316_sem_candidatos_o_resultado_e_vazio() -> None:
    resultado = ranquear(POLITICA, [])
    assert resultado == RankingResult(politica=POLITICA)
    assert (resultado.icp, resultado.qualificacao) == (None, None)
    assert (resultado.componentes, resultado.soma_dos_pesos) == ((), 0)


@pytest.mark.parametrize(
    ("politica", "candidatos"),
    [
        (None, []),
        (PESOS, []),
        (POLITICA, None),
        (POLITICA, "segredo"),
        (POLITICA, [None]),
        (POLITICA, [candidato("a"), {"unidade": "segredo"}]),
    ],
)
def test_issue_316_entrada_invalida_e_recusada_inteira(
    politica: Any, candidatos: Any
) -> None:
    recusa(CodigoDeRecusa.ENTRADA_INVALIDA, lambda: ranquear(politica, candidatos))


def test_issue_316_aceita_iteravel_de_uma_passada() -> None:
    lista = [candidato("b"), candidato("a")]
    assert ranquear(POLITICA, iter(lista)) == ranquear(POLITICA, lista)


def test_issue_316_valor_no_limite_da_escala_e_aceito() -> None:
    assert ValorDoComponente(Decimal("100.0000")).valor == 100
    assert str(ValorDoComponente(Decimal("-0")).valor) == "0.0000"
