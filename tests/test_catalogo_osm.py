"""Importador de pontos do OSM do RJ: extratos sintéticos, manifesto e recusas (#114)."""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from catalogo_sintetico import FONTE_RFB, arvore, lote_estabelecimentos
from raio_x.catalogo import (
    LoteRecusado,
    TIPOS_NEGOCIO,
    abrir,
    fonte_osm,
    publicar,
)
from raio_x.catalogo.osm import (
    CHAVES_GUARDADAS,
    ETIQUETAS,
    ETIQUETAS_POR_TIPO,
    ExtratoInvalido,
    importar_pontos_osm,
    ler_pontos,
    tipos_esperados,
)

DOC = Path(__file__).parents[1] / "docs" / "coleta" / "osm-etiquetas.md"

Etiquetas = dict[str, str]
No = tuple[int, float, float, Etiquetas]
Via = tuple[int, list[int], Etiquetas]
Relacao = tuple[int, list[tuple[str, int, str]], Etiquetas]

FRONTEIRA_RJ = {
    "type": "boundary",
    "boundary": "administrative",
    "admin_level": "4",
    "ISO3166-2": "BR-RJ",
}


def _tags(etiquetas: Etiquetas) -> str:
    return "".join(f'<tag k="{k}" v="{v}"/>' for k, v in etiquetas.items())


def extrato_xml(nos: list[No], vias: list[Via], relacoes: list[Relacao]) -> str:
    """OSM XML sintético: nós, depois vias, depois relações, cada grupo por id."""
    partes = [
        "<?xml version='1.0' encoding='UTF-8'?>",
        '<osm version="0.6" generator="sintetico">',
    ]
    for id_, lon, lat, tags in sorted(nos):
        partes.append(
            f'<node id="{id_}" version="1" lat="{lat}" lon="{lon}">{_tags(tags)}</node>'
        )
    for id_, refs, tags in sorted(vias, key=lambda v: v[0]):
        nds = "".join(f'<nd ref="{r}"/>' for r in refs)
        partes.append(f'<way id="{id_}" version="1">{nds}{_tags(tags)}</way>')
    for id_, membros, tags in sorted(relacoes, key=lambda r: r[0]):
        mem = "".join(
            f'<member type="{t}" ref="{r}" role="{p}"/>' for t, r, p in membros
        )
        partes.append(f'<relation id="{id_}" version="1">{mem}{_tags(tags)}</relation>')
    partes.append("</osm>")
    return "\n".join(partes)


def _anel(base: int, caixa: tuple[float, float, float, float]) -> tuple[list[No], Via]:
    """Quadrado fechado de nós sem etiqueta e a via que o contorna."""
    oeste, sul, leste, norte = caixa
    cantos = [(oeste, sul), (leste, sul), (leste, norte), (oeste, norte)]
    nos = [(base + i, x, y, {}) for i, (x, y) in enumerate(cantos)]
    refs = [n[0] for n in nos] + [base]
    return nos, (base + 10, refs, {})


def _fronteira() -> tuple[list[No], list[Via], Relacao]:
    """UF sintética em L, com um buraco e uma ilha (todas as coordenadas são fictícias)."""
    ele = [
        (-44.0, -23.0),
        (-41.0, -23.0),
        (-41.0, -22.0),
        (-42.5, -22.0),
        (-42.5, -21.0),
        (-44.0, -21.0),
    ]
    nos_l: list[No] = [(900 + i, x, y, {}) for i, (x, y) in enumerate(ele)]
    via_l: Via = (990, [n[0] for n in nos_l] + [900], {})
    nos_b, via_b = _anel(920, (-43.5, -22.8, -43.0, -22.4))
    nos_i, via_i = _anel(940, (-40.5, -23.5, -40.0, -23.0))
    membros = [
        ("way", via_l[0], "outer"),
        ("way", via_b[0], "inner"),
        ("way", via_i[0], "outer"),
    ]
    return nos_l + nos_b + nos_i, [via_l, via_b, via_i], (9000, membros, FRONTEIRA_RJ)


