"""Critérios da #103: backup online e restore verificado dos dois bancos SQLite do Beta.

Só dados sintéticos (domínios reservados, nomes fictícios). Os bancos ficam em
`<saida>/banco/` e entram no `sift backup` pela API de backup online.
"""

import builtins
import hashlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
import zlib
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from raio_x import cli, db
from raio_x.db import backup_sqlite
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.empresas import ServicoEmpresas
from raio_x.observacoes import ServicoObservacoes
from sinteticos import CNPJ_MATRIZ, CNPJ_RAIZ_NORTE_SUL, WS_A

TX = "banco/sift.sqlite3"
SNAP = "banco/snapshots.sqlite3"
PAGINA = b"<html><body>Contato sintetico</body></html>"


# ------------------------------------------------------------------ preparo
def _popular(armazenamento, ws=WS_A):
    empresas = ServicoEmpresas(armazenamento.empresas)
    observacoes = ServicoObservacoes(armazenamento.observacoes)
    cid = empresas.registrar_company(
        ws, "Empresa Exemplo", cnpj_raiz=CNPJ_RAIZ_NORTE_SUL
    ).entidade.company_id
    empresas.registrar_estabelecimento(ws, cid, cnpj_completo=CNPJ_MATRIZ)
    recurso = empresas.registrar_recurso(ws, "dominio", "example.com").entidade
    ocorrencia = observacoes.registrar_ocorrencia(
        ws,
        recurso,
        fonte="site",
        referencia_de_origem="https://example.com/contato",
        execucao="exec-1",
        politica_fonte="politica-v1",
    ).entidade
    # Ontem, e nunca uma data escrita no código: abrir o banco restaurado descarta
    # a página com mais de 90 dias (#580).
    ontem = datetime.now(UTC) - timedelta(days=1)
    snapshot = observacoes.registrar_snapshot(
        ws, ocorrencia, PAGINA, capturado_em=ontem
    ).entidade
    observacoes.registrar_observacao(
        ws,
        snapshot=snapshot,
        ocorrencia=ocorrencia,
        recurso=recurso,
        campo="telefone",
        valor="(11) 5555-0101",
        versao_extracao="1",
        lido_em=ontem,
    )


@pytest.fixture
def saida(tmp_path):
    """`saida/` com um arquivo comum e os dois bancos ABERTOS (WAL ativo, dados no `-wal`)."""
    pasta = tmp_path / "saida"
    pasta.mkdir()
    (pasta / "resultado.json").write_text('{"dados": []}', encoding="utf-8")
    armazenamento = ArmazenamentoSqlite.abrir(pasta_do_banco(pasta))
    _popular(armazenamento)
    yield pasta
    armazenamento.fechar()


def _backup(saida, tmp_path, nome="b.tar.gz"):
    arquivo = tmp_path / nome
    assert cli.main(["backup", str(saida), str(arquivo)]) == 0
    return arquivo


def _manifesto(arquivo):
    with tarfile.open(arquivo) as tar:
        return json.load(tar.extractfile("MANIFESTO.json"))


def _contagens(caminho):
    con = sqlite3.connect(caminho)
    try:
        return {
            t: con.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0]  # noqa: S608 — nomes de tabela do próprio banco.
            for (t,) in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
    finally:
        con.close()


def _sobras(pasta):
    return sorted(p.name for p in pasta.iterdir() if p.name.startswith("."))


# ------------------------------------------------------------------ constantes e local
def test_nomes_e_local_acompanham_o_adaptador(tmp_path):
    from raio_x.db import sqlite

    assert backup_sqlite.ARQUIVOS_BANCO == (
        sqlite.ARQUIVO_TRANSACIONAL,
        sqlite.ARQUIVO_SNAPSHOTS,
    )
    assert pasta_do_banco(tmp_path / "saida") == tmp_path / "saida" / "banco"
    assert backup_sqlite.RELATIVOS == (TX, SNAP)


