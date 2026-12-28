"""Montagem dos oito gates (#428). Todos os dados são inventados para o teste."""

import hashlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from catalogo_sintetico import cnpj_sintetico

from raio_x.empresas import Alvo
from raio_x.erros import MARCADOR_DE_CONTATO_APAGADO
from raio_x.evidencias.tipos import (
    Claim,
    Dimensao,
    EstadoClaim,
    Evidence,
    EvidenceRef,
    EvidenciaDoClaim,
    Metodo,
    Natureza,
    SituacaoPorPolitica,
    TipoEvidencia,
    Veredito,
)
from raio_x.execucao.gates import (
    PROVEDORES_PUBLICOS,
    CodigoDaMontagem,
    ConfirmacaoDoSite,
    DadosDaMontagem,
    MontagemRecusada,
    montar,
)
from raio_x.frescor import PoliticaFrescor
from raio_x.listas import Bloqueio, ListaRecusada, MotivoDoBloqueio, TipoDeBloqueio
from raio_x.oportunidades import EstadoDaOportunidade, FitDaOferta, Oportunidade
from raio_x.oportunidades.entrada import marca_do_claim
from raio_x.oportunidades.regras import ContraindicacaoSustentada, Sinal
from raio_x.qualificacao import (
    Gate,
    Icp,
    QualificationPolicy,
    Referencia,
    Resultado,
    TipoDeReferencia,
    qualificar,
)
from raio_x.rubricas import TipoDeNegocio

WS = "ws-428"
ALVO = Alvo("establishment", "unidade-428")
OFERTA = "oferta-428"
CNPJ = cnpj_sintetico(428)
OUTRO_CNPJ = cnpj_sintetico(429)
EM = datetime(2026, 12, 15, tzinfo=UTC)
CHAVE = b"k" * 32
FRESCOR = PoliticaFrescor("teste", {"evidencia_de_fit": 30}, {"site": 30}, 30)
SITE = "example.com.br"
TELEFONE = "(11) 5555-0101"
OUTRO_TELEFONE = "(11) 5555-0102"
EMAIL = f"contato@{SITE}"


def evidencia(eid, *, trecho="trecho", dias=1, restrita=False, ws=WS):
    return Evidence(
        ws,
        eid,
        "snapshot",
        None,
        f"https://{SITE}/",
        (EM - timedelta(days=dias)).isoformat(),
        TipoEvidencia.OBSERVADO,
        None if restrita else trecho,
        hashlib.sha256(trecho.encode()).hexdigest(),
        restrita,
        EM.isoformat(),
    )


def claim(
    campo,
    valor,
    *,
    cid=None,
    estado=EstadoClaim.OBSERVADO,
    vigente=None,
    vence=10,
    natureza=Natureza.FATO,
    ws=WS,
    alvo=ALVO,
):
    cid = cid or f"{campo}-{valor}"
    apoio = EvidenciaDoClaim(
        EvidenceRef(
            ws,
            cid,
            f"ev-{cid}",
            Veredito.SUSTENTA,
            Metodo.CAMPO,
            valor,
            None,
            EM.isoformat(),
        ),
        evidencia(f"ev-{cid}", trecho=valor, ws=ws),
    )
    return SituacaoPorPolitica(
        Claim(ws, cid, alvo, campo, valor, next(iter(Dimensao)), natureza, "2026"),
        estado,
        valor if vigente is None else vigente,
        (apoio,),
        None,
        None if vence is None else EM + timedelta(days=vence),
        "politica",
    )


def dados(*claims, do_site=None, **sobre):
    ids = {s.claim.claim_id for s in claims} if do_site is None else do_site
    base = dict(
        workspace_id=WS,
        alvo=ALVO,
        oferta_id=OFERTA,
        cnpj=CNPJ,
        company_id="empresa-428",
        dominio_do_site=SITE,
        oportunidade_vencida=False,
        claims=claims,
        claims_do_site=frozenset(ids),
    )
    return DadosDaMontagem(**{**base, **sobre})


