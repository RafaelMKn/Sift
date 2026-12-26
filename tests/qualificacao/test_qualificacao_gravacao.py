"""Gravação e leitura de ICP, política e qualificação (#319). Banco SQLite real, dados sintéticos."""

import threading
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from qualificacao_gravada_suporte import (
    INICIO,
    OFERTA,
    TABELAS,
    VENCE,
    VIZINHA,
    WS_A,
    WS_B,
    Banco,
    adulterar,
    icp,
    politica,
    sha,
)

from raio_x.empresas import Alvo, IdentidadeInvalida
from raio_x.erros import ErroPersistencia, ReferenciaInexistente, RegistroImutavel
from raio_x.qualificacao import (
    Acionaveis,
    CodigoDeRecusa,
    CriterioAvaliado,
    Dado,
    DadoDeFit,
    DadoDeIcp,
    Estado,
    Gate,
    HistoricoDeQualificacoes,
    MotivoDeStale,
    QualificacaoRecusada,
    Referencia,
    StaleQualification,
    TipoDeReferencia,
    qualificar,
    servico,
)

UM_MICROSSEGUNDO = timedelta(microseconds=1)


def recusa(codigo: CodigoDeRecusa, chamada) -> str:
    with pytest.raises(QualificacaoRecusada) as erro:
        chamada()
    assert erro.value.codigo is codigo
    return str(erro.value)


def ids(b: Banco, ws: str = WS_A) -> list[str]:
    return [q.qualification_id for q in b.servico.historico(ws, b.alvo(ws), OFERTA)]


def vigente(b: Banco, ws: str = WS_A):
    q = b.servico.vigente(ws, b.alvo(ws), OFERTA)
    assert q is not None
    return q


def corrigir(b: Banco, valor: str, campo: str = "agenda") -> None:
    b.evidencias.registrar_revisao(
        WS_A,
        f"{b.alvo().id}-{campo}",
        revisor="Pessoa",
        motivo="Ajuste",
        valor_corrigido=valor,
    )


def contagens(b: Banco, *prospeccoes: str, ws: str = WS_A) -> list[tuple[int, int]]:
    lidas = [b.servico.contar_acionaveis(ws, p) for p in prospeccoes]
    return [(c.unidades_acionaveis, c.leads_acionaveis) for c in lidas]


# ------------------------------------------------------------------ gravar e reler
@pytest.mark.parametrize(
    ("trocas", "estado"),
    [
        ({}, Estado.ACTIONABLE),
        ({"contato": None, "fit": None}, Estado.PENDING),
        ({"fit": DadoDeFit(OFERTA, 3)}, Estado.INELIGIBLE),
        ({"bloqueios": Dado(OFERTA, None, bloqueado=True)}, Estado.BLOCKED),
    ],
)
def test_issue_319_a_leitura_devolve_o_que_as_regras_deram(banco, trocas, estado):
    entrada = banco.entrada(**trocas)
    registro = banco.qualificar(entrada)
    assert registro.criada
    assert registro.qualificacao == qualificar(
        entrada,
        icp(),
        politica(),
        qualification_id="q-1",
        em=INICIO,
        valida_ate=VENCE,
    )
    assert registro.qualificacao.estado is estado
    assert banco.servico.obter(WS_A, "q-1") == registro.qualificacao
    assert vigente(banco) == registro.qualificacao


def test_issue_319_alvo_que_e_estabelecimento_tambem_e_gravado(banco):
    unidade = Alvo("establishment", "unidade-1")
    banco.arm.empresas.inserir_estabelecimento(
        WS_A, unidade.id, banco.alvo().id, None, None, INICIO.isoformat()
    )
    dado = Dado(OFERTA, True, (banco.evidencia(WS_A, "ev-cadastro"),))
    trocas = {g.value: dado for g in Gate if g not in (Gate.ICP, Gate.FIT)}
    criterios = (
        CriterioAvaliado("tem-telefone", True, dado.referencias),
        CriterioAvaliado("é-concorrente", False),
    )
    entrada = replace(
        banco.entrada(**trocas, icp=DadoDeIcp(OFERTA, criterios)), alvo=unidade
    )
    lida = banco.qualificar(entrada).qualificacao
    assert (lida.alvo, lida.estado) == (unidade, Estado.ACTIONABLE)


def test_issue_319_o_id_e_gerado_e_o_relogio_vem_de_quem_chama(banco):
    with pytest.raises(TypeError, match="agora"):
        HistoricoDeQualificacoes(banco.arm.qualificacoes, banco.atuais)
    s = HistoricoDeQualificacoes(
        banco.arm.qualificacoes, banco.atuais, agora=lambda: INICIO
    )
    lidas = [
        s.qualificar(
            entrada,
            icp(),
            politica(),
            valida_ate=VENCE,
            investigation_run_id="avulsa",
        ).qualificacao
        for entrada in (banco.entrada(), banco.entrada(contato=None))
    ]
    assert {q.criada_em for q in lidas} == {INICIO}
    assert len({q.qualification_id for q in lidas}) == 2
    assert s.vigente(WS_A, banco.alvo(), OFERTA) == lidas[-1]


