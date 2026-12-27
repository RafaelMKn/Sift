"""Prévia e geração da entrega de uma lista (#331). Só dados sintéticos."""

import csv
import io
from datetime import timedelta
from decimal import Decimal

import pytest
from exportacao_suporte import (
    EMAIL,
    INICIO,
    OFERTA,
    SITE,
    TELEFONE,
    VEDADA,
    WS_A,
    WS_B,
)

from raio_x.ranking import (
    Candidato,
    EstadoDaQualificacao,
    ValorDoComponente,
    VersaoDaQualificacao,
    VersaoDoIcp,
)
from raio_x.ranking import Unidade as UnidadeDoRanking
from raio_x.empresas import Alvo
from raio_x.exportar import (
    CodigoDeRecusa,
    Colocacao,
    ExportacaoRecusada,
    Finalidade,
    MotivoDeExclusao,
    MotivoDoCampo,
    Unidade,
)
from raio_x.listas.bloqueio import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.oportunidades import Proposicao

TABELAS = ("export_run", "export_member", "export_member_campo")


def linhas(arquivo: str) -> list[dict[str, str]]:
    assert arquivo.startswith("\ufeff")
    return list(csv.DictReader(io.StringIO(arquivo[1:]), delimiter=";"))


def omitidos(membro) -> set[tuple[str, MotivoDoCampo]]:
    return {(c.campo, c.motivo) for c in membro.campos if c.motivo}


def bloquear(banco, tipo, valor, ws=WS_A):
    banco.listas.bloquear(ws, tipo, valor, next(iter(MotivoDoBloqueio)), autor="Pessoa")


def registro_em_texto(banco) -> str:
    return repr(
        [
            tuple(x)
            for t in TABELAS
            for x in banco.arm.tx.execute(f"SELECT * FROM {t}")  # noqa: S608 — nomes fixos.
        ]
    )


def test_a_previa_mostra_o_que_sai_e_nao_grava(banco):
    previa = banco.exportacoes.previa(WS_A, [banco.unidade()])

    (membro,) = previa.incluidos
    assert previa.excluidos == ()
    assert membro.celulas["nome"] == "Padaria Sintética"
    assert membro.celulas["telefones"] == TELEFONE
    assert membro.celulas["emails"] == EMAIL
    assert membro.celulas["segmento"] == "4721-1/02"
    assert membro.celulas["fit"] == "7"
    assert membro.celulas["hipotese"] == "Atendimento manual."
    assert membro.celulas["pergunta"] == "Como atendem hoje?"
    assert membro.celulas["evidencia"] == "atende somente no balcão"
    assert SITE not in membro.celulas["fonte"]
    assert membro.celulas["fonte"].startswith("https://example.com/")
    assert TELEFONE not in repr(previa) and EMAIL not in repr(previa)
    assert [banco.contar(t) for t in TABELAS] == [0, 0, 0]


def test_a_geracao_entrega_o_arquivo_e_registra_sem_o_valor_do_contato(banco):
    entrega = banco.gerar()

    (linha,) = linhas(entrega.arquivo)
    assert linha["telefones"] == TELEFONE and linha["emails"] == EMAIL
    assert linha["data"] == INICIO.date().isoformat()
    assert [banco.contar(t) for t in TABELAS][:2] == [1, 1]
    gravado = registro_em_texto(banco)
    for valor in (TELEFONE, EMAIL, "5555-0101", "+551155550101"):
        assert valor not in gravado
    contato = [c for c in entrega.previa.membros[0].campos if c.campo == "telefone"]
    assert contato[0].claim_id == "empresa-ws-a-telefone"
    assert contato[0].claim_versao == 1
    assert contato[0].politica_fonte == SITE


def test_o_registro_lido_de_volta_e_igual_ao_gravado_e_sem_valores(banco):
    entrega = banco.gerar()

    lida = banco.exportacoes.obter(WS_A, entrega.export_id)

    assert lida.arquivo == ""
    assert (lida.finalidade, lida.criado_por, lida.criado_em) == (
        Finalidade.PROSPECCAO_COMERCIAL,
        "Pessoa",
        INICIO,
    )
    (antes,), (depois,) = entrega.previa.membros, lida.previa.membros
    assert depois.campos == antes.campos
    assert depois.qualification_id == antes.qualification_id
    assert depois.celulas == {}