def montada(d, chave=CHAVE, em=EM):
    return montar(d, chave_de_marca=chave, politica=FRESCOR, em=em)


def gates(d):
    """O resultado de cada gate segundo o motor, com um ICP que tem os critérios do dado."""
    feito = montada(d)
    icp = d.icp or Icp(WS, "icp", 1, ("uf:um_de:SP",))
    qualificacao = qualificar(
        feito.entrada,
        icp,
        QualificationPolicy(WS, "politica", 1, 7),
        qualification_id="q",
        em=EM,
        valida_ate=feito.valida_ate,
    )
    return {g.gate: g for g in qualificacao.gates}


def resultado(d, gate):
    return gates(d)[gate].resultado


def bloqueio(tipo, valor, ws=WS):
    return Bloqueio(ws, f"b-{tipo}", tipo, valor, next(iter(MotivoDoBloqueio)), EM)


def oportunidade(situacao, estado=EstadoDaOportunidade.FUNDAMENTADA, **sobre):
    sinal = Sinal(
        situacao.claim.claim_id,
        tuple(e.ref.evidence_id for e in situacao.evidencias),
        marca_do_claim(situacao),
    )
    contra = estado is EstadoDaOportunidade.CONTRAINDICADA
    base = dict(
        workspace_id=WS,
        oportunidade_id="op",
        alvo=ALVO,
        oferta_id=OFERTA,
        fit_estado="avaliado",
        fit_nota=7,
        estado=estado,
        motivos=(),
        sinais=() if contra else (sinal,),
        hipotese=None,
        condicoes=(),
        contraindicacoes=(
            (ContraindicacaoSustentada("não atende", (sinal,)),) if contra else ()
        ),
        pergunta=None,
        lacunas=(),
        versao_regras="1",
        chave_de_entrada="chave",
        criada_em=EM.isoformat(),
    )
    return Oportunidade(**{**base, **sobre})


def fit(nota, **sobre):
    return FitDaOferta(WS, ALVO, OFERTA, "avaliado", nota, **sobre)


# identidade


def test_identidade_passa_com_o_cnpj_mostrado_pelo_site():
    situacao = claim("cnpj", CNPJ)
    gate = gates(dados(situacao))[Gate.IDENTIDADE]
    assert gate.resultado is Resultado.PASSOU
    marca = situacao.evidencias[0].evidencia.trecho_sha256
    assert gate.referencias == (
        Referencia(TipoDeReferencia.EVIDENCE, f"ev-cnpj-{CNPJ}", marca),
    )


def test_identidade_falha_quando_a_pessoa_corrigiu_o_cnpj():
    d = dados(claim("cnpj", CNPJ, vigente=OUTRO_CNPJ))
    assert resultado(d, Gate.IDENTIDADE) is Resultado.FALHOU


@pytest.mark.parametrize(
    "d",
    [
        pytest.param(dados(claim("cnpj", OUTRO_CNPJ)), id="outro_cnpj"),
        pytest.param(dados(), id="site_sem_cnpj"),
        pytest.param(dados(claim("cnpj", CNPJ), do_site=()), id="so_no_cadastro"),
        pytest.param(dados(claim("cnpj", CNPJ, vence=-1)), id="vencido"),
        pytest.param(dados(claim("cnpj", CNPJ), cnpj=None), id="alvo_sem_cnpj"),
        pytest.param(dados(claim("cnpj", CNPJ), cnpj="123"), id="cnpj_invalido"),
        pytest.param(
            dados(replace(claim("cnpj", CNPJ), evidencias=())), id="sem_apoio"
        ),
    ],
)
def test_identidade_desconhecida(d):
    assert resultado(d, Gate.IDENTIDADE) is Resultado.DESCONHECIDO


def test_identidade_de_company_sem_raiz_e_desconhecida():
    alvo = Alvo("company", "empresa-428")
    d = dados(claim("cnpj", CNPJ, alvo=alvo), alvo=alvo)
    assert resultado(d, Gate.IDENTIDADE) is Resultado.DESCONHECIDO


# cadastro_ativo


