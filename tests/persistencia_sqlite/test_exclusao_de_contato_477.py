"""Exclusão do contato de um alvo (#477): o que sai dos bancos e o que fica. Só dados sintéticos."""

import gzip
import io
import json
import logging
import os
import shutil
import sqlite3
import zipfile
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from exclusao_suporte import (
    EMAIL,
    ESPERADO,
    FORA_DO_CENARIO,
    SEM_TROCA,
    IMPRESSOES,
    MARCAS,
    OFERTA,
    PAGINA_SOLTA,
    TEL,
    UNIDADE,
    WS_A,
    Banco,
    BancoLido,
    do_alvo,
    linhas,
    montar,
    onde_esta,
    resumos,
    retrato,
    sha,
    tem_contato,
)
from exclusao_suporte import palpites as calcular_palpites
from exportacao_suporte import SITE, VEDADA, WS_B
from saida_sintetica import (
    RODADA_B,
    _escrever,
    _lote,
    construir_saida,
    registro_verificado,
    sufixos_da_saida_sintetica,
    telefones,
)

from raio_x import cli, empresas
from raio_x.arquivos import gravar_json_resultado, ler_json_resultado
from raio_x.db import sqlite_exclusao as banco
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.db.sqlite_chaves import ChavesDeMarcaSqlite
from raio_x.db.sqlite_observacoes import ObservacoesSqlite
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.erros import (
    BancoOcupado,
    ContatoApagado,
    ConteudoApagado,
    ErroPersistencia,
    ExclusaoRecusada,
)
from raio_x.evidencias import EstadoClaim
from raio_x.execucao.exclusao_contato import apagar_contato, desfazer_exclusao
from raio_x.listas.bloqueio import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.listas.lista import EstadoDaQualificacao
from raio_x.listas.servico import ListasGravadas
from raio_x.lotes import HistoricoLotes
from raio_x.migracao_beta import WORKSPACE_BETA, carga, migrar
from raio_x.observacoes import ServicoObservacoes
from raio_x.oportunidades.briefing import MAXIMO_DE_MOTIVO
from raio_x.portfolio import Portfolio
from raio_x.qualificacao import Dado, Icp, Referencia, TipoDeReferencia
from raio_x.qualificacao.servico import HistoricoDeQualificacoes

# Formas dos contatos como apareceriam nos bytes dos arquivos (comparação sem caixa ASCII).
_BYTES = (
    b"5555-0199",
    b"55550199",
    b"5555-0177",
    b"55550177",
    "５５５５－０１９９".encode(),
    EMAIL.encode(),
    b"atendimento%40loja",
    b"atendimento arroba loja",
)
_UNIDADE = Alvo("establishment", UNIDADE)  # também tinha o telefone, no endereço


@pytest.fixture(scope="module")
def modelo(tmp_path_factory):
    saida = tmp_path_factory.mktemp("modelo")
    return saida, montar(saida)


@pytest.fixture
def saida(modelo, tmp_path):
    destino = tmp_path / "saida"
    shutil.copytree(modelo[0], destino)
    return destino


@pytest.fixture
def alvo(modelo):
    return modelo[1]


def apagar(saida, alvo, **trocas):
    return apagar_contato(
        saida, WS_A, alvo, **{"autor": "Pessoa", "confirmar": True, **trocas}
    )


def _consulta(saida, sql, *parametros):
    with closing(sqlite3.connect(saida / "banco" / "sift.sqlite3")) as con:
        con.row_factory = sqlite3.Row
        return [dict(x) for x in con.execute(sql, parametros).fetchall()]


def _registros(saida):
    return _consulta(saida, "SELECT * FROM exclusao_de_contato ORDER BY alvo_id")


def _guardadas(saida) -> set[str]:
    """O SHA-256 das páginas guardadas."""
    with closing(sqlite3.connect(saida / "banco" / "snapshots.sqlite3")) as con:
        return {x for (x,) in con.execute("SELECT sha256 FROM conteudo")}


def _chave(saida, alvo, ws=WS_A):
    achadas = _consulta(
        saida,
        "SELECT chave FROM chave_de_marca WHERE workspace_id = ? AND alvo_id = ?",
        ws,
        alvo.id,
    )
    return achadas[0]["chave"] if achadas else None


def _nos_bytes(pasta: Path) -> set[bytes]:
    return {
        agulha
        for caminho in pasta.iterdir()
        for agulha in _BYTES
        if agulha in caminho.read_bytes().lower()
    }


def _conjunto(saida) -> set[str]:
    return {
        json.dumps([banco, tabela, linha], sort_keys=True, default=repr)
        for banco, tabela, linha in linhas(saida / "banco")
    }


# ---------------------------------------------------------------------- critérios


def test_varredura_apaga_o_contato_de_todas_as_tabelas(saida, alvo):
    assert onde_esta(saida / "banco") == ESPERADO
    solta = sha(PAGINA_SOLTA.decode())  # tem o contato e nenhum Snapshot a cita
    assert solta in _guardadas(saida)
    assert not _consulta(saida, "SELECT 1 FROM snapshot WHERE sha256 = ?", solta)

    feito = apagar(saida, alvo)

    assert onde_esta(saida / "banco") == set()
    assert solta not in _guardadas(saida)
    assert (feito.confirmado, feito.bloqueios) == (True, 0)
    assert feito.outros_alvos == (_UNIDADE,)
    assert feito.registros > 0 and feito.paginas >= 2
    registros = _registros(saida)
    assert [(r["alvo_id"], r["autor"]) for r in registros] == [
        (alvo.id, "Pessoa"),
        (UNIDADE, "Pessoa"),
    ]
    assert all(r["concluida_em"] and r["desfeita_em"] is None for r in registros)


def test_nenhum_resto_nos_bytes_dos_arquivos(saida, alvo):
    assert _nos_bytes(saida / "banco") >= {b"5555-0199", EMAIL.encode()}

    apagar(saida, alvo)

    assert _nos_bytes(saida / "banco") == set()


def test_nenhum_resumo_permite_conferir_um_palpite(saida, alvo):
    palpites = calcular_palpites(saida / "banco")
    antes = {(t, c) for t, c, h in resumos(saida / "banco") if h in palpites}
    assert antes >= {
        ("claim_evidence", "trecho_sha256"),
        ("claim_evidence_ref", "valor_sha256"),
        ("grafo_descarte", "recurso_sha256"),
        ("run_event", "carga"),
    }
    compostos = do_alvo(saida / "banco", alvo.id, MARCAS + IMPRESSOES)
    assert {nome for nome, _ in compostos} == {
        "marca_claim",
        "marca_evidencia",
        "chave_da_entrada",
        "qualificacao",
        "chave_de_entrada",
        "oportunidade",
        "fit",
        "briefing",
    }

    apagar(saida, alvo)

    assert [x for x in resumos(saida / "banco") if x[2] in palpites] == []
    assert compostos & do_alvo(saida / "banco", alvo.id, MARCAS + IMPRESSOES) == set()
    assert _chave(saida, alvo) is None


def test_sem_confirmar_so_conta_e_nada_muda(saida, alvo):
    antes = retrato(saida / "banco")

    previa = apagar(saida, alvo, confirmar=False)

    assert retrato(saida / "banco") == antes
    assert (previa.confirmado, previa.ja_excluido) == (False, False)
    feito = apagar(saida, alvo)
    assert (previa.registros, previa.paginas) == (feito.registros, feito.paginas)


@pytest.mark.parametrize("confirmar", [False, True])
def test_com_outra_conexao_o_comando_recusa_e_nada_muda(saida, alvo, confirmar):
    outra = ArmazenamentoSqlite.abrir(saida / "banco")
    try:
        antes = retrato(saida / "banco")
        with pytest.raises(BancoOcupado, match="Pare a aplicação"):
            apagar(saida, alvo, confirmar=confirmar)
        assert retrato(saida / "banco") == antes
    finally:
        outra.fechar()
    assert onde_esta(saida / "banco") == ESPERADO


def test_falha_antes_do_fim_deixa_valores_e_chave(saida, alvo, monkeypatch):
    chave = _chave(saida, alvo)
    original = ChavesDeMarcaSqlite.apagar

    def apaga_e_falha(self, *args):
        original(self, *args)
        raise OSError("falha injetada")

    monkeypatch.setattr(ChavesDeMarcaSqlite, "apagar", apaga_e_falha)
    with pytest.raises(ErroPersistencia, match="OSError"):
        apagar(saida, alvo)

    assert onde_esta(saida / "banco") == ESPERADO
    assert chave is not None and _chave(saida, alvo) == chave
    assert _registros(saida) == []


def test_queda_entre_os_bancos_e_repetir_conclui(saida, alvo, monkeypatch):
    def cai(*_args, **_kwargs):
        raise OSError("queda")

    monkeypatch.setattr(ObservacoesSqlite, "descartar_por_exclusao", cai)
    with pytest.raises(ErroPersistencia, match="OSError"):
        apagar(saida, alvo)
    monkeypatch.undo()

    assert [r["concluida_em"] for r in _registros(saida)] == [None, None]
    assert onde_esta(saida / "banco") == {("snapshots", "conteudo", "dados")}
    arm = ArmazenamentoSqlite.abrir(saida / "banco")
    assert (alvo.tipo, alvo.id) in arm.evidencias.listar_alvos_apagados(WS_A)
    arm.fechar()

    feito = apagar(saida, alvo)

    assert onde_esta(saida / "banco") == set()
    assert all(r["concluida_em"] for r in _registros(saida)) and feito.confirmado


