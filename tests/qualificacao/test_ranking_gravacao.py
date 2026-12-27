"""Pesos e ranking gravados com histórico (#433). Banco sintético, sem rede e sem IA."""

import sqlite3
import threading
from decimal import Decimal

import pytest
from catalogo_sintetico import cnpj_sintetico
from qualificacao_gravada_suporte import (
    EMAIL,
    OFERTA,
    TELEFONE,
    VIZINHA,
    WS_A,
    WS_B,
    Banco,
    adulterar,
    sql_direto,
)

from raio_x.empresas import Alvo
from raio_x.erros import ErroPersistencia, ReferenciaInexistente, RegistroImutavel
from raio_x.ranking import (
    Candidato,
    CodigoDeRecusa,
    EstadoDaQualificacao,
    HistoricoDeRankings,
    Pesos,
    RankingPolicy,
    RankingRecusado,
    Referencia,
    TipoDeReferencia,
    Unidade,
    ValorDoComponente,
    VersaoDaQualificacao,
    VersaoDoIcp,
)

TABELAS = (
    "ranking_policy",
    "ranking_policy_ativacao",
    "ranking_result",
    "ranking_item",
    "ranking_vigencia",
)
AMBOS = pytest.mark.parametrize("pragmas", [True, False])
SHA = "e" * 64
CNPJ_DA_UNIDADE = cnpj_sintetico(327)
AGORA = "2026-01-15T12:00:00+00:00"


def servico(banco: Banco, prefixo: str = "r") -> HistoricoDeRankings:
    ids = iter(range(1, 100))
    return HistoricoDeRankings(
        banco.arm.rankings,
        agora=lambda: banco.agora,
        novo_id=lambda: f"{prefixo}-{next(ids)}",
    )


def candidato(alvo: Alvo, ws: str = WS_A, fit: int = 70, **trocas) -> Candidato:
    def valor(n: int, *ids: str) -> ValorDoComponente:
        referencias = tuple(Referencia(TipoDeReferencia.EVIDENCE, i) for i in ids)
        return ValorDoComponente(Decimal(n), referencias)

    dados = {
        "unidade": Unidade(ws, alvo, OFERTA),
        "estado": EstadoDaQualificacao.ACTIONABLE,
        "icp": VersaoDoIcp("icp-1", 1, True),
        "qualificacao": VersaoDaQualificacao("politica-1", 1),
        "fit": valor(fit, "ev-agenda"),
        "icp_opcional": valor(50),
        "forca_da_oportunidade": valor(60),
        "cobertura": valor(80),
    }
    return Candidato(**(dados | trocas))


@pytest.fixture
def coorte(banco):
    """Dois alvos `actionable` no Workspace A, com o id da qualificação de cada um."""
    qualificacoes = {}
    for alvo in (banco.alvo(), VIZINHA):
        registro = banco.qualificar(banco.entrada(alvo=alvo))
        qualificacoes[alvo] = registro.qualificacao.qualification_id
    candidatos = [candidato(banco.alvo()), candidato(VIZINHA, fit=100)]
    return banco, candidatos, qualificacoes


def gravar(coorte, s: HistoricoDeRankings | None = None):
    banco, candidatos, qualificacoes = coorte
    s = s or servico(banco)
    return s.gravar(WS_A, OFERTA, candidatos, qualificacoes=qualificacoes)


def _linhas(conexao: sqlite3.Connection, tabela: str) -> list[dict[str, object]]:
    cursor = conexao.execute(f"SELECT * FROM {tabela}")  # noqa: S608 — nome fixo do teste.
    nomes = [c[0] for c in cursor.description]
    return [dict(zip(nomes, x, strict=True)) for x in cursor.fetchall()]


def _tudo(banco: Banco) -> dict[str, list[dict[str, object]]]:
    return {t: _linhas(banco.arm.tx, t) for t in TABELAS}


def _inserir(conexao, tabela: str, linha: dict[str, object], verbo: str = "INSERT"):
    conexao.execute(
        f"{verbo} INTO {tabela} ({', '.join(linha)}) VALUES ({', '.join('?' * len(linha))})",  # noqa: S608
        tuple(linha.values()),
    )


