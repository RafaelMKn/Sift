"""Contrato de reputação da #54. Todos os agregados são inventados."""

import ast
from dataclasses import asdict
from datetime import date, datetime
from itertools import permutations
from pathlib import Path

import pytest

from catalogo_sintetico import cnpj_sintetico
from raio_x.discovery.erros import FonteNaoAutorizada
from raio_x.discovery.fontes import exigir_autorizadas
from raio_x.reputacao import ReputacaoInvalida, amostras_sinteticas, reputacao_beta

MATRIZ = cnpj_sintetico(54)
FILIAL = "90000054000220"  # Mesmo contador, ordem 0002 e dígitos recalculados.
INICIO = date(2026, 1, 1)
FIM = date(2026, 1, 31)
DATA = date(2026, 2, 1)
MARCA = "trecho-sintetico-recusado"


def amostra(**alteracoes):
    return {
        "cnpj": MATRIZ,
        "fonte": "sintetica_a",
        "data_fonte": DATA,
        "inicio": INICIO,
        "fim": FIM,
        "escala": "1-5",
        "nota": 3.5,
        "contagem": 12,
        "temas": ("prazo", "atendimento"),
    } | alteracoes


def test_amostra_e_limites_da_evidencia():
    (saida,) = amostras_sinteticas([amostra()])
    assert asdict(saida) == amostra() | {
        "atribuicao": "Fonte sintética A",
        "retencao": "sem_persistencia",
        "natureza": "relato_de_terceiros",
        "oportunidade": "hipótese",
    }


def test_unidades_fontes_periodos_e_escalas_em_todas_as_ordens():
    entradas = [
        amostra(),
        amostra(cnpj=FILIAL, nota=2),
        amostra(fonte="sintetica_b", nota=4),
        amostra(inicio=FIM, nota=1),
        amostra(fim=INICIO, nota=5),
        amostra(escala="0-10", nota=8),
    ]
    assert FILIAL[:8] == MATRIZ[:8] and FILIAL != MATRIZ
    for ordem in permutations(entradas):
        saidas = amostras_sinteticas(list(ordem))
        for entrada, saida in zip(ordem, saidas, strict=True):
            assert {k: getattr(saida, k) for k in entrada} == entrada
            assert saida.atribuicao == (
                "Fonte sintética B"
                if entrada["fonte"] == "sintetica_b"
                else "Fonte sintética A"
            )


def test_repeticao_nao_soma_nem_muda_entrada():
    item = amostra(cnpj="90.000 054/0001-40")
    a, b = amostras_sinteticas([item, item])
    assert a == b == amostras_sinteticas([amostra()])[0]
    assert a.contagem == 12
    assert item["cnpj"] == "90.000 054/0001-40"


@pytest.mark.parametrize(
    "cnpj",
    [
        None,
        "",
        MATRIZ[:8],
        "0" * 11,
        "1" * 14,
        MATRIZ[:-1] + "1",
        MATRIZ + FILIAL,
        MARCA,
    ],
)
def test_cnpj_invalido_em_ambos_os_caminhos(cnpj):
    with pytest.raises(ReputacaoInvalida, match="^cnpj_invalido$"):
        reputacao_beta(cnpj)
    with pytest.raises(ReputacaoInvalida, match="^cnpj_invalido$"):
        amostras_sinteticas([amostra(cnpj=cnpj)])


@pytest.mark.parametrize(
    "campo",
    [
        *amostra(),
        "autor",
        "telefone",
        "email",
        "comentario",
        "avaliacoes",
        "atribuicao",
        "retencao",
        "oportunidade",
        "natureza",
        MARCA,
    ],
)
def test_recusa_sem_eco_nem_resultado_parcial(campo, caplog, capsys):
    anterior = amostra()
    valor = (MARCA,) if campo == "temas" else MARCA
    with pytest.raises(ReputacaoInvalida) as erro:
        amostras_sinteticas([anterior, amostra(**{campo: valor})])
    assert MARCA not in repr(erro.value)
    assert erro.value.__context__ is None
    assert not caplog.records and capsys.readouterr() == ("", "")
    assert anterior == amostra()


