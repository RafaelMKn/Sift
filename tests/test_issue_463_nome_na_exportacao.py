"""Prévia e detalhe da exportação escondem o nome com contato bloqueado (#463). Dados sintéticos."""

import pytest
from test_web_exportacoes import LISTA, ROTA, WS, Mundo, mundo

from raio_x.listas.lista import MotivoDoHistorico
from raio_x.web.empresas_contatos import TEXTO_BLOQUEADO

pytestmark = pytest.mark.integracao

__all__ = ["mundo"]

# Fictício: o prefixo 555 não é distribuído.
TELEFONE_NO_NOME = "(11) 5555-0463"
NOME = f"Padaria Marcador {TELEFONE_NO_NOME}"


def incluir_com_contato_no_nome(mundo: Mundo) -> str:
    alvo = mundo.banco.semear(WS, "c", dominio="c.example.com", razao=NOME)
    mundo.alvos["c"] = alvo
    mundo.banco.listas.incluir_varios(
        WS, LISTA, [(alvo, "geral")], motivo=MotivoDoHistorico.SELECAO
    )
    return alvo.id


def nome_de(corpo, alvo_id):
    (item,) = [x for x in corpo["itens"] if x["alvo_id"] == alvo_id]
    return item["empresa"]["nome"]["valor"]


def test_issue_463_previa_oculta_o_nome_com_contato_bloqueado(mundo):
    alvo_id = incluir_com_contato_no_nome(mundo)
    assert nome_de(mundo.previa().json(), alvo_id) == NOME  # sem bloqueio, sai

    mundo.bloquear_contato(valor=TELEFONE_NO_NOME)

    resposta = mundo.previa()
    assert nome_de(resposta.json(), alvo_id) == TEXTO_BLOQUEADO
    assert TELEFONE_NO_NOME not in resposta.text


def test_issue_463_detalhe_oculta_o_nome_com_contato_bloqueado(mundo):
    alvo_id = incluir_com_contato_no_nome(mundo)
    export_id = mundo.gerar("c")["exportacao"]["export_id"]
    detalhe = mundo.cliente.get(f"{ROTA}/{export_id}")
    assert nome_de(detalhe.json(), alvo_id) == NOME  # sem bloqueio, sai

    mundo.bloquear_contato(valor=TELEFONE_NO_NOME)

    resposta = mundo.cliente.get(f"{ROTA}/{export_id}")
    assert nome_de(resposta.json(), alvo_id) == TEXTO_BLOQUEADO
    assert TELEFONE_NO_NOME not in resposta.text
