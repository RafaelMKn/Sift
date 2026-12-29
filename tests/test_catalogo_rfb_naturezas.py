"""Natureza jurídica e máscara na leitura da RFB (#184, #572).

A máscara vale para toda natureza jurídica, então a leitura mascara os nomes sem precisar
saber a natureza antes e lê o arquivo de empresas uma vez, depois dos estabelecimentos. Aqui:

- com os dois arquivos ruins, a recusa é a dos estabelecimentos;
- as contagens de lote são as de uma leitura de cada arquivo;
- o CNPJ básico fora do padrão de 8 dígitos ASCII sai mascarado como qualquer outro.
"""

from __future__ import annotations

from math import ceil
from pathlib import Path

import pytest
from test_catalogo_rfb import _csv, _empresa, _escrever_basicos, _estab
from test_catalogo_rfb_cpf import cpf_sintetico

from raio_x.catalogo import rfb as modulo_rfb
from raio_x.catalogo.erros import LoteRecusado
from raio_x.catalogo.rfb import recorte_rfb_em_disco


def test_issue_184_com_dois_arquivos_ruins_a_recusa_continua_a_dos_estabelecimentos(
    tmp_path: Path,
) -> None:
    arquivos = _escrever_basicos(tmp_path, [_estab(1)], [_empresa(1)])
    arquivos["estabelecimentos"].write_bytes(_csv([_estab(1)[:-1]]))
    arquivos["empresas"].write_bytes(_csv([_empresa(1)[:-1]]))
    with pytest.raises(LoteRecusado) as recusa, recorte_rfb_em_disco(**arquivos):  # type: ignore[arg-type]
        pass
    (problema,) = recusa.value.problemas
    assert (problema.codigo, problema.tabela) == (
        "colunas_inesperadas",
        "rfb_estabelecimentos",
    )


def test_issue_184_as_contagens_de_lotes_sao_as_de_uma_leitura_por_arquivo(
    tmp_path: Path,
) -> None:
    arquivos = _escrever_basicos(
        tmp_path / "rfb",
        [_estab(n) for n in range(1, 8)],
        [_empresa(n) for n in range(1, 8)],
    )
    linhas = [len(c.read_bytes().splitlines()) for c in arquivos.values()]
    with recorte_rfb_em_disco(**arquivos, tamanho_lote=3) as recorte:  # type: ignore[arg-type]
        assert recorte.lotes_lidos == sum(ceil(n / 3) for n in linhas)
        assert (recorte.maior_lote, recorte.total) == (3, 7)


# ------------------------- CNPJ básico fora do padrão de 8 dígitos ASCII (L-089, L-098)

FORA_DO_PADRAO = "1234567²"  # oito caracteres que `isdigit` aceita, mas não são ASCII
NUMERO = cpf_sintetico(1)  # verificadores errados (o gerador confere)


def _fantasia_publicada(pasta: Path, basico: str, natureza: str) -> tuple[str, int]:
    """Nome fantasia publicado e `nomes_mascarados` da leitura de um estabelecimento."""
    estabelecimento, empresa = _estab(1), _empresa(1, natureza)
    estabelecimento[0] = empresa[0] = basico
    estabelecimento[4] = f"Loja {NUMERO} Alfa"
    arquivos = _escrever_basicos(pasta, [estabelecimento], [empresa])
    with recorte_rfb_em_disco(**arquivos, tamanho_lote=3) as recorte:  # type: ignore[arg-type]
        (registro,) = list(recorte.registros())
        return str(registro["nome_fantasia"]), recorte.nomes_mascarados


MASCARADO = "Loja " + modulo_rfb.CPF_MASCARA + " Alfa"


def test_issue_184_estabelecimento_de_basico_fora_do_padrao_sai_mascarado_e_contado(
    tmp_path: Path,
) -> None:
    assert _fantasia_publicada(tmp_path / "a", FORA_DO_PADRAO, "2062") == (MASCARADO, 1)
    assert _fantasia_publicada(tmp_path / "b", FORA_DO_PADRAO, "2135") == (MASCARADO, 1)


def test_issue_572_basico_de_8_digitos_ascii_sai_mascarado_em_qualquer_natureza(
    tmp_path: Path,
) -> None:
    assert _fantasia_publicada(tmp_path / "a", "12345678", "2062") == (MASCARADO, 1)
    assert _fantasia_publicada(tmp_path / "b", "12345678", "2135") == (MASCARADO, 1)
