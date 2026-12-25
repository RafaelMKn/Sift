"""Gravação e leitura das análises de oportunidade (#315). Banco SQLite real, dados sintéticos."""

import logging
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from oportunidades_sqlite_suporte import (
    COM_IA,
    FIT,
    INICIO,
    OUTRA_IA,
    PRAZO,
    PROPOSTA,
    SEM_PROPOSTA,
    TABELAS,
    TELEFONE,
    VAZIA,
    WS_A,
    WS_B,
    Banco,
    adulterar,
    oferta,
)

from raio_x.empresas import Alvo
from raio_x.erros import (
    ConflitoDeIdentidade,
    ReferenciaInexistente,
    RegistroImutavel,
)
from raio_x.evidencias import EstadoClaim
from raio_x.oportunidades import (
    SEM_IA,
    CodigoDaGravacao,
    CodigoDeRecusa,
    Contraindicacao,
    GravacaoRecusada,
    OportunidadeRecusada,
    Proposicao,
    RegistroDaProposicao,
    RegistroDoFit,
    ServicoOportunidades,
    montar_oportunidade,
    oportunidade_vencida,
    servico,
)
from raio_x.proposicao_ia import propor


def ids(b: Banco, ws: str = WS_A) -> list[str]:
    lidas = b.servico.historico(ws, b.alvo(ws), "oferta-1")
    return [a.oportunidade.oportunidade_id for a in lidas]


def vigente(b: Banco, ws: str = WS_A) -> str | None:
    analise = b.servico.vigente(ws, b.alvo(ws), "oferta-1")
    return None if analise is None else analise.oportunidade.oportunidade_id


def corrigir(b: Banco, valor: str, claim_id: str = "claim-atendimento") -> None:
    b.evidencias.registrar_revisao(
        WS_A, claim_id, revisor="Pessoa", motivo="Ajuste", valor_corrigido=valor
    )


def recusa(codigo: CodigoDaGravacao | CodigoDeRecusa, chamada) -> str:
    with pytest.raises((GravacaoRecusada, OportunidadeRecusada)) as erro:
        chamada()
    assert erro.value.codigo is codigo
    return str(erro.value)


# ------------------------------------------------------------------ gravar e reler
@pytest.mark.parametrize("nota", [None, 0, 7])
def test_issue_315_a_leitura_devolve_o_que_as_regras_montaram(banco, nota):
    entrada = banco.entrada(nota=nota)
    proposta = Proposicao(
        "Hipótese inventada.",
        None,
        ("Condição um.", "Condição dois."),
        (Contraindicacao("Já resolvido.", ("claim-telefone", "claim-agenda")),),
    )
    registro = RegistroDaProposicao("proposta", proposta, ("claim-atendimento",))
    fit = RegistroDoFit("c" * 64, "calculado", ("ev-telefone", "ev-agenda"))
    lida = banco.gravar(entrada, fit=fit, proposicao=registro).analise
    assert lida.oportunidade == montar_oportunidade(
        replace(entrada, registro_do_fit=fit),
        proposta,
        oportunidade_id="op-1",
        em=INICIO,
    )
    assert lida.oportunidade.lacunas and lida.oportunidade.contraindicacoes
    assert lida.fit == replace(fit, evidence_ids=("ev-agenda", "ev-telefone"))
    assert lida.codigo_da_proposicao == "proposta"
    assert lida.claims_da_proposicao == (
        "claim-agenda",
        "claim-atendimento",
        "claim-telefone",
    )
    textos = {f.texto: f.contraindica for f in lida.briefing.fatos}
    assert textos == {
        "atendimento: somente por telefone": False,
        f"telefone: {TELEFONE}": True,
    }
    assert banco.servico.obter(WS_A, "op-1") == lida


def test_issue_315_mesma_entrada_duas_vezes_deixa_uma_linha(banco):
    primeira = banco.gravar()
    banco.agora += timedelta(hours=1)
    segunda = banco.gravar()
    assert (primeira.criada, segunda.criada) == (True, False)
    assert segunda.analise == primeira.analise
    assert banco.contar("oportunidade") == banco.contar("oportunidade_vigencia") == 1


def test_issue_315_id_ja_usado_por_outra_analise_e_recusado(banco):
    primeira = banco.gravar().analise
    outra = Banco(banco.pasta)  # Recomeça os ids em `op-1`.
    try:
        with pytest.raises(RegistroImutavel):
            outra.gravar(outra.entrada(nota=3))
        assert (ids(banco), vigente(banco)) == (["op-1"], "op-1")
        assert banco.servico.obter(WS_A, "op-1") == primeira
        # Par oposto: com id livre, a mesma análise entra.
        assert outra.gravar(outra.entrada(nota=3)).criada
        assert ids(banco) == ["op-1", "op-2"]
    finally:
        outra.arm.fechar()


def test_issue_315_duas_conexoes_com_a_mesma_entrada_deixam_uma_linha(banco):
    entrada = banco.entrada()
    barreira = threading.Barrier(2)
    saidas = []

    def gravar(prefixo: str) -> None:
        outro = Banco(banco.pasta, prefixo)
        try:
            barreira.wait(timeout=30)
            registro = outro.gravar(entrada)
            saidas.append(
                (registro.criada, registro.analise.oportunidade.oportunidade_id)
            )
        finally:
            outro.arm.fechar()

    linhas = [threading.Thread(target=gravar, args=(p,)) for p in ("x", "y")]
    for t in linhas:
        t.start()
    for t in linhas:
        t.join(timeout=60)
    assert sorted(c for c, _ in saidas) == [False, True]
    assert len({i for _, i in saidas}) == 1
    assert banco.contar("oportunidade") == banco.contar("oportunidade_vigencia") == 1