@pytest.mark.parametrize("campo", amostra())
def test_campo_obrigatorio(campo):
    item = amostra()
    del item[campo]
    with pytest.raises(ReputacaoInvalida, match="^campos_invalidos$"):
        amostras_sinteticas([item])


@pytest.mark.parametrize("lote", [None, [], {}, [None], [amostra()] * 101])
def test_lote_invalido(lote):
    with pytest.raises(ReputacaoInvalida, match="^lote_invalido$"):
        amostras_sinteticas(lote)


@pytest.mark.parametrize(
    ("campo", "valores", "codigo"),
    [
        ("contagem", (True, 1, 0, -1, 2.0, 1_000_001), "contagem_invalida"),
        (
            "nota",
            (True, False, 0.99, 5.01, "3", float("nan"), float("inf"), -(10**500)),
            "nota_invalida",
        ),
        ("escala", (None, [], "0-5"), "escala_invalida"),
        ("inicio", (DATA, None, datetime(2026, 1, 1)), "periodo_invalido"),
        ("fim", (date(2025, 12, 31), "2026-01-31"), "periodo_invalido"),
        ("data_fonte", (INICIO, None), "periodo_invalido"),
        (
            "temas",
            ("prazo", ["prazo"], ("prazo", "prazo"), ([],), ("outro",)),
            "temas_invalidos",
        ),
    ],
)
def test_fora_do_contrato(campo, valores, codigo):
    for valor in valores:
        with pytest.raises(ReputacaoInvalida, match=f"^{codigo}$"):
            amostras_sinteticas([amostra(**{campo: valor})])


@pytest.mark.parametrize(
    ("escala", "nota"), [("1-5", 1), ("1-5", 5), ("0-10", 0), ("0-10", 10)]
)
def test_limites_inclusivos(escala, nota):
    itens = [
        amostra(
            escala=escala, nota=nota, contagem=n, inicio=FIM, data_fonte=FIM, temas=()
        )
        for n in (2, 1_000_000)
    ]
    saidas = amostras_sinteticas(itens * 50)
    assert len(saidas) == 100
    assert all(s.nota == nota and s.temas == () for s in saidas)
    assert [s.contagem for s in saidas] == [2, 1_000_000] * 50


@pytest.mark.parametrize(
    "fonte",
    [
        "cnes",
        "reclame_aqui",
        "google_maps",
        "consumidor_gov_br",
        "diretorio",
        "trustpilot",
        "foursquare",
    ],
)
def test_fonte_sem_autorizacao_nao_produz_nota(fonte):
    with pytest.raises(FonteNaoAutorizada):
        exigir_autorizadas((fonte,))
    with pytest.raises(ReputacaoInvalida, match="^fonte_invalida$"):
        amostras_sinteticas([amostra(fonte=fonte)])


def test_beta_indisponivel_antes_e_depois_da_simulacao():
    for unidade in (MATRIZ, FILIAL):
        antes = reputacao_beta(unidade)
        amostras_sinteticas([amostra(cnpj=unidade)])
        assert antes == reputacao_beta(unidade)
        assert asdict(antes) == {
            "cnpj": unidade,
            "status": "indisponível",
            "nota": None,
            "contagem": None,
        }


def test_sem_ativacao_na_producao():
    pacote = Path(__file__).resolve().parents[1] / "src" / "raio_x"
    for arquivo in pacote.rglob("*.py"):
        texto = arquivo.read_text(encoding="utf-8")
        if arquivo == pacote / "reputacao.py" or "reputacao" not in texto:
            continue
        for no in ast.walk(ast.parse(texto)):
            if isinstance(no, ast.ImportFrom):
                assert "reputacao" not in (no.module or "").split("."), arquivo
            if isinstance(no, (ast.Import, ast.ImportFrom)):
                assert all(
                    "reputacao" not in alias.name.split(".") for alias in no.names
                ), arquivo
            if isinstance(no, ast.Constant):
                assert no.value != "raio_x.reputacao", arquivo
