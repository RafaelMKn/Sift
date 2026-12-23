"""Critérios de aceite do motor de cobertura (#252)."""

import json
from dataclasses import asdict, replace
from itertools import permutations, product
from typing import Any

import pytest
from rubricas_sinteticas import (
    ALVO,
    FIXTURES,
    eixo,
    grupo,
    situacao,
    vinculo,
)

from raio_x.empresas import Alvo
from raio_x.evidencias import EstadoClaim, Natureza, Veredito
from raio_x.rubricas import (
    EntradaInvalida,
    MisturaDeAlvo,
    MisturaDeWorkspace,
    MotivoSemCobertura,
    SituacaoDoEixo,
    TipoDeNegocio,
    avaliar_cobertura,
    rubrica_padrao,
)

PROIBIDAS = ("nota", "nivel", "percentual", "score", "potencial", "pontuacao")


def _numeros_fora_de_cobertura(valor: Any, chave: str = "") -> list[str]:
    """Caminha o resultado serializado; só `cobertura` pode ter número."""
    if isinstance(valor, dict):
        assert not [k for k in valor if any(p in k for p in PROIBIDAS)]
        return [x for k, v in valor.items() for x in _numeros_fora_de_cobertura(v, k)]
    if isinstance(valor, list):
        return [x for v in valor for x in _numeros_fora_de_cobertura(v, chave)]
    numero = isinstance(valor, int | float) and not isinstance(valor, bool)
    return [chave] if numero and chave != "cobertura" else []


@pytest.mark.parametrize("tipo", list(TipoDeNegocio))
def test_sem_claim_o_eixo_e_desconhecido_e_lista_o_que_falta(
    tipo: TipoDeNegocio,
) -> None:
    resultado = avaliar_cobertura(tipo, [])
    regras = {e.nome: e for g in rubrica_padrao().grupos for e in g.eixos}
    for g in resultado.grupos:
        for e in g.eixos:
            if e.situacao is SituacaoDoEixo.NAO_APLICAVEL:
                continue
            assert e.situacao is SituacaoDoEixo.DESCONHECIDO
            assert e.campos_faltantes == regras[e.nome].campos
            assert e.cobertura == (0, len(regras[e.nome].campos))
    assert resultado.evidencias == ()


@pytest.mark.parametrize("campos", [(), ("telefone",)])
def test_resultado_serializado_nao_tem_nota_nivel_percentual_nem_zero_solto(
    campos: tuple[str, ...],
) -> None:
    resultado = avaliar_cobertura("outro", [situacao(c) for c in campos])
    serializado = json.loads(json.dumps(asdict(resultado)))
    assert _numeros_fora_de_cobertura(serializado) == []


@pytest.mark.parametrize(("estado", "natureza"), list(product(EstadoClaim, Natureza)))
def test_matriz_estado_por_natureza(estado: EstadoClaim, natureza: Natureza) -> None:
    resultado = avaliar_cobertura("outro", [situacao("telefone", estado, natureza)])
    canais = eixo(resultado, "canais_de_contato")
    (claim,) = canais.claims
    usavel = estado in (EstadoClaim.OBSERVADO, EstadoClaim.ESTIMADO)
    cobre = usavel and natureza is not Natureza.HIPOTESE
    if cobre:
        motivo = None
    elif usavel:
        motivo = MotivoSemCobertura.HIPOTESE
    else:
        motivo = MotivoSemCobertura(estado.value)
    assert (claim.cobre, claim.motivo, claim.estado, claim.natureza) == (
        cobre,
        motivo,
        estado,
        natureza,
    )
    assert canais.campos_cobertos == (("telefone",) if cobre else ())
    assert canais.cobertura == (int(cobre), 2)
    estimado = cobre and estado is EstadoClaim.ESTIMADO
    terceiro = cobre and natureza is Natureza.RELATO_DE_TERCEIRO
    assert canais.campos_estimados == (("telefone",) if estimado else ())
    assert canais.campos_de_terceiro == (("telefone",) if terceiro else ())
    assert canais.evidencias == (("ev-claim-telefone",) if cobre else ())


def test_fato_observado_tira_a_marca_de_estimado_e_de_terceiro() -> None:
    fraco = situacao(
        "telefone",
        EstadoClaim.ESTIMADO,
        Natureza.RELATO_DE_TERCEIRO,
        claim_id="c1",
    )
    canais = eixo(
        avaliar_cobertura("outro", [fraco, situacao("telefone", claim_id="c2")]),
        "canais_de_contato",
    )
    assert canais.campos_estimados == canais.campos_de_terceiro == ()