@pytest.mark.parametrize(
    ("claims", "esperado"),
    [
        ((claim("situacao_cadastral", "ativa"),), Resultado.PASSOU),
        ((claim("situacao_cadastral", "baixada"),), Resultado.FALHOU),
        ((), Resultado.DESCONHECIDO),
        ((claim("situacao_cadastral", "ativa", vence=-1),), Resultado.DESCONHECIDO),
        (
            (claim("situacao_cadastral", "ativa", estado=EstadoClaim.CONFLITANTE),),
            Resultado.DESCONHECIDO,
        ),
        (
            (
                claim("situacao_cadastral", "ativa"),
                claim("situacao_cadastral", "baixada"),
            ),
            Resultado.DESCONHECIDO,
        ),
        (
            (claim("situacao_cadastral", "ativa", natureza=Natureza.HIPOTESE),),
            Resultado.DESCONHECIDO,
        ),
    ],
)
def test_cadastro_ativo(claims, esperado):
    assert resultado(dados(*claims), Gate.CADASTRO_ATIVO) is esperado


# icp


def com_icp(*claims, obrigatorios=("uf:um_de:SP",), impeditivos=(), **sobre):
    icp = Icp(WS, "icp", 1, obrigatorios, impeditivos)
    return dados(*claims, icp=icp, **sobre)


@pytest.mark.parametrize(
    ("d", "esperado"),
    [
        (com_icp(claim("uf", "SP")), Resultado.PASSOU),
        (com_icp(claim("uf", "MG")), Resultado.FALHOU),
        (com_icp(), Resultado.DESCONHECIDO),
        (com_icp(claim("uf", "SP", estado=EstadoClaim.ESTIMADO)), "desconhecido"),
        (com_icp(claim("uf", "SP"), obrigatorios=("uf:igual:SP",)), "desconhecido"),
        (
            com_icp(claim("uf", "SP"), impeditivos=("perfil_social:presente",)),
            Resultado.DESCONHECIDO,
        ),
        (
            com_icp(
                claim("uf", "SP"),
                claim("perfil_social", "perfil"),
                impeditivos=("perfil_social:presente",),
            ),
            Resultado.FALHOU,
        ),
    ],
)
def test_icp(d, esperado):
    assert resultado(d, Gate.ICP) == esperado


def test_sem_icp_ativo_o_gate_fica_sem_dado():
    assert montada(dados(claim("uf", "SP"))).entrada.icp is None


def test_campo_em_conflito_fica_sem_avaliacao():
    d = com_icp(claim("uf", "SP"), claim("uf", "MG", estado=EstadoClaim.CONFLITANTE))
    assert resultado(d, Gate.ICP) is Resultado.DESCONHECIDO


@pytest.mark.parametrize(
    ("criterio", "tipo", "esperado"),
    [
        ("tipo_negocio:um_de:ecommerce", TipoDeNegocio.ECOMMERCE, True),
        ("tipo_negocio:um_de:ecommerce", None, None),
        ("tipo_negocio:presente", TipoDeNegocio.ECOMMERCE, None),
    ],
)
def test_criterio_de_tipo_de_negocio_nao_tem_referencia(criterio, tipo, esperado):
    d = com_icp(obrigatorios=(criterio,), tipo_negocio=tipo)
    (avaliado,) = montada(d).entrada.icp.criterios
    assert (avaliado.atendido, avaliado.referencias) == (esperado, ())
    # Sem Claim para citar, o motor não deixa o gate passar.
    assert resultado(d, Gate.ICP) is Resultado.DESCONHECIDO


# fit


def com_fit(nota, *evidencias, **sobre):
    return dados(
        fit=fit(nota),
        evidencias_do_fit=evidencias or (evidencia("fit-1"),),
        **sobre,
    )


