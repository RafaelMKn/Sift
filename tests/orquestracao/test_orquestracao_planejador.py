"""Gancho do planejador semântico: lista enumerada, validação e fallback determinístico (#203)."""

from dataclasses import replace
from enum import StrEnum

import pytest
from orquestracao_sinteticas import (
    CNPJ,
    LIMITE_FOLGADO,
    OUTRO_SITE,
    SITE,
    PoliticaSintetica,
    consulta_rfb,
    leitor_site,
    montar,
)
from planejador_sinteticas import (
    EV_OUTRO,
    EV_SITE,
    OBJETIVO_PERFIL,
    EstimadorPorRecurso,
    PlanejadorFalso,
    Regra,
    cenario,
    consulta_rfb_com_evidencias,
    escolher,
    leitor_que_acha_o_perfil,
    proposta_para,
    sem_planejamento,
)

from raio_x.orquestracao import (
    BudgetLedger,
    Candidata,
    Dimensoes,
    Lacuna,
    MotivoDeParada,
    MotivoDoFallback,
    OrigemDaEscolha,
    OrquestracaoInvalida,
    Planejamento,
    Proposta,
)
from raio_x.orquestracao.planejamento import RegistroDePistas, validar
from raio_x.pistas import Action, Clue, Decisao, Node

LER_SITE = "ler_site"
LER_OUTRO = Action(LER_SITE, OUTRO_SITE, "completo", "leitor_site")
LER_PRIMEIRO = Action(LER_SITE, SITE, "completo", "leitor_site")
CONSULTAR = Action("consultar_cnpj", CNPJ, "completo", "consulta_rfb")
FORA_DA_LISTA = Node("dominio", "example.org")


def nunca(*_: object) -> None:
    return None


# ---------------------------------------------------------------- sem IA
def test_sem_planejador_o_retrato_e_o_da_parte_1_e_nao_ha_planejamento() -> None:
    retrato = cenario().executar([CNPJ])
    assert retrato.planejamento == ()
    assert retrato.acoes_executadas == (CONSULTAR, LER_PRIMEIRO, LER_OUTRO)
    assert retrato.motivo is MotivoDeParada.META_ATINGIDA


def test_planejador_sem_proposta_da_o_mesmo_retrato_que_o_fallback() -> None:
    sem = cenario().executar([CNPJ])
    planejador = PlanejadorFalso(nunca)
    com = cenario(planejador=planejador).executar([CNPJ])
    assert sem_planejamento(com) == sem
    assert com.planejamento == (
        Planejamento(0, OrigemDaEscolha.FALLBACK, MotivoDoFallback.SEM_PROPOSTA),
        Planejamento(1, OrigemDaEscolha.FALLBACK, MotivoDoFallback.SEM_PROPOSTA),
        Planejamento(2, OrigemDaEscolha.FALLBACK, MotivoDoFallback.SEM_PROPOSTA),
    )
    assert len(planejador.chamadas) == 3


class ErroComTextoDaIA(RuntimeError):
    pass


TEXTO_DA_IA = "TEXTO_LIVRE_DO_PLANEJADOR_SINTETICO"


def levantar(erro: BaseException) -> Regra:
    def regra(*_: object) -> None:
        raise erro

    return regra


@pytest.mark.parametrize(
    ("erro", "motivo"),
    [
        (TimeoutError(TEXTO_DA_IA), MotivoDoFallback.TEMPO_ESGOTADO),
        (ErroComTextoDaIA(TEXTO_DA_IA), MotivoDoFallback.ERRO_DO_PLANEJADOR),
        (ValueError(TEXTO_DA_IA), MotivoDoFallback.ERRO_DO_PLANEJADOR),
    ],
    ids=["tempo", "excecao", "valor"],
)
def test_planejador_que_falha_da_o_mesmo_resultado_que_o_fallback(
    erro: BaseException, motivo: MotivoDoFallback
) -> None:
    sem = cenario().executar([CNPJ])
    com = cenario(planejador=PlanejadorFalso(levantar(erro))).executar([CNPJ])
    assert sem_planejamento(com) == sem
    assert {p.motivo for p in com.planejamento} == {motivo}
    assert {p.origem for p in com.planejamento} == {OrigemDaEscolha.FALLBACK}
    assert TEXTO_DA_IA not in repr(com)