def test_issue_319_datas_em_outro_fuso_sao_gravadas_em_utc(banco):
    fuso = timezone(timedelta(hours=-3))
    banco.agora = INICIO.astimezone(fuso)
    banco.qualificar(valida_ate=VENCE.astimezone(fuso))
    assert banco.arm.tx.execute(
        "SELECT criada_em, valida_ate FROM qualification"
    ).fetchone() == (INICIO.isoformat(), VENCE.isoformat())


# ------------------------------------------------------------------ mesma entrada, entrada nova
def test_issue_319_mesma_entrada_duas_vezes_deixa_uma_linha(banco):
    primeira = banco.qualificar()
    banco.agora += timedelta(hours=1)
    segunda = banco.qualificar()
    assert (primeira.criada, segunda.criada) == (True, False)
    assert segunda.qualificacao == primeira.qualificacao
    for tabela in ("qualification", "qualification_vigencia", "qualification_execucao"):
        assert banco.contar(tabela) == 1


def test_issue_319_ordem_e_repeticao_na_entrada_nao_criam_outra_linha(banco):
    entrada = banco.entrada()
    assert entrada.icp is not None and entrada.contato is not None
    invertida = replace(
        entrada,
        icp=replace(entrada.icp, criterios=entrada.icp.criterios[::-1] * 2),
        contato=replace(
            entrada.contato, referencias=entrada.contato.referencias[::-1] * 2
        ),
    )
    assert banco.qualificar(entrada).criada
    assert not banco.qualificar(invertida).criada


@pytest.mark.parametrize(
    "trocas",
    [
        {"contato": None},
        {"fit": DadoDeFit(OFERTA, 10)},
        {"bloqueios": Dado(OFERTA, None)},
        {"bloqueios": Dado(OFERTA, True, bloqueado=True)},
    ],
)
def test_issue_319_cada_dado_da_entrada_entra_na_chave(banco, trocas):
    banco.qualificar()
    assert banco.qualificar(banco.entrada(**trocas)).criada
    assert banco.contar("qualification") == 2


def test_issue_319_cada_parte_do_dado_de_icp_entra_na_chave(banco):
    base = banco.entrada().icp
    assert base is not None
    telefone, concorrente = base.criterios
    email = (banco.claim(WS_A, banco.alvo(), "email"),)
    banco.qualificar()
    for total, novo in enumerate(
        (
            replace(base, bloqueado=True),
            replace(base, criterios=(telefone, replace(concorrente, atendido=None))),
            replace(
                base, criterios=(replace(telefone, referencias=email), concorrente)
            ),
        ),
        start=2,
    ):
        assert banco.qualificar(banco.entrada(icp=novo)).criada
        assert banco.contar("qualification") == total


def test_issue_319_evidencia_nova_com_a_mesma_politica_cria_outra_linha(banco):
    antiga = banco.qualificar().qualificacao
    corrigir(banco, "com agenda on-line")
    nova = banco.qualificar()
    assert nova.criada
    assert ids(banco) == ["q-1", "q-2"]
    assert vigente(banco) == nova.qualificacao
    # A anterior continua legível, como foi gravada.
    assert banco.servico.obter(WS_A, "q-1") == antiga
    # Par oposto: sem mudança, a mesma linha.
    assert not banco.qualificar().criada
    assert banco.contar("qualification") == 2


def test_issue_319_regra_nova_com_a_mesma_entrada_cria_outra_linha(banco, monkeypatch):
    banco.qualificar()
    monkeypatch.setattr(servico, "VERSAO_DAS_REGRAS", servico.VERSAO_DAS_REGRAS + 1)
    assert banco.qualificar().criada


def test_issue_319_validade_nova_e_entrada_nova(banco):
    banco.qualificar()
    renovada = banco.qualificar(valida_ate=VENCE + UM_MICROSSEGUNDO)
    assert renovada.criada
    assert vigente(banco).valida_ate == VENCE + UM_MICROSSEGUNDO


