"""O cadastro da RFB vira Snapshot e Claims, com a data da fonte e só com a lista fechada (#355)."""

import json
import logging
from collections.abc import Callable
from dataclasses import fields
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alvo_sintetico import (
    AGORA,
    CODIGO,
    CPF_SINTETICO,
    MUNICIPIO,
    WS_A,
    WS_B,
    candidato_osm,
    candidato_rfb,
    cnpj_de,
    leitura,
    linha,
    nao_ler,
    resolver_em,
)
from catalogo_sintetico import estabelecimento, lote_pontos

from raio_x.catalogo import Estabelecimento, abrir, fonte_osm, fonte_rfb, publicar
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_exclusao import concluir, desfazer
from raio_x.db.sqlite_exclusao import registrar as registrar_exclusao
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.erros import (
    ContatoApagado,
    ErroSift,
    ExecucaoInvalida,
    ReferenciaInexistente,
)
from raio_x.evidencias import EstadoClaim, ServicoEvidencias
from raio_x.execucao import cadastro
from raio_x.execucao.cadastro import (
    CAMPOS,
    PAGINA_DA_FONTE,
    POLITICA,
    CadastroIndisponivel,
    LerCadastro,
    LinhaDoCadastro,
    ResultadoDoCadastro,
    SituacaoDoCadastro,
    leitura_do_catalogo,
    registrar,
)
from raio_x.mascara_cpf import CPF_MASCARA
from raio_x.observacoes import ServicoObservacoes
from raio_x.pistas.politica import DIREITOS_PADRAO

PRAZO = timedelta(days=45)
INICIO_DO_MES = datetime(2026, 12, 1, tzinfo=UTC)
TABELAS = (
    "resource_identity",
    "source_occurrence",
    "snapshot",
    "field_observation",
    "claim",
    "evidence",
    "claim_evidence",
    "claim_evidence_ref",
)


def _restrita(politica: str) -> bool:
    return not DIREITOS_PADRAO[politica].repassar


def _evidencias(
    arm: ArmazenamentoSqlite, agora: Callable[[], datetime] = lambda: AGORA
) -> ServicoEvidencias:
    return ServicoEvidencias(
        arm.evidencias, arm.observacoes, fonte_restrita=_restrita, agora=agora
    )


def _registrar(
    arm: ArmazenamentoSqlite,
    alvo: Alvo | None,
    ler: LerCadastro,
    *,
    ws: str = WS_A,
    execucao: str = "run-1",
    **sobre: Any,
) -> ResultadoDoCadastro:
    assert alvo is not None
    argumentos: dict[str, Any] = {
        "workspace_id": ws,
        "alvo": alvo,
        "execucao": execucao,
        "ler_cadastro": ler,
        "empresas": ServicoEmpresas(arm.empresas),
        "observacoes": ServicoObservacoes(arm.observacoes),
        "evidencias": _evidencias(arm),
        "fonte_restrita": _restrita,
        "transacao": arm.execucao.transacao_atomica,
        "agora": lambda: AGORA,
    }
    return registrar(**{**argumentos, **sobre})


@pytest.fixture
def alvo(arm) -> Alvo | None:
    return resolver_em(arm, candidato_rfb(1)).alvo


def _total(arm: ArmazenamentoSqlite) -> dict[str, int]:
    return {
        t: arm.tx.execute(f"SELECT count(*) FROM {t}").fetchone()[0]  # noqa: S608
        for t in TABELAS
    }


def _claims(
    arm: ArmazenamentoSqlite, resultado: ResultadoDoCadastro, ws: str = WS_A
) -> dict[str, Any]:
    servico = _evidencias(arm)
    return {
        c.campo: servico.situacao(ws, c.claim_id, prazo=PRAZO) for c in resultado.claims
    }


def _snapshot(arm: ArmazenamentoSqlite) -> tuple[bytes, str]:
    """O conteúdo e a data do único Snapshot do banco."""
    ((ws, sid, capturado),) = arm.tx.execute(
        "SELECT workspace_id, snapshot_id, capturado_em FROM snapshot"
    ).fetchall()
    conteudo = ServicoObservacoes(arm.observacoes).ler_conteudo(ws, sid)
    assert conteudo is not None
    return conteudo, capturado


