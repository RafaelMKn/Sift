"""Registro no Snapshot, cobertura e repetição (#283), em memória e no SQLite."""

import logging
from dataclasses import replace

import pytest
from claims_site_sinteticos import (
    ALVO,
    CNPJ_1,
    CNPJ_2,
    EMAIL_1,
    EMAIL_2,
    INICIO,
    RAZAO,
    RESTRITA,
    TEL_1,
    TEL_2,
    URL,
    WS,
    abrir,
    pagina,
)

from raio_x.claims_site import Descarte, MotivoDoDescarte, ResultadoDoRegistro
from raio_x.db.sqlite_exclusao import registrar as registrar_exclusao
from raio_x.empresas import Alvo
from raio_x.erros import ContatoApagado, ReferenciaInexistente
from raio_x.evidencias import (
    ArmazenamentoEmMemoria,
    ConteudoDivergente,
    EstadoClaim,
    EvidenciaInvalida,
    Metodo,
    Veredito,
)
from raio_x.rubricas import SituacaoDoEixo, avaliar_cobertura
from raio_x.site.extracao import extrair
from raio_x.site.texto import ler_pagina

pytestmark = pytest.mark.contrato

COBERTO = SituacaoDoEixo.COBERTO
PARCIAL = SituacaoDoEixo.PARCIAL
DESCONHECIDO = SituacaoDoEixo.DESCONHECIDO
NAO_APLICAVEL = SituacaoDoEixo.NAO_APLICAVEL


def _eixos(tipo, situacoes):
    resultado = avaliar_cobertura(tipo, situacoes)
    return {e.nome: e for g in resultado.grupos for e in g.eixos}


def _estados(banco, resultado, campo):
    return [s.estado for s in banco.situacoes(resultado) if s.claim.campo == campo]


@pytest.mark.parametrize(
    ("tipo", "schema", "endereco"),
    [
        ("clinica", "MedicalClinic", DESCONHECIDO),
        ("ecommerce", "OnlineStore", NAO_APLICAVEL),
        ("saas", "Organization", NAO_APLICAVEL),
        ("b2b_servicos", "ProfessionalService", DESCONHECIDO),
    ],
)
def test_issue_283_cobertura_por_tipo_de_negocio(banco, tipo, schema, endereco):
    resultado = banco.registrar(pagina(tipo=schema))
    assert resultado.descartadas == ()
    eixos = _eixos(tipo, banco.situacoes(resultado))
    esperado = {
        "identificacao_cadastral": PARCIAL,  # falta situacao_cadastral
        "canais_de_contato": COBERTO,
        "endereco_fisico": endereco,
        "apresentacao": DESCONHECIDO,
        "perfis_publicos": COBERTO,
    }
    assert {nome: eixos[nome].situacao for nome in esperado} == esperado
    assert eixos["identificacao_cadastral"].campos_cobertos == ("razao_social", "cnpj")
    cadastro_canais = {
        "identificacao_cadastral",
        "canais_de_contato",
        "perfis_publicos",
    }
    outros = [e for n, e in eixos.items() if n not in cadastro_canais]
    assert all(e.situacao in (DESCONHECIDO, NAO_APLICAVEL) for e in outros)


def test_issue_283_vinculo_usa_a_observacao_do_campo(banco):
    resultado = banco.registrar(pagina())
    for situacao in banco.situacoes(resultado):
        (vinculo,) = situacao.evidencias
        assert (vinculo.ref.relevancia, vinculo.ref.metodo) == (
            Veredito.SUSTENTA,
            Metodo.CAMPO,
        )
        assert vinculo.evidencia.observation_id is not None
        assert vinculo.evidencia.url_origem == URL


def test_issue_283_dois_emails_e_dois_telefones_cobrem_sem_conflito(banco):
    html = pagina(telefones=(TEL_1, TEL_2), emails=(EMAIL_1, EMAIL_2))
    resultado = banco.registrar(html)
    for campo in ("telefone", "email"):
        assert _estados(banco, resultado, campo) == [EstadoClaim.OBSERVADO] * 2
    eixos = _eixos("outro", banco.situacoes(resultado))
    assert eixos["canais_de_contato"].situacao is COBERTO