@pytest.mark.parametrize(
    "queda", ["entre-os-bancos", "antes-das-snapshots", "antes-do-transacional"]
)
def test_477_repetir_depois_de_queda_nao_deixa_o_contato_nos_bytes(
    saida, alvo, monkeypatch, queda
):
    compactar = banco.compactar
    interrompido = {
        "antes-das-snapshots": "snapshots.sqlite3",
        "antes-do-transacional": "sift.sqlite3",
    }.get(queda)

    def cai(*_args, **_kwargs):
        raise OSError("queda")

    def cai_neste_arquivo(conexao):
        if conexao.execute("PRAGMA database_list").fetchone()[2].endswith(interrompido):
            cai()
        compactar(conexao)

    if interrompido is None:
        monkeypatch.setattr(ObservacoesSqlite, "descartar_por_exclusao", cai)
    else:
        monkeypatch.setattr(banco, "compactar", cai_neste_arquivo)
    with pytest.raises(ErroPersistencia, match="OSError"):
        apagar(saida, alvo)
    monkeypatch.undo()

    apagar(saida, alvo)

    # Lidos antes de qualquer outra conexão, que mexeria nos arquivos.
    assert _nos_bytes(saida / "banco") == set()


def test_repetir_depois_de_concluido_nao_muda_nada(saida, alvo):
    apagar(saida, alvo)
    antes = _conjunto(saida)

    repetido = apagar(saida, alvo)

    assert repetido.ja_excluido and _conjunto(saida) == antes


def test_par_oposto_fica_identico_com_a_chave(saida, alvo):
    b = Banco(saida / "banco", "b")
    b.semear(WS_B, valores={"telefone": TEL, "email": EMAIL})
    b.arm.chaves_de_marca.obter_ou_criar(WS_B, "company", b.alvo(WS_B).id)
    outro = b.alvo(nome="outra")

    def lidas(banco):
        return (
            banco.qualificacoes.vigente(WS_A, outro, OFERTA),
            banco.oportunidades.vigente(WS_A, outro, OFERTA),
        )

    antes_outro = lidas(b)
    b.arm.fechar()
    antes = _conjunto(saida)

    apagar(saida, alvo)

    mudadas = antes - _conjunto(saida)
    assert mudadas
    assert [m for m in mudadas if '"ws-b"' in m or "outra-ws-a" in m] == []
    assert _chave(saida, b.alvo(WS_B), WS_B) and _chave(saida, outro)
    b = BancoLido(saida / "banco", "c")
    assert lidas(b) == antes_outro
    b.arm.fechar()


def test_o_resto_continua_legivel(saida, alvo):
    apagar(saida, alvo)

    b = BancoLido(saida / "banco", "c")
    empresa = b.arm.empresas.obter_company(WS_A, alvo.id)
    assert empresa["nome"] == "Padaria Sintética, fone [contato apagado]"
    qualificacoes = b.qualificacoes.historico(WS_A, alvo, OFERTA)
    analises = b.oportunidades.historico(WS_A, alvo, OFERTA)
    assert qualificacoes and analises
    assert b.oportunidades.vigente(WS_A, alvo, OFERTA).briefing.versao == 2
    assert b.qualificacoes.vigente(WS_A, alvo, OFERTA)
    assert b.rankings.vigente(WS_A, OFERTA)
    resumos, _ = b.exportacoes.historico(WS_A, limite=10)
    assert resumos and b.exportacoes.obter(WS_A, resumos[0].export_id)
    for campo in ("telefone", "email", "cadastro", "cnae_principal"):
        situacao = b.evidencias.situacao(
            WS_A, f"{alvo.id}-{campo}", prazo=timedelta(days=10)
        )
        esperado = "[contato apagado]" if campo in ("telefone", "email") else None
        assert situacao.valor_vigente == (esperado or situacao.claim.valor)
        assert situacao.estado is not EstadoClaim.CONFLITANTE
    b.arm.fechar()


def test_477_o_que_o_pedido_restringe_nao_restringe_a_fonte_inteira(saida, alvo):
    """A fonte com alguma Evidence restrita é restrita por inteiro (#200). A que o pedido fechou
    era aberta e não conta; a que já era restrita continua contando."""
    b = Banco(saida / "banco", "b")
    vizinha = b.semear(
        nome="vedada",
        valores={"telefone": TEL},
        politicas={"telefone": VEDADA},
        dominio="example.org",
    )
    assert b.arm.exportacoes.politicas_com_evidencia_restrita(WS_A) == [VEDADA]
    b.arm.fechar()

    feito = apagar(saida, alvo)

    assert vizinha in feito.outros_alvos
    b = BancoLido(saida / "banco", "c")
    assert b.arm.exportacoes.politicas_com_evidencia_restrita(WS_A) == [VEDADA]
    b.arm.fechar()


def _citar(
    b, claim_id: str, frase: str, politica: str, *, vincular: bool = True
) -> str:
    """Uma Evidence com esta frase, lida de uma fonte e, se pedido, ligada ao Claim."""
    observacoes = ServicoObservacoes(b.arm.observacoes)
    empresas_ = ServicoEmpresas(b.arm.empresas, novo_id=lambda: "sem-uso")
    recurso = empresas_.registrar_recurso(WS_A, "dominio", "example.org").entidade
    ocorrencia = observacoes.registrar_ocorrencia(
        WS_A,
        recurso,
        fonte="site",
        referencia_de_origem=f"https://example.org/{claim_id}",
        execucao=f"exec-{claim_id}",
        politica_fonte=politica,
    ).entidade
    snapshot = observacoes.registrar_snapshot(
        WS_A, ocorrencia, f"<p>{frase}</p>".encode(), capturado_em=b.agora
    ).entidade
    evidence_id = f"frase-{claim_id}"
    b.evidencias.registrar_evidencia(
        WS_A,
        snapshot_id=snapshot.snapshot_id,
        trecho=frase,
        url_origem="https://example.org/",
        tipo="observado",
        evidence_id=evidence_id,
    )
    if vincular:
        b.evidencias.vincular(WS_A, claim_id, evidence_id)
    return evidence_id


_DO_GATE = {"chave_da_entrada", "marca_evidencia"}
_DA_ANALISE = {"chave_de_entrada", "fit"}


@pytest.mark.parametrize(
    ("ligada", "citada", "mudam"),
    [
        (True, True, _DO_GATE | _DA_ANALISE),
        (False, True, _DO_GATE),
        (True, False, _DA_ANALISE),
    ],
)
def test_477_copia_restrita_da_mesma_frase_nao_guarda_o_resumo_dela(
    saida, alvo, ligada, citada, mudam
):
    """A frase com o telefone, aberta no alvo e restrita (#200) em outra empresa: o resumo sai das
    duas linhas e do que a outra juntou com ele, num gate ou numa análise. O resto dela fica."""
    frase = f"Ligue {TEL}"
    b = Banco(saida / "banco", "t")
    outra = b.alvo(nome="outra")
    _citar(b, f"{alvo.id}-canal_de_atendimento", frase, SITE)
    restrita = _citar(b, f"{outra.id}-cnae_principal", frase, VEDADA, vincular=ligada)
    if citada:
        referencia = Referencia(TipoDeReferencia.EVIDENCE, restrita, sha(frase))
        b.qualificar(WS_A, outra, abordagem=Dado(OFERTA, True, (referencia,)))
    b.arm.fechar()
    palpites = calcular_palpites(saida / "banco")
    assert sha(frase) in palpites
    antes = do_alvo(saida / "banco", outra.id, MARCAS)

    feito = apagar(saida, alvo)

    assert outra not in feito.outros_alvos
    assert [x for x in resumos(saida / "banco") if x[2] in palpites] == []
    assert {n for n, _ in antes - do_alvo(saida / "banco", outra.id, MARCAS)} == mudam
    [linha] = _consulta(
        saida,
        "SELECT trecho, trecho_sha256 FROM claim_evidence WHERE evidence_id = ?",
        restrita,
    )
    assert linha["trecho"] is None
    if citada:
        [marca] = _consulta(
            saida,
            "SELECT marca FROM gate_result_evidencia WHERE evidence_id = ?",
            restrita,
        )
        assert marca["marca"] == linha["trecho_sha256"]


def test_477_marcador_nao_vira_contato_ilegivel_na_lista(saida, alvo):
    """Depois de desfazer, o marcador que ficou no Claim antigo não trava o Lead na lista."""
    apagar(saida, alvo)
    desfazer_exclusao(saida, WS_A, alvo, autor="Pessoa")
    acionavel = SimpleNamespace(estado=EstadoDaQualificacao.ACTIONABLE)

    b = BancoLido(saida / "banco", "c")
    listas = ListasGravadas(b.arm.listas, vigente=lambda *_: acionavel)
    (lista,) = listas.listas(WS_A, limite=5).itens
    projecao = listas.projetar_ordenada(WS_A, lista.list_id)
    b.arm.fechar()

    assert projecao.nao_conferidos == ()
    assert [lead.vinculo.chave.alvo for lead, _ in projecao.acionaveis] == [alvo]


def test_bloqueio_existente_continua_valendo(saida, alvo):
    b = Banco(saida / "banco", "b")
    b.listas.bloquear(
        WS_A,
        TipoDeBloqueio.TELEFONE,
        TEL,
        MotivoDoBloqueio.PEDIDO_DO_CONTATO,
        autor="Pessoa",
    )
    antes = b.bloqueios(WS_A)
    b.arm.fechar()

    feito = apagar(saida, alvo)

    b = Banco(saida / "banco", "c")
    assert feito.bloqueios == 1 and b.bloqueios(WS_A) == antes
    b.arm.fechar()


def test_contato_e_chave_nao_aparecem_em_saida_log_nem_erro(
    saida, alvo, monkeypatch, capsys, caplog
):
    caplog.set_level(logging.DEBUG)
    chave = _chave(saida, alvo)
    registrado = io.StringIO()
    original = ChavesDeMarcaSqlite.apagar

    def falha(self, *args):
        original(self, *args)
        raise ValueError(f"invalid literal: {TEL!r}")

    monkeypatch.setattr(ChavesDeMarcaSqlite, "apagar", falha)
    with pytest.raises(ErroPersistencia, match="ValueError") as erro:
        apagar(saida, alvo)
    registrado.write(repr(erro.value) + str(erro.value))
    monkeypatch.undo()
    registrado.write(repr(apagar(saida, alvo, confirmar=False)))
    registrado.write(repr(apagar(saida, alvo)))
    saidas = capsys.readouterr()
    texto = registrado.getvalue() + saidas.out + saidas.err + caplog.text

    assert not tem_contato(texto)
    assert chave.hex() not in texto and repr(chave) not in texto


