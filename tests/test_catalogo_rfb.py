"""Importador do recorte RJ da RFB: filtro, empresário individual, recusas e lotes (#113).

Todos os arquivos são sintéticos, no layout publicado pela RFB: `;` como separador,
campos entre aspas, sem cabeçalho, ISO-8859-1. Nada vem de coleta: os CNPJs saem do
gerador de `catalogo_sintetico`, os nomes são rótulos numerados e os municípios são
fictícios. Os testes rodam em processo, sem subprocesso.
"""

from __future__ import annotations

import inspect
import zipfile
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from catalogo_sintetico import (
    arvore,
    cnpj_sintetico,
    lote_estabelecimentos,
    manifesto_de,
)

from raio_x.catalogo import (
    MAPA_CNAE,
    LoteRecusado,
    ParametroInvalido,
    abrir,
    fonte_rfb,
    publicar,
    versao_atual,
)
from raio_x.catalogo import rfb as modulo_rfb
from raio_x.catalogo.rfb import (
    NATUREZA_EMPRESARIO_INDIVIDUAL,
    importar_rfb,
    ler_recorte_rfb,
)

PASTA_CNAES = ("4711301", "4713002", "4751201", "6203100", "6204000")
NATUREZAS = (
    ("2062", "Sociedade Empresária Limitada"),
    ("2135", "Empresário (Individual)"),
    ("2305", "Empresa Individual de Responsabilidade Limitada"),
)
MUNICIPIOS = (
    ("9001", "Município Sintético Alfa"),
    ("9002", "Município Sintético Beta"),
)


def _csv(linhas: list[list[str]]) -> bytes:
    texto = "".join(";".join(f'"{c}"' for c in linha) + "\n" for linha in linhas)
    return texto.encode("iso-8859-1")


def _estab(
    n: int,
    *,
    uf: str = "RJ",
    principal: str = "4751201",
    secundarios: str = "",
    situacao: str = "02",
    municipio: str = "9001",
) -> list[str]:
    cnpj = cnpj_sintetico(n)
    colunas = [""] * 30
    colunas[0:3] = [cnpj[:8], cnpj[8:12], cnpj[12:]]
    colunas[3] = "1"
    colunas[4] = f"Fantasia Sintética {n:04d}" if n % 2 else ""
    colunas[5] = situacao
    colunas[11], colunas[12] = principal, secundarios
    colunas[19], colunas[20] = uf, municipio
    return colunas


def _empresa(n: int, natureza: str = "2062") -> list[str]:
    return [
        cnpj_sintetico(n)[:8],
        f"Empresa Sintética {n:04d} Ltda",
        natureza,
        "49",
        "0,00",
        "05",
        "",
    ]


def _todos_os_cnaes() -> list[list[str]]:
    codigos = sorted(set(MAPA_CNAE) | set(PASTA_CNAES))
    return [[c, f"Atividade sintética {c}"] for c in codigos]


def _escrever_basicos(
    pasta: Path, estabs: list[list[str]], empresas: list[list[str]]
) -> dict[str, Path]:
    arquivos = {
        "estabelecimentos": _csv(estabs),
        "empresas": _csv(empresas),
        "cnaes": _csv(_todos_os_cnaes()),
        "municipios": _csv([list(m) for m in MUNICIPIOS]),
        "naturezas": _csv([list(n) for n in NATUREZAS]),
    }
    pasta.mkdir(parents=True, exist_ok=True)
    saida: dict[str, Path] = {}
    for nome, conteudo in arquivos.items():
        saida[nome] = pasta / f"{nome}.csv"
        saida[nome].write_bytes(conteudo)
    return saida


def _cenario(pasta: Path) -> dict[str, Path]:
    """Dentro e fora do recorte; o número é o `n` do CNPJ sintético."""
    estabs = [
        _estab(1),  # RJ, principal do mapa
        _estab(
            2, principal="4711301", secundarios="6203100,4751201"
        ),  # secundário ambos
        _estab(
            3, principal="4711301", secundarios="4751201"
        ),  # secundário só principal
        _estab(4, uf="SP"),  # fora da UF
        _estab(5, principal="6203100", municipio="9002"),  # ambos como principal
        _estab(6, situacao="08"),  # baixada continua no recorte
        _estab(7, principal="4711301"),  # nada no mapa
        _estab(
            8, principal="4711301", secundarios="4713002,6203100"
        ),  # dois tipos ambos
    ]
    empresas = [_empresa(n, "2135" if n == 5 else "2062") for n in range(1, 9)]
    empresas.append(_empresa(900))  # empresa sem estabelecimento no recorte
    return _escrever_basicos(pasta, estabs, empresas)


