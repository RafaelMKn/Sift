"""Problema de codificação por campo no importador da RFB (#160).

NUL, UTF-8 válido com acento e caractere C1 são verificados campo a campo, só nos campos
que o importador lê. Em campo não lido a linha segue e o problema é contado; em campo lido
a linha é descartada, contada, e a carga segue; um teto recusa o arquivo na codificação
errada. Só dados sintéticos: CNPJs de `catalogo_sintetico`, nomes numerados e bytes ruins
postos em campos de rótulo. Os testes rodam em processo, sem subprocesso.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from catalogo_sintetico import arvore, cnpj_sintetico, lote_estabelecimentos
from test_catalogo_rfb import (
    _cenario,
    _empresa,
    _escrever_basicos,
    _estab,
    _ler,
    _problemas,
)
from test_catalogo_rfb_cpf import cpf_sintetico

from raio_x.catalogo import (
    LoteRecusado,
    abrir,
    fonte_rfb,
    importar_rfb,
    publicar,
    versao_atual,
)
from raio_x.catalogo import rfb as modulo_rfb
from raio_x.catalogo.rfb import CPF_MASCARA

MARCADOR = "ROTULO-SINTETICO"
# Um campo ruim por motivo. O UTF-8 de "Ação" contém bytes de continuação (0x80 a 0xBF).
BRUTOS = {
    "c1": b"x\x8fy",
    "nul": b"x\x00y",
    "utf8": "Ação".encode(),
}
MOTIVOS = sorted(BRUTOS)
EMAIL = 27  # posição (a partir de 0) da coluna de e-mail em Estabelecimentos
FUNDO = 1_000  # linhas de enchimento: o problema fica depois da amostra do arquivo
TETO = 10_000  # linhas por descarte tolerado (0,01%)

# Colunas lidas para uma linha do recorte (o que o código acessa), contra as 30 de
# Estabelecimentos e as 7 de Empresas: CNPJ (0, 1, 2), nome fantasia (4), situação (5),
# CNAE principal e secundárias (11, 12), UF (19), município (20); e básico (0), razão (1) e
# natureza (2) de Empresas.
LIDAS_ESTABELECIMENTOS = {0, 1, 2, 4, 5, 11, 12, 19, 20}
LIDAS_EMPRESAS = {0, 1, 2}


def _com_bytes(colunas: list[str], indice: int, bruto: bytes) -> list[str]:
    """Copia a linha com o campo trocado por esses bytes (o arquivo é ISO-8859-1)."""
    copia = list(colunas)
    copia[indice] = MARCADOR + bruto.decode("iso-8859-1")
    return copia


def _fundo_estabs(quantidade: int, comeco: int = 50_000) -> list[list[str]]:
    return [_estab(comeco + i, uf="SP") for i in range(quantidade)]


def _fundo_empresas(quantidade: int, comeco: int = 50_000) -> list[list[str]]:
    return [_empresa(comeco + i) for i in range(quantidade)]


def _arquivos(
    pasta: Path,
    estabs: list[list[str]],
    empresas: list[list[str]],
    *,
    fundo_estabs: int = FUNDO,
    fundo_empresas: int = 0,
) -> dict[str, Path]:
    """Os arquivos, com enchimento antes: as linhas de teste vêm depois da amostra."""
    return _escrever_basicos(
        pasta,
        _fundo_estabs(fundo_estabs) + estabs,
        _fundo_empresas(fundo_empresas) + empresas,
    )


def _empresas(*numeros: int) -> list[list[str]]:
    return [_empresa(n) for n in numeros]


def _cnpjs(*numeros: int) -> list[str]:
    return [cnpj_sintetico(n) for n in numeros]


def _refusa(arquivos: dict[str, Path]) -> LoteRecusado:
    with pytest.raises(LoteRecusado) as erro:
        _ler(arquivos)
    return erro.value


def _motivos_de_problemas(erro: LoteRecusado) -> list[tuple[str, str, int | None]]:
    return [(p.codigo, p.tabela, p.linha) for p in erro.problemas]


# --------------------------- matriz do motivo de cada campo (precedência)


@pytest.mark.parametrize(
    ("bruto", "esperado"),
    [
        (b"Sao Jose", None),
        (b"S\xe3o Jos\xe9", None),  # ISO-8859-1 comum: não é UTF-8
        (b"1\xba andar", None),  # ordinal e outros símbolos
        (b"\xc3\xa7", "utf8"),
        ("Ação".encode(), "utf8"),
        (b"\xe2\x80\x93", "utf8"),  # travessão em UTF-8: contém C1, mas é UTF-8
        (b"x\x8fy", "c1"),
        (b"\xe9\x8f", "c1"),  # não é UTF-8 válido
        (b"x\x00y", "nul"),
        (b"\xc3\xa7\x00", "nul"),  # NUL tem precedência
        (b"\x00", "nul"),
        (b"\x80", "c1"),
        (b"\x9f", "c1"),
        (b"\xa0", None),  # fronteira: 0xA0 não é C1
    ],
)
def test_motivo_do_campo_nas_fronteiras(bruto: bytes, esperado: str | None) -> None:
    assert modulo_rfb._motivo_do_campo(bruto.decode("iso-8859-1")) == esperado


# ------------------------------- campo não lido: a linha segue e é contada


@pytest.mark.parametrize("motivo", MOTIVOS)
def test_issue_160_problema_em_coluna_nao_gravada_nao_recusa_e_e_contado(
    tmp_path: Path, motivo: str
) -> None:
    estabs = [_estab(1), _com_bytes(_estab(2), EMAIL, BRUTOS[motivo])]
    arquivos = _arquivos(tmp_path, estabs, _empresas(1, 2))

    recorte = _ler(arquivos)

    assert len(recorte.estabelecimentos) == 2
    assert recorte.codificacao_ignorada == (("rfb_estabelecimentos", EMAIL, motivo, 1),)
    assert recorte.codificacao_descartada == ()
    assert recorte.estabelecimentos_sem_empresa_descartada == 0


def test_issue_160_c1_em_coluna_nao_gravada_em_arquivo_pequeno_conta_1_ocorrencia(
    tmp_path: Path,
) -> None:
    estabs = [_estab(1), _com_bytes(_estab(2), EMAIL, BRUTOS["c1"])]
    arquivos = _escrever_basicos(tmp_path, estabs, _empresas(1, 2))

    assert _ler(arquivos).codificacao_ignorada == (
        ("rfb_estabelecimentos", 27, "c1", 1),
    )


def test_sem_problema_o_relatorio_fica_vazio(tmp_path: Path) -> None:
    recorte = _ler(_cenario(tmp_path))

    assert recorte.codificacao_ignorada == ()
    assert recorte.codificacao_descartada == ()
    assert recorte.estabelecimentos_sem_empresa_descartada == 0


def test_a_carga_com_problema_em_coluna_nao_gravada_publica_o_catalogo(
    tmp_path: Path,
) -> None:
    estabs = [_com_bytes(_estab(1), EMAIL, BRUTOS["utf8"]), _estab(2)]
    arquivos = _arquivos(tmp_path / "rfb", estabs, _empresas(1, 2))
    raiz = tmp_path / "catalogo"

    resultado = importar_rfb(raiz, versao_fonte="2026-11", **arquivos)

    assert resultado.gravou
    assert versao_atual(raiz) == resultado.versao
    assert abrir(raiz) is not None


def test_a_contagem_soma_campos_sem_contar_duas_vezes_o_mesmo_campo(
    tmp_path: Path,
) -> None:
    dois_bytes = b"a\x8fb\x8fc"
    estabs = [
        _com_bytes(_estab(1), EMAIL, BRUTOS["c1"]),
        _com_bytes(_estab(2), EMAIL, dois_bytes),  # dois bytes no mesmo campo: 1 campo
        _com_bytes(_com_bytes(_estab(3), EMAIL, BRUTOS["c1"]), 3, BRUTOS["c1"]),
        _com_bytes(_estab(4, uf="SP"), EMAIL, BRUTOS["c1"]),  # fora do recorte
        _com_bytes(_estab(5), EMAIL, BRUTOS["nul"]),
    ]
    arquivos = _arquivos(tmp_path, estabs, _empresas(1, 2, 3, 4, 5))

    for tamanho in (1, 7, 50_000):
        recorte = _ler(arquivos, tamanho_lote=tamanho)
        assert recorte.codificacao_ignorada == (
            ("rfb_estabelecimentos", 3, "c1", 1),
            ("rfb_estabelecimentos", 27, "c1", 4),
            ("rfb_estabelecimentos", 27, "nul", 1),
        )


def test_empresa_fora_do_recorte_com_problema_na_razao_e_so_contada(
    tmp_path: Path,
) -> None:
    empresas = [
        _empresa(1),
        _com_bytes(_empresa(2), 3, BRUTOS["utf8"]),  # coluna 3 nunca é lida
        _com_bytes(_empresa(900), 1, BRUTOS["nul"]),  # razão de empresa fora do recorte
    ]
    arquivos = _arquivos(
        tmp_path, [_estab(1), _estab(2)], empresas, fundo_empresas=FUNDO
    )

    recorte = _ler(arquivos)

    assert len(recorte.estabelecimentos) == 2
    assert recorte.codificacao_ignorada == (
        ("rfb_empresas", 1, "nul", 1),
        ("rfb_empresas", 3, "utf8", 1),
    )


@pytest.mark.parametrize("coluna", [0, 4, 5, 11, 12, 20], ids=str)
def test_campo_que_so_se_le_no_recorte_nao_descarta_a_linha_de_fora(
    tmp_path: Path, coluna: int
) -> None:
    fora = _com_bytes(_estab(4, uf="SP"), coluna, BRUTOS["utf8"])
    arquivos = _arquivos(tmp_path, [_estab(1), fora], _empresas(1, 4))

    recorte = _ler(arquivos)

    assert len(recorte.estabelecimentos) == 1
    assert recorte.codificacao_ignorada == (
        ("rfb_estabelecimentos", coluna, "utf8", 1),
    )
    assert recorte.codificacao_descartada == ()


# ------------------------- campo lido: a linha é descartada e a carga segue


def _cenario_com_descarte(
    pasta: Path, ruim_estab: list[str] | None, ruim_empresa: list[str] | None = None
) -> dict[str, Path]:
    """Estabelecimentos com 10.000 linhas lidas e um estabelecimento de teste ruim.

    As 10.000 linhas somam o enchimento (fora do recorte), duas linhas boas do recorte e a
    ruim: 1 descarte em 10.000 linhas está no teto.
    """
    boas = [_estab(1), _estab(2)]
    estabs = boas + ([ruim_estab] if ruim_estab is not None else [])
    empresas = [_empresa(1), _empresa(2)]
    if ruim_empresa is not None:
        empresas.append(ruim_empresa)
    return _escrever_basicos(
        pasta,
        _fundo_estabs(TETO - len(estabs)) + estabs,
        _fundo_empresas(FUNDO) + empresas,
    )


# Cada coluna lida com C1 e, no nome fantasia, também os outros motivos: a matriz completa
# de colunas por motivo está em `test_o_conjunto_de_colunas_lidas_...`.
@pytest.mark.parametrize(
    ("coluna", "motivo"),
    [(c, "c1") for c in sorted(LIDAS_ESTABELECIMENTOS)] + [(4, "nul"), (4, "utf8")],
)
def test_issue_160_problema_em_coluna_lida_de_estabelecimentos_descarta_so_a_linha(
    tmp_path: Path, coluna: int, motivo: str
) -> None:
    ruim = _com_bytes(_estab(3), coluna, BRUTOS[motivo])
    arquivos = _cenario_com_descarte(tmp_path, ruim, _empresa(3))

    recorte = _ler(arquivos)

    assert sorted(r["cnpj"] for r in recorte.estabelecimentos) == sorted(_cnpjs(1, 2))
    assert recorte.codificacao_descartada == (
        ("rfb_estabelecimentos", coluna, motivo, 1),
    )
    assert recorte.codificacao_ignorada == ()


def test_a_linha_descartada_nao_chega_ao_catalogo(tmp_path: Path) -> None:
    ruim = _com_bytes(_estab(3), 4, BRUTOS["utf8"])
    arquivos = _cenario_com_descarte(tmp_path / "rfb", ruim, _empresa(3))
    raiz = tmp_path / "catalogo"

    resultado = importar_rfb(raiz, versao_fonte="2026-11", **arquivos)

    assert resultado.gravou
    assert _cnpjs(3)[0] not in repr(abrir(raiz))
    assert sorted(r["cnpj"] for r in _ler(arquivos).estabelecimentos) == sorted(
        _cnpjs(1, 2)
    )


@pytest.mark.parametrize("motivo", MOTIVOS)
@pytest.mark.parametrize("coluna", [1, 2])
def test_problema_em_coluna_lida_de_empresas_descarta_a_empresa_e_seus_estabelecimentos(
    tmp_path: Path, coluna: int, motivo: str
) -> None:
    """A empresa descartada deixa o estabelecimento sem empresa: sai, contado, sem recusa."""
    ruim_empresa = _com_bytes(_empresa(3), coluna, BRUTOS[motivo])
    arquivos = _escrever_basicos(
        tmp_path,
        _fundo_estabs(FUNDO) + [_estab(1), _estab(2), _estab(3)],
        _fundo_empresas(TETO - 3) + [_empresa(1), _empresa(2), ruim_empresa],
    )

    recorte = _ler(arquivos)

    assert sorted(r["cnpj"] for r in recorte.estabelecimentos) == sorted(_cnpjs(1, 2))
    assert recorte.codificacao_descartada == (("rfb_empresas", coluna, motivo, 1),)
    assert recorte.estabelecimentos_sem_empresa_descartada == 1


def test_empresa_ausente_no_arquivo_continua_recusando(tmp_path: Path) -> None:
    arquivos = _arquivos(tmp_path, [_estab(1), _estab(2)], _empresas(1))

    assert _problemas(lambda: _ler(arquivos)) == {"empresa_ausente"}


def test_empresa_descartada_nao_esconde_empresa_ausente_de_outro_estabelecimento(
    tmp_path: Path,
) -> None:
    ruim_empresa = _com_bytes(_empresa(3), 1, BRUTOS["c1"])
    arquivos = _escrever_basicos(
        tmp_path,
        _fundo_estabs(FUNDO) + [_estab(1), _estab(3), _estab(4)],
        _fundo_empresas(TETO - 2) + [_empresa(1), ruim_empresa],
    )

    assert _problemas(lambda: _ler(arquivos)) == {"empresa_ausente"}


def test_empresa_com_chave_ruim_nao_vira_empresa_descartada(tmp_path: Path) -> None:
    """Com o CNPJ básico ilegível não há chave: o estabelecimento fica sem empresa e recusa."""
    ruim_empresa = _com_bytes(_empresa(3), 0, BRUTOS["c1"])
    arquivos = _escrever_basicos(
        tmp_path,
        _fundo_estabs(FUNDO) + [_estab(1), _estab(3)],
        _fundo_empresas(TETO - 2) + [_empresa(1), ruim_empresa],
    )

    assert _problemas(lambda: _ler(arquivos)) == {"empresa_ausente"}


def test_a_linha_descartada_nao_levanta_outros_problemas(tmp_path: Path) -> None:
    """Linha com CNPJ malformado e outro campo ilegível é descartada, não recusa a carga."""
    ruim = _com_bytes(_estab(3), 5, BRUTOS["c1"])
    ruim[0] = "abcdefgh"  # CNPJ básico malformado (lido antes da situação)
    arquivos = _cenario_com_descarte(tmp_path, ruim, _empresa(3))

    recorte = _ler(arquivos)

    assert len(recorte.estabelecimentos) == 2
    assert recorte.codificacao_descartada == (("rfb_estabelecimentos", 5, "c1", 1),)


def test_formato_invalido_na_linha_legivel_continua_recusando(tmp_path: Path) -> None:
    ruim = _estab(3)
    ruim[0] = "abcdefgh"
    arquivos = _cenario_com_descarte(tmp_path, ruim, _empresa(3))

    assert _problemas(lambda: _ler(arquivos)) == {"formato_invalido"}


@pytest.mark.parametrize("uf", ["rj", "R", "ZZ", ""])
def test_uf_malformada_ou_inexistente_continua_recusando_mesmo_com_campo_ruim(
    tmp_path: Path, uf: str
) -> None:
    """A UF é lida primeiro: a recusa da #123 vale antes de qualquer descarte."""
    ruim = _com_bytes(_estab(3, uf=uf), 4, BRUTOS["c1"])
    arquivos = _cenario_com_descarte(tmp_path, ruim, _empresa(3))

    assert _problemas(lambda: _ler(arquivos)) == {"formato_invalido"}