def test_autor_ou_alvo_invalido_recusa_antes_de_qualquer_escrita(saida, alvo):
    antes = retrato(saida / "banco")
    for trocas in ({"autor": "  "}, {"autor": "x" * 201}):
        with pytest.raises(ExclusaoRecusada, match="autor"):
            apagar(saida, alvo, **trocas)
    for invalido in (
        type(alvo)("company", "nao-existe"),
        type(alvo)("pessoa", alvo.id),
    ):
        with pytest.raises(ExclusaoRecusada, match="Alvo"):
            apagar(saida, invalido)
    with pytest.raises(ExclusaoRecusada, match="não tem exclusão"):
        desfazer_exclusao(saida, WS_A, alvo, autor="Pessoa")
    # No limite de caracteres o autor é aceito.
    assert not apagar(saida, alvo, confirmar=False, autor="x" * 200).confirmado
    assert retrato(saida / "banco") == antes


@pytest.mark.parametrize(
    "autor", ["Pessoa (31) 5555-0111", "Pessoa pessoa@example.org"]
)
def test_477_autor_com_telefone_ou_email_de_qualquer_um_e_recusado(saida, alvo, autor):
    antes = retrato(saida / "banco")
    with pytest.raises(ExclusaoRecusada, match="O autor não pode conter"):
        apagar(saida, alvo, autor=autor)
    assert retrato(saida / "banco") == antes

    apagar(saida, alvo)
    depois = retrato(saida / "banco")
    with pytest.raises(ExclusaoRecusada, match="O autor não pode conter"):
        desfazer_exclusao(saida, WS_A, alvo, autor=autor)
    assert retrato(saida / "banco") == depois
    desfazer_exclusao(saida, WS_A, alvo, autor="Pessoa")


def test_477_autor_com_o_contato_do_alvo_fora_do_formato_e_recusado(saida, alvo):
    """Um e-mail gravado sem o ponto no domínio não se reconhece solto, mas é o do alvo."""
    b = Banco(saida / "banco")
    observacoes = ServicoObservacoes(b.arm.observacoes)
    recurso = ServicoEmpresas(b.arm.empresas).registrar_recurso(
        WS_A, "dominio", "example.com"
    )
    ocorrencia = observacoes.registrar_ocorrencia(
        WS_A,
        recurso.entidade,
        fonte="site",
        referencia_de_origem="https://example.com/balcao",
        execucao="exec-balcao",
        politica_fonte=SITE,
    ).entidade
    snapshot = observacoes.registrar_snapshot(
        WS_A, ocorrencia, b"<p>balcao</p>", capturado_em=b.agora
    ).entidade
    observacoes.registrar_observacao(
        WS_A,
        snapshot=snapshot,
        ocorrencia=ocorrencia,
        recurso=recurso.entidade,
        campo="email",
        valor="balcao@padaria",
        versao_extracao="v1",
        lido_em=b.agora,
        alvo=alvo,
    )
    b.arm.fechar()

    antes = retrato(saida / "banco")
    with pytest.raises(ExclusaoRecusada, match="O autor não pode conter"):
        apagar(saida, alvo, autor="Pessoa balcao@padaria")
    assert retrato(saida / "banco") == antes
    assert apagar(saida, alvo).confirmado


def test_477_a_confirmacao_de_site_basta_para_a_pagina_e_o_site_serem_da_unidade():
    """O pedido de confirmar pode citar um trecho sem Claim (#372): a ligação é a confirmação."""
    confirmacao = {
        "confirmacao_id": "c-1",
        "establishment_id": "u-1",
        "evidence_id": "ev-1",
        "dominio": "example.net",
    }
    evidencia = {"evidence_id": "ev-1", "snapshot_id": "s-1", "observation_id": None}
    pagina = {"snapshot_id": "s-1", "occurrence_id": "o-1", "sha256": "a" * 64}
    tabelas = {
        nome: banco.Tabela(pk=(), chaves=frozenset(), limites={}, linhas=[linha])
        for nome, linha in (
            ("confirmacao_de_site", confirmacao),
            ("claim_evidence", evidencia),
            ("snapshot", pagina),
        )
    }
    unidade = ("establishment", "u-1")
    assert banco.donos_das_paginas(tabelas) == {"a" * 64: {unidade}}
    assert banco.sites_dos_alvos(tabelas, {unidade: ()}, ()) == {
        unidade: {"example.net"}
    }

    desfeita = {"confirmacao_id": "c-1"}
    tabelas["confirmacao_de_site_desfeita"] = banco.Tabela(
        pk=(), chaves=frozenset(), limites={}, linhas=[desfeita]
    )
    assert banco.donos_das_paginas(tabelas) == {"a" * 64: set()}
    assert banco.sites_dos_alvos(tabelas, {unidade: ()}, ()) == {unidade: set()}


def test_477_a_chave_de_quem_perde_o_contato_junto_tambem_sai(saida, alvo):
    with ArmazenamentoSqlite.abrir(saida / "banco") as arm:
        arm.chaves_de_marca.obter_ou_criar(WS_A, _UNIDADE.tipo, _UNIDADE.id)
    assert _chave(saida, alvo) and _chave(saida, _UNIDADE)

    apagar(saida, alvo)

    assert (_chave(saida, alvo), _chave(saida, _UNIDADE)) == (None, None)


def test_477_pagina_sem_referencia_guardada_agora_tambem_sai(saida, alvo):
    """A coleta recém-feita não espera o prazo da retenção."""
    recente = f"<p>Acabou de chegar: {TEL}</p>"
    with ArmazenamentoSqlite.abrir(saida / "banco") as arm:
        arm.observacoes.gravar_conteudo(
            WS_A, sha(recente), recente.encode(), datetime.now(UTC).isoformat()
        )
    assert sha(recente) in _guardadas(saida)

    apagar(saida, alvo)

    assert sha(recente) not in _guardadas(saida)


def test_477_tabela_nova_precisa_entrar_no_cenario_ou_ser_justificada(saida):
    existentes = set()
    for nome in ("sift", "snapshots"):
        with closing(sqlite3.connect(saida / "banco" / f"{nome}.sqlite3")) as con:
            consulta = "SELECT name FROM sqlite_master WHERE type = 'table'"
            existentes |= {(nome, tabela) for (tabela,) in con.execute(consulta)}
    no_cenario = {(nome, tabela) for nome, tabela, _ in ESPERADO}

    assert existentes == no_cenario | FORA_DO_CENARIO
    assert not no_cenario & FORA_DO_CENARIO


def test_477_tabela_que_nunca_aceita_a_troca_precisa_dizer_o_que_guarda(saida):
    sem_troca = set()
    for nome in ("sift", "snapshots"):
        with closing(sqlite3.connect(saida / "banco" / f"{nome}.sqlite3")) as con:
            consulta = "SELECT tbl_name, sql FROM sqlite_master WHERE type = 'trigger'"
            de_update = {}
            for tabela, sql in con.execute(consulta):
                if "UPDATE" in sql.split("BEGIN")[0]:
                    de_update.setdefault(tabela, []).append(sql)
        # A passagem da exclusão é o gatilho que consulta o registro dela (`0020`).
        sem_troca |= {
            (nome, tabela)
            for tabela, gatilhos in de_update.items()
            if not any("FROM exclusao_de_contato AS e" in sql for sql in gatilhos)
        }

    assert sem_troca == set(SEM_TROCA)


def test_banco_com_migracao_pendente_recusa_sem_migrar(saida, alvo):
    with closing(sqlite3.connect(saida / "banco" / "sift.sqlite3")) as con:
        con.execute("DELETE FROM schema_migracao WHERE versao LIKE '0020%'")
        con.commit()
    antes = retrato(saida / "banco")

    with pytest.raises(ExclusaoRecusada, match="migraç"):
        apagar(saida, alvo)

    assert retrato(saida / "banco") == antes


def test_desfazer_libera_e_nova_chave_nasce(saida, alvo):
    antiga = _chave(saida, alvo)
    apagar(saida, alvo)

    desfazer_exclusao(saida, WS_A, alvo, autor="Outra Pessoa")

    liberado, outro = _registros(saida)
    assert (liberado["desfeita_por"], bool(liberado["desfeita_em"])) == (
        "Outra Pessoa",
        True,
    )
    assert outro["desfeita_em"] is None  # liberar um não libera o outro
    arm = ArmazenamentoSqlite.abrir(saida / "banco")
    assert arm.evidencias.listar_alvos_apagados(WS_A) == {("establishment", UNIDADE)}
    nova = arm.chaves_de_marca.obter_ou_criar(WS_A, alvo.tipo, alvo.id)
    arm.fechar()
    assert nova != antiga
    assert onde_esta(saida / "banco") == set()


def test_477_alvo_sem_contato_gravado_tambem_fica_excluido(saida):
    sem = Alvo("company", "c-sem-contato")
    with ArmazenamentoSqlite.abrir(saida / "banco") as arm:
        ServicoEmpresas(arm.empresas).registrar_company(
            WS_A, "Sem Contato Ltda", company_id=sem.id
        )

    feito = apagar(saida, sem)

    assert (feito.registros, feito.outros_alvos, feito.ja_excluido) == (0, (), False)
    assert [r["alvo_id"] for r in _registros(saida)] == [sem.id]
    assert apagar(saida, sem).ja_excluido


# ---------------------------------------------------------------- a página apagada

_PAGINA_DO_ALVO = b"<p>+55 11 5555-0199</p>"  # a que `montar` grava para o alvo
_DIVIDIDA = b"<p>Outra Loja, fone +55 11 5555-0199</p>"
_FONE_NOVO = b"<p>+55 11 5555-0177</p>"


