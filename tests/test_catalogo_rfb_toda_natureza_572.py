"""#572: a máscara do CPF no nome vale para toda natureza jurídica.

Só dados sintéticos: os números saem de `cpf_sintetico` (verificadores errados de
propósito) e os nomes são rótulos sem número.
"""

from __future__ import annotations

import zipfile
from itertools import product
from pathlib import Path
from typing import Any

import pytest
from catalogo_sintetico import cnpj_sintetico
from test_catalogo_rfb import _empresa, _escrever_basicos, _estab
from test_catalogo_rfb_cpf import (
    CASOS_INTACTOS,
    _arquivos_com,
    _cnpj_pontuado,
    _janelas,
    _pontuado,
    _preencher,
    cpf_sintetico,
)
from test_catalogo_rfb_cpf_313 import CONTROLES as CONTROLES_313
from test_catalogo_rfb_cpf_470 import PARES_OPOSTOS as PARES_OPOSTOS_470
from test_catalogo_rfb_cpf_475 import CODIGOS_PARECIDOS, PARES_OPOSTOS
from test_catalogo_rfb_digitos import (
    FORMAS,
    NUMEROS_CURTOS,
    _arquivos,
    numero,
)

from raio_x.catalogo import abrir, importar_rfb
from raio_x.catalogo import rfb as modulo_rfb
from raio_x.catalogo.rfb import CPF_MASCARA, ler_recorte_rfb, mascarar_cpf_no_nome
from raio_x.mascara_cpf import tem_sequencia_sensivel

EI = "2135"
OUTRAS_NATUREZAS = ("2062", "2305")
NATUREZAS = (EI, *OUTRAS_NATUREZAS)
BASE = 577_215_000  # faixa própria: nenhuma janela coincide com a dos outros testes
M = CPF_MASCARA


def _cpf(n: int) -> str:
    return cpf_sintetico(n, base=BASE)


# (id, razão, fantasia, razão esperada, fantasia esperada, campos que mudam)
CASOS: list[tuple[str, str, str, str, str | None, int]] = [
    (
        "numero_nos_dois",
        f"Alfa {_cpf(1)}",
        f"Loja {_pontuado(_cpf(2))}",
        f"Alfa {M}",
        f"Loja {M}",
        2,
    ),
    (
        "duas_sequencias_sem_fantasia",
        f"Beta {_cpf(3)} e {_pontuado(_cpf(4))}",
        "",
        f"Beta {M} e {M}",
        None,
        1,
    ),
    ("ja_mascarado", f"Gama {M}", f"Loja {M}", f"Gama {M}", f"Loja {M}", 0),
    ("oito_digitos", "Delta 12345678", "Loja 1", "Delta 12345678", "Loja 1", 0),
    (
        "cnpj",
        f"Epsilon {cnpj_sintetico(11)}",
        f"Loja {_cnpj_pontuado(cnpj_sintetico(11))}",
        f"Epsilon {cnpj_sintetico(11)}",
        f"Loja {_cnpj_pontuado(cnpj_sintetico(11))}",
        0,
    ),
    ("sem_numero", "Zeta Sintética", "", "Zeta Sintética", None, 0),
]
# Cada caso com cada natureza; o número da linha é o do estabelecimento.
LINHAS = dict(enumerate(product(NATUREZAS, CASOS), start=1))


def _cenario() -> dict[int, tuple[str, str, str, str]]:
    return {
        n: (caso[0], natureza, caso[1], caso[2])
        for n, (natureza, caso) in LINHAS.items()
    }