# ------------------------------------------------------------------ o que é gravado
def test_snapshot_e_o_json_canonico_da_lista_fechada(arm, alvo) -> None:
    resultado = _registrar(arm, alvo, leitura(linha(1)))
    assert resultado.situacao is SituacaoDoCadastro.REGISTRADO
    esperado = {
        "cnae_principal": "6204000",
        "cnpj": cnpj_de(1),
        "municipio_codigo": CODIGO,
        "municipio_nome": MUNICIPIO,
        "razao_social": "Empresa Sintética 0001 Ltda",
        "situacao_cadastral": "ativa",
        "uf": "RJ",
        "versao_fonte": "2026-12",
    }
    conteudo, _ = _snapshot(arm)
    assert conteudo.decode() == json.dumps(
        esperado, ensure_ascii=False, separators=(",", ":")
    )


# Os canários não podem surgir por acaso no que o banco gera (#418). "zq" não existe em ID nem em
# hash hexadecimal, número ou hora. Nas coordenadas, os dois dígitos antes do ponto passam de 59
# (73 e 68), então não são os segundos de uma hora, único valor gerado com ponto.
CANARIOS: dict[str, Any] = {
    "nome_fantasia": "zq fantasia proibida",
    "natureza_juridica": "zq-natureza-proibida",
    "cnaes_secundarios": ["zq-cnae-secundario-proibido"],
    "latitude": -73.4567,
    "longitude": -168.7654,
    "precisao_geo": "zq-precisao-proibida",
    "tipo_negocio_esperado": "zq-tipo-proibido",
    "situacao_decisao_cnae": "zq-decisao-proibida",
}
# Booleano não comporta marcador: este é conferido pelo nome do campo gravado.
SEM_CANARIO = "empresario_individual"
PERMITIDOS_DA_LINHA = {
    "cnpj",
    "nome_empresarial",
    "situacao_cadastral",
    "cnae_principal",
    "uf",
    "municipio_codigo",
    "municipio_nome",
}


def _linha_marcada() -> Estabelecimento:
    return linha(1, empresario_individual=True, **CANARIOS)


def _texto_gravado(arm: ArmazenamentoSqlite) -> str:
    """O conteúdo do Snapshot e todas as colunas das tabelas de `TABELAS`."""
    linhas = [
        str(tuple(r))
        for t in TABELAS
        for r in arm.tx.execute(f"SELECT * FROM {t}")  # noqa: S608
    ]
    return _snapshot(arm)[0].decode() + " ".join(linhas)


def _vazamentos(arm: ArmazenamentoSqlite) -> set[str]:
    """Os campos proibidos achados: pelo canário no texto ou pelo nome do campo gravado."""
    texto = _texto_gravado(arm).casefold()
    achados = set()
    for campo, canario in CANARIOS.items():
        (valor,) = canario if isinstance(canario, list) else [canario]
        # Sem o sinal, a coordenada gravada em valor absoluto também é achada.
        if str(valor).lstrip("-") in texto:
            achados.add(campo)
    nomes = set(json.loads(_snapshot(arm)[0])) - {"versao_fonte"}
    for tabela in ("field_observation", "claim"):
        consulta = f"SELECT campo FROM {tabela}"  # noqa: S608
        nomes |= {r[0] for r in arm.tx.execute(consulta)}
    return achados | (nomes - set(CAMPOS))


def test_nenhum_outro_campo_da_linha_chega_ao_banco(arm, alvo) -> None:
    resultado = _registrar(arm, alvo, leitura(_linha_marcada()))
    conteudo, _ = _snapshot(arm)
    assert set(json.loads(conteudo)) == {*CAMPOS, "versao_fonte"}
    assert _vazamentos(arm) == set()
    assert [c.campo for c in resultado.claims] == list(CAMPOS)