def test_problema_na_uf_descarta_a_linha(tmp_path: Path) -> None:
    ruim = _com_bytes(_estab(3), 19, BRUTOS["c1"])
    arquivos = _cenario_com_descarte(tmp_path, ruim, _empresa(3))

    recorte = _ler(arquivos)

    assert len(recorte.estabelecimentos) == 2
    assert recorte.codificacao_descartada == (("rfb_estabelecimentos", 19, "c1", 1),)


def test_linha_com_numero_de_colunas_errado_e_campo_ruim_recusa_por_colunas(
    tmp_path: Path,
) -> None:
    arquivos = _arquivos(tmp_path, [_estab(1)], _empresas(1))
    with arquivos["estabelecimentos"].open("ab") as saida:
        saida.write(b'"123";"x\x8fy"\n')

    assert _problemas(lambda: _ler(arquivos)) == {"colunas_inesperadas"}


@pytest.mark.parametrize("motivo", MOTIVOS)
@pytest.mark.parametrize("arquivo", ["cnaes", "municipios", "naturezas"])
@pytest.mark.parametrize("coluna", [0, 1])
def test_problema_em_tabela_de_dominio_recusa_com_tabela_e_linha(
    tmp_path: Path, arquivo: str, coluna: int, motivo: str
) -> None:
    arquivos = _cenario(tmp_path)
    linhas = [
        linha.split(";")
        for linha in arquivos[arquivo].read_text("latin-1").splitlines()
    ]
    linhas[-1][coluna] = '"' + BRUTOS[motivo].decode("iso-8859-1") + '"'
    arquivos[arquivo].write_bytes(
        "".join(";".join(linha) + "\n" for linha in linhas).encode("iso-8859-1")
    )

    erro = _refusa(arquivos)

    assert _motivos_de_problemas(erro) == [
        ("codificacao_inesperada", f"rfb_{arquivo}", len(linhas))
    ]


