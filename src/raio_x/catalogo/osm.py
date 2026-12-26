"""Importador de pontos do OpenStreetMap do RJ para o catálogo (#33, parte 3).

Lê um extrato regional (`.osm.pbf` ou `.osm`) com o Pyosmium e seleciona os objetos
cujas etiquetas estão em `ETIQUETAS` (a lista proposta de `docs/coleta/osm-etiquetas.md`)
e que caem dentro do polígono da fronteira administrativa do RJ que vem no próprio
extrato. O resultado é o lote da tabela `ponto_osm`, publicado com a licença ODbL e a
atribuição do manifesto (P2). Nenhum ponto é ligado a CNPJ aqui: isso é da #35.

Memória (#184): a leitura não guarda em memória nada que cresça com o extrato nem com o
espaço de ids do OSM. A posição de todos os nós fica num índice em disco (`sparse_file_array`);
os conjuntos de ids do Pyosmium (`IdSet`, `IdTracker`, `IdFilter`) são densos e ocupam 4 MiB
por faixa de 33 milhões de ids, então só servem para os ids do que fica no recorte (vias e
relações gravadas); os ids de nós do recorte ficam num `array` e as posições vêm do índice.
Os ids das vias que ainda vão ser classificadas (as de relações e as da lista, de dentro e
de fora da caixa) ficam num banco SQLite em disco (`_ViasCandidatas`): o que está fora do
recorte não pesa na memória, qualquer que seja o espaço de ids que ele ocupe.
"""

from __future__ import annotations

import sqlite3
import unicodedata
from array import array
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import osmium

from raio_x.catalogo import disco
from raio_x.catalogo.erros import ErroCatalogo
from raio_x.catalogo.modelo import dominio_osm, fonte_osm
from raio_x.catalogo.publicacao import ResultadoPublicacao, publicar

# Proposta: etiqueta `chave=valor` → Tipo de negócio esperado. O documento
# `docs/coleta/osm-etiquetas.md` é a fonte; um teste compara os dois.
ETIQUETAS_POR_TIPO: dict[str, tuple[str, ...]] = {
    "ecommerce": (
        "shop=appliance",
        "shop=art",
        "shop=bag",
        "shop=bicycle",
        "shop=books",
        "shop=clothes",
        "shop=computer",
        "shop=cosmetics",
        "shop=electronics",
        "shop=fashion_accessories",
        "shop=furniture",
        "shop=gift",
        "shop=jewelry",
        "shop=mobile_phone",
        "shop=musical_instrument",
        "shop=optician",
        "shop=perfumery",
        "shop=pet",
        "shop=shoes",
        "shop=sports",
        "shop=stationery",
        "shop=toys",
        "shop=video_games",
    ),
    "b2b_servicos": (
        "office=accountant",
        "office=advertising_agency",
        "office=consulting",
        "office=employment_agency",
        "office=engineer",
        "office=it",
        "office=tax_advisor",
    ),
    "clinica": (
        "amenity=clinic",
        "amenity=dentist",
        "amenity=doctors",
        "amenity=hospital",
        "amenity=veterinary",
        "healthcare=clinic",
        "healthcare=dentist",
        "healthcare=doctor",
        "healthcare=hospital",
        "healthcare=laboratory",
        "healthcare=physiotherapist",
        "healthcare=psychotherapist",
        "shop=beauty",
    ),
    "saas": (),
    "outro": (
        "amenity=language_school",
        "amenity=prep_school",
        "leisure=fitness_centre",
        "office=estate_agent",
        "shop=travel_agency",
        "tourism=apartment",
        "tourism=hotel",
    ),
}
ETIQUETAS: dict[str, str] = {
    etiqueta: tipo for tipo, lista in ETIQUETAS_POR_TIPO.items() for etiqueta in lista
}
# Só estas chaves ficam em `etiquetas` do ponto: as de seleção e o nome. Contato,
# endereço e as demais etiquetas do objeto não entram no catálogo.
CHAVES_GUARDADAS = frozenset(
    {etiqueta.split("=")[0] for etiqueta in ETIQUETAS} | {"name"}
)

UF_FRONTEIRA = "RJ"
ISO_FRONTEIRA = "BR-RJ"
NIVEL_ADMINISTRATIVO_UF = "4"
# Equivalências explícitas por UF. A grafia exibida continua sendo a da Receita.
GRAFIAS_MUNICIPAIS = {("RJ", "parati"): "paraty"}
Municipios = dict[str, set[tuple[str, str]]]
TIPOS_DE_RELACAO_COM_AREA = frozenset({"multipolygon", "boundary"})
# As chaves que selecionam o objeto (sem `name`, que só é guardado): filtrá-las já na
# leitura poupa o Python de olhar cada objeto com nome.
CHAVES_DE_SELECAO = frozenset(etiqueta.split("=")[0] for etiqueta in ETIQUETAS)
# Relações da lista que tocam o recorte e ficam incompletas: acima desta fração (1%)
# delas, o extrato é cortado ou corrompido e a carga é recusada (`geometria_incompleta`).
TETO_DESCARTADAS_POR_CEM = 1
# Tipo do índice de localizações dos nós: em arquivo, nunca na memória (`_indice_de_localizacoes`).
INDICE_EM_DISCO = "sparse_file_array"

Anel = tuple[tuple[float, float], ...]  # vértices (longitude, latitude)


class ExtratoInvalido(ErroCatalogo):
    """O extrato não pôde ser lido ou não traz a fronteira do RJ; nada foi publicado."""

    def __init__(self, motivo: str) -> None:
        self.motivo = motivo
        super().__init__(f"Extrato do OSM recusado: {motivo}.")