# ------------------------------------------------------------------ pesos
def test_issue_433_primeira_vez_grava_e_ativa_40_25_20_15_como_sistema(banco):
    s = servico(banco)
    # Ler não grava.
    assert s.pesos_ativos(WS_A) is None
    assert banco.contar("ranking_policy") == 0
    politica = s.garantir_pesos_iniciais(WS_A)
    assert politica == RankingPolicy(
        WS_A,
        "pesos",
        1,
        Pesos(fit=40, icp_opcional=25, forca_da_oportunidade=20, cobertura=15),
    )
    assert s.garantir_pesos_iniciais(WS_A) == politica
    assert [(a.id, a.versao, a.autor) for a in s.ativacoes_dos_pesos(WS_A)] == [
        ("pesos", 1, "sistema")
    ]
    assert s.pesos_ativos(WS_B) is None


def _pesos(versao: int, fit: int, cobertura: int, ws: str = WS_A) -> RankingPolicy:
    pesos = Pesos(fit=fit, icp_opcional=0, forca_da_oportunidade=0, cobertura=cobertura)
    return RankingPolicy(ws, "pesos", versao, pesos)


def test_issue_433_pesos_iniciais_nao_passam_por_cima_de_pesos_ja_ativos(banco):
    s = servico(banco)
    assert s.gravar_pesos(_pesos(7, 100, 0))
    s.ativar_pesos(WS_A, "pesos", 7, autor="Pessoa")
    assert s.garantir_pesos_iniciais(WS_A).versao == 7
    assert len(s.ativacoes_dos_pesos(WS_A)) == 1


def test_issue_433_versao_dos_pesos_nao_muda_e_voltar_e_outra_ativacao(banco):
    s = servico(banco)
    assert s.gravar_pesos(_pesos(1, 100, 0))
    assert not s.gravar_pesos(_pesos(1, 100, 0))
    with pytest.raises(RegistroImutavel):
        s.gravar_pesos(_pesos(1, 0, 100))
    assert s.obter_pesos(WS_A, "pesos", 1) == _pesos(1, 100, 0)
    s.gravar_pesos(_pesos(2, 0, 100))
    for versao in (1, 1, 2, 1):
        s.ativar_pesos(WS_A, "pesos", versao, autor="Pessoa")
    assert [a.versao for a in s.ativacoes_dos_pesos(WS_A)] == [1, 2, 1]
    with pytest.raises(ReferenciaInexistente):
        s.ativar_pesos(WS_B, "pesos", 1, autor="Pessoa")


@pytest.mark.parametrize("autor", ["", "  ", "a" * 201, 3])
def test_issue_433_autor_invalido_nao_ativa(banco, autor):
    s = servico(banco)
    s.gravar_pesos(_pesos(1, 100, 0))
    with pytest.raises(RankingRecusado):
        s.ativar_pesos(WS_A, "pesos", 1, autor=autor)
    assert banco.contar("ranking_policy_ativacao") == 0
    assert s.ativar_pesos(WS_A, "pesos", 1, autor="a" * 200).autor == "a" * 200


def _linha_de_pesos(*pesos: object) -> dict[str, object]:
    nomes = ("fit", "icp_opcional", "forca_da_oportunidade", "cobertura")
    return {
        "workspace_id": WS_A,
        "policy_id": "sql",
        "versao": 1,
        "criado_em": AGORA,
    } | dict(zip(nomes, pesos, strict=True))


@pytest.mark.parametrize(
    "pesos",
    [(40, 25, 20, 14), (40, 25, 20, 16), (101, -1, 0, 0), (40.5, 24.5, 20, 15)],
)
def test_issue_433_pesos_que_nao_somam_100_sao_recusados(banco, pesos):
    with pytest.raises(RankingRecusado) as recusa:
        Pesos(
            fit=pesos[0],
            icp_opcional=pesos[1],
            forca_da_oportunidade=pesos[2],
            cobertura=pesos[3],
        )
    assert recusa.value.codigo is CodigoDeRecusa.PESOS_INVALIDOS
    with sql_direto(banco.pasta, pragmas=False) as conexao:
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            _inserir(conexao, "ranking_policy", _linha_de_pesos(*pesos))
        # Par oposto: soma 100.
        _inserir(conexao, "ranking_policy", _linha_de_pesos(40, 25, 20, 15))