@pytest.mark.parametrize(
    ("d", "esperado"),
    [
        (com_fit(7), Resultado.PASSOU),
        (com_fit(3), Resultado.FALHOU),
        (com_fit(0), Resultado.FALHOU),
        (com_fit(None), Resultado.DESCONHECIDO),
        (dados(fit=fit(7)), Resultado.DESCONHECIDO),
        (dados(), Resultado.DESCONHECIDO),
        (com_fit(7, evidencia("fit-1", dias=31)), Resultado.DESCONHECIDO),
        (com_fit(7, evidencia("fit-1", restrita=True)), Resultado.DESCONHECIDO),
    ],
)
def test_fit(d, esperado):
    assert resultado(d, Gate.FIT) is esperado


# oportunidade e abordagem


SINAL = claim("atendimento", "atende equipes")


def com_analise(estado=EstadoDaOportunidade.FUNDAMENTADA, atual=SINAL, **sobre):
    base = dict(oportunidade=oportunidade(SINAL, estado), oferta_do_briefing=OFERTA)
    return dados(atual, **{**base, **sobre})


@pytest.mark.parametrize(
    ("d", "da_oportunidade", "da_abordagem"),
    [
        (com_analise(), "passou", "passou"),
        (com_analise(EstadoDaOportunidade.CONTRAINDICADA), "falhou", "passou"),
        (com_analise(EstadoDaOportunidade.PENDENTE), "desconhecido", "passou"),
        (com_analise(oferta_do_briefing=None), "passou", "desconhecido"),
        (com_analise(oportunidade=None), "desconhecido", "desconhecido"),
        (com_analise(oportunidade_vencida=True), "desconhecido", "desconhecido"),
        (
            com_analise(atual=replace(SINAL, valor_vigente="outro texto")),
            "desconhecido",
            "desconhecido",
        ),
        (
            com_analise(atual=replace(SINAL, vence_em=EM - timedelta(1))),
            "desconhecido",
            "desconhecido",
        ),
    ],
)
def test_oportunidade_e_abordagem(d, da_oportunidade, da_abordagem):
    feitos = gates(d)
    assert feitos[Gate.OPORTUNIDADE].resultado == da_oportunidade
    assert feitos[Gate.ABORDAGEM].resultado == da_abordagem


# contato


@pytest.mark.parametrize(
    "d",
    [
        dados(claim("telefone", TELEFONE)),
        dados(claim("email", EMAIL)),
        dados(claim("email", f"contato@vendas.{SITE}")),
        dados(claim("email", f"contato@{sorted(PROVEDORES_PUBLICOS)[0]}")),
    ],
    ids=["telefone", "email_do_site", "subdominio_do_site", "provedor_publico"],
)
def test_contato_passa(d):
    assert resultado(d, Gate.CONTATO) is Resultado.PASSOU


@pytest.mark.parametrize(
    "d",
    [
        dados(claim("email", "contato@example-agencia.com.br")),
        dados(claim("email", EMAIL), dominio_do_site=None),
        dados(claim("email", "sem-arroba")),
        dados(claim("telefone", "12")),
        dados(claim("telefone", TELEFONE), do_site=()),
        dados(claim("telefone", TELEFONE, estado=EstadoClaim.DESATUALIZADO)),
        dados(),
    ],
    ids=[
        "email_da_agencia",
        "site_desconhecido",
        "email_ilegivel",
        "telefone_ilegivel",
        "fora_do_site",
        "desatualizado",
        "sem_contato",
    ],
)
def test_contato_desconhecido(d):
    assert resultado(d, Gate.CONTATO) is Resultado.DESCONHECIDO


def marca_do_contato(valor, chave=CHAVE):
    d = dados(claim("telefone", TELEFONE, cid="tel", vigente=valor))
    (referencia,) = montada(d, chave).entrada.contato.referencias
    return referencia.marca


def test_marca_de_contato_depende_da_chave_e_do_valor():
    assert marca_do_contato(TELEFONE) == marca_do_contato(TELEFONE)
    assert marca_do_contato(TELEFONE) != marca_do_contato(TELEFONE, b"z" * 32)
    assert marca_do_contato(TELEFONE) != marca_do_contato(OUTRO_TELEFONE)