def test_issue_418_todo_campo_da_linha_e_permitido_ou_tem_prova() -> None:
    todos = {f.name for f in fields(Estabelecimento)}
    assert todos == PERMITIDOS_DA_LINHA | set(CANARIOS) | {SEM_CANARIO}


@pytest.mark.parametrize("campo", [*CANARIOS, SEM_CANARIO])
def test_issue_418_campo_proibido_gravado_e_achado(
    arm, alvo, monkeypatch, campo
) -> None:
    original = cadastro._campos
    # O valor proibido sai num campo permitido; o booleano só se acha como campo a mais.
    destino = campo if campo == SEM_CANARIO else "razao_social"
    monkeypatch.setattr(
        cadastro,
        "_campos",
        lambda e: {**original(e), destino: str(getattr(e, campo))},
    )
    _registrar(arm, alvo, leitura(_linha_marcada()))
    assert _vazamentos(arm) == {campo}


def test_issue_418_id_hash_e_hora_com_9999_nao_reprovam(arm, alvo, monkeypatch) -> None:
    original = cadastro._id
    monkeypatch.setattr(
        cadastro,
        "_id",
        lambda *partes: original(*partes).replace("cadastro-", "cadastro-9999"),
    )
    execucao = "00000000-9999-4999-8999-000000000000"
    hora = AGORA.replace(microsecond=999_900)
    _registrar(
        arm,
        alvo,
        leitura(_linha_marcada()),
        execucao=execucao,
        evidencias=_evidencias(arm, lambda: hora),
    )
    texto = _texto_gravado(arm)
    for coincidencia in (execucao, "cadastro-9999", hora.isoformat()):
        assert coincidencia in texto
    assert _vazamentos(arm) == set()


def test_cada_claim_tem_a_evidencia_com_o_par_literal_do_json(arm, alvo) -> None:
    resultado = _registrar(arm, alvo, leitura(linha(1)))
    conteudo, _ = _snapshot(arm)
    lido = json.loads(conteudo)
    claims = _claims(arm, resultado)
    assert set(claims) == set(CAMPOS)
    for campo, situacao in claims.items():
        (evidencia,) = situacao.evidencias
        assert situacao.valor_vigente == lido[campo]
        assert situacao.claim.alvo == alvo
        assert situacao.estado is EstadoClaim.OBSERVADO
        assert evidencia.evidencia.trecho == f'"{campo}":"{lido[campo]}"'
        assert evidencia.evidencia.trecho in conteudo.decode()
        assert evidencia.evidencia.url_origem == PAGINA_DA_FONTE


@pytest.mark.parametrize(
    "nome",
    [
        'Casa "Boa" Sintética',
        "Barra \\ Invertida",
        "A&amp;B <b>Sintética</b>",
        "[Loja](sintetica) ![x](y)",
        "Espaço  Duplo\tE Tab",
        "ǅ ﬁ İstanbul ß Sintética",
        "X",
    ],
    ids=["aspas", "barra", "html", "markdown", "espacos", "unicode", "curto"],
)
def test_nome_com_caractere_especial_continua_literal_no_snapshot(
    arm, alvo, nome
) -> None:
    resultado = _registrar(arm, alvo, leitura(linha(1, nome_empresarial=nome)))
    situacao = _claims(arm, resultado)["razao_social"]
    assert situacao.valor_vigente == nome
    assert situacao.estado is EstadoClaim.OBSERVADO


def test_observacao_e_da_unidade_com_a_politica_e_a_data_da_fonte(arm, alvo) -> None:
    _registrar(arm, alvo, leitura(linha(1), versao="2026-11"))
    observacoes = ServicoObservacoes(arm.observacoes).listar_observacoes(WS_A)
    assert {o.campo for o in observacoes} == set(CAMPOS)
    assert {(o.alvo, o.politica_fonte, o.lido_em) for o in observacoes} == {
        (alvo, POLITICA, "2026-11-01T00:00:00+00:00")
    }
    ((fonte, referencia),) = arm.tx.execute(
        "SELECT fonte, referencia_de_origem FROM source_occurrence"
    ).fetchall()
    assert fonte == "rfb"
    assert cnpj_de(1) not in referencia