# ----------------------------- varredura de todas as colunas (fonte única)


@pytest.mark.parametrize("motivo", MOTIVOS)
def test_o_conjunto_de_colunas_lidas_e_o_que_o_importador_usa_de_fato(
    tmp_path: Path, motivo: str
) -> None:
    """Põe o problema em cada coluna: as lidas recusam (acima do teto), as demais contam."""
    for coluna in range(30):
        arquivos = _arquivos(
            tmp_path / f"e{coluna}",
            [_com_bytes(_estab(1), coluna, BRUTOS[motivo])],
            _empresas(1),
        )
        if coluna in LIDAS_ESTABELECIMENTOS:
            assert _motivos_de_problemas(_refusa(arquivos)) == [
                ("codificacao_inesperada", "rfb_estabelecimentos", None)
            ]
        else:
            assert _ler(arquivos).codificacao_ignorada == (
                ("rfb_estabelecimentos", coluna, motivo, 1),
            )
    for coluna in range(7):
        arquivos = _arquivos(
            tmp_path / f"p{coluna}",
            [_estab(1)],
            [_com_bytes(_empresa(1), coluna, BRUTOS[motivo])],
            fundo_empresas=FUNDO,
        )
        if coluna in LIDAS_EMPRESAS:
            assert _motivos_de_problemas(_refusa(arquivos)) == [
                ("codificacao_inesperada", "rfb_empresas", None)
            ]
        else:
            assert _ler(arquivos).codificacao_ignorada == (
                ("rfb_empresas", coluna, motivo, 1),
            )