def _outra(saida) -> Alvo:
    b = Banco(saida / "banco")
    try:
        return b.alvo(nome="outra")
    finally:
        b.arm.fechar()


def _ler_pagina(saida, conteudo, *, nome, de=None, telefone="+55 11 5555-0199"):
    """Uma leitura nova com estes bytes; com `de`, o telefone lido nela é desse alvo."""
    b = Banco(saida / "banco")
    try:
        observacoes = ServicoObservacoes(b.arm.observacoes)
        empresas_ = ServicoEmpresas(b.arm.empresas, novo_id=lambda: "sem-uso")
        recurso = empresas_.registrar_recurso(WS_A, "dominio", "example.net").entidade
        ocorrencia = observacoes.registrar_ocorrencia(
            WS_A,
            recurso,
            fonte="site",
            referencia_de_origem=f"https://example.net/{nome}",
            execucao=f"exec-{nome}",
            politica_fonte=SITE,
        ).entidade
        snapshot = observacoes.registrar_snapshot(
            WS_A, ocorrencia, conteudo, capturado_em=b.agora
        ).entidade
        if de is not None:
            observacoes.registrar_observacao(
                WS_A,
                snapshot=snapshot,
                ocorrencia=ocorrencia,
                recurso=recurso,
                campo="telefone",
                valor=telefone,
                versao_extracao="v1/site",
                lido_em=b.agora,
                alvo=de,
                observation_id=f"obs-{nome}",
            )
    finally:
        b.arm.fechar()


@pytest.mark.parametrize("outra_ja_apagada", [False, True])
def test_477_pagina_de_contato_dividido_fica_presa_a_cada_alvo(
    saida, alvo, outra_ja_apagada
):
    """Desfazer um alvo não solta a página em que outro também perdeu o contato."""
    outra = _outra(saida)
    if outra_ja_apagada:
        apagar(saida, outra)
    _ler_pagina(saida, _DIVIDIDA, nome="dividida", de=outra)

    assert set(apagar(saida, alvo).outros_alvos) == {outra, _UNIDADE}
    desfazer_exclusao(saida, WS_A, alvo, autor="Pessoa")
    desfazer_exclusao(saida, WS_A, _UNIDADE, autor="Pessoa")

    for i, pagina in enumerate((_PAGINA_DO_ALVO, _DIVIDIDA)):
        with pytest.raises(ContatoApagado):
            _ler_pagina(saida, pagina, nome=f"presa-{i}")
    desfazer_exclusao(saida, WS_A, outra, autor="Pessoa")
    _ler_pagina(saida, _DIVIDIDA, nome="liberada")


def test_477_apagar_de_novo_nao_solta_a_pagina_da_vez_anterior(saida, alvo):
    apagar(saida, alvo)
    # Sem o registro de nenhum alvo, só a exclusão nova segura a página que já saiu.
    desfazer_exclusao(saida, WS_A, alvo, autor="Pessoa")
    desfazer_exclusao(saida, WS_A, _UNIDADE, autor="Pessoa")
    _ler_pagina(
        saida, _FONE_NOVO, nome="fone-novo", de=alvo, telefone="+55 11 5555-0177"
    )

    apagar(saida, alvo)

    for i, pagina in enumerate((_PAGINA_DO_ALVO, _FONE_NOVO)):
        with pytest.raises(ContatoApagado):
            _ler_pagina(saida, pagina, nome=f"presa-{i}")


def test_477_repetir_a_mesma_leitura_depois_de_desfazer_nao_estoura(saida, alvo):
    """Uma leitura retomada repete a ocorrência: não falha, e os bytes não voltam."""
    _ler_pagina(saida, _PAGINA_DO_ALVO, nome="mesma")
    apagar(saida, alvo)
    desfazer_exclusao(saida, WS_A, alvo, autor="Pessoa")
    desfazer_exclusao(saida, WS_A, _UNIDADE, autor="Pessoa")

    _ler_pagina(saida, _PAGINA_DO_ALVO, nome="mesma")

    assert sha(_PAGINA_DO_ALVO.decode()) not in _guardadas(saida)


def _grande(telefone_em: int | None = None) -> str:
    """Uma página maior que o teto de leitura do export (#530), com o telefone nesta posição."""
    texto = "<p>" + "a " * 200_000
    if telefone_em is None:
        return texto
    return texto[:telefone_em] + " +55 11 5555-0199 " + texto[telefone_em:]


def test_477_pagina_maior_que_o_teto_do_export_sai_so_se_tiver_o_contato(saida, alvo):
    """O export conta como contato o que é grande demais para ler; aqui se lê por partes."""
    from raio_x.execucao.exclusao_contato import _PARTE

    # A segunda tem o número local partido pela divisa de duas partes: nenhum dos dois
    # pedaços basta sozinho. A terceira o tem longe do começo.
    sem, divisa, fim = _grande(), _grande(_PARTE - 11), _grande(350_000)
    for nome, pagina in (("sem", sem), ("divisa", divisa), ("fim", fim)):
        _ler_pagina(saida, pagina.encode(), nome=nome)
    (saida / "grande.csv").write_text(sem, encoding="utf-8")

    feito = apagar(saida, alvo)

    assert not [a for a in feito.arquivos if a.endswith("grande.csv")]
    guardadas = _guardadas(saida)
    assert sha(sem) in guardadas
    assert not {sha(divisa), sha(fim)} & guardadas


def test_477_pagina_apagada_a_pedido_nao_se_diz_vencida(saida, alvo):
    """Vencida manda ler de novo. A apagada a pedido não, nem depois de desfazer."""

    def ler():
        b = Banco(saida / "banco")
        try:
            b.arm.observacoes.ler_conteudo(WS_A, sha(_PAGINA_DO_ALVO.decode()))
        finally:
            b.arm.fechar()

    apagar(saida, alvo)
    with pytest.raises(ConteudoApagado, match="apagado a pedido"):
        ler()
    desfazer_exclusao(saida, WS_A, alvo, autor="Pessoa")
    with pytest.raises(ConteudoApagado, match="apagado a pedido"):
        ler()


def test_runbook_restaurar_backup_antigo_exige_apagar_de_novo(
    saida, alvo, tmp_path, capsys
):
    # Os comandos do runbook: backup, exclusão, restauração do backup e exclusão de novo.
    pagina = ("snapshots", "conteudo", "dados")
    assert cli.main(["backup", str(saida), str(tmp_path / "copias")]) == 0
    (antigo,) = (tmp_path / "copias").iterdir()
    assert _cli(saida, alvo, "--confirmar") == 0
    assert onde_esta(saida / "banco") == set()

    assert cli.main(["restaurar", str(antigo), str(saida), "--substituir"]) == 0
    # A restauração descarta a página antiga pelo prazo; o resto volta como estava.
    assert onde_esta(saida / "banco") - {pagina} == ESPERADO - {pagina}
    capsys.readouterr()
    assert _cli(saida, alvo, "--confirmar") == 0
    assert "Exclusão concluída." in capsys.readouterr().out
    assert onde_esta(saida / "banco") == set()

    assert _cli(saida, alvo) == 0
    repetida = capsys.readouterr().out
    assert "O alvo já está excluído: nada mudou." in repetida
    # Depois de apagar não há mais o que listar: por isso o runbook manda guardar a saída.
    assert "registros=0" in repetida and "outro alvo" not in repetida


# ---------------------------------------------------------------------- saída migrada

# Contatos do lead 1 do lote A da saída sintética, e os das outras lojas.
_DO_LEGADO = ("91234-5678", "912345678", "contato@loja-a", "contato%40loja-a")
_DE_OUTRAS = ("3456-7890", "loja@loja.example", "3222-1111", "vendas@loja-e")


def _valores_com(pasta: Path, agulhas: tuple[str, ...]) -> list[tuple[str, str, str]]:
    return sorted(
        (tabela, coluna, valor)
        for _, tabela, linha in linhas(pasta)
        for coluna, valor in linha.items()
        if isinstance(valor, str) and any(a in valor.casefold() for a in agulhas)
    )


def test_477_na_saida_migrada_o_contato_sai_e_o_das_outras_lojas_fica(
    tmp_path, monkeypatch
):
    """A migração grava o contato em observação sem alvo (ADR 0010, regra 3)."""
    monkeypatch.setattr(empresas, "_sufixos_publicos", sufixos_da_saida_sintetica)
    sintetica = construir_saida(tmp_path)
    migrar(sintetica.pasta, backup=tmp_path / "backup.tar.gz")
    pasta = pasta_do_banco(sintetica.pasta)
    with closing(sqlite3.connect(pasta / "sift.sqlite3")) as con:
        [(company,)] = con.execute(
            "SELECT company_id FROM migracao_lead WHERE origem = ? AND id_legado = '1'",
            (sintetica.lote_a,),
        ).fetchall()
        assert con.execute(
            "SELECT count(*) FROM field_observation"
            " WHERE campo IN ('telefone', 'email') AND alvo_tipo IS NOT NULL"
        ).fetchone() == (0,)
    das_outras = _valores_com(pasta, _DE_OUTRAS)
    assert _valores_com(pasta, _DO_LEGADO) and das_outras

    feito = apagar_contato(
        sintetica.pasta,
        WORKSPACE_BETA,
        Alvo("company", company),
        autor="Pessoa",
        confirmar=True,
    )

    assert _valores_com(pasta, _DO_LEGADO) == []
    assert _valores_com(pasta, _DE_OUTRAS) == das_outras
    assert (feito.confirmado, feito.outros_alvos) == (True, ())
    assert feito.paginas == 1


def _empresa_do_lead(pasta: Path, origem: str, id_legado: str) -> Alvo:
    with closing(sqlite3.connect(pasta / "sift.sqlite3")) as con:
        [(company,)] = con.execute(
            "SELECT company_id FROM migracao_lead WHERE origem = ? AND id_legado = ?",
            (origem, id_legado),
        ).fetchall()
    return Alvo("company", company)