def test_issue_319_mesmo_valor_relido_com_prazo_novo_volta_a_ser_acionavel(banco):
    banco.qualificar()
    banco.agora = VENCE + UM_MICROSSEGUNDO
    assert vigente(banco).motivos_de_stale == (MotivoDeStale.VENCIDA,)
    assert contagens(banco, "prosp-1") == [(0, 0)]
    prazo = VENCE + timedelta(days=30)
    renovada = banco.qualificar(valida_ate=prazo)
    assert renovada.criada
    assert vigente(banco) == renovada.qualificacao
    assert vigente(banco).estado is Estado.ACTIONABLE
    assert contagens(banco, "prosp-1") == [(1, 1)]
    # Par oposto: o mesmo prazo, escrito em outro fuso, é a mesma entrada.
    em_outro_fuso = prazo.astimezone(timezone(timedelta(hours=-3)))
    assert not banco.qualificar(valida_ate=em_outro_fuso).criada
    assert ids(banco) == ["q-1", "q-2"]


def test_issue_319_entrada_antiga_que_volta_a_valer_fica_vigente_sem_duplicar(banco):
    entrada = banco.entrada()
    banco.qualificar(entrada)
    banco.qualificar(banco.entrada(contato=None))
    assert vigente(banco).qualification_id == "q-2"
    assert not banco.qualificar(entrada).criada
    assert vigente(banco).qualification_id == "q-1"
    assert ids(banco) == ["q-2", "q-1"]


def test_issue_319_vigente_e_a_ultima_gravada_e_nao_a_de_data_mais_nova(banco):
    banco.qualificar()
    banco.agora -= timedelta(days=1)
    banco.qualificar(banco.entrada(contato=None))
    assert vigente(banco).qualification_id == "q-2"


# ------------------------------------------------------------------ versões e ativação
def test_issue_319_versao_gravada_nao_muda(banco):
    assert banco.servico.gravar_icp(icp()) is False
    assert banco.servico.gravar_politica(politica()) is False
    with pytest.raises(RegistroImutavel):
        banco.servico.gravar_icp(replace(icp(), impeditivos=()))
    with pytest.raises(RegistroImutavel):
        banco.servico.gravar_politica(politica(limiar=1))
    assert banco.servico.icp_ativo(WS_A) == icp()
    assert banco.servico.politica_ativa(WS_A) == politica()
    # Par oposto: outra versão aceita o conteúdo novo, e gravar não a põe em uso.
    assert banco.servico.gravar_icp(replace(icp(versao=2), impeditivos=()))
    assert banco.servico.gravar_politica(politica(versao=2, limiar=1))
    assert banco.servico.icp_ativo(WS_A) == icp()
    assert banco.servico.politica_ativa(WS_A) == politica()


def test_issue_319_ativacao_registra_quem_e_quando(banco):
    banco.agora += timedelta(days=1)
    s = banco.servico
    s.gravar_icp(icp(versao=2))
    s.gravar_politica(politica(versao=2))
    do_icp = s.ativar_icp(WS_A, "icp-1", 2, autor="Revisora")
    da_politica = s.ativar_politica(WS_A, "politica-1", 2, autor="Revisora")
    for ativacao, id_, todas in (
        (do_icp, "icp-1", s.ativacoes_do_icp(WS_A)),
        (da_politica, "politica-1", s.ativacoes_da_politica(WS_A)),
    ):
        assert (ativacao.id, ativacao.versao) == (id_, 2)
        assert (ativacao.autor, ativacao.em) == ("Revisora", banco.agora)
        assert [a.versao for a in todas] == [1, 2]
        assert (todas[0].autor, todas[0].em) == ("Pessoa", INICIO)
    assert s.icp_ativo(WS_A) == icp(versao=2)
    assert s.politica_ativa(WS_A) == politica(versao=2)
    # Ativar a que já é a ativa não acrescenta; voltar à anterior, sim.
    assert s.ativar_icp(WS_A, "icp-1", 2, autor="Outra") == do_icp
    s.ativar_icp(WS_A, "icp-1", 1, autor="Outra")
    assert [a.versao for a in s.ativacoes_do_icp(WS_A)] == [1, 2, 1]
    assert s.icp_ativo(WS_A) == icp()


@pytest.mark.parametrize(
    ("id_", "versao", "autor", "erro"),
    [
        ("icp-1", 9, "Pessoa", ReferenciaInexistente),
        ("ausente", 1, "Pessoa", ReferenciaInexistente),
        ("icp-1", 0, "Pessoa", QualificacaoRecusada),
        ("icp-1", True, "Pessoa", QualificacaoRecusada),
        ("icp-1", 2**63, "Pessoa", QualificacaoRecusada),
        ("icp-1", 1, " ", QualificacaoRecusada),
        ("icp-1", 1, None, QualificacaoRecusada),
        ("icp-1", 1, "a" * 201, QualificacaoRecusada),
        ("", 1, "Pessoa", QualificacaoRecusada),
    ],
)
def test_issue_319_ativacao_invalida_nao_grava(banco, id_, versao, autor, erro):
    for ativar in (banco.servico.ativar_icp, banco.servico.ativar_politica):
        with pytest.raises(erro):
            ativar(
                WS_A,
                id_.replace("icp", "politica")
                if ativar.__name__.endswith("a")
                else id_,
                versao,
                autor=autor,
            )
    assert banco.contar("icp_ativacao") == 2
    assert banco.contar("qualification_policy_ativacao") == 2
    # Par oposto, no limite do autor.
    banco.servico.gravar_icp(icp(versao=2))
    assert banco.servico.ativar_icp(WS_A, "icp-1", 2, autor="a" * 200).versao == 2


