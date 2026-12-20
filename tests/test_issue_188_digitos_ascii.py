"""Dígitos só ASCII nas validações de entrada de `src/raio_x` (#188, depois da #185).

`\\d` sem `re.ASCII` aceita qualquer dígito decimal Unicode, e `int()` converte esses dígitos
sem erro: o mesmo identificador teria várias grafias. Aqui cada padrão trocado recusa os
dígitos arábico-índicos, os arábico-índicos estendidos e os de largura total, e aceita
o que já era aceito. Os dígitos aparecem como escapes, e todos os valores são sintéticos.
"""

import ast
import json
import re
from pathlib import Path
from typing import Any

import pytest
from catalogo_sintetico import cnpj_sintetico, estabelecimento

import raio_x
from raio_x.catalogo import LoteRecusado, validar_estabelecimentos
from raio_x.catalogo import armazenamento as catalogo_armazenamento
from raio_x.catalogo import consulta as catalogo_consulta
from raio_x.catalogo import validacao as catalogo_validacao
from raio_x.db import sqlite as banco_sqlite
from raio_x.discovery import candidato as discovery_candidato
from raio_x.discovery import catalogo as discovery_catalogo
from raio_x.discovery import descoberta as discovery_descoberta
from raio_x.empresas import (
    IdentidadeInvalida,
    normalizar_cnpj,
    normalizar_cnpj_raiz,
)
from raio_x.execucao import prospeccao as execucao_prospeccao
from raio_x.pistas import tipos as pistas_tipos

# Escapes: arábico-índicos (U+0660...), arábico-índicos estendidos (U+06F0...) e de
# largura total (U+FF10...). Cada tabela tem os dez dígitos, de 0 a 9.
SISTEMAS = {
    "arabico": "".join(chr(0x0660 + n) for n in range(10)),
    "arabico_estendido": "".join(chr(0x06F0 + n) for n in range(10)),
    "largura_total": "".join(chr(0xFF10 + n) for n in range(10)),
}
_PREFIXO = "0123456789abcdef"  # prefixo de cursor da descoberta e da prévia (16 hex)


def _traduzir(texto: str, tabela: str) -> str:
    return "".join(tabela[int(c)] if c in "0123456789" else c for c in texto)


def _variantes(texto: str, tabela: str) -> list[str]:
    """Troca todos os dígitos, só o primeiro, ou só o último, pelos da tabela."""
    digitos = [i for i, c in enumerate(texto) if c in "0123456789"]
    primeiro, ultimo = digitos[0], digitos[-1]
    saida = [_traduzir(texto, tabela)]
    for i in (primeiro, ultimo):
        saida.append(texto[:i] + _traduzir(texto[i], tabela) + texto[i + 1 :])
    return saida


# (padrão, valor ASCII que o padrão aceita, grupos esperados em `fullmatch`)
PADROES = {
    "empresas.cnpj_14": (re.compile(r"[0-9]{14}"), "98765432000112", None),
    "discovery.candidato._CNPJ": (discovery_candidato._CNPJ, "98765432000112", None),
    "discovery.catalogo._CURSOR_RFB": (
        discovery_catalogo._CURSOR_RFB,
        "rfb:12:98765432000112",
        ("12", "98765432000112"),
    ),
    "discovery.catalogo._CURSOR_RFB_sem_cnpj": (
        discovery_catalogo._CURSOR_RFB,
        "rfb:3:",
        ("3", None),
    ),
    "discovery.catalogo._CURSOR_OSM": (
        discovery_catalogo._CURSOR_OSM,
        "osm:7:relation:1234",
        ("7", "relation:1234"),
    ),
    "discovery.descoberta._CURSOR": (
        discovery_descoberta._CURSOR,
        f"{_PREFIXO}.123",
        (_PREFIXO, "123"),
    ),
    "execucao.prospeccao._CURSOR": (
        execucao_prospeccao._CURSOR,
        f"{_PREFIXO}.45",
        (_PREFIXO, "45"),
    ),
    "catalogo.consulta.CNPJ": (catalogo_consulta.CNPJ, "98765432000112", None),
    "catalogo.consulta.CURSOR_OSM": (
        catalogo_consulta.CURSOR_OSM,
        "way:9876",
        ("way", "9876"),
    ),
    "catalogo.validacao.CNPJ": (catalogo_validacao.CNPJ, "98765432000112", None),
    "catalogo.validacao.CNAE": (catalogo_validacao.CNAE, "4751201", None),
    "catalogo.armazenamento.NOME_VERSAO": (
        catalogo_armazenamento.NOME_VERSAO,
        f"000012-{_PREFIXO}",
        None,
    ),
    "pistas.tipos._CNPJ": (pistas_tipos._CNPJ, "98765432000112", None),
    "db.sqlite._NOME_DE_MIGRACAO": (
        banco_sqlite._NOME_DE_MIGRACAO,
        "0007_nova_tabela",
        None,
    ),
}
# O padrão do `empresas.py` é o literal de `normalizar_cnpj`; o teste de comportamento
# abaixo o exerce de verdade, e a entrada acima só cobre o formato de 14 dígitos.