def test_campo_em_conflito_nao_e_coberto_por_claim_irmao() -> None:
    entrada = [
        situacao("telefone", claim_id="c1"),
        situacao("Telefone", EstadoClaim.CONFLITANTE, claim_id="c2"),
    ]
    canais = eixo(avaliar_cobertura("outro", entrada), "canais_de_contato")
    assert canais.campos_cobertos == ()
    assert [c.motivo for c in canais.claims] == [MotivoSemCobertura.CONFLITANTE] * 2


def test_eixo_nao_aplicavel_fica_fora_e_aplicavel_sem_claim_fica_no_denominador() -> (
    None
):
    saas = avaliar_cobertura("saas", [])
    clinica = avaliar_cobertura("clinica", [])
    fora = eixo(saas, "agendamento")
    dentro = eixo(clinica, "agendamento")
    assert (fora.situacao, fora.cobertura, fora.campos_faltantes) == (
        SituacaoDoEixo.NAO_APLICAVEL,
        None,
        (),
    )
    assert (dentro.situacao, dentro.cobertura) == (SituacaoDoEixo.DESCONHECIDO, (0, 1))
    assert grupo(saas, "maturidade_atendimento").cobertura == (0, 3)
    assert grupo(clinica, "maturidade_atendimento").cobertura == (0, 2)


def test_grupo_conta_so_eixo_totalmente_coberto() -> None:
    parcial = avaliar_cobertura("outro", [situacao("telefone")])
    assert eixo(parcial, "canais_de_contato").situacao is SituacaoDoEixo.PARCIAL
    assert grupo(parcial, "cadastro_canais").cobertura == (0, 3)
    completo = avaliar_cobertura("outro", [situacao("telefone"), situacao("email")])
    assert eixo(completo, "canais_de_contato").situacao is SituacaoDoEixo.COBERTO
    assert grupo(completo, "cadastro_canais").cobertura == (1, 3)


def test_grupo_sem_eixo_aplicavel_tem_cobertura_none() -> None:
    padrao = rubrica_padrao()
    so_clinica = tuple(
        replace(e, tipos_negocio=(TipoDeNegocio.CLINICA,))
        for e in padrao.grupos[3].eixos
    )
    grupos = (
        *padrao.grupos[:3],
        replace(padrao.grupos[3], eixos=so_clinica),
        padrao.grupos[4],
    )
    rubrica = replace(padrao, grupos=grupos)
    assert grupo(avaliar_cobertura("saas", [], rubrica), "porte").cobertura is None


@pytest.mark.parametrize(
    ("campo", "coberto", "vazio"),
    [
        ("porte_rfb", "porte_cadastral", "porte_estimado"),
        ("faixa_de_funcionarios_declarada", "porte_estimado", "porte_cadastral"),
        ("quantidade_de_unidades_declarada", "porte_estimado", "porte_cadastral"),
    ],
)
def test_portes_nao_se_preenchem(campo: str, coberto: str, vazio: str) -> None:
    resultado = avaliar_cobertura("outro", [situacao(campo)])
    assert eixo(resultado, coberto).campos_cobertos == (campo,)
    assert eixo(resultado, vazio).situacao is SituacaoDoEixo.DESCONHECIDO


@pytest.mark.parametrize(
    ("campo", "natureza"),
    list(product(("faturamento", "equipe", "sla", "aparencia_do_site"), Natureza)),
)
def test_faturamento_equipe_e_sla_nao_preenchem_porte_nem_atendimento(
    campo: str, natureza: Natureza
) -> None:
    resultado = avaliar_cobertura("saas", [situacao(campo, natureza=natureza)])
    assert resultado == avaliar_cobertura("saas", [])


def test_hipotese_nao_preenche_porte_estimado() -> None:
    palpite = situacao("faixa_de_funcionarios_declarada", natureza=Natureza.HIPOTESE)
    porte = eixo(avaliar_cobertura("saas", [palpite]), "porte_estimado")
    assert porte.situacao is SituacaoDoEixo.DESCONHECIDO


APLICABILIDADE = {
    "clinica": ({"responsavel_tecnico", "agendamento"}, {"loja_virtual"}),
    "ecommerce": ({"trocas_e_devolucoes", "loja_virtual"}, {"agendamento"}),
    "saas": ({"produto_digital", "central_de_ajuda"}, {"endereco_fisico"}),
    "b2b_servicos": ({"clientes_ou_casos", "prazo_de_resposta"}, {"produto_digital"}),
}