@pytest.fixture(scope="module")
def publicado(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("natureza572")
    raiz = base / "catalogo"
    arquivos = _arquivos(base / "rfb", _cenario())
    assert importar_rfb(raiz, versao_fonte="2026-11", **arquivos).gravou
    return raiz


def test_issue_572_a_mascara_vale_para_toda_natureza_juridica(publicado: Path) -> None:
    with abrir(publicado) as catalogo:
        itens = {e.cnpj: e for e in catalogo.estabelecimentos(limite=100).itens}

    assert len(itens) == len(LINHAS)
    for n, (natureza, caso) in LINHAS.items():
        item = itens[cnpj_sintetico(n)]
        nomes = (item.nome_empresarial, item.nome_fantasia)
        assert nomes == (caso[3], caso[4]), (natureza, caso[0])
        assert not any(tem_sequencia_sensivel(x) for x in nomes if x), caso[0]
        assert item.natureza_juridica == natureza
        assert item.empresario_individual is (natureza == EI)


def test_issue_572_nenhum_digito_do_cpf_esta_nos_arquivos_publicados(
    publicado: Path,
) -> None:
    procurados = set().union(*(_janelas(_cpf(n)) for n in range(1, 5)))
    assert _arquivos_com(publicado, procurados) == {}
    # Controle positivo: a mesma busca enxerga o texto dos nomes publicados.
    controle = _arquivos_com(publicado, {"Delta 12345678"})
    assert any(a.startswith("versoes/") and "estabelecimento" in a for a in controle)


def test_issue_572_o_contador_soma_todas_as_naturezas(tmp_path: Path) -> None:
    recorte = ler_recorte_rfb(**_arquivos(tmp_path, _cenario()))

    assert recorte.nomes_mascarados == sum(caso[5] for _, caso in LINHAS.values())
    assert recorte.nomes_mascarados == 3 * len(NATUREZAS)


def test_issue_572_o_mesmo_nome_em_duas_naturezas_conta_cada_campo_uma_vez(
    tmp_path: Path,
) -> None:
    razao, fantasia = f"Eta {_cpf(5)}", f"Loja {_cpf(5)}"
    nomes = {
        n: ("x", natureza, razao, fantasia)
        for n, natureza in enumerate(OUTRAS_NATUREZAS, start=1)
    }

    recorte = ler_recorte_rfb(**_arquivos(tmp_path, nomes))

    assert recorte.nomes_mascarados == 2 * len(OUTRAS_NATUREZAS)
    assert {
        (e["nome_empresarial"], e["nome_fantasia"]) for e in recorte.estabelecimentos
    } == {(f"Eta {M}", f"Loja {M}")}


def test_issue_572_o_contador_conta_por_registro_publicado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A razão conta em cada estabelecimento da empresa; o que cai na junção não conta."""
    estabs = [_estab(1), _estab(2), _estab(3)]
    estabs[1][0:2] = [estabs[0][0], "0002"]  # segundo estabelecimento da empresa 1
    estabs[2][4] = f"Loja {_cpf(7)}"
    empresas = [_empresa(1, "2062"), _empresa(3, "2305")]
    empresas[0][1] = f"Teta {_cpf(6)}"
    empresas[1][1] = "Iota\x85"  # campo com problema: a linha da empresa é descartada
    monkeypatch.setattr(modulo_rfb, "TETO_DESCARTE_POR_10_MIL", 10_000)

    recorte = ler_recorte_rfb(**_escrever_basicos(tmp_path, estabs, empresas))

    assert recorte.estabelecimentos_sem_empresa_descartada == 1
    assert [e["nome_empresarial"] for e in recorte.estabelecimentos] == [
        f"Teta {M}"
    ] * 2
    assert recorte.nomes_mascarados == 2


def _pares_que_nao_mudam() -> list[str]:
    """Os nomes que os testes da #129, #213, #313, #470 e #475 dão como iguais."""
    cnpj = cnpj_sintetico(313)
    pares = [
        f"Titular {FORMAS[forma](numero(5, tamanho))} Comércio"
        for tamanho in range(1, 9)
        for forma in sorted(FORMAS)
    ]
    pares += NUMEROS_CURTOS
    pares += [_preencher(modelo) for modelo in CASOS_INTACTOS.values()]
    pares += [f"Oficina {n} Exemplo" for n in CONTROLES_313]
    pares += [f"Oficina {cnpj} Exemplo", _cnpj_pontuado(cnpj_sintetico(3))]
    pares += PARES_OPOSTOS_470 + PARES_OPOSTOS + CODIGOS_PARECIDOS
    # O arquivo da RFB é ISO-8859-1; razão social vazia não é uma grafia a testar.
    return [p for p in dict.fromkeys(pares) if p and max(map(ord, p)) < 256]


def test_issue_572_o_que_nao_muda_continua_igual_em_outra_natureza(
    tmp_path: Path,
) -> None:
    pares = _pares_que_nao_mudam()
    assert len(pares) > 80
    assert all(mascarar_cpf_no_nome(p) == p for p in pares)
    linhas = [
        (natureza, par)
        for i, par in enumerate(pares)
        for natureza in (EI, OUTRAS_NATUREZAS[i % len(OUTRAS_NATUREZAS)])
    ]
    nomes = {
        n: ("x", natureza, par, par)
        for n, (natureza, par) in enumerate(linhas, start=1)
    }

    recorte = ler_recorte_rfb(**_arquivos(tmp_path, nomes))

    por_cnpj = {e["cnpj"]: e for e in recorte.estabelecimentos}
    assert len(por_cnpj) == len(linhas)
    for n, (natureza, par) in enumerate(linhas, start=1):
        registro = por_cnpj[cnpj_sintetico(n)]
        nomes_lidos = (registro["nome_empresarial"], registro["nome_fantasia"])
        assert nomes_lidos == (par, par), (natureza, par)
    assert recorte.nomes_mascarados == 0


def _em_formato(empresas: Path, formato: str) -> list[Path]:
    """O arquivo de empresas como a RFB o publica: solto, compactado ou em partes."""
    if formato == "zip":
        pacote = empresas.with_suffix(".zip")
        with zipfile.ZipFile(pacote, "w") as zipado:
            zipado.write(empresas, empresas.name)
        return [pacote]
    if formato == "partes":
        linhas = empresas.read_bytes().splitlines(keepends=True)
        partes = [empresas.with_name(f"empresas{i}.csv") for i in (0, 1)]
        for i, parte in enumerate(partes):
            parte.write_bytes(b"".join(linhas[i::2]))
        return partes
    return [empresas]


@pytest.mark.parametrize("formato", ["csv", "zip", "partes"])
def test_issue_572_o_arquivo_de_empresas_e_lido_uma_vez(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, formato: str
) -> None:
    arquivos = _arquivos(tmp_path, _cenario())
    partes = _em_formato(arquivos["empresas"], formato)
    abertos: list[str] = []
    original = modulo_rfb._abrir_binario

    def registrar(caminho: Path, tabela: str) -> Any:
        abertos.append(caminho.name)
        return original(caminho, tabela)

    monkeypatch.setattr(modulo_rfb, "_abrir_binario", registrar)
    recorte = ler_recorte_rfb(**{**arquivos, "empresas": partes})

    assert len(recorte.estabelecimentos) == len(LINHAS)
    nomes_das_partes = [p.name for p in partes]
    assert [a for a in abertos if a.startswith("empresas")] == nomes_das_partes
    assert abertos.index(arquivos["estabelecimentos"].name) < abertos.index(
        nomes_das_partes[0]
    )