# ------------------------------------------------------------------ backup com o banco aberto
def test_backup_com_banco_aberto_leva_os_dados_que_so_estao_no_wal(saida, tmp_path):
    wal = pasta_do_banco(saida) / "sift.sqlite3-wal"
    assert (
        wal.stat().st_size > 0
    )  # há dado confirmado que ainda não chegou ao arquivo principal

    arquivo = _backup(saida, tmp_path)

    manifesto = _manifesto(arquivo)
    assert set(manifesto["bancos"]) == {TX, SNAP}
    assert manifesto["bancos"][TX]["integrity_check"] == "ok"
    assert manifesto["bancos"][TX]["contagens"]["company"] == 1
    assert manifesto["bancos"][SNAP]["contagens"]["conteudo"] == 1
    assert {TX, SNAP} <= set(manifesto["arquivos"])
    with tarfile.open(arquivo) as tar:
        nomes = tar.getnames()
    assert "dados/banco/sift.sqlite3" in nomes
    assert not [n for n in nomes if n.endswith(("-wal", "-shm", "-journal"))]
    assert not [n for n in _sobras(tmp_path) if n.startswith(".sift-backup-banco-")]


def test_restore_devolve_banco_que_abre_com_integridade_contagens_e_checksum(
    saida, tmp_path
):
    arquivo = _backup(saida, tmp_path)
    manifesto = _manifesto(arquivo)
    restaurada = tmp_path / "restaurada"

    assert cli.main(["restaurar", str(arquivo), str(restaurada)]) == 0

    tx, snap = restaurada / TX, restaurada / SNAP
    for rel, caminho in ((TX, tx), (SNAP, snap)):
        obtido = backup_sqlite.conferir_banco(caminho)
        esperado = manifesto["bancos"][rel]
        assert obtido == esperado  # integrity_check ok, contagens e checksum
        assert hex(caminho.stat().st_mode & 0o777) == hex(0o600)
    with ArmazenamentoSqlite.abrir(pasta_do_banco(restaurada)) as restaurado:
        assert restaurado.tx.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert restaurado.tx.execute("SELECT nome FROM company").fetchall() == [
            ("Empresa Exemplo",)
        ]
        snapshot_id = restaurado.tx.execute(
            "SELECT snapshot_id FROM snapshot"
        ).fetchone()[0]
        assert (
            ServicoObservacoes(restaurado.observacoes).ler_conteudo(WS_A, snapshot_id)
            == PAGINA
        )


def test_backup_sem_banco_continua_sem_a_secao_bancos(tmp_path):
    origem = tmp_path / "origem"
    origem.mkdir()
    (origem / "resultado.json").write_text('{"dados": []}', encoding="utf-8")
    arquivo = tmp_path / "sem-banco.tar.gz"

    assert cli.main(["backup", str(origem), str(arquivo)]) == 0

    assert "bancos" not in _manifesto(arquivo)
    assert cli.main(["restaurar", str(arquivo), str(tmp_path / "volta")]) == 0
    assert (tmp_path / "volta" / "resultado.json").is_file()


# ------------------------------------------------------------------ escrita concorrente
def _escritor(caminho, parar, contador, base):
    """5 empresas por transação, para que uma cópia rasgada apareça como contagem quebrada."""
    con = sqlite3.connect(caminho, isolation_level=None, timeout=10)
    con.execute("PRAGMA busy_timeout = 10000")
    n = base
    while not parar.is_set():
        con.execute("BEGIN IMMEDIATE")
        for _ in range(5):
            n += 1
            con.execute(
                "INSERT INTO company (workspace_id, company_id, nome, criado_em)"
                " VALUES (?, ?, ?, ?)",
                (WS_A, f"c{n}", f"Empresa {n}", "2026-12-01T12:00:00+00:00"),
            )
        con.execute("COMMIT")
        contador[0] = n
    con.close()


