"""Memória da importação do catálogo por etapa (#184): não retém e não cresce com a entrada.

A carga real do RJ foi derrubada pelo vigia de memória: a leitura da RFB terminou com
2,5 a 2,9 GiB retidos (o recorte inteiro em dicionários) e a do OSM passou de 3 GiB. Aqui
a CLI real roda sobre entradas sintéticas (`experiments/catalogo_memoria/sintetico.py`) e a
memória de cada etapa é medida duas vezes, com a entrada simples e com a entrada dobrada
(recorte e arquivo, o dobro de linhas e de objetos).

- `tracemalloc` mede o que o Python aloca por etapa (pico e o que fica depois). É exato e
  não depende do servidor; a margem sobre o dobro é de 30%, que cobre o que não é da
  entrada (conexões, cache do SQLite e do `csv`, variação da coleta de lixo). Sem a
  correção, o pico dobra (a razão fica perto de 2).
- A memória nativa (DuckDB, Pyosmium) não aparece no `tracemalloc`: o teste do OSM mede o
  `RssAnon` de um processo novo, com vias cujos ids se espalham por todo o espaço de ids
  do OSM real, o caso em que o índice de ids do Pyosmium ocupava ~1,4 GiB.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tracemalloc
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from catalogo_cli_sintetico import argumentos_importar, entradas
from catalogo_memoria.sintetico import escrever_osm, escrever_rfb
from catalogo_sintetico import cnpj_sintetico
from test_catalogo_rfb import _empresa, _escrever_basicos, _estab
from test_catalogo_rfb_cpf import cpf_sintetico

from raio_x.catalogo import comandos, disco
from raio_x.catalogo import rfb as modulo_rfb
from raio_x.mascara_cpf import mascarar_cpf_no_nome

ETAPAS = ("leitura_rfb", "leitura_osm", "publicacao")
LOTE = 500  # lotes pequenos: a entrada de 4.500 linhas já passa de nove lotes
LOTE_DE_GRAVACAO = 200  # idem para o que a etapa grava e lê do disco por vez
RECORTE, FORA = 1_500, 3_000
PONTOS, FORA_OSM = 60, 400
# O pico dobrado pode passar do simples em até 30% (+ 64 KiB de piso para o ruído).
LIMITE_DE_CRESCIMENTO = 1.3
PISO = 64 * 1024
# O que uma etapa deixa vivo depois dela: o handle da entrada de disco, nada do recorte.
MARGEM_RETIDA = 256 * 1024


def _importar(pasta: Path) -> tuple[int, dict[str, dict[str, int]]]:
    """Roda `importar` e devolve, por etapa, o pico e o que ficou depois (alocações Python)."""
    medidas: dict[str, dict[str, int]] = {}
    original = comandos.Metrica.etapa

    @contextmanager
    def etapa(self: Any, nome: str) -> Iterator[None]:
        if nome not in ETAPAS:
            with original(self, nome):
                yield
            return
        antes = tracemalloc.get_traced_memory()[0]
        tracemalloc.reset_peak()
        try:
            with original(self, nome):
                yield
        finally:
            atual, pico = tracemalloc.get_traced_memory()
            medidas[nome] = {"pico": pico - antes, "retido": atual - antes}

    comandos.Metrica.etapa = etapa  # type: ignore[method-assign]
    argv = [
        "importar",
        "--raiz",
        str(pasta / "catalogo"),
        "--rfb",
        str(pasta / "rfb"),
        "--osm",
        str(pasta / "extrato.osm"),
        "--versao-rfb",
        "2026-11",
        "--versao-osm",
        "2026-12-01",
    ]
    tracemalloc.start()
    try:
        codigo = comandos.executar(argv)
    finally:
        tracemalloc.stop()
        comandos.Metrica.etapa = original  # type: ignore[method-assign]
    return codigo, medidas


def _medir(
    pasta: Path, fator: int, monkeypatch: pytest.MonkeyPatch
) -> dict[str, dict[str, int]]:
    monkeypatch.setattr(modulo_rfb, "TAMANHO_LOTE_PADRAO", LOTE)
    monkeypatch.setattr(disco, "LOTE_DE_GRAVACAO", LOTE_DE_GRAVACAO)
    pasta.mkdir()
    escrever_rfb(pasta / "rfb", recorte=RECORTE * fator, fora=FORA * fator)
    escrever_osm(pasta / "extrato.osm", pontos=PONTOS * fator, fora=FORA_OSM * fator)
    codigo, medidas = _importar(pasta)
    assert codigo == 0
    return medidas


@pytest.fixture(scope="module")
def medidas(
    tmp_path_factory: pytest.TempPathFactory,
) -> dict[str, dict[str, dict[str, int]]]:
    with pytest.MonkeyPatch.context() as monkeypatch:
        raiz = tmp_path_factory.mktemp("memoria")
        return {
            "simples": _medir(raiz / "simples", 1, monkeypatch),
            "dobrada": _medir(raiz / "dobrada", 2, monkeypatch),
        }


@pytest.mark.parametrize("etapa", ETAPAS)
def test_issue_184_o_pico_da_etapa_nao_cresce_com_a_entrada(
    medidas: dict[str, dict[str, dict[str, int]]], etapa: str
) -> None:
    simples, dobrada = (
        medidas["simples"][etapa]["pico"],
        medidas["dobrada"][etapa]["pico"],
    )
    assert dobrada <= simples * LIMITE_DE_CRESCIMENTO + PISO, (
        f"{etapa}: pico {simples} B com a entrada simples e {dobrada} B com o dobro"
    )


def test_issue_184_a_leitura_da_rfb_nao_retem_o_recorte_depois_da_etapa(
    medidas: dict[str, dict[str, dict[str, int]]],
) -> None:
    for tamanho in ("simples", "dobrada"):
        retido = medidas[tamanho]["leitura_rfb"]["retido"]
        assert retido <= MARGEM_RETIDA, f"{tamanho}: {retido} B vivos depois da etapa"


@pytest.mark.parametrize("etapa", ["leitura_osm", "publicacao"])
def test_issue_184_as_outras_etapas_tambem_devolvem_a_memoria(
    medidas: dict[str, dict[str, dict[str, int]]], etapa: str
) -> None:
    for tamanho in ("simples", "dobrada"):
        retido = medidas[tamanho][etapa]["retido"]
        assert retido <= MARGEM_RETIDA, f"{tamanho}: {retido} B vivos depois da etapa"


# --------------------------------------- o catálogo publicado não muda (mesmo hash)

# Valores gerados com o código de antes da #184 (a `main` ca54aac), sobre as mesmas
# entradas sintéticas: `entrada_sha256` e o SHA-256 do conteúdo de cada tabela. Na
# conferência de antes e depois, os arquivos Parquet, o manifesto e o `LICENCAS.md`
# também saíram byte a byte iguais (a árvore inteira da versão publicada).
# O `entrada_sha256` inclui o crédito das fontes, que mudou com o link da ODbL (#531); o
# conteúdo das tabelas é o mesmo de antes.
ESPERADO = {
    "cli": {
        "entrada_sha256": "1f7942404b1d5ff124a7fdf9ba78332538bcb45bbaa7b235996a06ae0de2003e",
        "linhas": {"estabelecimento": 5, "ponto_osm": 7},
        "tabelas": {
            "estabelecimento": "27fb83b8bd9b5d0573e4b1b5f4fe92245a650833c3302d78caa50e6f89462df1",
            "ponto_osm": "4a99294b6e2aff97a710df32adf8f0617a3fe97b81eb47726b008c1d407f583b",
        },
    },
    "sintetica": {
        "entrada_sha256": "d654a56b446af39a7529cc77f31f3c0b9480eb685146e6a5223b16a28fd25d37",
        "linhas": {"estabelecimento": 3000, "ponto_osm": 341},
        "tabelas": {
            "estabelecimento": "52dc8e2a813b10ef22e260783297cf5ca1f9cb19a9742b605f3fe3450a919509",
            "ponto_osm": "4f63dccef2da42728ddec034540340fc2159f4b2e8f227aff29cf720d146f25d",
        },
    },
}


def _entradas_do_caso(caso: str, pasta: Path) -> tuple[Path, Path]:
    if caso == "cli":
        return entradas(pasta)
    rfb = escrever_rfb(pasta / "rfb", recorte=3000, fora=7000)["estabelecimentos"]
    osm = escrever_osm(pasta / "extrato.osm", pontos=300, fora=300, vias_espalhadas=40)
    return rfb.parent, osm


@pytest.mark.parametrize("caso", sorted(ESPERADO))
def test_issue_184_catalogo_publicado_e_identico_ao_de_antes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], caso: str
) -> None:
    rfb, osm = _entradas_do_caso(caso, tmp_path / "entradas")
    raiz = tmp_path / "catalogo"
    assert comandos.executar(argumentos_importar(raiz, rfb, osm)[1:]) == 0
    resultado = json.loads(capsys.readouterr().out)
    esperado = ESPERADO[caso]
    assert resultado["entrada_sha256"] == esperado["entrada_sha256"]
    assert resultado["linhas"] == esperado["linhas"]
    (versao,) = (raiz / "versoes").iterdir()
    manifesto = json.loads((versao / "MANIFESTO.json").read_text(encoding="utf-8"))
    conteudo = {t: d["sha256_conteudo"] for t, d in manifesto["tabelas"].items()}
    assert conteudo == esperado["tabelas"]


# ------------------------------------------------- memória nativa do Pyosmium

VIAS_ESPALHADAS = 400
# Sem a correção o índice de ids do Pyosmium passa de 1,2 GiB com estas 400 vias; com ela,
# a leitura do recorte fica na casa de algumas dezenas de MiB. 300 MiB separa os dois com
# folga para o interpretador e as bibliotecas (cerca de 60 MiB) e para o que a CLI aloca.
LIMITE_ANONIMO_MIB = 300

_PROGRAMA = """
import json, sys
sys.path[:0] = sys.argv[2:]
from catalogo_memoria.medir import Vigia, rss_anonimo_mib
from raio_x.catalogo.osm import ler_extrato
vigia = Vigia(minimo_disponivel_mib=768)
vigia.iniciar()
with vigia.medir("osm"):
    leitura = ler_extrato(sys.argv[1])