def _coleta_de_fora_da_carga(pasta: Path, referencia: str, telefone: str) -> None:
    """Outra coleta, com a mesma referência de um lead, e um telefone sem alvo."""
    with ArmazenamentoSqlite.abrir(pasta) as arm:
        observacoes = ServicoObservacoes(arm.observacoes)
        recurso = (
            ServicoEmpresas(arm.empresas, novo_id=lambda: "sem-uso")
            .registrar_recurso(WORKSPACE_BETA, "dominio", "loja-z.example.com")
            .entidade
        )
        ocorrencia = observacoes.registrar_ocorrencia(
            WORKSPACE_BETA,
            recurso,
            fonte="site",
            referencia_de_origem=referencia,
            execucao="exec-de-fora",
            politica_fonte="site",
        ).entidade
        agora = datetime.now(UTC)
        snapshot = observacoes.registrar_snapshot(
            WORKSPACE_BETA,
            ocorrencia,
            f"<p>{telefone}</p>".encode(),
            capturado_em=agora,
        ).entidade
        observacoes.registrar_observacao(
            WORKSPACE_BETA,
            snapshot=snapshot,
            ocorrencia=ocorrencia,
            recurso=recurso,
            campo="telefone",
            valor=telefone,
            versao_extracao="v1/site",
            lido_em=agora,
            observation_id="obs-de-fora",
        )


def test_477_carga_do_beta_antigo_tem_uma_definicao_de_contato_da_empresa(
    tmp_path, monkeypatch
):
    """Mesma loja em dois lotes, e um lead sem página com o contato só no registro legado."""
    monkeypatch.setattr(empresas, "_sufixos_publicos", sufixos_da_saida_sintetica)
    sintetica = construir_saida(tmp_path)
    historico = HistoricoLotes(sintetica.pasta)
    mesma_loja = registro_verificado(
        "1",
        "https://loja-a.example.com/",
        "md/001.md",
        rodada=RODADA_B,
        contatos=telefones("(11) 91234-5678"),
    )
    lote_c = _lote(sintetica.pasta, historico, [mesma_loja])
    pagina = "# Loja A\nFale: (11) 91234-5678\n"
    _escrever(sintetica.pasta / "lotes" / lote_c, "md/001.md", pagina)
    historico.concluir(lote_c)
    migrar(sintetica.pasta, backup=tmp_path / "backup.tar.gz")
    pasta = pasta_do_banco(sintetica.pasta)
    empresa = _empresa_do_lead(pasta, sintetica.lote_a, "1")
    repetida = _empresa_do_lead(pasta, lote_c, "1")
    sem_pagina = _empresa_do_lead(pasta, sintetica.lote_b, "2")
    so_no_legado = ("98888-7777", "988887777")
    de_fora = ("96666-5555", "966665555")
    _coleta_de_fora_da_carga(pasta, f"{sintetica.lote_a}/1", "(11) 96666-5555")
    das_outras = _valores_com(pasta, _DE_OUTRAS)
    do_legado = _valores_com(pasta, _DO_LEGADO)
    fora_da_carga = _valores_com(pasta, de_fora)
    assert das_outras and do_legado and _valores_com(pasta, so_no_legado)
    assert fora_da_carga

    def rodar(alvo, **trocas):
        return apagar_contato(
            sintetica.pasta, WORKSPACE_BETA, alvo, autor="Pessoa", **trocas
        )

    previa = rodar(empresa)

    assert (previa.sem_alvo, previa.outros_alvos) == (3, (repetida,))
    assert _valores_com(pasta, _DO_LEGADO) == do_legado

    feito = rodar(empresa, confirmar=True)

    assert (feito.sem_alvo, feito.outros_alvos) == (3, (repetida,))
    assert _valores_com(pasta, _DO_LEGADO) == []
    assert _valores_com(pasta, _DE_OUTRAS) == das_outras
    assert _valores_com(pasta, so_no_legado)  # outro lead, outro contato
    assert _valores_com(pasta, de_fora) == fora_da_carga  # não veio da carga

    previa = rodar(sem_pagina)

    assert (previa.sem_alvo, previa.paginas, previa.outros_alvos) == (0, 0, ())
    assert previa.registros >= 1

    rodar(sem_pagina, confirmar=True)

    assert _valores_com(pasta, so_no_legado) == []
    assert _valores_com(pasta, _DE_OUTRAS) == das_outras
    assert {r["alvo_id"] for r in _registros(sintetica.pasta)} == {
        empresa.id,
        repetida.id,
        sem_pagina.id,
    }


def test_477_contato_lido_so_da_pagina_ou_so_do_registro_tambem_e_da_empresa(
    tmp_path, monkeypatch
):
    """Cada origem sozinha: a observação sem alvo da página e o registro legado."""
    monkeypatch.setattr(empresas, "_sufixos_publicos", sufixos_da_saida_sintetica)
    sintetica = construir_saida(tmp_path)
    historico = HistoricoLotes(sintetica.pasta)
    # Sem a chave `contatos`, a carga lê os contatos da página.
    so_na_pagina = registro_verificado(
        "1", "https://loja-g.example.com/", "md/001.md", rodada=RODADA_B
    )
    # Sem DDD e sem página: nenhum texto livre revela o número.
    so_no_registro = registro_verificado(
        "2",
        "https://loja-h.example.com/",
        None,
        rodada=RODADA_B,
        contatos={"telefones": [{"numero": "3333-4444"}], "emails": []},
    )
    lote = _lote(sintetica.pasta, historico, [so_na_pagina, so_no_registro])
    pagina = "# Loja G\nWhats (11) 97777-6666\n"
    _escrever(sintetica.pasta / "lotes" / lote, "md/001.md", pagina)
    historico.concluir(lote)
    migrar(sintetica.pasta, backup=tmp_path / "backup.tar.gz")
    pasta = pasta_do_banco(sintetica.pasta)
    da_pagina = ("97777-6666", "977776666")
    sem_ddd = ("3333-4444", "33334444")
    assert _valores_com(pasta, da_pagina) and _valores_com(pasta, sem_ddd)

    def apagar(id_legado):
        alvo = _empresa_do_lead(pasta, lote, id_legado)
        return apagar_contato(
            sintetica.pasta, WORKSPACE_BETA, alvo, autor="Pessoa", confirmar=True
        )

    feito = apagar("1")

    assert (feito.sem_alvo, feito.paginas) == (1, 1)
    assert _valores_com(pasta, da_pagina) == []
    assert _valores_com(pasta, sem_ddd)

    apagar("2")

    assert _valores_com(pasta, sem_ddd) == []


# ------------------------------------------------- carga do Beta antigo repetida


def _beta(tmp_path, monkeypatch):
    monkeypatch.setattr(empresas, "_sufixos_publicos", sufixos_da_saida_sintetica)
    sintetica = construir_saida(tmp_path)
    return sintetica, pasta_do_banco(sintetica.pasta)


def _apagar_do_beta(sintetica, pasta):
    """A empresa da Loja A, a primeira do lote A."""
    empresa = _empresa_do_lead(pasta, sintetica.lote_a, "1")
    apagar_contato(
        sintetica.pasta, WORKSPACE_BETA, empresa, autor="Pessoa", confirmar=True
    )


def _linhas_do_lead(pasta: Path, referencia: str, tabela: str, colunas: str):
    """(id, snapshot_id, ...) das linhas da tabela que vieram das páginas do lead."""
    with closing(sqlite3.connect(pasta / "sift.sqlite3")) as con:
        return con.execute(
            f"SELECT {colunas} FROM {tabela} t"  # noqa: S608 — nomes fixos do teste.
            " JOIN snapshot s USING (workspace_id, snapshot_id)"
            " JOIN source_occurrence o ON o.workspace_id = s.workspace_id"
            " AND o.occurrence_id = s.occurrence_id"
            " WHERE o.referencia_de_origem = ?",
            (referencia,),
        ).fetchall()


@pytest.mark.parametrize("pagina_mudou", [False, True])
def test_477_repetir_a_carga_do_beta_antigo_nao_devolve_o_contato(
    tmp_path, monkeypatch, pagina_mudou
):
    """A mesma saída de novo, e depois o mesmo lead numa rodada nova, com a página igual ou outra."""
    sintetica, pasta = _beta(tmp_path, monkeypatch)
    migrar(sintetica.pasta, backup=tmp_path / "backup.tar.gz")
    _apagar_do_beta(sintetica, pasta)
    antes = list(linhas(pasta))

    repetida = migrar(sintetica.pasta, backup=tmp_path / "repetida.tar.gz")

    assert set(repetida.criados.values()) == {0}
    assert list(linhas(pasta)) == antes

    arquivo = sintetica.pasta / "lotes" / sintetica.lote_a / "resultado.json"
    registros = ler_json_resultado(arquivo)
    assert registros[0]["id"] == "1" and registros[0]["rodada"] != RODADA_B
    registros[0]["rodada"] = RODADA_B
    if pagina_mudou:
        pagina = arquivo.parent / registros[0]["coleta"]["evidencia"]["arquivo"]
        lida = pagina.read_text(encoding="utf-8")
        pagina.write_text(f"{lida}\nAtualizado.\n", encoding="utf-8")
    gravar_json_resultado(arquivo, registros)

    nova = migrar(sintetica.pasta, backup=tmp_path / "nova.tar.gz")

    assert set(nova.criados.values()) == {0}
    assert _valores_com(pasta, _DO_LEGADO) == []


def _lote_com_a_pagina_da_loja_a(sintetica) -> None:
    """Um lote novo com uma loja nova e o mesmo arquivo de página da Loja A."""
    registro = registro_verificado(
        "9", "https://loja-nova.example.com/", "md/001.md", rodada=RODADA_B
    )
    lote = _lote(sintetica.pasta, HistoricoLotes(sintetica.pasta), [registro])
    lotes = sintetica.pasta / "lotes"
    (lotes / lote / "md").mkdir()
    shutil.copy(lotes / sintetica.lote_a / "md" / "001.md", lotes / lote / "md")


