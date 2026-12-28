"""Leitura em lote da RFB por CNPJ, para o histórico de ganhos e perdidos (#543)."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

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


def test_devolve_por_cnpj_as_mesmas_linhas_da_leitura_unitaria(
    catalogo: VersaoCatalogo,
) -> None:
    pedidos = [cnpj_sintetico(n) for n in (6, 1, 3, 7)]
    achados = catalogo.por_cnpjs(pedidos)
    assert set(achados) == {cnpj_sintetico(n) for n in (1, 3, 6)}
    for cnpj, linha in achados.items():
        assert linha == catalogo.por_cnpj(cnpj)


def test_cnpj_repetido_sai_uma_vez(catalogo: VersaoCatalogo) -> None:
    achados = catalogo.por_cnpjs([cnpj_sintetico(2)] * 3)
    assert list(achados) == [cnpj_sintetico(2)]


def test_le_todos_em_uma_consulta(
    catalogo: VersaoCatalogo, monkeypatch: pytest.MonkeyPatch
) -> None:
    consultas: list[str] = []
    executar = catalogo._executar

    def contar(sql: str, tabela: str, parametros: list[Any]) -> list[tuple[Any, ...]]:
        consultas.append(sql)
        return executar(sql, tabela, parametros)

    monkeypatch.setattr(catalogo, "_executar", contar)
    assert len(catalogo.por_cnpjs([cnpj_sintetico(n) for n in range(1, 7)])) == 6
    assert len(consultas) == 1


def test_sem_pedido_nao_consulta(
    catalogo: VersaoCatalogo, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        catalogo, "_executar", lambda *a: pytest.fail("não deveria consultar")
    )
    assert catalogo.por_cnpjs([]) == {}


def test_catalogo_so_com_pontos_do_osm_nao_acha_cnpj(tmp_path: Path) -> None:
    raiz = tmp_path / "so-osm"
    publicar(raiz, pontos_osm=lote_pontos(2), fonte_pontos_osm=FONTE_OSM)
    with abrir(raiz) as versao:
        assert versao.por_cnpjs([cnpj_sintetico(1)]) == {}


@pytest.mark.parametrize(
    "valor",
    [None, "", 90000001, cnpj_sintetico(1)[:13], cnpj_sintetico(1)[:13] + "٣"],
    ids=["ausente", "vazio", "numero", "13", "arabico"],
)
def test_um_valor_invalido_recusa_o_lote_sem_repetir_o_valor(
    catalogo: VersaoCatalogo, valor: object
) -> None:
    with pytest.raises(ParametroInvalido) as erro:
        catalogo.por_cnpjs([cnpj_sintetico(1), valor])  # type: ignore[list-item]
    assert str(erro.value) == "`cnpj` deve ter 14 dígitos."


def test_versao_fechada_recusa_o_lote(catalogo: VersaoCatalogo) -> None:
    catalogo.fechar()
    with pytest.raises(ParametroInvalido):
        catalogo.por_cnpjs([cnpj_sintetico(1)])