def tipos_esperados(etiquetas: Mapping[str, str]) -> tuple[str, ...]:
    """Tipos de negócio esperados das etiquetas do objeto, sem repetição e em ordem.

    Um valor com `;` conta cada parte (`shop=books;gift`). Vazio: o objeto não entra.
    """
    achados: set[str] = set()
    for chave, valor in etiquetas.items():
        for parte in valor.split(";"):
            tipo = ETIQUETAS.get(f"{chave}={parte.strip()}")
            if tipo is not None:
                achados.add(tipo)
    return tuple(sorted(achados))


def _dentro_do_anel(longitude: float, latitude: float, anel: Anel) -> bool:
    """Teste do raio (par-ímpar); ponto exatamente sobre a borda não é definido."""
    dentro = False
    anterior = anel[-1]
    for atual in anel:
        (x1, y1), (x2, y2) = atual, anterior
        if (y1 > latitude) != (y2 > latitude) and (
            longitude < (x2 - x1) * (latitude - y1) / (y2 - y1) + x1
        ):
            dentro = not dentro
        anterior = atual
    return dentro


@dataclass(frozen=True)
class Poligono:
    """Um anel externo e os buracos dele."""

    externo: Anel
    internos: tuple[Anel, ...] = ()

    def contem(self, longitude: float, latitude: float) -> bool:
        if not _dentro_do_anel(longitude, latitude, self.externo):
            return False
        return not any(_dentro_do_anel(longitude, latitude, a) for a in self.internos)


@dataclass(frozen=True)
class Caixa:
    """Retângulo envolvente em graus; as bordas contam como dentro."""

    oeste: float
    sul: float
    leste: float
    norte: float

    def contem(self, longitude: float, latitude: float) -> bool:
        return (
            self.oeste <= longitude <= self.leste and self.sul <= latitude <= self.norte
        )


@dataclass(frozen=True)
class Fronteira:
    """Fronteira administrativa da UF: um ou mais polígonos (ilhas)."""

    poligonos: tuple[Poligono, ...]

    def contem(self, longitude: float, latitude: float) -> bool:
        return any(p.contem(longitude, latitude) for p in self.poligonos)

    @property
    def caixa(self) -> Caixa:
        """Retângulo envolvente da fronteira (só os anéis externos delimitam)."""
        vertices = [v for p in self.poligonos for v in p.externo]
        xs, ys = [x for x, _ in vertices], [y for _, y in vertices]
        return Caixa(min(xs), min(ys), max(xs), max(ys))


@dataclass(frozen=True)
class RelatorioOsm:
    """Só contagens da leitura (sem conteúdo de objeto, #165).

    `relacoes_ignoradas_fora_do_recorte`: relações da lista sem nenhum nó de posição
    conhecida na caixa da fronteira, completas ou não. `relacoes_descartadas_incompletas`:
    relações da lista que tocam a caixa e não têm a geometria inteira; não viram ponto.
    """

    relacoes_ignoradas_fora_do_recorte: int
    relacoes_descartadas_incompletas: int
    pontos_sem_municipio: int = 0
    pontos_com_site: int = 0
    sites_descartados: int = 0
    pontos_com_sites_divergentes: int = 0


@dataclass(frozen=True)
class LeituraOsm:
    """O lote da tabela `ponto_osm` e o relatório da leitura."""

    pontos: list[dict[str, Any]]
    relatorio: RelatorioOsm


Vertice = tuple[float, float, int]  # longitude, latitude, id do nó
AneisDaArea = list[tuple[list[Vertice], list[list[Vertice]]]]


def _vertices(anel: Iterable[Any]) -> list[Vertice]:
    return [(v.lon, v.lat, v.ref) for v in anel]


def _aneis_da_area(area: Any) -> AneisDaArea:
    """Copia os anéis da área para listas comuns: o objeto do Pyosmium vale só na volta."""
    return [
        (_vertices(externo), [_vertices(i) for i in area.inner_rings(externo)])
        for externo in area.outer_rings()
    ]


def _anel(vertices: list[Vertice]) -> Anel:
    return tuple((x, y) for x, y, _ in vertices)


def _poligonos_da_area(aneis: AneisDaArea) -> list[Poligono]:
    return [
        Poligono(_anel(externo), tuple(_anel(i) for i in internos))
        for externo, internos in aneis
    ]


def _nos_dos_aneis(aneis: AneisDaArea) -> set[int]:
    return {
        no
        for externo, internos in aneis
        for anel in (externo, *internos)
        for _, _, no in anel
    }


def _e_fronteira_da_uf(tags: Any) -> bool:
    return bool(
        tags.get("boundary") == "administrative"
        and tags.get("ISO3166-2") == ISO_FRONTEIRA
        and tags.get("admin_level") == NIVEL_ADMINISTRATIVO_UF
    )


def _entidades(extrato: Path, tipo: Any) -> Any:
    """Processador do Pyosmium só do tipo de objeto pedido, sem localizações."""
    return osmium.FileProcessor(str(extrato), tipo)


def _indice_de_localizacoes(pasta: Path, nome: str) -> str:
    """Índice de localizações dos nós EM DISCO, num arquivo da pasta temporária da leitura.

    Único ponto que cria um índice: o padrão do Pyosmium (`flex_mem`) guarda a posição de
    todos os nós na memória, e foi o que estourou o limite com o extrato do Sudeste.
    `sparse_file_array` guarda um registro (id, longitude, latitude) por nó num arquivo e
    não depende do maior id (o `dense_file_array` ocupa o espaço de todos os ids até o
    maior, e os ids do OSM passam de 10 bilhões). Exige o extrato ordenado por id, como o
    `.osm.pbf` do Geofabrik. O arquivo some com a pasta temporária, também na recusa.
    """
    return f"{INDICE_EM_DISCO},{pasta / nome}"