def _objetos() -> tuple[list[No], list[Via], list[Relacao]]:
    """Dentro e fora da fronteira, com etiquetas da lista e sem elas."""
    nos: list[No] = [
        (10, -43.8, -22.5, {"shop": "books", "name": "Livraria Sintética"}),
        (11, -41.5, -22.5, {"amenity": "clinic"}),
        (12, -43.0, -21.5, {"office": "consulting"}),
        (13, -40.2, -23.2, {"tourism": "hotel"}),
        (
            14,
            -43.9,
            -22.9,
            {"shop": "books;gift", "phone": "0000", "addr:street": "Rua Sintética"},
        ),
        (20, -30.0, -22.5, {"shop": "books"}),  # fora da UF
        (21, -41.5, -21.5, {"shop": "books"}),  # na caixa da UF, mas fora do L
        (22, -43.2, -22.6, {"shop": "books"}),  # dentro do buraco
        (23, -40.8, -22.5, {"shop": "books"}),  # entre a ilha e o continente
        (30, -43.7, -22.2, {"highway": "bus_stop"}),  # etiqueta fora da lista
        (31, -43.6, -22.2, {"shop": "supermarket"}),  # fora da lista
        (32, -43.5, -22.2, {"amenity": "pharmacy"}),  # fora da lista
    ]
    nos_in, via_in = _anel(300, (-43.3, -22.3, -43.1, -22.1))
    via_in = (via_in[0], via_in[1], {"shop": "clothes"})
    nos_out, via_out = _anel(320, (-35.3, -22.3, -35.1, -22.1))
    via_out = (via_out[0], via_out[1], {"shop": "clothes"})
    nos_mi, via_mi = _anel(340, (-42.9, -22.3, -42.7, -22.1))
    nos_mo, via_mo = _anel(360, (-35.9, -22.3, -35.7, -22.1))
    relacoes: list[Relacao] = [
        (
            400,
            [("way", via_mi[0], "outer")],
            {"type": "multipolygon", "amenity": "dentist"},
        ),
        (
            401,
            [("way", via_mo[0], "outer")],
            {"type": "multipolygon", "amenity": "dentist"},
        ),
    ]
    return (
        nos + nos_in + nos_out + nos_mi + nos_mo,
        [via_in, via_out, via_mi, via_mo],
        relacoes,
    )


def escrever(pasta: Path, nome: str = "rj.osm", **mudar: Any) -> Path:
    """Extrato sintético completo; `mudar` troca partes (`fronteira=False` a remove)."""
    nos_f, vias_f, rel_f = _fronteira()
    nos, vias, relacoes = _objetos()
    if mudar.get("fronteira", True):
        nos, vias, relacoes = nos + nos_f, vias + vias_f, relacoes + [rel_f]
    if mudar.get("fronteira_repetida", False):
        relacoes.append((9001, rel_f[1], rel_f[2]))
    caminho = pasta / nome
    caminho.write_text(extrato_xml(nos, vias, relacoes), encoding="utf-8")
    return caminho


ESPERADOS = {
    ("node", 10): "ecommerce",
    ("node", 11): "clinica",
    ("node", 12): "b2b_servicos",
    ("node", 13): "outro",
    ("node", 14): "ecommerce",
    ("way", 310): "ecommerce",
    ("relation", 400): "clinica",
}


# ------------------------------------------------------- critério 1: o lote


def test_extrato_sintetico_gera_so_objetos_da_lista_dentro_do_poligono(
    tmp_path: Path,
) -> None:
    pontos = ler_pontos(escrever(tmp_path))
    achados = {(p["tipo_objeto"], p["osm_id"]): p for p in pontos}
    assert set(achados) == set(ESPERADOS)
    for chave, tipo in ESPERADOS.items():
        assert tipos_esperados(achados[chave]["etiquetas"]) == (tipo,)
        assert achados[chave]["uf"] == "RJ"
        assert achados[chave]["municipio_codigo"] is None


def test_ponto_guarda_nome_posicao_e_so_as_etiquetas_permitidas(tmp_path: Path) -> None:
    achados = {
        (p["tipo_objeto"], p["osm_id"]): p for p in ler_pontos(escrever(tmp_path))
    }
    livraria = achados[("node", 10)]
    assert livraria["nome"] == "Livraria Sintética"
    assert (livraria["longitude"], livraria["latitude"]) == (-43.8, -22.5)
    assert livraria["etiquetas"] == {"shop": "books", "name": "Livraria Sintética"}
    com_contato = achados[("node", 14)]
    assert com_contato["nome"] is None
    assert com_contato["etiquetas"] == {"shop": "books;gift"}
    via = achados[("way", 310)]
    assert (round(via["longitude"], 6), round(via["latitude"], 6)) == (-43.2, -22.2)
    assert all(set(p["etiquetas"]) <= CHAVES_GUARDADAS for p in achados.values())


