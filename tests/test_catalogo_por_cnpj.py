"""Leitura de uma linha da RFB por CNPJ, sobre um catálogo sintético publicado no teste (#355)."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from catalogo_sintetico import (
    FONTE_OSM,
    FONTE_RFB,
    cnpj_sintetico,
    lote_estabelecimentos,
    lote_pontos,
)
from raio_x.catalogo import ParametroInvalido, VersaoCatalogo, abrir, publicar


@pytest.fixture
def catalogo(tmp_path: Path) -> Iterator[VersaoCatalogo]:
    publicar(
        tmp_path / "catalogo",
        estabelecimentos=lote_estabelecimentos(6),
        fonte_estabelecimentos=FONTE_RFB,
        pontos_osm=lote_pontos(2),
        fonte_pontos_osm=FONTE_OSM,
    )
    with abrir(tmp_path / "catalogo") as versao:
        yield versao


@pytest.mark.parametrize("n", [1, 3, 6], ids=["primeira", "do_meio", "ultima"])
def test_devolve_a_mesma_linha_da_consulta_paginada(
    catalogo: VersaoCatalogo, n: int
) -> None:
    linhas = {e.cnpj: e for e in catalogo.estabelecimentos().itens}
    achada = catalogo.por_cnpj(cnpj_sintetico(n))
    assert achada is not None
    assert achada == linhas[cnpj_sintetico(n)]


def test_cnpj_fora_do_catalogo_e_ausencia(catalogo: VersaoCatalogo) -> None:
    assert catalogo.por_cnpj(cnpj_sintetico(7)) is None


def test_catalogo_so_com_pontos_do_osm_nao_tem_cnpj(tmp_path: Path) -> None:
    raiz = tmp_path / "so-osm"
    publicar(raiz, pontos_osm=lote_pontos(2), fonte_pontos_osm=FONTE_OSM)
    with abrir(raiz) as versao:
        assert versao.por_cnpj(cnpj_sintetico(1)) is None


@pytest.mark.parametrize(
    "valor",
    [
        None,
        "",
        90000001,
        cnpj_sintetico(1)[:13],
        cnpj_sintetico(1) + "0",
        f" {cnpj_sintetico(1)}",
        cnpj_sintetico(1)[:8] + "/" + cnpj_sintetico(1)[9:],
        cnpj_sintetico(1)[:13] + "٣",
    ],
    ids=["ausente", "vazio", "numero", "13", "15", "espaco", "pontuado", "arabico"],
)
def test_valor_que_nao_e_cnpj_e_recusado_sem_ser_repetido(
    catalogo: VersaoCatalogo, valor: object
) -> None:
    with pytest.raises(ParametroInvalido) as erro:
        catalogo.por_cnpj(valor)  # type: ignore[arg-type]
    assert str(erro.value) == "`cnpj` deve ter 14 dígitos."


def test_versao_fechada_recusa_a_leitura(catalogo: VersaoCatalogo) -> None:
    catalogo.fechar()
    with pytest.raises(ParametroInvalido):
        catalogo.por_cnpj(cnpj_sintetico(1))