def _ler(arquivos: dict[str, Path], **extra: Any) -> Any:
    return ler_recorte_rfb(**arquivos, **extra)


def _por_cnpj(recorte: Any) -> dict[str, dict[str, Any]]:
    return {r["cnpj"]: r for r in recorte.estabelecimentos}


def _problemas(chamada: Callable[[], object]) -> set[str]:
    with pytest.raises(LoteRecusado) as erro:
        chamada()
    return {p.codigo for p in erro.value.problemas}


# ------------------------------------------------------- critério 1: recorte


def test_recorte_tem_so_rj_so_cnaes_do_mapa_e_secundario_so_nos_ambos(
    tmp_path: Path,
) -> None:
    recorte = _ler(_cenario(tmp_path))
    registros = _por_cnpj(recorte)

    # Entram: 1 (principal), 2 (secundário ambos), 5 (ambos), 6 (baixada), 8 (dois tipos).
    assert set(registros) == {cnpj_sintetico(n) for n in (1, 2, 5, 6, 8)}
    assert recorte.estabelecimentos_lidos == 8
    assert {r["uf"] for r in registros.values()} == {"RJ"}

    por_n = {n: registros[cnpj_sintetico(n)] for n in (1, 2, 5, 6, 8)}
    assert (por_n[1]["tipo_negocio_esperado"], por_n[1]["situacao_decisao_cnae"]) == (
        "ecommerce",
        "aceita",
    )
    # Principal fora do mapa entra só por secundário `ambos`: perfil proposto.
    assert (por_n[2]["tipo_negocio_esperado"], por_n[2]["situacao_decisao_cnae"]) == (
        "saas",
        "proposta",
    )
    assert por_n[2]["cnaes_secundarios"] == ["4751201", "6203100"]
    assert por_n[8]["tipo_negocio_esperado"] is None
    assert por_n[5]["tipo_negocio_esperado"] == "saas"


@pytest.mark.parametrize(
    ("principal", "secundarios", "entra"),
    [
        ("4751201", "", True),
        ("4711301", "", False),
        ("4711301", "4751201", False),  # secundário `principal` não qualifica
        ("4711301", "4751201,4713004", True),  # um `ambos` basta
        ("4711301", "4713004", True),
        ("4711301", "9999999", False),  # código fora do mapa
        ("4711301", " 4713004 , ,", True),  # espaços e vírgulas vazias do campo
    ],
)
def test_matriz_de_cnae_principal_e_secundario(
    tmp_path: Path, principal: str, secundarios: str, entra: bool
) -> None:
    arquivos = _escrever_basicos(
        tmp_path,
        [_estab(1, principal=principal, secundarios=secundarios), _estab(2)],
        [_empresa(1), _empresa(2)],
    )
    cnpjs = set(_por_cnpj(_ler(arquivos)))
    assert (cnpj_sintetico(1) in cnpjs) is entra
    assert cnpj_sintetico(2) in cnpjs


def test_registro_sai_no_formato_do_catalogo_com_geografia_indisponivel(
    tmp_path: Path,
) -> None:
    registro = _por_cnpj(_ler(_cenario(tmp_path)))[cnpj_sintetico(1)]
    assert registro["nome_empresarial"] == "Empresa Sintética 0001 Ltda"
    assert registro["nome_fantasia"] == "Fantasia Sintética 0001"
    assert registro["municipio_codigo"] == "9001"
    assert registro["municipio_nome"] == "Município Sintético Alfa"
    assert registro["precisao_geo"] == "indisponivel"
    assert registro["latitude"] is None and registro["longitude"] is None
    assert (
        _por_cnpj(_ler(_cenario(tmp_path)))[cnpj_sintetico(2)]["nome_fantasia"] is None
    )