def test_reler_o_mesmo_valor_nao_muda_a_marca_de_um_claim():
    antes = claim("situacao_cadastral", "ativa", cid="c")
    relido = replace(antes, evidencias=(), vence_em=EM + timedelta(20))
    marcas = {
        montada(dados(s)).entrada.cadastro_ativo.referencias[0].marca
        for s in (antes, relido)
    }
    assert len(marcas) == 1


@pytest.mark.parametrize("chave", [None, b"", b"curta", "k" * 32])
def test_sem_chave_nada_e_montado_e_o_erro_nao_traz_o_valor(chave):
    with pytest.raises(MontagemRecusada) as erro:
        montada(dados(claim("telefone", TELEFONE)), chave)
    assert erro.value.codigo is CodigoDaMontagem.SEM_CHAVE_DE_MARCA
    assert str(erro.value) == "sem_chave_de_marca"


def test_dados_nao_mostram_contato_nem_cnpj_no_repr():
    texto = repr(dados(claim("telefone", TELEFONE)))
    assert TELEFONE not in texto and CNPJ not in texto


# bloqueios


def com_bloqueios(*bloqueios, claims=(), **sobre):
    return dados(*claims, bloqueios=bloqueios, **sobre)


@pytest.mark.parametrize(
    "d",
    [
        com_bloqueios(
            bloqueio(TipoDeBloqueio.TELEFONE, "+551155550101"),
            claims=(
                claim("telefone", TELEFONE),
                claim("telefone", OUTRO_TELEFONE),
            ),
        ),
        com_bloqueios(
            bloqueio(TipoDeBloqueio.EMAIL, EMAIL),
            claims=(claim("email", EMAIL, estado=EstadoClaim.DESATUALIZADO),),
        ),
        com_bloqueios(
            bloqueio(TipoDeBloqueio.TELEFONE, "+551155550101"),
            claims=(claim("telefone", TELEFONE, vigente=OUTRO_TELEFONE),),
        ),
        com_bloqueios(
            bloqueio(TipoDeBloqueio.TELEFONE, "+551155550101"),
            claims=(
                claim("telefone", "12"),
                claim("telefone", TELEFONE),
            ),
        ),
        com_bloqueios(bloqueio(TipoDeBloqueio.DOMINIO, SITE)),
    ],
    ids=["um_de_dois", "contato_antigo", "corrigido", "junto_de_ilegivel", "dominio"],
)
def test_qualquer_contato_bloqueado_bloqueia(d):
    assert resultado(d, Gate.BLOQUEIOS) is Resultado.BLOQUEADO


@pytest.mark.parametrize(
    ("d", "esperado"),
    [
        (com_bloqueios(), Resultado.PASSOU),
        (com_bloqueios(claims=(claim("telefone", TELEFONE),)), Resultado.PASSOU),
        (com_bloqueios(claims=(claim("uf", "SP"),)), Resultado.PASSOU),
        (com_bloqueios(claims=(claim("telefone", "12"),)), Resultado.DESCONHECIDO),
        (com_bloqueios(dominio_do_site="???"), Resultado.DESCONHECIDO),
        (com_bloqueios(dominio_do_site=None), Resultado.DESCONHECIDO),
        (com_bloqueios(dominio_do_site=None, sem_site=True), Resultado.PASSOU),
        (dados(bloqueios=None), Resultado.DESCONHECIDO),
    ],
)
def test_bloqueios(d, esperado):
    assert resultado(d, Gate.BLOQUEIOS) is esperado


def test_477_marcador_de_contato_apagado_nao_trava_o_gate_de_bloqueios():
    """Depois de desfazer, o marcador que sobra não é um contato ilegível."""
    d = com_bloqueios(
        claims=(
            claim("telefone", MARCADOR_DE_CONTATO_APAGADO, cid="apagado"),
            claim("telefone", OUTRO_TELEFONE, cid="novo"),
        )
    )
    assert resultado(d, Gate.BLOQUEIOS) is Resultado.PASSOU


# validade