@pytest.mark.parametrize("tipo", sorted(FIXTURES))
def test_fixtures_por_tipo_de_negocio(tipo: str) -> None:
    resultado = avaliar_cobertura(tipo, [situacao(c) for c in FIXTURES[tipo]])
    aplica, nao_aplica = APLICABILIDADE[tipo]
    for nome in aplica:
        assert eixo(resultado, nome).situacao is not SituacaoDoEixo.NAO_APLICAVEL
    for nome in nao_aplica:
        assert eixo(resultado, nome).situacao is SituacaoDoEixo.NAO_APLICAVEL
    cobertos = {c for g in resultado.grupos for e in g.eixos for c in e.campos_cobertos}
    assert cobertos == set(FIXTURES[tipo])


def _outro_workspace_na_evidencia() -> Any:
    base = situacao("email", claim_id="c2")
    return replace(base, evidencias=(vinculo("c2", "ev-x", "ws-segredo"),))


@pytest.mark.parametrize(
    ("intruso", "erro", "valor"),
    [
        (
            situacao("email", ws="ws-segredo"),
            MisturaDeWorkspace,
            "ws-segredo",
        ),
        (
            situacao("email", alvo=Alvo("company", "alvo-segredo")),
            MisturaDeAlvo,
            "alvo-segredo",
        ),
        (
            situacao("email", alvo=Alvo("establishment", ALVO.id)),
            MisturaDeAlvo,
            ALVO.id,
        ),
        (_outro_workspace_na_evidencia(), MisturaDeWorkspace, "ws-segredo"),
    ],
)
def test_mistura_e_recusada_inteira_sem_eco(
    intruso: Any, erro: type[Exception], valor: str
) -> None:
    for entrada in permutations([situacao("telefone"), intruso]):
        with pytest.raises(erro) as recusa:
            avaliar_cobertura("outro", entrada)
        assert valor not in str(recusa.value)


def _invalidas() -> dict[str, Any]:
    base = situacao("telefone")
    outro_claim = replace(base, evidencias=(vinculo("segredo", "ev-1"),))
    return {
        "item_de_outro_tipo": ["segredo"],
        "estado_como_texto": [replace(base, estado="observado")],
        "natureza_como_texto": [
            replace(base, claim=replace(base.claim, natureza="fato"))
        ],
        "evidencias_em_lista": [replace(base, evidencias=list(base.evidencias))],
        "evidencia_de_outro_tipo": [replace(base, evidencias=("segredo",))],
        "evidencia_de_outro_claim": [outro_claim],
        "observado_sem_evidencia": [situacao("telefone", evidencias=())],
        "observado_so_com_divergente": [
            replace(
                base,
                evidencias=(
                    vinculo("claim-telefone", "ev-1", relevancia=Veredito.NAO_SUSTENTA),
                ),
            )
        ],
        "claim_divergente": [base, situacao("telefone", EstadoClaim.RESTRITO)],
    }


@pytest.mark.parametrize("caso", sorted(_invalidas()))
def test_entrada_invalida_e_recusada_sem_eco(caso: str) -> None:
    with pytest.raises(EntradaInvalida) as recusa:
        avaliar_cobertura("outro", _invalidas()[caso])
    assert "segredo" not in str(recusa.value)


@pytest.mark.parametrize("tipo", ["segredo", "", None, 1, "Clinica"])
def test_tipo_de_negocio_desconhecido_e_recusado(tipo: Any) -> None:
    with pytest.raises(EntradaInvalida, match="Tipo de negócio desconhecido"):
        avaliar_cobertura(tipo, [])


@pytest.mark.parametrize("entrada", [None, 1])
def test_entrada_que_nao_e_sequencia_e_recusada(entrada: Any) -> None:
    with pytest.raises(EntradaInvalida, match="sequência"):
        avaliar_cobertura("outro", entrada)


def test_rubrica_que_nao_e_rubrica_e_recusada() -> None:
    with pytest.raises(EntradaInvalida):
        avaliar_cobertura("outro", [], {"versao": "1"})  # type: ignore[arg-type]


def test_permutacao_e_repeticao_nao_mudam_a_saida() -> None:
    entrada = [
        situacao("telefone", claim_id="c2", evidencias=("ev-b", "ev-a")),
        situacao("telefone", claim_id="c1", evidencias=("ev-a",)),
        situacao("email", claim_id="c3", evidencias=("ev-a",)),
    ]
    esperado = avaliar_cobertura("outro", entrada)
    assert esperado.versao_rubrica == rubrica_padrao().versao
    for ordem in permutations(entrada):
        assert avaliar_cobertura("outro", iter([*ordem, *ordem])) == esperado
    invertida = replace(entrada[0], evidencias=entrada[0].evidencias[::-1])
    assert avaliar_cobertura("outro", [invertida, *entrada]) == esperado