@pytest.mark.parametrize(
    ("codigo", "situacao"),
    [
        ("01", "nula"),
        ("1", "nula"),
        ("02", "ativa"),
        ("2", "ativa"),
        ("03", "suspensa"),
        ("4", "inapta"),
        ("08", "baixada"),
    ],
)
def test_toda_situacao_cadastral_do_layout_e_importada_e_gravada(
    tmp_path: Path, codigo: str, situacao: str
) -> None:
    arquivos = _escrever_basicos(tmp_path, [_estab(1, situacao=codigo)], [_empresa(1)])
    assert _ler(arquivos).estabelecimentos[0]["situacao_cadastral"] == situacao


# ------------------------------------------- critério 3: empresário individual


def test_empresario_individual_vem_da_natureza_juridica(tmp_path: Path) -> None:
    arquivos = _escrever_basicos(
        tmp_path,
        [_estab(1), _estab(2), _estab(3)],
        [_empresa(1, "2135"), _empresa(2, "2062"), _empresa(3, "2305")],
    )
    registros = _por_cnpj(_ler(arquivos))
    assert NATUREZA_EMPRESARIO_INDIVIDUAL == "2135"
    marcas = {
        n: registros[cnpj_sintetico(n)]["empresario_individual"] for n in (1, 2, 3)
    }
    assert marcas == {1: True, 2: False, 3: False}
    assert registros[cnpj_sintetico(1)]["natureza_juridica"] == "2135"


# ------------------------------------------------ critério 4: sem sócios


def test_o_quadro_de_socios_nao_e_lido_nem_gravado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arquivos = _cenario(tmp_path / "rfb")
    socios = tmp_path / "rfb" / "socios0.csv"
    socios.write_bytes(
        _csv([[cnpj_sintetico(1)[:8], "2", "Sócio Sintético Sentinela"]])
    )
    abertos: list[str] = []
    original = modulo_rfb._abrir_binario

    def registrar(caminho: Path, tabela: str) -> Any:
        abertos.append(caminho.name)
        return original(caminho, tabela)

    monkeypatch.setattr(modulo_rfb, "_abrir_binario", registrar)
    raiz = tmp_path / "catalogo"
    importar_rfb(raiz, versao_fonte="2026-11", **arquivos)

    assert "socios0.csv" not in abertos
    # Cada arquivo uma vez, menos o de empresas: a primeira passada (#184) o lê antes dos
    # estabelecimentos para saber a natureza de cada empresa e decidir a máscara do fantasia.
    esperados = sorted(p.name for p in arquivos.values())
    assert sorted(abertos) == sorted([*esperados, arquivos["empresas"].name])
    assert all(
        b"Sentinela" not in p.read_bytes() for p in raiz.rglob("*") if p.is_file()
    )
    assert "socio" not in " ".join(inspect.signature(importar_rfb).parameters)
    assert "socio" not in " ".join(inspect.signature(ler_recorte_rfb).parameters)


# ------------------------------------------------ critério 5: recusas


CODIFICACOES_RECUSADAS = {
    "utf8_com_acento": '"9001";"Município Sintético"\n'.encode(),
    "utf8_com_bom": b"\xef\xbb\xbf" + b'"9001";"Municipio Sintetico"\n',
    "utf16": '"9001";"Municipio"\n'.encode("utf-16"),
    "controle_c1": b'"9001";"Munic\x93pio"\n',
    "nul_no_meio": b'"9001";"Muni\x00cipio"\n',
}


@pytest.mark.parametrize("caso", sorted(CODIFICACOES_RECUSADAS))
def test_codificacao_inesperada_recusa_com_o_motivo(tmp_path: Path, caso: str) -> None:
    arquivos = _cenario(tmp_path)
    arquivos["municipios"].write_bytes(CODIFICACOES_RECUSADAS[caso])
    assert _problemas(lambda: _ler(arquivos)) == {"codificacao_inesperada"}


def test_codificacao_inesperada_tambem_vale_para_estabelecimentos_e_empresas(
    tmp_path: Path,
) -> None:
    for arquivo in ("estabelecimentos", "empresas"):
        arquivos = _cenario(tmp_path / arquivo)
        arquivos[arquivo].write_bytes('"x";"Ação"\n'.encode())
        assert _problemas(partial(_ler, arquivos)) == {"codificacao_inesperada"}


