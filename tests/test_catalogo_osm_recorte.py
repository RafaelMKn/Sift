"""OSM: a integridade só vale para a relação que toca o recorte do RJ (#165).

Extratos sintéticos (coordenadas fictícias, ids sem relação com o OSM real). A fronteira
sintética de `test_catalogo_osm` tem caixa envolvente de longitude -44 a -40 e latitude
-23,5 a -21. Fora dela, nada conta.
"""

from __future__ import annotations

import gc
import tempfile
import tracemalloc
from collections.abc import Callable
from pathlib import Path
from typing import Any

import osmium
import pytest
from catalogo_sintetico import FONTE_RFB, arvore, lote_estabelecimentos
from test_catalogo_osm import (
    ESPERADOS,
    No,
    Relacao,
    Via,
    _anel,
    _fronteira,
    _objetos,
    extrato_xml,
)

from raio_x.catalogo import publicar
from raio_x.catalogo import osm as modulo_osm
from raio_x.catalogo.osm import (
    ExtratoInvalido,
    RelatorioOsm,
    importar_pontos_osm,
    ler_extrato,
    ler_pontos,
    reduzir_para_o_recorte,
)

DENTRO = (-43.3, -22.3, -43.1, -22.1)  # dentro do L da fronteira
FORA = (-35.3, -22.3, -35.1, -22.1)  # fora da caixa da UF
NA_CAIXA_FORA_DO_L = (-41.6, -21.6, -41.4, -21.4)  # na caixa, mas fora do polígono
DENTISTA = {"type": "multipolygon", "amenity": "dentist"}
Pedaco = tuple[list[No], list[Via], list[Relacao]]
Defeito = Callable[[Pedaco, int], Pedaco]


def relacao_quadrada(base: int, caixa: tuple[float, float, float, float]) -> Pedaco:
    """Relação da lista com uma via externa fechada: nós `base`.., via `base+10`, relação `base+20`."""
    nos, via = _anel(base, caixa)
    membros = [("way", via[0], "outer")]
    return nos, [via], [(base + 20, membros, dict(DENTISTA))]


def com_anel_aberto(pedaco: Pedaco, base: int) -> Pedaco:
    nos, (via,), relacoes = pedaco
    return nos, [(via[0], via[1][:-1], via[2])], relacoes


def com_no_ausente(pedaco: Pedaco, base: int) -> Pedaco:
    nos, (via,), relacoes = pedaco
    refs = [99999 if r == base + 1 else r for r in via[1]]
    return nos, [(via[0], refs, via[2])], relacoes


def com_via_interna_ausente(pedaco: Pedaco, base: int) -> Pedaco:
    nos, vias, (relacao,) = pedaco
    membros = [*relacao[1], ("way", 99998, "inner")]
    return nos, vias, [(relacao[0], membros, relacao[2])]


def sem_a_via_externa(pedaco: Pedaco, base: int) -> Pedaco:
    """A via-membro some do extrato; os nós dela ficam, soltos."""
    nos, _, relacoes = pedaco
    return nos, [], relacoes


def sem_membros(pedaco: Pedaco, base: int) -> Pedaco:
    nos, vias, (relacao,) = pedaco
    return nos, vias, [(relacao[0], [], relacao[2])]


DEFEITOS: dict[str, Defeito] = {
    "anel_aberto": com_anel_aberto,
    "no_ausente": com_no_ausente,
    "via_interna_ausente": com_via_interna_ausente,
    "sem_a_via_externa": sem_a_via_externa,
    "sem_membros": sem_membros,
}
# Defeito que deixa pelo menos um nó conhecido de uma via-membro: a relação toca o
# recorte quando esse nó está na caixa. Sem via-membro conhecida, nenhum nó é conhecido.
DEFEITOS_COM_NO_CONHECIDO = ("anel_aberto", "no_ausente", "via_interna_ausente")


def escrever_com(
    pasta: Path, *pedacos: Pedaco, nome: str = "rj.osm", fronteira: bool = True
) -> Path:
    """Extrato base de `test_catalogo_osm`, mais os pedaços (nós, vias, relações)."""
    nos, vias, relacoes = _objetos()
    if fronteira:
        nos_f, vias_f, rel_f = _fronteira()
        nos, vias, relacoes = nos + nos_f, vias + vias_f, [*relacoes, rel_f]
    for mais_nos, mais_vias, mais_relacoes in pedacos:
        nos, vias, relacoes = nos + mais_nos, vias + mais_vias, relacoes + mais_relacoes
    caminho = pasta / nome
    caminho.write_text(extrato_xml(nos, vias, relacoes), encoding="utf-8")
    return caminho


def pasta_do(extrato: Path) -> Path:
    """Pasta onde `_ler_fronteira` grava o índice de localizações do teste."""
    return extrato.parent


def chaves(pontos: list[dict[str, Any]]) -> set[tuple[str, int]]:
    return {(p["tipo_objeto"], p["osm_id"]) for p in pontos}


def varias_dentro(inicio: int, quantas: int) -> Pedaco:
    """`quantas` relações completas dentro do recorte, de `inicio` em passos de 30."""
    nos: list[No] = []
    vias: list[Via] = []
    relacoes: list[Relacao] = []
    for i in range(quantas):
        n, v, r = relacao_quadrada(inicio + 30 * i, DENTRO)
        nos, vias, relacoes = nos + n, vias + v, relacoes + r
    return nos, vias, relacoes