def test_evidencia_comum_a_varios_eixos_conta_uma_vez() -> None:
    entrada = [
        situacao(c, evidencias=("ev-comum",))
        for c in ("telefone", "email", "site_oficial")
    ]
    resultado = avaliar_cobertura("outro", entrada)
    assert eixo(resultado, "canais_de_contato").evidencias == ("ev-comum",)
    assert eixo(resultado, "site_proprio").evidencias == ("ev-comum",)
    assert resultado.evidencias == ("ev-comum",)


def _em_outro_workspace(lado: str, ws: Any = "ws-segredo") -> Any:
    """Claim no Workspace certo, com o outro só no EvidenceRef ou só na Evidence."""
    base = situacao("email", claim_id="c2")
    (vinc,) = base.evidencias
    trocado = replace(getattr(vinc, lado), workspace_id=ws)
    return replace(base, evidencias=(replace(vinc, **{lado: trocado}),))


@pytest.mark.parametrize("lado", ["ref", "evidencia"])
def test_issue_265_workspace_trocado_so_de_um_lado_e_recusado(lado: str) -> None:
    for entrada in permutations([situacao("telefone"), _em_outro_workspace(lado)]):
        with pytest.raises(MisturaDeWorkspace) as recusa:
            avaliar_cobertura("outro", entrada)
        assert "segredo" not in str(recusa.value)


@pytest.mark.parametrize("lado", ["ref", "evidencia"])
@pytest.mark.parametrize("ws", [None, 1, ["segredo"]])
def test_issue_265_workspace_que_nao_e_texto_e_item_invalido(
    lado: str, ws: Any
) -> None:
    with pytest.raises(EntradaInvalida, match="fora do contrato") as recusa:
        avaliar_cobertura("outro", [_em_outro_workspace(lado, ws)])
    assert not isinstance(recusa.value, MisturaDeWorkspace)


def test_issue_265_evidencia_repetida_ou_unica_e_o_mesmo_claim() -> None:
    unica = situacao("telefone", evidencias=("ev-a", "ev-b"))
    a, b = unica.evidencias
    repetida = replace(unica, evidencias=(b, a, b, a))
    esperado = avaliar_cobertura("outro", [unica])
    for entrada in permutations([unica, repetida]):
        assert avaliar_cobertura("outro", entrada) == esperado
    assert avaliar_cobertura("outro", [repetida]) == esperado


def _com_outro_trecho(vinc: Any) -> Any:
    return replace(vinc, evidencia=replace(vinc.evidencia, trecho="outro trecho"))


def test_issue_265_mesmo_evidence_id_em_outra_ordem_e_o_mesmo_claim() -> None:
    base = situacao("telefone", evidencias=("ev-a",))
    (a,) = base.evidencias
    outro = _com_outro_trecho(a)
    entrada = [
        replace(base, evidencias=(a, outro)),
        replace(base, evidencias=(outro, a, outro)),
    ]
    assert avaliar_cobertura("outro", entrada) == avaliar_cobertura("outro", [base])


@pytest.mark.parametrize("caso", ["evidencia_a_mais", "outro_trecho"])
def test_issue_265_conteudo_diferente_continua_recusado(caso: str) -> None:
    unica = situacao("telefone", evidencias=("ev-a",))
    (a,) = unica.evidencias
    extra = (
        vinculo("claim-telefone", "ev-b")
        if caso == "evidencia_a_mais"
        else _com_outro_trecho(a)
    )
    diferente = replace(unica, evidencias=(a, a, extra))
    for entrada in permutations([unica, diferente]):
        with pytest.raises(EntradaInvalida, match="conteúdos diferentes"):
            avaliar_cobertura("outro", entrada)


@pytest.mark.parametrize("mistura", ["ref", "evidencia", "claim"])
@pytest.mark.parametrize("invalido", sorted(set(_invalidas()) - {"claim_divergente"}))
def test_issue_265_item_invalido_com_mistura_da_o_mesmo_erro(
    invalido: str, mistura: str
) -> None:
    intruso = (
        situacao("email", claim_id="c2", ws="ws-segredo")
        if mistura == "claim"
        else _em_outro_workspace(mistura)
    )
    itens = [situacao("site_oficial"), intruso, *_invalidas()[invalido]]
    for entrada in permutations(itens):
        with pytest.raises(EntradaInvalida) as recusa:
            avaliar_cobertura("outro", entrada)
        assert type(recusa.value) is EntradaInvalida
        assert "segredo" not in str(recusa.value)