def test_valida_ate_e_o_menor_vencimento_das_referencias():
    d = dados(
        claim("situacao_cadastral", "ativa", vence=10),
        claim("telefone", TELEFONE, vence=5),
        fit=fit(7),
        evidencias_do_fit=(evidencia("fit-1", dias=22),),
    )
    assert montada(d).valida_ate == EM + timedelta(5)
    sem_contato = replace(d, claims=d.claims[:1])
    assert montada(sem_contato).valida_ate == EM + timedelta(8)


def test_no_limite_do_vencimento_a_referencia_ainda_vale():
    d = dados(claim("telefone", TELEFONE, vence=0))
    assert montada(d).valida_ate == EM
    assert resultado(d, Gate.CONTATO) is Resultado.PASSOU


def test_sem_referencia_nao_ha_validade():
    assert montada(dados()).valida_ate is None


def test_claim_repetido_conta_uma_vez():
    situacao = claim("telefone", TELEFONE)
    d = dados(situacao, situacao)
    assert resultado(d, Gate.CONTATO) is Resultado.PASSOU


# erros de domínio

OUTRO_ALVO = Alvo("establishment", "outra")


@pytest.mark.parametrize(
    ("sobre", "codigo"),
    [
        ({"claims": (claim("uf", "SP", ws="outro"),)}, "workspace_divergente"),
        ({"claims": (claim("uf", "SP", alvo=OUTRO_ALVO),)}, "alvo_divergente"),
        ({"icp": Icp("outro", "icp", 1, ("uf:presente",))}, "workspace_divergente"),
        ({"fit": replace(fit(7), workspace_id="outro")}, "workspace_divergente"),
        ({"fit": replace(fit(7), alvo=OUTRO_ALVO)}, "alvo_divergente"),
        ({"fit": replace(fit(7), oferta_id="outra")}, "oferta_divergente"),
        (
            {"oportunidade": oportunidade(SINAL, alvo=OUTRO_ALVO)},
            "alvo_divergente",
        ),
        (
            {"evidencias_do_fit": (evidencia("fit-1", ws="outro"),)},
            "workspace_divergente",
        ),
        (
            {"claims": (claim("uf", "SP", cid="c"), claim("uf", "MG", cid="c"))},
            "entrada_invalida",
        ),
    ],
)
def test_dado_de_outro_dono_e_erro(sobre, codigo):
    with pytest.raises(MontagemRecusada) as erro:
        montada(dados(**sobre) if "claims" not in sobre else replace(dados(), **sobre))
    assert erro.value.codigo == codigo


def test_bloqueio_de_outro_workspace_e_erro():
    d = com_bloqueios(bloqueio(TipoDeBloqueio.EMAIL, EMAIL, ws="outro"))
    with pytest.raises(ListaRecusada):
        montada(d)


@pytest.mark.parametrize("em", [None, datetime(2026, 12, 15)])
def test_instante_sem_fuso_e_recusado(em):
    with pytest.raises(MontagemRecusada) as erro:
        montada(dados(), em=em)
    assert erro.value.codigo is CodigoDaMontagem.ENTRADA_INVALIDA


# ressalvas da parte A (#327): nada passa por esquecimento


@pytest.mark.parametrize(
    ("informado", "esperado"),
    [
        ({}, "desconhecido"),
        ({"oportunidade_vencida": None}, "desconhecido"),
        ({"oportunidade_vencida": True}, "desconhecido"),
        ({"oportunidade_vencida": False}, "passou"),
    ],
)
def test_sem_conferir_o_vencimento_a_oportunidade_fica_desconhecida(
    informado, esperado
):
    d = DadosDaMontagem(
        workspace_id=WS,
        alvo=ALVO,
        oferta_id=OFERTA,
        claims=(SINAL,),
        oportunidade=oportunidade(SINAL),
        oferta_do_briefing=OFERTA,
        **informado,
    )
    assert resultado(d, Gate.OPORTUNIDADE) == esperado
    assert resultado(d, Gate.ABORDAGEM) == esperado


def test_briefing_de_outra_oferta_e_erro():
    with pytest.raises(MontagemRecusada) as erro:
        montada(com_analise(oferta_do_briefing="outra"))
    assert erro.value.codigo is CodigoDaMontagem.OFERTA_DIVERGENTE


