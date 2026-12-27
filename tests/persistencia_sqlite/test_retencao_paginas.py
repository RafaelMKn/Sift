"""#353. Somente bancos descartáveis, páginas sintéticas e relógio controlado."""

import hashlib
import multiprocessing
import sqlite3
import tarfile
import zlib
from datetime import UTC, datetime, timedelta

import pytest
import saida_sintetica

from raio_x import cli, db, empresas
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.empresas import Alvo, ServicoEmpresas
from raio_x.erros import ErroBackup, ErroPersistencia, ErroSift
from raio_x.evidencias import ServicoEvidencias
from raio_x.migracao_beta import POLITICA_FONTE, WORKSPACE_BETA, migrar
from raio_x.observacoes import ServicoObservacoes
from raio_x.site.manifesto import FONTE_SITES
from saida_sintetica import construir_saida, sufixos_da_saida_sintetica

T = datetime(2024, 1, 1, tzinfo=UTC)
LIMITE = T + timedelta(days=90)
DEPOIS = LIMITE + timedelta(microseconds=1)
WS = "beta"
URL = "https://example.com/"
TRECHO = "Atendimento presencial com hora marcada"
PAG = f"<p>{TRECHO}</p>".encode()


@pytest.fixture
def arm(tmp_path):
    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path / "saida")) as banco:
        yield banco


def _capturar(
    arm, data=T, *, ws=WS, fonte="site", pagina=PAG, execucao="a", politica="p1"
):
    obs = ServicoObservacoes(arm.observacoes, agora=lambda: data)
    recurso = (
        ServicoEmpresas(arm.empresas)
        .registrar_recurso(ws, "dominio", "example.com")
        .entidade
    )
    origem = obs.registrar_ocorrencia(
        ws,
        recurso,
        fonte=fonte,
        referencia_de_origem=URL,
        execucao=execucao,
        politica_fonte=politica,
    ).entidade
    return obs.registrar_snapshot(ws, origem, pagina, capturado_em=data).entidade


def _rodar(arm, agora=DEPOIS, simular=False):
    return ServicoObservacoes(arm.observacoes, agora=lambda: agora).expirar_paginas(
        WS, simular=simular
    )


def _ler(arm, snap):
    return ServicoObservacoes(arm.observacoes).ler_conteudo(
        snap.workspace_id, snap.snapshot_id
    )


def _vencido(arm, snap):
    with pytest.raises(ErroSift) as erro:
        _ler(arm, snap)
    assert not isinstance(erro.value, ErroPersistencia)
    assert erro.value.codigo == "conteudo_vencido"
    assert TRECHO not in str(erro.value)


def test_limite_ultima_coleta_e_workspace(arm):
    antiga = _capturar(arm, T - timedelta(days=3))
    nova = _capturar(arm, T, fonte=FONTE_SITES, execucao="b")
    outra = _capturar(arm, ws="outro")
    so_antiga = _capturar(arm, T - timedelta(days=1), pagina=b"antiga")
    assert _rodar(arm, LIMITE) == 1
    _vencido(arm, so_antiga)
    assert _ler(arm, antiga) == _ler(arm, nova) == PAG
    assert _rodar(arm, simular=True) == 1
    assert _ler(arm, nova) == PAG
    assert _rodar(arm) == 1
    assert _rodar(arm) == 0
    _vencido(arm, nova)
    assert _ler(arm, outra) == PAG
    assert (
        ServicoObservacoes(arm.observacoes).ler_conteudo(WS, outra.snapshot_id) is None
    )


