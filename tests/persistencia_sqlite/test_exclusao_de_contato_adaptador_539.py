"""Adaptadores SQLite da exclusão de contato (#539): travas, registro, troca, páginas e compactação.

A sequência daqui é a que o comando da #477 usa. O reconhecedor é o do teste (`tem_contato`): o do
produto chega com o comando. Só dados sintéticos.
"""

import json
import shutil
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from exclusao_suporte import (
    ESPERADO,
    MARCAS,
    TEL,
    UNIDADE,
    WS_A,
    Banco,
    dividir_pagina_sem_alvo,
    do_alvo,
    montar,
    onde_esta,
    palpites,
    resumos,
    retrato,
    tem_contato,
)
from linhas_por_migracao import crescer

from raio_x.db import sqlite_exclusao as banco
from raio_x.db.backup_sqlite import conferir_referencias
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_base import escrita
from raio_x.erros import MARCADOR_DE_CONTATO_APAGADO as MARCADOR
from raio_x.erros import (
    BancoOcupado,
    ConteudoApagado,
    ConteudoAusente,
    ErroPersistencia,
    ExclusaoRecusada,
)
from raio_x.listas.bloqueio import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.observacoes import ServicoObservacoes

_RASTROS = (
    b"55550199",
    b"5555-0199",
    b"55550177",
    b"5555-0177",
    b"atendimento@loja",
    b"atendimento%40loja",
)


class _Reconhecedor:
    """Troca o texto inteiro pelo marcador; o que era JSON continua JSON."""

    def tem(self, texto: str) -> bool:
        return tem_contato(texto)

    def apagar(self, texto: str) -> str:
        if texto.startswith("{"):
            return json.dumps({"apagado": MARCADOR})
        return json.dumps([MARCADOR]) if texto.startswith('["') else MARCADOR


@pytest.fixture(scope="module")
def cenario_pronto(tmp_path_factory):
    saida = tmp_path_factory.mktemp("exclusao-539")
    alvo = montar(saida)
    return saida / "banco", (alvo.tipo, alvo.id)


@pytest.fixture
def cenario(cenario_pronto, tmp_path):
    origem, alvo = cenario_pronto
    shutil.copytree(origem, tmp_path / "banco")
    return tmp_path / "banco", alvo


def _agora() -> str:
    return datetime.now(UTC).isoformat()


def _apagar(
    pasta: Path,
    alvo: banco.Alvo,
    quando: datetime | None = None,
    descartes: int = 2,
) -> list[str]:
    """Registro e troca numa transação, páginas no outro arquivo e, por último, a conclusão."""
    with banco.abrir_exclusivo(pasta) as arm:
        banco.conferir_migracoes(arm)
        tabelas = banco.ler(arm.tx, WS_A)
        referidas = {x["sha256"] for x in tabelas["snapshot"].linhas}
        paginas = [
            sha
            for sha, conteudo in banco.paginas(arm.snap, WS_A)
            if sha in referidas and tem_contato(conteudo.decode())
        ]
        plano = banco.planejar(tabelas, _Reconhecedor(), alvo, paginas)
        with escrita(arm.tx) as tx:
            pedido = banco.registrar(tx, WS_A, alvo, "Pessoa", _agora())
            banco.registrar_paginas(tx, WS_A, pedido, paginas)
            for outro in sorted(plano.alvos - {alvo}):
                banco.registrar(tx, WS_A, outro, "Pessoa", _agora())
            banco.gravar(tx, WS_A, tabelas, plano.trocas)
        banco.compactar(arm.tx)
        assert banco.pendentes(arm.tx, WS_A)[alvo] == sorted(paginas)
        agora = quando or datetime.now(UTC)
        # Repetir o descarte, como depois de uma interrupção, não muda o resultado.
        for _ in range(descartes):
            arm.observacoes.descartar_por_exclusao(WS_A, paginas, agora)
        ServicoObservacoes(arm.observacoes).coletar_conteudo_sem_referencia(
            WS_A, prazo_minimo=timedelta(0)
        )
        banco.compactar(arm.snap)
        with escrita(arm.tx) as tx:
            banco.concluir(tx, WS_A, _agora())
        assert banco.pendentes(arm.tx, WS_A) == {}
    return paginas


def test_539_os_adaptadores_tiram_o_contato_dos_dois_bancos(cenario):
    pasta, alvo = cenario
    assert onde_esta(pasta) == ESPERADO
    assert any(r in retrato(pasta)["sift.sqlite3"] for r in _RASTROS)

    paginas = _apagar(pasta, alvo)

    # Antes de qualquer outra conexão: a de leitura faria o checkpoint no lugar do comando.
    for nome, conteudo in retrato(pasta).items():
        assert not [r for r in _RASTROS if r in conteudo], nome
    assert onde_esta(pasta) == set()
    with ArmazenamentoSqlite.abrir(pasta) as arm:
        solta = banco.paginas(arm.snap, WS_A)
        assert [sha for sha, conteudo in solta if tem_contato(conteudo.decode())] == []
        for sha in paginas:
            with pytest.raises(ConteudoApagado):
                arm.observacoes.ler_conteudo(WS_A, sha)
        with pytest.raises(ConteudoAusente):
            arm.observacoes.ler_conteudo(WS_A, "0" * 64)
    # O descarte antes dos 90 dias continua aceito pela conferência do backup.
    conferir_referencias(pasta / "sift.sqlite3", pasta / "snapshots.sqlite3")