def _abrir(extrato: Path, indice: str, *filtros: Any) -> Any:
    """Processador do Pyosmium com localizações (índice em disco) e a montagem de áreas."""
    return (
        osmium.FileProcessor(str(extrato)).with_locations(indice).with_areas(*filtros)
    )


def _vias_da_fronteira(extrato: Path) -> frozenset[int]:
    """Vias-membro da relação da fronteira do RJ; uma e só uma relação é aceita."""
    objetos: Any = osmium.FileProcessor(str(extrato), osmium.osm.RELATION)
    relacoes = [
        frozenset(m.ref for m in rel.members if m.type == "w")
        for rel in objetos
        if _e_fronteira_da_uf(rel.tags)
    ]
    if not relacoes:
        raise ExtratoInvalido("fronteira_da_uf_ausente")
    if len(relacoes) > 1:
        raise ExtratoInvalido("fronteira_da_uf_repetida")
    return relacoes[0]


def _ler_fronteira(extrato: Path, pasta: Path) -> Fronteira:
    """Monta a fronteira e recusa a que o Pyosmium só conseguiu montar em parte."""
    vias = _vias_da_fronteira(extrato)
    vistas: set[int] = set()
    nos_das_vias: set[int] = set()
    aneis: AneisDaArea | None = None
    fronteira: Fronteira | None = None
    indice = _indice_de_localizacoes(pasta, "indice-fronteira.bin")
    for objeto in _abrir(
        extrato, indice, osmium.filter.TagFilter(("boundary", "administrative"))
    ):
        if objeto.is_way() and objeto.id in vias:
            vistas.add(objeto.id)
            nos_das_vias.update(n.ref for n in objeto.nodes)
        elif (
            objeto.is_area()
            and not objeto.from_way()
            and _e_fronteira_da_uf(objeto.tags)
        ):
            aneis = _aneis_da_area(objeto)
            fronteira = Fronteira(tuple(_poligonos_da_area(aneis)))
    if fronteira is None or aneis is None:
        raise ExtratoInvalido("fronteira_da_uf_incompleta")
    if vistas != vias or not nos_das_vias <= _nos_dos_aneis(aneis):
        raise ExtratoInvalido("fronteira_da_uf_incompleta")
    return fronteira


def _centro(vertices: list[tuple[float, float]]) -> tuple[float, float]:
    """Média dos vértices (sem repetir o de fechamento), como (longitude, latitude)."""
    if len(vertices) > 1 and vertices[0] == vertices[-1]:
        vertices = vertices[:-1]
    return (
        sum(x for x, _ in vertices) / len(vertices),
        sum(y for _, y in vertices) / len(vertices),
    )


def _da_lista(relacao: Any) -> bool:
    """Relação com etiqueta da lista que o Pyosmium deveria montar como área.

    Só `type=multipolygon` e `type=boundary` viram área.
    """
    return bool(
        relacao.tags.get("type") in TIPOS_DE_RELACAO_COM_AREA
        and tipos_esperados({t.k: t.v for t in relacao.tags})
    )


def _municipal(tags: Any) -> bool:
    return bool(
        tags.get("boundary") == "administrative" and tags.get("admin_level") == "8"
    )


def _grafia(nome: str) -> str:
    texto = unicodedata.normalize("NFD", " ".join(nome.casefold().split()))
    simples = "".join(c for c in texto if not unicodedata.combining(c))
    return GRAFIAS_MUNICIPAIS.get((UF_FRONTEIRA, simples), simples)


def _municipios_rfb(estabelecimentos: Iterable[Mapping[str, Any]]) -> Municipios:
    municipios: Municipios = {}
    for registro in estabelecimentos:
        if registro["uf"] == UF_FRONTEIRA:
            nome = registro["municipio_nome"]
            municipios.setdefault(_grafia(nome), set()).add(
                (registro["municipio_codigo"], nome)
            )
    return municipios


@dataclass(frozen=True)
class _LimiteMunicipal:
    caixa: Caixa
    forma: Fronteira
    nome: str

    def contem(self, x: float, y: float) -> bool:
        if not self.caixa.contem(x, y):
            return False
        # Em divisas, ambos os municípios contam. O teste do raio isolado
        # incluiria só um lado, segundo a orientação da aresta.
        return self.forma.contem(x, y) or any(
            _na_borda(x, y, anel)
            for poligono in self.forma.poligonos
            for anel in (poligono.externo, *poligono.internos)
        )


# A posição do OSM é dada em unidades de 0,0000001 grau.
CASAS_COORDENADA_OSM = 7


def _na_borda(x: float, y: float, anel: Anel) -> bool:
    escala = 10**CASAS_COORDENADA_OSM
    x1, y1 = anel[-1]
    for x2, y2 in anel:
        if (x1 <= x <= x2 or x2 <= x <= x1) and (y1 <= y <= y2 or y2 <= y <= y1):
            # Converta antes das subtrações. O produto cruzado em inteiros
            # distingue a divisa de um ponto a uma unidade dela, sem tolerância.
            ax, ay = round(x1 * escala), round(y1 * escala)
            bx, by = round(x2 * escala), round(y2 * escala)
            px, py = round(x * escala), round(y * escala)
            if (px - ax) * (by - ay) == (py - ay) * (bx - ax):
                return True
        x1, y1 = x2, y2
    return False