@pytest.mark.parametrize(
    ("etiquetas", "esperado"),
    [
        ({"shop": "books"}, ("ecommerce",)),
        ({"shop": "books;gift"}, ("ecommerce",)),
        ({"shop": "books; gift"}, ("ecommerce",)),
        ({"shop": "books", "amenity": "clinic"}, ("clinica", "ecommerce")),
        ({"shop": "beauty"}, ("clinica",)),
        ({"shop": "supermarket"}, ()),
        ({"shop": "Books"}, ()),
        ({"shop": ""}, ()),
        ({"amenity": "pharmacy"}, ()),
        ({"office": "lawyer"}, ()),
        ({"highway": "bus_stop"}, ()),
        ({"books": "shop"}, ()),
        ({}, ()),
    ],
)
def test_tipos_esperados_pela_lista_de_etiquetas(
    etiquetas: Etiquetas, esperado: tuple[str, ...]
) -> None:
    assert tipos_esperados(etiquetas) == esperado


# --------------------------------------------- critério 2: licença e atribuição


def test_manifesto_traz_odbl_e_atribuicao_e_a_tabela_da_rfb_e_herdada(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "catalogo"
    publicar(
        raiz,
        estabelecimentos=lote_estabelecimentos(3),
        fonte_estabelecimentos=FONTE_RFB,
    )
    resultado = importar_pontos_osm(raiz, escrever(tmp_path), versao_fonte="2026-12-01")
    assert resultado.gravou
    versao = raiz / "versoes" / resultado.versao
    tabelas = json.loads((versao / "MANIFESTO.json").read_text(encoding="utf-8"))[
        "tabelas"
    ]
    osm = tabelas["ponto_osm"]
    assert osm["linhas"] == len(ESPERADOS)
    assert osm["versao_fonte"] == "2026-12-01"
    assert "ODbL" in osm["licenca"]
    assert "OpenStreetMap e seus contribuidores" in osm["atribuicao"]
    assert tabelas["estabelecimento"]["linhas"] == 3
    assert tabelas["estabelecimento"]["herdada_de"] is not None
    licencas = (versao / "LICENCAS.md").read_text(encoding="utf-8")
    assert "OpenStreetMap e seus contribuidores" in licencas
    with abrir(raiz) as catalogo:
        assert len(catalogo.pontos_osm().itens) == len(ESPERADOS)


# ----------------------------------------- critério 3: extrato inválido recusa


def _sem_fronteira(pasta: Path) -> Path:
    return escrever(pasta, fronteira=False)


def _fronteira_repetida(pasta: Path) -> Path:
    return escrever(pasta, fronteira_repetida=True)


def _fronteira_aberta(pasta: Path) -> Path:
    caminho = escrever(pasta)
    texto = caminho.read_text(encoding="utf-8")
    caminho.write_text(
        texto.replace('<nd ref="900"/></way>', "</way>", 1), encoding="utf-8"
    )
    return caminho


def _fronteira_sem_uma_via(pasta: Path) -> Path:
    caminho = escrever(pasta)
    texto = caminho.read_text(encoding="utf-8")
    sem_via = re.sub(r'<way id="990".*?</way>', "", texto, flags=re.S)
    assert sem_via != texto
    caminho.write_text(sem_via, encoding="utf-8")
    return caminho


def _fronteira_de_outra_uf(pasta: Path) -> Path:
    caminho = escrever(pasta)
    texto = caminho.read_text(encoding="utf-8")
    caminho.write_text(texto.replace("BR-RJ", "BR-SP"), encoding="utf-8")
    return caminho


def _via_sem_no(pasta: Path) -> Path:
    caminho = escrever(pasta)
    texto = caminho.read_text(encoding="utf-8")
    caminho.write_text(
        texto.replace('<nd ref="300"/>', '<nd ref="99999"/>', 1), encoding="utf-8"
    )
    return caminho


def _lixo(pasta: Path) -> Path:
    caminho = pasta / "rj.osm.pbf"
    caminho.write_bytes(b"isto nao e um extrato do osm")
    return caminho


def _xml_truncado(pasta: Path) -> Path:
    caminho = escrever(pasta)
    caminho.write_text(caminho.read_text(encoding="utf-8")[:400], encoding="utf-8")
    return caminho


def _vazio(pasta: Path) -> Path:
    caminho = pasta / "vazio.osm"
    caminho.write_bytes(b"")
    return caminho


def _ausente(pasta: Path) -> Path:
    return pasta / "nao-existe.osm"


@pytest.mark.parametrize(
    ("montar", "motivo"),
    [
        (_ausente, "extrato_ausente"),
        (_vazio, "extrato_ilegivel"),
        (_lixo, "extrato_ilegivel"),
        (_xml_truncado, "extrato_ilegivel"),
        (_sem_fronteira, "fronteira_da_uf_ausente"),
        (_fronteira_aberta, "fronteira_da_uf_incompleta"),
        (_fronteira_sem_uma_via, "fronteira_da_uf_incompleta"),
        (_fronteira_de_outra_uf, "fronteira_da_uf_ausente"),
        (_fronteira_repetida, "fronteira_da_uf_repetida"),
        (_via_sem_no, "extrato_ilegivel"),
    ],
)
def test_extrato_invalido_recusa_sem_tocar_no_catalogo_publicado(
    tmp_path: Path, montar: Any, motivo: str
) -> None:
    raiz = tmp_path / "catalogo"
    publicar(
        raiz,
        estabelecimentos=lote_estabelecimentos(2),
        fonte_estabelecimentos=FONTE_RFB,
    )
    antes = arvore(raiz)
    extrato = montar(tmp_path)
    with pytest.raises(ExtratoInvalido) as erro:
        importar_pontos_osm(raiz, extrato, versao_fonte="2026-12-01")
    assert erro.value.motivo == motivo
    assert motivo in str(erro.value)
    assert arvore(raiz) == antes


# Relação da lista (multipolígono) com geometria que o Pyosmium não monta por inteiro:
# o arquivo é recusado, e não só o objeto (#114, achado do QA no head 813143a).


def _trocar(pasta: Path, antigo: str, novo: str, *, no_fim: bool = False) -> Path:
    caminho = escrever(pasta)
    texto = caminho.read_text(encoding="utf-8")
    assert antigo in texto
    if no_fim:
        cabeca, _, cauda = texto.rpartition(antigo)
        texto = cabeca + novo + cauda
    else:
        texto = texto.replace(antigo, novo, 1)
    caminho.write_text(texto, encoding="utf-8")
    return caminho


def _relacao_sem_a_via_externa(pasta: Path) -> Path:
    caminho = escrever(pasta)
    texto = caminho.read_text(encoding="utf-8")
    sem_via = re.sub(r'<way id="350".*?</way>', "", texto, flags=re.S)
    assert sem_via != texto
    caminho.write_text(sem_via, encoding="utf-8")
    return caminho


def _relacao_com_via_interna_ausente(pasta: Path) -> Path:
    return _trocar(
        pasta,
        '<member type="way" ref="350" role="outer"/>',
        '<member type="way" ref="350" role="outer"/>'
        '<member type="way" ref="99998" role="inner"/>',
    )


def _relacao_com_anel_aberto(pasta: Path) -> Path:
    return _trocar(pasta, '<nd ref="340"/>', "", no_fim=True)


def _relacao_sem_membros(pasta: Path) -> Path:
    return _trocar(pasta, '<member type="way" ref="350" role="outer"/>', "")


def _relacao_com_via_de_no_ausente(pasta: Path) -> Path:
    return _trocar(pasta, '<nd ref="341"/>', '<nd ref="99999"/>')


@pytest.mark.parametrize(
    ("montar", "motivo"),
    [
        (_relacao_sem_a_via_externa, "geometria_incompleta"),
        (_relacao_com_via_interna_ausente, "geometria_incompleta"),
        (_relacao_com_anel_aberto, "geometria_incompleta"),
        (_relacao_sem_membros, "geometria_incompleta"),
        (_relacao_com_via_de_no_ausente, "geometria_incompleta"),
    ],
)
def test_relacao_da_lista_com_geometria_incompleta_recusa_o_extrato_todo(
    tmp_path: Path, montar: Any, motivo: str
) -> None:
    raiz = tmp_path / "catalogo"
    publicar(
        raiz,
        estabelecimentos=lote_estabelecimentos(2),
        fonte_estabelecimentos=FONTE_RFB,
    )
    publicar(
        raiz,
        pontos_osm=ler_pontos(escrever(tmp_path, "vigente.osm")),
        fonte_pontos_osm=fonte_osm("2026-11-01"),
    )
    pontos_antes = list(abrir(raiz).pontos_osm(limite=100).itens)
    assert len(pontos_antes) == len(ESPERADOS)
    antes, vigente = arvore(raiz), (raiz / "ATUAL").read_bytes()
    extrato = montar(tmp_path)
    with pytest.raises(ExtratoInvalido) as erro:
        importar_pontos_osm(raiz, extrato, versao_fonte="2026-12-01")
    assert erro.value.motivo == motivo
    assert motivo in str(erro.value)
    with pytest.raises(ExtratoInvalido):
        ler_pontos(extrato)
    assert (raiz / "ATUAL").read_bytes() == vigente
    assert arvore(raiz) == antes
    assert list(abrir(raiz).pontos_osm(limite=100).itens) == pontos_antes


def test_controle_extrato_valido_troca_o_catalogo_vigente_pela_publicacao(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "catalogo"
    publicar(
        raiz,
        estabelecimentos=lote_estabelecimentos(2),
        fonte_estabelecimentos=FONTE_RFB,
    )
    vigente = (raiz / "ATUAL").read_bytes()
    resultado = importar_pontos_osm(raiz, escrever(tmp_path), versao_fonte="2026-12-01")
    assert (raiz / "ATUAL").read_bytes() != vigente
    assert resultado.versao in (raiz / "ATUAL").read_text(encoding="utf-8")
    achados = {
        (p.tipo_objeto, p.osm_id) for p in abrir(raiz).pontos_osm(limite=100).itens
    }
    assert achados == set(ESPERADOS)


def test_extrato_sem_objeto_da_lista_recusa_o_lote_vazio_sem_tocar_no_catalogo(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "catalogo"
    publicar(
        raiz,
        estabelecimentos=lote_estabelecimentos(2),
        fonte_estabelecimentos=FONTE_RFB,
    )
    antes = arvore(raiz)
    nos_f, vias_f, rel_f = _fronteira()
    extrato = tmp_path / "so-fronteira.osm"
    extrato.write_text(extrato_xml(nos_f, vias_f, [rel_f]), encoding="utf-8")
    with pytest.raises(LoteRecusado) as erro:
        importar_pontos_osm(raiz, extrato, versao_fonte="2026-12-01")
    assert [p.codigo for p in erro.value.problemas] == ["lote_vazio"]
    assert arvore(raiz) == antes


def test_versao_da_fonte_ausente_recusa_sem_gravar(tmp_path: Path) -> None:
    raiz = tmp_path / "catalogo"
    with pytest.raises(LoteRecusado) as erro:
        importar_pontos_osm(raiz, escrever(tmp_path), versao_fonte=" ")
    assert [p.codigo for p in erro.value.problemas] == ["fonte_incompleta"]
    assert not raiz.exists()


# ------------------------------------------------ critério 4: o documento


LINHA = re.compile(r"^\| `(\w+=\w+)` \| .*? \| `(\w+)` \| (\w+) \|", re.M)


def test_documento_de_etiquetas_bate_com_a_lista_do_codigo() -> None:
    texto = DOC.read_text(encoding="utf-8")
    linhas = LINHA.findall(texto)
    assert len(linhas) == len(ETIQUETAS)
    assert {etiqueta: tipo for etiqueta, tipo, _ in linhas} == ETIQUETAS
    assert {situacao for _, _, situacao in linhas} == {"Proposta"}


def test_documento_marca_a_lista_como_proposta_e_nao_cria_tipo_novo() -> None:
    texto = DOC.read_text(encoding="utf-8")
    assert "Tudo neste documento é Proposta" in texto.split("## Mapeamento", 1)[0]
    assert set(ETIQUETAS_POR_TIPO) == set(TIPOS_NEGOCIO)
    assert set(ETIQUETAS.values()) <= set(TIPOS_NEGOCIO)
    secoes = re.findall(r"^### `(\w+)`", texto, re.M)
    assert secoes == list(TIPOS_NEGOCIO)
    total = re.search(
        r"^Total: (\d+) etiquetas em `ecommerce`, (\d+) em `b2b_servicos`, (\d+) em `clinica`, (\d+) em `saas` e (\d+) em `outro`\.$",
        texto,
        re.M,
    )
    assert total is not None
    assert [int(n) for n in total.groups()] == [
        len(ETIQUETAS_POR_TIPO[t]) for t in TIPOS_NEGOCIO
    ]