def test_issue_315_sem_ia_e_depois_com_ia_sao_duas_linhas(banco):
    banco.gravar()
    com_ia = banco.gravar(proposicao=PROPOSTA, chave_da_ia=COM_IA)
    assert com_ia.criada
    assert ids(banco) == ["op-1", "op-2"]
    assert vigente(banco) == "op-2"
    primeira = banco.servico.obter(WS_A, "op-1")
    assert primeira is not None
    assert primeira.oportunidade.hipotese is None
    # Par oposto: a mesma IA outra vez não duplica, e repetir sem IA não tira a vigente.
    assert not banco.gravar(proposicao=SEM_PROPOSTA, chave_da_ia=COM_IA).criada
    assert not banco.gravar().criada
    assert ids(banco) == ["op-1", "op-2"]
    assert banco.gravar(proposicao=PROPOSTA, chave_da_ia=OUTRA_IA).criada


def test_issue_315_vigente_e_a_ultima_gravada_e_nao_a_de_data_mais_nova(banco):
    banco.gravar()
    banco.agora -= timedelta(days=1)
    banco.gravar(banco.entrada(nota=3))
    assert vigente(banco) == "op-2"


def test_issue_315_entrada_antiga_que_volta_a_valer_fica_vigente_sem_duplicar(banco):
    sete, tres = banco.entrada(nota=7), banco.entrada(nota=3)
    banco.gravar(sete)
    banco.gravar(tres)
    assert vigente(banco) == "op-2"
    assert not banco.gravar(sete).criada
    assert vigente(banco) == "op-1"
    assert ids(banco) == ["op-2", "op-1"]
    assert banco.contar("oportunidade") == 2


def test_issue_315_historico_e_por_alvo_e_oferta(banco):
    banco.gravar()
    banco.gravar(banco.entrada(da_oferta=oferta(oferta_id="oferta-2")))
    assert ids(banco) == ["op-1"]
    vizinha = Alvo("company", "empresa-vizinha")
    assert banco.servico.historico(WS_A, vizinha, "oferta-1") == ()
    assert banco.servico.vigente(WS_A, vizinha, "oferta-1") is None


# ------------------------------------------------------------------ IA que falha e que responde
def test_issue_315_falha_e_depois_proposta_deixa_duas_linhas(banco):
    primeira = banco.gravar(proposicao=VAZIA).analise
    assert primeira.codigo_da_proposicao == "falha_do_provedor"
    assert banco.gravar(proposicao=PROPOSTA, chave_da_ia=COM_IA).criada
    assert (ids(banco), vigente(banco)) == (["op-1", "op-2"], "op-2")


def test_issue_315_falha_depois_da_proposta_nao_grava_nem_a_esconde(banco):
    proposta = banco.gravar(proposicao=PROPOSTA, chave_da_ia=COM_IA).analise
    falha = banco.gravar(proposicao=VAZIA)
    assert (falha.criada, falha.analise) == (False, proposta)
    assert vigente(banco) == "op-1"
    assert banco.contar("oportunidade") == banco.contar("oportunidade_vigencia") == 1


def test_issue_315_duas_falhas_deixam_uma_linha_com_o_primeiro_motivo(banco):
    banco.gravar(proposicao=VAZIA)
    segunda = banco.gravar(proposicao=RegistroDaProposicao("prazo_esgotado"))
    assert not segunda.criada
    assert segunda.analise.codigo_da_proposicao == "falha_do_provedor"
    assert banco.contar("oportunidade") == 1


@pytest.mark.parametrize("volta", [(PROPOSTA, OUTRA_IA), (VAZIA, SEM_IA)])
def test_issue_315_entrada_que_volta_recupera_a_ultima_analise_com_ia(banco, volta):
    a, b = banco.entrada(nota=7), banco.entrada(nota=3)
    banco.gravar(a, proposicao=VAZIA)
    banco.gravar(a, proposicao=PROPOSTA, chave_da_ia=COM_IA)
    banco.gravar(a, proposicao=PROPOSTA, chave_da_ia=OUTRA_IA)
    banco.gravar(b, proposicao=VAZIA)
    # Entrada nova com falha: ela vale, e a proposta antiga continua legível.
    assert vigente(banco) == "op-4"
    antiga = banco.servico.obter(WS_A, "op-3")
    assert antiga is not None and antiga.oportunidade.hipotese == "Atendimento manual."
    proposicao, chave = volta
    assert not banco.gravar(a, proposicao=proposicao, chave_da_ia=chave).criada
    assert vigente(banco) == "op-3"
    assert banco.contar("oportunidade") == 4


def test_issue_315_repetir_uma_ia_nao_tira_a_outra_de_vigor(banco):
    for chave in (COM_IA, OUTRA_IA):
        assert banco.gravar(proposicao=PROPOSTA, chave_da_ia=chave).criada
    assert not banco.gravar(proposicao=PROPOSTA, chave_da_ia=COM_IA).criada
    assert vigente(banco) == "op-2"


def test_issue_315_entrada_sem_ia_que_volta_vale_mais_que_a_ia_da_outra(banco):
    a, b = banco.entrada(nota=7), banco.entrada(nota=3)
    banco.gravar(a, proposicao=VAZIA)
    banco.gravar(b, proposicao=PROPOSTA, chave_da_ia=COM_IA)
    assert vigente(banco) == "op-2"
    assert not banco.gravar(a, proposicao=VAZIA).criada
    assert vigente(banco) == "op-1"


def test_issue_315_ia_repetida_assume_o_lugar_da_analise_sem_ia(banco):
    """O serviço não deixa `sem_ia` à frente; aqui a vigência foi posta por SQL direto."""
    banco.gravar(proposicao=VAZIA)
    for proposicao, chave in ((PROPOSTA, COM_IA), (VAZIA, SEM_IA)):
        banco.gravar(proposicao=PROPOSTA, chave_da_ia=COM_IA)
        banco.arm.tx.execute(
            "INSERT INTO oportunidade_vigencia SELECT workspace_id, MAX(sequencia) + 1,"
            " 'op-1', 'x' FROM oportunidade_vigencia"
        )
        assert vigente(banco) == "op-1"
        assert not banco.gravar(proposicao=proposicao, chave_da_ia=chave).criada
        assert vigente(banco) == "op-2"