# ------------------------------------------------------------------ ranking
def test_issue_433_grava_e_rele_o_ranking_com_pontos_em_texto(coorte):
    banco = coorte[0]
    registro = gravar(coorte)
    assert registro.criado
    resultado = registro.ranking.resultado
    assert [(c.posicao, c.unidade.alvo, str(c.nota)) for c in resultado.ordem] == [
        (1, VIZINHA, "76.50"),
        (2, banco.alvo(), "64.50"),
    ]
    assert registro.ranking.qualificacoes == coorte[2]
    assert servico(banco).vigente(WS_A, OFERTA) == registro.ranking
    assert servico(banco).obter(WS_B, registro.ranking.ranking_id) is None
    assert servico(banco).vigente(WS_B, OFERTA) is None
    assert sorted(x["pontos"] for x in _linhas(banco.arm.tx, "ranking_item")) == [
        "6450.0000",
        "7650.0000",
    ]


def test_issue_433_incompleto_fica_sem_posicao_e_nao_acionavel_fora(coorte):
    banco, (um, outro), qualificacoes = coorte
    s = servico(banco)
    fora = candidato(Alvo("company", "outra"), estado=EstadoDaQualificacao.PENDING)
    falta = candidato(outro.unidade.alvo, icp_opcional=None)
    registro = s.gravar(WS_A, OFERTA, [um, falta, fora], qualificacoes=qualificacoes)
    resultado = registro.ranking.resultado
    assert [c.posicao for c in resultado.ordem] == [1]
    assert [i.unidade for i in resultado.incompletos] == [falta.unidade]
    assert resultado.fora_da_ordem == ()
    assert banco.contar("ranking_item") == 2


def test_issue_433_mudar_pesos_cria_ranking_novo_e_o_anterior_continua(coorte):
    banco = coorte[0]
    s = servico(banco)
    qualificacoes = _linhas(banco.arm.tx, "qualification")
    primeiro = gravar(coorte, s).ranking
    s.gravar_pesos(_pesos(2, 0, 100))
    s.ativar_pesos(WS_A, "pesos", 2, autor="Pessoa")
    segundo = gravar(coorte, s).ranking
    assert segundo.ranking_id != primeiro.ranking_id
    assert s.historico(WS_A, OFERTA) == (primeiro, segundo)
    assert s.obter(WS_A, primeiro.ranking_id) == primeiro
    assert _linhas(banco.arm.tx, "qualification") == qualificacoes
    # Voltar aos pesos antigos não duplica: o primeiro volta a ser o vigente.
    s.ativar_pesos(WS_A, "pesos", 1, autor="Pessoa")
    de_novo = gravar(coorte, s)
    assert not de_novo.criado
    assert de_novo.ranking == primeiro
    assert s.historico(WS_A, OFERTA) == (segundo, primeiro)
    assert banco.contar("ranking_result") == 2


def test_issue_433_mesma_coorte_em_outra_ordem_grava_um_resultado(coorte):
    banco, candidatos, qualificacoes = coorte
    s = servico(banco)
    primeiro = gravar(coorte, s)
    segundo = s.gravar(WS_A, OFERTA, candidatos[::-1] * 2, qualificacoes=qualificacoes)
    assert (primeiro.criado, segundo.criado) == (True, False)
    assert primeiro.ranking == segundo.ranking
    assert banco.contar("ranking_result") == banco.contar("ranking_vigencia") == 1


def test_issue_433_duas_conexoes_ao_mesmo_tempo_gravam_um_resultado(coorte):
    banco, candidatos, qualificacoes = coorte
    barreira = threading.Barrier(2)
    saidas = []

    def rodar(prefixo: str) -> None:
        outro = Banco(banco.pasta, prefixo)
        try:
            barreira.wait(timeout=30)
            registro = servico(outro, prefixo).gravar(
                WS_A, OFERTA, candidatos, qualificacoes=qualificacoes
            )
            saidas.append((registro.criado, registro.ranking.ranking_id))
        finally:
            outro.arm.fechar()

    linhas = [threading.Thread(target=rodar, args=(p,)) for p in ("x", "y")]
    for t in linhas:
        t.start()
    for t in linhas:
        t.join(timeout=60)
    assert sorted(criado for criado, _ in saidas) == [False, True]
    assert len({i for _, i in saidas}) == 1
    assert banco.contar("ranking_result") == 1
    assert banco.contar("ranking_item") == 2
    assert banco.contar("ranking_policy_ativacao") == 1


