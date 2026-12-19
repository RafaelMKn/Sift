"""Byte de controle C1 só recusa o arquivo da RFB quando está numa coluna lida (#160).

Só dados sintéticos: CNPJs de `catalogo_sintetico`, nomes numerados e o byte C1 posto em
campos de rótulo. Os testes rodam em processo, sem subprocesso. NUL e UTF-8 válido
continuam recusando em qualquer campo; os casos antigos estão em `test_catalogo_rfb.py`.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from catalogo_sintetico import arvore, lote_estabelecimentos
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
from raio_x.catalogo.rfb import CPF_MASCARA

C1 = "\x8f"  # byte 0x8F em ISO-8859-1: controle C1, que não existe em texto da RFB
MARCADOR = "ROTULO-SINTETICO-C1"
EMAIL = 27  # posição (a partir de 0) da coluna de e-mail em Estabelecimentos

# Colunas de Estabelecimentos lidas para uma linha do recorte: CNPJ (0, 1, 2), nome
# fantasia (4), situação (5), CNAE principal e secundárias (11, 12), UF (19), município (20).
LIDAS_ESTABELECIMENTOS = {0, 1, 2, 4, 5, 11, 12, 19, 20}
# Colunas de Empresas lidas para uma empresa do recorte: básico (0), razão (1), natureza (2).
LIDAS_EMPRESAS = {0, 1, 2}


def _com_c1_em(
    colunas: list[str], indice: int, texto: str = f"{MARCADOR}{C1}"
) -> list[str]:
    copia = list(colunas)
    copia[indice] = texto
    return copia


def _arquivos(
    pasta: Path, estabs: list[list[str]], empresas: list[list[str]]
) -> dict[str, Path]:
    return _escrever_basicos(pasta, estabs, empresas)


def _empresas(*numeros: int, natureza: str = "2062") -> list[list[str]]:
    return [_empresa(n, natureza) for n in numeros]


def _refusa(arquivos: dict[str, Path]) -> LoteRecusado:
    with pytest.raises(LoteRecusado) as erro:
        _ler(arquivos)
    return erro.value


# ----------------------------------------- critério 1: coluna não gravada


def test_issue_160_c1_em_coluna_nao_gravada_nao_recusa_o_arquivo(
    tmp_path: Path,
) -> None:
    estabs = [_estab(1), _com_c1_em(_estab(2), EMAIL)]
    arquivos = _arquivos(tmp_path, estabs, _empresas(1, 2))

    recorte = _ler(arquivos)

    assert len(recorte.estabelecimentos) == 2
    assert recorte.estabelecimentos_lidos == 2


def test_issue_160_o_relatorio_conta_a_ocorrencia_por_tabela_e_coluna(
    tmp_path: Path,
) -> None:
    estabs = [_estab(1), _com_c1_em(_estab(2), EMAIL)]
    arquivos = _arquivos(tmp_path, estabs, _empresas(1, 2))

    assert _ler(arquivos).c1_em_coluna_nao_usada == (("rfb_estabelecimentos", 27, 1),)


def test_sem_c1_o_relatorio_fica_vazio(tmp_path: Path) -> None:
    assert _ler(_cenario(tmp_path)).c1_em_coluna_nao_usada == ()


def test_a_carga_com_c1_em_coluna_nao_gravada_publica_o_catalogo(
    tmp_path: Path,
) -> None:
    estabs = [_com_c1_em(_estab(1), EMAIL), _estab(2)]
    arquivos = _arquivos(tmp_path / "rfb", estabs, _empresas(1, 2))
    raiz = tmp_path / "catalogo"

    resultado = importar_rfb(raiz, versao_fonte="2026-11", **arquivos)

    assert resultado.gravou
    assert versao_atual(raiz) == resultado.versao
    assert abrir(raiz) is not None


def test_o_total_soma_campos_linhas_e_lotes_sem_contar_duas_vezes_o_mesmo_campo(
    tmp_path: Path,
) -> None:
    dois_bytes = f"a{C1}b{C1}c"
    estabs = [
        _com_c1_em(_estab(1), EMAIL),
        _com_c1_em(_estab(2), EMAIL, dois_bytes),  # dois bytes no mesmo campo: 1 campo
        _com_c1_em(_com_c1_em(_estab(3), EMAIL), 3),  # duas colunas na mesma linha
        _com_c1_em(_estab(4, uf="SP"), EMAIL),  # fora do recorte
    ]
    arquivos = _arquivos(tmp_path, estabs, _empresas(1, 2, 3, 4))

    for tamanho in (1, 3, 50_000):
        recorte = _ler(arquivos, tamanho_lote=tamanho)
        assert recorte.c1_em_coluna_nao_usada == (
            ("rfb_estabelecimentos", 3, 1),
            ("rfb_estabelecimentos", 27, 4),
        )


def test_c1_em_empresas_fora_do_recorte_e_em_coluna_nao_usada_e_so_contado(
    tmp_path: Path,
) -> None:
    empresas = [
        _empresa(1),
        _com_c1_em(_empresa(2), 3),  # coluna 3 nunca é lida
        _com_c1_em(_empresa(900), 1),  # razão de empresa sem estabelecimento no recorte
    ]
    arquivos = _arquivos(tmp_path, [_estab(1), _estab(2)], empresas)

    assert _ler(arquivos).c1_em_coluna_nao_usada == (
        ("rfb_empresas", 1, 1),
        ("rfb_empresas", 3, 1),
    )


@pytest.mark.parametrize("coluna", [0, 4, 5, 11, 12, 20], ids=str)
def test_c1_em_coluna_que_so_se_le_no_recorte_nao_recusa_a_linha_de_fora(
    tmp_path: Path, coluna: int
) -> None:
    fora = _com_c1_em(_estab(4, uf="SP"), coluna)  # estabelecimento de outra UF
    arquivos = _arquivos(tmp_path, [_estab(1), fora], _empresas(1, 4))

    recorte = _ler(arquivos)

    assert len(recorte.estabelecimentos) == 1
    assert recorte.c1_em_coluna_nao_usada == (("rfb_estabelecimentos", coluna, 1),)


# ------------------------------------------- critério 2: coluna gravada


@pytest.mark.parametrize("coluna", sorted(LIDAS_ESTABELECIMENTOS))
def test_c1_em_coluna_lida_de_estabelecimentos_continua_recusando(
    tmp_path: Path, coluna: int
) -> None:
    estabs = [_estab(1), _com_c1_em(_estab(2), coluna)]
    arquivos = _arquivos(tmp_path, estabs, _empresas(1, 2))

    erro = _refusa(arquivos)

    assert [(p.codigo, p.tabela, p.linha) for p in erro.problemas] == [
        ("codificacao_inesperada", "rfb_estabelecimentos", 2)
    ]


@pytest.mark.parametrize("coluna", sorted(LIDAS_EMPRESAS))
def test_c1_em_coluna_lida_de_empresas_continua_recusando(
    tmp_path: Path, coluna: int
) -> None:
    empresas = [_empresa(1), _com_c1_em(_empresa(2), coluna)]
    arquivos = _arquivos(tmp_path, [_estab(1), _estab(2)], empresas)

    erro = _refusa(arquivos)

    assert [(p.codigo, p.tabela, p.linha) for p in erro.problemas] == [
        ("codificacao_inesperada", "rfb_empresas", 2)
    ]


@pytest.mark.parametrize("arquivo", ["cnaes", "municipios", "naturezas"])
@pytest.mark.parametrize("coluna", [0, 1])
def test_c1_em_qualquer_coluna_de_tabela_de_dominio_continua_recusando(
    tmp_path: Path, arquivo: str, coluna: int
) -> None:
    arquivos = _cenario(tmp_path)
    linhas = [
        linha.split(";")
        for linha in arquivos[arquivo].read_text("latin-1").splitlines()
    ]
    linhas[-1][coluna] = f'"{C1}"'
    arquivos[arquivo].write_bytes(
        "".join(";".join(linha) + "\n" for linha in linhas).encode("iso-8859-1")
    )

    erro = _refusa(arquivos)

    assert [(p.codigo, p.tabela, p.linha) for p in erro.problemas] == [
        ("codificacao_inesperada", f"rfb_{arquivo}", len(linhas))
    ]


def test_o_conjunto_de_colunas_lidas_e_o_que_o_importador_usa_de_fato(
    tmp_path: Path,
) -> None:
    """Põe C1 em cada uma das 30 colunas: só as lidas recusam, as outras são contadas."""
    for coluna in range(30):
        estabs = [_com_c1_em(_estab(1), coluna)]
        arquivos = _arquivos(tmp_path / f"e{coluna}", estabs, _empresas(1))
        if coluna in LIDAS_ESTABELECIMENTOS:
            assert _problemas(lambda a=arquivos: _ler(a)) == {"codificacao_inesperada"}
        else:
            assert _ler(arquivos).c1_em_coluna_nao_usada == (
                ("rfb_estabelecimentos", coluna, 1),
            )
    for coluna in range(7):
        arquivos = _arquivos(
            tmp_path / f"p{coluna}", [_estab(1)], [_com_c1_em(_empresa(1), coluna)]
        )
        if coluna in LIDAS_EMPRESAS:
            assert _problemas(lambda a=arquivos: _ler(a)) == {"codificacao_inesperada"}
        else:
            assert _ler(arquivos).c1_em_coluna_nao_usada == (
                ("rfb_empresas", coluna, 1),
            )


def test_linha_com_numero_de_colunas_errado_e_c1_continua_codificacao_inesperada(
    tmp_path: Path,
) -> None:
    arquivos = _arquivos(tmp_path, [_estab(1)], _empresas(1))
    arquivos["estabelecimentos"].write_bytes(f'"123";"x{C1}y"\n'.encode("iso-8859-1"))

    assert _problemas(lambda: _ler(arquivos)) == {"codificacao_inesperada"}


# ------------------------------- critério 3: NUL e UTF-8 em coluna não lida


@pytest.mark.parametrize(
    "bruto",
    [b"x\x00y", "Ação".encode(), b"\xef\xbb\xbfx"],
    ids=["nul", "utf8_com_acento", "utf8_com_bom"],
)
def test_nul_e_utf8_em_coluna_nao_lida_continuam_recusando(
    tmp_path: Path, bruto: bytes
) -> None:
    # `_estab(2)` tem o nome fantasia vazio: a linha toda fica em ASCII, fora o campo.
    arquivos = _arquivos(tmp_path, [_estab(2)], _empresas(2))
    campos = [f'"{c}"'.encode("iso-8859-1") for c in _estab(2)]
    campos[EMAIL] = b'"' + bruto + b'"'
    arquivos["estabelecimentos"].write_bytes(b";".join(campos) + b"\n")

    erro = _refusa(arquivos)

    assert [(p.codigo, p.tabela, p.linha) for p in erro.problemas] == [
        ("codificacao_inesperada", "rfb_estabelecimentos", 1)
    ]


# --------------------------------- critério 4: o relatório só traz contagens


def test_o_relatorio_so_traz_contagens_e_nunca_o_conteudo_do_campo(
    tmp_path: Path,
) -> None:
    estabs = [_com_c1_em(_estab(1), EMAIL), _com_c1_em(_estab(2), 3)]
    arquivos = _arquivos(tmp_path, estabs, _empresas(1, 2))

    relatorio = _ler(arquivos).c1_em_coluna_nao_usada

    assert relatorio
    for tabela, coluna, total in relatorio:
        assert tabela.startswith("rfb_")
        assert type(coluna) is int and type(total) is int
    texto = repr(relatorio)
    assert MARCADOR not in texto
    assert C1 not in texto and "\\x8f" not in texto and "x8f" not in texto.lower()


def test_a_recusa_por_c1_em_coluna_lida_nao_repete_o_conteudo_do_campo(
    tmp_path: Path,
) -> None:
    estabs = [_com_c1_em(_estab(1), 4)]
    arquivos = _arquivos(tmp_path, estabs, _empresas(1))

    erro = _refusa(arquivos)

    mensagem = f"{erro} {erro.problemas!r}"
    assert "rfb_estabelecimentos" in mensagem
    assert MARCADOR not in mensagem
    assert C1 not in mensagem and "x8f" not in mensagem.lower()


# ------------------------------- a máscara do CPF e os nomes (#129, L-051)


def test_c1_em_coluna_nao_lida_nao_muda_a_mascara_nem_os_nomes(tmp_path: Path) -> None:
    cpf = cpf_sintetico(1)  # verificadores errados de propósito
    individual = _empresa(1, "2135")
    individual[1] = f"Titular Sintetico {cpf}"
    individual_serie = _empresa(2, "2135")
    individual_serie[1] = "Titular Sintetico Serie 123456"
    estab_1 = _com_c1_em(_estab(1), EMAIL)
    estab_1[4] = f"Fantasia {cpf}"
    estab_2 = _com_c1_em(_estab(2), EMAIL)
    estab_2[4] = "Fantasia 123456"
    arquivos = _arquivos(
        tmp_path, [estab_1, estab_2], [_com_c1_em(individual, 3), individual_serie]
    )

    recorte = _ler(arquivos)
    registros = sorted(recorte.estabelecimentos, key=lambda r: r["cnpj"])

    assert registros[0]["nome_empresarial"] == f"Titular Sintetico {CPF_MASCARA}"
    assert registros[0]["nome_fantasia"] == f"Fantasia {CPF_MASCARA}"
    assert registros[1]["nome_empresarial"] == "Titular Sintetico Serie 123456"
    assert registros[1]["nome_fantasia"] == "Fantasia 123456"
    assert recorte.nomes_mascarados == 2
    assert cpf not in repr(recorte.estabelecimentos)
    assert recorte.c1_em_coluna_nao_usada == (
        ("rfb_empresas", 3, 1),
        ("rfb_estabelecimentos", 27, 2),
    )


@pytest.mark.parametrize("coluna", [1, 4])
def test_c1_no_nome_empresarial_ou_fantasia_do_individual_continua_recusando(
    tmp_path: Path, coluna: int
) -> None:
    individual = _empresa(1, "2135")
    estab = _estab(1)
    if coluna == 1:
        individual = _com_c1_em(individual, 1)
    else:
        estab = _com_c1_em(estab, 4)
    arquivos = _arquivos(tmp_path, [estab], [individual])

    assert _problemas(lambda: _ler(arquivos)) == {"codificacao_inesperada"}


def test_a_carga_recusada_por_c1_em_coluna_lida_preserva_o_catalogo_vigente(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "catalogo"
    anterior = publicar(
        raiz,
        estabelecimentos=lote_estabelecimentos(3),
        fonte_estabelecimentos=fonte_rfb("2026-10"),
    )
    foto = arvore(raiz)
    arquivos = _arquivos(tmp_path / "rfb", [_com_c1_em(_estab(1), 4)], _empresas(1))

    with pytest.raises(LoteRecusado):
        importar_rfb(raiz, versao_fonte="2026-11", **arquivos)

    assert versao_atual(raiz) == anterior.versao
    assert arvore(raiz) == foto