def _atribuir_municipios(
    pontos: list[dict[str, Any]],
    limites: list[_LimiteMunicipal],
    municipios: Municipios,
) -> int:
    """Conte polígonos antes de consultar nomes: até um limite sem par gera ambiguidade."""
    sem_par = 0
    for ponto in pontos:
        # A média dos vértices de vias e relações pode ter casas extras.
        x = round(ponto["longitude"], CASAS_COORDENADA_OSM)
        y = round(ponto["latitude"], CASAS_COORDENADA_OSM)
        nomes = [limite.nome for limite in limites if limite.contem(x, y)]
        pares = municipios.get(nomes[0]) if len(nomes) == 1 and nomes[0] else None
        if pares and len(pares) == 1:
            ponto["municipio_codigo"], ponto["municipio_nome"] = next(iter(pares))
        else:
            sem_par += 1
    return sem_par


def _relacoes_do_recorte(
    extrato: Path,
) -> tuple[dict[int, frozenset[int]], dict[int, frozenset[int]]]:
    """Relações da lista do extrato: o id e as vias-membro de cada uma.

    Lê o extrato já reduzido ao recorte, então só traz relações que tocam a caixa. Quais
    estão completas é decidido em `_selecionar`: perder em silêncio o objeto publicaria
    um lote parcial como se fosse o extrato inteiro, então toda relação que toca o recorte
    e fica incompleta é contada, e acima do teto o extrato é recusado.
    """
    objetos: Any = osmium.FileProcessor(str(extrato), osmium.osm.RELATION)
    esperadas = {}
    municipais = {}
    for rel in objetos:
        vias = frozenset(m.ref for m in rel.members if m.type == "w")
        if _municipal(rel.tags):
            municipais[rel.id] = vias
        if _da_lista(rel):
            esperadas[rel.id] = vias
    return esperadas, municipais


def _completa(
    vias: frozenset[int],
    area: AneisDaArea | None,
    nos_das_vias: dict[int, set[int]],
) -> bool:
    """A área existe e traz todas as vias-membro e todos os nós delas."""
    return bool(
        area
        and vias <= nos_das_vias.keys()
        and set().union(*(nos_das_vias[v] for v in vias)) <= _nos_dos_aneis(area)
    )


def _toca(nos: Iterable[Any], caixa: Caixa) -> bool:
    """Algum nó de posição conhecida cai na caixa; nó sem posição não conta."""
    return any(
        n.location.valid() and caixa.contem(n.location.lon, n.location.lat) for n in nos
    )


def _posicao(
    objeto: Any, aneis: AneisDaArea | None
) -> tuple[str, int, float, float] | None:
    """(tipo, id, longitude, latitude) do objeto; `None` para o que não é ponto."""
    if objeto.is_node():
        local = objeto.location
        if not local.valid():
            raise ExtratoInvalido("localizacao_invalida")
        return "node", objeto.id, local.lon, local.lat
    if objeto.is_way():
        vertices = [(n.location.lon, n.location.lat) for n in objeto.nodes]
        if not vertices or not all(n.location.valid() for n in objeto.nodes):
            raise ExtratoInvalido("localizacao_invalida")
        longitude, latitude = _centro(vertices)
        return "way", objeto.id, longitude, latitude
    if aneis:
        longitude, latitude = _centro(list(_anel(aneis[0][0])))
        return "relation", objeto.orig_id(), longitude, latitude
    return None


def _registro(objeto: Any, posicao: tuple[str, int, float, float]) -> dict[str, Any]:
    tipo_objeto, osm_id, longitude, latitude = posicao
    etiquetas = {t.k: t.v for t in objeto.tags if t.k in CHAVES_GUARDADAS}
    return {
        "osm_id": osm_id,
        "tipo_objeto": tipo_objeto,
        "nome": etiquetas.get("name"),
        "dominio": objeto.tags.get("sift:dominio"),
        "_descartes": int(objeto.tags.get("sift:descartes", "0")),
        "_divergencia": "sift:divergencia" in objeto.tags,
        "etiquetas": etiquetas,
        "latitude": latitude,
        "longitude": longitude,
        "uf": UF_FRONTEIRA,
        "municipio_codigo": None,
        "municipio_nome": None,
    }


def _area_do_recorte(
    objeto: Any,
    municipais: dict[int, frozenset[int]],
    nos_das_vias: dict[int, set[int]],
    limites: list[_LimiteMunicipal],
    aneis_das_relacoes: dict[int, AneisDaArea],
) -> AneisDaArea | None:
    if not objeto.is_area():
        return None
    identidade = objeto.orig_id()
    municipal = _municipal(objeto.tags)
    if objeto.from_way() and not municipal:
        return None
    aneis = _aneis_da_area(objeto)
    if not objeto.from_way() and (not municipal or tipos_esperados(dict(objeto.tags))):
        aneis_das_relacoes[identidade] = aneis
    if municipal and (
        objeto.from_way()
        or (
            identidade in municipais
            and _completa(municipais[identidade], aneis, nos_das_vias)
        )
    ):
        forma = Fronteira(tuple(_poligonos_da_area(aneis)))
        limites.append(
            _LimiteMunicipal(forma.caixa, forma, _grafia(objeto.tags.get("name", "")))
        )
    return None if objeto.from_way() else aneis


