"""De que unidade o site e o trecho falam (#356, parte A da #321).

Todos os CNPJs são sintéticos: contador com dígitos verificadores calculados (L-001).
"""

import ast
from pathlib import Path

import pytest
from catalogo_sintetico import _digito, cnpj_sintetico

from raio_x.empresas import normalizar_cnpj
from raio_x.erros import ErroSift
from raio_x.evidencias import (
    EvidenciaInvalida,
    SituacaoDoSite,
    cita_so_a_unidade,
    situacao_do_site,
)

pytestmark = pytest.mark.contrato

MODULO = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "raio_x"
    / "evidencias"
    / "atribuicao.py"
)
TEL = "(11) 5555-0101"


def _unidade(n: int, ordem: int) -> str:
    """Unidade `ordem` da empresa sintética `n`, com os dois dígitos verificadores."""
    corpo = f"{cnpj_sintetico(n)[:8]}{ordem:04d}"
    corpo += _digito(corpo)
    return corpo + _digito(corpo)


def _mascara(cnpj: str, formato: str = "{}.{}.{}/{}-{}") -> str:
    return formato.format(cnpj[:2], cnpj[2:5], cnpj[5:8], cnpj[8:12], cnpj[12:])


def _digito_errado(cnpj: str) -> str:
    return cnpj[:-1] + str((int(cnpj[-1]) + 1) % 10)


MATRIZ = _unidade(1, 1)
FILIAL = _unidade(1, 2)
OUTRA_FILIAL = _unidade(1, 3)
OUTRA_EMPRESA = _unidade(2, 1)
TERCEIRA_EMPRESA = _unidade(3, 1)
RAIZ = MATRIZ[:8]
RAIZ_COM_MASCARA = f"{RAIZ[:2]}.{RAIZ[2:5]}.{RAIZ[5:]}"
ALFANUMERICO = "12ABC34501DE35"
LARGURA_TOTAL = str.maketrans("0123456789", "０１２３４５６７８９")


# ------------------------------------------------------------------- situacao_do_site
@pytest.mark.parametrize(
    ("no_site", "alvo", "esperada"),
    [
        # Só o CNPJ do alvo. Oposto: o mesmo site, visto por outra empresa.
        ([MATRIZ], MATRIZ, "confirmada"),
        ([MATRIZ], OUTRA_EMPRESA, "divergente"),
        # Nenhum CNPJ. Oposto: um CNPJ basta para deixar de ser `sem_cnpj`.
        ([], MATRIZ, "sem_cnpj"),
        ([OUTRA_EMPRESA], MATRIZ, "divergente"),
        # O do alvo e outros, da mesma empresa ou não. Oposto: sem os outros.
        ([MATRIZ, FILIAL], FILIAL, "varias_unidades"),
        ([MATRIZ, OUTRA_EMPRESA], MATRIZ, "varias_unidades"),
        ([FILIAL], FILIAL, "confirmada"),
        # Sem o do alvo, com outra unidade da mesma raiz. Oposto: só outra raiz.
        ([MATRIZ], FILIAL, "varias_unidades"),
        ([MATRIZ, OUTRA_FILIAL], FILIAL, "varias_unidades"),
        ([OUTRA_EMPRESA], FILIAL, "divergente"),
        # A mesma raiz junto de outra empresa. Oposto: duas empresas, nenhuma a do alvo.
        ([MATRIZ, OUTRA_EMPRESA], FILIAL, "varias_unidades"),
        ([TERCEIRA_EMPRESA, OUTRA_EMPRESA], FILIAL, "divergente"),
        # Alvo sem CNPJ: nunca `confirmada`. Oposto: o mesmo site, com o CNPJ do alvo.
        ([], None, "sem_cnpj"),
        ([MATRIZ], None, "divergente"),
        ([MATRIZ, FILIAL], None, "divergente"),
    ],
)
def test_situacao_do_site(no_site, alvo, esperada):
    situacao = situacao_do_site(no_site, alvo)
    assert situacao is SituacaoDoSite(esperada)
    assert situacao_do_site(list(reversed(no_site)), alvo) is situacao


def test_as_situacoes_sao_as_quatro_do_contrato():
    assert [s.value for s in SituacaoDoSite] == [
        "confirmada",
        "sem_cnpj",
        "varias_unidades",
        "divergente",
    ]


@pytest.mark.parametrize("colecao", [list, tuple, set, frozenset])
def test_o_mesmo_cnpj_repetido_e_com_mascara_conta_uma_vez(colecao):
    no_site = colecao([MATRIZ, _mascara(MATRIZ), MATRIZ])
    assert situacao_do_site(no_site, _mascara(MATRIZ)) is SituacaoDoSite.CONFIRMADA
    assert situacao_do_site(no_site, MATRIZ) is SituacaoDoSite.CONFIRMADA


