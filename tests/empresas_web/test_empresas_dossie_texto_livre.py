"""#459: com a regra de endereço valendo, o texto livre que pareça endereço também some do dossiê.

Só dado sintético.
"""

import pytest
from base_sintetica import AGORA, WS, Base, unidade
from dossie_sintetico import Dossie
from test_empresas_dossie_endereco import (
    FECHADA,
    ID,
    RAZAO,
    afirmacoes,
    briefing_de,
    cliente,
    respostas,
    semear,
)

from raio_x.cli import ligar_empresas
from raio_x.oportunidades import Contraindicacao
from raio_x.web import empresas_dossie

pytestmark = pytest.mark.integracao

__all__ = ["cliente"]

OCULTO = "Texto oculto: pode conter o endereço."
FECHADA_AGORA = [("company", FECHADA, 1, RAZAO)]
NA_COLUNA = "Sintetica Delta, 8, Bloco Modelo"
SO_RESTRITO = "Sintetica Gama, 55, Bloco Modelo"
SO_LIDO = "Sintetica Teta, 21, Bloco Modelo"
# Cada texto leva uma marca própria; nenhuma pode sair com a regra valendo.
MARCAS = ("alfa", "kapa", "gama", "delta", "teta", "01000")


def _revisar(d, claim, valor):
    d.evidencias.registrar_revisao(
        WS,
        claim,
        revisor="revisor sintetico",
        motivo="correcao sintetica",
        valor_corrigido=valor,
    )


def semear_textos(saida, razoes):
    """Um texto com endereço em cada lugar do dossiê."""
    ids = semear(saida, razoes=razoes)
    d = Dossie(saida, prefixo="t")
    try:
        loja = d.arm.empresas.listar_estabelecimentos(WS, ID)[0]["establishment_id"]
        d.arm.empresas.inserir_estabelecimento(
            WS, "unidade-com-endereco", ID, None, NA_COLUNA, AGORA.isoformat()
        )
        run = d.investigacao()

        def afirmar(chave, campo, valor, **outros):
            ids[chave] = d.afirmar(ID, campo, valor, run=run, **outros)

        afirmar("valor", "descricao_institucional", "Loja na R. Sintética Alfa, 100")
        afirmar("trecho", "segmento", "Fica na RUA SINTETICA KAPA")
        _revisar(d, ids["trecho"], "varejo")
        afirmar(
            "link",
            "porte",
            "pequeno",
            endereco="https://example.com/rua-sintetica-kapa",
        )
        d.afirmar(
            ID, "endereco", SO_RESTRITO, run=run, politica="politica-restrita-sintetica"
        )
        afirmar("restrito", "publico", "Perto de sintetica gama 55 bloco modelo")
        afirmar("coluna", "horario", "Entrada: SINTÉTICA DELTA 8 - Bloco Modelo")
        afirmar("lido", "canal_de_atendimento", "Sintetica-Teta,21,Bloco Modelo")
        afirmar("cep", "site_oficial", "Retire no 01000-000")
        afirmar("comum", "agendamento_online", "Segunda a sexta, das 8h às 18h")
        oportunidade = d.analisar(
            ID,
            [ids["valor"], ids["comum"]],
            hipotese="A loja da Av. Sintetica Kapa atende pouco",
            pergunta="Vocês entregam na alameda Sintetica Kapa?",
            condicoes=("Confirmar a travessa Sintetica Kapa", "Confirmar o horário"),
            contraindicacoes=(
                Contraindicacao("Praça Sintetica Kapa é longe", (ids["comum"],)),
            ),
        )
    finally:
        d.fechar()
    with Base(saida, _ids=iter(range(6000, 6999))) as base:
        base.ler(unidade(loja), "rfb", politica=FECHADA, endereco=SO_LIDO)
    empresas_dossie.editar(
        ligar_empresas(saida).dossie,
        WS,
        ID,
        oportunidade,
        empresas_dossie.EdicaoDoBriefing(
            autor="Pessoa da Rua Sintetica Kapa",
            motivo="Cliente mudou para a estrada Sintetica Kapa",
            texto="Visitar 01000-000",
        ),
        agora=lambda: AGORA,
    )
    return ids


def analise_de(dossie):
    (oferta,) = dossie.json()["ofertas"]
    return oferta["analises"][-1]