def test_issue_283_dois_cnpjs_diferentes_continuam_em_conflito(banco):
    resultado = banco.registrar(pagina(cnpjs=(CNPJ_1, CNPJ_2)))
    assert _estados(banco, resultado, "cnpj") == [EstadoClaim.CONFLITANTE] * 2
    eixos = _eixos("outro", banco.situacoes(resultado))
    assert eixos["identificacao_cadastral"].campos_cobertos == ("razao_social",)


def test_issue_283_o_mesmo_cnpj_em_dois_formatos_nao_conflita(banco):
    primeiro = banco.registrar(pagina(cnpjs=(CNPJ_1,)))
    segundo = banco.registrar(pagina(cnpjs=("11222333000181",)))
    assert _estados(banco, segundo, "cnpj") == [EstadoClaim.OBSERVADO]
    antes = {r.claim_id for r in primeiro.registradas}
    assert {r.claim_id for r in segundo.registradas} == antes


def test_issue_283_trecho_ausente_descarta_so_o_campo(banco):
    html = pagina()
    dados = extrair(URL, html)
    (cnpj,) = dados.cnpjs
    fora = replace(cnpj, origem=replace(cnpj.origem, trecho="CNPJ que nao esta la"))
    resultado = banco.registrar(html, dados=replace(dados, cnpjs=(fora,)))
    assert resultado.descartadas == (
        Descarte("cnpj", MotivoDoDescarte.TRECHO_NAO_LITERAL),
    )
    campos = {r.campo for r in resultado.registradas}
    assert campos == {"razao_social", "telefone", "email", "perfil_social"}
    assert banco.contagens() == {
        "observacoes": 4,
        "claims": 4,
        "evidencias": 4,
        "vinculos": 4,
    }
    assert "11222333000181" not in repr(resultado)


@pytest.mark.parametrize(("trecho", "registra"), [("x" * 7, False), ("x" * 8, True)])
def test_issue_283_limite_do_tamanho_do_trecho(banco, trecho, registra):
    resultado = banco.registrar(pagina(razao=trecho))
    assert ("razao_social" in {r.campo for r in resultado.registradas}) is registra
    if not registra:
        assert resultado.descartadas == (
            Descarte("razao_social", MotivoDoDescarte.VALOR_CURTO),
        )


def test_issue_297_oito_caracteres_sem_o_email_nao_sustentam_o_valor(banco):
    trecho = "x" * 8
    html = pagina(extra=f"<p>{'x' * 8}</p>")
    dados = extrair(URL, html)
    (email,) = dados.emails
    curto = replace(email, origem=replace(email.origem, trecho=trecho))
    resultado = banco.registrar(html, dados=replace(dados, emails=(curto,)))
    assert resultado.descartadas == (
        Descarte("email", MotivoDoDescarte.TRECHO_NAO_LITERAL),
    )


def test_issue_297_html_e_markdown_nao_sao_intercambiaveis(banco):
    html = pagina()
    markdown = ler_pagina(URL, html).markdown
    resultado = banco.registrar(
        html, snapshot=banco.snapshot(markdown), dados=extrair(URL, html)
    )
    assert not resultado.registradas
    assert {d.campo for d in resultado.descartadas} == {
        "cnpj",
        "telefone",
        "email",
        "razao_social",
        "perfil_social",
    }
    assert {d.motivo for d in resultado.descartadas} == {
        MotivoDoDescarte.TRECHO_NAO_LITERAL
    }
    assert RAZAO not in markdown
    assert {r.campo for r in banco.registrar(markdown).registradas} == {
        "cnpj",
        "telefone",
        "email",
    }
    assert {r.campo for r in banco.registrar(html).registradas} == {
        "cnpj",
        "telefone",
        "email",
        "razao_social",
        "perfil_social",
    }


def test_issue_283_repetir_o_snapshot_nao_cria_registro_novo(banco):
    html = pagina(telefones=(TEL_1, TEL_2))
    snapshot = banco.snapshot(html)
    primeiro = banco.registrar(html, snapshot=snapshot)
    antes = banco.contagens()
    segundo = banco.registrar(html, snapshot=snapshot)
    assert banco.contagens() == antes
    assert all(r.criada for r in primeiro.registradas)
    assert not any(r.criada for r in segundo.registradas)
    assert segundo.registradas == tuple(
        replace(r, criada=False) for r in primeiro.registradas
    )