# ---------------------------------------------------------------- proposta válida
def test_proposta_valida_da_2a_candidata_e_executada_e_registrada() -> None:
    planejador = PlanejadorFalso(escolher(1))
    retrato = cenario(planejador=planejador).executar([CNPJ])

    # Sem planejador, a ordem padrão leria o primeiro site antes (3 passos).
    assert retrato.acoes_executadas == (CONSULTAR, LER_OUTRO)
    assert retrato.motivo is MotivoDeParada.META_ATINGIDA
    candidatas = planejador.chamadas[1][0]
    assert [c.acao for c in candidatas] == [LER_PRIMEIRO, LER_OUTRO]
    escolhida = candidatas[1]
    assert escolhida.pista.recurso == OUTRO_SITE
    assert escolhida.pista.aresta is not None
    assert escolhida.pista.aresta.de == CNPJ
    assert escolhida.evidencias == (EV_OUTRO,)
    assert candidatas[0].evidencias == (EV_SITE,)
    assert retrato.planejamento == (
        Planejamento(0, OrigemDaEscolha.FALLBACK, MotivoDoFallback.SEM_PROPOSTA),
        Planejamento(
            1,
            OrigemDaEscolha.PLANEJADOR,
            proposta=Proposta(
                LER_OUTRO.chave,
                escolhida.pista,
                ("perfil_plataforma",),
                (EV_OUTRO,),
            ),
        ),
    )
    assert retrato.passos[1].acao == LER_OUTRO


def test_as_candidatas_vem_na_ordem_da_parte_1_com_lacunas_e_conhecidos() -> None:
    planejador = PlanejadorFalso(nunca)
    retrato = cenario(planejador=planejador).executar([CNPJ])
    (primeira, lacunas, conhecidos) = planejador.chamadas[0]
    assert [c.acao for c in primeira] == [CONSULTAR]
    assert primeira[0].pista == Clue(CNPJ, "completo")
    assert primeira[0].pista.semente
    assert primeira[0].evidencias == ()
    assert [lacuna.campo for lacuna in lacunas] == ["perfil_plataforma"]
    assert conhecidos == frozenset({"cnpj"})
    ordem = [p.acao for p in retrato.passos]
    assert ordem == [CONSULTAR, LER_PRIMEIRO, LER_OUTRO]


def test_proposta_valida_vale_tambem_na_semente() -> None:
    retrato = cenario(planejador=PlanejadorFalso(escolher(0))).executar([CNPJ])
    assert {p.origem for p in retrato.planejamento} == {OrigemDaEscolha.PLANEJADOR}
    assert retrato.acoes_executadas == (CONSULTAR, LER_PRIMEIRO, LER_OUTRO)
    semente = retrato.planejamento[0].proposta
    assert semente is not None
    assert semente.evidencias == ()


# ---------------------------------------------------------------- a IA não executa ação livre
def chave_fora(c: tuple[Candidata, ...], lac: tuple[Lacuna, ...]) -> Proposta:
    acao = Action(LER_SITE, FORA_DA_LISTA, "completo", "leitor_site")
    return Proposta(acao.chave, Clue(FORA_DA_LISTA, "completo"), ("perfil_plataforma",))


def pista_de_outra(c: tuple[Candidata, ...], lac: tuple[Lacuna, ...]) -> Proposta:
    return replace(proposta_para(c[1], lac), pista=c[0].pista, evidencias=())


def campos_fora(c: tuple[Candidata, ...], lac: tuple[Lacuna, ...]) -> Proposta:
    return replace(proposta_para(c[1], lac), campos=("cnpj",))