def _selecionar(
    extrato: Path,
    fronteira: Fronteira,
    ignoradas_na_classificacao: int,
    pasta: Path,
    municipios: Municipios,
) -> LeituraOsm:
    """Pontos da lista dentro da fronteira, lidos do extrato reduzido ao recorte.

    O extrato reduzido só traz as relações que tocam o recorte (as de fora foram ignoradas
    e contadas uma única vez por `reduzir_para_o_recorte`, `ignoradas_na_classificacao`).
    Uma relação de fora que volta ao reduzido só como `subarea` de uma relação que toca é
    mantida pela referência: não é contada de novo aqui e não vira ponto (L-066). As que
    tocam e não têm a geometria inteira são descartadas e contadas, e nenhuma delas vira
    ponto; acima de 1% das que tocam, o extrato é recusado (`geometria_incompleta`).
    """
    caixa = fronteira.caixa
    limites: list[_LimiteMunicipal] = []
    esperadas, municipais = _relacoes_do_recorte(extrato)
    vias_das_relacoes = frozenset().union(*esperadas.values(), *municipais.values())
    nos_das_vias: dict[int, set[int]] = {}
    vias_no_recorte: set[int] = set()
    aneis_das_relacoes: dict[int, AneisDaArea] = {}
    candidatos: list[tuple[int | None, dict[str, Any]]] = []
    indice = _indice_de_localizacoes(pasta, "indice-recorte.bin")
    for objeto in _abrir(
        extrato, indice, osmium.filter.KeyFilter("boundary", *sorted(CHAVES_GUARDADAS))
    ):
        if objeto.is_way() and objeto.id in vias_das_relacoes:
            nos_das_vias[objeto.id] = {n.ref for n in objeto.nodes}
            if _toca(objeto.nodes, caixa):
                vias_no_recorte.add(objeto.id)
        aneis = _area_do_recorte(
            objeto, municipais, nos_das_vias, limites, aneis_das_relacoes
        )
        if tipos_esperados({t.k: t.v for t in objeto.tags}):
            posicao = _posicao(objeto, aneis)
            if posicao is not None and fronteira.contem(posicao[2], posicao[3]):
                da_relacao = posicao[1] if posicao[0] == "relation" else None
                candidatos.append((da_relacao, _registro(objeto, posicao)))
    tocam = {r for r, vias in esperadas.items() if vias & vias_no_recorte}
    descartadas = {
        r
        for r in tocam
        if not _completa(esperadas[r], aneis_das_relacoes.get(r), nos_das_vias)
    }
    if len(descartadas) * 100 > len(tocam) * TETO_DESCARTADAS_POR_CEM:
        raise ExtratoInvalido("geometria_incompleta")
    aceitas = tocam - descartadas
    pontos = [
        registro
        for relacao, registro in candidatos
        if relacao is None or relacao in aceitas
    ]
    return LeituraOsm(
        pontos,
        RelatorioOsm(
            relacoes_ignoradas_fora_do_recorte=ignoradas_na_classificacao,
            relacoes_descartadas_incompletas=len(descartadas),
            pontos_sem_municipio=_atribuir_municipios(pontos, limites, municipios),
            pontos_com_site=sum(p["dominio"] is not None for p in pontos),
            sites_descartados=sum(p.pop("_descartes") for p in pontos),
            pontos_com_sites_divergentes=sum(p.pop("_divergencia") for p in pontos),
        ),
    )


# Metadados necessários à montagem das áreas e das referências. Não copie
# etiquetas livres de contato nem aceite as marcas internas da origem.
_CHAVES_DO_RECORTE = CHAVES_GUARDADAS | {
    "type",
    "boundary",
    "admin_level",
    "ISO3166-2",
    "area",
    "building",
}


def _minimizar(objeto: Any) -> Any:
    """Antes do primeiro PBF temporário, substitua os sites por domínio e contagens."""
    tags = {t.k: t.v for t in objeto.tags if t.k in _CHAVES_DO_RECORTE}
    dominios = set()
    recusados = 0
    for chave in ("website", "contact:website"):
        valor = objeto.tags.get(chave)
        if valor is None:
            continue
        dominio = dominio_osm(valor)
        if dominio is None:
            recusados += 1
        else:
            dominios.add(dominio)
    if recusados:
        tags["sift:descartes"] = str(recusados)
    if len(dominios) > 1:
        tags["sift:divergencia"] = "1"
    elif dominios:
        tags["sift:dominio"] = dominios.pop()
    return objeto.replace(tags=tags)


