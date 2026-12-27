"""#518: entrada numérica muito longa não derruba a leitura; o que não se lê sai oculto.

Só dado sintético.
"""

import sys
from urllib.parse import quote

import pytest
from exportacao_suporte import WS_A
from test_exportacao_endereco import _membro, _motivos, _semear

from raio_x.exportar import MotivoDoCampo
from raio_x.exportar.endereco import parece_endereco

_LIMITE = sys.get_int_max_str_digits()


def _entrada(algarismos: str) -> str:
    return f"Loja &#{algarismos}; modelo"


_LONGA = _entrada("1" * (_LIMITE + 1))
_MODOS = pytest.mark.parametrize(
    "nome_de_empresa", [False, True], ids=["texto", "nome"]
)


@_MODOS
@pytest.mark.parametrize(
    "texto",
    [
        _LONGA,
        _entrada("0" * _LIMITE + "65"),
        quote(_LONGA),
        quote(quote(_LONGA), safe=""),
        _entrada("1" * (_LIMITE * 50)),
    ],
    ids=["longa-1", "longa-2", "longa-3", "longa-4", "muito-longa"],
)
def test_issue_518_entrada_numerica_longa_conta_como_suspeita(texto, nome_de_empresa):
    assert parece_endereco(texto, nome_de_empresa=nome_de_empresa)


@_MODOS
@pytest.mark.parametrize(
    "texto",
    [
        _entrada("1" * _LIMITE),
        _entrada("0" * (_LIMITE - 2) + "65"),
        _entrada("65"),
        "Atende 1500 clientes desde 2015.",
        "Protocolo " + "1" * (_LIMITE + 1),
    ],
    ids=["limite-1", "limite-2", "curta", "frase", "numero-em-texto"],
)
def test_issue_518_texto_que_se_le_continua_saindo(texto, nome_de_empresa):
    assert not parece_endereco(texto, nome_de_empresa=nome_de_empresa)


@pytest.mark.integracao
def test_issue_518_entrada_numerica_longa_no_texto_livre_esvazia_a_celula(banco):
    alvo = _semear(banco, _LONGA, unidade=False)

    entrega, membro = _membro(banco, alvo)

    assert _LONGA not in entrega.arquivo
    assert _motivos(membro, "hipotese") == [MotivoDoCampo.CONTATO_NO_TEXTO]


@pytest.mark.integracao
def test_issue_518_entrada_numerica_longa_no_nome_esvazia_a_celula(banco):
    banco.semear(WS_A, "lead", razao=_LONGA)

    entrega, membro = _membro(banco, banco.alvo(WS_A, "lead"))

    assert _LONGA not in entrega.arquivo
    assert _motivos(membro, "nome") == [MotivoDoCampo.CONTATO_NO_TEXTO]