def test_backup_com_escrita_concorrente_gera_copia_consistente(saida, tmp_path):
    caminho = pasta_do_banco(saida) / "sift.sqlite3"
    con = sqlite3.connect(caminho, isolation_level=None)
    con.execute("BEGIN IMMEDIATE")
    con.executemany(
        "INSERT INTO company (workspace_id, company_id, nome, criado_em) VALUES (?, ?, ?, ?)",
        [
            (WS_A, f"base{i}", f"Base {i}", "2026-12-01T12:00:00+00:00")
            for i in range(20000)
        ],
    )
    con.execute("COMMIT")
    base = con.execute("SELECT count(*) FROM company").fetchone()[0]
    con.close()
    contador = [0]
    parar = threading.Event()
    escritor = threading.Thread(target=_escritor, args=(caminho, parar, contador, 0))
    escritor.start()
    houve_sobreposicao = False
    try:
        while contador[0] == 0:
            pass
        for i in range(30):
            antes = base + contador[0]
            arquivo = _backup(saida, tmp_path, f"c{i}.tar.gz")
            depois = base + contador[0]
            bancos = _manifesto(arquivo)["bancos"]
            empresas = bancos[TX]["contagens"]["company"]
            # Cópia de um instante só: nunca no meio de uma transação de 5 linhas.
            assert (empresas - base) % 5 == 0
            assert antes <= empresas <= depois
            assert bancos[TX]["integrity_check"] == "ok"
            restaurada = tmp_path / f"r{i}"
            assert cli.main(["restaurar", str(arquivo), str(restaurada)]) == 0
            assert _contagens(restaurada / TX)["company"] == empresas
            houve_sobreposicao |= depois > antes
            if houve_sobreposicao and i >= 2:
                break
    finally:
        parar.set()
        escritor.join()
    assert houve_sobreposicao, "o escritor não gravou durante nenhum backup"


# ------------------------------------------------------------------ nunca cópia de bytes
class LeituraDeBytes(AssertionError):
    pass


@contextmanager
def _sem_leitura_de_bytes(monkeypatch, pasta_banco):
    proibidos = {
        os.path.realpath(pasta_banco / f"{n}{s}")
        for n in backup_sqlite.ARQUIVOS_BANCO
        for s in ("", "-wal", "-shm", "-journal")
    }

    def vigiar(funcao):
        def interna(arquivo, *args, **kwargs):
            if (
                isinstance(arquivo, str | bytes | os.PathLike)
                and os.path.realpath(os.fsdecode(arquivo)) in proibidos
            ):
                raise LeituraDeBytes(os.fsdecode(arquivo))
            return funcao(arquivo, *args, **kwargs)

        return interna

    monkeypatch.setattr(builtins, "open", vigiar(builtins.open))
    monkeypatch.setattr(io, "open", vigiar(io.open))
    monkeypatch.setattr(os, "open", vigiar(os.open))
    yield


def test_o_arquivo_do_banco_nunca_e_lido_por_copia_de_bytes(
    saida, tmp_path, monkeypatch
):
    with _sem_leitura_de_bytes(monkeypatch, pasta_do_banco(saida)):
        arquivo = _backup(saida, tmp_path)
    assert set(_manifesto(arquivo)["bancos"]) == {TX, SNAP}


def test_o_guarda_pega_um_backup_que_copia_o_arquivo_do_banco(
    saida, tmp_path, monkeypatch
):
    """Sem este teste, o guarda acima poderia passar sem vigiar nada."""
    monkeypatch.setattr(
        backup_sqlite,
        "_copiar_online",
        lambda origem, destino: shutil.copyfile(origem, destino),
    )
    with (
        _sem_leitura_de_bytes(monkeypatch, pasta_do_banco(saida)),
        pytest.raises(LeituraDeBytes),
    ):
        db.criar_backup(saida, tmp_path / "copia.tar.gz")
    assert not (tmp_path / "copia.tar.gz").exists()
    assert not [n for n in _sobras(tmp_path) if n.startswith(".sift-backup-banco-")]


# ------------------------------------------------------------------ recusas do backup
def test_backup_recusa_banco_de_origem_com_integridade_comprometida(
    saida, tmp_path, capsys
):
    anterior = _backup(saida, tmp_path, "anterior.tar.gz")
    bytes_anteriores = anterior.read_bytes()
    con = sqlite3.connect(pasta_do_banco(saida) / "sift.sqlite3")
    _pagina_sem_uso(con)
    con.commit()
    con.close()
    capsys.readouterr()

    assert cli.main(["backup", str(saida), str(anterior)]) == 1

    erro = capsys.readouterr().err
    assert "Backup recusado:" in erro and "integrity_check" in erro
    assert anterior.read_bytes() == bytes_anteriores  # o backup anterior não foi tocado
    assert not [n for n in _sobras(tmp_path) if "banco" in n or "parcial" in n]


def test_backup_recusa_banco_incompleto(saida, tmp_path, capsys):
    (pasta_do_banco(saida) / "snapshots.sqlite3").unlink()
    destino = tmp_path / "novo" / "b.tar.gz"

    assert cli.main(["backup", str(saida), str(destino)]) == 1

    erro = capsys.readouterr().err
    assert "Backup recusado: Banco incompleto: falta banco/snapshots.sqlite3" in erro
    assert not destino.parent.exists()