def test_issue_459_nenhum_texto_do_dossie_repete_o_endereco(tmp_path, cliente):
    ids = semear_textos(tmp_path / "saida", FECHADA_AGORA)
    _, dossie = respostas(cliente)

    saiu = dossie.text.casefold()
    assert [m for m in MARCAS if m in saiu] == []

    lidas = afirmacoes(dossie)
    for chave in ("valor", "restrito", "coluna", "lido", "cep"):
        a = lidas[ids[chave]]
        assert (a["valor"], a["estado"]) == (None, "restrito"), chave
        assert all(e["restrita"] for e in a["evidencias"]), chave
    for chave, valor in (("trecho", "varejo"), ("link", "pequeno")):
        a = lidas[ids[chave]]
        assert (a["valor"], a["estado"]) == (valor, "observado"), chave
        assert {
            (e["restrita"], e["trecho"], e["endereco"]) for e in a["evidencias"]
        } == {(True, None, None)}
    assert lidas[ids["comum"]]["valor"] == "Segunda a sexta, das 8h às 18h"


def test_issue_459_hipotese_pergunta_edicao_e_condicao_saem_com_o_texto_fixo(
    tmp_path, cliente
):
    ids = semear_textos(tmp_path / "saida", FECHADA_AGORA)
    _, dossie = respostas(cliente)

    analise, briefing = analise_de(dossie), briefing_de(dossie)
    assert analise["condicoes"] == [OCULTO, "Confirmar o horário"]
    assert [c["descricao"] for c in analise["contraindicacoes"]] == [OCULTO]
    assert briefing["hipoteses"] == [OCULTO]
    assert briefing["perguntas"] == [OCULTO]
    (edicao,) = briefing["edicoes"]
    assert (edicao["autor"], edicao["motivo"], edicao["texto"]) == (OCULTO,) * 3
    fatos = {f["claim_id"]: f["valor"] for f in briefing["fatos"]}
    assert fatos[ids["valor"]] is None
    assert fatos[ids["comum"]] == "Segunda a sexta, das 8h às 18h"


def test_issue_459_logradouro_em_minusculas_sai_do_valor_do_link_e_da_hipotese(
    tmp_path, cliente
):
    saida = tmp_path / "saida"
    ids = semear(saida, razoes=FECHADA_AGORA)
    d = Dossie(saida, prefixo="m")
    try:
        run = d.investigacao()
        valor = d.afirmar(ID, "publico", "atende na rua pará, 100", run=run)
        link = d.afirmar(
            ID,
            "porte",
            "pequeno",
            run=run,
            endereco="https://example.com/rua-para-100",
        )
        d.analisar(
            ID,
            [valor, link],
            hipotese="a loja da rua pará, 100 atende pouco",
            pergunta="Vocês entregam?",
        )
    finally:
        d.fechar()
    ids.update(valor=valor, link=link)
    _, dossie = respostas(cliente)

    saiu = dossie.text.casefold()
    assert "rua pará" not in saiu
    assert "rua-para" not in saiu
    lidas = afirmacoes(dossie)
    assert lidas[ids["valor"]]["valor"] is None
    assert [e["endereco"] for e in lidas[ids["link"]]["evidencias"]] == [None]
    assert briefing_de(dossie)["hipoteses"] == [OCULTO]


def test_issue_459_sem_a_regra_nenhum_texto_muda(tmp_path, cliente):
    semear_textos(tmp_path / "saida", [])
    _, dossie = respostas(cliente)

    saiu = dossie.text
    assert OCULTO not in saiu
    for texto in (
        "Loja na R. Sintética Alfa, 100",
        "Fica na RUA SINTETICA KAPA",
        "https://example.com/rua-sintetica-kapa",
        "Perto de sintetica gama 55 bloco modelo",
        "SINTÉTICA DELTA 8",
        "Sintetica-Teta,21",
        "01000-000",
        "A loja da Av. Sintetica Kapa atende pouco",
        "alameda Sintetica Kapa",
        "travessa Sintetica Kapa",
        "Praça Sintetica Kapa é longe",
        "Pessoa da Rua Sintetica Kapa",
        "estrada Sintetica Kapa",
    ):
        assert texto in saiu, texto