class _EscritorReduzido:
    """Grava um extrato reduzido e o completa com as referências, sem conjunto de ids de nós.

    Faz o que o `osmium.BackReferenceWriter` faz (grava os objetos que recebe e depois
    acrescenta o que eles referenciam: os nós das vias, as vias e as relações-membro das
    relações e os nós destas vias), mas guarda os ids de nós num `array` e busca a posição
    de cada um no índice em disco. O `BackReferenceWriter` guarda os ids de nós num
    `IdSet` denso, que ocupa até ~1,4 GiB quando os ids do recorte se espalham pelo espaço
    de ids do OSM, e esse uso não volta ao fim da leitura (#184). Os nós só referenciados
    saem sem etiqueta (só a posição importa); a via e a relação referenciadas saem
    completas, e as relações-membro sem completar as próprias, como no `depth=0`.

    `indice` é o do Pyosmium com a posição de todos os nós do `extrato`, já gravado.
    """

    def __init__(self, destino: Path, extrato: Path, indice: str, pasta: Path) -> None:
        self._destino, self._extrato, self._indice = destino, extrato, indice
        self._diretos = pasta / f"{destino.name}.diretos.osm.pbf"
        self._referenciados = pasta / f"{destino.name}.referenciados.osm.pbf"
        self._escritor = osmium.SimpleWriter(self._diretos)
        self._nos = array("q")
        self._vias: set[int] = set()
        self._relacoes: set[int] = set()
        self._vias_escritas: set[int] = set()
        self._relacoes_escritas: set[int] = set()

    def __enter__(self) -> _EscritorReduzido:
        return self

    def __exit__(self, tipo: object, valor: object, retorno: object) -> None:
        if tipo is None:
            self.close()
        else:
            self._escritor.close()

    def add_node(self, no: Any) -> None:
        self._escritor.add_node(_minimizar(no))

    def add_way(self, via: Any) -> None:
        self._nos.extend(n.ref for n in via.nodes)
        self._vias_escritas.add(via.id)
        self._escritor.add_way(_minimizar(via))

    def add_relation(self, relacao: Any) -> None:
        for membro in relacao.members:
            if membro.type == "n":
                self._nos.append(membro.ref)
            elif membro.type == "w":
                self._vias.add(membro.ref)
            else:
                self._relacoes.add(membro.ref)
        self._relacoes_escritas.add(relacao.id)
        self._escritor.add_relation(_minimizar(relacao))

    def close(self) -> None:
        """Fecha o que foi gravado, busca as referências e escreve o extrato final."""
        self._escritor.close()
        self._buscar_referencias()
        mapa = osmium.index.create_map(self._indice)
        with osmium.SimpleWriter(self._destino) as saida:
            self._mesclar_nos(saida, mapa)
            self._mesclar(saida, osmium.osm.WAY)
            self._mesclar(saida, osmium.osm.RELATION)

    def _buscar_referencias(self) -> None:
        """Copia do extrato as vias e as relações referenciadas e anota os nós das vias."""
        vias = sorted(self._vias - self._vias_escritas)
        relacoes = sorted(self._relacoes - self._relacoes_escritas)
        with osmium.SimpleWriter(self._referenciados) as saida:
            if vias:
                processador: Any = osmium.FileProcessor(
                    str(self._extrato), osmium.osm.WAY
                )
                for via in processador.with_filter(osmium.filter.IdFilter(vias)):
                    self._nos.extend(n.ref for n in via.nodes)
                    saida.add_way(_minimizar(via))
            if relacoes:
                processador = osmium.FileProcessor(
                    str(self._extrato), osmium.osm.RELATION
                )
                for relacao in processador.with_filter(
                    osmium.filter.IdFilter(relacoes)
                ):
                    saida.add_relation(_minimizar(relacao))

    def _ids_dos_nos(self) -> Iterator[int]:
        anterior = None
        for id_ in sorted(self._nos):
            if id_ != anterior:
                yield id_
            anterior = id_

    def _mesclar_nos(self, saida: Any, mapa: Any) -> None:
        """Os nós gravados e os referenciados, por id; o gravado vale mais que o do índice."""
        diretos = iter(osmium.FileProcessor(str(self._diretos), osmium.osm.NODE))
        direto = next(diretos, None)
        for id_ in self._ids_dos_nos():
            while direto is not None and direto.id <= id_:
                saida.add_node(direto)
                igual = direto.id == id_
                direto = next(diretos, None)
                if igual:
                    break
            else:
                self._no_do_indice(saida, mapa, id_)
                continue
            if not igual:
                self._no_do_indice(saida, mapa, id_)
        while direto is not None:
            saida.add_node(direto)
            direto = next(diretos, None)

    @staticmethod
    def _no_do_indice(saida: Any, mapa: Any, id_: int) -> None:
        try:
            posicao = mapa.get(id_)
        except KeyError:
            return  # o nó não está no extrato: a via fica incompleta, como no original
        saida.add_node(osmium.osm.mutable.Node(id=id_, location=posicao))

    def _mesclar(self, saida: Any, tipo: Any) -> None:
        """Os objetos gravados e os referenciados de um tipo, por id; o gravado vale mais."""
        diretos: Iterator[Any] = iter(osmium.FileProcessor(str(self._diretos), tipo))
        referenciados: Iterator[Any] = iter(
            osmium.FileProcessor(str(self._referenciados), tipo)
        )
        direto, referenciado = next(diretos, None), next(referenciados, None)
        while direto is not None or referenciado is not None:
            if direto is not None and (
                referenciado is None or direto.id <= referenciado.id
            ):
                if referenciado is not None and direto.id == referenciado.id:
                    referenciado = next(referenciados, None)
                saida.add(direto)
                direto = next(diretos, None)
            elif referenciado is not None:
                saida.add(referenciado)
                referenciado = next(referenciados, None)


def _reduzir_fronteira(extrato: Path, destino: Path, indice: str, pasta: Path) -> None:
    """Grava em `destino` só a(s) relação(ões) da fronteira do RJ, com vias e nós.

    Não confere quantas são: `_ler_fronteira` recusa a ausente e a repetida.
    """
    objetos: Any = osmium.FileProcessor(str(extrato), osmium.osm.RELATION)
    with _EscritorReduzido(destino, extrato, indice, pasta) as escritor:
        for rel in objetos:
            if _e_fronteira_da_uf(rel.tags):
                escritor.add_relation(rel)