def quebrada(
    base: int, defeito: str, caixa: tuple[float, float, float, float]
) -> Pedaco:
    return DEFEITOS[defeito](relacao_quadrada(base, caixa), base)


def varias_fora(inicio: int, quantas: int) -> Pedaco:
    """`quantas` relações da lista inteiramente fora da caixa, cada uma com nós próprios.

    Alterna a completa e as quebradas (`anel_aberto`, `sem_membros`, `no_ausente`).
    """
    variedade = [None, "anel_aberto", "sem_membros", "no_ausente"]
    nos: list[No] = []
    vias: list[Via] = []
    relacoes: list[Relacao] = []
    for i in range(quantas):
        base, defeito = inicio + 30 * i, variedade[i % len(variedade)]
        n, v, r = (
            relacao_quadrada(base, FORA)
            if defeito is None
            else quebrada(base, defeito, FORA)
        )
        nos, vias, relacoes = nos + n, vias + v, relacoes + r
    return nos, vias, relacoes


# ------------------------------------------- critério 1: fora do recorte não recusa


@pytest.mark.parametrize("defeito", sorted(DEFEITOS))
def test_issue_165_relacao_incompleta_fora_do_recorte_nao_recusa_e_e_contada(
    tmp_path: Path, defeito: str
) -> None:
    extrato = escrever_com(tmp_path, quebrada(1000, defeito, FORA))
    # O código anterior recusava o extrato todo com `geometria_incompleta`.
    assert chaves(ler_pontos(extrato)) == set(ESPERADOS)
    leitura = ler_extrato(extrato)
    assert chaves(leitura.pontos) == set(ESPERADOS)
    # A 401 do extrato base (completa, fora) e a nova: nenhuma toca a caixa da UF.
    assert leitura.relatorio == RelatorioOsm(
        relacoes_ignoradas_fora_do_recorte=2,
        relacoes_descartadas_incompletas=0,
        pontos_sem_municipio=len(ESPERADOS),
    )


def test_relacao_completa_fora_do_recorte_e_ignorada_sem_publicar_ponto(
    tmp_path: Path,
) -> None:
    leitura = ler_extrato(escrever_com(tmp_path))
    assert ("relation", 401) not in chaves(leitura.pontos)
    assert leitura.relatorio == RelatorioOsm(1, 0, pontos_sem_municipio=len(ESPERADOS))


def test_relacao_cortada_pela_borda_do_extrato_fora_do_recorte_e_ignorada(
    tmp_path: Path,
) -> None:
    # Duas vias externas; a segunda não veio no extrato. Os nós conhecidos estão fora da
    # caixa da UF: a relação não toca o recorte e o membro desconhecido não a recusa.
    nos, via = _anel(1000, FORA)
    relacao: Relacao = (
        1020,
        [("way", via[0], "outer"), ("way", 99998, "outer")],
        dict(DENTISTA),
    )
    extrato = escrever_com(tmp_path, (nos, [via], [relacao]))
    leitura = ler_extrato(extrato)
    assert chaves(leitura.pontos) == set(ESPERADOS)
    assert leitura.relatorio == RelatorioOsm(2, 0, pontos_sem_municipio=len(ESPERADOS))


# ------------------------------------- critério 2: dentro do recorte, descarta e teto


@pytest.mark.parametrize("defeito", DEFEITOS_COM_NO_CONHECIDO)
def test_relacao_incompleta_que_toca_o_recorte_e_descartada_e_contada(
    tmp_path: Path, defeito: str
) -> None:
    # 99 completas dentro e a quebrada: 100 relações da lista tocam o recorte (a 400 do
    # extrato base inclusive) e 1 delas é descartada, o limite de 1%.
    extrato = escrever_com(
        tmp_path, varias_dentro(2000, 98), quebrada(1000, defeito, DENTRO)
    )
    leitura = ler_extrato(extrato)
    achados = chaves(leitura.pontos)
    assert ("relation", 1020) not in achados  # nunca um ponto de área parcial
    assert {("relation", 400)} | {
        ("relation", 2020 + 30 * i) for i in range(98)
    } <= achados
    assert len(achados) == len(ESPERADOS) + 98
    assert leitura.relatorio == RelatorioOsm(
        relacoes_ignoradas_fora_do_recorte=1,
        relacoes_descartadas_incompletas=1,
        pontos_sem_municipio=len(ESPERADOS) + 98,
    )


@pytest.mark.parametrize("defeito", DEFEITOS_COM_NO_CONHECIDO)
def test_descartadas_acima_de_1_por_cento_recusam_com_geometria_incompleta(
    tmp_path: Path, defeito: str
) -> None:
    # 97 completas, a 400 do extrato base e 2 quebradas: 100 tocam e 2 (2%) caem.
    extrato = escrever_com(
        tmp_path,
        varias_dentro(2000, 97),
        quebrada(1000, defeito, DENTRO),
        quebrada(1100, defeito, DENTRO),
    )
    with pytest.raises(ExtratoInvalido) as erro:
        ler_extrato(extrato)
    assert erro.value.motivo == "geometria_incompleta"
    with pytest.raises(ExtratoInvalido):
        ler_pontos(extrato)