@pytest.mark.parametrize(
    "tabela", ["ranking_item", "ranking_result", "ranking_vigencia"]
)
def test_issue_433_falha_no_meio_da_gravacao_nao_deixa_parte(coorte, tabela):
    banco = coorte[0]
    s = servico(banco)
    s.garantir_pesos_iniciais(WS_A)
    antes = _tudo(banco)
    banco.arm.tx.execute(
        f"CREATE TRIGGER cai BEFORE INSERT ON {tabela} BEGIN SELECT RAISE(ABORT, 'cai'); END"
    )
    with pytest.raises(ErroPersistencia):
        gravar(coorte, s)
    assert _tudo(banco) == antes


@pytest.mark.parametrize(
    "trocas",
    [
        {"candidatos": []},
        {"oferta_id": "outra-oferta"},
        {"workspace_id": WS_B},
        {"qualificacoes": {}},
    ],
)
def test_issue_433_entrada_invalida_nao_grava(coorte, trocas):
    banco, candidatos, qualificacoes = coorte
    pedido = {
        "workspace_id": WS_A,
        "oferta_id": OFERTA,
        "candidatos": candidatos,
        "qualificacoes": qualificacoes,
    } | trocas
    with pytest.raises(RankingRecusado):
        servico(banco).gravar(
            pedido["workspace_id"],
            pedido["oferta_id"],
            pedido["candidatos"],
            qualificacoes=pedido["qualificacoes"],
        )
    assert banco.contar("ranking_result") == banco.contar("ranking_item") == 0


def test_issue_433_linha_adulterada_e_recusada_na_leitura(coorte):
    banco = coorte[0]
    gravar(coorte)
    adulterar(banco.pasta, "ranking_item", "pontos = '9999.0000'")
    with pytest.raises(RankingRecusado) as recusa:
        servico(banco).vigente(WS_A, OFERTA)
    assert recusa.value.codigo is CodigoDeRecusa.LINHA_ADULTERADA


def test_issue_433_contato_usado_na_qualificacao_nao_vai_para_o_ranking(coorte):
    banco = coorte[0]
    gravar(coorte)
    # O contato está nos Claims que a qualificação citou.
    assert TELEFONE in str(list(banco.arm.tx.iterdump()))
    gravado = str(_tudo(banco))
    assert TELEFONE not in gravado
    assert EMAIL not in gravado


# ------------------------------------------------------------------ SQL direto
def _copia(banco: Banco) -> tuple[dict[str, object], dict[str, object]]:
    """Um item e um resultado válidos, com id novo, prontos para uma troca."""
    conexao = banco.arm.tx
    item = next(
        x for x in _linhas(conexao, "ranking_item") if x["alvo_id"] == VIZINHA.id
    )
    (resultado,) = _linhas(conexao, "ranking_result")
    novo = {"ranking_id": "r-sql"}
    return (
        item | novo | {"posicao": 1},
        resultado | novo | {"chave_da_coorte": SHA},
    )


def _so_no_b(banco: Banco) -> str:
    """Uma qualificação `actionable` que só existe no Workspace B."""
    registro = banco.qualificar(banco.entrada(WS_B))
    return registro.qualificacao.qualification_id


@AMBOS
def test_issue_433_copia_valida_por_sql_direto_entra(coorte, pragmas):
    banco = coorte[0]
    gravar(coorte)
    item, resultado = _copia(banco)
    with sql_direto(banco.pasta, pragmas=pragmas) as conexao:
        conexao.execute("BEGIN")
        _inserir(conexao, "ranking_item", item)
        _inserir(conexao, "ranking_result", resultado)
        conexao.execute("COMMIT")