# ---------------------------------------------------- o teto de descarte


def test_o_teto_e_de_uma_linha_em_cada_dez_mil() -> None:
    assert modulo_rfb.TETO_DESCARTE_POR_10_MIL == 1
    assert modulo_rfb.LINHAS_DA_AMOSTRA == 1000


@pytest.mark.parametrize(
    ("lidas", "descartadas", "recusa"),
    [
        (10_000, 1, False),  # exatamente 0,01%: no teto
        (9_999, 1, True),  # um pouco acima de 0,01%
        (10_002, 1, False),
        (10_000, 2, True),
        (19_999, 2, True),
        (20_000, 2, False),
        (50, 1, True),  # tabela pequena não tolera descarte
        (50, 0, False),
    ],
)
def test_issue_160_teto_de_descarte_por_tabela(
    tmp_path: Path, lidas: int, descartadas: int, recusa: bool
) -> None:
    # C1 não entra na regra da amostra: as linhas ruins podem estar em qualquer posição.
    ruins = [_com_bytes(_estab(10 + i), 4, BRUTOS["c1"]) for i in range(descartadas)]
    estabs = _fundo_estabs(lidas - 1 - descartadas) + [_estab(1), *ruins]
    arquivos = _escrever_basicos(
        tmp_path, estabs, _empresas(1, *range(10, 10 + descartadas))
    )

    if recusa:
        assert _motivos_de_problemas(_refusa(arquivos)) == [
            ("codificacao_inesperada", "rfb_estabelecimentos", None)
        ]
    else:
        recorte = _ler(arquivos)
        assert recorte.estabelecimentos_lidos == lidas
        assert sum(o.total for o in recorte.codificacao_descartada) == descartadas


