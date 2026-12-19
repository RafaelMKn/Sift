"""Mapa de CNAE do catálogo: bate com o documento e classifica os ramos da A14 (#112)."""

import re
from pathlib import Path

import pytest

from raio_x.catalogo import MAPA_CNAE, TIPOS_NEGOCIO, classificar_cnae

DOC = Path(__file__).parents[1] / "docs" / "coleta" / "cnae-tipos-de-negocio.md"
LINHA = re.compile(r"^\| (\d{4})-(\d)/(\d{2}) \| .*? \| `(\w+)` \| (\w+) \|", re.M)


def _linhas_do_documento() -> dict[str, tuple[str, str]]:
    texto = DOC.read_text(encoding="utf-8")
    return {a + b + c: (tipo, vale) for a, b, c, tipo, vale in LINHA.findall(texto)}


def test_mapa_e_igual_a_tabela_do_documento() -> None:
    doc = _linhas_do_documento()
    assert len(doc) == 98
    assert {k: (v.tipo_negocio, v.vale_como) for k, v in MAPA_CNAE.items()} == doc


def test_situacao_do_mapa_vem_da_lista_de_propostas_do_documento() -> None:
    texto = DOC.read_text(encoding="utf-8")
    bloco = texto.split("Continuam **Proposta**", 1)[1].split("Definições usadas", 1)[0]
    propostas = {
        a + b + c for a, b, c in re.findall(r"A4: (\d{4})-(\d)/(\d{2})", bloco)
    }
    assert propostas == {"8599604"}
    atuais = {k for k, v in MAPA_CNAE.items() if v.situacao_decisao == "proposta"}
    assert atuais == propostas


def test_tipos_do_mapa_sao_os_cinco_do_beta() -> None:
    assert set(TIPOS_NEGOCIO) == {v.tipo_negocio for v in MAPA_CNAE.values()}
    assert len(TIPOS_NEGOCIO) == 5


@pytest.mark.parametrize(
    ("principal", "secundarios", "tipo", "situacao"),
    [
        # Ramo 1: o principal está no mapa; o secundário não muda o perfil.
        ("7020400", ["6203100"], "b2b_servicos", "aceita"),
        ("8599604", [], "b2b_servicos", "proposta"),
        # `ambos` como principal também entra, com o próprio perfil.
        ("6203100", [], "saas", "aceita"),
        # Ramos 2 e 3: principal fora do mapa, secundário `ambos`; perfil proposto.
        ("4711301", ["6203100"], "saas", "proposta"),
        ("4711301", ["4713002", "4713004"], "ecommerce", "proposta"),
        # Ramo 4: dois tipos `ambos`; entra sem perfil esperado.
        ("4711301", ["4713002", "6203100"], None, "proposta"),
    ],
)
def test_classificar_cnae_entra_pelas_regras_da_a14(
    principal: str, secundarios: list[str], tipo: str | None, situacao: str
) -> None:
    classe = classificar_cnae(principal, secundarios)
    assert classe is not None
    assert (classe.tipo_negocio, classe.situacao_decisao) == (tipo, situacao)


@pytest.mark.parametrize(
    ("principal", "secundarios"),
    [
        ("4711301", []),  # ramo 5: nada no mapa
        ("4711301", ["4751201"]),  # secundário `principal` não qualifica
        ("0000000", ["9999999"]),
    ],
)
def test_classificar_cnae_fora_do_mapa_devolve_none(
    principal: str, secundarios: list[str]
) -> None:
    assert classificar_cnae(principal, secundarios) is None