@pytest.mark.parametrize("nome", [n for n in PADROES if n != "empresas.cnpj_14"])
def test_issue_188_padrao_ascii_continua_aceito_com_os_mesmos_grupos(
    nome: str,
) -> None:
    padrao, valor, grupos = PADROES[nome]
    achado = padrao.fullmatch(valor)
    assert achado is not None
    if grupos is not None:
        assert achado.groups() == grupos


@pytest.mark.parametrize("sistema", sorted(SISTEMAS))
@pytest.mark.parametrize("nome", [n for n in PADROES if n != "empresas.cnpj_14"])
def test_issue_188_padrao_recusa_digito_nao_ascii(nome: str, sistema: str) -> None:
    padrao, valor, _ = PADROES[nome]
    for variante in _variantes(valor, SISTEMAS[sistema]):
        assert variante != valor
        assert padrao.fullmatch(variante) is None, ascii(variante)


# --------------------------------------------------------- pelo ponto de entrada

CNPJ_VALIDO = cnpj_sintetico(5)


@pytest.mark.parametrize("sistema", sorted(SISTEMAS))
def test_issue_188_normalizar_cnpj_recusa_digito_nao_ascii(sistema: str) -> None:
    assert normalizar_cnpj(CNPJ_VALIDO) == CNPJ_VALIDO
    for variante in _variantes(CNPJ_VALIDO, SISTEMAS[sistema]):
        with pytest.raises(IdentidadeInvalida):
            normalizar_cnpj(variante)
    assert normalizar_cnpj(f"{CNPJ_VALIDO[:2]}.{CNPJ_VALIDO[2:]}") == CNPJ_VALIDO


@pytest.mark.parametrize("sistema", sorted(SISTEMAS))
def test_issue_188_normalizar_cnpj_raiz_recusa_digito_nao_ascii(sistema: str) -> None:
    raiz = CNPJ_VALIDO[:8]
    assert normalizar_cnpj_raiz(raiz) == raiz
    for variante in _variantes(raiz, SISTEMAS[sistema]):
        with pytest.raises(IdentidadeInvalida):
            normalizar_cnpj_raiz(variante)


@pytest.mark.parametrize("sistema", sorted(SISTEMAS))
def test_issue_188_lote_do_catalogo_recusa_cnpj_e_cnae_nao_ascii(sistema: str) -> None:
    assert validar_estabelecimentos([estabelecimento(1)])
    cnpj_ruim = _traduzir(cnpj_sintetico(1), SISTEMAS[sistema])
    cnae_ruim = _traduzir(estabelecimento(1)["cnae_principal"], SISTEMAS[sistema])
    for campo, valor in (("cnpj", cnpj_ruim), ("cnae_principal", cnae_ruim)):
        with pytest.raises(LoteRecusado) as erro:
            validar_estabelecimentos([estabelecimento(1, **{campo: valor})])
        assert {(p.codigo, p.campo) for p in erro.value.problemas} == {
            ("formato_invalido", campo)
        }
        assert valor not in str(erro.value)