def test_o_teto_conta_as_linhas_de_todas_as_partes_da_tabela(tmp_path: Path) -> None:
    ruim = _com_bytes(_estab(10), 4, BRUTOS["utf8"])
    um = _escrever_basicos(
        tmp_path / "a",
        _fundo_estabs(FUNDO) + _fundo_estabs(4_000, comeco=60_000) + [_estab(1)],
        _empresas(1),
    )
    dois = _escrever_basicos(
        tmp_path / "b",
        _fundo_estabs(5_000, comeco=70_000) + [ruim],
        _empresas(10),
    )
    partes = {
        **um,
        "estabelecimentos": [um["estabelecimentos"], dois["estabelecimentos"]],
    }

    recorte = _ler(partes)

    assert recorte.estabelecimentos_lidos == 10_002
    assert len(recorte.estabelecimentos) == 1
    assert recorte.codificacao_descartada == (("rfb_estabelecimentos", 4, "utf8", 1),)


def test_o_teto_de_empresas_tambem_recusa(tmp_path: Path) -> None:
    ruins = [_com_bytes(_empresa(n), 1, BRUTOS["utf8"]) for n in (1, 2)]
    arquivos = _escrever_basicos(
        tmp_path,
        _fundo_estabs(FUNDO) + [_estab(1), _estab(2)],
        _fundo_empresas(TETO - 2) + ruins,
    )

    erro = _refusa(arquivos)

    assert _motivos_de_problemas(erro) == [
        ("codificacao_inesperada", "rfb_empresas", None)
    ]