def test_backup_recusa_auxiliar_sem_o_arquivo_principal(tmp_path, capsys):
    origem = tmp_path / "saida"
    (origem / "banco").mkdir(parents=True)
    (origem / "banco" / "sift.sqlite3-wal").write_bytes(b"resto")

    assert cli.main(["backup", str(origem), str(tmp_path / "b.tar.gz")]) == 1

    assert "sem o arquivo principal do banco" in capsys.readouterr().err


@pytest.mark.parametrize("onde", ["fora.sqlite3", "banco/outro.db", "dados/x.bin"])
def test_backup_recusa_sqlite_fora_do_local_previsto(saida, tmp_path, capsys, onde):
    caminho = saida / onde
    caminho.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(caminho)
    con.execute("CREATE TABLE t (a)")
    con.commit()
    con.close()

    assert cli.main(["backup", str(saida), str(tmp_path / "b.tar.gz")]) == 1

    erro = capsys.readouterr().err
    assert f"{onde}: banco SQLite fora do local previsto" in erro
    assert "não pode ser copiado como arquivo comum" in erro
    assert not (tmp_path / "b.tar.gz").exists()


def test_backup_recusa_link_simbolico_no_lugar_do_banco(saida, tmp_path, capsys):
    real = tmp_path / "real.sqlite3"
    shutil.copy(pasta_do_banco(saida) / "snapshots.sqlite3", real)
    alvo = pasta_do_banco(saida) / "snapshots.sqlite3"
    alvo.unlink()
    alvo.symlink_to(real)

    assert cli.main(["backup", str(saida), str(tmp_path / "b.tar.gz")]) == 1

    assert "link simbólico" in capsys.readouterr().err


def test_falha_na_copia_online_nao_deixa_arquivo_nem_temporaria(
    saida, tmp_path, monkeypatch, capsys
):
    def falha(origem, destino):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(backup_sqlite, "_copiar_online", falha)

    assert cli.main(["backup", str(saida), str(tmp_path / "b.tar.gz")]) == 1

    assert (
        "a cópia online do banco falhou (OperationalError)" in capsys.readouterr().err
    )
    assert not (tmp_path / "b.tar.gz").exists()
    assert not [n for n in _sobras(tmp_path) if n.startswith(".")]


# ------------------------------------------------------------------ restore: adulteração
def _reescrever(
    origem, destino, *, arquivos=None, manifesto=None, recalcular=True, bancos=False
):
    """Copia o tar; `arquivos[nome](bytes)` altera `dados/<nome>` (None = remove) e
    `manifesto(dict)` altera o MANIFESTO. Com `recalcular`, o SHA-256 e o tamanho do
    manifesto acompanham o arquivo alterado: só o conteúdo do banco denuncia o dano. Com
    `bancos`, a seção `bancos` também é refeita para os bancos alterados que ainda abrem."""
    arquivos = arquivos or {}
    novo = {}
    with tarfile.open(origem) as entrada:
        corpo = json.load(entrada.extractfile("MANIFESTO.json"))
        with tarfile.open(destino, "w:gz") as saida:
            for m in entrada.getmembers():
                if m.name == "MANIFESTO.json":
                    continue
                dados = entrada.extractfile(m).read() if m.isfile() else None
                rel = m.name.removeprefix("dados/")
                if m.isfile() and rel in arquivos:
                    dados = arquivos[rel](dados)
                    if dados is None:
                        corpo["arquivos"].pop(rel)
                        continue
                    novo[rel] = dados
                    m.size = len(dados)
                if m.isfile():
                    saida.addfile(m, io.BytesIO(dados))
                else:
                    saida.addfile(m)
            if recalcular:
                for rel, dados in novo.items():
                    corpo["arquivos"][rel] = {
                        "sha256": hashlib.sha256(dados).hexdigest(),
                        "tamanho": len(dados),
                    }
                    if bancos and rel in backup_sqlite.RELATIVOS:
                        corpo["bancos"][rel] = _resumo_do_banco(dados)
            if manifesto:
                corpo = manifesto(corpo)
            texto = json.dumps(corpo).encode()
            info = tarfile.TarInfo("MANIFESTO.json")
            info.size = len(texto)
            saida.addfile(info, io.BytesIO(texto))