def _truncar(arquivos: dict[str, Path]) -> None:
    dados = arquivos["estabelecimentos"].read_bytes()
    arquivos["estabelecimentos"].write_bytes(dados[: len(dados) - 40])


def _aspas_abertas(arquivos: dict[str, Path]) -> None:
    arquivos["empresas"].write_bytes(b'"123";"sem fechar;"2062"\n')


def _coluna_a_menos(arquivos: dict[str, Path]) -> None:
    arquivos["estabelecimentos"].write_bytes(_csv([_estab(1)[:-1]]))


def _dominio_com_uma_coluna(arquivos: dict[str, Path]) -> None:
    arquivos["naturezas"].write_bytes(_csv([["2062"]]))


def _zip_invalido(arquivos: dict[str, Path]) -> None:
    arquivos["cnaes"] = arquivos["cnaes"].with_suffix(".zip")
    arquivos["cnaes"].write_bytes(b"isto nao e um zip")


def _zip_com_dois_arquivos(arquivos: dict[str, Path]) -> None:
    arquivos["municipios"] = arquivos["municipios"].with_suffix(".zip")
    with zipfile.ZipFile(arquivos["municipios"], "w") as pacote:
        pacote.writestr("a.csv", "")
        pacote.writestr("b.csv", "")


def _arquivo_ausente(arquivos: dict[str, Path]) -> None:
    arquivos["empresas"] = arquivos["empresas"].with_name("nao-existe.csv")


def _sem_arquivos(arquivos: dict[str, Path]) -> None:
    arquivos["empresas"] = []  # type: ignore[assignment]


def _cnpj_com_letra(arquivos: dict[str, Path]) -> None:
    linha = _estab(1)
    linha[1] = "00A1"
    arquivos["estabelecimentos"].write_bytes(_csv([linha]))


def _cnae_secundario_invalido(arquivos: dict[str, Path]) -> None:
    arquivos["estabelecimentos"].write_bytes(_csv([_estab(1, secundarios="47512")]))


def _cnae_principal_invalido(arquivos: dict[str, Path]) -> None:
    arquivos["estabelecimentos"].write_bytes(_csv([_estab(1, principal="47512")]))


def _situacao_desconhecida(arquivos: dict[str, Path]) -> None:
    arquivos["estabelecimentos"].write_bytes(_csv([_estab(1, situacao="7")]))


def _municipio_desconhecido(arquivos: dict[str, Path]) -> None:
    arquivos["estabelecimentos"].write_bytes(_csv([_estab(1, municipio="0000")]))


def _empresa_ausente(arquivos: dict[str, Path]) -> None:
    arquivos["empresas"].write_bytes(_csv([_empresa(2)]))


def _natureza_desconhecida(arquivos: dict[str, Path]) -> None:
    arquivos["empresas"].write_bytes(_csv([_empresa(1, "9999")]))


def _empresa_repetida(arquivos: dict[str, Path]) -> None:
    arquivos["empresas"].write_bytes(_csv([_empresa(1), _empresa(1)]))


def _cnae_do_mapa_ausente(arquivos: dict[str, Path]) -> None:
    arquivos["cnaes"].write_bytes(_csv([["4751201", "Atividade sintética"]]))


def _dominio_repetido(arquivos: dict[str, Path]) -> None:
    arquivos["municipios"].write_bytes(_csv([["9001", "A"], ["9001", "B"]]))


def _codigo_de_dominio_curto(arquivos: dict[str, Path]) -> None:
    arquivos["municipios"].write_bytes(_csv([["901", "A"]]))