def test_issue_315_resposta_gravada_e_achada_pela_entrada_e_pela_chave(banco):
    a, b = banco.entrada(nota=7), banco.entrada(nota=3)
    banco.gravar(a, proposicao=VAZIA)
    assert banco.servico.buscar_resposta(a, COM_IA, fit=FIT) is None
    contra = Contraindicacao("Já resolvido.", ("claim-telefone",))
    sem_claim_que_sustente = Contraindicacao("Não gravada.", ("claim-agenda",))
    proposta = replace(PROPOSTA.proposicao, contraindicacoes=(contra,))
    da_ia = replace(proposta, contraindicacoes=(contra, sem_claim_que_sustente))
    resposta = replace(PROPOSTA, proposicao=da_ia)
    gravada = banco.gravar(a, proposicao=resposta, chave_da_ia=COM_IA).analise
    achada = banco.servico.buscar_resposta(a, COM_IA, fit=FIT)
    assert achada == gravada
    citados = ("claim-agenda", "claim-atendimento", "claim-telefone")
    assert achada.proposicao == RegistroDaProposicao("proposta", proposta, citados)
    for outra, chave in ((a, OUTRA_IA), (b, COM_IA), (banco.entrada(WS_B), COM_IA)):
        assert banco.servico.buscar_resposta(outra, chave, fit=FIT) is None
    recusa(
        CodigoDaGravacao.CHAVE_INVALIDA,
        lambda: banco.servico.buscar_resposta(a, SEM_IA, fit=FIT),
    )
    # A resposta achada serve para pôr a análise em vigor sem chamar a IA.
    banco.gravar(b, proposicao=VAZIA)
    assert not banco.gravar(a, proposicao=achada.proposicao, chave_da_ia=COM_IA).criada
    assert vigente(banco) == gravada.oportunidade.oportunidade_id


@pytest.mark.parametrize(
    "novo",
    [
        replace(FIT, chave_do_fit="d" * 64),
        replace(FIT, codigo="recalculado"),
        replace(FIT, evidence_ids=("ev-agenda",)),
        replace(FIT, chave_do_fit="d" * 64, evidence_ids=("ev-agenda",)),
    ],
)
def test_issue_315_proveniencia_do_fit_muda_a_analise_com_nota_igual(banco, novo):
    entrada = banco.entrada()
    primeira = banco.gravar(entrada, proposicao=PROPOSTA).analise
    assert banco.servico.buscar_resposta(entrada, COM_IA, fit=novo) is None
    segunda = banco.gravar(entrada, fit=novo, proposicao=PROPOSTA)
    assert segunda.criada
    assert segunda.analise.fit == novo
    atual = replace(entrada, registro_do_fit=novo)
    assert oportunidade_vencida(primeira.oportunidade, atual)
    assert not oportunidade_vencida(segunda.analise.oportunidade, atual)
    assert banco.servico.obter(WS_A, "op-1") == primeira
    assert banco.servico.obter(WS_A, "op-2") == segunda.analise
    assert not banco.gravar(entrada, fit=novo, proposicao=PROPOSTA).criada
    assert banco.contar("oportunidade") == 2


def test_issue_315_proveniencia_divergente_ou_invalida_e_recusada(banco):
    primeira = banco.gravar(proposicao=PROPOSTA).analise
    entrada = replace(banco.entrada(), registro_do_fit=replace(FIT, codigo="outro"))
    recusa(CodigoDeRecusa.FIT_INVALIDO, lambda: banco.gravar(entrada))
    recusa(
        CodigoDeRecusa.FIT_INVALIDO,
        lambda: banco.servico.buscar_resposta(entrada, COM_IA, fit=FIT),
    )
    recusa(
        CodigoDeRecusa.ENTRADA_INVALIDA,
        lambda: oportunidade_vencida(
            primeira.oportunidade, replace(entrada, registro_do_fit={})
        ),
    )
    assert banco.contar("oportunidade") == 1


@pytest.mark.parametrize("resposta", [PROPOSTA, SEM_PROPOSTA])
def test_issue_315_proveniencia_na_busca_e_na_volta_da_entrada(banco, resposta):
    entrada = banco.entrada()
    novo = replace(FIT, evidence_ids=("ev-agenda", "ev-atendimento"))
    invertido = replace(
        novo, evidence_ids=(*FIT.evidence_ids, "ev-agenda", "ev-agenda")
    )
    anterior = banco.gravar(entrada, proposicao=resposta, chave_da_ia=COM_IA).analise
    buscar = banco.servico.buscar_resposta
    assert buscar(entrada, COM_IA, fit=novo) is None
    assert banco.gravar(entrada, fit=novo, proposicao=VAZIA).criada
    assert vigente(banco) == "op-2"
    assert buscar(entrada, COM_IA, fit=novo) is None
    atual = banco.gravar(entrada, fit=novo, proposicao=resposta, chave_da_ia=COM_IA)
    assert atual.criada and vigente(banco) == "op-3"
    assert buscar(entrada, COM_IA, fit=invertido) == atual.analise
    assert buscar(entrada, COM_IA, fit=FIT) == anterior
    assert not banco.gravar(
        entrada, fit=invertido, proposicao=resposta, chave_da_ia=COM_IA
    ).criada
    assert banco.gravar(entrada, fit=FIT).analise == anterior
    assert vigente(banco) == "op-1"
    assert banco.gravar(entrada, fit=invertido).analise == atual.analise
    assert vigente(banco) == "op-3"
    assert banco.contar("oportunidade") == 3


# ------------------------------------------------------------------ isolamento e referências
def test_issue_315_um_workspace_nao_enxerga_o_outro(banco):
    banco.gravar()
    assert banco.servico.obter(WS_B, "op-1") is None
    assert ids(banco, WS_B) == []
    # O alvo do outro Workspace, pedido por nome, também não aparece.
    assert banco.servico.historico(WS_B, banco.alvo(WS_A), "oferta-1") == ()
    assert banco.servico.ofertas_mudadas(WS_B, [oferta(WS_B, descricao="Outra.")]) == ()
    with pytest.raises(ReferenciaInexistente):
        banco.servico.editar_briefing(
            WS_B, "op-1", autor="P", motivo="m", texto_da_pessoa="t"
        )
    # Par oposto: cada Workspace lê o que gravou.
    banco.gravar(banco.entrada(WS_B))
    assert (ids(banco), ids(banco, WS_B)) == (["op-1"], ["op-2"])