def test_539_nenhum_resumo_guardado_confere_com_um_palpite(cenario):
    pasta, alvo = cenario
    adivinhados = palpites(pasta)  # calculados com o contato ainda no banco
    expostos = {(t, c) for t, c, h in resumos(pasta) if h in adivinhados}
    assert expostos >= {
        ("claim_evidence", "trecho_sha256"),
        ("claim_evidence_ref", "valor_sha256"),
        ("grafo_descarte", "recurso_sha256"),
        ("run_event", "carga"),
    }
    marcas = do_alvo(pasta, alvo[1], MARCAS)
    assert len({nome for nome, _ in marcas}) == len(MARCAS)

    _apagar(pasta, alvo)

    assert [x for x in resumos(pasta) if x[2] in adivinhados] == []
    assert marcas & do_alvo(pasta, alvo[1], MARCAS) == set()


def test_539_observacao_sem_alvo_nao_vira_alvo_nem_marca_quem_divide_a_pagina(cenario):
    pasta, alvo = cenario
    dividir_pagina_sem_alvo(pasta)

    _apagar(pasta, alvo)

    assert onde_esta(pasta) == set()
    with closing(sqlite3.connect(pasta / "sift.sqlite3")) as con:
        registrados = set(
            con.execute("SELECT alvo_tipo, alvo_id FROM exclusao_de_contato").fetchall()
        )
    # A unidade tem o telefone no próprio endereço. A `outra` só divide a página.
    assert registrados == {alvo, ("establishment", UNIDADE)}


def test_539_sem_os_dois_arquivos_nao_abre_nem_cria(tmp_path):
    pasta = tmp_path / "banco"
    with pytest.raises(ExclusaoRecusada), banco.abrir_exclusivo(pasta):
        pass
    assert not pasta.exists()

    pasta.mkdir()
    (pasta / "sift.sqlite3").touch()
    with pytest.raises(ExclusaoRecusada), banco.abrir_exclusivo(pasta):
        pass
    assert [p.name for p in pasta.iterdir()] == ["sift.sqlite3"]


@pytest.mark.parametrize("arquivo", ["sift.sqlite3", "snapshots.sqlite3"])
def test_539_com_outra_conexao_recusa_sem_mudar_nada(cenario, arquivo):
    pasta, _ = cenario
    with closing(sqlite3.connect(pasta / arquivo)) as outra:
        outra.execute("SELECT count(*) FROM sqlite_master").fetchone()
        antes = retrato(pasta)
        with pytest.raises(BancoOcupado), banco.abrir_exclusivo(pasta):
            pass
        assert retrato(pasta) == antes
        # A trava do outro arquivo, se chegou a ser pega, foi solta.
        livre = {"sift.sqlite3", "snapshots.sqlite3"} - {arquivo}
        with closing(sqlite3.connect(pasta / livre.pop(), timeout=0)) as terceira:
            terceira.execute("BEGIN IMMEDIATE")
            terceira.execute("ROLLBACK")
    with banco.abrir_exclusivo(pasta) as arm:
        banco.conferir_migracoes(arm)


def test_539_com_migracao_pendente_recusa(monkeypatch, tmp_path):
    pasta = tmp_path / "banco"
    crescer(
        monkeypatch,
        pasta,
        tmp_path / "codigo",
        transacional="0019_preparacao_por_empresa",
    )
    with banco.abrir_exclusivo(pasta) as arm, pytest.raises(ExclusaoRecusada):
        banco.conferir_migracoes(arm)


def test_539_um_registro_em_vigor_por_alvo(cenario):
    pasta, alvo = cenario
    with banco.abrir_exclusivo(pasta) as arm:
        with escrita(arm.tx) as tx:
            banco.registrar(tx, WS_A, alvo, "Primeira", _agora())
        assert banco.pendentes(arm.tx, WS_A) == {alvo: []}
        # Incompleto: não aceita outro pedido nem liberação.
        with pytest.raises(ErroPersistencia), escrita(arm.tx) as tx:
            banco.registrar(tx, WS_A, alvo, "Segunda", _agora())
        assert banco.desfazer(arm.tx, WS_A, alvo, "Segunda", _agora()) == 0

        banco.concluir(arm.tx, WS_A, _agora())
        with escrita(arm.tx) as tx:
            banco.registrar(tx, WS_A, alvo, "Segunda", _agora())
        registros = arm.tx.execute(
            "SELECT autor, desfeita_por FROM exclusao_de_contato"
            " WHERE workspace_id = ? ORDER BY rowid",
            (WS_A,),
        ).fetchall()
        assert registros == [("Primeira", "Segunda"), ("Segunda", None)]
        assert arm.evidencias.listar_alvos_apagados(WS_A) == {alvo}

        banco.concluir(arm.tx, WS_A, _agora())
        assert banco.desfazer(arm.tx, WS_A, alvo, "Segunda", _agora()) == 1
        assert banco.desfazer(arm.tx, WS_A, alvo, "Segunda", _agora()) == 0
        assert arm.evidencias.listar_alvos_apagados(WS_A) == frozenset()


