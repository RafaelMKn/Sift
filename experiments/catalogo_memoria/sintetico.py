"""Entradas sintéticas grandes para medir a memória da importação do catálogo (#184).

Tudo é gerado em fluxo (nada fica em memória) e é determinístico: os CNPJs vêm de um
contador com dígitos verificadores, os nomes são rótulos numerados, os municípios são
fictícios e as coordenadas ficam num retângulo qualquer. Nada vem de coleta.

Dois botões independentes, para provar que o pico de cada etapa não cresce com a entrada:

- RFB: `recorte` linhas que entram no recorte (RJ e CNAE do mapa) e `fora` linhas que
  ficam de fora (outra UF ou CNAE fora do mapa). Cada estabelecimento tem a empresa dele.
  Dobrar `fora` dobra os dois arquivos com o mesmo recorte.
- OSM: `fora` unidades de objetos inteiramente fora da caixa da fronteira (relação da
  lista, via, nós, uma via qualquer com 20 nós e um nó com etiqueta da lista). O conteúdo
  do RJ não muda. Dobrar `fora` dobra o extrato com o mesmo recorte.
- OSM, relações externas espalhadas: `relacoes_externas` relações da lista, inteiramente
  fora da caixa, cujas vias-membro (uma sem etiqueta e uma da lista) têm ids espalhados por
  todo o espaço de ids do OSM real. É o caso que faz crescer qualquer índice de ids denso.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

CNAE_DO_MAPA = "4751201"  # comércio varejista de equipamentos de informática
CNAE_FORA_DO_MAPA = "4711301"
NATUREZA = "2062"
MUNICIPIO = ("9001", "Município Sintético Alfa")
OUTROS_CNAES = ("6204000", "8630504", "6202300", "5510801")


def _digito(corpo: str) -> str:
    pesos = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    pesos = pesos[len(pesos) - len(corpo) :]
    resto = sum(int(d) * p for d, p in zip(corpo, pesos, strict=True)) % 11
    return str(0 if resto < 2 else 11 - resto)


def cnpj_sintetico(n: int) -> str:
    """CNPJ de 14 dígitos gerado por contador, com os dois dígitos verificadores."""
    corpo = f"{n:08d}0001"
    corpo += _digito(corpo)
    return corpo + _digito(corpo)


def _linha_csv(campos: list[str]) -> bytes:
    return (";".join(f'"{c}"' for c in campos) + "\n").encode("iso-8859-1")


def _estabelecimento(n: int, dentro: bool, numero_no_nome: str | None) -> list[str]:
    cnpj = cnpj_sintetico(n)
    colunas = [""] * 30
    colunas[0:3] = [cnpj[:8], cnpj[8:12], cnpj[12:]]
    colunas[3] = "1"
    colunas[4] = (
        f"Fantasia Sintética {n:08d}"
        if numero_no_nome is None
        else f"Loja {numero_no_nome} n{n}"  # a letra isola o número dos dígitos de n
    )
    colunas[5] = "02"
    # Fora do recorte: metade em outra UF e metade com CNAE fora do mapa.
    if dentro:
        colunas[11], colunas[19] = (
            OUTROS_CNAES[n % 4] if n % 3 == 0 else CNAE_DO_MAPA,
            "RJ",
        )
    elif n % 2:
        colunas[11], colunas[19] = CNAE_DO_MAPA, "SP"
    else:
        colunas[11], colunas[19] = CNAE_FORA_DO_MAPA, "RJ"
    colunas[12] = "4789099,7020400" if n % 5 == 0 else ""
    colunas[20] = MUNICIPIO[0]
    return colunas


def _empresa(n: int, natureza: str) -> list[str]:
    razao = f"Empresa Sintética {n:08d} Ltda"
    return [cnpj_sintetico(n)[:8], razao, natureza, "49", "0,00", "05", ""]


def _estabelecimento_fora_do_padrao(k: int) -> list[str]:
    """Estabelecimento de outra UF cujo CNPJ básico é malformado (letra e sete dígitos)."""
    colunas = _estabelecimento(k + 1, False, None)
    colunas[0] = f"B{k:07d}"
    colunas[11], colunas[19] = CNAE_DO_MAPA, "SP"
    return colunas


def _empresa_com_basico_fora_do_padrao(k: int) -> list[str]:
    """Empresa de CNPJ básico malformado (letra e sete dígitos), sem estabelecimento."""
    return [
        f"B{k:07d}",
        f"Empresa Sem Estabelecimento {k:08d}",
        NATUREZA,
        "49",
        "0,00",
        "05",
        "",
    ]


def _esta_no_recorte(i: int, total: int, recorte: int) -> bool:
    """`recorte` posições espalhadas de modo uniforme entre as `total` linhas."""
    return (i + 1) * recorte // total != i * recorte // total


def escrever_rfb(
    pasta: Path,
    *,
    recorte: int,
    fora: int,
    naturezas: tuple[str, ...] = (NATUREZA,),
    numero_no_nome: str | None = None,
    empresas_sem_estabelecimento: int = 0,
) -> dict[str, Path]:
    """Cria os cinco arquivos da RFB em `pasta` e devolve os caminhos por grupo.

    `recorte` estabelecimentos entram no recorte; `fora` não entram. A tabela de CNAEs
    traz todas as subclasses do mapa. Dobrar `fora` com o mesmo `recorte` dobra a entrada.

    `naturezas` são as naturezas jurídicas das empresas, em rodízio pelo número do CNPJ (a
    do empresário individual é 2135). `numero_no_nome`, se vier, é um número de 11 dígitos
    que entra no nome fantasia de todos os estabelecimentos: o pior caso da máscara do CPF,
    em que toda linha aciona a transformação (L-097). `empresas_sem_estabelecimento` são
    empresas e estabelecimentos a mais, todos fora do recorte (outra UF) e com o CNPJ
    básico fora do padrão de 8 dígitos (L-098): a entrada cresce e o recorte não.
    """
    from raio_x.catalogo.mapa_cnae import MAPA_CNAE

    pasta.mkdir(parents=True, exist_ok=True)
    total = recorte + fora
    caminhos = {
        "estabelecimentos": pasta / "Estabelecimentos0.csv",
        "empresas": pasta / "Empresas0.csv",
        "cnaes": pasta / "Cnaes.csv",
        "municipios": pasta / "Municipios.csv",
        "naturezas": pasta / "Naturezas.csv",
    }
    with (
        caminhos["estabelecimentos"].open("wb") as saida_e,
        caminhos["empresas"].open("wb") as saida_p,
    ):
        for i in range(total):
            n = 1 + i
            dentro = _esta_no_recorte(i, total, recorte)
            saida_e.write(_linha_csv(_estabelecimento(n, dentro, numero_no_nome)))
            saida_p.write(_linha_csv(_empresa(n, naturezas[n % len(naturezas)])))
        for k in range(empresas_sem_estabelecimento):
            saida_e.write(_linha_csv(_estabelecimento_fora_do_padrao(k)))
            saida_p.write(_linha_csv(_empresa_com_basico_fora_do_padrao(k)))
    codigos = sorted({*MAPA_CNAE, CNAE_FORA_DO_MAPA, *OUTROS_CNAES})
    caminhos["cnaes"].write_bytes(
        b"".join(_linha_csv([c, f"Atividade sintética {c}"]) for c in codigos)
    )
    caminhos["municipios"].write_bytes(_linha_csv(list(MUNICIPIO)))
    caminhos["naturezas"].write_bytes(
        b"".join(
            _linha_csv([natureza, "Sociedade Empresária Limitada"])
            for natureza in naturezas
        )
    )
    return caminhos


# ------------------------------------------------------------------------- OSM

# Retângulo fictício da UF e um retângulo bem longe dele.
DENTRO = (-43.5, -22.5, -42.5, -21.5)
FORA = (-35.5, -22.5, -34.5, -21.5)
FRONTEIRA = (-44.0, -23.0, -42.0, -21.0)
ID_FORA = 10_000_000  # os ids de fora vêm depois dos do RJ, em cada tipo
ID_ESPALHADO = 20_000_000  # as vias espalhadas do RJ vêm depois dos de fora
ID_EXTERNO = 30_000_000  # as relações externas espalhadas vêm depois das do RJ
MAIOR_NO = 12_000_000_000  # ordem de grandeza dos ids de nó do OSM real
MAIOR_VIA = 1_400_000_000


def _tags(etiquetas: dict[str, str]) -> str:
    return "".join(f'<tag k="{k}" v="{v}"/>' for k, v in etiquetas.items())


def _no(
    id_: int, lon: float, lat: float, etiquetas: dict[str, str] | None = None
) -> str:
    return (
        f'<node id="{id_}" version="1" lat="{lat:.6f}" lon="{lon:.6f}">'
        f"{_tags(etiquetas or {})}</node>\n"
    )


def _via(id_: int, refs: list[int], etiquetas: dict[str, str]) -> str:
    nds = "".join(f'<nd ref="{r}"/>' for r in refs)
    return f'<way id="{id_}" version="1">{nds}{_tags(etiquetas)}</way>\n'


def _relacao(id_: int, via: int, etiquetas: dict[str, str]) -> str:
    return (
        f'<relation id="{id_}" version="1"><member type="way" ref="{via}" role="outer"/>'
        f"{_tags(etiquetas)}</relation>\n"
    )


def _cantos(caixa: tuple[float, float, float, float]) -> list[tuple[float, float]]:
    oeste, sul, leste, norte = caixa
    return [(oeste, sul), (leste, sul), (leste, norte), (oeste, norte)]


DENTISTA = {"type": "multipolygon", "amenity": "dentist"}
FRONTEIRA_RJ = {
    "type": "boundary",
    "boundary": "administrative",
    "admin_level": "4",
    "ISO3166-2": "BR-RJ",
}


def _nos_do_rj(pontos: int) -> Iterator[str]:
    """Fronteira, uma relação completa dentro e `pontos` nós com etiqueta da lista."""
    for i, (x, y) in enumerate(_cantos(FRONTEIRA)):
        yield _no(1 + i, x, y)
    for i, (x, y) in enumerate(_cantos(DENTRO)):
        yield _no(10 + i, x, y)
    for i in range(pontos):
        coluna, linha = i % 100, i // 100
        lon = -43.9 + coluna * 0.0001
        lat = -22.9 + linha * 0.0001
        yield _no(1_000 + i, lon, lat, {"shop": "books", "name": f"Livraria {i:06d}"})


def _vias_do_rj() -> Iterator[str]:
    yield _via(1, [1, 2, 3, 4, 1], {})
    yield _via(10, [10, 11, 12, 13, 10], {})


def _relacoes_do_rj() -> Iterator[str]:
    yield _relacao(1, 1, FRONTEIRA_RJ)
    yield _relacao(10, 10, DENTISTA)


def _unidade_nos(k: int) -> Iterator[str]:
    """Nós da unidade `k` de fora: 4 cantos, 1 com etiqueta da lista e 20 sem etiqueta."""
    base = ID_FORA + 30 * k
    for i, (x, y) in enumerate(_cantos(FORA)):
        yield _no(base + i, x, y)
    yield _no(base + 4, FORA[0], FORA[1], {"shop": "books"})
    for i in range(20):
        yield _no(base + 5 + i, FORA[0] + i * 0.001, FORA[1] + k * 1e-6)


def _unidade_vias(k: int) -> Iterator[str]:
    base = ID_FORA + 30 * k
    yield _via(base, [base, base + 1, base + 2, base + 3, base], {})
    yield _via(base + 1, [base + 5 + i for i in range(20)], {"highway": "residential"})


def _unidade_relacao(k: int) -> str:
    base = ID_FORA + 30 * k
    return _relacao(base, base, DENTISTA)


def _via_espalhada_nos(v: int, vias: int) -> Iterator[str]:
    """Nós da via `v` do RJ, com ids espalhados por todo o espaço de ids do OSM real."""
    base = ID_ESPALHADO + v * (MAIOR_NO // vias)
    for i, (x, y) in enumerate(_cantos(DENTRO)):
        yield _no(base + i, x + v * 1e-5, y + v * 1e-5)


def _via_espalhada(v: int, vias: int) -> str:
    no = ID_ESPALHADO + v * (MAIOR_NO // vias)
    via = ID_ESPALHADO + v * (MAIOR_VIA // vias)
    return _via(via, [no, no + 1, no + 2, no + 3, no], {"shop": "clothes"})


def _externa_base(r: int, total: int, maior: int) -> int:
    """Id da unidade externa `r` de `total`, espalhada por todo o espaço de ids `maior`."""
    return ID_EXTERNO + r * (maior // total)


def _externa_nos(r: int, total: int) -> Iterator[str]:
    """Quatro nós sem etiqueta da unidade externa `r`, longe da caixa da fronteira."""
    base = _externa_base(r, total, MAIOR_NO)
    for i, (x, y) in enumerate(_cantos(FORA)):
        yield _no(base + i, x, y + r * 1e-6)


def _externa_vias(r: int, total: int) -> Iterator[str]:
    """Duas vias da unidade `r`: uma sem etiqueta e uma da lista, ambas fora da caixa."""
    no = _externa_base(r, total, MAIOR_NO)
    via = _externa_base(r, total, MAIOR_VIA)
    ciclo = [no, no + 1, no + 2, no + 3, no]
    yield _via(via, ciclo, {})
    yield _via(via + 1, ciclo, {"shop": "clothes"})


def _externa_relacao(r: int, total: int) -> str:
    via = _externa_base(r, total, MAIOR_VIA)
    membros = "".join(
        f'<member type="way" ref="{v}" role="outer"/>' for v in (via, via + 1)
    )
    return f'<relation id="{via}" version="1">{membros}{_tags(DENTISTA)}</relation>\n'


def escrever_osm(
    caminho: Path,
    *,
    pontos: int,
    fora: int,
    vias_espalhadas: int = 0,
    relacoes_externas: int = 0,
) -> Path:
    """Extrato `.osm` sintético: o RJ fixo e `fora` unidades inteiramente fora da caixa.

    O RJ traz `pontos` nós com etiqueta da lista e, se pedido, `vias_espalhadas` vias da
    lista dentro da caixa cujos ids de via e de nó se espalham por todo o espaço de ids do
    OSM real (o índice de ids do Pyosmium guarda blocos por faixa de ids). Com
    `relacoes_externas`, acrescenta essa quantidade de relações da lista inteiramente fora
    da caixa, com as vias-membro em ids espalhados pelo espaço de ids (o recorte não muda).
    Os ids ficam em ordem dentro de cada tipo, como no `.osm.pbf` do Geofabrik.
    """
    with caminho.open("w", encoding="utf-8") as saida:
        saida.write("<?xml version='1.0' encoding='UTF-8'?>\n")
        saida.write('<osm version="0.6" generator="sintetico">\n')
        saida.writelines(_nos_do_rj(pontos))
        for k in range(fora):
            saida.writelines(_unidade_nos(k))
        for v in range(vias_espalhadas):
            saida.writelines(_via_espalhada_nos(v, vias_espalhadas))
        for r in range(relacoes_externas):
            saida.writelines(_externa_nos(r, relacoes_externas))
        saida.writelines(_vias_do_rj())
        for k in range(fora):
            saida.writelines(_unidade_vias(k))
        for v in range(vias_espalhadas):
            saida.write(_via_espalhada(v, vias_espalhadas))
        for r in range(relacoes_externas):
            saida.writelines(_externa_vias(r, relacoes_externas))
        saida.writelines(_relacoes_do_rj())
        for k in range(fora):
            saida.write(_unidade_relacao(k))
        for r in range(relacoes_externas):
            saida.write(_externa_relacao(r, relacoes_externas))
        saida.write("</osm>\n")
    return caminho