@AMBOS
@pytest.mark.parametrize("estado", ["pending", "ineligible", "blocked"])
def test_issue_433_item_de_qualificacao_nao_acionavel_e_recusado(
    coorte, estado, pragmas
):
    banco = coorte[0]
    gravar(coorte)
    item, _ = _copia(banco)
    adulterar(
        banco.pasta,
        "qualification",
        f"estado = '{estado}'",
        f"qualification_id = '{item['qualification_id']}'",
    )
    with (
        sql_direto(banco.pasta, pragmas=pragmas) as conexao,
        pytest.raises(sqlite3.IntegrityError, match="referencia_inexistente"),
    ):
        _inserir(conexao, "ranking_item", item)


@AMBOS
@pytest.mark.parametrize(
    ("trocas", "motivo"),
    [
        ({"alvo_id": "empresa-ws-b"}, "alvo_inexistente"),
        ({"alvo_id": "empresa-ws-a"}, "referencia_inexistente"),
        ({"qualification_id": None}, "referencia_inexistente|NOT NULL"),
        ({"contribuicoes": '[{"referencias":[["evidence","ev-x"]]}]'}, "referencia_"),
        (
            {"contribuicoes": f'[{{"referencias":[["claim","{EMAIL}"]]}}]'},
            "referencia_",
        ),
    ],
)
def test_issue_433_item_de_outro_alvo_ou_referencia_e_recusado(
    coorte, trocas, motivo, pragmas
):
    banco = coorte[0]
    gravar(coorte)
    item, _ = _copia(banco)
    with (
        sql_direto(banco.pasta, pragmas=pragmas) as conexao,
        pytest.raises(sqlite3.IntegrityError, match=motivo),
    ):
        _inserir(conexao, "ranking_item", item | trocas)


@AMBOS
def test_issue_433_qualificacao_alvo_e_oferta_de_outro_workspace_sao_recusados(
    coorte, pragmas
):
    banco = coorte[0]
    gravar(coorte)
    do_b = _so_no_b(banco)
    do_a_outra = banco.qualificar(banco.entrada(oferta="oferta-a")).qualificacao
    do_b_outra = banco.qualificar(banco.entrada(WS_B, oferta="oferta-b"))
    assert do_a_outra and do_b_outra
    item, resultado = _copia(banco)
    with sql_direto(banco.pasta, pragmas=pragmas) as conexao:
        for trocas in (
            {"qualification_id": do_b, "alvo_id": "empresa-ws-b"},
            {"qualification_id": do_b},
        ):
            with pytest.raises(sqlite3.IntegrityError, match="_inexistente"):
                _inserir(conexao, "ranking_item", item | trocas)
        # Oferta que só o Workspace B qualificou.
        with pytest.raises(sqlite3.IntegrityError, match="referencia_inexistente"):
            _inserir(conexao, "ranking_result", resultado | {"oferta_id": "oferta-b"})
        # Oferta do próprio Workspace, mas não a do item.
        conexao.execute("BEGIN")
        _inserir(conexao, "ranking_item", item)
        with pytest.raises(sqlite3.IntegrityError, match="referencia_inexistente"):
            _inserir(conexao, "ranking_result", resultado | {"oferta_id": "oferta-a"})


@AMBOS
def test_issue_433_posicao_nula_so_com_incompleto(coorte, pragmas):
    banco = coorte[0]
    gravar(coorte)
    item, _ = _copia(banco)
    sem = {"posicao": None, "pontos": None, "nota": None}
    with sql_direto(banco.pasta, pragmas=pragmas) as conexao:
        for trocas in (sem, {"incompleto": 1}):
            with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
                _inserir(conexao, "ranking_item", item | trocas)
        for coluna, valor in (("pontos", "6450"), ("nota", "076.50")):
            with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
                _inserir(conexao, "ranking_item", item | {coluna: valor})
        # Par oposto. O item fica solto até a linha do resultado, daí a transação.
        conexao.execute("BEGIN")
        _inserir(conexao, "ranking_item", item | sem | {"incompleto": 1})


@AMBOS
def test_issue_433_posicoes_com_buraco_nao_fecham_o_ranking(coorte, pragmas):
    banco = coorte[0]
    gravar(coorte)
    item, resultado = _copia(banco)
    with sql_direto(banco.pasta, pragmas=pragmas) as conexao:
        conexao.execute("BEGIN")
        _inserir(conexao, "ranking_item", item | {"posicao": 2})
        with pytest.raises(sqlite3.IntegrityError, match="posicoes_incoerentes"):
            _inserir(conexao, "ranking_result", resultado)