def test_arquivo_inteiro_em_utf8_depois_da_amostra_passa_do_teto(
    tmp_path: Path,
) -> None:
    """A amostra só tem ASCII, mas o resto do arquivo está em UTF-8: o teto recusa."""
    ruins = [_com_bytes(_estab(10 + i), 4, BRUTOS["utf8"]) for i in range(20)]
    arquivos = _arquivos(tmp_path, [_estab(1), *ruins], _empresas(1, *range(10, 30)))

    erro = _refusa(arquivos)

    assert _motivos_de_problemas(erro) == [
        ("codificacao_inesperada", "rfb_estabelecimentos", None)
    ]


@pytest.mark.parametrize("motivo", ["nul", "utf8"])
@pytest.mark.parametrize("arquivo", ["estabelecimentos", "empresas"])
def test_nul_ou_utf8_nas_primeiras_mil_linhas_recusa_mesmo_em_coluna_nao_lida(
    tmp_path: Path, arquivo: str, motivo: str
) -> None:
    estabs = [_estab(1), _com_bytes(_estab(2), EMAIL, BRUTOS[motivo])]
    empresas = _empresas(1, 2)
    if arquivo == "empresas":
        estabs = [_estab(1), _estab(2)]
        empresas = [_empresa(1), _com_bytes(_empresa(2), 3, BRUTOS[motivo])]
    arquivos = _escrever_basicos(tmp_path, estabs, empresas)

    erro = _refusa(arquivos)

    assert [(c, t) for c, t, _ in _motivos_de_problemas(erro)] == [
        ("codificacao_inesperada", f"rfb_{arquivo}")
    ]
    assert erro.problemas[0].linha == 2


def test_c1_nas_primeiras_mil_linhas_nao_recusa(tmp_path: Path) -> None:
    estabs = [_estab(1), _com_bytes(_estab(2), EMAIL, BRUTOS["c1"])]
    arquivos = _escrever_basicos(tmp_path, estabs, _empresas(1, 2))

    assert _ler(arquivos).codificacao_ignorada == (
        ("rfb_estabelecimentos", EMAIL, "c1", 1),
    )


def test_a_amostra_vale_por_arquivo_e_o_limite_e_a_linha_1000(tmp_path: Path) -> None:
    def lido(pasta: str, posicao: int) -> Any:
        estabs = _fundo_estabs(posicao - 1) + [
            _com_bytes(_estab(1), EMAIL, BRUTOS["utf8"])
        ]
        return _escrever_basicos(tmp_path / pasta, estabs, _empresas(1))

    # A linha 1000 ainda está na amostra; a 1001 não.
    assert {p.codigo for p in _refusa(lido("a", 1000)).problemas} == {
        "codificacao_inesperada"
    }
    assert _ler(lido("b", 1001)).codificacao_ignorada == (
        ("rfb_estabelecimentos", EMAIL, "utf8", 1),
    )


# Registro entre aspas que ocupa duas linhas físicas e cruza o fim da amostra (L-064).
# O campo de e-mail (coluna 27) traz UTF-8 e o nome fantasia traz um acento ISO-8859-1 na
# mesma linha física, então a verificação da linha inteira não pega: quem decide é o campo.
FRONTEIRA = 10  # amostra pequena, para não criar arquivos grandes (L-042)


def _registro_de_duas_linhas(*, utf8_na_segunda: bool = False) -> list[str]:
    registro = _com_bytes(_estab(1), EMAIL, BRUTOS["utf8"])
    registro[29] = "abre\nfecha"
    if utf8_na_segunda:
        registro[EMAIL] = "ascii"
        registro[29] = "abre\n" + BRUTOS["utf8"].decode("iso-8859-1")
    return registro