def test_preserva_claim_e_origem(arm):
    s = _capturar(arm)
    empresa = (
        ServicoEmpresas(arm.empresas).registrar_company(WS, "Oficina Exemplo").entidade
    )
    ev = ServicoEvidencias(
        arm.evidencias, arm.observacoes, fonte_restrita=lambda _: False
    )
    c = ev.registrar_claim(
        WS,
        alvo=Alvo("company", empresa.company_id),
        campo="servico",
        valor=TRECHO,
        dimensao="comercial",
        natureza="fato",
    ).entidade
    e = ev.registrar_evidencia(
        WS, snapshot_id=s.snapshot_id, trecho=TRECHO, url_origem=URL, tipo="observado"
    ).entidade
    ev.vincular(WS, c.claim_id, e.evidence_id)
    antes = ev.evidencias_do_claim(WS, c.claim_id)
    assert (e.trecho, e.url_origem, e.coletada_em, s.sha256) == (
        TRECHO,
        URL,
        T.isoformat(),
        hashlib.sha256(PAG).hexdigest(),
    )
    assert _rodar(arm) == 1
    assert ev.obter_claim(WS, c.claim_id) == c
    assert ev.obter_evidencia(WS, e.evidence_id) == e
    assert ev.evidencias_do_claim(WS, c.claim_id) == antes
    assert ServicoObservacoes(arm.observacoes).obter_snapshot(WS, s.snapshot_id) == s
    _vencido(arm, s)


@pytest.mark.parametrize(
    "dados,codigo",
    [
        (None, "conteudo_ausente"),
        (b"quebrado", "conteudo_ilegivel"),
        (zlib.compress(PAG)[:-1], "conteudo_ilegivel"),
        (zlib.compress(PAG) + b"x", "conteudo_ilegivel"),
        (zlib.compress(b"x" * len(PAG)), "conteudo_alterado"),
    ],
)
def test_nao_mascara_corrupcao(arm, dados, codigo):
    s = _capturar(arm)
    arm.snap.execute("DELETE FROM conteudo")
    if dados is not None:
        arm.snap.execute(
            "INSERT INTO conteudo(workspace_id,sha256,tamanho,dados,criado_em) VALUES(?,?,?,?,?)",
            (WS, s.sha256, len(PAG), dados, T.isoformat()),
        )
        with pytest.raises(ErroPersistencia):
            _rodar(arm)
    assert not arm.snap.execute("SELECT 1 FROM descarte_pagina").fetchone()
    with pytest.raises(ErroPersistencia) as erro:
        _ler(arm, s)
    assert erro.value.codigo == codigo
    assert TRECHO not in str(erro.value)


@pytest.mark.parametrize("data", ["inválida", "2024-01-01", "2024-01-01T01:01:01"])
def test_data_invalida_ou_fonte_mista_preserva(arm, data):
    s = _capturar(arm)
    _capturar(arm, fonte="rfb")
    outro = _capturar(arm, pagina=b"outro")
    arm.observacoes.inserir_snapshot(
        WS,
        "invalido",
        _capturar(arm, execucao="b").occurrence_id,
        outro.sha256,
        5,
        data,
        T.isoformat(),
    )
    assert _rodar(arm) == 0
    assert _ler(arm, s) == PAG and _ler(arm, outro) == b"outro"


def test_falha_entre_marca_e_remocao_retomada_e_recoleta(arm):
    s = _capturar(arm)
    arm.snap.execute("""CREATE TEMP TRIGGER falhar BEFORE DELETE ON conteudo
    WHEN EXISTS (SELECT 1 FROM descarte_pagina) BEGIN SELECT RAISE(ABORT,'interromper'); END""")
    with pytest.raises(ErroPersistencia):
        _rodar(arm)
    assert _ler(arm, s) == PAG
    assert not arm.snap.execute("SELECT 1 FROM descarte_pagina").fetchone()
    arm.snap.execute("DROP TRIGGER falhar")
    with ArmazenamentoSqlite.abrir(arm.caminho_snapshots.parent) as novo:
        assert _rodar(novo) == 1
        _vencido(novo, s)
        recente = _capturar(novo, DEPOIS, execucao="b")
        assert _rodar(novo) == 0
        assert _ler(arm, recente) == PAG
        assert not arm.snap.execute("SELECT 1 FROM descarte_pagina").fetchone()
        arm.snap.execute("DELETE FROM conteudo")
        with pytest.raises(ErroPersistencia):
            _ler(novo, recente)