def test_issue_315_referencia_que_nao_existe_e_recusada_sem_gravar(banco):
    entrada = banco.entrada()
    claim = replace(entrada.claims[0].claim, claim_id="claim-inventado")
    evidencias = tuple(
        replace(e, ref=replace(e.ref, claim_id="claim-inventado"))
        for e in entrada.claims[0].evidencias
    )
    inventado = replace(entrada.claims[0], claim=claim, evidencias=evidencias)
    ausente = Alvo("company", "empresa-ausente")
    for ruim, fit in (
        (replace(entrada, claims=(inventado,)), FIT),
        (entrada, replace(FIT, evidence_ids=("ev-inventada",))),
        (
            replace(
                entrada, alvo=ausente, fit=replace(entrada.fit, alvo=ausente), claims=()
            ),
            FIT,
        ),
    ):
        with pytest.raises(ReferenciaInexistente):
            banco.gravar(ruim, fit=fit)
    recusa(
        CodigoDeRecusa.WORKSPACE_DIVERGENTE,
        lambda: banco.gravar(
            replace(entrada, claims=banco.entrada(WS_B, "agenda").claims)
        ),
    )
    assert [banco.contar(t) for t in TABELAS] == [0] * len(TABELAS)


def test_issue_315_claim_recebido_precisa_ser_o_que_esta_gravado(banco):
    entrada = banco.entrada(WS_A, "atendimento")
    (original,) = entrada.claims
    for ruim in (
        replace(original, valor_vigente="valor inventado"),
        replace(original, estado=EstadoClaim.ESTIMADO),
        replace(original, claim=replace(original.claim, valor="valor inventado")),
    ):
        mensagem = recusa(
            CodigoDaGravacao.CLAIM_DIFERE_DO_GRAVADO,
            lambda r=ruim: banco.gravar(replace(entrada, claims=(r,))),
        )
        assert "inventado" not in mensagem
    corrigir(banco, "por mensagem")
    recusa(CodigoDaGravacao.CLAIM_DIFERE_DO_GRAVADO, lambda: banco.gravar(entrada))
    # Par oposto: lido de novo, é aceito.
    assert banco.gravar(banco.entrada(WS_A, "atendimento")).criada


def test_issue_315_evidencia_vinculada_depois_da_leitura_recusa_a_gravacao(banco):
    entrada = banco.entrada()
    original = banco.arm.evidencias.obter_evidencia(WS_A, "ev-atendimento")
    banco.evidencias.registrar_evidencia(
        WS_A,
        snapshot_id=original["snapshot_id"],
        trecho=original["trecho"],
        url_origem="https://example.com/",
        tipo="observado",
        evidence_id="ev-nova",
    )
    banco.evidencias.vincular(WS_A, "claim-atendimento", "ev-nova")
    recusa(CodigoDaGravacao.CLAIM_DIFERE_DO_GRAVADO, lambda: banco.gravar(entrada))
    assert banco.gravar().criada


def test_issue_315_falha_numa_transacao_maior_nao_deixa_metade(banco):
    """Quem chama registra a falha e confirma o resto: nada da análise recusada fica."""
    segunda = banco.entrada(da_oferta=oferta(oferta_id="oferta-2"))
    with banco.arm.transacao_unica():
        banco.gravar(segunda)
        antes = [banco.contar(t) for t in TABELAS]
        with pytest.raises(ReferenciaInexistente):
            banco.gravar(fit=replace(FIT, evidence_ids=("ev-inventada",)))
        assert [banco.contar(t) for t in TABELAS] == antes
    assert ids(banco) == []
    assert banco.servico.vigente(WS_A, banco.alvo(), "oferta-2") is not None
    # A mesma entrada continua livre: a tentativa seguinte é gravada.
    assert banco.gravar().criada


# ------------------------------------------------------------------ códigos e chaves
@pytest.mark.parametrize(
    ("codigo", "aceito"),
    [
        ("codigo_que_ainda_nao_existe_2", True),
        ("a" * 60, True),
        ("a" * 61, False),
        ("Texto livre com telefone", False),
        ("2_comeca_por_numero", False),
        ("codigo\n", False),
        ("", False),
        (None, False),
    ],
)
def test_issue_315_codigo_e_conferido_so_pela_forma(banco, codigo, aceito):
    for extra in (
        {"fit": replace(FIT, codigo=codigo)},
        {"proposicao": replace(VAZIA, codigo=codigo), "da_oferta": "oferta-2"},
    ):
        da_oferta = oferta(oferta_id=extra.pop("da_oferta", "oferta-1"))
        entrada = banco.entrada(da_oferta=da_oferta)
        if aceito:
            assert banco.gravar(entrada, **extra).criada
        else:
            recusa(
                CodigoDaGravacao.CODIGO_INVALIDO,
                lambda i=entrada, e=extra: banco.gravar(i, **e),
            )


@pytest.mark.parametrize("nota", [0, 1, 3, 7, 10])
def test_issue_315_nota_sem_evidencia_e_recusada(banco, nota):
    entrada, sem_evidencia = banco.entrada(nota=nota), replace(FIT, evidence_ids=())
    recusa(
        CodigoDaGravacao.FIT_SEM_EVIDENCIA,
        lambda: banco.gravar(entrada, fit=sem_evidencia),
    )
    assert banco.contar("oportunidade") == 0
    # Pares opostos: a mesma nota com evidência, e o Fit sem nota e sem evidência.
    assert banco.gravar(entrada).analise.fit.evidence_ids == FIT.evidence_ids
    sem_nota = banco.gravar(banco.entrada(nota=None), fit=sem_evidencia).analise
    assert (sem_nota.oportunidade.fit_nota, sem_nota.fit) == (None, sem_evidencia)


@pytest.mark.parametrize("chave", ["", "sem ia", "A" * 64, "a" * 63, None])
def test_issue_315_chave_fora_da_forma_e_recusada(banco, chave):
    recusa(CodigoDaGravacao.CHAVE_INVALIDA, lambda: banco.gravar(chave_da_ia=chave))
    recusa(
        CodigoDaGravacao.CHAVE_INVALIDA,
        lambda: banco.gravar(fit=replace(FIT, chave_do_fit=chave)),
    )
    assert banco.contar("oportunidade") == 0