def test_o_que_mudou_entre_a_previa_e_a_geracao_sai_com_o_motivo(banco):
    for nome in ("gate", "validade", "bloqueio", "fica"):
        banco.semear(
            WS_A,
            nome,
            dominio="example.org" if nome == "bloqueio" else "example.com",
        )
    unidades = [
        banco.unidade(WS_A, n) for n in ("gate", "validade", "bloqueio", "fica")
    ]
    banco.qualificar(
        WS_A, banco.alvo(WS_A, "validade"), valida_ate=INICIO + timedelta(1)
    )
    assert len(banco.exportacoes.previa(WS_A, unidades).incluidos) == 4

    banco.agora = INICIO + timedelta(days=2)
    banco.qualificar(
        WS_A, banco.alvo(WS_A, "gate"), cadastro_ativo=_reprovado(banco, "gate")
    )
    bloquear(banco, TipoDeBloqueio.DOMINIO, "example.org")
    entrega = banco.gerar(*unidades)

    fora = {m.unidade.alvo.id: (m.motivo, m.detalhe) for m in entrega.previa.excluidos}
    assert fora == {
        "gate-ws-a": (MotivoDeExclusao.NAO_ACIONAVEL, "cadastro_ativo"),
        "validade-ws-a": (MotivoDeExclusao.QUALIFICACAO_DESATUALIZADA, "vencida"),
        "bloqueio-ws-a": (MotivoDeExclusao.BLOQUEADO, "dominio"),
    }
    assert [x["alvo_id"] for x in linhas(entrega.arquivo)] == ["fica-ws-a"]


def _reprovado(banco, nome):
    from raio_x.qualificacao import Dado

    return Dado(OFERTA, False)


def test_a_previa_e_a_geracao_dizem_o_mesmo(banco):
    bloquear(banco, TipoDeBloqueio.EMAIL, EMAIL)

    previa = banco.exportacoes.previa(WS_A, [banco.unidade()])
    entrega = banco.gerar()

    assert entrega.previa == previa


@pytest.mark.parametrize(
    ("tipo", "valor"),
    [
        (TipoDeBloqueio.TELEFONE, TELEFONE),
        (TipoDeBloqueio.EMAIL, EMAIL),
        (TipoDeBloqueio.DOMINIO, "example.com"),
    ],
)
def test_contato_bloqueado_nao_sai_em_lugar_nenhum(banco, caplog, tipo, valor):
    bloquear(banco, tipo, valor)

    entrega = banco.gerar()

    (membro,) = entrega.previa.excluidos
    assert (membro.motivo, membro.detalhe) == (MotivoDeExclusao.BLOQUEADO, tipo.value)
    assert linhas(entrega.arquivo) == []
    for texto in (
        entrega.arquivo,
        repr(entrega),
        registro_em_texto(banco),
        caplog.text,
    ):
        assert TELEFONE not in texto and EMAIL not in texto


def test_sem_qualificacao_fica_fora(banco):
    entrega = banco.gerar(Unidade(banco.alvo(), "outra-oferta"))

    assert entrega.previa.excluidos[0].motivo is MotivoDeExclusao.SEM_QUALIFICACAO
    assert banco.contar("export_member") == 1


def test_contato_de_fonte_restrita_nao_sai_e_o_liberado_sai(banco):
    alvo = banco.semear(WS_A, "mista", politicas={"telefone": VEDADA})

    entrega = banco.gerar(Unidade(alvo, OFERTA))

    (membro,) = entrega.previa.incluidos
    assert ("telefone", MotivoDoCampo.FONTE_RESTRITA) in omitidos(membro)
    (linha,) = linhas(entrega.arquivo)
    assert linha["telefones"] == "" and linha["emails"] == EMAIL
    assert TELEFONE not in entrega.arquivo