def test_cpf_no_nome_do_empresario_e_gravado_mascarado(arm, alvo) -> None:
    com_cpf = linha(1, nome_empresarial=f"Titular Sintético {CPF_SINTETICO}")
    resultado = _registrar(arm, alvo, leitura(com_cpf))
    situacao = _claims(arm, resultado)["razao_social"]
    assert situacao.valor_vigente == f"Titular Sintético {CPF_MASCARA}"
    conteudo, _ = _snapshot(arm)
    assert CPF_SINTETICO not in conteudo.decode()


@pytest.mark.parametrize("vazio", ["", "  ", None], ids=["vazio", "espacos", "nulo"])
def test_campo_vazio_fica_nulo_no_snapshot_e_nao_vira_claim(arm, alvo, vazio) -> None:
    resultado = _registrar(
        arm, alvo, leitura(linha(1, municipio_nome=vazio, nome_empresarial=vazio))
    )
    lido = json.loads(_snapshot(arm)[0])
    assert (lido["municipio_nome"], lido["razao_social"]) == (None, None)
    assert {c.campo for c in resultado.claims} == set(CAMPOS) - {
        "municipio_nome",
        "razao_social",
    }


# ------------------------------------------------------------------ data
@pytest.mark.parametrize(
    ("versao", "data", "estado"),
    [
        ("2026-10", datetime(2026, 10, 1, tzinfo=UTC), EstadoClaim.DESATUALIZADO),
        ("2026-12", datetime(2026, 12, 1, tzinfo=UTC), EstadoClaim.OBSERVADO),
    ],
    ids=["de_dois_meses_atras", "do_mes"],
)
def test_data_e_a_da_fonte_e_nao_a_da_leitura(arm, alvo, versao, data, estado) -> None:
    resultado = _registrar(arm, alvo, leitura(linha(1), versao=versao))
    assert datetime.fromisoformat(_snapshot(arm)[1]) == data
    for situacao in _claims(arm, resultado).values():
        (evidencia,) = situacao.evidencias
        assert datetime.fromisoformat(evidencia.evidencia.coletada_em) == data
        assert situacao.estado is estado


@pytest.mark.parametrize(
    "versao",
    [
        "",
        "2026",
        "2026-13",
        "2026-00",
        "2026-1",
        "0000-01",
        "2026-12-01",
        "dezembro de 2026",
        " 2026-12",
        "2026-12\n",
        "٢٠٢٦-12",
        "2027-01",
    ],
)
def test_versao_que_nao_e_um_mes_ja_comecado_nao_grava_nada(arm, alvo, versao) -> None:
    resultado = _registrar(arm, alvo, leitura(linha(1), versao=versao))
    assert resultado == ResultadoDoCadastro(SituacaoDoCadastro.VERSAO_DA_FONTE_INVALIDA)
    assert set(_total(arm).values()) == {0}


@pytest.mark.parametrize(
    ("agora", "situacao"),
    [
        (INICIO_DO_MES, SituacaoDoCadastro.REGISTRADO),
        (
            INICIO_DO_MES - timedelta(microseconds=1),
            SituacaoDoCadastro.VERSAO_DA_FONTE_INVALIDA,
        ),
    ],
    ids=["no_primeiro_instante", "um_instante_antes"],
)
def test_o_mes_da_fonte_vale_a_partir_do_primeiro_instante(
    arm, alvo, agora, situacao
) -> None:
    ler = leitura(linha(1), versao="2026-12")
    assert _registrar(arm, alvo, ler, agora=lambda: agora).situacao is situacao


# ------------------------------------------------------------------ repetição
def test_repetir_na_mesma_execucao_nao_duplica(arm, alvo) -> None:
    primeiro = _registrar(arm, alvo, leitura(linha(1)))
    antes = _total(arm)
    assert _registrar(arm, alvo, leitura(linha(1))) == primeiro
    assert _total(arm) == antes