def test_539_troca_recusada_ou_linha_sumida_nao_grava_nada(cenario):
    pasta, alvo = cenario
    with banco.abrir_exclusivo(pasta) as arm:
        tabelas = banco.ler(arm.tx, WS_A)
        certa = {("claim", 0): {"valor": MARCADOR}}
        errada = {**certa, ("claim", 1): {"valor": "valor-inventado"}}
        with (
            pytest.raises(
                ErroPersistencia, match=r"recusou a troca em claim \(valor\)"
            ) as recusa,
            escrita(arm.tx) as tx,
        ):
            banco.registrar(tx, WS_A, alvo, "Pessoa", _agora())
            banco.gravar(tx, WS_A, tabelas, errada)
        assert "valor-inventado" not in str(recusa.value)

        sumida = banco.ler(arm.tx, WS_A)
        sumida["claim"].linhas[0]["claim_id"] = "claim-que-nao-existe"
        with (
            pytest.raises(ErroPersistencia, match="Uma linha de claim não foi achada"),
            escrita(arm.tx) as tx,
        ):
            banco.registrar(tx, WS_A, alvo, "Pessoa", _agora())
            banco.gravar(tx, WS_A, sumida, certa)

        assert banco.ler(arm.tx, WS_A)["claim"].linhas == tabelas["claim"].linhas
        assert banco.pendentes(arm.tx, WS_A) == {}


def _deixar_sobra(arquivo: Path) -> None:
    """Conteúdo que já saiu de uma tabela e continua nas páginas livres do arquivo."""
    with closing(sqlite3.connect(arquivo)) as con:
        con.execute("PRAGMA secure_delete = OFF")
        con.execute("CREATE TABLE sobra (texto TEXT)")
        con.executemany("INSERT INTO sobra VALUES (?)", [(f"sobra {TEL}",)] * 2000)
        con.commit()
        con.execute("DROP TABLE sobra")


def test_539_sobra_de_apagamento_antigo_sai_na_compactacao(cenario):
    pasta, alvo = cenario
    arquivos = ("sift.sqlite3", "snapshots.sqlite3")
    for arquivo in arquivos:
        _deixar_sobra(pasta / arquivo)
    antes = retrato(pasta)
    assert all(TEL.encode() in antes[arquivo] for arquivo in arquivos)

    _apagar(pasta, alvo)

    for nome, conteudo in retrato(pasta).items():
        assert not [r for r in _RASTROS if r in conteudo], nome


def test_539_ler_e_fechar_nao_passa_o_wal_para_o_banco(cenario):
    """O que a simulação e a recusa fazem: abrir, conferir, ler e fechar sem mexer nos arquivos."""
    pasta, _ = cenario
    for arquivo in ("sift.sqlite3", "snapshots.sqlite3"):
        with closing(sqlite3.connect(pasta / arquivo)) as con:
            con.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
            con.execute("PRAGMA user_version = 1")
    antes = retrato(pasta)
    assert {"sift.sqlite3-wal", "snapshots.sqlite3-wal"} <= set(antes)

    with banco.abrir_exclusivo(pasta) as arm:
        banco.conferir_migracoes(arm)
        banco.ler(arm.tx, WS_A)

    assert retrato(pasta) == antes


def test_539_descarte_antes_dos_90_dias_confere_de_primeira(cenario):
    """Dentro do prazo, a conferência do backup só aceita o comprovante de exclusão."""
    pasta, alvo = cenario
    with closing(sqlite3.connect(pasta / "sift.sqlite3")) as con:
        (ultima,) = con.execute("SELECT max(capturado_em) FROM snapshot").fetchone()
    quando = datetime.fromisoformat(ultima) + timedelta(days=1)

    assert _apagar(pasta, alvo, quando=quando, descartes=1)

    conferir_referencias(pasta / "sift.sqlite3", pasta / "snapshots.sqlite3")


def test_539_bloqueio_existente_guarda_o_valor(cenario):
    pasta, alvo = cenario
    gravado = Banco(pasta, "bloqueio")
    gravado.listas.bloquear(
        WS_A,
        TipoDeBloqueio.TELEFONE,
        TEL,
        MotivoDoBloqueio.PEDIDO_DO_CONTATO,
        autor="Pessoa",
    )
    antes = gravado.bloqueios(WS_A)
    gravado.arm.fechar()
    assert [x for x in antes if tem_contato(x.valor)]

    _apagar(pasta, alvo)

    lido = Banco(pasta, "depois")
    with lido.arm:
        assert lido.bloqueios(WS_A) == antes