# ------------------------------------------------------- nenhum `\d` sem ASCII

_RAIZ = Path(raio_x.__file__).parent
# Fora do escopo da #188: a extração de contato e de CNPJ de páginas muda o comportamento
# da coleta e pede decisão própria; os `guardrails_*` são caminho sensível.
_FORA_DO_ESCOPO = {"contatos.py", "site/extracao.py"}


def _fora_do_escopo(arquivo: Path) -> bool:
    relativo = arquivo.relative_to(_RAIZ).as_posix()
    return relativo in _FORA_DO_ESCOPO or arquivo.name.startswith("guardrails_")


def _tem_barra_d(no: ast.AST) -> bool:
    return any(
        isinstance(n, ast.Constant) and isinstance(n.value, str) and "\\d" in n.value
        for n in ast.walk(no)
    )


def _pede_ascii(chamada: ast.Call) -> bool:
    flags = [
        n
        for n in ast.walk(chamada)
        if isinstance(n, ast.Attribute)
        and isinstance(n.value, ast.Name)
        and n.value.id == "re"
        and n.attr in {"ASCII", "A"}
    ]
    inline = any(
        isinstance(n, ast.Constant) and isinstance(n.value, str) and "(?a" in n.value
        for n in ast.walk(chamada)
    )
    return bool(flags) or inline


def _chamadas_de_re_com_barra_d(arquivo: Path) -> list[tuple[int, bool]]:
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    achados = []
    for no in ast.walk(arvore):
        if (
            isinstance(no, ast.Call)
            and isinstance(no.func, ast.Attribute)
            and isinstance(no.func.value, ast.Name)
            and no.func.value.id == "re"
            and _tem_barra_d(no)
        ):
            achados.append((no.lineno, _pede_ascii(no)))
    return achados


def test_issue_188_todo_padrao_com_barra_d_do_pacote_pede_ascii() -> None:
    sem_ascii = []
    for arquivo in sorted(_RAIZ.rglob("*.py")):
        if _fora_do_escopo(arquivo):
            continue
        for linha, ascii_ok in _chamadas_de_re_com_barra_d(arquivo):
            if not ascii_ok:
                sem_ascii.append(f"{arquivo.relative_to(_RAIZ).as_posix()}:{linha}")
    assert sem_ascii == []


def test_issue_188_o_canario_enxerga_um_padrao_sem_ascii(tmp_path: Path) -> None:
    ruim = tmp_path / "ruim.py"
    ruim.write_text('import re\nX = re.compile(r"\\d{3}")\n', encoding="utf-8")
    bom = tmp_path / "bom.py"
    bom.write_text(
        'import re\nX = re.compile(r"\\d{3}", re.ASCII)\nY = re.compile(r"[0-9]+")\n',
        encoding="utf-8",
    )
    assert _chamadas_de_re_com_barra_d(ruim) == [(2, False)]
    assert _chamadas_de_re_com_barra_d(bom) == [(2, True)]


def _padroes_de_json(no: Any) -> list[str]:
    if isinstance(no, dict):
        achados = [no["pattern"]] if isinstance(no.get("pattern"), str) else []
        return achados + [p for v in no.values() for p in _padroes_de_json(v)]
    if isinstance(no, list):
        return [p for v in no for p in _padroes_de_json(v)]
    return []


def test_issue_188_esquemas_json_do_pacote_nao_usam_barra_d() -> None:
    padroes = []
    for arquivo in sorted((_RAIZ / "schemas").glob("*.json")):
        padroes += _padroes_de_json(json.loads(arquivo.read_text(encoding="utf-8")))
    assert padroes  # o esquema do lead tem um padrão de CNPJ
    assert [p for p in padroes if "\\d" in p] == []