def test_restaurar_backup_anterior_e_posterior_ao_descarte(arm, tmp_path):
    from test_backup_restore_banco import _reescrever, _sql, SNAP

    s = _capturar(arm)
    origem = tmp_path / "saida"
    antes = db.criar_backup(origem, tmp_path / "antes.tar.gz")
    antigo = tmp_path / "antigo.tar.gz"
    _reescrever(
        antes,
        antigo,
        arquivos={
            SNAP: _sql(
                "DROP TRIGGER invalidar_descarte",
                "DROP TABLE descarte_pagina",
                "ALTER TABLE conteudo DROP COLUMN reativado_por",
                "DELETE FROM schema_migracao WHERE versao='0003_descarte_pagina'",
            )
        },
        bancos=True,
    )
    for nome, copia in (("antigo", antigo), ("antes", antes)):
        destino = tmp_path / nome
        original = copia.read_bytes()
        db.restaurar_backup(copia, destino)
        with ArmazenamentoSqlite.abrir(pasta_do_banco(destino)) as volta:
            _vencido(volta, s)
        assert _ler(arm, s) == PAG and copia.read_bytes() == original
    assert _rodar(arm) == 1
    depois = db.criar_backup(origem, tmp_path / "depois.tar.gz")
    db.restaurar_backup(depois, tmp_path / "depois")
    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path / "depois")) as volta:
        _vencido(volta, s)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM descarte_pagina",
        "UPDATE descarte_pagina SET ultima_coleta='invalida'",
        "UPDATE descarte_pagina SET tamanho=tamanho+1",
        "UPDATE descarte_pagina SET workspace_id='outro'",
        "UPDATE descarte_pagina SET descartado_em=ultima_coleta",
        "UPDATE descarte_pagina SET comprovante=printf('%064d',0)",
    ],
)
def test_comprovante_incoerente_bloqueia_restauracao(arm, tmp_path, sql):
    from test_backup_restore_banco import _reescrever, _sql, SNAP

    s = _capturar(arm)
    assert _rodar(arm) == 1
    copia = db.criar_backup(tmp_path / "saida", tmp_path / "bom.tar.gz")
    ruim = tmp_path / "ruim.tar.gz"
    _reescrever(copia, ruim, arquivos={SNAP: _sql(sql)}, bancos=True)
    with pytest.raises(ErroBackup):
        db.restaurar_backup(ruim, tmp_path / "volta")
    assert not (tmp_path / "volta").exists()
    arm.snap.execute(sql)
    with pytest.raises(ErroPersistencia):
        _ler(arm, s)
    with pytest.raises(ErroBackup):
        db.criar_backup(tmp_path / "saida", tmp_path / "invalido.tar.gz")


def _disputar(pasta, s, canal):
    from raio_x.erros import BancoOcupado

    with ArmazenamentoSqlite.abrir(pasta, busy_timeout_ms=100) as a:
        _capturar(a, DEPOIS, execucao="b", pagina=b"outra")
        canal.send("pronto")
        assert canal.recv() == "durante"
        assert _ler(a, s) == PAG
        with pytest.raises(BancoOcupado):
            _capturar(a, DEPOIS, execucao="b")
        canal.send("ocupado")
        assert canal.recv() == "depois"
        _vencido(a, s)
        nova = _capturar(a, DEPOIS, execucao="b")
        canal.send(nova)
    canal.close()


def test_dois_processos_leem_e_gravam_durante_remocao(arm):
    s = _capturar(arm)
    ctx = multiprocessing.get_context("spawn")
    canal, filho = ctx.Pipe()
    processo = ctx.Process(
        target=_disputar, args=(arm.caminho_snapshots.parent, s, filho)
    )
    processo.start()
    filho.close()

    def sincronizar():
        canal.send("durante")
        return int(canal.poll(10) and canal.recv() == "ocupado")

    try:
        assert canal.poll(20) and canal.recv() == "pronto"
        arm.snap.create_function("sincronizar", 0, sincronizar)
        arm.snap.execute("""CREATE TEMP TRIGGER sincroniza BEFORE DELETE ON conteudo
            WHEN sincronizar()<>1 BEGIN SELECT RAISE(ABORT,'tempo'); END""")
        assert _rodar(arm) == 1
        canal.send("depois")
        assert canal.poll(15)
        nova = canal.recv()
        assert _ler(arm, nova) == PAG
        assert _rodar(arm) == 0
    finally:
        canal.close()
        processo.join(10)
        if processo.is_alive():
            processo.terminate()
            processo.join()
    assert processo.exitcode == 0