def test_477_carga_de_lote_novo_com_a_pagina_apagada_nao_grava_o_lead(
    tmp_path, monkeypatch
):
    """O mesmo arquivo de página num lote novo daria a uma empresa nova o contato apagado."""
    sintetica, pasta = _beta(tmp_path, monkeypatch)
    migrar(sintetica.pasta, backup=tmp_path / "backup.tar.gz")
    _apagar_do_beta(sintetica, pasta)
    _lote_com_a_pagina_da_loja_a(sintetica)

    nova = migrar(sintetica.pasta, backup=tmp_path / "nova.tar.gz")

    assert (nova.criados["lotes"], nova.criados["leads"]) == (1, 0)
    assert nova.criados["snapshots"] == 0
    assert _valores_com(pasta, _DO_LEGADO) == []


def test_477_carga_depois_de_desfazer_aceita_a_pagina_de_novo(tmp_path, monkeypatch):
    """Desfazer libera a leitura nova também para a carga."""
    sintetica, pasta = _beta(tmp_path, monkeypatch)
    migrar(sintetica.pasta, backup=tmp_path / "backup.tar.gz")
    empresa = _empresa_do_lead(pasta, sintetica.lote_a, "1")
    feito = apagar_contato(
        sintetica.pasta, WORKSPACE_BETA, empresa, autor="Pessoa", confirmar=True
    )
    for afetado in (empresa, *feito.outros_alvos):
        desfazer_exclusao(sintetica.pasta, WORKSPACE_BETA, afetado, autor="Pessoa")
    _lote_com_a_pagina_da_loja_a(sintetica)

    nova = migrar(sintetica.pasta, backup=tmp_path / "nova.tar.gz")

    assert (nova.criados["leads"], nova.criados["snapshots"]) == (1, 1)


def test_477_carga_repetida_nao_da_contato_a_empresa_excluida(tmp_path, monkeypatch):
    """O apelido citado na página de outro lead daria o contato à empresa apagada."""
    sintetica, pasta = _beta(tmp_path, monkeypatch)
    migrar(sintetica.pasta, backup=tmp_path / "backup.tar.gz")
    empresa = _empresa_do_lead(pasta, sintetica.lote_b, "1")
    arm = ArmazenamentoSqlite.abrir(pasta)
    try:
        ServicoEmpresas(arm.empresas, novo_id=lambda: "apelido-1").registrar_alias(
            WORKSPACE_BETA, empresa, "Camiseta Exemplo", "manual"
        )
    finally:
        arm.fechar()
    apagar_contato(
        sintetica.pasta, WORKSPACE_BETA, empresa, autor="Pessoa", confirmar=True
    )
    arquivo = sintetica.pasta / "lotes" / sintetica.lote_a / "resultado.json"
    registros = ler_json_resultado(arquivo)
    assert registros[2]["id"] == "3"  # o evidenciado cita o apelido
    registros[2]["rodada"] = RODADA_B
    gravar_json_resultado(arquivo, registros)

    nova = migrar(sintetica.pasta, backup=tmp_path / "nova.tar.gz")

    assert nova.criados["snapshots"] == 1 and nova.criados["observacoes"] == 0


def test_477_sem_palpite_vale_para_o_registro_migrado(tmp_path, monkeypatch):
    """Os ids da carga saem da posição, e o resumo do registro legado é apagado."""
    sintetica, pasta = _beta(tmp_path, monkeypatch)
    migrar(sintetica.pasta, backup=tmp_path / "backup.tar.gz")
    referencia = f"{sintetica.lote_a}/1"
    observacoes = _linhas_do_lead(
        pasta,
        referencia,
        "field_observation",
        "t.observation_id, t.snapshot_id, t.campo, t.valor",
    )
    evidencias = _linhas_do_lead(
        pasta, referencia, "evidence", "t.evidence_id, t.snapshot_id, t.tipo, t.trecho"
    )
    assert len(observacoes) == 2 and len(evidencias) == 2
    for nome, linhas_do_lead in (
        ("observation", observacoes),
        ("evidence", evidencias),
    ):
        for gravado, sid, rotulo, texto in linhas_do_lead:
            assert gravado != carga._id(nome, sid, rotulo, texto)
            assert gravado in {carga._id(nome, sid, rotulo, str(i)) for i in range(2)}
    # O registro legado inteiro, os valores e os trechos: tudo o que um palpite recalcula.
    textos = {t for _, _, t in _valores_com(pasta, _DO_LEGADO)}
    chutes = {sha(t) for t in textos}
    antes = {(tabela, coluna) for tabela, coluna, h in resumos(pasta) if h in chutes}
    assert ("registro_legado", "sha256") in antes

    _apagar_do_beta(sintetica, pasta)

    assert [x for x in resumos(pasta) if x[2] in chutes] == []


def test_477_carga_feita_antes_dos_ids_por_posicao_nao_duplica(tmp_path, monkeypatch):
    """Banco carregado com ids de valor e de trecho: repetir a carga não cria linha."""
    sintetica, pasta = _beta(tmp_path, monkeypatch)
    with monkeypatch.context() as antiga:
        # Na carga antiga, o lugar da posição no id era o próprio valor ou trecho.
        antiga.setattr(
            carga, "enumerate", lambda pares: ((p[1], p) for p in pares), raising=False
        )
        migrar(sintetica.pasta, backup=tmp_path / "antiga.tar.gz")
    referencia = f"{sintetica.lote_a}/1"
    gravadas = _linhas_do_lead(
        pasta,
        referencia,
        "field_observation",
        "t.observation_id, t.snapshot_id, t.campo, t.valor",
    )
    assert gravadas and all(
        oid == carga._id("observation", sid, campo, valor)
        for oid, sid, campo, valor in gravadas
    )
    antes = list(linhas(pasta))

    repetida = migrar(sintetica.pasta, backup=tmp_path / "repetida.tar.gz")

    assert set(repetida.criados.values()) == {0}
    assert list(linhas(pasta)) == antes


def test_477_carga_repetida_aceita_lote_e_oferta_que_perderam_o_contato(
    tmp_path, monkeypatch
):
    sintetica, pasta = _beta(tmp_path, monkeypatch)
    historico = HistoricoLotes(sintetica.pasta)
    lote = historico.registrar("lista (11) 91234-5678.csv", 0, 0, "url")
    gravar_json_resultado(sintetica.pasta / lote["pasta"] / "resultado.json", [])
    Portfolio(sintetica.pasta).criar(
        "Oferta Exemplo", "Contato (11) 91234-5678", "criterio 3", "criterio 7"
    )
    migrar(sintetica.pasta, backup=tmp_path / "backup.tar.gz")
    com_contato = {tabela for tabela, _, _ in _valores_com(pasta, _DO_LEGADO)}
    assert com_contato >= {"lote_legado", "oferta"}
    _apagar_do_beta(sintetica, pasta)
    assert _valores_com(pasta, _DO_LEGADO) == []

    repetida = migrar(sintetica.pasta, backup=tmp_path / "repetida.tar.gz")

    assert set(repetida.criados.values()) == {0}
    assert _valores_com(pasta, _DO_LEGADO) == []


def test_477_no_texto_livre_so_o_contato_vira_o_marcador(saida, alvo):
    # Coluna: o texto que `montar` grava e como ele fica.
    textos = {
        ("briefing_versao", "motivo"): ("Anotar o contato.", "Anotar o contato."),
        ("briefing_versao", "texto_da_pessoa"): (
            "Ligar em （１１）５５５５－０１９９ ou ATENDIMENTO@LOJA.EXAMPLE.NET.",
            "Ligar em [contato apagado] ou [contato apagado].",
        ),
        ("claim_revision", "motivo"): (
            "O certo não é 1155550199.",
            "O certo não é [contato apagado].",
        ),
        ("lead_list", "nome"): (
            f"Ligar para {TEL}",
            "Ligar para [contato apagado]",
        ),
        ("oportunidade_contraindicacao", "descricao"): (
            f"Pedem para não ligar no {TEL}.",
            "Pedem para não ligar no [contato apagado].",
        ),
        ("oportunidade_proposicao", "hipotese"): (
            f"Só atende pelo {TEL}.",
            "Só atende pelo [contato apagado].",
        ),
        ("oportunidade_proposicao", "pergunta"): (
            f"Respondem no {EMAIL}?",
            "Respondem no [contato apagado]?",
        ),
    }

    def gravados(tabela, coluna) -> list[str]:
        sql = f"SELECT {coluna} FROM {tabela}"  # noqa: S608 (nomes fixos acima)
        return [str(x[coluna]) for x in _consulta(saida, sql)]

    antes = {onde: gravados(*onde) for onde in textos}
    for onde, (original, _) in textos.items():
        assert original in antes[onde]

    apagar(saida, alvo)

    for onde, (original, esperado) in textos.items():
        trocados = [esperado if x == original else x for x in antes[onde]]
        assert sorted(gravados(*onde)) == sorted(trocados)


