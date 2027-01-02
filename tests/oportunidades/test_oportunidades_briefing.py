"""Briefing só com fatos, edição em histórico e chave de entrada (#292)."""

import socket
from dataclasses import FrozenInstanceError, replace
from datetime import timedelta

import pytest
from oportunidades_sinteticas import (
    AGORA,
    OFERTA,
    PROPOSICAO,
    com_valor,
    entrada,
    fit,
    oportunidade,
    situacao,
    vinculo,
)

import raio_x.oportunidades as pacote
from raio_x.empresas import Alvo
from raio_x.evidencias import EstadoClaim, Natureza
from raio_x.evidencias.estado import derivar_estado
from raio_x.oportunidades import (
    Contraindicacao,
    Fato,
    HistoricoDoBriefing,
    OportunidadeRecusada,
    Proposicao,
    chave_de_entrada,
    editar_briefing,
    iniciar_historico,
    montar_briefing,
    oportunidade_vencida,
)


def _briefing(*claims, proposicao=PROPOSICAO):
    base = oportunidade(entrada(*claims), proposicao)
    return montar_briefing(base, claims, em=AGORA)


def _recusa(codigo, funcao, *args, **kwargs):
    with pytest.raises(OportunidadeRecusada) as erro:
        funcao(*args, **kwargs)
    assert erro.value.codigo == codigo


def test_briefing_cita_a_mesma_oferta_e_os_mesmos_claims():
    claims = (situacao("a", campo="canal", valor="telefone"), situacao("b"))
    proposta = replace(
        PROPOSICAO, contraindicacoes=(Contraindicacao("Contra.", ("b",)),)
    )
    base = oportunidade(entrada(*claims), proposta)
    briefing = montar_briefing(base, claims, em=AGORA)
    assert briefing.oferta_id == base.oferta_id == OFERTA.oferta_id
    assert {f.claim_id for f in briefing.fatos} == {s.claim_id for s in base.citacoes()}
    assert [(f.texto, f.contraindica) for f in briefing.fatos] == [
        ("canal: telefone", False),
        ("campo-b: valor sintético", True),
    ]
    assert [h.texto for h in briefing.hipoteses] == ["Hipótese: Atendimento manual."]
    assert [p.texto for p in briefing.perguntas] == ["Como atendem hoje?"]


def test_claim_fora_ou_faltando_e_recusado():
    claims = (situacao("a"),)
    base = oportunidade(entrada(*claims))
    _recusa(
        "claim_fora_da_oportunidade",
        montar_briefing,
        base,
        (*claims, situacao("z")),
        em=AGORA,
    )
    _recusa("claim_ausente", montar_briefing, base, (), em=AGORA)


ALTERACOES = {
    "valor": com_valor(situacao(), "texto plantado"),
    "campo": situacao(campo="texto plantado"),
    "estado": situacao(estado=EstadoClaim.DESATUALIZADO),
    "natureza": situacao(natureza=Natureza.HIPOTESE),
    "evidencia": replace(situacao(), evidencias=(vinculo("claim-a", "outra"),)),
}


@pytest.mark.parametrize("caso", ALTERACOES)
def test_claim_alterado_nao_escreve_fato(caso):
    base = oportunidade(entrada(situacao()))
    _recusa("claim_alterado", montar_briefing, base, (ALTERACOES[caso],), em=AGORA)


@pytest.mark.parametrize(
    ("claim", "codigo"),
    [
        (situacao(ws="outro"), "workspace_divergente"),
        (situacao(alvo=Alvo("company", "outra")), "alvo_divergente"),
    ],
)
def test_briefing_recusa_outro_workspace_ou_alvo(claim, codigo):
    base = oportunidade(entrada(situacao()))
    _recusa(codigo, montar_briefing, base, (claim,), em=AGORA)


def test_quem_chama_nao_escreve_o_texto_do_fato():
    (fato,) = _briefing(situacao()).fatos
    with pytest.raises(TypeError):
        Fato("a", "campo", "valor", (), False, texto="plantado")
    with pytest.raises((TypeError, ValueError)):
        replace(fato, texto="plantado")
    with pytest.raises((AttributeError, FrozenInstanceError, TypeError)):
        fato.texto = "plantado"


def test_desconhecido_nao_vira_fato_nem_ausencia():
    claims = (
        situacao("a", EstadoClaim.DESCONHECIDO, campo="automacao", valor="não tem"),
    )
    base = oportunidade(entrada(*claims), Proposicao())
    briefing = montar_briefing(base, (), em=AGORA)
    assert briefing.fatos == briefing.hipoteses == briefing.perguntas == ()
    assert "não tem" not in repr(base) + repr(briefing)


def test_ausencia_observada_vira_fato():
    briefing = _briefing(situacao(campo="automacao", valor="não usa automação"))
    assert [f.texto for f in briefing.fatos] == ["automacao: não usa automação"]