def evidencia_de_outra(c: tuple[Candidata, ...], lac: tuple[Lacuna, ...]) -> Proposta:
    return replace(proposta_para(c[1], lac), evidencias=(EV_SITE,))


def no_2o_passo(montar_proposta: object) -> Regra:
    """Propõe só quando há duas candidatas (o passo dos sites); antes, nada."""

    def regra(
        candidatas: tuple[Candidata, ...],
        lacunas: tuple[Lacuna, ...],
        conhecidos: frozenset[str],
    ) -> object:
        if len(candidatas) < 2:
            return None
        return montar_proposta(candidatas, lacunas)  # type: ignore[operator]

    return regra


@pytest.mark.parametrize(
    ("montar_proposta", "motivo"),
    [
        (chave_fora, MotivoDoFallback.CHAVE_FORA_DA_LISTA),
        (pista_de_outra, MotivoDoFallback.PISTA_NAO_E_A_ORIGEM),
        (campos_fora, MotivoDoFallback.CAMPOS_FORA_DAS_LACUNAS),
        (evidencia_de_outra, MotivoDoFallback.EVIDENCIA_FORA_DA_PISTA),
    ],
    ids=["chave", "pista", "campos", "evidencia"],
)
def test_proposta_invalida_nao_executa_nada_fora_e_cai_no_fallback(
    montar_proposta: object, motivo: MotivoDoFallback
) -> None:
    sem = cenario().executar([CNPJ])
    com = cenario(planejador=PlanejadorFalso(no_2o_passo(montar_proposta))).executar(
        [CNPJ]
    )
    assert sem_planejamento(com) == sem
    assert com.acoes_executadas == (CONSULTAR, LER_PRIMEIRO, LER_OUTRO)
    assert FORA_DA_LISTA not in com.roteamento.nos
    assert com.planejamento[1] == Planejamento(1, OrigemDaEscolha.FALLBACK, motivo)
    assert com.planejamento[1].proposta is None


def test_proposta_acima_do_orcamento_cai_no_fallback() -> None:
    # O segundo site não cabe no orçamento de bytes; o primeiro cabe.
    extras: dict[str, object] = {
        "estimador": EstimadorPorRecurso([OUTRO_SITE], 10_000),
        "orcamento": BudgetLedger(replace(LIMITE_FOLGADO, bytes=1_000)),
    }
    sem = cenario(**extras).executar([CNPJ])
    extras["orcamento"] = BudgetLedger(replace(LIMITE_FOLGADO, bytes=1_000))
    com = cenario(planejador=PlanejadorFalso(escolher(1)), **extras).executar([CNPJ])
    assert sem_planejamento(com) == sem
    assert LER_OUTRO not in com.acoes_executadas
    assert com.planejamento[1] == Planejamento(
        1, OrigemDaEscolha.FALLBACK, MotivoDoFallback.ACIMA_DO_ORCAMENTO
    )
    # Nada ficou reservado pela tentativa recusada.
    assert com.gasto == Dimensoes(acoes=2)


def test_nenhuma_candidata_cabe_registra_o_passo_que_nao_aconteceu() -> None:
    orcamento = BudgetLedger(replace(LIMITE_FOLGADO, acoes=1))
    retrato = cenario(
        planejador=PlanejadorFalso(escolher(0)), orcamento=orcamento
    ).executar([CNPJ])
    assert retrato.motivo is MotivoDeParada.ORCAMENTO_ESGOTADO
    assert len(retrato.passos) == 1
    assert retrato.planejamento[-1] == Planejamento(
        1, OrigemDaEscolha.FALLBACK, MotivoDoFallback.ACIMA_DO_ORCAMENTO
    )


# ---------------------------------------------------------------- forma da proposta (L-012)
class CampoEnum(StrEnum):
    PERFIL = "perfil_plataforma"


class ChaveQueQuebra:
    def __eq__(self, outro: object) -> bool:
        raise RuntimeError(TEXTO_DA_IA)

    __hash__ = None  # type: ignore[assignment]