def test_outra_execucao_acrescenta_evidencia_ao_mesmo_claim(arm, alvo) -> None:
    antigo = _registrar(arm, alvo, leitura(linha(1), versao="2026-10"))
    novo = _registrar(arm, alvo, leitura(linha(1)), execucao="run-2")
    assert [c.claim_id for c in antigo.claims] == [c.claim_id for c in novo.claims]
    for situacao in _claims(arm, novo).values():
        assert len(situacao.evidencias) == 2
        assert situacao.estado is EstadoClaim.OBSERVADO


def test_dois_workspaces_com_o_mesmo_cnpj_nao_se_misturam(arm, alvo) -> None:
    em_b = resolver_em(arm, candidato_rfb(1), ws=WS_B).alvo
    do_a = _registrar(arm, alvo, leitura(linha(1)))
    do_b = _registrar(arm, em_b, leitura(linha(1, uf="SP")), ws=WS_B)
    assert _claims(arm, do_a)["uf"].valor_vigente == "RJ"
    assert _claims(arm, do_b, WS_B)["uf"].valor_vigente == "SP"
    assert all(len(s.evidencias) == 1 for s in _claims(arm, do_a).values())


def test_falha_no_meio_nao_deixa_cadastro_pela_metade(arm, alvo) -> None:
    class SemVinculo(ServicoEvidencias):
        def vincular(self, *args: Any, **kwargs: Any) -> Any:
            raise ReferenciaInexistente("falha sintética")

    evidencias = SemVinculo(
        arm.evidencias, arm.observacoes, fonte_restrita=_restrita, agora=lambda: AGORA
    )
    with pytest.raises(ReferenciaInexistente):
        _registrar(arm, alvo, leitura(linha(1)), evidencias=evidencias)
    assert set(_total(arm).values()) == {0}


# ------------------------------------------------------------------ o que não grava
def test_cnpj_fora_do_catalogo_nao_grava_nada(arm, alvo) -> None:
    resultado = _registrar(arm, alvo, leitura(linha(2)))
    assert resultado == ResultadoDoCadastro(SituacaoDoCadastro.NAO_ENCONTRADO)
    assert set(_total(arm).values()) == {0}


@pytest.mark.parametrize("n", [1, 2], ids=["o_da_unidade", "outro"])
def test_so_a_linha_do_cnpj_da_unidade_e_gravada(arm, alvo, n) -> None:
    devolvida = leitura(linha(n))(cnpj_de(n))
    if n == 1:
        resultado = _registrar(arm, alvo, lambda _cnpj: devolvida)
        assert resultado.situacao is SituacaoDoCadastro.REGISTRADO
        assert json.loads(_snapshot(arm)[0])["cnpj"] == cnpj_de(1)
        observacoes = ServicoObservacoes(arm.observacoes).listar_observacoes(WS_A)
        assert {o.alvo for o in observacoes} == {alvo}
        return
    with pytest.raises(ExecucaoInvalida) as erro:
        _registrar(arm, alvo, lambda _cnpj: devolvida)
    assert cnpj_de(1) not in str(erro.value) and cnpj_de(2) not in str(erro.value)
    assert set(_total(arm).values()) == {0}


def test_a_pagina_da_fonte_nao_vira_pista_de_investigacao(arm, alvo) -> None:
    _registrar(arm, alvo, leitura(linha(1)))
    for tabela in ("grafo_no", "grafo_aresta", "grafo_acao", "work_item"):
        consulta = f"SELECT count(*) FROM {tabela}"  # noqa: S608
        assert arm.tx.execute(consulta).fetchone()[0] == 0


@pytest.mark.parametrize("resposta", [True, None, 0], ids=["sim", "nada", "zero"])
def test_so_um_nao_explicito_da_politica_libera_a_gravacao(arm, alvo, resposta) -> None:
    resultado = _registrar(
        arm, alvo, leitura(linha(1)), fonte_restrita=lambda _politica: resposta
    )
    assert resultado == ResultadoDoCadastro(SituacaoDoCadastro.FONTE_RESTRITA)
    assert set(_total(arm).values()) == {0}