class _FalhaUmaVez:
    """Delega ao serviço e falha no primeiro vínculo, como uma queda no meio do efeito."""

    def __init__(self, servico):
        self._servico = servico
        self._falhou = False

    def __getattr__(self, nome):
        return getattr(self._servico, nome)

    def vincular(self, *argumentos):
        if not self._falhou:
            self._falhou = True
            raise RuntimeError("queda simulada")
        return self._servico.vincular(*argumentos)


def test_issue_283_execucao_interrompida_se_completa_na_seguinte(banco):
    html = pagina()
    snapshot = banco.snapshot(html)
    com_falha = _FalhaUmaVez(banco.evidencias)
    with pytest.raises(RuntimeError):
        banco.registrar(html, snapshot=snapshot, evidencias=com_falha)
    resultado = banco.registrar(html, snapshot=snapshot)
    assert banco.contagens() == {
        "observacoes": 5,
        "claims": 5,
        "evidencias": 5,
        "vinculos": 5,
    }
    assert len(resultado.registradas) == 5


def test_issue_283_pagina_sem_campo_resulta_vazio_e_eixos_desconhecidos(banco):
    html = "<html><body><p>Ola, mundo sintetico.</p></body></html>"
    resultado = banco.registrar(html)
    assert resultado == ResultadoDoRegistro()
    eixos = _eixos("clinica", banco.situacoes(resultado))
    assert {e.situacao for e in eixos.values()} <= {DESCONHECIDO, NAO_APLICAVEL}
    assert set(banco.contagens().values()) == {0}


@pytest.mark.parametrize("nome", ["memoria", "sqlite"])
def test_issue_283_fonte_restrita_nao_grava_valor(nome, tmp_path):
    banco = abrir(nome, tmp_path, politica=RESTRITA)
    resultado = banco.registrar(pagina())
    assert resultado.registradas == ()
    assert {d.motivo for d in resultado.descartadas} == {
        MotivoDoDescarte.FONTE_RESTRITA
    }
    assert set(banco.contagens().values()) == {0}
    banco.sqlite.fechar()


@pytest.mark.parametrize(
    ("trocas", "erro"),
    [
        ({"fonte_restrita": lambda _: "nao"}, EvidenciaInvalida),
        ({"ocorrencia": None}, EvidenciaInvalida),
        ({"recurso": None}, EvidenciaInvalida),
    ],
)
def test_issue_283_dependencia_invalida_nao_grava(banco, trocas, erro):
    with pytest.raises(erro):
        banco.registrar(pagina(), **trocas)
    assert set(banco.contagens().values()) == {0}


@pytest.mark.parametrize("tipo", ["company", "establishment"])
def test_issue_283_alvo_inexistente_nao_grava(banco, tipo):
    with pytest.raises(ReferenciaInexistente):
        banco.registrar(pagina(), alvo=Alvo(tipo, "nao-existe"))
    assert set(banco.contagens().values()) == {0}
    arm = banco.evidencias._arm  # noqa: SLF001 - só leitura no teste
    assert arm.listar_claims_do_alvo(WS, tipo, "nao-existe") == []


def test_issue_283_observacao_fica_sem_alvo_e_o_claim_leva_o_alvo(banco):
    resultado = banco.registrar(pagina())
    observacoes = banco.observacoes.listar_observacoes(WS)
    assert len(observacoes) == len(resultado.registradas) > 0
    assert all(o.alvo is None for o in observacoes)
    assert {s.claim.alvo for s in banco.situacoes(resultado)} == {ALVO}
    assert {s.estado for s in banco.situacoes(resultado)} == {EstadoClaim.OBSERVADO}


def test_issue_283_unidade_existente_grava_tudo(banco):
    banco.empresas.registrar_estabelecimento(
        WS, ALVO.id, establishment_id="unidade-sintetica"
    )
    alvo = Alvo("establishment", "unidade-sintetica")
    resultado = banco.registrar(pagina(), alvo=alvo)
    assert len(resultado.registradas) == 5
    assert {s.claim.alvo for s in banco.situacoes(resultado)} == {alvo}