vigia.parar()
print(json.dumps({
    "pontos": len(leitura.pontos),
    "ignoradas": leitura.relatorio.relacoes_ignoradas_fora_do_recorte,
    **vigia.picos["osm"],
}))
"""


def test_issue_184_leitura_do_osm_nao_depende_do_espaco_de_ids(tmp_path: Path) -> None:
    extrato = escrever_osm(
        tmp_path / "espalhado.osm",
        pontos=PONTOS,
        fora=FORA_OSM,
        vias_espalhadas=VIAS_ESPALHADAS,
    )
    caminhos = [p for p in sys.path if p.endswith(("/src", "/experiments"))]
    saida = subprocess.run(  # noqa: S603
        [sys.executable, "-c", _PROGRAMA, str(extrato), *caminhos],
        check=True,
        capture_output=True,
        text=True,
    )
    medida = json.loads(saida.stdout)
    assert medida["pontos"] == PONTOS + 1 + VIAS_ESPALHADAS
    crescimento = medida["pico_anonima_mib"] - medida["antes_mib"]
    assert crescimento < LIMITE_ANONIMO_MIB, f"RssAnon cresceu {crescimento:.0f} MiB"


# ------------------- relações externas com ids espalhados (o laudo do PR #190, bloqueio 1)

RELACOES_EXTERNAS = (1, 20, 40, 160)
# O pico com 160 relações externas pode passar do pico com 1 em no máximo isto. Sem a
# correção, cada faixa de 33 milhões de ids de via tocada custava 4 MiB (31, 101 e 181 MiB
# de pico com 1, 20 e 40 relações no laudo); com ela, a diferença fica no ruído do alocador.
CRESCIMENTO_MAXIMO_MIB = 25


def _ler_em_processo_novo(extrato: Path) -> dict[str, float]:
    caminhos = [p for p in sys.path if p.endswith(("/src", "/experiments"))]
    saida = subprocess.run(  # noqa: S603
        [sys.executable, "-c", _PROGRAMA, str(extrato), *caminhos],
        check=True,
        capture_output=True,
        text=True,
    )
    return dict(json.loads(saida.stdout))


def test_issue_184_relacoes_externas_espalhadas_nao_aumentam_o_pico(
    tmp_path: Path,
) -> None:
    picos: dict[int, float] = {}
    for externas in RELACOES_EXTERNAS:
        extrato = escrever_osm(
            tmp_path / f"externas-{externas}.osm",
            pontos=PONTOS,
            fora=0,
            relacoes_externas=externas,
        )
        medida = _ler_em_processo_novo(extrato)
        assert medida["pontos"] == PONTOS + 1  # o recorte não muda: só a de dentro
        assert medida["ignoradas"] == externas  # as externas são contadas, não lidas
        picos[externas] = medida["pico_anonima_mib"] - medida["antes_mib"]
    crescimento = picos[max(RELACOES_EXTERNAS)] - picos[min(RELACOES_EXTERNAS)]
    assert crescimento < CRESCIMENTO_MAXIMO_MIB, (
        f"pico por nº de relações externas (MiB): {picos}"
    )


# --------------------- a máscara do CPF no pior caso não cria memória por registro (L-097)

PIOR_CASO = (5_000, 20_000)
# O que sobra entre 5 mil e 20 mil registros: o ruído do interpretador e do SQLite. Guardar
# o nome original de cada registro custa ~125 B por linha (1,9 MB a mais com 15 mil).
LIMITE_DO_PIOR_CASO = 256 * 1024
NUMERO_DE_11_DIGITOS = cpf_sintetico(7)  # verificadores errados (o gerador confere)


def _pico_da_leitura(pasta: Path, registros: int) -> tuple[int, int, int]:
    """Pico das alocações Python da leitura, quantos nomes a máscara mudou e quantos
    registros saíram com o número no nome.

    Todo estabelecimento do recorte traz um número de 11 dígitos no nome fantasia, então
    todo registro aciona a máscara: metade são empresários individuais e metade empresas
    comuns, e a máscara vale para as duas (#572).
    """
    arquivos = escrever_rfb(
        pasta,
        recorte=registros,
        fora=0,
        naturezas=("2135", "2062"),
        numero_no_nome=NUMERO_DE_11_DIGITOS,
    )
    tracemalloc.start()
    try:
        with modulo_rfb.recorte_rfb_em_disco(
            **arquivos,  # type: ignore[arg-type]
            tamanho_lote=LOTE,
        ) as recorte:
            pico = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()  # a conferência do que foi publicado não entra na medida
            com_o_numero = sum(
                NUMERO_DE_11_DIGITOS in r["nome_fantasia"] for r in recorte.registros()
            )
            return pico, recorte.nomes_mascarados, com_o_numero
    finally:
        if tracemalloc.is_tracing():
            tracemalloc.stop()


def test_issue_184_mascara_em_toda_linha_nao_cresce_a_memoria_da_leitura(
    tmp_path: Path,
) -> None:
    medidas = {n: _pico_da_leitura(tmp_path / str(n), n) for n in PIOR_CASO}
    menor, maior = PIOR_CASO
    # A regra do campo vale nos dois tamanhos: todo registro tem o nome mascarado, nenhum
    # sai com o número.
    assert {n: m[1] for n, m in medidas.items()} == {n: n for n in PIOR_CASO}
    assert {n: m[2] for n, m in medidas.items()} == {n: 0 for n in PIOR_CASO}
    pico = {n: m[0] for n, m in medidas.items()}
    assert pico[maior] - pico[menor] <= LIMITE_DO_PIOR_CASO, (
        f"pico de {pico[menor]} B com {menor} registros e {pico[maior]} B com {maior}"
    )


# ----- empresas de fora do recorte com CNPJ básico malformado não criam memória (L-098)

EMPRESAS_SEM_ESTABELECIMENTO = (5_000, 20_000)
RECORTE_DO_CASO = 500


def _pico_com_empresas_sem_estabelecimento(
    pasta: Path, empresas: int
) -> tuple[int, int]:
    """Pico das alocações Python da leitura e quantos registros ela devolveu.

    O recorte e o lote ficam fixos; só o arquivo de empresas cresce, com empresas que não
    têm estabelecimento no recorte e cujo CNPJ básico não tem 8 dígitos.
    """
    arquivos = escrever_rfb(
        pasta,
        recorte=RECORTE_DO_CASO,
        fora=0,
        empresas_sem_estabelecimento=empresas,
    )
    tracemalloc.start()
    try:
        with modulo_rfb.recorte_rfb_em_disco(
            **arquivos,  # type: ignore[arg-type]
            tamanho_lote=LOTE,
        ) as recorte:
            pico = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            return pico, sum(1 for _ in recorte.registros())
    finally:
        if tracemalloc.is_tracing():
            tracemalloc.stop()


def test_issue_184_empresas_fora_do_recorte_com_basico_malformado_nao_crescem_a_memoria(
    tmp_path: Path,
) -> None:
    medidas = {
        n: _pico_com_empresas_sem_estabelecimento(tmp_path / str(n), n)
        for n in EMPRESAS_SEM_ESTABELECIMENTO
    }
    menor, maior = EMPRESAS_SEM_ESTABELECIMENTO
    # O recorte não muda; só a entrada cresce.
    assert {n: m[1] for n, m in medidas.items()} == {
        menor: RECORTE_DO_CASO,
        maior: RECORTE_DO_CASO,
    }
    assert medidas[maior][0] - medidas[menor][0] <= LIMITE_DO_PIOR_CASO, (
        f"pico de {medidas[menor][0]} B com {menor} empresas a mais e "
        f"{medidas[maior][0]} B com {maior}"
    )


# ------- com números nos nomes, só a máscara muda em relação ao de antes (#184, #572)

_CPF_DO_CASO = cpf_sintetico(3)  # verificadores errados (o gerador confere)
NUMEROS_NO_NOME = (
    "",
    _CPF_DO_CASO,
    f"{_CPF_DO_CASO[:3]}.{_CPF_DO_CASO[3:6]}.{_CPF_DO_CASO[6:9]}-{_CPF_DO_CASO[9:]}",
    f"{_CPF_DO_CASO[:3]} {_CPF_DO_CASO[3:6]} {_CPF_DO_CASO[6:9]} {_CPF_DO_CASO[9:]}",
    "12345678000195",
    "12.345.678/0001-95",
    "1234567890",
    "123456789012",
)
NATUREZAS_DO_CASO = ("2135", "2062", "2135", "2062", "2062")
# SHA-256 do JSON dos registros, em ordem, e `nomes_mascarados`. `ANTES_DA_572` foi gerado
# com a leitura de antes da #184 (a `main` ca54aac), quando a máscara valia só para a
# natureza 2135; `ESPERADO_COM_NUMEROS`, com a máscara em toda natureza (#572).
ANTES_DA_572 = (
    "70ff80be7bd7901dd922dddc834fe033f41cd5007856ef7b6bd854f7c50685bd",
    114,
)
ESPERADO_COM_NUMEROS = (
    "a0769337c422e0faaa2363a9f69c9078c45d75c832c9422fa248f134fc17e5b2",
    282,
)


def _sha(registros: list[dict[str, Any]]) -> str:
    return hashlib.sha256(
        json.dumps(registros, ensure_ascii=False).encode()
    ).hexdigest()


def _leitura_com_numeros(
    pasta: Path,
) -> tuple[list[dict[str, Any]], dict[str, tuple[str, str | None]], int]:
    """Registros lidos, os nomes que vieram na entrada (por CNPJ) e `nomes_mascarados`."""
    estabelecimentos: list[list[str]] = []
    empresas: list[list[str]] = []
    crus: dict[str, tuple[str, str | None]] = {}
    for n in range(1, 401):
        estabelecimento, empresa = _estab(n), _empresa(n, NATUREZAS_DO_CASO[n % 5])
        numero = NUMEROS_NO_NOME[(n // 5) % len(NUMEROS_NO_NOME)]
        estabelecimento[4] = f"Loja {numero} {n}" if n % 7 else ""
        empresa[1] = f"Razão {NUMEROS_NO_NOME[(n // 3) % len(NUMEROS_NO_NOME)]} {n}"
        crus[cnpj_sintetico(n)] = (empresa[1], estabelecimento[4] or None)
        estabelecimentos.append(estabelecimento)
        empresas.append(empresa)
    arquivos = _escrever_basicos(pasta, estabelecimentos, empresas)
    recorte = modulo_rfb.ler_recorte_rfb(**arquivos, tamanho_lote=64)  # type: ignore[arg-type]
    return recorte.estabelecimentos, crus, recorte.nomes_mascarados


def test_issue_572_registros_com_numeros_nos_nomes_mudam_so_na_mascara(
    tmp_path: Path,
) -> None:
    registros, crus, mascarados = _leitura_com_numeros(tmp_path)
    assert (_sha(registros), mascarados) == ESPERADO_COM_NUMEROS
    # Fora da 2135, devolver o nome que veio na entrada refaz, byte a byte, o de antes:
    # nenhum outro campo mudou, e o nome que muda é o que a função da máscara devolve.
    de_antes, devolvidos = [], 0
    for registro in registros:
        razao, fantasia = crus[registro["cnpj"]]
        sem_cpf = (
            mascarar_cpf_no_nome(razao),
            mascarar_cpf_no_nome(fantasia) if fantasia else None,
        )
        assert (registro["nome_empresarial"], registro["nome_fantasia"]) == sem_cpf
        if registro["natureza_juridica"] != "2135":
            devolvidos += (sem_cpf[0] != razao) + (sem_cpf[1] != fantasia)
            registro = {
                **registro,
                "nome_empresarial": razao,
                "nome_fantasia": fantasia,
            }
        de_antes.append(registro)
    assert devolvidos > 0
    assert (_sha(de_antes), mascarados - devolvidos) == ANTES_DA_572