def _editar_sqlite(dados, funcao):
    with tempfile.TemporaryDirectory() as pasta:
        caminho = Path(pasta) / "b.sqlite3"
        caminho.write_bytes(dados)
        con = sqlite3.connect(caminho)
        funcao(con)
        con.commit()
        con.close()
        return caminho.read_bytes()


def _resumo_do_banco(dados):
    with tempfile.TemporaryDirectory() as pasta:
        caminho = Path(pasta) / "b.sqlite3"
        caminho.write_bytes(dados)
        return backup_sqlite.conferir_banco(caminho)


def _sql(*comandos):
    def aplicar(con):
        for comando in comandos:
            con.execute(comando)

    return lambda dados: _editar_sqlite(dados, aplicar)


def _pagina_sem_uso(con):
    """Tira o índice do esquema sem liberar as páginas: o `integrity_check` acusa."""
    con.execute("PRAGMA writable_schema = ON")
    con.execute("DELETE FROM sqlite_master WHERE name = 'company_raiz'")


def _sem_conteudo(con):
    con.execute("DELETE FROM conteudo")


def _conteudo_trocado(con):
    """Mantém sha256 e tamanho gravados e troca os bytes do conteúdo (mesmo tamanho)."""
    (tamanho,) = con.execute("SELECT tamanho FROM conteudo").fetchone()
    con.execute("DROP TRIGGER conteudo_imutavel")
    con.execute("UPDATE conteudo SET dados = ?", (zlib.compress(b"x" * tamanho),))