RECUSAS: dict[str, tuple[Callable[[dict[str, Path]], None], str]] = {
    "arquivo_truncado": (_truncar, "colunas_inesperadas"),
    "aspas_abertas": (_aspas_abertas, "formato_invalido"),
    "coluna_a_menos": (_coluna_a_menos, "colunas_inesperadas"),
    "dominio_com_uma_coluna": (_dominio_com_uma_coluna, "colunas_inesperadas"),
    "zip_invalido": (_zip_invalido, "arquivo_ilegivel"),
    "zip_com_dois_arquivos": (_zip_com_dois_arquivos, "zip_com_mais_de_um_arquivo"),
    "arquivo_ausente": (_arquivo_ausente, "arquivo_ausente"),
    "sem_arquivos": (_sem_arquivos, "arquivo_ausente"),
    "cnpj_com_letra": (_cnpj_com_letra, "formato_invalido"),
    "cnae_secundario_invalido": (_cnae_secundario_invalido, "formato_invalido"),
    "cnae_principal_invalido": (_cnae_principal_invalido, "formato_invalido"),
    "situacao_desconhecida": (_situacao_desconhecida, "formato_invalido"),
    "municipio_desconhecido": (_municipio_desconhecido, "municipio_desconhecido"),
    "empresa_ausente": (_empresa_ausente, "empresa_ausente"),
    "natureza_desconhecida": (_natureza_desconhecida, "natureza_desconhecida"),
    "empresa_repetida": (_empresa_repetida, "empresa_repetida"),
    "cnae_do_mapa_ausente": (_cnae_do_mapa_ausente, "cnae_do_mapa_ausente_na_tabela"),
    "dominio_repetido": (_dominio_repetido, "codigo_repetido"),
    "codigo_de_dominio_curto": (_codigo_de_dominio_curto, "formato_invalido"),
}


@pytest.mark.parametrize("caso", sorted(RECUSAS))
def test_arquivo_malformado_ou_inconsistente_recusa_com_o_motivo(
    tmp_path: Path, caso: str
) -> None:
    arquivos = _escrever_basicos(tmp_path, [_estab(1)], [_empresa(1)])
    preparar, motivo = RECUSAS[caso]
    preparar(arquivos)
    assert _problemas(lambda: _ler(arquivos)) == {motivo}


@pytest.mark.parametrize(
    "caso", ["utf8_com_acento", "arquivo_truncado", "empresa_ausente"]
)
def test_recusa_nao_toca_o_catalogo_publicado(tmp_path: Path, caso: str) -> None:
    raiz = tmp_path / "catalogo"
    anterior = publicar(
        raiz,
        estabelecimentos=lote_estabelecimentos(3),
        fonte_estabelecimentos=fonte_rfb("2026-10"),
    )
    foto = arvore(raiz)
    arquivos = _escrever_basicos(tmp_path / "rfb", [_estab(1)], [_empresa(1)])
    if caso == "utf8_com_acento":
        arquivos["municipios"].write_bytes(CODIFICACOES_RECUSADAS[caso])
    else:
        RECUSAS[caso][0](arquivos)

    assert _problemas(lambda: importar_rfb(raiz, versao_fonte="2026-11", **arquivos))
    assert arvore(raiz) == foto
    assert versao_atual(raiz) == anterior.versao


def _recusa_preserva_o_vigente(tmp_path: Path, arquivos: dict[str, Path]) -> set[str]:
    """Importa sobre um catálogo vigente; a recusa deixa ATUAL e árvore idênticos."""
    raiz = tmp_path / "catalogo"
    anterior = publicar(
        raiz,
        estabelecimentos=lote_estabelecimentos(3),
        fonte_estabelecimentos=fonte_rfb("2026-10"),
    )
    foto = arvore(raiz)
    motivos = _problemas(lambda: importar_rfb(raiz, versao_fonte="2026-11", **arquivos))
    assert versao_atual(raiz) == anterior.versao
    assert arvore(raiz) == foto
    return motivos


@pytest.mark.parametrize("uf", ["", "  ", "R", "RJX", "rj", "R1", "R J"])
def test_uf_malformada_recusa_a_carga_e_preserva_o_catalogo_vigente(
    tmp_path: Path, uf: str
) -> None:
    arquivos = _escrever_basicos(
        tmp_path / "rfb", [_estab(1), _estab(2, uf=uf)], [_empresa(1), _empresa(2)]
    )
    assert _recusa_preserva_o_vigente(tmp_path, arquivos) == {"formato_invalido"}


@pytest.mark.parametrize("uf", ["ZZ", "XX", "AA", "RK"])
def test_uf_inexistente_de_formato_valido_recusa_a_carga_e_preserva_o_catalogo_vigente(
    tmp_path: Path, uf: str
) -> None:
    arquivos = _escrever_basicos(
        tmp_path / "rfb", [_estab(1), _estab(2, uf=uf)], [_empresa(1), _empresa(2)]
    )
    assert _recusa_preserva_o_vigente(tmp_path, arquivos) == {"formato_invalido"}