def test_cli_simulacao_conta_igual_e_lotes_de_50(arm, tmp_path, capsys):
    for i in range(101):
        _capturar(arm, pagina=f"pagina {i}".encode())
    args = ["retencao-paginas", "--saida", str(tmp_path / "saida"), "--workspace", WS]
    assert cli.main([*args, "--simular"]) == 0
    assert "elegiveis=101 removidos=0" in capsys.readouterr().out
    assert arm.snap.execute("SELECT count(*) FROM conteudo").fetchone() == (101,)
    lotes = [0]

    def rastrear(sql):
        if sql.startswith("DELETE FROM conteudo"):
            lotes[-1] += 1
        if sql == "COMMIT":
            lotes.append(0)

    arm.snap.set_trace_callback(rastrear)
    assert _rodar(arm, simular=True) == 101
    assert _rodar(arm) == 101
    assert [n for n in lotes if n] == [50, 50, 1]
    _capturar(arm, pagina=b"proxima")
    assert cli.main(args) == 0
    assert "elegiveis=1 removidos=1" in capsys.readouterr().out
    assert cli.main(args) == 0
    assert "elegiveis=0 removidos=0" in capsys.readouterr().out


def test_cli_recusa_workspace_invalido_sem_criar_banco(tmp_path, capsys):
    destino = tmp_path / "vazio"
    args = ["retencao-paginas", "--saida", str(destino)]
    assert cli.main([*args, "--workspace", "dado privado"]) == 1
    erro = capsys.readouterr().err
    assert "workspace_id inválido" in erro and "dado privado" not in erro
    assert cli.main(args) == 1
    assert "Banco ausente" in capsys.readouterr().err
    assert not destino.exists()


def test_web_retem_antes_de_servir_e_apos_24h(arm, tmp_path, monkeypatch):
    uvicorn = pytest.importorskip("uvicorn")
    s = _capturar(arm)

    def servidor(*args, **kwargs):
        _vencido(arm, s)

    monkeypatch.setattr(uvicorn, "run", servidor)
    monkeypatch.setattr(cli, "_app_da_web", lambda *_: object())
    assert cli.main(["web", "--saida", str(tmp_path / "saida")]) == 0
    nova = _capturar(arm, execucao="b")
    esperas = []

    def esperar(segundos):
        esperas.append(segundos)
        if len(esperas) == 1:
            assert _ler(arm, nova) == PAG
            return False
        return True

    cli._retencao_diaria(tmp_path / "saida", esperar)
    assert esperas == [86400, 86400]
    _vencido(arm, nova)


def test_simular_nao_aplica_migracoes_nem_altera_os_arquivos(tmp_path, capsys):
    pasta = tmp_path / "saida"
    with ArmazenamentoSqlite.abrir(pasta_do_banco(pasta)) as a:
        _capturar(a)
        a.snap.executescript("""
            DROP TRIGGER invalidar_descarte;
            DROP TABLE descarte_pagina;
            ALTER TABLE conteudo DROP COLUMN reativado_por;
            DELETE FROM schema_migracao WHERE versao='0003_descarte_pagina';
        """)

    def inventario():
        return {
            p.name: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            for p in pasta_do_banco(pasta).iterdir()
        }

    antes = inventario()
    assert cli.main(["retencao-paginas", "--saida", str(pasta), "--simular"]) == 0
    assert "elegiveis=1 removidos=0" in capsys.readouterr().out
    assert inventario() == antes