def test_issue_319_sem_ativacao_nao_ha_icp_politica_nem_qualificacao(tmp_path):
    vazio = Banco(tmp_path / "vazio")
    try:
        assert vazio.servico.icp_ativo(WS_A) is None
        assert vazio.servico.politica_ativa(WS_A) is None
        assert vazio.servico.vigente(WS_A, VIZINHA, OFERTA) is None
        assert vazio.servico.obter(WS_A, "q-1") is None
    finally:
        vazio.arm.fechar()


def test_issue_319_so_qualifica_com_as_versoes_ativas(banco):
    entrada = banco.entrada()

    def com(do_icp=None, da_politica=None):
        return banco.servico.qualificar(
            entrada,
            do_icp or icp(),
            da_politica or politica(),
            valida_ate=VENCE,
            investigation_run_id="run-1",
        )

    banco.servico.gravar_icp(icp(versao=2))
    inativa = CodigoDeRecusa.VERSAO_INATIVA
    recusa(inativa, lambda: com(do_icp=icp(versao=2)))
    recusa(inativa, lambda: com(do_icp=replace(icp(), opcionais=())))
    recusa(inativa, lambda: com(da_politica=politica(limiar=3)))
    recusa(inativa, lambda: com(da_politica=politica(versao=7)))
    assert banco.contar("qualification") == 0
    assert com().criada


# ------------------------------------------------------------------ stale na leitura
def _ativar_icp_novo(b: Banco) -> None:
    b.ativar(WS_A, icp(versao=2))


def _ativar_politica_nova(b: Banco) -> None:
    b.ativar(WS_A, politica(versao=2, limiar=3))


def _corrigir_o_claim(b: Banco) -> None:
    corrigir(b, "com agenda on-line")


def _vencer(b: Banco) -> None:
    b.agora = VENCE + UM_MICROSSEGUNDO


@pytest.mark.parametrize(
    ("mudar", "motivo"),
    [
        (_ativar_icp_novo, MotivoDeStale.ICP_MUDOU),
        (_ativar_politica_nova, MotivoDeStale.POLITICA_MUDOU),
        (_corrigir_o_claim, MotivoDeStale.REFERENCIA_MUDOU),
        (_vencer, MotivoDeStale.VENCIDA),
    ],
)
def test_issue_319_mudanca_deixa_a_vigente_stale(banco, mudar, motivo):
    gravada = banco.qualificar().qualificacao
    # Par oposto: nada mudou, inclusive no instante exato da validade.
    banco.agora = VENCE
    assert vigente(banco) == gravada
    assert contagens(banco, "prosp-1") == [(1, 1)]
    mudar(banco)
    velha = vigente(banco)
    assert isinstance(velha, StaleQualification)
    assert velha.motivos_de_stale == (motivo,)
    assert contagens(banco, "prosp-1") == [(0, 0)]
    # O que foi gravado não muda.
    assert banco.servico.obter(WS_A, "q-1") == gravada
    assert banco.contar("qualification") == 1


@pytest.mark.parametrize("mudar", [_ativar_icp_novo, _ativar_politica_nova])
def test_issue_319_requalificar_com_a_versao_nova_cria_outra_linha(banco, mudar):
    entrada = banco.entrada()
    antiga = banco.qualificar(entrada).qualificacao
    mudar(banco)
    nova = banco.qualificar(entrada)
    assert nova.criada
    assert vigente(banco) == nova.qualificacao
    assert nova.qualificacao.estado is Estado.ACTIONABLE
    assert banco.servico.historico(WS_A, banco.alvo(), OFERTA) == (
        antiga,
        nova.qualificacao,
    )


def test_issue_319_gravar_uma_versao_sem_ativar_nao_deixa_stale(banco):
    banco.qualificar()
    banco.servico.gravar_icp(icp(versao=2))
    banco.servico.gravar_politica(politica(versao=2))
    assert vigente(banco).estado is Estado.ACTIONABLE


def test_issue_319_voltar_a_politica_antiga_tira_o_stale(banco):
    banco.qualificar()
    _ativar_politica_nova(banco)
    assert vigente(banco).estado is Estado.STALE
    banco.servico.ativar_politica(WS_A, "politica-1", 1, autor="Pessoa")
    assert vigente(banco).estado is Estado.ACTIONABLE