def test_contato_que_nao_passou_no_gate_nao_sai(banco):
    from raio_x.qualificacao import Dado

    referencia = banco.qualificacoes.vigente(WS_A, banco.alvo(), OFERTA)
    (contato,) = [g for g in referencia.gates if g.gate.value == "contato"]
    so_email = tuple(r for r in contato.referencias if r.id.endswith("-email"))
    banco.qualificar(WS_A, contato=Dado(OFERTA, True, so_email))

    entrega = banco.gerar()

    (linha,) = linhas(entrega.arquivo)
    assert linha["telefones"] == "" and linha["emails"] == EMAIL
    assert ("telefone", MotivoDoCampo.SEM_ORIGEM_CONFIRMADA) in omitidos(
        entrega.previa.membros[0]
    )


@pytest.mark.parametrize(
    ("texto", "sai"),
    [
        ("Ligue (11) 5555-0199 para marcar.", False),
        ("Escreva para outra.pessoa@example.com hoje.", False),
        ("Ramal 5555-0199.", False),
        ("Atende das 9 às 18, desde 2015.", True),
        (f"Confirmar o {TELEFONE}.", True),
    ],
)
def test_contato_escondido_em_texto_livre_derruba_a_celula(banco, texto, sai):
    alvo = banco.semear(
        WS_A, "texto", proposicao=Proposicao(hipotese=texto, pergunta="Como atendem?")
    )

    (membro,) = banco.gerar(Unidade(alvo, OFERTA)).previa.incluidos

    assert (membro.celulas.get("hipotese") == texto) is sai
    assert (("hipotese", MotivoDoCampo.CONTATO_NO_TEXTO) in omitidos(membro)) is not sai


@pytest.mark.parametrize("antes", ["", " ", "\n"])
def test_formula_no_texto_sai_neutralizada(banco, antes):
    hipotese = f"{antes}=HYPERLINK(1)"
    alvo = banco.semear(
        WS_A, "formula", proposicao=Proposicao(hipotese=hipotese, pergunta="+1?")
    )

    (linha,) = linhas(banco.gerar(Unidade(alvo, OFERTA)).arquivo)

    assert linha["hipotese"].startswith("'")
    assert linha["pergunta"] == "'+1?"


def test_claim_vencido_tira_o_campo_e_mantem_o_lead(banco):
    banco.agora = INICIO + timedelta(days=20)

    entrega = banco.gerar()

    (membro,) = entrega.previa.incluidos
    assert ("telefone", MotivoDoCampo.DESATUALIZADO) in omitidos(membro)
    assert linhas(entrega.arquivo)[0]["telefones"] == ""


def ranquear_vigente(banco):
    """Grava o ranking da oferta sobre a qualificação vigente, pelo serviço de verdade."""
    alvo = banco.alvo()
    vigente = banco.qualificacoes.vigente(WS_A, alvo, OFERTA)
    valor = ValorDoComponente(Decimal("70"))
    candidato = Candidato(
        unidade=UnidadeDoRanking(WS_A, alvo, OFERTA),
        estado=EstadoDaQualificacao.ACTIONABLE,
        icp=VersaoDoIcp("icp-1", 1, False),
        qualificacao=VersaoDaQualificacao("pol-1", 1),
        fit=valor,
        forca_da_oportunidade=valor,
        cobertura=valor,
    )
    return banco.rankings.gravar(
        WS_A, OFERTA, [candidato], qualificacoes={alvo: vigente.qualification_id}
    ).ranking


def test_posicao_de_ranking_da_mesma_qualificacao_sai_e_fica_registrada(banco):
    ranking = ranquear_vigente(banco)

    entrega = banco.gerar()

    (linha,) = linhas(entrega.arquivo)
    assert (linha["posicao"], linha["versao_do_ranking"]) == ("1", "1")
    (registrado,) = banco.exportacoes.obter(WS_A, entrega.export_id).previa.membros
    assert registrado.colocacao == Colocacao(
        ranking.ranking_id, 1, 1, registrado.qualification_id
    )
    assert "posicao" not in dict(omitidos(registrado))