# ------------------------------------------------------------------ cita_so_a_unidade
@pytest.mark.parametrize(
    "trecho",
    [
        f"CNPJ {_mascara(FILIAL)} Tel {TEL}",
        f"CNPJ {FILIAL} Tel {TEL}",
        f"CNPJ{_mascara(FILIAL)}",
        _mascara(FILIAL),
        _mascara(FILIAL, "{} {} {} {} {}"),
        _mascara(FILIAL, "{}.{}.{} / {} - {}"),
        _mascara(FILIAL, "{}.{}.{}\u00a0/{}-\u00a0{}"),
        _mascara(FILIAL, "{}.{}.{}/\n   {}-{}"),
        # A mesma unidade duas vezes continua sendo uma só.
        f"{_mascara(FILIAL)} e {FILIAL}",
        # Telefones, CEP e número de pedido ao redor não são CNPJ.
        f"Tel 11 5555-0101 11 5555-0102 CNPJ {_mascara(FILIAL)} 11 5555-0103",
        f"CEP 00000-000, CNPJ {_mascara(FILIAL)}, pedido 123456789012345",
        # Palavras entre os números: são contagens, e não um CNPJ.
        f"CNPJ {_mascara(FILIAL)} "
        + _mascara(OUTRA_EMPRESA, "{} lojas, {} vagas, {} itens, {} pedidos e {} anos"),
        # Outro número com dígito verificador errado não é CNPJ válido, nem a raiz sozinha.
        f"CNPJ {_mascara(FILIAL)} e {_mascara(_digito_errado(OUTRA_EMPRESA))}",
        f"CNPJ {_mascara(FILIAL)}, raiz {RAIZ_COM_MASCARA}",
        # CNPJ alfanumérico não é válido no projeto (`normalizar_cnpj`).
        f"CNPJ {_mascara(FILIAL)} e {ALFANUMERICO}",
    ],
)
def test_trecho_com_o_cnpj_so_da_unidade(trecho):
    assert cita_so_a_unidade(trecho, FILIAL) is True
    assert cita_so_a_unidade(trecho, _mascara(FILIAL)) is True
    # Par oposto: o mesmo trecho não serve à matriz, que tem a mesma raiz.
    assert cita_so_a_unidade(trecho, MATRIZ) is False


@pytest.mark.parametrize(
    "outro",
    [
        _mascara(OUTRA_EMPRESA),
        OUTRA_EMPRESA,
        _mascara(MATRIZ),
        _mascara(OUTRA_EMPRESA, "{} {} {} {} {}"),
        _mascara(OUTRA_EMPRESA, "{} .{}.{}/{}-{}"),
        _mascara(OUTRA_EMPRESA, "{}. {}.{}/{}-{}"),
        _mascara(OUTRA_EMPRESA, "{}.{} .{}/{}-{}"),
        _mascara(OUTRA_EMPRESA, "{}.{}.{} /{}-{}"),
        _mascara(OUTRA_EMPRESA, "{}.{}.{}/ {}-{}"),
        _mascara(OUTRA_EMPRESA, "{}.{}.{}/{} -{}"),
        _mascara(OUTRA_EMPRESA, "{}.{}.{}/{}- {}"),
        _mascara(OUTRA_EMPRESA, "{}.{}.{}\u00a0/{}-{}"),
        _mascara(OUTRA_EMPRESA, "{}.{}.{}/{}-\u00a0{}"),
        # Pontuação e dígitos que `normalizar_cnpj` recusa ainda mostram outra empresa.
        _mascara(OUTRA_EMPRESA, "{}.{}.{}/{}\u2013{}"),
        _mascara(OUTRA_EMPRESA, "{}.{}.{}/{}\u2011{}"),
        _mascara(OUTRA_EMPRESA).translate(LARGURA_TOTAL),
        f"{_mascara(OUTRA_EMPRESA)}\u00b2",
        f"{_mascara(OUTRA_EMPRESA)}/{MATRIZ[8:12]}-{MATRIZ[12:]}",
        f"https://www.example.com/{OUTRA_EMPRESA}",
    ],
)
def test_outro_cnpj_valido_no_trecho_nao_atribui_a_nenhuma(outro):
    cnpj_do_outro = MATRIZ if outro == _mascara(MATRIZ) else OUTRA_EMPRESA
    for trecho in (
        f"CNPJ {_mascara(FILIAL)} e {outro} Tel {TEL}",
        f"CNPJ {outro} e {_mascara(FILIAL)} Tel {TEL}",
        f"{FILIAL} {outro}",
        f"{outro}\n{FILIAL}",
    ):
        assert cita_so_a_unidade(trecho, FILIAL) is False
        assert cita_so_a_unidade(trecho, cnpj_do_outro) is False
    # Par oposto: sem o outro, o trecho é da unidade.
    assert cita_so_a_unidade(f"CNPJ {_mascara(FILIAL)} Tel {TEL}", FILIAL) is True