def test_issue_319_relogio_atrasado_nao_impede_a_leitura(banco):
    gravada = banco.qualificar().qualificacao
    banco.agora -= timedelta(days=1)
    assert vigente(banco) == gravada


def test_issue_319_referencia_que_sumiu_deixa_stale(banco):
    banco.qualificar()
    sem_nada = HistoricoDeQualificacoes(
        banco.arm.qualificacoes, lambda _ws, _citadas: (), agora=lambda: banco.agora
    )
    velha = sem_nada.vigente(WS_A, banco.alvo(), OFERTA)
    assert velha is not None
    assert velha.motivos_de_stale == (MotivoDeStale.REFERENCIA_MUDOU,)


# ------------------------------------------------------------------ contagem para a meta
def test_issue_319_a_mesma_unidade_em_duas_execucoes_conta_uma_vez(banco):
    assert contagens(banco, "prosp-1") == [(0, 0)]
    assert banco.qualificar(run="run-1").criada
    assert not banco.qualificar(run="run-2").criada
    assert banco.contar("qualification_execucao") == 2
    assert contagens(banco, "prosp-1") == [(1, 1)]


def test_issue_319_duas_prospeccoes_com_a_mesma_entrada_contam_a_unidade(banco):
    assert banco.qualificar(run="run-1").criada
    assert not banco.qualificar(run="run-3").criada
    assert banco.contar("qualification") == 1
    assert contagens(banco, "prosp-1", "prosp-2") == [(1, 1), (1, 1)]


def test_issue_319_unidade_e_alvo_e_lead_e_alvo_com_oferta(banco):
    banco.qualificar()
    banco.qualificar(banco.entrada(oferta="oferta-2"))
    assert contagens(banco, "prosp-1") == [(1, 2)]
    banco.qualificar(banco.entrada(alvo=VIZINHA))
    assert contagens(banco, "prosp-1") == [(2, 3)]
    # A que não está acionável não conta, e a que não é desta prospecção também não.
    banco.qualificar(banco.entrada(alvo=VIZINHA, oferta="oferta-2", contato=None))
    banco.qualificar(banco.entrada(alvo=VIZINHA, oferta="oferta-3"), "run-3")
    banco.qualificar(banco.entrada(alvo=VIZINHA, oferta="oferta-4"), "avulsa")
    assert contagens(banco, "prosp-1", "prosp-2") == [(2, 3), (1, 1)]


def test_issue_319_a_contagem_usa_a_vigente_de_outra_prospeccao(banco):
    """A prospecção 1 não segue contando um Lead que a 2 já viu sem contato."""
    banco.qualificar(run="run-1")
    banco.qualificar(banco.entrada(contato=None), run="run-3")
    assert contagens(banco, "prosp-1", "prosp-2") == [(0, 0), (0, 0)]
    (lida,) = banco.servico.vigentes_da_prospeccao(WS_A, "prosp-1")
    assert (lida.qualification_id, lida.estado) == ("q-2", Estado.PENDING)


def test_issue_319_prospeccao_ausente_e_recusada_e_vazia_conta_zero(banco):
    assert banco.servico.contar_acionaveis(WS_A, "prosp-vazia") == Acionaveis(0, 0)
    with pytest.raises(ReferenciaInexistente):
        banco.servico.contar_acionaveis(WS_A, "prosp-ausente")


# ------------------------------------------------------------------ isolamento
def test_issue_319_um_workspace_nao_enxerga_o_outro(banco):
    banco.qualificar()
    b = banco.servico
    assert b.obter(WS_B, "q-1") is None
    assert b.historico(WS_B, banco.alvo(WS_A), OFERTA) == ()
    assert b.vigente(WS_B, banco.alvo(WS_A), OFERTA) is None
    assert contagens(banco, "prosp-1", ws=WS_B) == [(0, 0)]
    _ativar_politica_nova(banco)
    assert b.politica_ativa(WS_B) == politica(WS_B)
    # Par oposto: cada Workspace lê o que gravou, com a política dele.
    banco.qualificar(banco.entrada(WS_B))
    assert (ids(banco), ids(banco, WS_B)) == (["q-1"], ["q-2"])
    assert vigente(banco, WS_B).estado is Estado.ACTIONABLE
    assert contagens(banco, "prosp-1", ws=WS_B) == [(1, 1)]