def test_sem_gravar_referencia_nova_na_falha_e_retoma(arm, monkeypatch):
    s = _capturar(arm)
    assert _rodar(arm) == 1

    def falhar(*_):
        raise sqlite3.OperationalError("interrupção")

    with monkeypatch.context() as mp:
        mp.setattr(arm.observacoes, "inserir_snapshot", falhar)
        with pytest.raises(ErroPersistencia):
            _capturar(arm, DEPOIS, execucao="b")
    assert arm.tx.execute("SELECT count(*) FROM snapshot").fetchone() == (1,)
    _vencido(arm, s)
    assert _rodar(arm) == 0
    nova = _capturar(arm, DEPOIS, execucao="b")
    assert _rodar(arm) == 0
    assert _ler(arm, nova) == PAG


def test_compensacao_da_transacao_unica_preserva_descarte(arm, monkeypatch, tmp_path):
    s = _capturar(arm)
    assert _rodar(arm) == 1

    def falhar():
        raise sqlite3.OperationalError("database is locked")

    with monkeypatch.context() as mp:
        mp.setattr(arm, "_confirmar_transacional", falhar)
        with pytest.raises(ErroPersistencia), arm.transacao_unica():
            _capturar(arm, DEPOIS, execucao="b")
    assert not arm.tx.in_transaction and not arm.snap.in_transaction
    assert arm.tx.execute("SELECT count(*) FROM snapshot").fetchone() == (1,)
    _vencido(arm, s)
    db.criar_backup(tmp_path / "saida", tmp_path / "apos-falha.tar.gz")
    with arm.transacao_unica():
        nova = _capturar(arm, DEPOIS, execucao="b")
    assert _rodar(arm) == 0
    assert _ler(arm, nova) == PAG


def test_reenvio_idempotente_nao_restaura_pagina_vencida(arm):
    s = _capturar(arm)
    assert _rodar(arm) == 1
    repetido = _capturar(arm, DEPOIS)
    assert repetido == s
    _vencido(arm, s)


@pytest.mark.parametrize("vencida", [False, True])
def test_restauracao_preserva_bytes_sem_descarte_e_banco_transacional(
    arm, tmp_path, vencida
):
    _capturar(arm, T if vencida else datetime.now(UTC))
    copia = db.criar_backup(tmp_path / "saida", tmp_path / "antes.tar.gz")
    destino = db.restaurar_backup(copia, tmp_path / "depois")
    with tarfile.open(copia, mode="r:gz") as tar:
        for nome in ("sift.sqlite3", "snapshots.sqlite3"):
            with tar.extractfile(f"dados/banco/{nome}") as original:
                mudou = (destino / "banco" / nome).read_bytes() != original.read()
                assert mudou == (vencida and nome == "snapshots.sqlite3")


def test_restauracao_aplica_por_workspace_antes_de_trocar(arm, tmp_path, monkeypatch):
    a = _capturar(arm)
    b = _capturar(arm, ws="outro")
    original = db.criar_backup(tmp_path / "saida", tmp_path / "isolado.tar.gz")
    destino = tmp_path / "volta"
    trocar = db._trocar

    def conferir(preparo, saida):
        assert not destino.exists()
        with ArmazenamentoSqlite.abrir(pasta_do_banco(preparo)) as preparado:
            _vencido(preparado, a)
            _vencido(preparado, b)
        trocar(preparo, saida)

    monkeypatch.setattr(db, "_trocar", conferir)
    assert db.restaurar_backup(original, destino) == destino
    assert _ler(arm, a) == _ler(arm, b) == PAG


def test_comprovante_trocado_entre_hashes(arm, tmp_path):
    s = _capturar(arm)
    _capturar(arm, pagina=b"x" * len(PAG))
    assert _rodar(arm) == 2
    arm.snap.execute(
        "UPDATE descarte_pagina SET comprovante=(SELECT comprovante FROM descarte_pagina WHERE sha256<>?) WHERE sha256=?",
        (s.sha256, s.sha256),
    )
    with pytest.raises(ErroPersistencia):
        _ler(arm, s)
    with pytest.raises(ErroBackup):
        db.criar_backup(tmp_path / "saida", tmp_path / "trocado.tar.gz")