@pytest.mark.parametrize(
    ("bloqueios", "esperado"),
    [
        ((), Resultado.PASSOU),
        (
            (bloqueio(TipoDeBloqueio.COMPANY, "empresa-428"),),
            Resultado.DESCONHECIDO,
        ),
        ((bloqueio(TipoDeBloqueio.EMAIL, EMAIL),), Resultado.BLOQUEADO),
        (
            (
                bloqueio(TipoDeBloqueio.COMPANY, "empresa-428"),
                bloqueio(TipoDeBloqueio.EMAIL, EMAIL),
            ),
            Resultado.BLOQUEADO,
        ),
    ],
    ids=["sem_bloqueio", "so_de_empresa", "contato", "empresa_e_contato"],
)
def test_unidade_sem_company_com_lista_de_bloqueios(bloqueios, esperado):
    d = com_bloqueios(*bloqueios, claims=(claim("email", EMAIL),), company_id=None)
    assert resultado(d, Gate.BLOQUEIOS) is esperado


def test_marca_de_email_depende_da_chave():
    def marca(chave):
        d = dados(claim("email", EMAIL, cid="mail"))
        (referencia,) = montada(d, chave).entrada.contato.referencias
        return referencia.marca

    assert marca(CHAVE) != marca(b"z" * 32)


def test_bloqueio_pelo_valor_corrigido_por_uma_pessoa():
    d = com_bloqueios(
        bloqueio(TipoDeBloqueio.TELEFONE, "+551155550102"),
        claims=(claim("telefone", TELEFONE, vigente=OUTRO_TELEFONE),),
    )
    assert resultado(d, Gate.BLOQUEIOS) is Resultado.BLOQUEADO


def test_evidence_de_um_claim_em_outro_workspace_e_erro():
    situacao = claim("uf", "SP")
    apoio = situacao.evidencias[0]
    alheio = replace(apoio, evidencia=replace(apoio.evidencia, workspace_id="outro"))
    with pytest.raises(MontagemRecusada) as erro:
        montada(dados(replace(situacao, evidencias=(alheio,))))
    assert erro.value.codigo is CodigoDaMontagem.WORKSPACE_DIVERGENTE


@pytest.mark.parametrize(
    ("outro", "esperado"),
    [((), "passou"), ((EstadoClaim.CONFLITANTE,), "desconhecido")],
    ids=["so_observado", "com_conflito"],
)
def test_cadastro_em_conflito_com_outro_claim_observado(outro, esperado):
    claims = [claim("situacao_cadastral", "ativa", cid="a")]
    claims += [claim("situacao_cadastral", "baixada", cid="b", estado=e) for e in outro]
    assert resultado(dados(*claims), Gate.CADASTRO_ATIVO) == esperado


def test_a_identidade_cita_a_evidence_mais_recente():
    situacao = claim("cnpj", CNPJ, cid="c")
    apoio = situacao.evidencias[0]

    def outro(eid, dias):
        return replace(
            apoio,
            ref=replace(apoio.ref, evidence_id=eid),
            evidencia=evidencia(eid, trecho=CNPJ, dias=dias),
        )

    # A ordem de entrada e a dos ids não decidem: só a data da coleta.
    apoios = (outro("z-antiga", 9), outro("a-recente", 1), outro("m-meio", 5))
    (referencia,) = montada(
        dados(replace(situacao, evidencias=apoios))
    ).entrada.identidade.referencias
    assert referencia.id == "a-recente"


@pytest.mark.parametrize("campo", ["confirmacao", "correcao"])
def test_confirmacao_ou_correcao_de_outro_workspace_recusa_a_montagem(campo):
    trecho = evidencia("ev-alheia", ws="outro-workspace")
    valor = (
        trecho
        if campo == "correcao"
        else ConfirmacaoDoSite(trecho, "b" * 64, EM + timedelta(days=1))
    )
    with pytest.raises(MontagemRecusada) as erro:
        montada(dados(**{campo: valor}))
    assert erro.value.codigo is CodigoDaMontagem.WORKSPACE_DIVERGENTE
