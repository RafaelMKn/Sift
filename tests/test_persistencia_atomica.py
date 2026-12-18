"""Escrita atômica de JSON do workspace (EF.15): falha no meio não corrompe o anterior."""

import errno
import json
import os
import stat

import pytest

from raio_x.arquivos import gravar_json_atomico


def _sobras(pasta):
    return [p.name for p in pasta.iterdir() if p.name.endswith(".tmp")]


def test_grava_json_legivel_com_versao_de_esquema_na_frente(tmp_path):
    alvo = tmp_path / "workspace" / "x.json"

    gravar_json_atomico(alvo, {"a": "ação"}, versao_esquema=3)

    assert json.loads(alvo.read_text(encoding="utf-8")) == {
        "versao_esquema": 3,
        "a": "ação",
    }
    assert next(iter(json.loads(alvo.read_text(encoding="utf-8")))) == "versao_esquema"
    assert "ação" in alvo.read_text(encoding="utf-8")  # ensure_ascii=False
    assert _sobras(alvo.parent) == []


def test_sem_versao_grava_os_dados_como_estao(tmp_path):
    alvo = tmp_path / "lista.json"

    gravar_json_atomico(alvo, [1, 2])

    assert json.loads(alvo.read_text(encoding="utf-8")) == [1, 2]


def test_versao_existente_nos_dados_e_substituida_sem_duplicar(tmp_path):
    alvo = tmp_path / "x.json"

    gravar_json_atomico(alvo, {"versao_esquema": 1, "k": 1}, versao_esquema=2)

    assert json.loads(alvo.read_text(encoding="utf-8")) == {"versao_esquema": 2, "k": 1}


def test_versao_com_dados_que_nao_sao_objeto_e_erro(tmp_path):
    with pytest.raises(TypeError):
        gravar_json_atomico(tmp_path / "x.json", [1], versao_esquema=1)
    assert list(tmp_path.iterdir()) == []


def test_dado_nao_serializavel_preserva_o_json_anterior(tmp_path):
    alvo = tmp_path / "x.json"
    gravar_json_atomico(alvo, {"ok": 1})
    antes = alvo.read_bytes()

    with pytest.raises(TypeError):
        gravar_json_atomico(alvo, {"ok": 1, "ruim": {1, 2, 3}})

    assert alvo.read_bytes() == antes
    assert _sobras(tmp_path) == []


@pytest.mark.parametrize("ponto", ["fsync", "replace"])
def test_falha_no_meio_da_escrita_preserva_o_json_anterior(
    tmp_path, monkeypatch, ponto
):
    alvo = tmp_path / "x.json"
    gravar_json_atomico(alvo, {"geracao": 1}, versao_esquema=1)
    antes = alvo.read_bytes()

    def falha(*_a, **_k):
        raise OSError(errno.ENOSPC, "sem espaço (simulado)")

    monkeypatch.setattr(os, ponto, falha)
    with pytest.raises(OSError, match="simulado"):
        gravar_json_atomico(alvo, {"geracao": 2}, versao_esquema=1)
    monkeypatch.undo()

    assert alvo.read_bytes() == antes
    assert json.loads(alvo.read_text(encoding="utf-8"))["geracao"] == 1
    assert _sobras(tmp_path) == []


def test_escrita_interrompida_no_write_nao_deixa_arquivo_parcial(tmp_path, monkeypatch):
    alvo = tmp_path / "x.json"
    gravar_json_atomico(alvo, {"geracao": 1})
    antes = alvo.read_bytes()
    escrever = os.write

    def escreve_so_metade_e_falha(fd, dados):
        escrever(fd, dados[: len(dados) // 2])
        raise OSError(errno.EIO, "queda no meio da escrita (simulada)")

    monkeypatch.setattr(os, "write", escreve_so_metade_e_falha)
    with pytest.raises(OSError, match="simulada"):
        gravar_json_atomico(alvo, {"geracao": 2, "texto": "x" * 1000})
    monkeypatch.undo()

    assert alvo.read_bytes() == antes
    assert _sobras(tmp_path) == []


def test_temporario_nasce_na_mesma_pasta_do_destino(tmp_path, monkeypatch):
    alvo = tmp_path / "sub" / "x.json"
    origens = []
    substituir = os.replace

    def espia(origem, destino):
        origens.append((os.path.dirname(origem), os.fspath(destino)))
        substituir(origem, destino)

    monkeypatch.setattr(os, "replace", espia)
    gravar_json_atomico(alvo, {"a": 1})

    assert origens == [(str(alvo.parent), str(alvo))]


@pytest.mark.skipif(os.name == "nt", reason="modo POSIX")
def test_substituir_preserva_o_modo_do_arquivo_existente(tmp_path):
    alvo = tmp_path / "x.json"
    alvo.write_text("{}", encoding="utf-8")
    alvo.chmod(0o600)

    gravar_json_atomico(alvo, {"a": 1})

    assert stat.S_IMODE(alvo.stat().st_mode) == 0o600


@pytest.mark.skipif(os.name == "nt", reason="modo POSIX")
def test_novo_e_privado_e_substituicao_preserva_modo_com_umask_022(tmp_path):
    novo = tmp_path / "novo.json"
    existente = tmp_path / "existente.json"
    existente.touch()
    existente.chmod(0o640)
    anterior = os.umask(0o022)
    try:
        gravar_json_atomico(novo, {"a": 1})
        gravar_json_atomico(existente, {"a": 2})
    finally:
        os.umask(anterior)
    assert stat.S_IMODE(novo.stat().st_mode) == 0o600
    assert stat.S_IMODE(existente.stat().st_mode) == 0o640


@pytest.mark.skipif(os.name == "nt", reason="fsync de diretório POSIX")
@pytest.mark.parametrize("ponto", ["abrir_pasta", "sincronizar_pasta"])
def test_falha_ao_sincronizar_pasta_preserva_json_completo(
    tmp_path, monkeypatch, ponto
):
    abrir, fsync = os.open, os.fsync

    def abrir_pasta(caminho, flags, *args):
        if caminho == tmp_path:
            raise OSError(errno.EIO, "falha ao abrir diretório")
        return abrir(caminho, flags, *args)

    def sincronizar_pasta(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError(errno.EIO, "falha ao sincronizar diretório")
        fsync(fd)

    if ponto == "abrir_pasta":
        monkeypatch.setattr(os, "open", abrir_pasta)
    else:
        monkeypatch.setattr(os, "fsync", sincronizar_pasta)
    alvo = tmp_path / "novo.json"
    gravar_json_atomico(alvo, {"a": 1})
    assert json.loads(alvo.read_text(encoding="utf-8")) == {"a": 1}
    assert _sobras(tmp_path) == []