def test_issue_315_proposta_nao_entra_como_analise_sem_ia(banco):
    """Se entrasse, a análise sem IA da mesma entrada devolveria o texto da IA."""
    so_citacao = replace(VAZIA, claim_ids=("claim-agenda",))
    for registro in (replace(PROPOSTA, codigo=VAZIA.codigo), so_citacao):
        recusa(
            CodigoDaGravacao.PROPOSTA_SEM_IA,
            lambda r=registro: banco.gravar(proposicao=r, chave_da_ia=SEM_IA),
        )
    assert banco.contar("oportunidade") == 0
    assert banco.gravar(proposicao=PROPOSTA, chave_da_ia=COM_IA).criada


@pytest.mark.parametrize(
    ("codigo", "chave", "aceito"),
    [
        ("proposta", COM_IA, True),
        ("sem_proposta", COM_IA, True),
        ("falha_do_provedor", COM_IA, False),
        ("proposta_recusada", COM_IA, False),
        ("falha_do_provedor", SEM_IA, True),
        ("proposta", SEM_IA, False),
        ("sem_proposta", SEM_IA, False),
    ],
)
def test_issue_315_so_a_ia_que_respondeu_usa_a_chave_dela(banco, codigo, chave, aceito):
    def gravar():
        registro = RegistroDaProposicao(codigo)
        return banco.gravar(proposicao=registro, chave_da_ia=chave)

    if aceito:
        primeira = gravar()
        assert primeira.criada
        assert gravar() == replace(primeira, criada=False)
    else:
        recusa(CodigoDaGravacao.CODIGO_DIFERE_DA_CHAVE, gravar)
    assert banco.contar("oportunidade") == int(aceito)


def test_issue_315_registro_de_outro_tipo_e_citacao_de_fora_sao_recusados(banco):
    recusa(CodigoDeRecusa.ENTRADA_INVALIDA, lambda: banco.gravar(fit={}))
    recusa(CodigoDeRecusa.ENTRADA_INVALIDA, lambda: banco.gravar(proposicao={}))
    recusa(
        CodigoDeRecusa.ENTRADA_INVALIDA,
        lambda: banco.gravar(fit=replace(FIT, evidence_ids=["ev-agenda"])),
    )
    recusa(
        CodigoDaGravacao.CITACAO_FORA_DA_ENTRADA,
        lambda: banco.gravar(
            proposicao=replace(SEM_PROPOSTA, claim_ids=("claim-x",)),
            chave_da_ia=COM_IA,
        ),
    )


# ------------------------------------------------------------------ dado pessoal
def _todas_as_linhas(b: Banco) -> str:
    return repr([b.arm.tx.execute(f"SELECT * FROM {t}").fetchall() for t in TABELAS])  # noqa: S608


def _simular(entrada, onde, texto):
    def executar(system, user, schema, modelo, **opcoes):
        dados = {
            "hipotese": None,
            "pergunta": None,
            "condicoes": [],
            "contraindicacoes": [],
        }
        frase = {"texto": texto, "claims": ["c1"]}
        dados[onde] = [frase] if onde in ("condicoes", "contraindicacoes") else frase
        return schema.model_validate(dados)

    return propor(
        entrada, executar=executar, limite_de_tokens=100_000, tentativas=1, prazo=30.0
    )


def _proposta_simulada(entrada, onde, texto):
    resultado = _simular(entrada, onde, texto)
    assert resultado.codigo == "proposta"
    return RegistroDaProposicao(
        resultado.codigo.value, resultado.proposicao, resultado.claim_ids
    )


CAMPOS_DA_PROPOSTA = ("hipotese", "pergunta", "condicoes", "contraindicacoes")
COPIAS_BARRADAS_NO_FILTRO = (
    ("Lívia Sintética", "Lívia Sin\u200btética"),
    ("nome@example.org", "NOME@example.org"),
)


@pytest.mark.parametrize(("valor", "copia"), COPIAS_BARRADAS_NO_FILTRO)
@pytest.mark.parametrize("onde", CAMPOS_DA_PROPOSTA)
def test_issue_315_filtro_recusa_copia_sem_gravar(banco, caplog, valor, copia, onde):
    corrigir(banco, valor)
    entrada = banco.entrada(WS_A, "atendimento", "telefone")
    antes = banco.arm.tx.total_changes
    resultado = _simular(entrada, onde, f"Consultar {copia}.")
    assert resultado.codigo == "texto_recusado"
    assert resultado.proposicao == Proposicao()
    assert resultado.claim_ids == ()
    assert resultado.tentativas == 1
    assert banco.arm.tx.total_changes == antes
    assert all(banco.contar(tabela) == 0 for tabela in TABELAS)
    for marcador in (valor, copia):
        assert marcador not in repr(resultado) + caplog.text


@pytest.mark.parametrize(("valor", "copia"), COPIAS_BARRADAS_NO_FILTRO)
@pytest.mark.parametrize("onde", CAMPOS_DA_PROPOSTA)
def test_issue_315_gravador_recusa_copia_sem_depender_do_filtro(
    banco, caplog, valor, copia, onde
):
    corrigir(banco, valor)
    entrada = banco.entrada(WS_A, "atendimento", "telefone")
    texto = f"Consultar {copia}."
    ids_citados = ("claim-atendimento",)
    proposta = {
        "hipotese": Proposicao(hipotese=texto),
        "pergunta": Proposicao(pergunta=texto),
        "condicoes": Proposicao(condicoes=(texto,)),
        "contraindicacoes": Proposicao(
            contraindicacoes=(Contraindicacao(texto, ids_citados),)
        ),
    }[onde]
    registro = RegistroDaProposicao("proposta", proposta, ids_citados)
    _verificar_recusa_e_controle(banco, caplog, entrada, registro, valor, copia, onde)