UFS_DO_LAYOUT_FORA_DO_RECORTE = [
    "AC",
    "AL",
    "AM",
    "AP",
    "BA",
    "CE",
    "DF",
    "ES",
    "GO",
    "MA",
    "MG",
    "MS",
    "MT",
    "PA",
    "PB",
    "PE",
    "PI",
    "PR",
    "RN",
    "RO",
    "RR",
    "RS",
    "SC",
    "SE",
    "SP",
    "TO",
    "EX",
]


@pytest.mark.parametrize("uf", ["SP", "EX"])
def test_uf_valida_fora_do_recorte_e_descartada_e_a_carga_segue(
    tmp_path: Path, uf: str
) -> None:
    arquivos = _escrever_basicos(
        tmp_path / "rfb", [_estab(1), _estab(2, uf=uf)], [_empresa(1), _empresa(2)]
    )
    raiz = tmp_path / "catalogo"
    publicar(
        raiz,
        estabelecimentos=lote_estabelecimentos(3),
        fonte_estabelecimentos=fonte_rfb("2026-10"),
    )
    anterior = versao_atual(raiz)
    resultado = importar_rfb(raiz, versao_fonte="2026-11", **arquivos)
    assert resultado.gravou and versao_atual(raiz) != anterior
    with abrir(raiz) as catalogo:
        itens = catalogo.estabelecimentos(uf="RJ", limite=100).itens
    assert {e.cnpj for e in itens} == {cnpj_sintetico(1)}


def test_todas_as_ufs_do_layout_fora_do_recorte_sao_descartadas_e_a_carga_segue(
    tmp_path: Path,
) -> None:
    assert len(UFS_DO_LAYOUT_FORA_DO_RECORTE) == 27  # 26 UFs sem o RJ, mais EX
    fora = [_estab(n, uf=uf) for n, uf in enumerate(UFS_DO_LAYOUT_FORA_DO_RECORTE, 2)]
    ns = range(1, len(fora) + 2)
    arquivos = _escrever_basicos(
        tmp_path / "rfb", [_estab(1), *fora], [_empresa(n) for n in ns]
    )
    resultado = importar_rfb(tmp_path / "catalogo", versao_fonte="2026-11", **arquivos)
    assert resultado.gravou
    with abrir(tmp_path / "catalogo") as catalogo:
        itens = catalogo.estabelecimentos(uf="RJ", limite=100).itens
    assert {e.cnpj for e in itens} == {cnpj_sintetico(1)}


@pytest.mark.parametrize("arquivo", ["municipios", "estabelecimentos", "empresas"])
def test_nul_em_linha_com_acento_recusa_a_carga_e_preserva_o_catalogo_vigente(
    tmp_path: Path, arquivo: str
) -> None:
    arquivos = _cenario(tmp_path / "rfb")
    # Linha ISO-8859-1 válida (acento) com um byte nulo: cai no ramo não ASCII, e a
    # estrutura do arquivo continua correta.
    dados = arquivos[arquivo].read_bytes()
    assert b"\xe9" in dados
    arquivos[arquivo].write_bytes(dados.replace(b"\xe9", b"\xe9\x00", 1))
    assert _recusa_preserva_o_vigente(tmp_path, arquivos) == {"codificacao_inesperada"}


def test_recorte_vazio_e_recusado_e_nao_publica(tmp_path: Path) -> None:
    arquivos = _escrever_basicos(tmp_path / "rfb", [_estab(1, uf="SP")], [_empresa(1)])
    raiz = tmp_path / "catalogo"
    assert _problemas(
        lambda: importar_rfb(raiz, versao_fonte="2026-11", **arquivos)
    ) == {"lote_vazio"}
    assert not raiz.exists()


@pytest.mark.parametrize("tamanho", [0, -1, True, "3", 2.5])
def test_tamanho_de_lote_invalido_e_recusado(tmp_path: Path, tamanho: Any) -> None:
    arquivos = _cenario(tmp_path)
    with pytest.raises(ParametroInvalido, match="tamanho_lote"):
        _ler(arquivos, tamanho_lote=tamanho)