@pytest.mark.parametrize("fonte", ["BrasilAPI: CNPJ", "brasilapi_cnpj", "", None])
def test_linha_que_nao_e_da_rfb_do_catalogo_e_recusada(fonte) -> None:
    with pytest.raises(ExecucaoInvalida) as erro:
        LinhaDoCadastro(linha(1), fonte, "2026-12")
    assert cnpj_de(1) not in str(erro.value)


def test_alvo_que_nao_e_unidade_com_cnpj_e_recusado_sem_ler(arm) -> None:
    servico = ServicoEmpresas(arm.empresas)
    sem_raiz = resolver_em(arm, candidato_osm(1)).alvo
    assert sem_raiz is not None
    sem_cnpj = servico.registrar_estabelecimento(WS_A, sem_raiz.id).entidade
    alheio = resolver_em(arm, candidato_rfb(1), ws=WS_B).alvo
    for recusado in (
        sem_raiz,
        Alvo("establishment", sem_cnpj.establishment_id),
        alheio,
        Alvo("establishment", "nao-existe"),
    ):
        with pytest.raises(ErroSift):
            _registrar(arm, recusado, nao_ler)
    assert set(_total(arm).values()) == {0}


# ------------------------------------------------------------------ privacidade
@pytest.mark.parametrize("publicado", [False, True], ids=["injetado", "catalogo"])
@pytest.mark.parametrize("valida", [False, True], ids=["texto_livre", "mes"])
def test_issue_355_versao_da_fonte_fica_fora_do_diagnostico(
    arm, alvo, tmp_path, caplog, publicado, valida
) -> None:
    caplog.set_level(logging.DEBUG)
    cnpj = cnpj_de(1)
    versao = "2026-11" if valida else f"Marcador Sintético {cnpj}"
    if publicado:
        raiz = tmp_path / "catalogo"
        publicar(
            raiz,
            estabelecimentos=[estabelecimento(1, cnpj=cnpj)],
            fonte_estabelecimentos=fonte_rfb(versao),
        )
        with abrir(raiz) as catalogo:
            lida = leitura_do_catalogo(catalogo)(cnpj)
    else:
        lida = leitura(linha(1), versao=versao)(cnpj)
    assert lida is not None and lida.versao_fonte == versao
    resultado = _registrar(arm, alvo, lambda _: lida)
    if valida:
        assert resultado.situacao is SituacaoDoCadastro.REGISTRADO
        assert json.loads(_snapshot(arm)[0])["versao_fonte"] == versao
    else:
        assert resultado.situacao is SituacaoDoCadastro.VERSAO_DA_FONTE_INVALIDA
        assert set(_total(arm).values()) == {0}
    saida = repr(lida) + repr(resultado) + caplog.text
    for proibido in ("Marcador", cnpj):
        assert proibido not in saida