def test_477_texto_que_nao_cabe_ou_ainda_le_o_contato_vira_o_marcador_inteiro(
    saida, alvo
):
    # O espaço do número só aparece lendo o JSON que está dentro do texto.
    colado = r'{"n": "(11)\u00205555-0199"}'
    b = Banco(saida / "banco", "x")
    analise = b.oportunidades.vigente(WS_A, alvo, OFERTA)
    oportunidade = analise.oportunidade.oportunidade_id
    no_limite = f"{'m' * (MAXIMO_DE_MOTIVO - len(TEL) - 1)} {TEL}"
    assert len(no_limite) == MAXIMO_DE_MOTIVO
    versao = b.oportunidades.editar_briefing(
        WS_A,
        oportunidade,
        autor="Pessoa",
        motivo=no_limite,
        texto_da_pessoa=json.dumps({"colado": colado, "fone": f"ligar {TEL}"}),
    ).versao
    b.arm.fechar()

    apagar(saida, alvo)

    [linha] = _consulta(
        saida,
        "SELECT motivo, texto_da_pessoa FROM briefing_versao"
        " WHERE oportunidade_id = ? AND versao = ?",
        oportunidade,
        versao,
    )
    assert linha["motivo"] == "[contato apagado]"
    assert json.loads(linha["texto_da_pessoa"]) == {
        "colado": '{"n": "[contato apagado]"}',
        "fone": "ligar [contato apagado]",
    }
    b = BancoLido(saida / "banco", "c")
    assert b.oportunidades.vigente(WS_A, alvo, OFERTA).briefing.versao == versao
    b.arm.fechar()


# ---------------------------------------------------------------------- pela CLI


def _cli(saida, alvo, *extras, comando="apagar-contato", trocas=()):
    opcoes = {
        "--saida": str(saida),
        "--workspace": WS_A,
        "--alvo-tipo": alvo.tipo,
        "--alvo-id": alvo.id,
        "--autor": "Pessoa",
        **dict(trocas),
    }
    argumentos = [x for par in opcoes.items() for x in par]
    return cli.main([comando, *argumentos, *extras])


def test_477_cli_simula_apaga_repete_e_desfaz(saida, alvo, capsys, caplog):
    caplog.set_level(logging.DEBUG)
    antes = retrato(saida / "banco")
    lido = []

    def rodar(*extras, codigo=0, comando="apagar-contato"):
        assert _cli(saida, alvo, *extras, comando=comando) == codigo
        saidas = capsys.readouterr()
        lido.append(saidas.out + saidas.err)
        return lido[-1]

    simulado = rodar()
    assert retrato(saida / "banco") == antes
    assert "Simulação: nada mudou" in simulado and "outros_alvos=1" in simulado
    assert " sem_alvo=0 " in simulado
    assert f"outro alvo com o mesmo contato: establishment {UNIDADE}\n" in simulado
    assert "Exclusão concluída." in rodar("--confirmar")
    assert onde_esta(saida / "banco") == set()
    assert "O alvo já está excluído" in rodar("--confirmar")
    assert "Exclusão desfeita" in rodar(comando="desfazer-exclusao")
    assert "não tem exclusão para desfazer" in rodar(
        codigo=1, comando="desfazer-exclusao"
    )
    assert not tem_contato("".join(lido) + caplog.text)


def test_477_cli_lista_os_arquivos_com_o_contato_sem_apagar(saida, alvo, capsys):
    (saida / "exportacoes").mkdir()
    (saida / "resultado.json").write_text(json.dumps({"fone": TEL}), "utf-8")
    (saida / "exportacoes" / "leads.csv.gz").write_bytes(gzip.compress(EMAIL.encode()))
    with zipfile.ZipFile(saida / "exportacoes" / "leads.xlsx", "w") as pacote:
        pacote.writestr("xl/sharedStrings.xml", f"<t>{TEL}</t>")
    (saida / "exportacoes" / f"{EMAIL}.txt").write_text("sem nada", "utf-8")
    (saida / "outro.txt").write_text("sem contato", "utf-8")
    b = Banco(saida / "banco", "b")
    b.listas.bloquear(
        WS_A,
        TipoDeBloqueio.TELEFONE,
        TEL,
        MotivoDoBloqueio.PEDIDO_DO_CONTATO,
        autor="Pessoa",
    )
    b.arm.fechar()
    inventario = sorted(p for p in saida.rglob("*") if "banco" not in p.parts)

    assert _cli(saida, alvo) == 0

    texto = capsys.readouterr().out
    listados = [x for x in texto.splitlines() if x.startswith("arquivo com o contato")]
    assert [x.rsplit(": ", 1)[1] for x in listados] == [
        "exportacoes/[contato apagado].txt",
        "exportacoes/leads.csv.gz",
        "exportacoes/leads.xlsx",
        "resultado.json",
    ]
    assert "O bloqueio desse contato continua valendo" in texto
    assert not tem_contato(texto)
    assert sorted(p for p in saida.rglob("*") if "banco" not in p.parts) == inventario


@pytest.mark.parametrize(
    "trocas, motivo",
    [
        ({"--alvo-tipo": TEL}, "o tipo é company ou establishment"),
        ({"--alvo-id": TEL}, "Alvo não encontrado neste Workspace"),
        ({"--workspace": f"ws {TEL}"}, "workspace_id inválido"),
        ({"--autor": "  "}, "Informe o autor"),
        ({"--autor": f"Pessoa {TEL}"}, "O autor não pode conter o contato"),
        ({"--saida": "pasta-sem-banco"}, "O banco não existe nessa pasta"),
    ],
)
def test_477_cli_recusa_com_motivo_e_sem_repetir_a_entrada(
    saida, alvo, capsys, trocas, motivo
):
    antes = retrato(saida / "banco")

    assert _cli(saida, alvo, "--confirmar", trocas=trocas) == 1

    erro = capsys.readouterr().err
    assert erro.startswith("Exclusão recusada: ") and motivo in erro
    assert not tem_contato(erro)
    assert retrato(saida / "banco") == antes


@pytest.mark.parametrize(
    "extras", [[TEL], [f"--confirmar={TEL}"], ["--conf"], ["--telefone", TEL]]
)
def test_477_cli_argumento_inesperado_nao_e_repetido(saida, alvo, capsys, extras):
    antes = retrato(saida / "banco")

    with pytest.raises(SystemExit) as saiu:
        _cli(saida, alvo, *extras)

    erro = capsys.readouterr().err
    assert saiu.value.code == 2 and "argumentos inválidos" in erro
    assert not tem_contato(erro)
    assert retrato(saida / "banco") == antes


def test_477_cli_recusa_com_a_aplicacao_aberta(saida, alvo, capsys):
    outra = ArmazenamentoSqlite.abrir(saida / "banco")
    try:
        assert _cli(saida, alvo, "--confirmar") == 1
    finally:
        outra.fechar()
    assert "Pare a aplicação e repita; nada mudou" in capsys.readouterr().err


def test_477_cli_queda_no_meio_orienta_repetir(saida, alvo, monkeypatch, capsys):
    def cai(*_args, **_kwargs):
        raise OSError(f"disco cheio perto de {TEL}")

    monkeypatch.setattr(ObservacoesSqlite, "descartar_por_exclusao", cai)
    assert _cli(saida, alvo, "--confirmar") == 1
    saidas = capsys.readouterr()
    assert saidas.err.startswith("Exclusão incompleta: ")  # parte já foi apagada
    assert "OSError" in saidas.err
    assert "repita o apagar-contato com --confirmar" in saidas.err
    # A lista saiu antes da primeira troca: a repetição não teria mais como montá-la.
    assert f"outro alvo com o mesmo contato: establishment {UNIDADE}\n" in saidas.out
    assert "Exclusão concluída" not in saidas.out
    assert not tem_contato(saidas.out + saidas.err)
    monkeypatch.undo()
    assert _cli(saida, alvo, comando="desfazer-exclusao") == 1
    assert "A exclusão do alvo está incompleta" in capsys.readouterr().err
    assert _cli(saida, alvo, "--confirmar") == 0
    retomada = capsys.readouterr().out
    assert "Uma exclusão incompleta deste alvo foi terminada agora" in retomada
    assert retomada.endswith("Exclusão concluída.\n")


def test_477_cli_mostra_a_exclusao_incompleta_na_simulacao_de_outro_alvo(
    saida, alvo, monkeypatch, capsys
):
    b = Banco(saida / "banco", "x")
    outra = b.alvo(nome="outra")
    b.arm.fechar()

    def cai(*_args, **_kwargs):
        raise OSError("queda")

    monkeypatch.setattr(ObservacoesSqlite, "descartar_por_exclusao", cai)
    assert _cli(saida, alvo, "--confirmar") == 1
    monkeypatch.undo()
    capsys.readouterr()
    antes = retrato(saida / "banco")

    assert _cli(saida, outra) == 0

    texto = capsys.readouterr().out
    assert retrato(saida / "banco") == antes and "Simulação: nada mudou" in texto
    assert [x for x in texto.splitlines() if x.startswith("exclusão incompleta")] == [
        f"exclusão incompleta: company {alvo.id}",
        f"exclusão incompleta: establishment {UNIDADE}",
    ]
    assert not tem_contato(texto)
    # A unidade não tem página a apagar: nem por isso ela é dada como já excluída.
    assert _cli(saida, _UNIDADE) == 0
    assert "já está excluído" not in capsys.readouterr().out
    # Terminar é repetir no alvo listado; depois não há mais o que listar.
    assert _cli(saida, alvo, "--confirmar") == 0
    capsys.readouterr()
    assert _cli(saida, outra) == 0
    assert "exclusão incompleta" not in capsys.readouterr().out