@pytest.mark.parametrize("caso", ["workspace", "snapshot", "sha", "recurso"])
def test_issue_283_origem_incoerente_nao_grava_nem_ecoa(banco, caso, caplog):
    html = pagina()
    snapshot = banco.snapshot(html)
    trocas = {
        "workspace": {"snapshot": replace(snapshot, workspace_id="ws-outro")},
        "snapshot": {"snapshot": replace(snapshot, snapshot_id="nao-existe")},
        "sha": {"snapshot": replace(snapshot, sha256="0" * 64)},
        "recurso": {
            "snapshot": snapshot,
            "recurso": replace(banco.recurso, valor_canonico="outro.example"),
        },
    }[caso]
    erro = ConteudoDivergente if caso == "sha" else ReferenciaInexistente
    with caplog.at_level(logging.DEBUG), pytest.raises(erro) as recusa:
        banco.registrar(html, **trocas)
    assert set(banco.contagens().values()) == {0}
    for valor in ("11222333000181", CNPJ_1, RAZAO, EMAIL_1, "5555"):
        assert valor not in str(recusa.value)
        assert valor not in caplog.text


def test_issue_283_nada_vai_para_o_log_nem_para_o_retorno(banco, caplog):
    with caplog.at_level(logging.DEBUG):
        resultado = banco.registrar(pagina())
    for valor in ("11222333000181", CNPJ_1, RAZAO, EMAIL_1, "5555", "sintetica."):
        assert valor not in caplog.text
        assert valor not in repr(resultado)
    assert banco.situacoes(resultado)[0].claim.alvo.id == "empresa-sintetica"


def _excluir(banco, alvo):
    """Põe em vigor a exclusão do contato do alvo, no armazenamento de evidências do banco."""
    arm = banco.evidencias._arm  # noqa: SLF001 - prepara o cenário pelo mesmo armazenamento
    if isinstance(arm, ArmazenamentoEmMemoria):
        arm.alvos_apagados.add((WS, alvo.tipo, alvo.id))
    else:
        registrar_exclusao(
            banco.sqlite.tx, WS, (alvo.tipo, alvo.id), "Pessoa", INICIO.isoformat()
        )


def test_477_registro_recusa_alvo_com_contato_apagado(banco):
    _excluir(banco, ALVO)
    antes = banco.contagens()

    with pytest.raises(ContatoApagado) as erro:
        banco.registrar(pagina())

    assert erro.value.codigo == "contato_apagado"
    assert not any(v in str(erro.value) for v in (TEL_1, EMAIL_1))
    assert banco.contagens() == antes

    banco.empresas.registrar_company(WS, "Outra Empresa", company_id="outra")
    assert banco.registrar(pagina(), alvo=Alvo("company", "outra")).registradas


def test_477_id_de_telefone_e_email_depende_da_chave_do_alvo(tmp_path):
    ids = []
    for nome in ("um", "outro"):
        banco = abrir("sqlite", tmp_path / nome)
        feito = banco.registrar(pagina())
        ids.append({r.campo: (r.claim_id, r.evidence_id) for r in feito.registradas})
        banco.sqlite.fechar()
    um, outro = ids

    for campo in ("telefone", "email"):
        assert um[campo][0] != outro[campo][0], campo
        assert um[campo][1] != outro[campo][1], campo
    assert um["cnpj"] == outro["cnpj"]


def test_477_registro_sem_chave_ja_gravado_nao_e_duplicado(banco, monkeypatch):
    """O que entrou antes de o id levar a chave continua valendo na releitura."""
    html = pagina()
    snapshot = banco.snapshot(html)
    with monkeypatch.context() as antes_da_chave:
        antes_da_chave.setattr(
            "raio_x.claims_site.registro.tem_contato", lambda *_: False
        )
        primeiro = banco.registrar(html, snapshot=snapshot)
    antes = banco.contagens()

    segundo = banco.registrar(html, snapshot=snapshot)

    assert {"telefone", "email"} <= {r.campo for r in primeiro.registradas}
    assert banco.contagens() == antes
    assert segundo.registradas == tuple(
        replace(r, criada=False) for r in primeiro.registradas
    )