@pytest.mark.parametrize(
    ("valor", "copia"),
    [
        ("Lívia Sintética", "Lívia Sintética"),
        ("Lívia Sintética", "nomeLívia Sintética"),
        ("***", "***"),
        ("Rua Fictícia, 742", "Rua Fictícia, 742"),
        (TELEFONE, "11 5555 0101"),
        ("000.000.000-00", "00000000000"),
        ("Lívia Sintética", "LIVIA   SINTÉTICA"),
        ("Rua Fictícia, 742", "RUA FICTÍCIA 742"),
    ],
)
@pytest.mark.parametrize("onde", CAMPOS_DA_PROPOSTA)
def test_issue_315_simulado_recusa_copia_antes_da_escrita(
    banco, caplog, valor, copia, onde
):
    corrigir(banco, valor)
    entrada = banco.entrada(WS_A, "atendimento", "telefone")
    registro = _proposta_simulada(entrada, onde, f"Consultar {copia}.")
    _verificar_recusa_e_controle(banco, caplog, entrada, registro, valor, copia, onde)


def _verificar_recusa_e_controle(banco, caplog, entrada, registro, valor, copia, onde):
    mudancas = banco.arm.tx.total_changes
    antes = _todas_as_linhas(banco)
    with pytest.raises(GravacaoRecusada) as erro:
        banco.gravar(entrada, proposicao=registro)
    assert erro.value.codigo is CodigoDaGravacao.CONTATO_NO_TEXTO
    assert banco.arm.tx.total_changes == mudancas
    assert _todas_as_linhas(banco) == antes
    recusada = RegistroDaProposicao("texto_recusado")
    assert banco.gravar(entrada, proposicao=recusada).analise.chave_da_ia == SEM_IA
    valida = _proposta_simulada(entrada, onde, "Confirmar disponibilidade.")
    salva = banco.gravar(entrada, proposicao=valida).analise
    assert banco.servico.obter(WS_A, salva.oportunidade.oportunidade_id) == salva
    linhas = _todas_as_linhas(banco)
    assert "Confirmar disponibilidade." in linhas
    for marcador in (valor, copia):
        assert marcador not in linhas + repr(erro.value) + str(erro.value) + caplog.text


def test_issue_315_valor_inteiro_inclui_original_e_correcoes_intermediarias(banco):
    corrigir(banco, "Ana")
    corrigir(banco, "Atende no local")
    entrada = banco.entrada()
    for valor in ("somente por telefone", "Ana", "Atende no local"):
        proposta = _proposta_simulada(entrada, "pergunta", f"Confirmar {valor}?")
        recusa(
            CodigoDaGravacao.CONTATO_NO_TEXTO,
            lambda p=proposta: banco.gravar(entrada, proposicao=p),
        )
    assert all(banco.contar(tabela) == 0 for tabela in TABELAS)
    valida = _proposta_simulada(entrada, "pergunta", "Qual o canal de atendimento?")
    assert banco.gravar(entrada, proposicao=valida).criada


def test_issue_315_telefone_dos_claims_nao_aparece_em_nenhuma_tabela(banco):
    entrada = banco.entrada()
    assert any(s.valor_vigente == TELEFONE for s in entrada.claims)
    banco.gravar(entrada, proposicao=PROPOSTA, chave_da_ia=COM_IA)
    banco.servico.editar_briefing(
        WS_A, "op-1", autor="Pessoa", motivo="m", texto_da_pessoa="Texto dela."
    )
    gravado = _todas_as_linhas(banco)
    assert "Atendimento manual." in gravado and "Texto dela." in gravado
    for pedaco in (TELEFONE, "55550101", "5555-0101", "somente por telefone"):
        assert pedaco not in gravado


@pytest.mark.parametrize(
    "texto",
    [f"Ligar para {TELEFONE}.", "Ligar para +55 11 5555 0101.", "Falar: 1155550101"],
)
@pytest.mark.parametrize("onde", ["hipotese", "pergunta", "condicoes", "descricao"])
def test_issue_315_proposta_que_repete_o_telefone_e_recusada(banco, onde, texto):
    proposta = {
        "hipotese": Proposicao(hipotese=texto),
        "pergunta": Proposicao(pergunta=texto),
        "condicoes": Proposicao(condicoes=("Outra.", texto)),
        "descricao": Proposicao(
            contraindicacoes=(Contraindicacao(texto, ("claim-atendimento",)),)
        ),
    }[onde]
    mensagem = recusa(
        CodigoDaGravacao.CONTATO_NO_TEXTO,
        lambda: banco.gravar(proposicao=RegistroDaProposicao("proposta", proposta)),
    )
    assert "5555" not in mensagem
    assert banco.contar("oportunidade") == 0


def test_issue_315_proposta_que_repete_o_email_e_recusada(banco):
    banco.evidencias.registrar_claim(
        WS_A,
        alvo=banco.alvo(),
        campo="email",
        valor="contato@empresa.example",
        dimensao="comercial",
        natureza="fato",
        claim_id="claim-email",
    )
    for texto, aceito in (
        ("Escrever para Contato@Empresa.example.", False),
        ("Escrever pelo formulário do site.", True),
    ):
        proposta = RegistroDaProposicao("proposta", Proposicao(hipotese=texto))
        entrada = banco.entrada(WS_A, "email", "agenda")
        if aceito:
            assert banco.gravar(entrada, proposicao=proposta).criada
        else:
            recusa(
                CodigoDaGravacao.CONTATO_NO_TEXTO,
                lambda e=entrada, p=proposta: banco.gravar(e, proposicao=p),
            )


def test_issue_315_proposta_com_outros_numeros_e_aceita(banco):
    proposta = Proposicao(hipotese="Atende 24 horas, 7 dias, desde 1998.")
    assert banco.gravar(proposicao=RegistroDaProposicao("proposta", proposta)).criada


def test_issue_315_repr_e_log_nao_mostram_valor_nem_texto(banco, caplog):
    with caplog.at_level(logging.DEBUG):
        registro = banco.gravar(proposicao=PROPOSTA)
        briefing = banco.servico.editar_briefing(
            WS_A, "op-1", autor="Pessoa", motivo="Motivo", texto_da_pessoa="Texto dela."
        )
    exposto = repr((registro, briefing, PROPOSTA)) + caplog.text
    for segredo in (TELEFONE, "somente por", "Atendimento manual", "Texto dela"):
        assert segredo not in exposto


