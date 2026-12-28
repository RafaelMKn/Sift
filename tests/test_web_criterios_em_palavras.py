"""A tela diz em palavras todo critério que o servidor lê (issue 560).

A tela não importa o Python: este teste lê as tabelas de `web/src/estrategia/criterios.ts`.
Campo ou operador novo no servidor, sem entrada na tabela, faz o teste falhar.
"""

from __future__ import annotations

import re
from pathlib import Path

from raio_x.execucao import criterios_icp
from raio_x.web.formato_dos_criterios import formato_esperado

TABELAS = Path(__file__).parents[1] / "web/src/estrategia/criterios.ts"


def _tabela(nome: str) -> dict[str, str]:
    """As entradas de `export const <nome>`: a chave e o corpo de cada uma."""
    fonte = TABELAS.read_text(encoding="utf-8")
    [bloco] = re.findall(
        rf"^export const {nome}\b[^\n]*\{{\n(.*?)^\}};", fonte, re.M | re.S
    )
    return dict(re.findall(r"^  (\w+): \{\n(.*?)^  \},$", bloco, re.M | re.S))


def _texto(corpo: str, chave: str) -> str:
    [texto] = re.findall(rf'^    {chave}:\s*"([^"]+)",$', corpo, re.M)
    return texto


def _aceito(texto: str) -> criterios_icp.Criterio:
    """O critério que o salvar aceita: na forma e no formato do campo."""
    criterio = criterios_icp.ler(texto)
    assert criterio is not None, texto
    assert formato_esperado(criterio) is None, texto
    return criterio


def test_todo_campo_do_servidor_tem_rotulo_e_frase_na_tela():
    campos = _tabela("CAMPOS")

    assert set(campos) == criterios_icp.CAMPOS
    for corpo in campos.values():
        assert _texto(corpo, "rotulo")
        assert _texto(corpo, "presente")


def test_todo_operador_do_servidor_tem_frase_na_tela():
    operadores = _tabela("OPERADORES")

    assert set(operadores) == {o.value for o in criterios_icp.Operador}
    for nome, corpo in operadores.items():
        assert re.search(r"^    frase: ", corpo, re.M), nome


def test_o_exemplo_de_cada_campo_na_ajuda_e_aceito_ao_salvar():
    for campo, corpo in _tabela("CAMPOS").items():
        assert _aceito(_texto(corpo, "exemplo")).campo == campo


def test_o_exemplo_de_cada_operador_na_ajuda_e_aceito_ao_salvar():
    for operador, corpo in _tabela("OPERADORES").items():
        assert _aceito(_texto(corpo, "exemplo")).operador == operador