@pytest.mark.parametrize("antes", [True, False], ids=["antes", "depois"])
@pytest.mark.parametrize(
    "grafia",
    [OUTRA_EMPRESA, f"{OUTRA_EMPRESA[:7]} {OUTRA_EMPRESA[7:]}"],
    ids=["continuo", "espaco_fora_da_mascara"],
)
def test_issue_356_segundo_cnpj_rotulado_impede_atribuicao(grafia, antes):
    assert normalizar_cnpj(grafia) == OUTRA_EMPRESA
    alvo = f"CNPJ: {_mascara(FILIAL)}"
    outro = f"CNPJ: {grafia}"
    trecho = f"{outro} e {alvo}" if antes else f"{alvo} e {outro}"
    assert cita_so_a_unidade(alvo, FILIAL) is True
    assert cita_so_a_unidade(trecho, FILIAL) is False
    assert cita_so_a_unidade(trecho, OUTRA_EMPRESA) is False


@pytest.mark.parametrize(
    "grafia",
    [
        f"{OUTRA_EMPRESA[:7]} {OUTRA_EMPRESA[7:]}",
        " ".join(OUTRA_EMPRESA),
        f"{OUTRA_EMPRESA[:3]}. /-\u00a0{OUTRA_EMPRESA[3:]}",
    ],
    ids=["dois_grupos", "digitos_separados", "pontuacao_e_espaco"],
)
def test_issue_356_so_o_rotulo_permite_separadores_fora_da_mascara(grafia):
    assert normalizar_cnpj(grafia) == OUTRA_EMPRESA
    assert cita_so_a_unidade(f"cnpj {grafia}", OUTRA_EMPRESA) is True
    assert cita_so_a_unidade(f"CNPJ nº {grafia}", OUTRA_EMPRESA) is True
    assert cita_so_a_unidade(f"CNPJ {_digito_errado(grafia)}", OUTRA_EMPRESA) is False
    assert cita_so_a_unidade(grafia, OUTRA_EMPRESA) is False
    # Os mesmos números avulsos perto de um alvo rotulado não impedem a atribuição.
    assert cita_so_a_unidade(f"CNPJ {FILIAL} e {grafia}", FILIAL) is True
    assert cita_so_a_unidade(f"{grafia} e CNPJ {FILIAL}", FILIAL) is True


@pytest.mark.parametrize(
    "trecho",
    [
        f"Fale conosco: {TEL}",
        f"CNPJ raiz {RAIZ}",
        f"CNPJ raiz {RAIZ_COM_MASCARA}",
        f"CNPJ {_mascara(_digito_errado(FILIAL))}",
        _digito_errado(FILIAL),
        # Cortado, ou parte de um número maior.
        _mascara(FILIAL)[:-1],
        FILIAL[1:],
        f"9{FILIAL}",
        f"{FILIAL}9",
        f"{_mascara(FILIAL)}/{OUTRA_FILIAL[8:12]}-{OUTRA_FILIAL[12:]}",
        f"1.{_mascara(FILIAL)}",
        # Escrita que `normalizar_cnpj` recusa não confirma a unidade.
        _mascara(FILIAL, "{}.{}.{}/{}\u2013{}"),
        FILIAL.translate(LARGURA_TOTAL),
        # Separador fora dos lugares da máscara: dois números, e não um CNPJ.
        f"{FILIAL[:7]} {FILIAL[7:]}",
        f"{FILIAL[:8]} ou {FILIAL[8:]}",
    ],
)
def test_trecho_sem_o_cnpj_completo_da_unidade(trecho):
    assert cita_so_a_unidade(trecho, FILIAL) is False


def test_o_endereco_nao_decide():
    trecho = f"Filial Centro: Rua Exemplo, 100, Município Sintético Alfa. Tel {TEL}"
    assert cita_so_a_unidade(trecho, FILIAL) is False
    assert cita_so_a_unidade(f"{trecho} CNPJ {_mascara(FILIAL)}", FILIAL) is True


