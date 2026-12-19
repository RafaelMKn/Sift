"""Matriz de sinais da descoberta: aviso, esgotamento de orçamento e fim da leitura (#153).

Cada linha da matriz fixa o que a saída promete em `docs/engenharia/discovery.md` para um
catálogo sintético pequeno, dois municípios e a leitura parando por meta, por orçamento ou
no fim das fontes (L-013, L-058 e L-060).
"""

from collections.abc import Callable
from pathlib import Path

import pytest
from catalogo_sintetico import (
    FONTE_OSM,
    FONTE_RFB,
    cnpj_sintetico,
    estabelecimento,
    ponto_osm,
)
from discovery_sintetico import WS, ArmazenamentoFalso, plano

from raio_x.catalogo import VersaoCatalogo, abrir, publicar
from raio_x.discovery import (
    AdaptadorCatalogo,
    Descoberta,
    Descobridor,
    ResolvedorDeEmpresas,
)

AVISO = "catalogo:osm_nao_consultado_com_cnae"
MUNICIPIOS = ["9001", "9002"]
ALFA = 10  # município 9001, CNAE 4751201
BETA = 15  # município 9002, CNAE 4751201
PONTO_BETA = 1  # ponto do OSM no município 9002

Montar = Callable[..., Descoberta]


@pytest.fixture
def montar(tmp_path: Path) -> Montar:
    """Publica um catálogo com os registros pedidos e roda a descoberta sobre ele."""
    abertos: list[VersaoCatalogo] = []

    def _montar(
        rfb: tuple[int, ...], osm: tuple[int, ...] = (), **sobre: object
    ) -> Descoberta:
        pasta = tmp_path / f"catalogo-{len(abertos)}"
        # O catálogo recusa lote vazio: só publica a fonte que tem registro.
        fontes: dict[str, object] = {}
        if rfb:
            fontes |= {
                "estabelecimentos": [estabelecimento(n) for n in rfb],
                "fonte_estabelecimentos": FONTE_RFB,
            }
        if osm:
            fontes |= {
                "pontos_osm": [ponto_osm(n) for n in osm],
                "fonte_pontos_osm": FONTE_OSM,
            }
        publicar(pasta, **fontes)  # type: ignore[arg-type]
        catalogo = abrir(pasta)
        abertos.append(catalogo)
        resolvedor = ResolvedorDeEmpresas(ArmazenamentoFalso(), WS)  # type: ignore[arg-type]
        descobridor = Descobridor([AdaptadorCatalogo(catalogo)], resolvedor)
        return descobridor.descobrir(plano(municipios=MUNICIPIOS, **sobre))

    yield _montar  # type: ignore[misc]
    for catalogo in abertos:
        catalogo.fechar()


def _excluir(*ns: int) -> list[str]:
    return [f"cnpj:{cnpj_sintetico(n)}" for n in ns]


def _sinais(d: Descoberta) -> tuple[int, int, bool, tuple[str, ...]]:
    return (len(d.candidatos), d.contagens.lidos, d.orcamento_esgotado, d.avisos)


# (rfb, osm, meta, orçamento, excluídos, candidatos, lidos, esgotado)
COM_CNAE = [
    pytest.param((ALFA,), (), 1, 1, (), 1, 1, False, id="meta-no-primeiro-registro"),
    pytest.param(
        (ALFA,), (), 1, 1, (ALFA,), 0, 1, False, id="unico-excluido-sem-mais-nada"
    ),
    pytest.param(
        (ALFA, BETA), (), 1, 1, (ALFA,), 0, 1, True, id="excluido-e-ha-o-que-ler"
    ),
    pytest.param((ALFA, BETA), (), 2, 5, (), 2, 2, False, id="meta-antes-do-orcamento"),
    pytest.param((ALFA,), (), 2, 10, (), 1, 1, False, id="fim-das-fontes"),
    pytest.param(
        (ALFA, BETA), (), 2, 2, (ALFA,), 1, 2, False, id="orcamento-gasto-no-ultimo"
    ),
    pytest.param((BETA,), (), 1, 1, (), 1, 1, False, id="primeira-combinacao-vazia"),
    pytest.param(
        (ALFA,), (PONTO_BETA,), 1, 1, (ALFA,), 0, 1, False, id="osm-fora-com-cnae"
    ),
]