def test_entrada_invalida_antes_da_remocao(arm):
    s = _capturar(arm)
    with pytest.raises(ErroSift):
        _rodar(arm, simular=None)
    with pytest.raises(ErroSift):
        _rodar(arm, agora=T.replace(tzinfo=None))
    with pytest.raises(ErroPersistencia), arm.transacao_unica():
        _rodar(arm)
    assert _ler(arm, s) == PAG


def _marcas(arm):
    return arm.snap.execute(
        "SELECT * FROM descarte_pagina ORDER BY workspace_id,sha256"
    ).fetchall()


def _falha_final():
    raise sqlite3.OperationalError("database is locked")


def test_compensacao_mista_preserva_marcas_e_outro_workspace(
    arm, tmp_path, monkeypatch
):
    s = _capturar(arm)
    outro = _capturar(arm, ws="outro")
    presente = _capturar(arm, DEPOIS, pagina=b"ativa")
    assert _rodar(arm) == 1
    assert (
        ServicoObservacoes(arm.observacoes, agora=lambda: DEPOIS).expirar_paginas(
            "outro", simular=False
        )
        == 1
    )
    antes = _marcas(arm)
    with monkeypatch.context() as mp:
        mp.setattr(arm, "_confirmar_transacional", _falha_final)
        with pytest.raises(ErroPersistencia), arm.transacao_unica():
            _capturar(arm, DEPOIS, execucao="c")
            _capturar(arm, DEPOIS, execucao="d")
            _capturar(arm, DEPOIS, execucao="e", pagina=b"nova")
            _capturar(arm, DEPOIS, execucao="f", pagina=b"ativa")
    with ArmazenamentoSqlite.abrir(arm.caminho_snapshots.parent) as volta:
        assert _marcas(volta) == antes
        assert volta.snap.execute("SELECT count(*) FROM conteudo").fetchone() == (1,)
        assert _ler(volta, presente) == b"ativa"
        _vencido(volta, s)
        _vencido(volta, outro)
    copia = db.criar_backup(tmp_path / "saida", tmp_path / "valido.tar.gz")
    db.restaurar_backup(copia, tmp_path / "isolada")
    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path / "isolada")) as volta:
        _vencido(volta, s)
        _vencido(volta, outro)


def test_falha_entre_delete_e_reposicao_desfaz_compensacao(arm, monkeypatch, tmp_path):
    s = _capturar(arm)
    assert _rodar(arm) == 1
    arm.snap.execute("""CREATE TEMP TRIGGER falhar_reposicao BEFORE INSERT ON descarte_pagina
        BEGIN SELECT RAISE(ABORT,'mensagem sigilosa'); END""")
    monkeypatch.setattr(arm, "_confirmar_transacional", _falha_final)
    with (
        pytest.raises(ErroPersistencia, match="compensa") as erro,
        arm.transacao_unica(),
    ):
        _capturar(arm, DEPOIS, execucao="b")
        _capturar(arm, DEPOIS, execucao="c", pagina=b"nova")
    assert "sigilosa" not in str(erro.value)
    assert not arm.tx.in_transaction and not arm.snap.in_transaction
    assert arm.snap.execute("SELECT count(*) FROM conteudo").fetchone() == (2,)
    assert not _marcas(arm)
    with pytest.raises(ErroPersistencia):
        _ler(arm, s)
    with pytest.raises(ErroBackup):
        db.criar_backup(tmp_path / "saida", tmp_path / "pendente.tar.gz")