def test_trecho_cortado_antes_do_segundo_cnpj_parece_de_uma_so():
    """Limite registrado na documentação: quem chama passa o trecho inteiro."""
    inteiro = f"CNPJ {_mascara(FILIAL)} Tel {TEL} CNPJ {_mascara(MATRIZ)}"
    assert cita_so_a_unidade(inteiro, FILIAL) is False
    assert cita_so_a_unidade(inteiro[:-1], FILIAL) is True


# ------------------------------------------------------------------ entradas recusadas
CNPJS_INVALIDOS = {
    "vazio": "",
    "espacos": "  ",
    "numero": int(MATRIZ),
    "bytes": MATRIZ.encode(),
    "lista": [MATRIZ],
    "raiz": RAIZ,
    "digito_errado": _digito_errado(MATRIZ),
    "digitos_iguais": "1" * 14,
    "alfanumerico": ALFANUMERICO,
    "largura_total": MATRIZ.translate(LARGURA_TOTAL),
    "com_texto": f"CNPJ {MATRIZ}",
}


def _recusa(funcao, *args, valor):
    with pytest.raises(EvidenciaInvalida) as erro:
        funcao(*args)
    assert isinstance(erro.value, ErroSift)
    mensagem = f"{erro.value} {erro.value!r}"
    for proibido in {str(valor).strip(), MATRIZ, RAIZ, ALFANUMERICO} - {""}:
        assert proibido not in mensagem
    assert erro.value.__suppress_context__ or erro.value.__context__ is None


@pytest.mark.parametrize("valor", CNPJS_INVALIDOS.values(), ids=CNPJS_INVALIDOS)
def test_cnpj_invalido_e_recusado_sem_repetir_o_valor(valor):
    _recusa(cita_so_a_unidade, f"CNPJ {MATRIZ}", valor, valor=valor)
    _recusa(situacao_do_site, [MATRIZ], valor, valor=valor)
    _recusa(situacao_do_site, [], valor, valor=valor)
    # Um item ruim entre bons recusa a lista inteira, sem descartá-lo em silêncio.
    _recusa(situacao_do_site, [MATRIZ, valor], MATRIZ, valor=valor)


def test_none_so_vale_para_o_alvo_da_situacao():
    assert situacao_do_site([], None) is SituacaoDoSite.SEM_CNPJ
    _recusa(situacao_do_site, [None], MATRIZ, valor="")
    _recusa(cita_so_a_unidade, f"CNPJ {MATRIZ}", None, valor="")


@pytest.mark.parametrize(
    "trecho", ["", " \n\u00a0", None, 0, MATRIZ.encode(), [MATRIZ]], ids=repr
)
def test_trecho_vazio_ou_de_outro_tipo_e_recusado(trecho):
    _recusa(cita_so_a_unidade, trecho, MATRIZ, valor=trecho or "")


@pytest.mark.parametrize(
    "no_site",
    [None, MATRIZ, "", b"", 0, {}, {MATRIZ: 1}, iter([MATRIZ])],
    ids=["none", "texto", "texto_vazio", "bytes", "numero", "dict", "dict_1", "iter"],
)
def test_cnpjs_do_site_so_em_lista_tupla_ou_conjunto(no_site):
    """Texto ou mapa vazio não pode passar por "site sem CNPJ"."""
    _recusa(situacao_do_site, no_site, MATRIZ, valor=MATRIZ)


# --------------------------------------------------------------------- função pura
def test_o_modulo_nao_importa_banco_rede_relogio_nem_log():
    importados = set()
    for no in ast.walk(ast.parse(MODULO.read_text(encoding="utf-8"))):
        if isinstance(no, ast.Import):
            importados |= {a.name for a in no.names}
        elif isinstance(no, ast.ImportFrom):
            importados.add(f"{'.' * no.level}{no.module or ''}")
    assert {tuple(nome.split(".")) for nome in importados} == {
        ("collections", "abc"),
        ("enum",),
        ("raio_x", "empresas"),
        ("raio_x", "evidencias", "erros"),
        ("re",),
        ("typing",),
    }


def test_duas_chamadas_seguidas_dao_o_mesmo_e_nao_mudam_a_entrada(caplog, capsys):
    no_site = [_mascara(MATRIZ), FILIAL]
    trecho = f"CNPJ {_mascara(FILIAL)} Tel {TEL}"
    with caplog.at_level("DEBUG"):
        resultados = [
            (situacao_do_site(no_site, FILIAL), cita_so_a_unidade(trecho, FILIAL))
            for _ in range(2)
        ]
    assert resultados == [(SituacaoDoSite.VARIAS_UNIDADES, True)] * 2
    assert no_site == [_mascara(MATRIZ), FILIAL]
    assert caplog.records == []
    assert capsys.readouterr() == ("", "")