def test_ranking_de_qualificacao_anterior_sai_sem_posicao_e_com_motivo(banco):
    ranquear_vigente(banco)
    banco.qualificar(WS_A, valida_ate=INICIO + timedelta(days=40))

    entrega = banco.gerar()

    (linha,) = linhas(entrega.arquivo)
    assert (linha["posicao"], linha["versao_do_ranking"]) == ("", "")
    (registrado,) = banco.exportacoes.obter(WS_A, entrega.export_id).previa.membros
    assert registrado.colocacao is None
    assert ("posicao", MotivoDoCampo.RANKING_DE_OUTRA_QUALIFICACAO) in omitidos(
        registrado
    )


def test_sem_ranking_a_posicao_sai_vazia_com_motivo(banco):
    entrega = banco.gerar()

    (membro,) = entrega.previa.incluidos
    assert linhas(entrega.arquivo)[0]["posicao"] == ""
    assert ("posicao", MotivoDoCampo.SEM_POSICAO) in omitidos(membro)


def test_repetir_confere_tudo_outra_vez(banco):
    antiga = banco.gerar()
    bloquear(banco, TipoDeBloqueio.TELEFONE, TELEFONE)

    nova = banco.exportacoes.repetir(WS_A, antiga.export_id, autor="Outra Pessoa")

    assert nova.export_id != antiga.export_id
    assert nova.previa.excluidos[0].motivo is MotivoDeExclusao.BLOQUEADO
    assert banco.contar("export_run") == 2


def test_outro_workspace_nao_gera_nao_le_e_nao_aparece(banco):
    entrega = banco.gerar()

    for usar in (
        lambda: banco.exportacoes.previa(WS_B, [banco.unidade(WS_A)]),
        lambda: banco.gerar(banco.unidade(WS_A), ws=WS_B),
    ):
        with pytest.raises(ExportacaoRecusada) as recusa:
            usar()
        assert recusa.value.codigo is CodigoDeRecusa.ALVO_DESCONHECIDO
    for usar in (
        lambda: banco.exportacoes.obter(WS_B, entrega.export_id),
        lambda: banco.exportacoes.repetir(WS_B, entrega.export_id, autor="Pessoa"),
    ):
        with pytest.raises(ExportacaoRecusada) as recusa:
            usar()
        assert recusa.value.codigo is CodigoDeRecusa.EXPORTACAO_DESCONHECIDA
    do_outro = banco.gerar(banco.unidade(WS_B), ws=WS_B)
    assert "ws-a" not in do_outro.arquivo
    assert banco.contar("export_run") == 2


@pytest.mark.parametrize(
    ("unidades", "codigo"),
    [
        ([], CodigoDeRecusa.ENTRADA_INVALIDA),
        (["texto-recebido"], CodigoDeRecusa.ENTRADA_INVALIDA),
        (
            [Unidade(Alvo("company", "x"), "o")] * 2,
            CodigoDeRecusa.UNIDADE_REPETIDA,
        ),
        (
            [Unidade(Alvo("company", str(n)), "o") for n in range(2001)],
            CodigoDeRecusa.LIMITE_EXCEDIDO,
        ),
    ],
)
def test_entrada_recusada_com_codigo_fixo(banco, unidades, codigo):
    with pytest.raises(ExportacaoRecusada) as recusa:
        banco.exportacoes.previa(WS_A, unidades)

    assert str(recusa.value) == codigo.value
    assert banco.contar("export_run") == 0


def test_falha_no_meio_nao_deixa_registro_nem_arquivo(banco, monkeypatch):
    def falhar(*_):
        raise RuntimeError("falha sintética")

    monkeypatch.setattr(banco.arm.exportacoes, "inserir_campo", falhar)

    with pytest.raises(RuntimeError):
        banco.gerar()

    assert [banco.contar(t) for t in TABELAS] == [0, 0, 0]


@pytest.mark.parametrize("tabela", TABELAS)
@pytest.mark.parametrize(
    "comando", ["UPDATE {t} SET workspace_id = 'x'", "DELETE FROM {t}"]
)
def test_o_registro_nao_muda_nem_se_apaga(banco, tabela, comando):
    import sqlite3

    banco.gerar()

    with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
        banco.arm.tx.execute(comando.format(t=tabela))