# ------------------------------------------------------------------ Claim corrigido depois
def test_issue_315_claim_corrigido_depois_traz_o_valor_da_epoca_e_o_aviso(banco):
    banco.gravar()
    corrigir(banco, "por mensagem")
    lida = banco.servico.vigente(WS_A, banco.alvo(), "oferta-1")
    assert lida is not None
    fatos = {f.campo: f for f in lida.briefing.fatos}
    corrigido = fatos["atendimento"]
    assert corrigido.valor == "somente por telefone"
    assert corrigido.corrigido_depois
    assert corrigido.texto.endswith("(valor da época; corrigido depois)")
    # Par oposto: sem correção, não há aviso.
    assert not fatos["telefone"].corrigido_depois
    assert fatos["telefone"].texto == f"telefone: {TELEFONE}"


def test_issue_315_correcao_desfeita_nao_deixa_aviso(banco):
    banco.gravar()
    corrigir(banco, "por mensagem")
    corrigir(banco, "somente por telefone")
    lida = banco.servico.obter(WS_A, "op-1")
    assert lida is not None
    assert not any(f.corrigido_depois for f in lida.briefing.fatos)


def test_issue_315_marca_fora_do_historico_e_recusada_sem_mostrar_o_valor(banco):
    corrigir(banco, "por mensagem")
    banco.gravar()
    assert banco.servico.obter(WS_A, "op-1") is not None
    adulterar(banco.pasta, "claim_revision", "DELETE FROM claim_revision")
    mensagem = recusa(
        CodigoDaGravacao.MARCA_FORA_DO_HISTORICO,
        lambda: banco.servico.obter(WS_A, "op-1"),
    )
    assert "mensagem" not in mensagem and "telefone" not in mensagem


# ------------------------------------------------------------------ briefing
def test_issue_315_edicao_so_acrescenta_versao(banco):
    antes = banco.gravar(proposicao=PROPOSTA).analise
    assert (antes.briefing.versao, antes.briefing.edicoes) == (1, ())
    for n in (2, 3):
        banco.agora += timedelta(minutes=1)
        briefing = banco.servico.editar_briefing(
            WS_A, "op-1", autor=f"Pessoa {n}", motivo="Ajuste", texto_da_pessoa=f"T{n}"
        )
        assert briefing.versao == n
    lida = banco.servico.obter(WS_A, "op-1")
    assert lida is not None
    assert lida.briefing == briefing
    assert [(e.autor, e.motivo, e.texto_da_pessoa) for e in briefing.edicoes] == [
        ("Pessoa 2", "Ajuste", "T2"),
        ("Pessoa 3", "Ajuste", "T3"),
    ]
    assert briefing.edicoes[1].em == (INICIO + timedelta(minutes=2)).isoformat()
    assert lida.oportunidade == antes.oportunidade
    assert briefing.fatos == antes.briefing.fatos
    assert briefing.hipoteses == antes.briefing.hipoteses


@pytest.mark.parametrize("campo", ["autor", "motivo", "texto_da_pessoa"])
def test_issue_315_edicao_invalida_nao_grava(banco, campo):
    banco.gravar()
    dados = {"autor": "P", "motivo": "m", "texto_da_pessoa": "t"} | {campo: " "}
    recusa(
        CodigoDeRecusa.TEXTO_INVALIDO,
        lambda: banco.servico.editar_briefing(WS_A, "op-1", **dados),
    )
    banco.agora -= timedelta(seconds=1)
    recusa(
        CodigoDeRecusa.DATA_INVALIDA,
        lambda: banco.servico.editar_briefing(
            WS_A, "op-1", autor="P", motivo="m", texto_da_pessoa="t"
        ),
    )
    assert banco.contar("briefing_versao") == 0


def test_issue_315_edicoes_simultaneas_nao_se_sobrepoem(banco, monkeypatch):
    banco.gravar()
    outro = Banco(banco.pasta)
    leitura = banco.arm.oportunidades.listar_versoes

    def ler_e_perder_a_vez(ws, oportunidade_id):
        lidas = leitura(ws, oportunidade_id)
        if not lidas:
            outro.servico.editar_briefing(
                WS_A, "op-1", autor="Outra", motivo="m", texto_da_pessoa="primeiro"
            )
        return lidas

    monkeypatch.setattr(banco.arm.oportunidades, "listar_versoes", ler_e_perder_a_vez)
    with pytest.raises(ConflitoDeIdentidade):
        banco.servico.editar_briefing(
            WS_A, "op-1", autor="P", motivo="m", texto_da_pessoa="segundo"
        )
    lida = outro.servico.obter(WS_A, "op-1")
    outro.arm.fechar()
    assert lida is not None
    assert [e.texto_da_pessoa for e in lida.briefing.edicoes] == ["primeiro"]


# ------------------------------------------------------------------ Portfólio
def test_issue_315_mudar_a_oferta_marca_so_ela(banco):
    segunda = oferta(oferta_id="oferta-2")
    banco.gravar()
    banco.gravar(banco.entrada(da_oferta=segunda))
    assert banco.servico.ofertas_mudadas(WS_A, [oferta(), segunda]) == ()
    mudada = oferta(descricao="Descrição nova.")
    (achada,) = banco.servico.ofertas_mudadas(WS_A, [mudada, segunda])
    assert (achada.oportunidade_id, achada.oferta_id) == ("op-1", "oferta-1")
    assert achada.alvo == banco.alvo()
    # Reanalisada, deixa de ser listada; a análise anterior não volta à lista.
    banco.gravar(banco.entrada(da_oferta=mudada))
    assert banco.servico.ofertas_mudadas(WS_A, [mudada, segunda]) == ()


def test_issue_315_claim_vencido_ou_corrigido_nao_marca_a_oferta(banco):
    antes = banco.gravar().analise
    banco.agora += PRAZO + timedelta(days=1)
    corrigir(banco, "por mensagem")
    assert banco.servico.ofertas_mudadas(WS_A, [oferta()]) == ()
    # A entrada mudou de fato: a análise nova é outra linha, da mesma oferta.
    depois = banco.gravar()
    assert depois.criada
    assert (
        depois.analise.oportunidade.chave_de_entrada
        != antes.oportunidade.chave_de_entrada
    )
    assert depois.analise.oferta_sha256 == antes.oferta_sha256