CASOS_NO_BANCO = {
    # nome: (arquivo, alteração do conteúdo, trecho esperado na recusa, refazer `bancos`)
    "linha_alterada_checksum": (
        TX,
        _sql("UPDATE company SET nome = 'Outra Empresa'"),
        "checksum diferem do manifesto",
        False,
    ),
    "linha_a_mais_contagem": (
        TX,
        _sql(
            "INSERT INTO company (workspace_id, company_id, nome, criado_em)"
            " VALUES ('ws-a', 'nova', 'Nova', '2026-12-01')"
        ),
        "contagens por tabela diferem do manifesto",
        False,
    ),
    "integrity_check": (
        TX,
        lambda d: _editar_sqlite(d, _pagina_sem_uso),
        "integrity_check reprovou",
        False,
    ),
    "magia_destruida": (TX, lambda d: b"X" * 16 + d[16:], "banco ilegível", False),
    "truncado": (SNAP, lambda d: d[: len(d) // 2], "banco ilegível", False),
    "snapshot_sem_conteudo": (
        SNAP,
        lambda d: _editar_sqlite(d, _sem_conteudo),
        "Snapshot(s) sem conteúdo",
        True,
    ),
    "conteudo_que_nao_bate_com_o_sha256": (
        SNAP,
        lambda d: _editar_sqlite(d, _conteudo_trocado),
        "não confere com o SHA-256 ou o tamanho",
        True,
    ),
}


@pytest.mark.parametrize("caso", CASOS_NO_BANCO)
def test_restore_recusa_banco_adulterado_mesmo_com_hash_do_arquivo_atualizado(
    caso, saida, tmp_path, capsys
):
    rel, alterar, motivo, refazer = CASOS_NO_BANCO[caso]
    bom = _backup(saida, tmp_path)
    ruim = tmp_path / "ruim.tar.gz"
    _reescrever(bom, ruim, arquivos={rel: alterar}, bancos=refazer)
    destino = tmp_path / "restaurada"
    capsys.readouterr()

    assert cli.main(["restaurar", str(ruim), str(destino)]) == 1

    erro = capsys.readouterr().err
    assert erro.startswith("Restauração recusada:")
    assert motivo in erro
    assert not destino.exists()
    assert not [n for n in _sobras(tmp_path) if "restaurando" in n]


def test_um_byte_do_banco_alterado_no_backup_e_recusado_pelo_hash(
    saida, tmp_path, capsys
):
    bom = _backup(saida, tmp_path)
    ruim = tmp_path / "ruim.tar.gz"

    def virar_um_byte(dados):
        meio = len(dados) // 2
        return dados[:meio] + bytes([dados[meio] ^ 0x01]) + dados[meio + 1 :]

    _reescrever(bom, ruim, arquivos={TX: virar_um_byte}, recalcular=False)
    destino = tmp_path / "restaurada"
    capsys.readouterr()

    assert cli.main(["restaurar", str(ruim), str(destino)]) == 1

    assert (
        f"Conteúdo diferente do manifesto (adulterado ou corrompido): {TX}"
        in capsys.readouterr().err
    )
    assert not destino.exists()


def _sem_secao(corpo):
    corpo.pop("bancos")
    return corpo


def _so_o_transacional(corpo):
    corpo["bancos"].pop(SNAP)
    return corpo


def _checksum_trocado(corpo):
    corpo["bancos"][TX]["checksum"] = "0" * 64
    return corpo


def _integridade_declarada_falha(corpo):
    corpo["bancos"][TX]["integrity_check"] = "falhou"
    return corpo


def _contagem_negativa(corpo):
    corpo["bancos"][TX]["contagens"]["company"] = -1
    return corpo


CASOS_NO_MANIFESTO = {
    "sem_a_secao_bancos": (_sem_secao, "sem a seção `bancos`"),
    "so_um_banco_listado": (_so_o_transacional, "precisa listar o banco transacional"),
    "checksum_trocado": (_checksum_trocado, "checksum diferem do manifesto"),
    "integridade_declarada_falha": (
        _integridade_declarada_falha,
        "entrada de `bancos` inválida",
    ),
    "contagem_invalida": (_contagem_negativa, "entrada de `bancos` inválida"),
}


@pytest.mark.parametrize("caso", CASOS_NO_MANIFESTO)
def test_restore_recusa_manifesto_de_bancos_incompleto_ou_incoerente(
    caso, saida, tmp_path, capsys
):
    alterar, motivo = CASOS_NO_MANIFESTO[caso]
    bom = _backup(saida, tmp_path)
    ruim = tmp_path / "ruim.tar.gz"
    _reescrever(bom, ruim, manifesto=alterar)
    destino = tmp_path / "restaurada"
    capsys.readouterr()

    assert cli.main(["restaurar", str(ruim), str(destino)]) == 1

    assert motivo in capsys.readouterr().err
    assert not destino.exists()


def test_restore_recusa_backup_sem_um_dos_bancos(saida, tmp_path, capsys):
    bom = _backup(saida, tmp_path)
    ruim = tmp_path / "ruim.tar.gz"
    _reescrever(
        bom,
        ruim,
        arquivos={SNAP: lambda d: None},
        manifesto=_so_o_transacional,
    )
    destino = tmp_path / "restaurada"
    capsys.readouterr()

    assert cli.main(["restaurar", str(ruim), str(destino)]) == 1

    assert "precisa listar o banco transacional" in capsys.readouterr().err
    assert not destino.exists()


def test_restore_recusa_banco_listado_ausente_do_tar(saida, tmp_path, capsys):
    bom = _backup(saida, tmp_path)
    ruim = tmp_path / "ruim.tar.gz"
    _reescrever(bom, ruim, arquivos={SNAP: lambda d: None})
    capsys.readouterr()

    assert cli.main(["restaurar", str(ruim), str(tmp_path / "restaurada")]) == 1

    assert f"Banco do manifesto ausente no backup: {SNAP}" in capsys.readouterr().err


def test_restore_recusa_sqlite_escondido_como_arquivo_comum(saida, tmp_path, capsys):
    """Um banco que não consta de `bancos` não passa só porque tem hash no manifesto."""
    bom = _backup(saida, tmp_path)
    escondido = _editar_sqlite(b"", lambda con: con.execute("CREATE TABLE t (a)"))
    final = tmp_path / "final.tar.gz"
    with tarfile.open(bom) as entrada, tarfile.open(final, "w:gz") as saida_tar:
        corpo = json.load(entrada.extractfile("MANIFESTO.json"))
        for m in entrada.getmembers():
            if m.name != "MANIFESTO.json":
                saida_tar.addfile(m, entrada.extractfile(m) if m.isfile() else None)
        pasta = tarfile.TarInfo("dados/x")
        pasta.type = tarfile.DIRTYPE
        saida_tar.addfile(pasta)
        info = tarfile.TarInfo("dados/x/extra.bin")
        info.size = len(escondido)
        saida_tar.addfile(info, io.BytesIO(escondido))
        corpo["diretorios"].append("x")
        corpo["arquivos"]["x/extra.bin"] = {
            "sha256": hashlib.sha256(escondido).hexdigest(),
            "tamanho": len(escondido),
        }
        texto = json.dumps(corpo).encode()
        m = tarfile.TarInfo("MANIFESTO.json")
        m.size = len(texto)
        saida_tar.addfile(m, io.BytesIO(texto))
    capsys.readouterr()

    assert cli.main(["restaurar", str(final), str(tmp_path / "restaurada")]) == 1

    assert (
        "x/extra.bin: banco SQLite no backup sem verificação" in capsys.readouterr().err
    )
    assert not (tmp_path / "restaurada").exists()


def test_recusa_nao_toca_destino_existente_nem_guarda_anterior(saida, tmp_path, capsys):
    bom = _backup(saida, tmp_path)
    ruim = tmp_path / "ruim.tar.gz"
    _reescrever(bom, ruim, arquivos={TX: _sql("UPDATE company SET nome = 'Outra'")})
    destino = tmp_path / "destino" / "saida"
    (destino / "banco").mkdir(parents=True)
    (destino / "banco" / "sift.sqlite3").write_bytes(b"banco atual")
    (destino / "resultado.json").write_text("atual", encoding="utf-8")
    antes = sorted(
        (p.relative_to(destino), p.read_bytes())
        for p in destino.rglob("*")
        if p.is_file()
    )

    assert cli.main(["restaurar", str(ruim), str(destino), "--substituir"]) == 1

    depois = sorted(
        (p.relative_to(destino), p.read_bytes())
        for p in destino.rglob("*")
        if p.is_file()
    )
    assert depois == antes
    assert not [p for p in destino.parent.iterdir() if p.name != "saida"]


def test_restore_com_substituir_guarda_o_banco_anterior_e_instala_o_verificado(
    saida, tmp_path
):
    bom = _backup(saida, tmp_path)
    destino = tmp_path / "destino" / "saida"
    (destino / "banco").mkdir(parents=True)
    (destino / "banco" / "sift.sqlite3").write_bytes(b"banco atual")

    assert cli.main(["restaurar", str(bom), str(destino), "--substituir"]) == 0

    anteriores = [p for p in destino.parent.iterdir() if ".anterior-" in p.name]
    assert len(anteriores) == 1
    assert (anteriores[0] / "banco" / "sift.sqlite3").read_bytes() == b"banco atual"
    assert backup_sqlite.conferir_banco(destino / TX)["integrity_check"] == "ok"


# ------------------------------------------------------------------ mesma versão na checagem e na extração
def test_backup_trocado_depois_da_abertura_restaura_o_banco_validado(
    saida, tmp_path, monkeypatch
):
    validado = _backup(saida, tmp_path, "validado.tar.gz")
    contagem_validada = _manifesto(validado)["bancos"][TX]["contagens"]["company"]
    con = sqlite3.connect(pasta_do_banco(saida) / "sift.sqlite3")
    con.execute(
        "INSERT INTO company (workspace_id, company_id, nome, criado_em)"
        " VALUES ('ws-a', 'depois', 'Depois', '2026-12-02')"
    )
    con.commit()
    con.close()
    troca = _backup(saida, tmp_path, "troca.tar.gz")
    assert (
        _manifesto(troca)["bancos"][TX]["contagens"]["company"] == contagem_validada + 1
    )
    alvo = tmp_path / "alvo.tar.gz"
    shutil.copy(validado, alvo)
    verificar = backup_sqlite.conferir_bancos
    chamadas = []

    def verificar_e_trocar(*args, **kwargs):
        verificar(*args, **kwargs)
        chamadas.append(1)
        os.replace(troca, alvo)  # publicação atômica de outra versão sobre o mesmo nome

    monkeypatch.setattr(backup_sqlite, "conferir_bancos", verificar_e_trocar)
    destino = tmp_path / "restaurada"

    db.restaurar_backup(alvo, destino)

    assert len(chamadas) == 1
    assert _contagens(destino / TX)["company"] == contagem_validada


# ------------------------------------------------------------------ CLI real
def _cli(*args):
    return subprocess.run(  # noqa: S603 — interpretador do próprio teste, sem shell.
        [sys.executable, "-m", "raio_x", *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_cli_real_faz_backup_do_banco_aberto_e_recusa_o_adulterado(saida, tmp_path):
    arquivo = tmp_path / "real.tar.gz"
    feito = _cli("backup", str(saida), str(arquivo))
    assert feito.returncode == 0, feito.stderr
    assert "Backup criado:" in feito.stdout

    volta = _cli("restaurar", str(arquivo), str(tmp_path / "volta"))
    assert volta.returncode == 0, volta.stderr
    assert (
        backup_sqlite.conferir_banco(tmp_path / "volta" / TX)["integrity_check"] == "ok"
    )

    ruim = tmp_path / "ruim.tar.gz"
    _reescrever(arquivo, ruim, arquivos={TX: _sql("UPDATE company SET nome = 'Outra'")})
    recusa = _cli("restaurar", str(ruim), str(tmp_path / "nao-criada"))
    assert recusa.returncode == 1
    assert "Restauração recusada:" in recusa.stderr
    assert f"{TX}: checksum diferem do manifesto" in recusa.stderr
    assert "Traceback" not in recusa.stderr
    assert not (tmp_path / "nao-criada").exists()


# ------------------------------------------------------------------ conferência isolada
def _banco(tmp_path, *comandos, nome="x.sqlite3"):
    caminho = tmp_path / nome
    con = sqlite3.connect(caminho)
    for comando in comandos:
        con.execute(comando)
    con.commit()
    con.close()
    return caminho


def test_conferir_banco_cobre_tabela_sem_rowid(tmp_path):
    caminho = _banco(
        tmp_path,
        "CREATE TABLE t (a TEXT, b INTEGER, PRIMARY KEY (a, b)) WITHOUT ROWID",
        "INSERT INTO t VALUES ('y', 2), ('x', 1)",
    )
    outro = _banco(
        tmp_path,
        "CREATE TABLE t (a TEXT, b INTEGER, PRIMARY KEY (a, b)) WITHOUT ROWID",
        "INSERT INTO t VALUES ('x', 1), ('y', 2)",
        nome="y.sqlite3",
    )

    resumo = backup_sqlite.conferir_banco(caminho)

    assert resumo["contagens"] == {"t": 2}
    assert resumo["checksum"] == backup_sqlite.conferir_banco(outro)["checksum"]


def test_conferir_banco_recusa_referencia_orfa_e_arquivo_que_nao_e_banco(tmp_path):
    orfao = _banco(
        tmp_path,
        "CREATE TABLE p (id INTEGER PRIMARY KEY)",
        "CREATE TABLE f (p INTEGER REFERENCES p (id))",
        "INSERT INTO f VALUES (7)",
    )
    texto = tmp_path / "texto.sqlite3"
    texto.write_text("isto nao e um banco de dados" * 20, encoding="utf-8")

    with pytest.raises(db.ErroBackup, match="foreign_key_check"):
        backup_sqlite.conferir_banco(orfao)
    with pytest.raises(db.ErroBackup, match="banco ilegível"):
        backup_sqlite.conferir_banco(texto)


def test_conferir_referencias_recusa_bancos_sem_as_tabelas_esperadas(tmp_path):
    vazio = _banco(tmp_path, "CREATE TABLE a (b)")

    with pytest.raises(db.ErroBackup, match="ilegíveis"):
        backup_sqlite.conferir_referencias(vazio, vazio)


def test_backup_recusa_pasta_no_lugar_do_arquivo_do_banco(tmp_path, capsys):
    origem = tmp_path / "saida"
    (origem / "banco" / "sift.sqlite3").mkdir(parents=True)

    assert cli.main(["backup", str(origem), str(tmp_path / "b.tar.gz")]) == 1

    assert "banco/sift.sqlite3 não é um arquivo regular" in capsys.readouterr().err


def test_restore_recusa_entrada_de_banco_sem_todos_os_campos(saida, tmp_path, capsys):
    def sem_checksum(corpo):
        corpo["bancos"][TX].pop("checksum")
        return corpo

    bom = _backup(saida, tmp_path)
    ruim = tmp_path / "ruim.tar.gz"
    _reescrever(bom, ruim, manifesto=sem_checksum)
    capsys.readouterr()

    assert cli.main(["restaurar", str(ruim), str(tmp_path / "restaurada")]) == 1

    assert f"{TX}: entrada de `bancos` inválida" in capsys.readouterr().err
