"""Manifesto de adaptador (#150): carga válida e recusa de manifesto inválido."""

import re
from pathlib import Path
from typing import Any

import pytest

from raio_x.pistas import FONTES_DE_POLITICA, Manifesto, ManifestoInvalido

RAIZ = Path(__file__).resolve().parents[2]
POLITICAS = RAIZ / "docs" / "coleta" / "politicas-fontes.md"

VALIDO: dict[str, Any] = {
    "nome": "leitor_site",
    "accepts": ["dominio"],
    "emits": ["cnpj", "perfil_plataforma"],
    "capabilities": ["ler_site"],
    "custo": 2,
    "limite": 10,
    "politica": "Sites das empresas (HTTPX + lxml, Extruct)",
}


def test_carrega_manifesto_valido_de_um_dicionario_como_o_do_json() -> None:
    manifesto = Manifesto.carregar(VALIDO)
    assert manifesto.accepts == ("dominio",)
    assert manifesto.emits == ("cnpj", "perfil_plataforma")
    assert manifesto.capabilities == ("ler_site",)
    assert (manifesto.custo, manifesto.limite) == (2, 10)


@pytest.mark.parametrize("campo", sorted(VALIDO))
def test_campo_ausente_e_recusado_com_o_nome_do_campo(campo: str) -> None:
    dados = {k: v for k, v in VALIDO.items() if k != campo}
    with pytest.raises(ManifestoInvalido, match=f"Campos ausentes.*{campo}"):
        Manifesto.carregar(dados)


def test_campo_desconhecido_e_manifesto_que_nao_e_objeto_sao_recusados() -> None:
    with pytest.raises(ManifestoInvalido, match="Campos desconhecidos.*extra"):
        Manifesto.carregar({**VALIDO, "extra": 1})
    with pytest.raises(ManifestoInvalido, match="deve ser um objeto"):
        Manifesto.carregar(["leitor_site"])  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("campo", "valor", "motivo"),
    [
        ("nome", "", "nome inválido"),
        ("nome", "Leitor Site", "nome inválido"),
        ("nome", None, "nome inválido"),
        ("accepts", [], "accepts deve ser uma lista não vazia"),
        ("accepts", "dominio", "accepts deve ser uma lista não vazia"),
        ("accepts", ["dominio", "dominio"], "accepts não pode repetir"),
        ("accepts", [["dominio"]], "accepts deve conter só textos"),
        ("accepts", ["pessoa"], "accepts tem tipo de nó desconhecido"),
        ("emits", [], "emits deve ser uma lista não vazia"),
        ("emits", ["cnpj", 3], "emits tem tipo de nó desconhecido"),
        ("capabilities", [], "capabilities deve ser uma lista não vazia"),
        ("capabilities", ["Ler Site"], "capabilities inválido"),
        ("capabilities", ["ler", "ler"], "capabilities não pode repetir"),
        ("custo", -1, "custo deve ser um inteiro"),
        ("custo", 1.5, "custo deve ser um inteiro"),
        ("custo", True, "custo deve ser um inteiro"),
        ("custo", "2", "custo deve ser um inteiro"),
        ("limite", 0, "limite deve ser um inteiro maior ou igual a 1"),
        ("limite", None, "limite deve ser um inteiro"),
        ("politica", "", "politica deve ser o nome de uma fonte"),
        ("politica", "Fonte inventada", "politica deve ser o nome de uma fonte"),
        ("politica", None, "politica deve ser o nome de uma fonte"),
    ],
)
def test_manifesto_invalido_e_recusado_com_o_motivo(
    campo: str, valor: object, motivo: str
) -> None:
    with pytest.raises(ManifestoInvalido, match=motivo):
        Manifesto.carregar({**VALIDO, campo: valor})


def test_a_mensagem_de_recusa_nao_repete_o_valor_recebido() -> None:
    with pytest.raises(ManifestoInvalido) as erro:
        Manifesto.carregar({**VALIDO, "politica": "valor-sentinela-xyz"})
    assert "valor-sentinela-xyz" not in str(erro.value)


def test_as_fontes_do_codigo_sao_exatamente_as_secoes_da_politica_de_fontes() -> None:
    texto = POLITICAS.read_text(encoding="utf-8")
    fontes = texto.split("\n## Fontes\n", 1)[1].split("\n## ", 1)[0]
    titulos = re.findall(r"^### (.+)$", fontes, flags=re.MULTILINE)
    titulos.remove("Fontes descartadas")
    assert list(FONTES_DE_POLITICA) == titulos


def test_fontes_sem_adaptador_espelham_o_documento() -> None:
    from raio_x.pistas.manifesto import FONTES_SEM_ADAPTADOR

    texto = POLITICAS.read_text(encoding="utf-8")
    secao = texto.split("\n## Fontes sem adaptador\n", 1)[1].split("\n## ", 1)[0]
    titulos = re.findall(r"^### (.+)$", secao, flags=re.MULTILINE)
    assert list(FONTES_SEM_ADAPTADOR) == titulos == ["CNES (estabelecimentos)"]
    assert set(titulos).isdisjoint(FONTES_DE_POLITICA)


@pytest.mark.parametrize("fonte", ["cnes", "CNES (estabelecimentos)"])
def test_manifesto_recusa_cnes_por_codigo_e_titulo(fonte: str) -> None:
    with pytest.raises(ManifestoInvalido, match="politica deve ser"):
        Manifesto.carregar({**VALIDO, "politica": fonte})
