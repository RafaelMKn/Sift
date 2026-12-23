"""Campos com vários valores não geram conflito (#264), na memória e no SQLite.

A lista esperada é escrita aqui, e não lida do código: tirar ou acrescentar um campo exige mudar
o teste junto. Só dados sintéticos (L-001).
"""

from itertools import permutations

import evidencias_sqlite_suporte as suporte
import pytest
from evidencias_sinteticas import (
    ALVO,
    PRAZO,
    TEL_1,
    TEL_2,
    TRECHO_TEL_1,
    TRECHO_TEL_2,
    URL,
    WS_A,
)

from raio_x.evidencias import (
    CAMPOS_MULTIVALORADOS,
    VERSAO_CAMPOS_MULTIVALORADOS,
    EstadoClaim,
    Veredito,
)

from raio_x.rubricas import rubrica_padrao

pytestmark = pytest.mark.contrato

MULTIVALORADOS = (
    "canal_de_atendimento",
    "cliente_citado",
    "email",
    "meio_de_pagamento",
    "perfil_social",
    "planos_publicados",
    "telefone",
)
VALOR_UNICO = "razao_social"
PARECIDOS = (
    "telefones",
    "telefone_principal",
    "teléfone",
    "tele fone",
    "cliente citado",
    "perfil-social",
    "meio_de_pagamento_preferido",
    "campo_desconhecido",
)
VALORES = (TEL_1, TEL_2)
TRECHOS = (TRECHO_TEL_1, TRECHO_TEL_2)


def _observacoes(campo):
    """Para cada valor, uma observação livre (`obs-N`) e uma de fonte restrita (`obs-rN`)."""
    return tuple(
        (f"obs-{marca}{n}", snapshot, campo, valor)
        for marca, snapshot in (("", "snap-1"), ("r", "snap-restrito"))
        for n, valor in enumerate(VALORES, 1)
    )


@pytest.fixture(params=["memoria", "sqlite"])
def montar(request, tmp_path, monkeypatch):
    abertos = []

    def _montar(campo):
        monkeypatch.setattr(suporte, "OBSERVACOES", _observacoes(campo))
        backend = suporte.abrir_backend(request.param, tmp_path)
        abertos.append(backend)
        return suporte.servico_sobre(backend.armazenamento, backend.observacoes)

    yield _montar
    for backend in abertos:
        backend.fechar()


def _claim(servico, campo, n):
    return servico.registrar_claim(
        WS_A,
        alvo=ALVO,
        campo=campo,
        valor=VALORES[n - 1],
        dimensao="comercial",
        natureza="fato",
    ).entidade.claim_id


def _evidencia(servico, n, *, observacao=True, restrita=False, tipo="observado"):
    marca = "r" if restrita else ""
    return servico.registrar_evidencia(
        WS_A,
        snapshot_id="snap-restrito" if restrita else "snap-1",
        trecho=TRECHOS[n - 1],
        url_origem=URL,
        tipo=tipo,
        observation_id=f"obs-{marca}{n}" if observacao else None,
    ).entidade.evidence_id


def _par(servico, campo, **evidencia):
    """Dois Claims irmãos, com valores distintos, cada um sustentado pela sua Evidence."""
    claims = [_claim(servico, campo, n) for n in (1, 2)]
    for n, claim in enumerate(claims, 1):
        servico.vincular(WS_A, claim, _evidencia(servico, n, **evidencia))
    return claims


def _estados(servico, claims):
    return [servico.situacao(WS_A, c, prazo=PRAZO).estado for c in claims]


def test_issue_264_conjunto_fechado_e_versionado():
    assert VERSAO_CAMPOS_MULTIVALORADOS == "2"
    assert frozenset(MULTIVALORADOS) == CAMPOS_MULTIVALORADOS
    assert VALOR_UNICO not in CAMPOS_MULTIVALORADOS


@pytest.mark.parametrize("observacao", [True, False], ids=["campo", "trecho"])
@pytest.mark.parametrize("campo", MULTIVALORADOS)
def test_issue_264_valores_distintos_coexistem(montar, campo, observacao):
    servico, _ = montar(campo)
    claims = _par(servico, campo, observacao=observacao)
    assert _estados(servico, claims) == [EstadoClaim.OBSERVADO] * 2


@pytest.mark.parametrize("observacao", [True, False], ids=["campo", "trecho"])
def test_issue_264_campo_de_valor_unico_continua_conflitante(montar, observacao):
    servico, _ = montar(VALOR_UNICO)
    claims = _par(servico, VALOR_UNICO, observacao=observacao)
    assert _estados(servico, claims) == [EstadoClaim.CONFLITANTE] * 2