@AMBOS
@pytest.mark.parametrize("tabela", TABELAS)
def test_issue_433_sql_direto_nao_altera_nem_apaga(coorte, tabela, pragmas):
    banco = coorte[0]
    gravar(coorte)
    antes = _tudo(banco)
    linha = antes[tabela][0]
    coluna = list(linha)[-1]
    with sql_direto(banco.pasta, pragmas=pragmas) as conexao:
        for sql in (
            f"UPDATE {tabela} SET {coluna} = {coluna}",  # noqa: S608
            f"DELETE FROM {tabela}",  # noqa: S608
        ):
            with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
                conexao.execute(sql)
        for verbo in ("INSERT OR REPLACE", "INSERT OR IGNORE"):
            with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
                _inserir(conexao, tabela, linha, verbo)
    assert _tudo(banco) == antes


# ------------------------------------------------------------------ ressalvas do #439 (#327)
def test_issue_327_pesos_trocados_durante_a_gravacao_nao_ficam_vigentes(
    coorte, monkeypatch
):
    banco = coorte[0]
    s = servico(banco)
    s.gravar_pesos(_pesos(2, 0, 100))
    gravar_no_banco = banco.arm.rankings.gravar_ranking

    def trocar_no_meio(*args):
        monkeypatch.undo()
        s.ativar_pesos(WS_A, "pesos", 2, autor="Pessoa")
        return gravar_no_banco(*args)

    monkeypatch.setattr(banco.arm.rankings, "gravar_ranking", trocar_no_meio)
    registro = gravar(coorte, s)
    assert registro.ranking.resultado.politica.versao == 2
    assert s.vigente(WS_A, OFERTA) == registro.ranking
    # O resultado com os pesos antigos não chegou a ser gravado.
    assert banco.contar("ranking_result") == 1


def test_issue_327_estabelecimento_claim_e_evidence_de_outro_workspace(coorte):
    banco = coorte[0]
    gravar(coorte)
    banco.arm.empresas.inserir_estabelecimento(
        WS_B,
        "unidade-b",
        "empresa-ws-b",
        CNPJ_DA_UNIDADE,
        None,
        AGORA,
    )
    (snapshot,) = banco.arm.tx.execute(
        "SELECT snapshot_id FROM snapshot WHERE workspace_id=?", (WS_B,)
    ).fetchone()
    banco.evidencias.registrar_evidencia(
        WS_B,
        snapshot_id=snapshot,
        trecho="sem agenda on-line",
        url_origem="https://example.com/",
        tipo="observado",
        evidence_id="ev-so-b",
    )
    item, _ = _copia(banco)

    def cita(tipo: str, ident: str) -> dict[str, object]:
        return {"contribuicoes": f'[{{"referencias":[["{tipo}","{ident}"]]}}]'}

    with sql_direto(banco.pasta, pragmas=False) as conexao:
        for trocas, motivo in (
            (
                {"alvo_tipo": "establishment", "alvo_id": "unidade-b"},
                "alvo_inexistente",
            ),
            (cita("claim", "empresa-ws-b-agenda"), "referencia_inexistente"),
            (cita("evidence", "ev-so-b"), "referencia_inexistente"),
        ):
            with pytest.raises(sqlite3.IntegrityError, match=motivo):
                _inserir(conexao, "ranking_item", item | trocas)


@AMBOS
def test_issue_327_item_novo_em_ranking_fechado_e_posicao_nula_sozinha(coorte, pragmas):
    banco = coorte[0]
    gravado = gravar(coorte).ranking
    item, _ = _copia(banco)
    with sql_direto(banco.pasta, pragmas=pragmas) as conexao:
        with pytest.raises(sqlite3.IntegrityError, match="registro_imutavel"):
            _inserir(
                conexao,
                "ranking_item",
                item | {"ranking_id": gravado.ranking_id, "posicao": 3},
            )
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            _inserir(conexao, "ranking_item", item | {"posicao": None})
