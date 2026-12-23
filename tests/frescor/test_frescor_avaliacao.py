"""Avaliação de frescor: limite, fusos e instantes recusados (#269)."""

from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from raio_x.frescor import FrescorRecusado, PoliticaFrescor, Situacao

POLITICA = PoliticaFrescor("t1", {"contato": 14}, {}, 7)
COLETA = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
LIMITE = COLETA + timedelta(days=14)
UM_MICRO = timedelta(microseconds=1)


def avaliar(coletado_em: Any, agora: Any, campo: str = "contato") -> Any:
    return POLITICA.avaliar(campo, "site", coletado_em=coletado_em, agora=agora)


@pytest.mark.parametrize(
    ("agora", "situacao"),
    [
        (COLETA, Situacao.VALIDO),
        (LIMITE - UM_MICRO, Situacao.VALIDO),
        (LIMITE, Situacao.VALIDO),
        (LIMITE + UM_MICRO, Situacao.VENCIDO),
    ],
)
def test_no_limite_exato_vale_e_um_microssegundo_depois_vence(
    agora: datetime, situacao: Situacao
) -> None:
    resultado = avaliar(COLETA, agora)
    assert resultado.situacao is situacao
    assert resultado.vence_em == LIMITE
    assert resultado.prazo == POLITICA.prazo("contato", "site")
    assert resultado.politica == POLITICA.hash


def test_campo_sem_regra_vence_pelo_padrao_e_o_resultado_diz() -> None:
    resultado = avaliar(COLETA, COLETA + timedelta(days=7) + UM_MICRO, "outro")
    assert resultado.situacao is Situacao.VENCIDO
    assert resultado.prazo.regra == "padrao"


@pytest.mark.parametrize("agora_utc", [LIMITE, LIMITE + UM_MICRO])
def test_mesmo_instante_em_fusos_diferentes_da_o_mesmo_resultado(
    agora_utc: datetime,
) -> None:
    fusos = [
        UTC,
        timezone(timedelta(hours=-3)),
        timezone(timedelta(hours=14)),
        ZoneInfo("America/New_York"),
    ]
    resultados = {
        avaliar(COLETA.astimezone(a), agora_utc.astimezone(b))
        for a in fusos
        for b in fusos
    }
    assert len(resultados) == 1
    assert resultados.pop().vence_em.utcoffset() == timedelta(0)


def test_horario_de_verao_no_mesmo_fuso_nao_desloca_o_limite() -> None:
    # Com o mesmo tzinfo nos dois lados, o Python subtrai o relógio de parede.
    fuso = ZoneInfo("America/New_York")
    limite = LIMITE.astimezone(fuso)
    assert limite.utcoffset() != COLETA.astimezone(fuso).utcoffset()
    assert avaliar(COLETA.astimezone(fuso), limite).situacao is Situacao.VALIDO
    depois = (LIMITE + UM_MICRO).astimezone(fuso)
    assert avaliar(COLETA.astimezone(fuso), depois).situacao is Situacao.VENCIDO


INGENUO = datetime(2026, 3, 1, 12, 0)


@pytest.mark.parametrize(
    ("coletado_em", "agora", "codigo"),
    [
        (COLETA + UM_MICRO, COLETA, "coleta_no_futuro"),
        (COLETA + timedelta(days=400), COLETA, "coleta_no_futuro"),
        (INGENUO, COLETA, "instante_sem_fuso"),
        (COLETA, INGENUO, "instante_sem_fuso"),
        (None, COLETA, "instante_invalido"),
        (COLETA, None, "instante_invalido"),
        ("2026-03-01T12:00:00+00:00", COLETA, "instante_invalido"),
        (date(2026, 3, 1), COLETA, "instante_invalido"),
        (
            datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=1))),
            COLETA,
            "instante_fora_do_intervalo",
        ),
        (
            datetime(9999, 12, 31, tzinfo=UTC),
            datetime(9999, 12, 31, tzinfo=UTC),
            "instante_fora_do_intervalo",
        ),
    ],
)
def test_instante_recusado_com_codigo_fixo(
    coletado_em: Any, agora: Any, codigo: str
) -> None:
    with pytest.raises(FrescorRecusado) as erro:
        avaliar(coletado_em, agora)
    assert erro.value.codigo == codigo
    assert "2026" not in str(erro.value) and "9999" not in str(erro.value)