@pytest.mark.parametrize(
    ("antes", "duas_linhas", "linha_da_recusa"),
    [
        (FRONTEIRA - 1, False, FRONTEIRA),  # registro inteiro na linha-limite
        (FRONTEIRA - 2, True, FRONTEIRA - 1),  # entre a última de dentro e a do limite
        (FRONTEIRA - 1, True, FRONTEIRA),  # começa no limite e fecha uma linha depois
    ],
)
def test_issue_160_registro_que_comeca_na_amostra_recusa_mesmo_se_fecha_depois(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    antes: int,
    duas_linhas: bool,
    linha_da_recusa: int,
) -> None:
    monkeypatch.setattr(modulo_rfb, "LINHAS_DA_AMOSTRA", FRONTEIRA)
    registro = (
        _registro_de_duas_linhas()
        if duas_linhas
        else _com_bytes(_estab(1), EMAIL, BRUTOS["utf8"])
    )
    arquivos = _escrever_basicos(
        tmp_path, _fundo_estabs(antes) + [registro], _empresas(1)
    )

    erro = _refusa(arquivos)

    assert _motivos_de_problemas(erro) == [
        ("codificacao_inesperada", "rfb_estabelecimentos", linha_da_recusa)
    ]


def test_registro_que_comeca_na_amostra_recusa_tambem_com_utf8_na_linha_de_fora(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """O registro conta pela linha em que começa: UTF-8 na 2ª linha dele também recusa."""
    monkeypatch.setattr(modulo_rfb, "LINHAS_DA_AMOSTRA", FRONTEIRA)
    arquivos = _escrever_basicos(
        tmp_path,
        _fundo_estabs(FRONTEIRA - 1) + [_registro_de_duas_linhas(utf8_na_segunda=True)],
        _empresas(1),
    )

    assert _motivos_de_problemas(_refusa(arquivos)) == [
        ("codificacao_inesperada", "rfb_estabelecimentos", FRONTEIRA)
    ]


@pytest.mark.parametrize("motivo", ["nul", "utf8"])
@pytest.mark.parametrize(
    "amostra", [FRONTEIRA, None], ids=["amostra-10", "amostra-1000"]
)
def test_issue_160_recusa_antecipada_cita_a_linha_em_que_o_registro_comeca(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    motivo: str,
    amostra: int | None,
) -> None:
    """NUL ou UTF-8 na 2ª linha de um registro que começa na penúltima linha da amostra.

    A linha física com o problema (a última da amostra) é recusada antes de o leitor de
    CSV entregar o registro; mesmo assim a recusa cita a linha em que ele começa.
    """
    if amostra is not None:
        monkeypatch.setattr(modulo_rfb, "LINHAS_DA_AMOSTRA", amostra)
    limite = modulo_rfb.LINHAS_DA_AMOSTRA
    registro = _estab(1)
    registro[29] = "abre\n" + BRUTOS[motivo].decode("iso-8859-1")
    arquivos = _escrever_basicos(
        tmp_path, _fundo_estabs(limite - 2) + [registro], _empresas(1)
    )

    erro = _refusa(arquivos)

    assert _motivos_de_problemas(erro) == [
        ("codificacao_inesperada", "rfb_estabelecimentos", limite - 1)
    ]


def test_registro_que_comeca_depois_da_amostra_aceita_e_conta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(modulo_rfb, "LINHAS_DA_AMOSTRA", FRONTEIRA)
    arquivos = _escrever_basicos(
        tmp_path,
        _fundo_estabs(FRONTEIRA) + [_registro_de_duas_linhas()],
        _empresas(1),
    )

    recorte = _ler(arquivos)

    assert len(recorte.estabelecimentos) == 1
    assert recorte.codificacao_ignorada == (("rfb_estabelecimentos", EMAIL, "utf8", 1),)


def test_issue_160_registro_que_cruza_a_linha_1000_recusa_com_a_amostra_real(
    tmp_path: Path,
) -> None:
    """O caso do laudo, sem trocar a constante: começa na 1.000 e fecha na 1.001."""
    arquivos = _escrever_basicos(
        tmp_path,
        _fundo_estabs(999) + [_registro_de_duas_linhas()],
        _empresas(1),
    )

    assert _motivos_de_problemas(_refusa(arquivos)) == [
        ("codificacao_inesperada", "rfb_estabelecimentos", 1000)
    ]


def test_o_relatorio_so_traz_contagens_e_nunca_o_conteudo_do_campo(
    tmp_path: Path,
) -> None:
    estabs = [_estab(8)]
    estabs += [
        _com_bytes(_estab(10 + i), EMAIL, BRUTOS[m]) for i, m in enumerate(MOTIVOS)
    ]
    estabs += [_com_bytes(_estab(9), 4, BRUTOS["utf8"])]  # esta é descartada
    arquivos = _escrever_basicos(
        tmp_path,
        _fundo_estabs(TETO - len(estabs)) + estabs,
        _fundo_empresas(FUNDO) + _empresas(8, 9, 10, 11, 12),
    )

    recorte = _ler(arquivos)

    relatorio = recorte.codificacao_ignorada + recorte.codificacao_descartada
    assert len(recorte.codificacao_ignorada) == 3
    assert len(recorte.codificacao_descartada) == 1
    for tabela, coluna, motivo, total in relatorio:
        assert tabela.startswith("rfb_") and motivo in BRUTOS
        assert type(coluna) is int and type(total) is int
    texto = repr(relatorio)
    assert MARCADOR not in texto
    assert "\x8f" not in texto and "x8f" not in texto.lower() and "\x00" not in texto


def test_a_recusa_por_campo_ruim_nao_repete_o_conteudo_do_campo(
    tmp_path: Path,
) -> None:
    estabs = [_com_bytes(_estab(1), 4, BRUTOS["c1"])]
    arquivos = _escrever_basicos(tmp_path, estabs, _empresas(1))

    erro = _refusa(arquivos)

    mensagem = f"{erro} {erro.problemas!r}"
    assert "rfb_estabelecimentos" in mensagem
    assert MARCADOR not in mensagem
    assert "\x8f" not in mensagem and "x8f" not in mensagem.lower()


# ------------------------------- a máscara do CPF e os nomes (#129, L-051)


def test_problema_em_coluna_nao_lida_nao_muda_a_mascara_nem_os_nomes(
    tmp_path: Path,
) -> None:
    cpf = cpf_sintetico(1)  # verificadores errados de propósito
    individual = _empresa(1, "2135")
    individual[1] = f"Titular Sintetico {cpf}"
    individual_serie = _empresa(2, "2135")
    individual_serie[1] = "Titular Sintetico Serie 123456"
    estab_1 = _com_bytes(_estab(1), EMAIL, BRUTOS["utf8"])
    estab_1[4] = f"Fantasia {cpf}"
    estab_2 = _com_bytes(_estab(2), EMAIL, BRUTOS["c1"])
    estab_2[4] = "Fantasia 123456"
    arquivos = _arquivos(
        tmp_path,
        [estab_1, estab_2],
        [_com_bytes(individual, 3, BRUTOS["nul"]), individual_serie],
        fundo_empresas=FUNDO,
    )

    recorte = _ler(arquivos)
    registros = sorted(recorte.estabelecimentos, key=lambda r: r["cnpj"])

    assert registros[0]["nome_empresarial"] == f"Titular Sintetico {CPF_MASCARA}"
    assert registros[0]["nome_fantasia"] == f"Fantasia {CPF_MASCARA}"
    assert registros[1]["nome_empresarial"] == "Titular Sintetico Serie 123456"
    assert registros[1]["nome_fantasia"] == "Fantasia 123456"
    assert recorte.nomes_mascarados == 2
    assert cpf not in repr(recorte.estabelecimentos)
    assert recorte.codificacao_ignorada == (
        ("rfb_empresas", 3, "nul", 1),
        ("rfb_estabelecimentos", 27, "c1", 1),
        ("rfb_estabelecimentos", 27, "utf8", 1),
    )


@pytest.mark.parametrize("motivo", MOTIVOS)
def test_nome_do_individual_ilegivel_descarta_a_linha_e_o_cpf_nao_e_publicado(
    tmp_path: Path, motivo: str
) -> None:
    cpf = cpf_sintetico(3)
    ruim_empresa = _empresa(3, "2135")
    ruim_empresa[1] = f"Titular {cpf} " + BRUTOS[motivo].decode("iso-8859-1")
    arquivos = _escrever_basicos(
        tmp_path,
        _fundo_estabs(FUNDO) + [_estab(1), _estab(3)],
        _fundo_empresas(TETO - 2) + [_empresa(1), ruim_empresa],
    )

    recorte = _ler(arquivos)

    assert [r["cnpj"] for r in recorte.estabelecimentos] == _cnpjs(1)
    assert cpf not in repr(recorte)
    assert recorte.codificacao_descartada == (("rfb_empresas", 1, motivo, 1),)
    assert recorte.estabelecimentos_sem_empresa_descartada == 1


def test_a_carga_recusada_pelo_teto_preserva_o_catalogo_vigente(tmp_path: Path) -> None:
    raiz = tmp_path / "catalogo"
    anterior = publicar(
        raiz,
        estabelecimentos=lote_estabelecimentos(3),
        fonte_estabelecimentos=fonte_rfb("2026-10"),
    )
    foto = arvore(raiz)
    arquivos = _arquivos(
        tmp_path / "rfb", [_com_bytes(_estab(1), 4, BRUTOS["c1"])], _empresas(1)
    )

    with pytest.raises(LoteRecusado):
        importar_rfb(raiz, versao_fonte="2026-11", **arquivos)

    assert versao_atual(raiz) == anterior.versao
    assert arvore(raiz) == foto