class _ViasCandidatas:
    """Ids das vias que decidem o recorte, num banco em disco (#184).

    Entram as vias-membro das relações da lista e as vias da lista, estejam dentro ou fora
    da caixa: classificar quais tocam a caixa vem depois. Um `IdTracker` do Pyosmium
    guardaria uma faixa densa de 4 MiB por 33 milhões de ids tocados; com ids de vias
    espalhados pelo espaço do OSM real, a memória cresceria com o que está fora do
    recorte. Aqui só um lote de ids fica em memória (`array`), o resto vai para o banco.
    """

    def __init__(self, caminho: Path) -> None:
        self._con: sqlite3.Connection = disco.abrir(caminho)
        disco.criar(
            self._con, "CREATE TABLE candidata (id INTEGER PRIMARY KEY) WITHOUT ROWID"
        )
        self._lote = array("q")
        self._minimo = 0
        self._maximo = -1

    def add_way(self, id_: int) -> None:
        self._lote.append(id_)
        if len(self._lote) >= disco.LOTE_DE_GRAVACAO:
            self._descarregar()

    def _descarregar(self) -> None:
        disco.gravar(
            self._con,
            "INSERT OR IGNORE INTO candidata (id) VALUES (?)",
            [(i,) for i in self._lote],
        )
        self._lote = array("q")

    def concluir(self) -> None:
        """Grava o último lote e anota a faixa de ids, para a consulta pular o banco."""
        self._descarregar()
        minimo, maximo = self._con.execute(
            "SELECT MIN(id), MAX(id) FROM candidata"
        ).fetchone()
        if minimo is not None:
            self._minimo, self._maximo = minimo, maximo

    def __contains__(self, id_: int) -> bool:
        if id_ < self._minimo or id_ > self._maximo:
            return False
        achada = self._con.execute(
            "SELECT 1 FROM candidata WHERE id = ?", (id_,)
        ).fetchone()
        return achada is not None

    def fechar(self) -> None:
        self._con.close()


def _marcar_vias_membro(alvo: Any, extrato: Path, chaves: Any) -> None:
    """Põe em `alvo` os ids das vias-membro das relações da lista."""
    for relacao in _entidades(extrato, osmium.osm.RELATION).with_filter(chaves):
        if _da_lista(relacao) or _municipal(relacao.tags):
            for membro in relacao.members:
                if membro.type == "w":
                    alvo.add_way(membro.ref)


def _marcar_vias_da_lista(alvo: Any, extrato: Path, chaves: Any) -> None:
    """Põe em `alvo` os ids das vias com etiqueta da lista."""
    for via in _entidades(extrato, osmium.osm.WAY).with_filter(chaves):
        if _municipal(via.tags) or tipos_esperados({t.k: t.v for t in via.tags}):
            alvo.add_way(via.id)


def _indexar_localizacoes(extrato: Path, indice: str) -> None:
    """Grava no `indice` (em disco) a posição de todos os nós do extrato (#184).

    Uma passada só, inteira no Pyosmium: o filtro vazio não deixa nenhum objeto chegar ao
    Python. As leituras seguintes consultam o índice sem passar pelos nós de novo.
    """
    nos: Any = osmium.FileProcessor(str(extrato), osmium.osm.NODE).with_locations(
        indice
    )
    for _ in nos.with_filter(osmium.filter.IdFilter([])):
        pass


def _toca_no_indice(nos: Iterable[Any], caixa: Caixa, mapa: Any) -> bool:
    """Algum nó tem posição conhecida no índice e ela cai na caixa; nó sem posição não conta."""
    for no in nos:
        try:
            posicao = mapa.get(no.ref)
        except KeyError:
            continue
        if posicao.valid() and caixa.contem(posicao.lon, posicao.lat):
            return True
    return False


def _vias_que_tocam(
    extrato: Path, alvo: Any, caixa: Caixa, indice: str
) -> frozenset[int]:
    """Ids das vias de `alvo` que têm algum nó com posição conhecida dentro da `caixa`.

    A posição de cada nó vem do `indice` em disco; nenhum nó passa pelo Python, as vias
    passam uma a uma (só o id é consultado no banco de `alvo`) e só os ids das vias que
    tocam ficam guardados (um `set` comum, do tamanho do recorte).
    """
    tocam: set[int] = set()
    mapa = osmium.index.create_map(indice)
    vias: Any = osmium.FileProcessor(str(extrato), osmium.osm.WAY)
    for via in vias:
        if via.id in alvo and _toca_no_indice(via.nodes, caixa, mapa):
            tocam.add(via.id)
    return frozenset(tocam)


def _gravar_nos_da_lista(
    escritor: Any, extrato: Path, caixa: Caixa, chaves: Any
) -> None:
    for no in _entidades(extrato, osmium.osm.NODE).with_filter(chaves):
        if tipos_esperados({t.k: t.v for t in no.tags}):
            if not no.location.valid():
                raise ExtratoInvalido("localizacao_invalida")
            if caixa.contem(no.location.lon, no.location.lat):
                escritor.add_node(no)


def _gravar_vias_da_lista(
    escritor: Any, extrato: Path, vias_que_tocam: frozenset[int], chaves: Any
) -> None:
    for via in _entidades(extrato, osmium.osm.WAY).with_filter(chaves):
        if via.id in vias_que_tocam and (
            _municipal(via.tags) or tipos_esperados({t.k: t.v for t in via.tags})
        ):
            escritor.add_way(via)


def _gravar_relacoes_que_tocam(
    escritor: Any, extrato: Path, vias_que_tocam: frozenset[int], chaves: Any
) -> int:
    """Grava as relações da lista que tocam a caixa e devolve quantas ignorou."""
    ignoradas = 0
    for relacao in _entidades(extrato, osmium.osm.RELATION).with_filter(chaves):
        da_lista = _da_lista(relacao)
        if not da_lista and not _municipal(relacao.tags):
            continue
        if any(m.type == "w" and m.ref in vias_que_tocam for m in relacao.members):
            escritor.add_relation(relacao)
        elif da_lista:
            ignoradas += 1
    return ignoradas


