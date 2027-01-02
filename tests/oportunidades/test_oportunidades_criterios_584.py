"""Resultado do Fit por critério: matriz, gravação e leitura (#584). Banco SQLite e dados sintéticos."""

import shutil
from dataclasses import replace

import pytest
from oportunidades_sinteticas import entrada as entrada_sintetica
from oportunidades_sinteticas import situacao
from oportunidades_sqlite_suporte import (
    COM_IA,
    FIT,
    INICIO,
    PROPOSTA,
    TABELAS,
    WS_A,
    Banco,
    adulterar,
    oferta,
    sql_direto,
)

from raio_x.db import sqlite as sqlite_db
from raio_x.erros import ErroPersistencia
from raio_x.oportunidades import (
    CodigoDaGravacao,
    CodigoDeRecusa,
    GravacaoRecusada,
    OportunidadeRecusada,
    RegistroDoFit,
    ResultadoDoCriterio,
    chave_de_entrada,
    montar_oportunidade,
)

ATENDE, NAO, SEM = "atende", "nao_atende", "sem_informacao"
FIT_3 = replace(FIT, evidence_ids=("ev-agenda", "ev-atendimento", "ev-telefone"))
_EVIDENCIAS = ("ev-atendimento", "ev-telefone", "ev-agenda")


def criterios(*situacoes: str) -> tuple[ResultadoDoCriterio, ...]:
    """Um critério sintético por situação; quem tem resposta aponta uma evidência do Fit."""
    return tuple(
        ResultadoDoCriterio(
            f"Critério sintético {posicao}.",
            situacao_do_criterio,
            None
            if situacao_do_criterio == SEM
            else _EVIDENCIAS[posicao % len(_EVIDENCIAS)],
        )
        for posicao, situacao_do_criterio in enumerate(situacoes, start=1)
    )


def _sem_evidencia(*situacoes: str) -> tuple[ResultadoDoCriterio, ...]:
    return tuple(replace(c, evidence_id=None) for c in criterios(*situacoes))


def com_fit(banco: Banco, estado, nota, lista=(), **extra):
    base = banco.entrada(**extra)
    fit = replace(base.fit, estado=estado, nota=nota, criterios=lista)
    return replace(base, fit=fit)


def recusa(codigo, chamada) -> None:
    with pytest.raises((GravacaoRecusada, OportunidadeRecusada)) as erro:
        chamada()
    assert erro.value.codigo is codigo


ACEITOS = {
    "um-atende": ("pontuado", 10, (ATENDE,)),
    "metade": ("pontuado", 5, (ATENDE, NAO)),
    "um-de-tres": ("pontuado", 3, (ATENDE, NAO, SEM)),
    "nenhum-atende": ("pontuado", 0, (NAO,)),
    "dez-criterios": ("pontuado", 1, (ATENDE,) + (SEM,) * 9),
    "evidencia-em-dois-criterios": ("pontuado", 10, (ATENDE,) * 4),  # o 1º e o 4º
    "antigo-1": ("pontuado", 1, ()),
    "antigo-3": ("pontuado", 3, ()),
    "antigo-7": ("pontuado", 7, ()),
    "antigo-10": ("pontuado", 10, ()),
    "sem-dados-vazio": ("sem_dados", None, ()),
    "sem-dados-sem-informacao": ("sem_dados", None, (SEM, SEM)),
    "proibido": ("proibido", 0, ()),
    "revisao": ("revisao", None, ()),
}


@pytest.mark.parametrize(
    ("estado", "nota", "situacoes"), ACEITOS.values(), ids=ACEITOS.keys()
)
def test_issue_584_a_matriz_aceita_e_grava_o_resultado_por_criterio(
    banco, estado, nota, situacoes
):
    lista = criterios(*situacoes)
    lida = banco.gravar(com_fit(banco, estado, nota, lista), fit=FIT_3).analise
    assert (lida.oportunidade.fit_estado, lida.oportunidade.fit_nota) == (estado, nota)
    assert lida.oportunidade.fit_criterios == lista
    assert banco.contar("oportunidade_fit_criterio") == len(lista)
    assert banco.servico.obter(WS_A, "op-1") == lida