def test_nenhum_repr_ou_log_tem_cnpj_nome_ou_trecho(arm, alvo, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    ler = leitura(linha(1))
    saida = repr(_registrar(arm, alvo, ler)) + repr(ler(cnpj_de(1))) + caplog.text
    for proibido in (cnpj_de(1), "Sintétic", "ativa", '":"'):
        assert proibido not in saida


def test_falha_da_leitura_sai_sem_o_texto_original(arm, alvo, caplog) -> None:
    def quebra(cnpj: str) -> Any:
        raise OSError(f"não li {cnpj}")

    caplog.set_level(logging.DEBUG)
    with pytest.raises(CadastroIndisponivel) as erro:
        _registrar(arm, alvo, quebra)
    assert erro.value.__cause__ is None and erro.value.__context__ is None
    assert cnpj_de(1) not in str(erro.value) + caplog.text
    assert set(_total(arm).values()) == {0}


# ------------------------------------------------------------------ catálogo de verdade
def test_do_catalogo_publicado_ate_os_claims(arm, tmp_path: Path) -> None:
    raiz = tmp_path / "catalogo"
    publicar(
        raiz,
        estabelecimentos=[estabelecimento(1, cnpj=cnpj_de(1)), estabelecimento(2)],
        fonte_estabelecimentos=fonte_rfb("2026-10"),
    )
    # A segunda versão só troca o OSM: a tabela da RFB é herdada, com a data dela.
    publicar(raiz, pontos_osm=lote_pontos(1), fonte_pontos_osm=fonte_osm("2026-12-01"))
    with abrir(raiz) as catalogo:
        ler = leitura_do_catalogo(catalogo)
        achado = resolver_em(arm, candidato_rfb(1), ler_cadastro=ler)
        resultado = _registrar(arm, achado.alvo, ler)
        assert ler(cnpj_de(9)) is None
    assert resultado.situacao is SituacaoDoCadastro.REGISTRADO
    assert datetime.fromisoformat(_snapshot(arm)[1]) == datetime(
        2026, 10, 1, tzinfo=UTC
    )
    assert _claims(arm, resultado)["cnpj"].valor_vigente == cnpj_de(1)


def test_catalogo_so_com_osm_nao_tem_cadastro(arm, alvo, tmp_path: Path) -> None:
    raiz = tmp_path / "so-osm"
    publicar(raiz, pontos_osm=lote_pontos(1), fonte_pontos_osm=fonte_osm("2026-12-01"))
    with abrir(raiz) as catalogo:
        resultado = _registrar(arm, alvo, leitura_do_catalogo(catalogo))
    assert resultado.situacao is SituacaoDoCadastro.NAO_ENCONTRADO


# ------------------------------------------------------------------ contato apagado (#477)
def test_477_cadastro_recusa_alvo_com_contato_apagado(arm, alvo) -> None:
    par = (alvo.tipo, alvo.id)
    registrar_exclusao(arm.tx, WS_A, par, "Pessoa", AGORA.isoformat())
    antes = _total(arm)

    with pytest.raises(ContatoApagado) as erro:
        _registrar(arm, alvo, nao_ler)

    assert erro.value.codigo == "contato_apagado"
    assert _total(arm) == antes

    # Desfeita a exclusão concluída, o cadastro volta a entrar.
    concluir(arm.tx, WS_A, AGORA.isoformat())
    assert desfazer(arm.tx, WS_A, par, "Pessoa", AGORA.isoformat()) == 1
    feito = _registrar(arm, alvo, leitura(linha(1)))
    assert feito.situacao is SituacaoDoCadastro.REGISTRADO


def test_477_id_do_cadastro_com_telefone_no_nome_depende_da_chave(tmp_path) -> None:
    nome = "Loja Sintética, fone (11) 5555-0101 Ltda"
    unidade = Alvo("establishment", "un-com-fone")
    ids = []
    for pasta in ("um", "outro"):
        with ArmazenamentoSqlite.abrir(tmp_path / pasta) as banco:
            empresas = ServicoEmpresas(banco.empresas)
            empresas.registrar_company(WS_A, "Loja Sintética", company_id="c-com-fone")
            empresas.registrar_estabelecimento(
                WS_A,
                "c-com-fone",
                cnpj_completo=cnpj_de(1),
                establishment_id=unidade.id,
            )
            ler = leitura(linha(1, nome_empresarial=nome))
            feito = _registrar(banco, unidade, ler)
            ids.append({c.campo: c.claim_id for c in feito.claims})
    um, outro = ids

    assert um["razao_social"] != outro["razao_social"]
    assert um["cnpj"] == outro["cnpj"]


def test_477_cadastro_sem_chave_ja_gravado_nao_e_duplicado(
    arm, alvo, monkeypatch
) -> None:
    nome = "Loja Sintética, fone (11) 5555-0101 Ltda"
    ler = leitura(linha(1, nome_empresarial=nome))
    with monkeypatch.context() as antes_da_chave:
        antes_da_chave.setattr("raio_x.execucao.cadastro.tem_contato", lambda *_: False)
        primeiro = _registrar(arm, alvo, ler)
    antes = _total(arm)

    segundo = _registrar(arm, alvo, ler)

    assert _total(arm) == antes
    assert segundo.claims == primeiro.claims