@pytest.mark.parametrize("versao", ["", "   ", None, 7])
def test_versao_da_fonte_ausente_e_recusada_antes_de_ler(
    tmp_path: Path, versao: Any
) -> None:
    raiz = tmp_path / "catalogo"
    with pytest.raises(ParametroInvalido, match="versao_fonte"):
        importar_rfb(
            raiz,
            versao_fonte=versao,
            empresas=tmp_path / "nao-existe-1",
            estabelecimentos=tmp_path / "nao-existe-2",
            cnaes=tmp_path / "nao-existe-3",
            municipios=tmp_path / "nao-existe-4",
            naturezas=tmp_path / "nao-existe-5",
        )
    assert not raiz.exists()


# ------------------------------------------------ critério 6: lotes pequenos


def _muitos(pasta: Path, quantidade: int) -> dict[str, Path]:
    estabs = [
        _estab(n, principal="4751201" if n % 2 else "4711301")
        for n in range(1, quantidade + 1)
    ]
    return _escrever_basicos(
        pasta, estabs, [_empresa(n) for n in range(1, quantidade + 1)]
    )


def test_o_arquivo_e_processado_em_lotes_menores_que_ele(tmp_path: Path) -> None:
    arquivos = _muitos(tmp_path, 11)  # 11 registros, lote de 3
    pequeno = _ler(arquivos, tamanho_lote=3)
    grande = _ler(arquivos, tamanho_lote=1000)

    assert pequeno.maior_lote == 3
    assert pequeno.estabelecimentos_lidos == 11
    assert pequeno.lotes_lidos > grande.lotes_lidos
    assert grande.maior_lote > 3
    assert pequeno.estabelecimentos == grande.estabelecimentos
    assert len(pequeno.estabelecimentos) == 6


def test_partes_e_zip_somam_como_um_arquivo_so(tmp_path: Path) -> None:
    arquivos = _muitos(tmp_path, 6)
    unico = _ler(arquivos, tamanho_lote=2)

    dados = arquivos["estabelecimentos"].read_bytes().splitlines(keepends=True)
    parte1, parte2 = tmp_path / "estab-0.csv", tmp_path / "estab-1.zip"
    parte1.write_bytes(b"".join(dados[:3]))
    with zipfile.ZipFile(parte2, "w") as pacote:
        pacote.writestr("K.ESTABELE", b"".join(dados[3:]))
    em_partes = ler_recorte_rfb(
        **{**arquivos, "estabelecimentos": [parte1, parte2]}, tamanho_lote=2
    )

    assert em_partes.estabelecimentos == unico.estabelecimentos
    assert em_partes.estabelecimentos_lidos == 6


# ------------------------------------------------------ publicação completa


def test_importar_publica_o_recorte_com_a_atribuicao_padrao_da_rfb(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "catalogo"
    resultado = importar_rfb(raiz, versao_fonte="2026-11", **_cenario(tmp_path / "rfb"))
    assert resultado.gravou

    with abrir(raiz) as catalogo:
        pagina = catalogo.estabelecimentos(uf="RJ", limite=100)
        assert pagina.proximo is None
        assert {e.cnpj for e in pagina.itens} == {
            cnpj_sintetico(n) for n in (1, 2, 5, 6, 8)
        }
        por_cnpj = {e.cnpj: e for e in pagina.itens}
        assert por_cnpj[cnpj_sintetico(5)].empresario_individual is True
        assert por_cnpj[cnpj_sintetico(6)].situacao_cadastral == "baixada"
        assert por_cnpj[cnpj_sintetico(1)].precisao_geo == "indisponivel"
        # O filtro por situação é da consulta, não do importador.
        assert {e.situacao_cadastral for e in pagina.itens} >= {"ativa", "baixada"}

    tabela = manifesto_de(raiz, resultado.versao)["tabelas"]["estabelecimento"]
    padrao = fonte_rfb("2026-11")
    assert (tabela["fonte"], tabela["licenca"], tabela["atribuicao"]) == (
        padrao.fonte,
        padrao.licenca,
        padrao.atribuicao,
    )
    assert tabela["versao_fonte"] == "2026-11"