# Cada caso só erra numa regra: sem ela, o resto da entrada seria aceito.
RECUSADOS = {
    "true-como-nota": ("pontuado", True, ()),
    "true-igual-a-soma": ("pontuado", True, criterios(ATENDE, *(SEM,) * 9)),
    "sete-com-virgula": ("pontuado", 7.0, ()),
    "dez-com-virgula-igual-a-soma": ("pontuado", 10.0, criterios(ATENDE)),
    "pontuado-sem-nota": ("pontuado", None, ()),
    "nota-11": ("pontuado", 11, ()),
    "nota-menos-1": ("pontuado", -1, ()),
    "antigo-com-0": ("pontuado", 0, ()),
    "antigo-com-5": ("pontuado", 5, ()),
    "nota-acima-da-soma": ("pontuado", 7, criterios(ATENDE, NAO)),
    "nota-abaixo-da-soma": ("pontuado", 7, criterios(ATENDE)),
    "pontuado-so-sem-informacao": ("pontuado", 0, criterios(SEM)),
    "atende-sem-evidencia": ("pontuado", 10, _sem_evidencia(ATENDE)),
    "nao-atende-sem-evidencia": ("pontuado", 0, _sem_evidencia(NAO)),
    "sem-informacao-com-evidencia": (
        "pontuado",
        5,
        (*criterios(ATENDE), ResultadoDoCriterio("Dois.", SEM, "ev-telefone")),
    ),
    "situacao-desconhecida": (
        "pontuado",
        10,
        (ResultadoDoCriterio("Um.", "talvez", "ev-telefone"),),
    ),
    "onze-criterios": ("pontuado", 10, criterios(*(ATENDE,) * 11)),
    "sem-dados-com-nota": ("sem_dados", 7, ()),
    "sem-dados-com-atende": ("sem_dados", None, criterios(ATENDE)),
    "sem-dados-com-nao-atende": ("sem_dados", None, criterios(NAO)),
    "proibido-com-7": ("proibido", 7, ()),
    "proibido-sem-nota": ("proibido", None, ()),
    "proibido-com-criterios": ("proibido", 0, criterios(NAO)),
    "revisao-com-nota": ("revisao", 7, ()),
    "revisao-com-criterios": ("revisao", None, criterios(SEM)),
    "estado-desconhecido": ("outro", None, ()),
}


@pytest.mark.parametrize(
    ("estado", "nota", "lista"), RECUSADOS.values(), ids=RECUSADOS.keys()
)
def test_issue_584_a_matriz_recusa_e_nada_e_gravado(banco, estado, nota, lista):
    recusa(
        CodigoDeRecusa.FIT_INVALIDO,
        lambda: banco.gravar(com_fit(banco, estado, nota, lista), fit=FIT_3),
    )
    assert banco.contar("oportunidade") == 0
    assert banco.contar("oportunidade_fit_criterio") == 0


def test_issue_584_evidencia_de_outra_analise_e_recusada(banco):
    lista = (ResultadoDoCriterio("Critério.", ATENDE, "ev-telefone"),)
    do_telefone = replace(FIT, evidence_ids=("ev-telefone",))
    outra = com_fit(
        banco, "pontuado", 10, lista, da_oferta=oferta(oferta_id="oferta-2")
    )
    assert banco.gravar(outra, fit=do_telefone).criada
    # O Fit desta análise só tem `ev-atendimento`.
    desta = com_fit(banco, "pontuado", 10, lista)
    recusa(CodigoDeRecusa.FIT_INVALIDO, lambda: banco.gravar(desta))
    recusa(
        CodigoDeRecusa.FIT_INVALIDO,
        lambda: banco.servico.buscar_resposta(desta, COM_IA, fit=FIT),
    )
    assert banco.contar("oportunidade") == 1
    # Par oposto: com a evidência no Fit da própria análise, entra.
    assert banco.gravar(desta, fit=do_telefone).criada


def test_issue_584_avaliacao_pura_confere_a_evidencia_quando_conhece_o_fit(banco):
    lista = (ResultadoDoCriterio("Critério.", ATENDE, "ev-telefone"),)
    entrada = com_fit(banco, "pontuado", 10, lista)
    recusa(
        CodigoDeRecusa.FIT_INVALIDO,
        lambda: montar_oportunidade(
            replace(entrada, registro_do_fit=FIT), oportunidade_id="op-x", em=INICIO
        ),
    )
    # Sem o registro do Fit, a avaliação pura não sabe quais são as evidências dele.
    pura = montar_oportunidade(entrada, oportunidade_id="op-x", em=INICIO)
    assert pura.fit_criterios == lista


@pytest.mark.parametrize(
    "texto",
    ["", "   ", "x" * 2001, None, 3],
    ids=["vazio", "espacos", "2001", "nulo", "numero"],
)
def test_issue_584_texto_de_criterio_fora_do_limite_e_recusado(banco, texto):
    lista = (ResultadoDoCriterio(texto, ATENDE, "ev-atendimento"),)
    recusa(
        CodigoDeRecusa.TEXTO_INVALIDO,
        lambda: banco.gravar(com_fit(banco, "pontuado", 10, lista)),
    )
    no_limite = (ResultadoDoCriterio("x" * 2000, ATENDE, "ev-atendimento"),)
    assert banco.gravar(com_fit(banco, "pontuado", 10, no_limite)).criada