@pytest.mark.parametrize(
    ("rfb", "osm", "meta", "orcamento", "excluidos", "candidatos", "lidos", "esgotado"),
    COM_CNAE,
)
def test_issue_153_com_cnae_o_aviso_do_osm_sai_em_toda_parada(
    montar: Montar,
    rfb: tuple[int, ...],
    osm: tuple[int, ...],
    meta: int,
    orcamento: int,
    excluidos: tuple[int, ...],
    candidatos: int,
    lidos: int,
    esgotado: bool,
) -> None:
    d = montar(
        rfb,
        osm,
        cnaes=["4751201"],
        meta=meta,
        orcamento=orcamento,
        exclusoes=_excluir(*excluidos),
    )
    assert _sinais(d) == (candidatos, lidos, esgotado, (AVISO,))


# Sem CNAE o OSM é consultado: nenhum aviso, e o que resta no OSM conta como "há o que ler".
SEM_CNAE = [
    pytest.param((ALFA,), (), 1, 1, (), 1, 1, False, id="meta-no-primeiro-registro"),
    pytest.param(
        (ALFA,), (), 1, 1, (ALFA,), 0, 1, False, id="unico-excluido-sem-mais-nada"
    ),
    pytest.param(
        (ALFA, BETA), (), 1, 1, (ALFA,), 0, 1, True, id="excluido-e-ha-o-que-ler"
    ),
    pytest.param(
        (ALFA,), (PONTO_BETA,), 1, 1, (ALFA,), 0, 1, True, id="resta-ponto-do-osm"
    ),
    pytest.param(
        (ALFA,), (PONTO_BETA,), 2, 2, (), 2, 2, False, id="le-rfb-e-osm-ate-o-fim"
    ),
    pytest.param((), (PONTO_BETA,), 1, 1, (), 1, 1, False, id="so-osm-em-combo-tardia"),
]


@pytest.mark.parametrize(
    ("rfb", "osm", "meta", "orcamento", "excluidos", "candidatos", "lidos", "esgotado"),
    SEM_CNAE,
)
def test_issue_153_sem_cnae_nao_ha_aviso_e_o_esgotamento_exige_o_que_ler(
    montar: Montar,
    rfb: tuple[int, ...],
    osm: tuple[int, ...],
    meta: int,
    orcamento: int,
    excluidos: tuple[int, ...],
    candidatos: int,
    lidos: int,
    esgotado: bool,
) -> None:
    d = montar(rfb, osm, meta=meta, orcamento=orcamento, exclusoes=_excluir(*excluidos))
    assert _sinais(d) == (candidatos, lidos, esgotado, ())


def test_issue_153_cursor_da_pagina_so_aponta_para_combinacao_com_registro(
    tmp_path: Path,
) -> None:
    pasta = tmp_path / "um-so"
    publicar(
        pasta,
        estabelecimentos=[estabelecimento(ALFA)],
        fonte_estabelecimentos=FONTE_RFB,
    )
    with abrir(pasta) as catalogo:
        adaptador = AdaptadorCatalogo(catalogo)
        p = plano(municipios=MUNICIPIOS, cnaes=["4751201"], meta=5, orcamento=5)
        primeira = adaptador.discover(p, limite=1, apos=None)
        assert (len(primeira.itens), primeira.lidos) == (1, 1)
        assert primeira.proximo is None  # a segunda combinação não tem registro
        assert primeira.avisos == (AVISO,)


def test_issue_153_filtro_sem_registro_devolve_vazio_sem_esgotar_e_com_aviso(
    montar: Montar,
) -> None:
    d = montar((ALFA,), cnaes=["8630504"], meta=1, orcamento=5)
    assert _sinais(d) == (0, 0, False, (AVISO,))