def test_issue_319_icp_e_politica_de_outro_workspace_sao_recusados(banco):
    entrada = banco.entrada()
    for do_icp, da_politica in ((icp(WS_B), politica()), (icp(), politica(WS_B))):
        recusa(
            CodigoDeRecusa.WORKSPACE_DIVERGENTE,
            lambda i=do_icp, p=da_politica: banco.servico.qualificar(
                entrada, i, p, valida_ate=VENCE, investigation_run_id="run-1"
            ),
        )
    assert banco.contar("qualification") == 0


# ------------------------------------------------------------------ recusas sem gravar
def _contagem_das_tabelas(b: Banco) -> dict[str, int]:
    return {t: b.contar(t) for t in TABELAS}


def test_issue_319_referencia_que_nao_existe_e_recusada_sem_gravar(banco):
    antes = _contagem_das_tabelas(banco)
    ausente = Alvo("company", "empresa-ausente")
    claim = Referencia(TipoDeReferencia.CLAIM, "claim-ausente", sha("x"))
    evidencia = Referencia(TipoDeReferencia.EVIDENCE, "ev-ausente", sha("x"))
    da_vizinha = banco.claim(WS_A, VIZINHA, "agenda")
    do_b = replace(claim, id=f"{banco.alvo(WS_B).id}-agenda")
    casos = [
        (banco.entrada(contato=Dado(OFERTA, True, (r,))), "run-1")
        for r in (claim, evidencia, da_vizinha, do_b)
    ]
    casos += [
        (replace(banco.entrada(), alvo=ausente), "run-1"),
        (replace(banco.entrada(), alvo=banco.alvo(WS_B)), "run-1"),
        (banco.entrada(), "run-ausente"),
    ]
    for entrada, run in casos:
        with pytest.raises(ReferenciaInexistente):
            banco.qualificar(entrada, run)
        assert _contagem_das_tabelas(banco) == antes
    # Par oposto: a mesma entrada, com o que existe.
    assert banco.qualificar(banco.entrada()).criada


@pytest.mark.parametrize("marca", ["v1", "a" * 63, "A" * 64, "a" * 64 + "\n"])
def test_issue_319_marca_que_nao_e_sha256_e_recusada_sem_gravar(banco, marca):
    ref = Referencia(TipoDeReferencia.CLAIM, f"{banco.alvo().id}-email", marca)
    entrada = banco.entrada(contato=Dado(OFERTA, True, (ref,)))
    mensagem = recusa(CodigoDeRecusa.MARCA_INVALIDA, lambda: banco.qualificar(entrada))
    assert marca not in mensagem
    assert banco.contar("gate_result") == 0


@pytest.mark.parametrize(
    "valida_ate",
    [None, INICIO - UM_MICROSSEGUNDO, datetime(2026, 2, 1)],
    ids=["ausente", "anterior", "sem-fuso"],
)
def test_issue_319_validade_ausente_ou_invalida_e_recusada_sem_gravar(
    banco, valida_ate
):
    recusa(
        CodigoDeRecusa.DATA_INVALIDA,
        lambda: banco.qualificar(valida_ate=valida_ate),
    )
    assert banco.contar("qualification") == 0
    # Par oposto: validade igual ao instante da gravação.
    assert banco.qualificar(valida_ate=INICIO).criada


def test_issue_319_chaves_invalidas_sao_recusadas(banco):
    s, alvo = banco.servico, banco.alvo()
    for chamada in (
        lambda: s.obter(WS_A, ""),
        lambda: s.obter(WS_A, "\ud800"),
        lambda: s.vigente(WS_A, alvo, " "),
        lambda: s.vigente(WS_A, None, OFERTA),
        lambda: s.historico(WS_A, Alvo("pessoa", "p"), OFERTA),
        lambda: s.historico(WS_A, Alvo("company", "\ud800"), OFERTA),
        lambda: s.contar_acionaveis(WS_A, None),
        lambda: banco.qualificar(run=""),
    ):
        recusa(CodigoDeRecusa.ENTRADA_INVALIDA, chamada)
    for chamada in (s.obter, s.contar_acionaveis):
        with pytest.raises(IdentidadeInvalida):
            chamada("ws inválido", "q-1")
    for gravar, versao in ((s.gravar_icp, icp), (s.gravar_politica, politica)):
        with pytest.raises(IdentidadeInvalida):
            gravar(versao("ws inválido"))
    recusa(CodigoDeRecusa.ICP_INVALIDO, lambda: s.gravar_icp(politica()))
    recusa(CodigoDeRecusa.POLITICA_INVALIDA, lambda: s.gravar_politica(icp()))