@pytest.mark.parametrize(
    "lista",
    [
        [ResultadoDoCriterio("Um.", ATENDE, "ev-atendimento")],
        (("Um.", ATENDE, "ev-atendimento"),),
        None,
    ],
    ids=["lista", "tupla-crua", "nulo"],
)
def test_issue_584_criterios_de_tipo_errado_sao_recusados(banco, lista):
    recusa(
        CodigoDeRecusa.ENTRADA_INVALIDA,
        lambda: banco.gravar(com_fit(banco, "pontuado", 10, lista)),
    )
    assert banco.contar("oportunidade") == 0


def test_issue_584_mesma_analise_com_criterios_nao_duplica(banco):
    entrada = com_fit(banco, "pontuado", 5, criterios(ATENDE, NAO))
    primeira = banco.gravar(entrada, fit=FIT_3)
    segunda = banco.gravar(entrada, fit=FIT_3)
    assert (primeira.criada, segunda.criada) == (True, False)
    assert segunda.analise == primeira.analise
    assert banco.contar("oportunidade_fit_criterio") == 2


def test_issue_584_falha_ao_gravar_um_criterio_nao_deixa_metade(banco):
    # O banco recusa o segundo critério: o cabeçalho, o Fit e o primeiro já tinham entrado.
    with sql_direto(banco.pasta, pragmas=True) as conexao:
        conexao.execute(
            "CREATE TRIGGER falha_sintetica BEFORE INSERT ON oportunidade_fit_criterio"
            " WHEN NEW.posicao = 2 BEGIN SELECT RAISE(ABORT, 'falha sintetica'); END"
        )
    entrada = com_fit(banco, "pontuado", 5, criterios(ATENDE, NAO))
    with pytest.raises(ErroPersistencia):
        banco.gravar(entrada, fit=FIT_3)
    assert [banco.contar(t) for t in TABELAS] == [0] * len(TABELAS)
    with sql_direto(banco.pasta, pragmas=True) as conexao:
        conexao.execute("DROP TRIGGER falha_sintetica")
    assert banco.gravar(entrada, fit=FIT_3).criada
    assert banco.contar("oportunidade_fit_criterio") == 2


def test_issue_584_criterios_entram_na_chave_e_lista_vazia_mantem_a_de_antes():
    base = entrada_sintetica(situacao(), nota=7)
    # Valores calculados com o código anterior à #584 para estas mesmas entradas.
    assert chave_de_entrada(base) == (
        "c081547e59401d5735d4eb5290ac0b2e6c4ece91a6cbf4bec9a124901e55a1bf"
    )
    registro = RegistroDoFit("c" * 64, "calculado", ("ev-claim-a",))
    assert chave_de_entrada(replace(base, registro_do_fit=registro)) == (
        "f7e61023edea0ea13cd575108cdce195e93e36fce24f4fb316452862f888323e"
    )
    um = ResultadoDoCriterio("Um.", ATENDE, "ev-claim-a")
    dois = ResultadoDoCriterio("Dois.", NAO, "ev-claim-a")

    def chave(*lista, nota=5):
        return chave_de_entrada(
            replace(base, fit=replace(base.fit, nota=nota, criterios=lista))
        )

    chaves = [
        chave_de_entrada(base),
        chave(um, dois),
        chave(dois, um),
        chave(replace(um, texto="Outro."), dois),
        chave(replace(um, evidence_id="ev-outra"), dois),
        chave(um, nota=10),
    ]
    assert len(set(chaves)) == len(chaves)
    assert chave(um, dois) == chaves[1]


@pytest.mark.parametrize(
    ("situacoes", "sql"),
    [
        (
            (ATENDE, NAO),
            "UPDATE oportunidade_fit_criterio SET criterio = 'Outro.' WHERE posicao = 1",
        ),
        (
            (ATENDE, NAO),
            "UPDATE oportunidade_fit_criterio SET situacao = 'nao_atende'"
            " WHERE posicao = 1",
        ),
        (
            (ATENDE, NAO),
            "UPDATE oportunidade_fit_criterio SET evidence_id = 'ev-agenda'"
            " WHERE posicao = 1",
        ),
        ((ATENDE, NAO), "DELETE FROM oportunidade_fit_criterio WHERE posicao = 2"),
        ((ATENDE,), "DELETE FROM oportunidade_fit_criterio"),
    ],
    ids=["texto", "situacao", "evidencia", "uma-linha-a-menos", "todas-apagadas"],
)
def test_issue_584_criterio_adulterado_por_fora_nao_e_lido(banco, situacoes, sql):
    nota = 5 if len(situacoes) == 2 else 10
    banco.gravar(com_fit(banco, "pontuado", nota, criterios(*situacoes)), fit=FIT_3)
    adulterar(banco.pasta, "oportunidade_fit_criterio", sql)
    recusa(
        CodigoDaGravacao.LINHA_ADULTERADA,
        lambda: banco.servico.obter(WS_A, "op-1"),
    )