def reduzir_para_o_recorte(
    extrato: Path,
    destino: Path,
    caixa: Caixa,
    pasta: Path,
    indice: str | None = None,
) -> int:
    """Grava em `destino` só o que a leitura do recorte pode usar (#165) e conta as ignoradas.

    Classifica antes de carregar localizações ou montar anéis em Python, só com ids:
    primeiro as vias que decidem (as vias-membro de relações da lista e as vias da lista);
    depois, com o índice de localizações em disco (arquivo na `pasta`), quais delas têm
    algum nó com posição dentro da `caixa`. As relações da lista que não têm via-membro
    assim são ignoradas e contadas, e nada delas é gravado. Entram em `destino`: o nó da
    lista dentro da caixa; a via da lista com nó na caixa; a relação da lista que toca; e,
    de cada via e relação gravada, as vias-membro e todos os nós (a referência completa,
    inclusive os de fora da caixa). O extrato de origem não é alterado. Devolve quantas
    relações da lista foram ignoradas.

    `indice` é o índice de localizações do extrato, se a quem chama já o gravou
    (`_indexar_localizacoes`); sem ele, esta função grava o seu na `pasta`.

    Limite conhecido: a via que cruza a caixa sem nenhum nó dentro dela não toca o recorte.
    """
    chaves = osmium.filter.KeyFilter("boundary", *sorted(CHAVES_DE_SELECAO))
    alvo = _ViasCandidatas(pasta / "vias-candidatas.db")
    try:
        _marcar_vias_membro(alvo, extrato, chaves)
        _marcar_vias_da_lista(alvo, extrato, chaves)
        alvo.concluir()
        if indice is None:
            indice = _indice_de_localizacoes(pasta, "indice-origem.bin")
            _indexar_localizacoes(extrato, indice)
        vias_que_tocam = _vias_que_tocam(extrato, alvo, caixa, indice)
    finally:
        alvo.fechar()
    with _EscritorReduzido(destino, extrato, indice, pasta) as escritor:
        _gravar_nos_da_lista(escritor, extrato, caixa, chaves)
        _gravar_vias_da_lista(escritor, extrato, vias_que_tocam, chaves)
        return _gravar_relacoes_que_tocam(escritor, extrato, vias_que_tocam, chaves)


def ler_extrato(
    extrato: Path | str, *, estabelecimentos: Iterable[Mapping[str, Any]] = ()
) -> LeituraOsm:
    """Lote da tabela `ponto_osm` e o relatório de contagens; levanta `ExtratoInvalido`.

    Só entram objetos com etiqueta de `ETIQUETAS` dentro da fronteira do RJ do próprio
    extrato; fora dela, nada. Ponto de uma `way` ou de uma `relation` é a média dos
    vértices (do primeiro anel externo). Relação da lista que não toca a caixa da
    fronteira é ignorada; a que toca e está incompleta é descartada, e acima de 1% das que
    tocam o extrato é recusado (`geometria_incompleta`). Não grava no catálogo: só cria e
    apaga uma pasta temporária (`TMPDIR`) para os extratos reduzidos.
    """
    caminho = Path(extrato)
    if not caminho.is_file():
        raise ExtratoInvalido("extrato_ausente")
    try:
        with disco.pasta_temporaria("sift-osm-") as pasta:
            indice = _indice_de_localizacoes(pasta, "indice-origem.bin")
            _indexar_localizacoes(caminho, indice)
            reduzido_da_fronteira = pasta / "fronteira.osm.pbf"
            _reduzir_fronteira(caminho, reduzido_da_fronteira, indice, pasta)
            fronteira = _ler_fronteira(reduzido_da_fronteira, pasta)
            reduzido = pasta / "recorte.osm.pbf"
            ignoradas = reduzir_para_o_recorte(
                caminho, reduzido, fronteira.caixa, pasta, indice
            )
            return _selecionar(
                reduzido, fronteira, ignoradas, pasta, _municipios_rfb(estabelecimentos)
            )
    except ExtratoInvalido:
        raise
    except (RuntimeError, OSError, ValueError, osmium.InvalidLocationError) as erro:
        raise ExtratoInvalido("extrato_ilegivel") from erro


def ler_pontos(
    extrato: Path | str, *, estabelecimentos: Iterable[Mapping[str, Any]] = ()
) -> list[dict[str, Any]]:
    """Só o lote de `ler_extrato`; levanta `ExtratoInvalido`. Não grava nada."""
    return ler_extrato(extrato, estabelecimentos=estabelecimentos).pontos


def importar_pontos_osm(
    raiz: Path | str,
    extrato: Path | str,
    *,
    versao_fonte: str,
    estabelecimentos: Iterable[Mapping[str, Any]] = (),
) -> ResultadoPublicacao:
    """Lê o extrato e publica só a tabela `ponto_osm` (a da RFB é herdada).

    `versao_fonte` é a data do extrato (por exemplo `2026-12-01`); a licença ODbL e a
    atribuição vêm de `fonte_osm`. Extrato inválido levanta `ExtratoInvalido` antes de
    qualquer gravação; lote vazio ou inválido levanta `LoteRecusado`; em ambos o
    catálogo publicado fica como estava.
    """
    pontos = ler_pontos(extrato, estabelecimentos=estabelecimentos)
    return publicar(raiz, pontos_osm=pontos, fonte_pontos_osm=fonte_osm(versao_fonte))


__all__ = [
    "ETIQUETAS",
    "ETIQUETAS_POR_TIPO",
    "Caixa",
    "ExtratoInvalido",
    "Fronteira",
    "LeituraOsm",
    "Poligono",
    "RelatorioOsm",
    "importar_pontos_osm",
    "ler_extrato",
    "ler_pontos",
    "reduzir_para_o_recorte",
    "tipos_esperados",
]
