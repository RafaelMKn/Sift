"""Teste de uma versão do cliente ideal no histórico (#542): dados sintéticos, sem IA."""

import pytest

from raio_x.empresas import Alvo
from raio_x.execucao import criterios_icp
from raio_x.icp_historico import (
    ErroHistorico,
    Grupo,
    Historico,
    Registro,
    Resultado,
    validar_versao,
)

WS = "ws-sintetico"
RJ, CLINICA, TELEFONE = "uf:um_de:RJ", "tipo_negocio:um_de:clinica", "telefone:presente"


def alvo(nome):
    return Alvo("company", nome)


def historico(ganhos, perdidos=(), oferta=None):
    pares = [(n, Resultado.GANHO) for n in ganhos]
    pares += [(n, Resultado.PERDIDO) for n in perdidos]
    registros = tuple(
        Registro(linha, alvo(nome), resultado, oferta, None)
        for linha, (nome, resultado) in enumerate(pares, start=2)
    )
    return Historico(WS, registros, (), len(registros))


OBSERVADOS = {
    alvo("atende"): {"uf": ["RJ"], "tipo_negocio": ["saas"]},
    alvo("fora"): {"uf": ["SP"], "tipo_negocio": ["saas"]},
    alvo("impedida"): {"uf": ["RJ"], "tipo_negocio": ["clinica"]},
    alvo("sem_uf"): {"tipo_negocio": ["saas"]},
    alvo("sem_tipo"): {"uf": ["RJ"]},
    # barrado vence sem dado, pelos dois lados
    alvo("fora_sem_tipo"): {"uf": ["SP"]},
    alvo("impedida_sem_uf"): {"tipo_negocio": ["clinica"]},
}


def atendido(texto, valores):
    return criterios_icp.avaliar(criterios_icp.ler(texto), valores)


def validar(dados, **opcoes):
    base = {
        "atendido": atendido,
        "obrigatorios": (RJ,),
        "impeditivos": (CLINICA,),
        "workspace_id": WS,
        "minimo_amostra": 1,
        "topo": 20,
    }
    observados = opcoes.pop("observados", OBSERVADOS)
    return validar_versao(dados, observados, **(base | opcoes))


@pytest.mark.parametrize(
    ("nome", "situacao"),
    [
        ("atende", "passam"),
        ("fora", "barrados"),
        ("impedida", "barrados"),
        ("sem_uf", "sem_dado"),
        ("sem_tipo", "sem_dado"),
        ("fora_sem_tipo", "barrados"),
        ("impedida_sem_uf", "barrados"),
        ("nunca_observada", "sem_dado"),
    ],
)
def test_cada_registro_cai_em_um_grupo_so(nome, situacao):
    grupo = validar(historico([nome])).ganhos
    contagens = {s: getattr(grupo, s) for s in ("passam", "barrados", "sem_dado")}
    assert contagens == {"passam": 0, "barrados": 0, "sem_dado": 0} | {situacao: 1}


def test_os_tres_grupos_somam_o_total_e_a_entrada_igual_da_o_mesmo():
    ganhos = ["atende", "fora", "sem_uf", "sem_tipo"]
    perdidos = ["impedida", "fora_sem_tipo", "impedida_sem_uf"]
    resultado = validar(historico(ganhos, perdidos))
    assert resultado.ganhos == Grupo(4, 1, 1, 2, None, None)
    assert resultado.perdidos == Grupo(3, 0, 3, 0, None, None)
    assert resultado == validar(historico(ganhos[::-1], perdidos[::-1]))


def test_sem_criterio_todos_passam():
    resultado = validar(historico(["fora"]), obrigatorios=(), impeditivos=())
    assert resultado.ganhos.passam == 1


def test_topo_conta_a_posicao_20_e_nao_a_21():
    nomes = ["atende", "fora", "sem_uf"]
    posicoes = {alvo("atende"): 20, alvo("fora"): 21}
    resultado = validar(historico(nomes, ["impedida"]), posicoes=posicoes)
    assert (resultado.ganhos.com_posicao, resultado.ganhos.no_topo) == (2, 1)
    assert (resultado.perdidos.com_posicao, resultado.perdidos.no_topo) == (0, 0)


@pytest.mark.parametrize(("posicoes", "esperado"), [(None, None), ({}, 0)])
def test_sem_posicoes_e_nulo_e_nao_zero(posicoes, esperado):
    grupo = validar(historico(["atende"]), posicoes=posicoes).ganhos
    assert (grupo.com_posicao, grupo.no_topo) == (esperado, esperado)


@pytest.mark.parametrize(("minimo", "aviso"), [(2, None), (3, "insuficiente")])
def test_aviso_de_amostra_no_minimo_e_abaixo(minimo, aviso):
    dados = historico(["atende"], ["fora"])
    assert validar(dados, minimo_amostra=minimo).aviso == aviso


def test_so_conta_a_oferta_pedida():
    dados = historico(["atende"], oferta="crm")
    assert validar(dados, oferta="crm").ganhos.total == 1
    vazio = validar(dados)
    assert vazio.ganhos == vazio.perdidos == Grupo(0, 0, 0, 0, None, None)
    assert vazio.aviso == "insuficiente"


@pytest.mark.parametrize(
    ("opcoes", "codigo"),
    [
        ({"workspace_id": "outro"}, "workspace_divergente"),
        ({"minimo_amostra": 0}, "minimo_invalido"),
        ({"minimo_amostra": True}, "minimo_invalido"),
        ({"oferta": 1}, "oferta_invalida"),
        ({"observados": []}, "observados_invalidos"),
        ({"observados": {alvo("a"): {"uf": "RJ"}}}, "observados_invalidos"),
        ({"obrigatorios": RJ}, "criterios_invalidos"),
        ({"impeditivos": None}, "criterios_invalidos"),
        ({"obrigatorios": (" ",)}, "criterios_invalidos"),
        ({"impeditivos": (1,)}, "criterios_invalidos"),
        ({"topo": 0}, "topo_invalido"),
        ({"topo": True}, "topo_invalido"),
        ({"posicoes": []}, "posicoes_invalidas"),
        ({"posicoes": {alvo("atende"): 0}}, "posicoes_invalidas"),
        ({"posicoes": {alvo("atende"): 1.0}}, "posicoes_invalidas"),
        ({"posicoes": {alvo("atende"): True}}, "posicoes_invalidas"),
        ({"posicoes": {"atende": 1}}, "posicoes_invalidas"),
        ({"atendido": lambda *_: 1}, "atributo_invalido"),
    ],
)
def test_entrada_fora_do_contrato_e_recusada(opcoes, codigo):
    with pytest.raises(ErroHistorico) as erro:
        validar(historico(["atende"]), **opcoes)
    assert erro.value.codigo == codigo


def test_historico_nao_resolvido_e_recusado():
    with pytest.raises(ErroHistorico) as erro:
        validar("planilha")
    assert erro.value.codigo == "historico_nao_resolvido"