_NA_0021 = {"workspace_id": WS_A, "oportunidade_id": "op-1"}
_CLAIM_NA_0021 = {**_NA_0021, "marca": None, "motivo": None, "citado": 0}
# O que o código anterior à #584 gravou no esquema da 0021 para `banco.entrada()` com `PROPOSTA`.
_GRAVADA_NA_0021 = {
    "oportunidade": [
        {
            **_NA_0021,
            "alvo_tipo": "company",
            "alvo_id": "empresa-ws-a",
            "oferta_id": "oferta-1",
            "oferta_sha256": "bc44e2d9798f486897982fc3db25c630f2d434005621fbb8b6c9a55d1948fc1c",
            "chave_de_entrada": "e1dd745b7316890797138f45f405fff19dc8e4f5fac375972b077d872ef4ccdd",
            "chave_da_ia": COM_IA,
            "versao_regras": "1",
            "estado": "fundamentada",
            "motivos": '["completa"]',
            "criada_em": "2026-01-15T12:00:00+00:00",
            "conteudo_sha256": "61f84d7fd56c5388ea4dffd58b4afcb193477fe25bdc79cac3c6cc5ab121c194",
        }
    ],
    "oportunidade_fit": [
        {
            **_NA_0021,
            "estado": "pontuado",
            "nota": 7,
            "chave_do_fit": "c" * 64,
            "codigo": "calculado",
        }
    ],
    "oportunidade_fit_evidencia": [{**_NA_0021, "evidence_id": "ev-atendimento"}],
    "oportunidade_proposicao": [
        {
            **_NA_0021,
            "codigo": "proposta",
            "hipotese": "Atendimento manual.",
            "pergunta": "Como atendem hoje?",
            "condicoes": "[]",
        }
    ],
    "oportunidade_claim": [
        {
            **_CLAIM_NA_0021,
            "claim_id": "claim-agenda",
            "papel": "lacuna",
            "motivo": "desconhecido",
        },
        {
            **_CLAIM_NA_0021,
            "claim_id": "claim-atendimento",
            "papel": "sinal",
            "marca": "2bc478e3cb6c37e251f85fdc8b2d565c362f3c001e58b8029b1fb51aecc21399",
            "citado": 1,
        },
        {
            **_CLAIM_NA_0021,
            "claim_id": "claim-telefone",
            "papel": "sinal",
            "marca": "22736a302e4c42269a93e539e55d296555c169ab70aaafc78e34ee317ee4eb0d",
        },
    ],
    "oportunidade_claim_evidencia": [
        {**_NA_0021, "claim_id": "claim-atendimento", "evidence_id": "ev-atendimento"},
        {**_NA_0021, "claim_id": "claim-telefone", "evidence_id": "ev-telefone"},
    ],
    # A vigência fecha a análise: entra por último.
    "oportunidade_vigencia": [
        {
            "workspace_id": WS_A,
            "sequencia": 1,
            "oportunidade_id": "op-1",
            "em": "2026-01-15T12:00:00+00:00",
        }
    ],
}


def test_issue_584_analise_gravada_antes_da_0022_abre_sem_acusar_adulteracao(
    tmp_path, monkeypatch
):
    antigas = tmp_path / "ate-0021"
    shutil.copytree(sqlite_db.PASTA_MIGRACOES, antigas)
    for arquivo in (antigas / "transacional").glob("*.sql"):
        if arquivo.name >= "0022":
            arquivo.unlink()
    pasta = tmp_path / "banco"
    with monkeypatch.context() as codigo:
        codigo.setattr(sqlite_db, "PASTA_MIGRACOES", antigas)
        antes = Banco(pasta)
        antes.semear()
        antes.arm.fechar()
    with sql_direto(pasta, pragmas=True) as conexao:
        for tabela, linhas in _GRAVADA_NA_0021.items():
            for linha in linhas:
                conexao.execute(
                    f"INSERT INTO {tabela} ({', '.join(linha)})"  # noqa: S608 — nomes deste arquivo.
                    f" VALUES ({', '.join('?' * len(linha))})",
                    tuple(linha.values()),
                )
    depois = Banco(pasta)  # abre com as migrações de agora
    try:
        assert depois.contar("oportunidade_fit_criterio") == 0
        lida = depois.servico.obter(WS_A, "op-1").oportunidade
        assert (lida.fit_estado, lida.fit_nota, lida.fit_criterios) == (
            "pontuado",
            7,
            (),
        )
        # A mesma entrada é reconhecida como a análise que já existe.
        assert depois.gravar(proposicao=PROPOSTA).criada is False
    finally:
        depois.arm.fechar()
