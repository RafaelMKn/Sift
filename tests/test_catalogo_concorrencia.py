"""Processos reais publicando e consultando o mesmo catálogo (#112)."""

import multiprocessing
import time
from pathlib import Path
from typing import Any

from catalogo_processos import leitor, publicador, segurar_trava
from catalogo_sintetico import FONTE_RFB, lote_estabelecimentos, manifesto_de
from raio_x.catalogo import listar_versoes, publicar, versao_atual

CONTEXTO = multiprocessing.get_context("spawn")


def _resultado(fila: Any, tempo: float = 120) -> Any:
    tipo, valor = fila.get(timeout=tempo)
    assert tipo == "ok", valor
    return valor


def test_leitor_em_outro_processo_nunca_le_versao_incompleta(tmp_path: Path) -> None:
    raiz = tmp_path / "c"
    # A versão 1 já existe, para o leitor ter o que ler desde o início.
    publicar(
        raiz,
        estabelecimentos=lote_estabelecimentos(5),
        fonte_estabelecimentos=FONTE_RFB,
    )
    tamanhos = [6, 7, 8, 9, 10, 11]
    fila_p, fila_l = CONTEXTO.Queue(), CONTEXTO.Queue()
    parar, pronto = CONTEXTO.Event(), CONTEXTO.Event()
    ler = CONTEXTO.Process(target=leitor, args=(str(raiz), parar, pronto, fila_l))
    pub = CONTEXTO.Process(target=publicador, args=(str(raiz), tamanhos, fila_p))
    ler.start()
    assert pronto.wait(60), "o leitor não conseguiu a primeira leitura"
    pub.start()
    try:
        versoes = _resultado(fila_p)
        parar.set()
        vistas = _resultado(fila_l)
    finally:
        parar.set()
        for p in (pub, ler):
            p.join(30)
            if p.is_alive():
                p.kill()
    contagem = {
        v: manifesto_de(raiz, v)["tabelas"]["estabelecimento"]["linhas"]
        for v in listar_versoes(raiz)
    }
    assert len(versoes) == len(tamanhos)
    assert vistas, "o leitor não leu nada"
    for versao, total in vistas:
        assert total == contagem[versao], (versao, total)
    assert versao_atual(raiz) == versoes[-1]


def test_dois_publicadores_ao_mesmo_tempo_geram_sequencia_unica_e_encadeada(
    tmp_path: Path,
) -> None:
    raiz = tmp_path / "c"
    fila_a, fila_b = CONTEXTO.Queue(), CONTEXTO.Queue()
    a = CONTEXTO.Process(target=publicador, args=(str(raiz), [3, 4, 5], fila_a))
    b = CONTEXTO.Process(target=publicador, args=(str(raiz), [13, 14, 15], fila_b))
    a.start()
    b.start()
    try:
        versoes = _resultado(fila_a) + _resultado(fila_b)
    finally:
        for p in (a, b):
            p.join(30)
            if p.is_alive():
                p.kill()
    publicadas = listar_versoes(raiz)
    assert sorted(versoes) == publicadas and len(set(versoes)) == 6
    assert [int(v.split("-")[0]) for v in publicadas] == [1, 2, 3, 4, 5, 6]
    anteriores = [manifesto_de(raiz, v)["versao_anterior"] for v in publicadas]
    assert anteriores == [None, *publicadas[:-1]]
    assert versao_atual(raiz) == publicadas[-1]


def test_publicador_espera_a_trava_de_outro_processo(tmp_path: Path) -> None:
    raiz = tmp_path / "c"
    publicar(
        raiz,
        estabelecimentos=lote_estabelecimentos(3),
        fonte_estabelecimentos=FONTE_RFB,
    )
    pegou, soltar = CONTEXTO.Event(), CONTEXTO.Event()
    dono = CONTEXTO.Process(target=segurar_trava, args=(str(raiz), pegou, soltar))
    fila = CONTEXTO.Queue()
    espera = CONTEXTO.Process(target=publicador, args=(str(raiz), [9], fila))
    dono.start()
    assert pegou.wait(60)
    espera.start()
    try:
        time.sleep(0.5)  # tempo de sobra para o publicador chegar à trava
        assert espera.is_alive() and len(listar_versoes(raiz)) == 1
        soltar.set()
        assert len(_resultado(fila)) == 1
    finally:
        soltar.set()
        for p in (dono, espera):
            p.join(30)
            if p.is_alive():
                p.kill()
    assert len(listar_versoes(raiz)) == 2


def test_trava_e_liberada_quando_o_processo_dono_termina(tmp_path: Path) -> None:
    raiz = tmp_path / "c"
    raiz.mkdir()
    pegou, soltar = CONTEXTO.Event(), CONTEXTO.Event()
    dono = CONTEXTO.Process(target=segurar_trava, args=(str(raiz), pegou, soltar))
    dono.start()
    assert pegou.wait(60)
    dono.kill()  # morte à força: o SO solta o flock
    dono.join(30)
    publicar(
        raiz,
        estabelecimentos=lote_estabelecimentos(2),
        fonte_estabelecimentos=FONTE_RFB,
    )
    assert len(listar_versoes(raiz)) == 1