@pytest.mark.parametrize("campo", MULTIVALORADOS)
def test_issue_264_evidencia_divergente_continua_sem_sustentar(montar, campo):
    servico, _ = montar(campo)
    claim = _claim(servico, campo, 1)
    servico.vincular(WS_A, claim, _evidencia(servico, 2))
    assert _estados(servico, [claim]) == [EstadoClaim.DESCONHECIDO]
    # Junto de uma que sustenta, a divergente não vira conflito e segue sem apoiar o Claim.
    servico.vincular(WS_A, claim, _evidencia(servico, 1))
    situacao = servico.situacao(WS_A, claim, prazo=PRAZO)
    assert situacao.estado is EstadoClaim.OBSERVADO
    assert [e.ref.relevancia for e in situacao.evidencias] == [
        Veredito.NAO_SUSTENTA,
        Veredito.SUSTENTA,
    ]


@pytest.mark.parametrize("campo", MULTIVALORADOS)
def test_issue_264_so_fonte_restrita_fica_restrito(montar, campo):
    servico, _ = montar(campo)
    claims = _par(servico, campo, restrita=True)
    assert _estados(servico, claims) == [EstadoClaim.RESTRITO] * 2


@pytest.mark.parametrize("campo", MULTIVALORADOS)
def test_issue_264_vencido_fica_desatualizado_so_depois_do_prazo(montar, campo):
    servico, relogio = montar(campo)
    claims = _par(servico, campo)
    suporte.depois(relogio, seconds=PRAZO.total_seconds())
    assert _estados(servico, claims) == [EstadoClaim.OBSERVADO] * 2
    suporte.depois(relogio, seconds=1)
    assert _estados(servico, claims) == [EstadoClaim.DESATUALIZADO] * 2


@pytest.mark.parametrize("campo", MULTIVALORADOS)
def test_issue_264_so_estimado_fica_estimado(montar, campo):
    servico, _ = montar(campo)
    claims = _par(servico, campo, tipo="estimado")
    assert _estados(servico, claims) == [EstadoClaim.ESTIMADO] * 2


@pytest.mark.parametrize(
    "campo",
    [
        "TELEFONE",
        "  Telefone  ",
        "Perfil_Social",
        "\tCLIENTE_CITADO\n",
        "ｔｅｌｅｆｏｎｅ",  # largura total: o NFKC reduz ao nome do conjunto
    ],
)
def test_issue_264_nome_normalizado_entra_no_conjunto(montar, campo):
    servico, _ = montar(campo)
    claims = _par(servico, campo)
    assert _estados(servico, claims) == [EstadoClaim.OBSERVADO] * 2


@pytest.mark.parametrize("campo", PARECIDOS)
def test_issue_264_nome_parecido_fora_do_conjunto_conflita(montar, campo):
    servico, _ = montar(campo)
    claims = _par(servico, campo)
    assert _estados(servico, claims) == [EstadoClaim.CONFLITANTE] * 2


# Cada vínculo é (Claim, Evidence): os dois que sustentam e os dois que divergem.
VINCULOS = ((1, 1), (2, 2), (1, 2), (2, 1))


@pytest.mark.parametrize("ordem", list(permutations(VINCULOS)), ids=str)
@pytest.mark.parametrize(
    ("campo", "esperado"),
    [("telefone", EstadoClaim.OBSERVADO), (VALOR_UNICO, EstadoClaim.CONFLITANTE)],
)
def test_issue_264_resultado_nao_depende_da_ordem_de_gravacao(
    montar, campo, esperado, ordem
):
    servico, _ = montar(campo)
    claims, evidencias = {}, {}
    for claim, evidence in ordem:  # a criação segue a mesma ordem
        if claim not in claims:
            claims[claim] = _claim(servico, campo, claim)
        if evidence not in evidencias:
            evidencias[evidence] = _evidencia(servico, evidence)
        servico.vincular(WS_A, claims[claim], evidencias[evidence])
    assert _estados(servico, claims.values()) == [esperado] * 2


# Decisão escrita em docs/engenharia/evidencias.md; campo novo na rubrica precisa de uma.
VALOR_UNICO_NA_RUBRICA = (
    "agendamento_online",
    "central_de_ajuda",
    "cnpj",
    "descricao_institucional",
    "documentacao_do_produto",
    "endereco",
    "faixa_de_funcionarios_declarada",
    "formulario_de_contato",
    "horario",
    "plataforma_de_loja",
    "politica_de_devolucao",
    "politica_de_trocas",
    "porte_rfb",
    "prazo_de_resposta_declarado",
    "quantidade_de_unidades_declarada",
    "razao_social",
    "responsavel_tecnico",
    "site_oficial",
    "situacao_cadastral",
)


def test_issue_283_todo_campo_da_rubrica_tem_decisao_sobre_varios_valores():
    da_rubrica = {c for g in rubrica_padrao().grupos for e in g.eixos for c in e.campos}
    assert da_rubrica >= CAMPOS_MULTIVALORADOS
    assert da_rubrica - CAMPOS_MULTIVALORADOS == set(VALOR_UNICO_NA_RUBRICA)