def test_issue_319_o_que_nao_cabe_no_banco_e_recusado_sem_gravar(banco):
    s, antes = banco.servico, _contagem_das_tabelas(banco)
    solto = "\ud800"
    claim = Referencia(TipoDeReferencia.CLAIM, solto, sha("x"))
    for chamada in (
        lambda: s.gravar_icp(icp(versao=2**63)),
        lambda: s.gravar_icp(replace(icp(versao=2), icp_id=solto)),
        lambda: s.gravar_icp(replace(icp(versao=2), opcionais=(solto,))),
        lambda: s.gravar_politica(politica(versao=2**63)),
        lambda: s.gravar_politica(replace(politica(versao=2), policy_id=solto)),
        lambda: banco.qualificar(banco.entrada(oferta=solto)),
        lambda: banco.qualificar(replace(banco.entrada(), alvo=Alvo("company", solto))),
        lambda: banco.qualificar(banco.entrada(contato=Dado(OFERTA, True, (claim,)))),
    ):
        recusa(CodigoDeRecusa.ENTRADA_INVALIDA, chamada)
    assert _contagem_das_tabelas(banco) == antes
    # Par oposto: a maior versão que cabe.
    assert s.gravar_icp(icp(versao=2**63 - 1))


# ------------------------------------------------------------------ concorrência e falha no meio
def _em_duas_threads(banco: Banco, tarefa) -> list[object]:
    """Roda `tarefa(outro_banco)` em duas conexões ao mesmo tempo."""
    barreira = threading.Barrier(2)
    saidas: list[object] = []

    def rodar(prefixo: str) -> None:
        outro = Banco(banco.pasta, prefixo)
        try:
            barreira.wait(timeout=30)
            saidas.append(tarefa(outro))
        finally:
            outro.arm.fechar()

    linhas = [threading.Thread(target=rodar, args=(p,)) for p in ("x", "y")]
    for t in linhas:
        t.start()
    for t in linhas:
        t.join(timeout=60)
    assert len(saidas) == 2
    return saidas


def test_issue_319_duas_conexoes_com_a_mesma_entrada_deixam_uma_linha(banco):
    entrada = banco.entrada()

    def tarefa(outro: Banco):
        registro = outro.qualificar(entrada)
        return registro.criada, registro.qualificacao.qualification_id

    saidas = _em_duas_threads(banco, tarefa)
    assert sorted(criada for criada, _ in saidas) == [False, True]
    assert len({i for _, i in saidas}) == 1
    assert banco.contar("qualification") == banco.contar("qualification_vigencia") == 1
    assert banco.contar("gate_result") == 8


def test_issue_319_duas_conexoes_ativam_a_mesma_versao_uma_vez(banco):
    banco.servico.gravar_politica(politica(versao=2))
    saidas = _em_duas_threads(
        banco,
        lambda b: b.servico.ativar_politica(WS_A, "politica-1", 2, autor="Pessoa"),
    )
    assert saidas[0] == saidas[1]
    assert len(banco.servico.ativacoes_da_politica(WS_A)) == 2


@pytest.mark.parametrize(
    "tabela",
    [
        "gate_result",
        "gate_result_claim",
        "gate_result_evidencia",
        "qualification",
        "qualification_vigencia",
        "qualification_execucao",
    ],
)
def test_issue_319_falha_no_meio_da_gravacao_nao_deixa_parte(banco, tabela):
    banco.qualificar()
    antes = _contagem_das_tabelas(banco)
    # A 1ª linha entra; a falha vem depois dela.
    banco.arm.tx.execute(
        f"CREATE TEMP TRIGGER falha AFTER INSERT ON main.{tabela}"
        " BEGIN SELECT RAISE(ABORT, 'falha simulada'); END"
    )
    nova = banco.entrada(contato=None)
    with pytest.raises(ErroPersistencia):
        banco.qualificar(nova, "run-2")
    assert _contagem_das_tabelas(banco) == antes
    assert vigente(banco).qualification_id == "q-1"
    banco.arm.tx.execute("DROP TRIGGER falha")
    assert banco.qualificar(nova, "run-2").criada


# ------------------------------------------------------------------ linha adulterada
CONTATO = "gate = 'contato'"
OUTRO_SHA = f"'{'b' * 64}'"