@pytest.mark.parametrize(
    "alvo",
    [
        Alvo("company", ["segredo"]),  # type: ignore[arg-type]
        Alvo("company", {"segredo": 1}),  # type: ignore[arg-type]
        Alvo("company", None),  # type: ignore[arg-type]
        Alvo("company", 7),  # type: ignore[arg-type]
        Alvo("company", ""),
        Alvo("company", "   "),
        Alvo("segredo", "empresa-sintetica"),
        Alvo(["segredo"], "empresa-sintetica"),  # type: ignore[arg-type]
    ],
)
def test_issue_265_alvo_fora_do_contrato_e_recusado_sem_eco(alvo: Alvo) -> None:
    with pytest.raises(EntradaInvalida, match="alvo fora do contrato") as recusa:
        avaliar_cobertura("outro", [situacao("telefone", alvo=alvo)])
    assert "segredo" not in str(recusa.value)
    assert recusa.value.__suppress_context__


# ---------------------------------------------------------- ressalvas do laudo do PR #277


@pytest.mark.parametrize("troca", ["trecho_depois", "relevancia"])
def test_issue_283_retirada_de_repetidos_nao_compara_so_o_evidence_id(
    troca: str,
) -> None:
    unica = situacao("telefone", evidencias=("ev-a",))
    (a,) = unica.evidencias
    outra = (
        replace(a, evidencia=replace(a.evidencia, trecho="zzz"))
        if troca == "trecho_depois"
        else vinculo("claim-telefone", "ev-a", relevancia=Veredito.NAO_SUSTENTA)
    )
    diferente = replace(unica, evidencias=(a, outra))
    with pytest.raises(EntradaInvalida, match="conteúdos diferentes"):
        avaliar_cobertura("outro", [unica, diferente])


def test_issue_283_um_claim_com_os_dois_lados_em_outro_workspace() -> None:
    base = situacao("telefone", claim_id="c1")
    errado = replace(base, evidencias=(vinculo("c1", "ev-1", "ws-segredo"),))
    with pytest.raises(MisturaDeWorkspace):
        avaliar_cobertura("outro", [errado])


@pytest.mark.parametrize("ws", [None, 1, ["segredo"]])
def test_issue_283_workspace_do_claim_fora_do_contrato(ws: Any) -> None:
    base = situacao("telefone")
    invalida = replace(base, claim=replace(base.claim, workspace_id=ws))
    with pytest.raises(EntradaInvalida, match="fora do contrato|não é uma"):
        avaliar_cobertura("outro", [invalida])


def _divergentes() -> list[Any]:
    base = situacao("telefone", claim_id="c1")
    return [base, replace(base, estado=EstadoClaim.ESTIMADO)]


@pytest.mark.parametrize(
    ("itens", "erro"),
    [
        (
            [
                situacao("email", claim_id="c2", ws="ws-outro"),
                situacao("email", claim_id="c3", alvo=Alvo("company", "outra")),
                *_divergentes(),
            ],
            MisturaDeWorkspace,
        ),
        (
            [
                situacao("email", claim_id="c3", alvo=Alvo("company", "outra")),
                *_divergentes(),
            ],
            MisturaDeAlvo,
        ),
        (_divergentes(), EntradaInvalida),
    ],
    ids=["workspace", "alvo", "conteudo"],
)
def test_issue_283_precedencia_dos_erros(
    itens: list[Any], erro: type[Exception]
) -> None:
    for entrada in permutations(itens):
        with pytest.raises(EntradaInvalida) as recusa:
            avaliar_cobertura("outro", entrada)
        assert type(recusa.value) is erro


def test_issue_283_tipo_de_negocio_vem_antes_da_entrada() -> None:
    with pytest.raises(EntradaInvalida, match="Tipo de negócio"):
        avaliar_cobertura("segredo", ["segredo"])


def test_issue_283_metodo_como_texto_e_como_enum_no_mesmo_claim() -> None:
    unica = situacao("telefone", evidencias=("ev-a",))
    (a,) = unica.evidencias
    texto = replace(a, ref=replace(a.ref, metodo="campo"))  # type: ignore[arg-type]
    misturada = replace(unica, evidencias=(a, texto))
    assert avaliar_cobertura("outro", [misturada, unica]) == avaliar_cobertura(
        "outro", [unica]
    )