@pytest.mark.parametrize("nova_trava", [False, True])
def test_commit_incerto_nao_apaga_o_que_foi_confirmado(arm, monkeypatch, nova_trava):
    s = _capturar(arm)
    assert _rodar(arm) == 1

    def confirmar_e_falhar():
        arm.tx.execute("COMMIT")
        if nova_trava:
            arm.tx.execute("BEGIN IMMEDIATE")
        _falha_final()

    monkeypatch.setattr(arm, "_confirmar_transacional", confirmar_e_falhar)
    with pytest.raises(ErroPersistencia), arm.transacao_unica():
        nova = _capturar(arm, DEPOIS, execucao="b")
    assert _ler(arm, nova) == _ler(arm, s) == PAG
    assert not _marcas(arm)


def test_comprovante_ignorado_nao_apaga_bytes(arm):
    s = _capturar(arm)
    arm.snap.execute("""CREATE TEMP TRIGGER ignorar BEFORE INSERT ON descarte_pagina
        BEGIN SELECT RAISE(IGNORE); END""")
    with pytest.raises(ErroPersistencia):
        _rodar(arm)
    assert _ler(arm, s) == PAG
    assert not _marcas(arm)


@pytest.mark.parametrize("simular", [True, False])
def test_retencao_nao_encobre_reativacao_sem_confirmacao(arm, simular):
    _capturar(arm)
    assert _rodar(arm) == 1
    with pytest.raises(RuntimeError), arm.execucao.transacao():
        _capturar(arm, DEPOIS, execucao="b")
        raise RuntimeError
    with pytest.raises(ErroPersistencia, match="Reativação"):
        _rodar(arm, simular=simular)
    assert not _marcas(arm)
    assert arm.snap.execute("SELECT count(*) FROM conteudo").fetchone() == (1,)


def test_reversao_externa_nao_reexpoe_conteudo(arm, tmp_path):
    s = _capturar(arm)
    assert _rodar(arm) == 1
    with pytest.raises(RuntimeError), arm.execucao.transacao():
        _capturar(arm, DEPOIS, execucao="b")
        raise RuntimeError
    with (
        ArmazenamentoSqlite.abrir(arm.caminho_snapshots.parent) as volta,
        pytest.raises(ErroPersistencia),
    ):
        _ler(volta, s)
    with pytest.raises(ErroBackup):
        db.criar_backup(tmp_path / "saida", tmp_path / "parcial.tar.gz")


# ------------------------------------------------- páginas trazidas pela migração do Beta
ANTIGA = "2024-01-01T10:05:00+00:00"


def _migrar_sintetica(tmp_path, monkeypatch):
    """Migração real sobre fixture sintética, com as capturas já antigas."""
    monkeypatch.setattr(empresas, "_sufixos_publicos", sufixos_da_saida_sintetica)
    monkeypatch.setattr(saida_sintetica, "COLETADO_EM", ANTIGA)
    s = construir_saida(tmp_path)
    migrar(s.pasta, backup=tmp_path / "pre-migracao.tar.gz")
    return s


def _paginas_migradas(banco):
    return banco.tx.execute(
        "SELECT s.snapshot_id, s.sha256, s.occurrence_id, o.fonte, o.politica_fonte "
        "FROM snapshot s JOIN source_occurrence o ON o.workspace_id=s.workspace_id "
        "AND o.occurrence_id=s.occurrence_id WHERE s.workspace_id=? ORDER BY s.snapshot_id",
        (WORKSPACE_BETA,),
    ).fetchall()


def _expirar_migradas(banco, agora):
    return ServicoObservacoes(banco.observacoes, agora=lambda: agora).expirar_paginas(
        WORKSPACE_BETA, simular=False
    )


def _assert_migradas_vencidas(banco, paginas):
    obs = ServicoObservacoes(banco.observacoes)
    for sid, *_ in paginas:
        with pytest.raises(ErroSift) as erro:
            obs.ler_conteudo(WORKSPACE_BETA, sid)
        assert erro.value.codigo == "conteudo_vencido"