def test_o_limite_de_1_por_cento_conta_so_as_que_tocam_o_recorte(
    tmp_path: Path,
) -> None:
    # 1 de 100 passa mesmo com 50 incompletas fora do recorte: elas não entram na conta.
    fora = [quebrada(5000 + 30 * i, "anel_aberto", FORA) for i in range(50)]
    extrato = escrever_com(
        tmp_path, varias_dentro(2000, 98), quebrada(1000, "anel_aberto", DENTRO), *fora
    )
    relatorio = ler_extrato(extrato).relatorio
    assert relatorio == RelatorioOsm(
        relacoes_ignoradas_fora_do_recorte=51,
        relacoes_descartadas_incompletas=1,
        pontos_sem_municipio=len(ESPERADOS) + 98,
    )


def test_uma_incompleta_entre_poucas_que_tocam_recusa(tmp_path: Path) -> None:
    # Na pior proporção possível: a única relação que toca o recorte é a quebrada.
    nos, vias, relacoes = _objetos()
    nos_f, vias_f, rel_f = _fronteira()
    nos_q, vias_q, rel_q = quebrada(1000, "anel_aberto", DENTRO)
    sem_400 = [r for r in relacoes if r[0] != 400]
    extrato = tmp_path / "so-uma.osm"
    extrato.write_text(
        extrato_xml(
            nos + nos_f + nos_q, vias + vias_f + vias_q, [*sem_400, rel_f, *rel_q]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ExtratoInvalido) as erro:
        ler_extrato(extrato)
    assert erro.value.motivo == "geometria_incompleta"


def test_relacao_que_toca_a_caixa_mas_fica_fora_do_poligono_conta_como_tocando(
    tmp_path: Path,
) -> None:
    # O critério é a caixa envolvente, não o polígono: a quebrada abaixo toca a caixa,
    # então é descartada (e conta), mesmo com o centro fora do L da fronteira.
    extrato = escrever_com(
        tmp_path,
        varias_dentro(2000, 98),
        quebrada(1000, "anel_aberto", NA_CAIXA_FORA_DO_L),
    )
    assert ler_extrato(extrato).relatorio == RelatorioOsm(
        1, 1, pontos_sem_municipio=len(ESPERADOS) + 98
    )


def test_relacao_completa_na_caixa_e_fora_do_poligono_nao_vira_ponto(
    tmp_path: Path,
) -> None:
    extrato = escrever_com(tmp_path, relacao_quadrada(1000, NA_CAIXA_FORA_DO_L))
    leitura = ler_extrato(extrato)
    assert chaves(leitura.pontos) == set(ESPERADOS)
    assert leitura.relatorio == RelatorioOsm(1, 0, pontos_sem_municipio=len(ESPERADOS))


def test_relacao_com_membro_desconhecido_e_no_conhecido_na_caixa_e_descartada(
    tmp_path: Path,
) -> None:
    # O inverso do corte pela borda: os nós conhecidos estão na caixa e falta uma via.
    # Não há como provar que a relação não toca o recorte, então vale a integridade.
    nos, via = _anel(1000, DENTRO)
    relacao: Relacao = (
        1020,
        [("way", via[0], "outer"), ("way", 99998, "outer")],
        dict(DENTISTA),
    )
    extrato = escrever_com(tmp_path, (nos, [via], [relacao]), varias_dentro(2000, 98))
    leitura = ler_extrato(extrato)
    assert ("relation", 1020) not in chaves(leitura.pontos)
    assert leitura.relatorio == RelatorioOsm(
        1, 1, pontos_sem_municipio=len(ESPERADOS) + 98
    )


@pytest.mark.parametrize("defeito", ["sem_a_via_externa", "sem_membros"])
def test_relacao_sem_nenhum_no_conhecido_nao_toca_o_recorte_e_e_ignorada(
    tmp_path: Path, defeito: str
) -> None:
    # Regra: "toca" exige um nó de posição conhecida na caixa. Relação sem via conhecida
    # não tem nó algum, então é ignorada e contada, e nunca vira ponto.
    extrato = escrever_com(tmp_path, quebrada(1000, defeito, DENTRO))
    leitura = ler_extrato(extrato)
    assert chaves(leitura.pontos) == set(ESPERADOS)
    assert leitura.relatorio == RelatorioOsm(2, 0, pontos_sem_municipio=len(ESPERADOS))


def test_extrato_recusado_pela_relacao_nao_toca_o_catalogo_publicado(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "catalogo"
    publicar(
        raiz,
        estabelecimentos=lote_estabelecimentos(2),
        fonte_estabelecimentos=FONTE_RFB,
    )
    antes = arvore(raiz)
    extrato = escrever_com(tmp_path, quebrada(1000, "anel_aberto", DENTRO))
    with pytest.raises(ExtratoInvalido) as erro:
        importar_pontos_osm(raiz, extrato, versao_fonte="2026-12-01")
    assert erro.value.motivo == "geometria_incompleta"
    assert arvore(raiz) == antes


# ------------------------------- critério 3: a fronteira continua inteira e única


@pytest.mark.parametrize(
    "defeito", [*sorted(DEFEITOS), "nenhum"], ids=lambda d: f"com_{d}_fora"
)
def test_sem_fronteira_a_relacao_fora_do_recorte_nao_salva_o_extrato(
    tmp_path: Path, defeito: str
) -> None:
    pedaco = (
        relacao_quadrada(1000, FORA)
        if defeito == "nenhum"
        else quebrada(1000, defeito, FORA)
    )
    extrato = escrever_com(tmp_path, pedaco, fronteira=False)
    with pytest.raises(ExtratoInvalido) as erro:
        ler_extrato(extrato)
    assert erro.value.motivo == "fronteira_da_uf_ausente"


def test_fronteira_repetida_continua_recusando_com_relacoes_ignoradas(
    tmp_path: Path,
) -> None:
    nos_f, vias_f, rel_f = _fronteira()
    repetida: Relacao = (9001, rel_f[1], rel_f[2])
    nos, vias, relacoes = _objetos()
    fora = quebrada(1000, "anel_aberto", FORA)
    extrato = tmp_path / "repetida.osm"
    extrato.write_text(
        extrato_xml(
            nos + nos_f + fora[0],
            vias + vias_f + fora[1],
            [*relacoes, rel_f, repetida, *fora[2]],
        ),
        encoding="utf-8",
    )
    with pytest.raises(ExtratoInvalido) as erro:
        ler_extrato(extrato)
    assert erro.value.motivo == "fronteira_da_uf_repetida"


# ----------------------------- critério 4: o que fica guardado da leitura do extrato


def _ids_do_reduzido(caminho: Path) -> dict[str, set[int]]:
    ids: dict[str, set[int]] = {"node": set(), "way": set(), "relation": set()}
    for objeto in osmium.FileProcessor(str(caminho)):
        tipo = "node" if objeto.is_node() else "way" if objeto.is_way() else "relation"
        ids[tipo].add(objeto.id)
    return ids


def test_nos_de_fora_do_retangulo_nao_sao_guardados(tmp_path: Path) -> None:
    nos_extra: list[No] = [
        (6000, -35.0, -22.0, {}),  # fora, sem etiqueta
        (6001, -43.0, -22.0, {}),  # na caixa, sem etiqueta e sem via
        (6002, -30.5, -10.0, {}),  # fora, de uma via sem etiqueta
        (6003, -30.6, -10.1, {}),
        (6004, -20.0, -5.0, {"shop": "supermarket"}),  # fora, etiqueta fora da lista
        (6005, -35.5, -22.5, {"amenity": "clinic"}),  # fora, da lista
    ]
    via_solta: Via = (6100, [6002, 6003], {"highway": "path"})
    extrato = escrever_com(tmp_path, (nos_extra, [via_solta], []))
    caixa = modulo_osm._ler_fronteira(extrato, pasta_do(extrato)).caixa  # noqa: SLF001
    assert (caixa.oeste, caixa.sul, caixa.leste, caixa.norte) == (
        -44.0,
        -23.5,
        -40.0,
        -21.0,
    )

    reduzido = tmp_path / "reduzido.osm.pbf"
    reduzir_para_o_recorte(extrato, reduzido, caixa, reduzido.parent)
    ids = _ids_do_reduzido(reduzido)

    # Nenhum nó solto de fora, nem o da lista que fica fora da caixa, nem o sem etiqueta
    # dentro dela, nem os da via e da relação da lista que ficam inteiras fora da caixa
    # (320 e 360): só entram os nós da lista na caixa e os das vias e relações que tocam.
    for fora in (20, 30, 31, 32, 6000, 6001, 6002, 6003, 6004, 6005):
        assert fora not in ids["node"]
    for fora in (320, 321, 322, 323, 360, 361, 362, 363):
        assert fora not in ids["node"]
    assert {10, 11, 12, 13, 14, 21, 22, 23} <= ids["node"]  # da lista, na caixa
    assert {300, 301, 302, 303} <= ids["node"]  # via da lista que toca a caixa
    assert {340, 341, 342, 343} <= ids["node"]  # relação da lista que toca a caixa
    assert ids["way"] == {310, 350}  # a 330 (da lista, fora) e a 6100 não entram
    assert ids["relation"] == {400}  # a 401 está fora da caixa
    # Nada além do esperado: 8 nós da lista na caixa e 4 por via da lista (310) ou
    # relação (400) que toca a caixa.
    assert len(ids["node"]) == 8 + 4 * 2


VOLUMES_EXTERNOS = (0, 25, 250)


def _guardado_com(pasta: Path, quantas: int) -> tuple[dict[str, set[int]], int | None]:
    """Ids do extrato reduzido e as ignoradas, com o RJ fixo e `quantas` relações de fora."""
    pasta.mkdir()
    extrato = escrever_com(pasta, varias_fora(100000, quantas))
    caixa = modulo_osm._ler_fronteira(extrato, pasta_do(extrato)).caixa  # noqa: SLF001
    reduzido = pasta / "reduzido.osm.pbf"
    ignoradas = reduzir_para_o_recorte(extrato, reduzido, caixa, reduzido.parent)
    return _ids_do_reduzido(reduzido), ignoradas


@pytest.mark.parametrize("quantas", VOLUMES_EXTERNOS)
def test_issue_165_o_extrato_reduzido_nao_cresce_com_as_relacoes_de_fora(
    tmp_path: Path, quantas: int
) -> None:
    # O conteúdo do RJ é o mesmo; só varia o volume de relações da lista inteiramente
    # fora da caixa, cada uma com os nós dela. O que fica guardado (e vai para o índice
    # de localizações e para a validação) não pode crescer com esse volume (L-065).
    base, _ = _guardado_com(tmp_path / "base", 0)
    guardado, ignoradas = _guardado_com(tmp_path / "com-fora", quantas)
    assert guardado == base
    assert len(guardado["node"]) == 8 + 4 * 2  # só o RJ: nenhum nó das de fora
    assert ignoradas == 1 + quantas  # a 401 do extrato base e as de fora


def test_pico_de_alocacoes_python_nao_cresce_com_as_relacoes_de_fora(
    tmp_path: Path,
) -> None:
    # O mesmo RJ lido com 0 e com 250 relações de fora (1.000 nós a mais no extrato). O
    # pico do Python passava de 49 KB para 276 KB (+227 KB); agora fica no mesmo patamar
    # (alguns KB de diferença). A margem de 100 KB cobre a variação da coleta de lixo; a
    # prova exata é o conjunto guardado do teste acima.
    # Mede só alocações do Python: o índice do Pyosmium é do DevOps, na #116 (L-013).
    def pico(quantas: int) -> int:
        pasta = tmp_path / f"pico{quantas}"
        pasta.mkdir()
        extrato = escrever_com(pasta, varias_fora(100000, quantas))
        gc.collect()
        tracemalloc.start()
        try:
            ler_extrato(extrato)
            return tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()

    sem_fora, com_fora = pico(0), pico(250)
    assert com_fora < sem_fora + 100_000


@pytest.mark.parametrize("quantas", VOLUMES_EXTERNOS)
def test_relacoes_de_fora_sao_contadas_sem_mudar_os_pontos(
    tmp_path: Path, quantas: int
) -> None:
    extrato = escrever_com(tmp_path, varias_fora(100000, quantas))
    leitura = ler_extrato(extrato)
    assert chaves(leitura.pontos) == set(ESPERADOS)
    assert leitura.relatorio == RelatorioOsm(
        1 + quantas, 0, pontos_sem_municipio=len(ESPERADOS)
    )


def test_relacao_que_toca_a_caixa_guarda_tambem_os_nos_de_fora_dela(
    tmp_path: Path,
) -> None:
    # A exceção necessária à montagem: a via-membro tem 3 nós na caixa e 1 fora dela. A
    # relação toca, então a referência vem inteira, inclusive o nó de fora.
    nos: list[No] = [
        (7000, -43.3, -22.3, {}),
        (7001, -43.1, -22.3, {}),
        (7002, -43.1, -22.1, {}),
        (7003, -45.0, -22.2, {}),  # fora da caixa (oeste de -44)
    ]
    via: Via = (7010, [7000, 7001, 7002, 7003, 7000], {})
    relacao: Relacao = (7020, [("way", 7010, "outer")], dict(DENTISTA))
    extrato = escrever_com(tmp_path, (nos, [via], [relacao]))
    reduzido = tmp_path / "toca.osm.pbf"
    caixa = modulo_osm._ler_fronteira(extrato, pasta_do(extrato)).caixa  # noqa: SLF001
    reduzir_para_o_recorte(extrato, reduzido, caixa, reduzido.parent)
    ids = _ids_do_reduzido(reduzido)
    assert {7000, 7001, 7002, 7003} <= ids["node"]
    assert ids["way"] >= {7010}
    leitura = ler_extrato(extrato)
    assert ("relation", 7020) in chaves(leitura.pontos)
    assert leitura.relatorio == RelatorioOsm(
        1, 0, pontos_sem_municipio=len(ESPERADOS) + 1
    )


def test_relacao_que_toca_por_uma_via_guarda_a_outra_via_e_o_membro_que_e_no(
    tmp_path: Path,
) -> None:
    # Dois anéis externos: um dentro da caixa e outro bem fora dela, mais um nó-membro
    # (rótulo). A relação toca por um deles; o outro vem pela referência completa.
    nos_dentro, via_dentro = _anel(7400, DENTRO)
    nos_fora, via_fora = _anel(7500, FORA)
    rotulo: No = (7600, -43.2, -22.2, {})
    relacao: Relacao = (
        7620,
        [
            ("way", via_dentro[0], "outer"),
            ("way", via_fora[0], "outer"),
            ("node", 7600, "label"),
        ],
        dict(DENTISTA),
    )
    extrato = escrever_com(
        tmp_path, (nos_dentro + nos_fora + [rotulo], [via_dentro, via_fora], [relacao])
    )
    leitura = ler_extrato(extrato)
    assert chaves(leitura.pontos) == set(ESPERADOS) | {("relation", 7620)}
    assert leitura.relatorio == RelatorioOsm(
        1, 0, pontos_sem_municipio=len(ESPERADOS) + 1
    )
    reduzido = tmp_path / "dois-aneis.osm.pbf"
    caixa = modulo_osm._ler_fronteira(extrato, pasta_do(extrato)).caixa  # noqa: SLF001
    reduzir_para_o_recorte(extrato, reduzido, caixa, reduzido.parent)
    assert {7500, 7501, 7502, 7503} <= _ids_do_reduzido(reduzido)["node"]


def test_issue_165_subarea_externa_referenciada_por_relacao_aceita_conta_uma_vez(
    tmp_path: Path,
) -> None:
    # A relação aceita (dentro da caixa) referencia como `subarea` uma relação da lista
    # inteiramente fora dela. A subárea volta ao reduzido pela referência completa, mas
    # é uma relação externa ignorada: conta uma única vez e não vira ponto (L-066).
    nos_f, vias_f, (filha,) = relacao_quadrada(8000, FORA)
    limite = {"type": "boundary", "boundary": "administrative", "amenity": "dentist"}
    externa: Pedaco = (nos_f, vias_f, [(filha[0], filha[1], dict(limite))])
    nos_d, vias_d, (mae,) = relacao_quadrada(8100, DENTRO)
    subarea = ("relation", filha[0], "subarea")
    aceita: Pedaco = (nos_d, vias_d, [(mae[0], [*mae[1], subarea], dict(limite))])
    extrato = escrever_com(tmp_path, externa, aceita)

    leitura = ler_extrato(extrato)

    assert chaves(leitura.pontos) == set(ESPERADOS) | {("relation", mae[0])}
    # 1 da base do extrato de teste + a subárea externa, cada uma contada uma vez.
    assert leitura.relatorio == RelatorioOsm(
        2, 0, pontos_sem_municipio=len(ESPERADOS) + 1
    )
    reduzido = tmp_path / "subarea.osm.pbf"
    caixa = modulo_osm._ler_fronteira(extrato, pasta_do(extrato)).caixa  # noqa: SLF001
    assert reduzir_para_o_recorte(extrato, reduzido, caixa, reduzido.parent) == 2
    # A condição que o catalogo.md documenta: a subárea fica no reduzido só para preservar
    # a referência da relação aceita.
    assert {mae[0], filha[0]} <= _ids_do_reduzido(reduzido)["relation"]


def test_relacao_da_lista_que_nao_e_de_area_nao_conta_nem_e_guardada(
    tmp_path: Path,
) -> None:
    # `type=route` com etiqueta da lista não vira área: não entra em nenhuma contagem.
    nos, via = _anel(7700, DENTRO)
    rota: Relacao = (
        7720,
        [("way", via[0], "route")],
        {"type": "route", "amenity": "dentist"},
    )
    extrato = escrever_com(tmp_path, (nos, [via], [rota]))
    leitura = ler_extrato(extrato)
    assert chaves(leitura.pontos) == set(ESPERADOS)
    assert leitura.relatorio == RelatorioOsm(
        1, 0, pontos_sem_municipio=len(ESPERADOS)
    )  # só a 401 do extrato base


def test_via_que_cruza_a_caixa_sem_nenhum_no_dentro_e_ignorada_limite_conhecido(
    tmp_path: Path,
) -> None:
    # LIMITE CONHECIDO: o anel envolve a caixa inteira, mas nenhum nó dele cai nela. Sem
    # nó conhecido na caixa a relação não toca o recorte: é ignorada e contada.
    nos: list[No] = [
        (7100, -46.0, -24.5, {}),
        (7101, -38.0, -24.5, {}),
        (7102, -42.0, -19.0, {}),
    ]
    via: Via = (7110, [7100, 7101, 7102, 7100], {})
    relacao: Relacao = (7120, [("way", 7110, "outer")], dict(DENTISTA))
    leitura = ler_extrato(escrever_com(tmp_path, (nos, [via], [relacao])))
    assert chaves(leitura.pontos) == set(ESPERADOS)
    assert leitura.relatorio == RelatorioOsm(2, 0, pontos_sem_municipio=len(ESPERADOS))


def test_via_da_lista_solta_que_toca_a_caixa_entra_e_a_de_fora_nao(
    tmp_path: Path,
) -> None:
    nos_dentro, via_dentro = _anel(7200, DENTRO)
    nos_fora, via_fora = _anel(7300, FORA)
    etiqueta = {"shop": "clothes"}
    extrato = escrever_com(
        tmp_path,
        (
            nos_dentro + nos_fora,
            [
                (via_dentro[0], via_dentro[1], etiqueta),
                (via_fora[0], via_fora[1], etiqueta),
            ],
            [],
        ),
    )
    leitura = ler_extrato(extrato)
    assert chaves(leitura.pontos) == set(ESPERADOS) | {("way", 7210)}


class EspiaoDeIndices:
    """Registra cada `with_locations` do Pyosmium: o arquivo lido e o índice pedido."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.chamadas: list[tuple[str, str, bool]] = []
        original = osmium.FileProcessor.with_locations
        espiao = self

        def registrar(self: Any, storage: str = "flex_mem") -> Any:
            resultado = original(self, storage)
            partes = storage.split(",", 1)
            existe = len(partes) == 2 and Path(partes[1]).exists()
            espiao.chamadas.append((str(self._file), storage, existe))
            return resultado

        monkeypatch.setattr(osmium.FileProcessor, "with_locations", registrar)

    def arquivos_de_indice(self) -> list[Path]:
        return [Path(s.split(",", 1)[1]) for _, s, _ in self.chamadas]


def _temporaria_do_teste(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    temporaria = tmp_path / "tmp"
    temporaria.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporaria))
    return temporaria


def test_todo_indice_de_localizacoes_fica_em_disco_inclusive_o_do_extrato_de_origem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    temporaria = _temporaria_do_teste(tmp_path, monkeypatch)
    espiao = EspiaoDeIndices(monkeypatch)
    extrato = escrever_com(tmp_path, varias_fora(100000, 3))
    assert chaves(ler_extrato(extrato).pontos) == set(ESPERADOS)
    # Três leituras com localizações: a de origem e as dos dois extratos reduzidos. Nenhuma
    # usa o índice em memória (`flex_mem`, o padrão do Pyosmium).
    assert len(espiao.chamadas) == 3
    for _, storage, existe in espiao.chamadas:
        assert storage.startswith(
            f"{modulo_osm.INDICE_EM_DISCO},{temporaria}/sift-osm-"
        )
        assert existe  # o arquivo do índice existe enquanto o objeto é lido
    assert {Path(a).name for a, _, _ in espiao.chamadas} == {
        extrato.name,
        "fronteira.osm.pbf",
        "recorte.osm.pbf",
    }
    assert (
        len({s for _, s, _ in espiao.chamadas}) == 3
    )  # um arquivo de índice por leitura
    assert not any(p.exists() for p in espiao.arquivos_de_indice())
    assert list(temporaria.iterdir()) == []


def test_a_passada_de_origem_so_consulta_os_nos_das_vias_que_decidem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Nó nenhum passa pelo Python na leitura do extrato de origem, e só as vias-membro das
    # relações da lista e as vias da lista têm os nós consultados no índice (as outras vias
    # passam só pelo id).
    nos_extra: list[No] = [(6002, -43.0, -22.0, {}), (6003, -43.1, -22.1, {})]
    via_solta: Via = (6100, [6002, 6003], {"highway": "path"})
    extrato = escrever_com(tmp_path, (nos_extra, [via_solta], []))
    caixa = modulo_osm._ler_fronteira(extrato, tmp_path).caixa  # noqa: SLF001
    entregues: set[int] = set()
    original = modulo_osm._toca_no_indice  # noqa: SLF001

    def espiar(nos: Any, caixa_: Any, mapa: Any) -> bool:
        lista = list(nos)
        entregues.update(n.ref for n in lista)
        return original(lista, caixa_, mapa)

    monkeypatch.setattr(modulo_osm, "_toca_no_indice", espiar)
    reduzir_para_o_recorte(extrato, tmp_path / "r.osm.pbf", caixa, tmp_path)
    assert not {6002, 6003} & entregues  # via sem etiqueta e fora de relação
    assert {340, 341, 342, 343} <= entregues  # via-membro da relação 400
    assert {300, 301, 302, 303} <= entregues  # via da lista (310)


def test_o_indice_em_disco_e_apagado_tambem_na_recusa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    temporaria = _temporaria_do_teste(tmp_path, monkeypatch)
    espiao = EspiaoDeIndices(monkeypatch)
    quebrado = escrever_com(tmp_path, quebrada(1000, "anel_aberto", DENTRO))
    with pytest.raises(ExtratoInvalido) as erro:
        ler_extrato(quebrado)
    assert erro.value.motivo == "geometria_incompleta"
    assert len(espiao.arquivos_de_indice()) == 3  # a recusa vem depois dos três índices
    assert not any(p.exists() for p in espiao.arquivos_de_indice())
    assert list(temporaria.iterdir()) == []


def test_o_indice_em_disco_e_apagado_tambem_em_erro_inesperado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    temporaria = _temporaria_do_teste(tmp_path, monkeypatch)
    espiao = EspiaoDeIndices(monkeypatch)

    def estoura(*_: Any) -> None:
        raise OSError("disco cheio")

    monkeypatch.setattr(modulo_osm, "_selecionar", estoura)
    with pytest.raises(ExtratoInvalido) as erro:
        ler_extrato(escrever_com(tmp_path))
    assert erro.value.motivo == "extrato_ilegivel"
    assert len(espiao.arquivos_de_indice()) == 2  # só o da fronteira e o da origem
    assert not any(p.exists() for p in espiao.arquivos_de_indice())
    assert list(temporaria.iterdir()) == []


def test_so_o_indice_em_disco_e_aceito_pelo_osmium_na_instalacao() -> None:
    # O tipo escolhido existe no Pyosmium instalado (o do uv.lock).
    assert modulo_osm.INDICE_EM_DISCO in osmium.index.map_types()


def test_leitura_nao_deixa_arquivo_temporario_para_tras(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    temporaria = tmp_path / "tmp"
    temporaria.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporaria))
    extrato = escrever_com(tmp_path)
    assert chaves(ler_extrato(extrato).pontos) == set(ESPERADOS)
    assert list(temporaria.iterdir()) == []
    quebrado = escrever_com(
        tmp_path, quebrada(1000, "anel_aberto", DENTRO), nome="q.osm"
    )
    with pytest.raises(ExtratoInvalido):
        ler_extrato(quebrado)
    assert list(temporaria.iterdir()) == []


def test_o_extrato_original_nao_e_alterado_pela_leitura(tmp_path: Path) -> None:
    extrato = escrever_com(tmp_path)
    antes = extrato.read_bytes()
    ler_extrato(extrato)
    assert extrato.read_bytes() == antes
    assert sorted(p.name for p in tmp_path.iterdir()) == ["rj.osm"]


def test_extrato_em_pbf_da_o_mesmo_resultado_que_o_xml(tmp_path: Path) -> None:
    # O extrato real é `.osm.pbf`: converte o sintético e compara com a leitura do XML.
    xml = escrever_com(
        tmp_path,
        varias_dentro(2000, 98),
        quebrada(1000, "anel_aberto", DENTRO),
        quebrada(1100, "anel_aberto", FORA),
    )
    pbf = tmp_path / "rj.osm.pbf"
    with osmium.SimpleWriter(pbf) as escritor:
        for objeto in osmium.FileProcessor(str(xml)):
            escritor.add(objeto)
    do_xml, do_pbf = ler_extrato(xml), ler_extrato(pbf)
    assert chaves(do_pbf.pontos) == chaves(do_xml.pontos)
    assert len(do_pbf.pontos) == len(ESPERADOS) + 98
    assert (
        do_pbf.relatorio
        == do_xml.relatorio
        == RelatorioOsm(2, 1, pontos_sem_municipio=len(ESPERADOS) + 98)
    )


def test_no_da_lista_sem_localizacao_recusa_o_extrato_antes_de_qualquer_filtro(
    tmp_path: Path,
) -> None:
    extrato = escrever_com(tmp_path)
    texto = extrato.read_text(encoding="utf-8")
    sem_posicao = texto.replace(
        '<node id="20" version="1" lat="-22.5" lon="-30.0">',
        '<node id="20" version="1">',
    )
    assert sem_posicao != texto  # o nó 20 é da lista e fica fora da caixa
    extrato.write_text(sem_posicao, encoding="utf-8")
    with pytest.raises(ExtratoInvalido) as erro:
        ler_extrato(extrato)
    assert erro.value.motivo == "localizacao_invalida"


def test_caixa_da_fronteira_inclui_as_bordas_e_ignora_o_resto(tmp_path: Path) -> None:
    caixa = modulo_osm._ler_fronteira(escrever_com(tmp_path), tmp_path).caixa  # noqa: SLF001
    for lon, lat in [(-44.0, -23.5), (-40.0, -21.0), (-42.0, -22.0)]:
        assert caixa.contem(lon, lat)
    for lon, lat in [
        (-44.01, -22.0),
        (-39.99, -22.0),
        (-42.0, -23.51),
        (-42.0, -20.99),
    ]:
        assert not caixa.contem(lon, lat)


# ------------------------------------------------ #184: o escritor sem IdSet de nós


def _reduzir_com(
    escritor: Any, extrato: Path, relacoes: set[int], vias_diretas: set[int]
) -> None:
    """Grava no `escritor` as relações e as vias dadas, lidas do extrato."""
    for objeto in osmium.FileProcessor(
        str(extrato), osmium.osm.WAY | osmium.osm.RELATION
    ):
        if objeto.is_way() and objeto.id in vias_diretas:
            escritor.add_way(objeto)
        elif objeto.is_relation() and objeto.id in relacoes:
            escritor.add_relation(objeto)


def _detalhes(caminho: Path) -> dict[str, Any]:
    """O que o reduzido guarda: ids, nós de cada via, membros de cada relação, posições."""
    saida: dict[str, Any] = {"vias": {}, "relacoes": {}, "nos": {}}
    for objeto in osmium.FileProcessor(str(caminho)):
        if objeto.is_node():
            saida["nos"][objeto.id] = (objeto.location.lon, objeto.location.lat)
        elif objeto.is_way():
            saida["vias"][objeto.id] = (
                [n.ref for n in objeto.nodes],
                dict(objeto.tags),
            )
        else:
            saida["relacoes"][objeto.id] = [(m.type, m.ref) for m in objeto.members]
    return saida


def test_issue_184_o_escritor_reduzido_guarda_o_mesmo_que_o_back_reference_writer(
    tmp_path: Path,
) -> None:
    # Uma relação com membro nó, membro via (inteira e etiquetada) e membro relação (a
    # relação-membro entra sem completar as próprias), e uma via direta. O escritor novo
    # guarda os mesmos objetos e as mesmas posições que o `BackReferenceWriter`.
    nos: list[No] = [
        (8000, -43.3, -22.3, {}),
        (8001, -43.1, -22.3, {"shop": "books"}),
        (8002, -43.1, -22.1, {}),
        (8003, -45.0, -22.2, {}),  # fora da caixa
        (8004, -43.2, -22.2, {"name": "membro-no"}),
        (8005, -43.0, -22.0, {}),
        (8006, -43.4, -22.4, {}),
    ]
    vias: list[Via] = [
        (8010, [8000, 8001, 8002, 8003, 8000], {"building": "yes"}),
        (8011, [8005, 8006], {"highway": "path"}),
        (8012, [8001, 8002], {}),
    ]
    relacoes: list[Relacao] = [
        (
            8020,
            [
                ("node", 8004, "label"),
                ("way", 8010, "outer"),
                ("relation", 8021, "subarea"),
            ],
            dict(DENTISTA),
        ),
        (8021, [("way", 8011, "outer")], dict(DENTISTA)),
    ]
    extrato = escrever_com(tmp_path, (nos, vias, relacoes))
    indice = modulo_osm._indice_de_localizacoes(tmp_path, "indice.bin")  # noqa: SLF001
    modulo_osm._indexar_localizacoes(extrato, indice)  # noqa: SLF001

    esperado, obtido = tmp_path / "esperado.osm.pbf", tmp_path / "obtido.osm.pbf"
    with osmium.BackReferenceWriter(esperado, extrato, remove_tags=False) as escritor:
        _reduzir_com(escritor, extrato, {8020}, {8012})
    with modulo_osm._EscritorReduzido(obtido, extrato, indice, tmp_path) as escritor:  # noqa: SLF001
        _reduzir_com(escritor, extrato, {8020}, {8012})

    antes, depois = _detalhes(esperado), _detalhes(obtido)
    assert depois["vias"] == antes["vias"]
    assert depois["relacoes"] == antes["relacoes"]
    assert depois["nos"] == antes["nos"]
    assert set(depois["vias"]) == {8010, 8012}  # a via da relação-membro não vem
    assert set(depois["relacoes"]) == {8020, 8021}