def test_issue_315_ofertas_divergentes_sao_recusadas(banco):
    recusa(
        CodigoDeRecusa.WORKSPACE_DIVERGENTE,
        lambda: banco.servico.ofertas_mudadas(WS_A, [oferta(WS_B)]),
    )
    recusa(
        CodigoDeRecusa.OFERTA_DIVERGENTE,
        lambda: banco.servico.ofertas_mudadas(WS_A, [oferta(), oferta(nome="Outra")]),
    )
    assert banco.servico.ofertas_mudadas(WS_A, [oferta(), oferta()]) == ()


# ------------------------------------------------------------------ linha adulterada
@pytest.mark.parametrize(
    ("tabela", "sql"),
    [
        ("oportunidade", "UPDATE oportunidade SET estado = 'fundamentada'"),
        ("oportunidade", "UPDATE oportunidade SET motivos = '[\"inventado\"]'"),
        ("oportunidade", "UPDATE oportunidade SET alvo_id = 'empresa-vizinha'"),
        ("oportunidade_fit", "UPDATE oportunidade_fit SET nota = 10"),
        ("oportunidade_fit", "DELETE FROM oportunidade_fit"),
        (
            "oportunidade_proposicao",
            "UPDATE oportunidade_proposicao SET hipotese = 'X'",
        ),
        (
            "oportunidade_claim",
            "UPDATE oportunidade_claim SET citado = 0 WHERE claim_id = 'claim-telefone'",
        ),
        (
            "oportunidade_claim_evidencia",
            "DELETE FROM oportunidade_claim_evidencia WHERE claim_id = 'claim-telefone'",
        ),
        (
            "oportunidade_contraindicacao",
            "UPDATE oportunidade_contraindicacao SET descricao = 'X'",
        ),
        (
            "oportunidade_contraindicacao_claim",
            "DELETE FROM oportunidade_contraindicacao_claim",
        ),
        ("oportunidade_fit_evidencia", "DELETE FROM oportunidade_fit_evidencia"),
        ("briefing_versao", "UPDATE briefing_versao SET texto_da_pessoa = 'X'"),
        ("briefing_versao", "UPDATE briefing_versao SET versao = 5"),
        ("briefing_versao", "UPDATE briefing_versao SET em = 'ontem'"),
    ],
)
def test_issue_315_linha_adulterada_e_recusada(banco, tabela, sql):
    contra = (Contraindicacao("Já resolvido.", ("claim-telefone",)),)
    banco.gravar(
        fit=replace(FIT, evidence_ids=("ev-agenda",)),
        proposicao=RegistroDaProposicao(
            "proposta", Proposicao(contraindicacoes=contra)
        ),
    )
    banco.servico.editar_briefing(
        WS_A, "op-1", autor="P", motivo="m", texto_da_pessoa="t"
    )
    assert banco.servico.obter(WS_A, "op-1") is not None
    adulterar(banco.pasta, tabela, sql)
    recusa(CodigoDaGravacao.LINHA_ADULTERADA, lambda: banco.servico.obter(WS_A, "op-1"))


def test_issue_315_analise_adulterada_nao_volta_a_ser_vigente(banco):
    sete, tres = banco.entrada(nota=7), banco.entrada(nota=3)
    banco.gravar(sete)
    banco.gravar(tres)
    adulterar(
        banco.pasta,
        "oportunidade",
        "UPDATE oportunidade SET motivos = '[]' WHERE oportunidade_id = 'op-1'",
    )
    recusa(CodigoDaGravacao.LINHA_ADULTERADA, lambda: banco.gravar(sete))
    assert vigente(banco) == "op-2"
    assert banco.contar("oportunidade_vigencia") == 2


def test_issue_315_claim_apagado_por_fora_recusa_a_leitura(banco):
    banco.gravar()
    adulterar(
        banco.pasta,
        "claim",
        "DELETE FROM claim WHERE claim_id = 'claim-agenda' AND workspace_id = 'ws-a'",
    )
    recusa(CodigoDaGravacao.LINHA_ADULTERADA, lambda: banco.servico.obter(WS_A, "op-1"))


def test_issue_315_relogio_e_identificador_padrao(banco):
    padrao = ServicoOportunidades(banco.arm.oportunidades, banco.evidencias)
    registro = padrao.registrar_analise(
        banco.entrada(), fit=FIT, proposicao=VAZIA, chave_da_ia=SEM_IA, prazo=PRAZO
    )
    oportunidade = registro.analise.oportunidade
    assert len(oportunidade.oportunidade_id) == 32
    assert datetime.fromisoformat(oportunidade.criada_em).tzinfo is UTC


def test_issue_315_estado_que_as_regras_nao_dao_e_recusado(banco):
    """A impressão bate, porque foi refeita; o que não bate é a decisão."""
    banco.gravar()
    linhas = banco.arm.oportunidades.obter_analise(WS_A, "op-1")
    assert linhas is not None
    for lista in linhas.values():
        for linha in lista:
            linha["oportunidade_id"] = "op-forjada"
    linhas["oportunidade"][0] |= {"estado": "fundamentada", "chave_da_ia": COM_IA}
    linhas["oportunidade"][0]["conteudo_sha256"] = servico._impressao(linhas)
    banco.arm.oportunidades.gravar_analise(WS_A, linhas, INICIO.isoformat())
    recusa(
        CodigoDaGravacao.LINHA_ADULTERADA,
        lambda: banco.servico.obter(WS_A, "op-forjada"),
    )


def test_issue_315_analise_de_outra_versao_das_regras_continua_legivel(
    banco, monkeypatch
):
    banco.gravar()
    monkeypatch.setattr(servico, "VERSAO_REGRAS", "2")
    monkeypatch.setattr(servico, "_decidir", lambda *_: None)
    lida = banco.servico.obter(WS_A, "op-1")
    assert lida is not None
    assert lida.oportunidade.versao_regras == "1"