@pytest.mark.parametrize(
    ("tabela", "troca", "onde"),
    [
        ("gate_result", "codigo = 'bloqueado'", CONTATO),
        ("gate_result", "resultado = 'segredo'", CONTATO),
        ("gate_result", "resultado = 'falhou', codigo = 'nao_atendido'", CONTATO),
        ("gate_result", None, CONTATO),
        ("gate_result_claim", None, "marca <> ''"),
        ("gate_result_claim", f"marca = {OUTRO_SHA}", "marca <> ''"),
        ("gate_result_evidencia", "evidence_id = 'ev-cadastro'", "marca <> ''"),
        ("qualification", "estado = 'pending'", "estado = 'actionable'"),
        ("qualification", "alvo_id = ' '", "estado = 'actionable'"),
        ("qualification", "oferta_id = 'oferta-2'", "estado = 'actionable'"),
        ("qualification", "valida_ate = 'segredo'", "estado = 'actionable'"),
        (
            "qualification",
            "valida_ate = '2027-01-01T00:00:00+00:00'",
            "estado = 'actionable'",
        ),
        ("qualification", "criada_em = '2026-01-01T00:00:00'", "estado = 'actionable'"),
        ("qualification", f"chave_da_entrada = {OUTRO_SHA}", "estado = 'actionable'"),
        ("qualification", "policy_versao = 9", "estado = 'actionable'"),
        ("icp", "opcionais = '[]'", "workspace_id = 'ws-a'"),
        ("icp", "opcionais = 'segredo'", "workspace_id = 'ws-a'"),
        ("qualification_policy", "limiar_de_fit = 1", "workspace_id = 'ws-a'"),
        ("qualification_policy", "limiar_de_fit = 0", "workspace_id = 'ws-a'"),
    ],
)
def test_issue_319_linha_adulterada_e_recusada_na_leitura(banco, tabela, troca, onde):
    banco.qualificar()
    assert banco.servico.obter(WS_A, "q-1") is not None
    adulterar(banco.pasta, tabela, troca, onde)
    mensagem = recusa(
        CodigoDeRecusa.LINHA_ADULTERADA, lambda: banco.servico.obter(WS_A, "q-1")
    )
    assert "segredo" not in mensagem


def test_issue_319_estado_que_os_gates_nao_dao_e_recusado_com_a_impressao_refeita(
    banco,
):
    banco.qualificar(banco.entrada(contato=None))
    linhas = banco.arm.qualificacoes.obter_qualificacao(WS_A, "q-1")
    assert linhas is not None
    linhas["qualification"][0]["estado"] = "actionable"
    refeita = servico._impressao(linhas, icp(), politica())
    adulterar(
        banco.pasta,
        "qualification",
        f"estado = 'actionable', conteudo_sha256 = '{refeita}'",
    )
    recusa(CodigoDeRecusa.LINHA_ADULTERADA, lambda: banco.servico.obter(WS_A, "q-1"))
    recusa(
        CodigoDeRecusa.LINHA_ADULTERADA,
        lambda: banco.servico.contar_acionaveis(WS_A, "prosp-1"),
    )


def test_issue_319_linha_com_alvo_nulo_e_recusada_na_leitura(banco, monkeypatch):
    """O NOT NULL da 0013 não deixa o nulo no arquivo; a leitura recusa mesmo que ele chegue."""
    banco.qualificar()
    porta = banco.arm.qualificacoes
    linhas = porta.obter_qualificacao(WS_A, "q-1")
    assert linhas is not None
    linhas["qualification"][0]["alvo_id"] = None
    linhas["qualification"][0]["conteudo_sha256"] = servico._impressao(
        linhas, icp(), politica()
    )
    monkeypatch.setattr(porta, "obter_qualificacao", lambda *_: linhas)
    recusa(CodigoDeRecusa.LINHA_ADULTERADA, lambda: banco.servico.obter(WS_A, "q-1"))


def test_issue_319_linha_levada_para_outro_workspace_e_recusada(banco):
    """Tudo o que ela cita existe com o mesmo id no Workspace B; só o dono é outro."""
    banco.qualificar(banco.entrada(alvo=VIZINHA))
    for tabela in (
        "gate_result",
        "gate_result_claim",
        "gate_result_evidencia",
        "qualification",
    ):
        adulterar(banco.pasta, tabela, f"workspace_id = '{WS_B}'")
    assert banco.servico.obter(WS_A, "q-1") is None
    recusa(CodigoDeRecusa.LINHA_ADULTERADA, lambda: banco.servico.obter(WS_B, "q-1"))


@pytest.mark.parametrize("troca", ["em = 'segredo'", "versao = 9", None])
def test_issue_319_ativacao_adulterada_impede_a_leitura_vigente(banco, troca):
    banco.qualificar()
    adulterar(banco.pasta, "icp_ativacao", troca)
    recusa(CodigoDeRecusa.LINHA_ADULTERADA, lambda: vigente(banco))
    # A leitura sem validade não depende da ativação.
    assert banco.servico.obter(WS_A, "q-1") is not None


def test_issue_319_vigencia_que_aponta_para_linha_ausente_e_recusada(banco):
    banco.qualificar()
    lido = banco.arm.qualificacoes
    banco.servico._arm = type(
        "SemLinhas",
        (),
        {
            "listar_qualificacoes": lido.listar_qualificacoes,
            "obter_qualificacao": lambda *_: None,
        },
    )()
    recusa(CodigoDeRecusa.LINHA_ADULTERADA, lambda: ids(banco))