def test_issue_353_pagina_migrada_vence_apos_90_dias(tmp_path, monkeypatch):
    s = _migrar_sintetica(tmp_path, monkeypatch)
    captura = datetime.fromisoformat(ANTIGA)
    with ArmazenamentoSqlite.abrir(pasta_do_banco(s.pasta)) as banco:
        paginas = _paginas_migradas(banco)
        hashes = {p[1] for p in paginas}
        assert paginas and {p[4] for p in paginas} == {POLITICA_FONTE}
        assert all(p[3].startswith("https://") for p in paginas)
        assert _expirar_migradas(banco, captura + timedelta(days=90)) == 0
        depois = captura + timedelta(days=90, microseconds=1)
        assert _expirar_migradas(banco, depois) == len(hashes)
        _assert_migradas_vencidas(banco, paginas)
        assert _paginas_migradas(banco) == paginas
    # Reimportar não é nova coleta: os bytes não voltam.
    migrar(s.pasta, backup=tmp_path / "de-novo.tar.gz")
    with ArmazenamentoSqlite.abrir(pasta_do_banco(s.pasta)) as banco:
        _assert_migradas_vencidas(banco, paginas)


@pytest.mark.parametrize("migrada_primeiro", [True, False])
def test_mesmo_sha_migrado_e_capturado_vence_so_com_os_dois(arm, migrada_primeiro):
    ocorrencias = [(URL, POLITICA_FONTE), (FONTE_SITES, "p1")]
    if not migrada_primeiro:
        ocorrencias.reverse()
    datas = (T, T + timedelta(days=10))
    snaps = [
        _capturar(arm, data, fonte=fonte, politica=politica, execucao=str(i))
        for i, ((fonte, politica), data) in enumerate(
            zip(ocorrencias, datas, strict=True)
        )
    ]
    assert _rodar(arm) == 0  # só a primeira gravação venceu
    assert _ler(arm, snaps[0]) == PAG
    assert _rodar(arm, datas[1] + timedelta(days=90, microseconds=1)) == 1
    for s in snaps:
        _vencido(arm, s)


@pytest.mark.parametrize("fonte", ["rfb", URL])
def test_fonte_que_nao_e_pagina_de_site_continua_preservada(arm, fonte):
    s = _capturar(arm, fonte=fonte, politica="p1")
    assert _rodar(arm) == 0
    assert _ler(arm, s) == PAG


def test_backup_e_restauracao_com_pagina_migrada_vencida(tmp_path, monkeypatch):
    s = _migrar_sintetica(tmp_path, monkeypatch)
    antes = db.criar_backup(s.pasta, tmp_path / "antes.tar.gz")
    db.restaurar_backup(antes, tmp_path / "volta")
    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path / "volta")) as banco:
        paginas = _paginas_migradas(banco)
        _assert_migradas_vencidas(banco, paginas)
    depois = db.criar_backup(tmp_path / "volta", tmp_path / "depois.tar.gz")
    db.restaurar_backup(depois, tmp_path / "outra")
    with ArmazenamentoSqlite.abrir(pasta_do_banco(tmp_path / "outra")) as banco:
        _assert_migradas_vencidas(banco, paginas)


def test_pagina_incoerente_nao_segura_as_outras_vencidas(arm):
    snaps = [_capturar(arm, pagina=f"pagina {i}".encode()) for i in range(60)]
    ruim = min(snaps, key=lambda s: s.sha256)  # cai no primeiro lote
    arm.snap.execute("DELETE FROM conteudo WHERE sha256=?", (ruim.sha256,))
    arm.snap.execute(
        "INSERT INTO conteudo(workspace_id,sha256,tamanho,dados,criado_em) VALUES(?,?,?,?,?)",
        (WS, ruim.sha256, ruim.tamanho, b"quebrado", T.isoformat()),
    )
    for simular in (True, False):
        with pytest.raises(ErroPersistencia) as erro:
            _rodar(arm, simular=simular)
        assert erro.value.codigo == "conteudo_ilegivel"
    assert arm.snap.execute("SELECT sha256 FROM conteudo").fetchall() == [
        (ruim.sha256,)
    ]
    assert len(_marcas(arm)) == 59
    for s in snaps:
        if s != ruim:
            _vencido(arm, s)