def test_477_cli_ajuda_lista_os_dois_comandos(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    ajuda = capsys.readouterr().out
    assert "apagar-contato" in ajuda and "desfazer-exclusao" in ajuda
    with pytest.raises(SystemExit):
        cli.main(["apagar-contato", "--help"])
    assert "--confirmar" in capsys.readouterr().out


# ---------------------------------------------------------------------------- histórico de vendas
_NO_HISTORICO = (
    "O contato do alvo está no histórico de vendas guardado. Abra o Sift, remova o histórico"
    " de vendas, pare o Sift e repita o comando."
)


def _planilha(oferta: str) -> bytes:
    linhas = ("site,resultado,oferta", f"example.com,ganho,{oferta}", "")
    return "\n".join(linhas).encode()


def _historico(saida, *, oferta="Consultoria", criterio="porte:grande"):
    """Um histórico guardado (#543): uma linha da planilha e uma proposta (#544)."""
    servico = cli.ligar_historico(saida, WS_A)
    historico_id = servico.enviar(_planilha(oferta), None).historico.id
    with closing(sqlite3.connect(saida / "banco" / "sift.sqlite3")) as con, con:
        con.execute(
            "INSERT INTO icp_historico_proposta (workspace_id, historico_id, numero,"
            " criado_em, parametros_versao, criterios) VALUES (?, ?, 1, ?, 'v1', ?)",
            (
                WS_A,
                historico_id,
                "2026-12-28T12:00:00+00:00",
                json.dumps([criterio]),
            ),
        )
    return servico, historico_id


@pytest.mark.parametrize(
    "texto, coluna",
    [
        ({"oferta": f"Plano {TEL}"}, ("icp_historico_linha", "oferta")),
        ({"criterio": f"Escrever a {EMAIL}"}, ("icp_historico_proposta", "criterios")),
    ],
    ids=["oferta", "proposta"],
)
def test_477_contato_no_historico_de_vendas_recusa_antes_de_trocar(
    saida, alvo, capsys, caplog, texto, coluna
):
    caplog.set_level(logging.DEBUG)
    registros = apagar(saida, alvo, confirmar=False).registros
    servico, historico_id = _historico(saida, **texto)
    assert ("sift", *coluna) in onde_esta(saida / "banco")
    antes = retrato(saida / "banco")

    assert _cli(saida, alvo) == 0
    simulado = capsys.readouterr().out
    assert f"registros={registros} " in simulado  # o histórico não entra nas trocas
    assert simulado.endswith(f"Simulação: nada mudou. {_NO_HISTORICO}\n")
    assert retrato(saida / "banco") == antes

    assert _cli(saida, alvo, "--confirmar") == 1
    recusado = capsys.readouterr()
    assert recusado.err.endswith(f"Exclusão recusada: {_NO_HISTORICO}\n")
    assert "Exclusão concluída" not in recusado.out
    assert retrato(saida / "banco") == antes
    assert not tem_contato(simulado + recusado.out + recusado.err + caplog.text)

    servico.remover(historico_id)
    assert _cli(saida, alvo, "--confirmar") == 0
    assert capsys.readouterr().out.endswith("Exclusão concluída.\n")
    assert onde_esta(saida / "banco") == set()
    assert _nos_bytes(saida / "banco") == set()


def test_477_historico_sem_o_contato_do_alvo_nao_impede(saida, alvo):
    _historico(saida)
    # O histórico é por Workspace: o de outro, mesmo com o contato, não conta.
    cli.ligar_historico(saida, WS_B).enviar(_planilha(f"Plano {TEL}"), None)

    feito = apagar(saida, alvo)

    assert not feito.no_historico
    assert onde_esta(saida / "banco") == set()
    linhas_guardadas = _consulta(saida, "SELECT * FROM icp_historico_linha")
    assert len(linhas_guardadas) == 2


# ---------------------------------------------------------------------------- critério do ICP
def _no_criterio(versoes: str) -> str:
    return (
        f"O contato do alvo está escrito num critério do cliente ideal ({versoes}), e o Sift"
        " não reescreve critérios salvos. Nada foi apagado: mantenha o bloqueio e avise quem"
        " cuida do Sift."
    )


def _criterio(saida, *criterios: str) -> None:
    """Uma versão do cliente ideal por critério, gravada por fora da tela (ou antes dela recusar)."""
    with ArmazenamentoSqlite.abrir(saida / "banco") as arm:
        historico = HistoricoDeQualificacoes(
            arm.qualificacoes, lambda _ws, _refs: (), agora=lambda: datetime.now(UTC)
        )
        for versao, criterio in enumerate(criterios, 1):
            historico.gravar_icp(
                Icp(WS_A, "icp-contato", versao, ("uf:um_de:SP",), (criterio,))
            )


@pytest.mark.parametrize(
    "criterios,versoes",
    [
        (
            [f"email:um_de:{EMAIL}", "uf:um_de:RJ", f"email:comeca_com:{EMAIL}"],
            "versões 1 e 3",
        ),
        (["telefone:um_de:551155550199"], "versão 1"),
    ],
    ids=["email", "telefone"],
)
def test_477_contato_em_criterio_do_cliente_ideal_recusa_antes_de_trocar(
    saida, alvo, capsys, caplog, criterios, versoes
):
    caplog.set_level(logging.DEBUG)
    _criterio(saida, *criterios)
    antes = retrato(saida / "banco")

    assert _cli(saida, alvo) == 0
    simulado = capsys.readouterr().out
    assert simulado.endswith(f"Simulação: nada mudou. {_no_criterio(versoes)}\n")
    assert retrato(saida / "banco") == antes

    assert _cli(saida, alvo, "--confirmar") == 1
    recusado = capsys.readouterr()
    assert recusado.err.endswith(f"Exclusão recusada: {_no_criterio(versoes)}\n")
    assert "Exclusão concluída" not in recusado.out
    assert retrato(saida / "banco") == antes
    assert not tem_contato(simulado + recusado.out + recusado.err + caplog.text)


# ---------------------------------------------------------------------------- arquivo ilegível
def _zip(*conteudos: str, compressao: int = zipfile.ZIP_DEFLATED) -> bytes:
    destino = io.BytesIO()
    with zipfile.ZipFile(destino, "w", compressao) as pacote:
        for i, conteudo in enumerate(conteudos or ("sem nada",)):
            pacote.writestr(f"{i}.txt", conteudo)
    return destino.getvalue()


def _estragado(pacote: bytes) -> bytes:
    """O começo comprimido do primeiro membro (30 bytes de cabeçalho e o nome) vira lixo."""
    inicio = 30 + len("0.txt")
    return pacote[:inicio] + b"\xff" * 4 + pacote[inicio + 4 :]


def _com_senha(pacote: bytes) -> bytes:
    """O bit de cifrado nos dois cabeçalhos do membro: o leitor pede a senha."""
    dados = bytearray(pacote)
    for assinatura, deslocamento in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        dados[dados.index(assinatura) + deslocamento] |= 1
    return bytes(dados)


@pytest.mark.parametrize(
    "nome, conteudo",
    [
        ("trocado.csv.gz", b"\x1f\x8bnao e gzip"),
        ("cortado.csv.gz", gzip.compress(b"x" * 1000)[:-8]),
        ("cortado.zip", _zip()[:-10]),
        ("estragado.xlsx", _estragado(_zip())),
        ("com-senha.zip", _com_senha(_zip())),
        ("sem-indice.zip", _zip().replace(b"PK\x01\x02", b"XX\x01\x02")),
    ],
    # gzip e zip gravam a hora: um id tirado dos bytes mudaria entre os processos do xdist
    ids=["gz-trocado", "gz-cortado", "zip-cortado", "xlsx", "com-senha", "sem-indice"],
)
def test_477_arquivo_ilegivel_vai_no_relatorio_e_a_exclusao_segue(
    saida, alvo, capsys, nome, conteudo
):
    (saida / "exportacoes").mkdir()
    arquivo = saida / "exportacoes" / nome
    arquivo.write_bytes(conteudo)

    assert _cli(saida, alvo, "--confirmar") == 0

    texto = capsys.readouterr().out
    assert f"\nnão lido, confira à mão: exportacoes/{nome}\n" in texto
    assert "arquivo com o contato" not in texto
    assert texto.endswith("Exclusão concluída.\n")
    assert onde_esta(saida / "banco") == set()
    assert arquivo.read_bytes() == conteudo


def test_477_parte_ilegivel_do_pacote_nao_esconde_o_contato_das_outras(
    saida, alvo, capsys
):
    (saida / "pacote.zip").write_bytes(_estragado(_zip("sem nada", TEL)))

    assert _cli(saida, alvo) == 0

    texto = capsys.readouterr().out
    assert "arquivo com o contato, não apagado: pacote.zip\n" in texto


@pytest.mark.parametrize(
    "nome, conteudo",
    [
        ("aberto.csv.gz", b"\x1f\x8b;" + TEL.encode()),
        ("cortado.zip", _zip(TEL, compressao=zipfile.ZIP_STORED)[:-10]),
    ],
    ids=["gzip", "zip"],
)
def test_477_contato_a_vista_num_arquivo_estragado_e_listado(
    saida, alvo, capsys, nome, conteudo
):
    (saida / nome).write_bytes(conteudo)

    assert _cli(saida, alvo) == 0

    texto = capsys.readouterr().out
    assert f"arquivo com o contato, não apagado: {nome}\n" in texto


@pytest.mark.skipif(
    getattr(os, "geteuid", lambda: 0)() == 0, reason="root lê sem permissão"
)
@pytest.mark.parametrize(
    "fechado, modo, listado",
    [
        ("lotes/lido.csv", 0o000, "lotes/lido.csv"),
        ("lotes", 0o000, "lotes"),
        ("lotes", 0o600, "lotes/lido.csv"),  # a pasta lista, mas nada abre
        (TEL, 0o000, "[contato apagado]"),
        (".", 0o300, "."),  # a própria pasta de dados não se lista
    ],
    ids=["arquivo", "pasta", "pasta-sem-busca", "nome-com-contato", "raiz"],
)
def test_477_sem_permissao_vai_no_relatorio_e_a_exclusao_segue(
    saida, alvo, capsys, fechado, modo, listado
):
    pasta = saida / ("lotes" if fechado.startswith("lotes") else fechado)
    pasta.mkdir(exist_ok=True)
    (pasta / "lido.csv").write_text("sem nada", "utf-8")
    trancado = saida / fechado
    antes = trancado.stat().st_mode
    trancado.chmod(modo)
    try:
        assert _cli(saida, alvo, "--confirmar") == 0
    finally:
        trancado.chmod(antes)

    texto = capsys.readouterr().out
    assert f"\nnão lido, confira à mão: {listado}\n" in texto
    assert texto.endswith("Exclusão concluída.\n")
    assert onde_esta(saida / "banco") == set()
    assert not tem_contato(texto)