def test_edicao_preserva_versoes_e_citacoes():
    original = _briefing(situacao())
    primeiro = iniciar_historico(original)
    segundo = editar_briefing(
        primeiro, autor="Pessoa A", motivo="ajuste", texto_da_pessoa="Nota.", em=AGORA
    )
    terceiro = editar_briefing(
        segundo,
        autor="Pessoa B",
        motivo="outro ajuste",
        texto_da_pessoa="Outra nota.",
        em=AGORA + timedelta(hours=1),
    )
    assert primeiro.versoes == (original,)
    assert original.edicao is None
    assert [v.versao for v in terceiro.versoes] == [1, 2, 3]
    assert terceiro.versoes[:2] == segundo.versoes
    assert terceiro.atual.edicao.autor == "Pessoa B"
    assert terceiro.atual.edicao.texto_da_pessoa == "Outra nota."
    assert terceiro.atual.fatos == original.fatos
    assert terceiro.atual.hipoteses == original.hipoteses
    assert terceiro.atual.perguntas == original.perguntas


@pytest.mark.parametrize(
    ("campos", "codigo"),
    [
        ({"autor": ""}, "texto_invalido"),
        ({"autor": None}, "texto_invalido"),
        ({"autor": "x" * 201}, "texto_invalido"),
        ({"motivo": "  "}, "texto_invalido"),
        ({"motivo": "x" * 2001}, "texto_invalido"),
        ({"texto_da_pessoa": ""}, "texto_invalido"),
        ({"em": AGORA.replace(tzinfo=None)}, "data_invalida"),
        ({"em": AGORA - timedelta(seconds=1)}, "data_invalida"),
    ],
)
def test_edicao_invalida_e_recusada(campos, codigo):
    historico = iniciar_historico(_briefing(situacao()))
    dados = {"autor": "Pessoa", "motivo": "m", "texto_da_pessoa": "t", "em": AGORA}
    _recusa(codigo, editar_briefing, historico, **{**dados, **campos})
    assert len(historico.versoes) == 1


def test_edicao_no_limite_e_historico_invalido():
    historico = iniciar_historico(_briefing(situacao()))
    dados = {"autor": "x" * 200, "motivo": "x" * 2000, "texto_da_pessoa": "t"}
    editado = editar_briefing(historico, **dados, em=AGORA)
    _recusa(
        "entrada_invalida",
        editar_briefing,
        HistoricoDoBriefing(()),
        **dados,
        em=AGORA,
    )
    _recusa("entrada_invalida", iniciar_historico, editado.atual)


@pytest.fixture
def sem_rede(monkeypatch):
    def bloqueado(*_args, **_kwargs):
        raise AssertionError("o domínio não usa rede")

    monkeypatch.setattr(socket, "socket", bloqueado)
    monkeypatch.setattr(socket, "getaddrinfo", bloqueado)
    monkeypatch.setattr(socket, "create_connection", bloqueado)


def test_chave_muda_com_oferta_fit_valor_e_prazo_e_ignora_a_ordem(sem_rede):
    a, b = situacao("a"), situacao("b")
    dois = replace(a, evidencias=(vinculo("a", "e1"), vinculo("a", "e2")))
    invertido = replace(a, evidencias=dois.evidencias[::-1])
    base = entrada(a, b)
    chave = chave_de_entrada(base)
    assert len(chave) == 64
    assert chave == chave_de_entrada(entrada(b, a, a))
    assert chave_de_entrada(entrada(dois)) == chave_de_entrada(entrada(invertido))

    agora_estado = {
        dias: derivar_estado(
            a.evidencias, conflito=False, agora=AGORA, prazo=timedelta(days=dias)
        )
        for dias in (30, 0.5)
    }
    assert agora_estado == {30: a.estado, 0.5: EstadoClaim.DESATUALIZADO}
    mudancas = [
        entrada(com_valor(a, "novo"), b),
        entrada(replace(a, estado=agora_estado[0.5]), b),
        entrada(dois, b),
        entrada(a),
        entrada(a, b, nota=10),
        replace(base, fit=fit(None, "revisao")),
    ]
    mudancas += [
        replace(base, oferta=replace(OFERTA, **{campo: "outro"}))
        for campo in (
            "nome",
            "categoria",
            "descricao",
            "versao_matriz",
        )
    ]
    mudancas.append(replace(base, oferta=replace(OFERTA, criterios=("outro",))))
    chaves = [chave_de_entrada(m) for m in mudancas]
    assert len({chave, *chaves}) == len(chaves) + 1

    antiga = oportunidade(base)
    assert not oportunidade_vencida(antiga, entrada(b, a))
    assert all(oportunidade_vencida(antiga, m) for m in mudancas)


def test_vencida_recusa_entrada_de_outra_oportunidade():
    antiga = oportunidade(entrada(situacao()))
    outra = replace(OFERTA, oferta_id="outra")
    _recusa(
        "oferta_divergente",
        oportunidade_vencida,
        antiga,
        replace(entrada(), oferta=outra, fit=replace(fit(), oferta_id="outra")),
    )
    _recusa("entrada_invalida", oportunidade_vencida, None, entrada())


def test_nao_ha_funcao_de_envio():
    assert not [n for n in pacote.__all__ if "envi" in n.lower() or "send" in n.lower()]