@pytest.mark.parametrize(
    "montar_proposta",
    [
        lambda c, lac: {"chave": c[1].chave},
        lambda c, lac: replace(proposta_para(c[1], lac), campos="perfil_plataforma"),
        lambda c, lac: replace(proposta_para(c[1], lac), campos=()),
        lambda c, lac: replace(proposta_para(c[1], lac), campos=(CampoEnum.PERFIL,)),
        lambda c, lac: replace(proposta_para(c[1], lac), campos=(1,)),
        lambda c, lac: replace(proposta_para(c[1], lac), evidencias=None),
        lambda c, lac: replace(proposta_para(c[1], lac), evidencias=b"ev"),
        lambda c, lac: replace(proposta_para(c[1], lac), pista=c[1].acao.recurso),
        lambda c, lac: replace(proposta_para(c[1], lac), chave=ChaveQueQuebra()),
    ],
    ids=[
        "nao_e_proposta",
        "campos_texto",
        "campos_vazios",
        "campo_strenum",
        "campo_numero",
        "evidencias_none",
        "evidencias_bytes",
        "pista_nao_e_clue",
        "chave_quebra_comparacao",
    ],
)
def test_proposta_com_forma_errada_e_recusada_antes_de_executar(
    montar_proposta: object,
) -> None:
    sem = cenario().executar([CNPJ])
    com = cenario(planejador=PlanejadorFalso(no_2o_passo(montar_proposta))).executar(
        [CNPJ]
    )
    assert sem_planejamento(com) == sem
    assert com.planejamento[1] == Planejamento(
        1, OrigemDaEscolha.FALLBACK, MotivoDoFallback.PROPOSTA_INVALIDA
    )
    assert TEXTO_DA_IA not in repr(com)


def test_validar_normaliza_campos_e_evidencias_com_os_dados_da_candidata() -> None:
    planejador = PlanejadorFalso(nunca)
    cenario(planejador=planejador).executar([CNPJ])
    candidatas, lacunas, _ = planejador.chamadas[1]
    proposta = Proposta(
        candidatas[1].chave,
        candidatas[1].pista,
        ["perfil_plataforma", "perfil_plataforma"],
        frozenset({EV_OUTRO}),
    )
    validada = validar(proposta, candidatas, lacunas)
    assert not isinstance(validada, MotivoDoFallback)
    candidata, normalizada = validada
    assert candidata is candidatas[1]
    assert normalizada == Proposta(
        candidatas[1].chave, candidatas[1].pista, ("perfil_plataforma",), (EV_OUTRO,)
    )


# ---------------------------------------------------------------- pista de origem
def test_registro_de_pistas_repassa_a_decisao_e_guarda_a_primeira_aprovada() -> None:
    politica = PoliticaSintetica(negar={"Dados abertos RFB/CNPJ"})
    registro = RegistroDePistas(politica)
    manifesto = consulta_rfb().manifesto
    acao = Action("consultar_cnpj", CNPJ, "completo", manifesto.nome)
    negada = registro.avaliar(acao, manifesto, Clue(CNPJ, "completo"))
    assert negada == Decisao(False, "fonte negada: Dados abertos RFB/CNPJ")
    assert registro.origem(acao.chave) is None

    registro = RegistroDePistas(PoliticaSintetica())
    primeira, segunda = Clue(CNPJ, "completo"), Clue(CNPJ, "outro")
    assert registro.avaliar(acao, manifesto, primeira) == Decisao(True)
    registro.avaliar(acao, manifesto, segunda)
    assert registro.origem(acao.chave) == primeira


def test_politica_que_nega_continua_negando_com_planejador() -> None:
    politica = PoliticaSintetica(negar={"Sites das empresas (HTTPX + lxml, Extruct)"})
    sem = cenario(politica=politica).executar([CNPJ])
    com = cenario(politica=politica, planejador=PlanejadorFalso(escolher(0))).executar(
        [CNPJ]
    )
    assert sem_planejamento(com).roteamento.descartes == sem.roteamento.descartes
    assert com.acoes_executadas == (CONSULTAR,)


def test_action_pendente_sem_pista_registrada_falha_alto() -> None:
    orquestrador = montar([leitor_site()], planejador=PlanejadorFalso(nunca))
    # Simula uma Action que não passou pela política: o orquestrador falha alto.
    orquestrador._planejador = (  # noqa: SLF001
        PlanejadorFalso(nunca),
        RegistroDePistas(PoliticaSintetica()),
    )
    with pytest.raises(OrquestracaoInvalida, match="sem pista de origem"):
        orquestrador.executar([SITE])


# ---------------------------------------------------------------- cancelamento na consulta (L-109)
def cancelar_na_consulta(regra: Regra, sinal: dict[str, bool], numero: int) -> Regra:
    """Aciona o sinal dentro da consulta `numero` (0 = semente) e devolve o que a regra devolve."""
    consultas = {"n": 0}

    def com_cancelamento(
        candidatas: tuple[Candidata, ...],
        lacunas: tuple[Lacuna, ...],
        conhecidos: frozenset[str],
    ) -> object:
        if consultas["n"] == numero:
            sinal["cancelada"] = True
        consultas["n"] += 1
        return regra(candidatas, lacunas, conhecidos)

    return com_cancelamento


@pytest.mark.parametrize("passo", [0, 1], ids=["na_semente", "no_2o_passo"])
@pytest.mark.parametrize(
    "regra",
    [
        escolher(0),
        nunca,
        levantar(TimeoutError(TEXTO_DA_IA)),
        levantar(ErroComTextoDaIA(TEXTO_DA_IA)),
        lambda c, lac, _: replace(proposta_para(c[0], lac), campos=()),
    ],
    ids=["proposta_valida", "sem_proposta", "tempo", "erro", "proposta_invalida"],
)
def test_issue_203_cancelamento_durante_a_consulta_nao_executa_nem_reserva(
    regra: Regra, passo: int
) -> None:
    sinal = {"cancelada": False}
    rfb, leitor = consulta_rfb_com_evidencias(), leitor_que_acha_o_perfil()
    orcamento = BudgetLedger(LIMITE_FOLGADO)
    planejador = PlanejadorFalso(cancelar_na_consulta(regra, sinal, passo))
    retrato = montar(
        [rfb, leitor],
        objetivo=OBJETIVO_PERFIL,
        orcamento=orcamento,
        planejador=planejador,
        cancelada=lambda: sinal["cancelada"],
    ).executar([CNPJ])

    assert retrato.motivo is MotivoDeParada.CANCELADA
    assert not retrato.reprovado
    # A consulta aconteceu, mas nenhuma Action começou depois dela.
    assert len(planejador.chamadas) == passo + 1
    assert len(retrato.passos) == passo
    assert len(rfb.chamadas) == passo
    assert leitor.chamadas == []
    # Nada reservado nem gasto pela escolha cancelada.
    assert orcamento.reservado == Dimensoes()
    assert orcamento.confirmado == Dimensoes(acoes=passo)
    assert retrato.gasto == Dimensoes(acoes=passo)
    # A Action escolhida continua pendente e o passo que não aconteceu fica registrado.
    pendentes = {CONSULTAR} if passo == 0 else {LER_PRIMEIRO, LER_OUTRO}
    assert set(retrato.nao_executadas) == pendentes
    assert retrato.planejamento[-1] == Planejamento(
        passo, OrigemDaEscolha.FALLBACK, MotivoDoFallback.CANCELADA_NA_CONSULTA
    )
    assert TEXTO_DA_IA not in repr(retrato)


def test_cancelamento_antes_da_consulta_nao_consulta_o_planejador() -> None:
    planejador = PlanejadorFalso(escolher(0))
    retrato = cenario(planejador=planejador, cancelada=lambda: True).executar([CNPJ])
    assert retrato.motivo is MotivoDeParada.CANCELADA
    assert planejador.chamadas == []
    assert retrato.passos == ()
    assert retrato.gasto == Dimensoes()
    assert retrato.planejamento == ()
