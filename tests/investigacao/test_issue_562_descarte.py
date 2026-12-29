"""#562, regra 2: o descarte é retomado quando a investigação volta, sem repetir o comando.

Só dados sintéticos, sem rede.
"""

import logging
import re
import zlib
from contextlib import contextmanager
from functools import partial

import pytest
from duravel_sintetico import WS
from test_analise_duravel import Queda
from test_investigacao_servico import B, C, Servidor, servico, site
from test_issue_477_leitura import (
    SEM_CONTATO,
    TRES,
    Cai,
    analisar_tudo,
    do_run,
    ler_dois_sites,
    preparar,
)
from test_issue_477_pagina_apagada import apagadas, guardadas
from test_issue_477_porta import P2, abrir, apagar, estado, iniciar, nova_prospeccao
from test_qualificacao_servico import CNPJ, OUTRO_CNPJ, TELEFONE, Cenario, pagina

from raio_x.db import sqlite_exclusao
from raio_x.db.sqlite import pasta_do_banco
from raio_x.db.sqlite_base import escrita
from raio_x.db.sqlite_observacoes import ObservacoesSqlite
from raio_x.erros import ErroPersistencia
from raio_x.execucao.exclusao_contato import ExclusaoIncompleta, desfazer_exclusao

pytestmark = pytest.mark.integracao

COM_CONTATO = f"<p>Telefone comercial: {TELEFONE}</p>"
DIGITOS = re.sub(r"\D", "", TELEFONE)[2:]  # sem o DDD
# O valor inteiro: o registro traz hora e id, e um pedaço curto apareceria por acaso.
FORA_DO_LOG = (TELEFONE, TELEFONE.split()[-1], DIGITOS, "disco cheio")


def site_que_liga_na_segunda_pagina():
    """O primeiro site traz o telefone do alvo; o CNPJ dele só aparece no segundo."""
    return Servidor(**{C: COM_CONTATO, B: pagina(telephone="(11) 5555-0142")})


def falha(*_, **__):
    raise ErroPersistencia(f"disco cheio {TELEFONE}")


def no_log(registros):
    """Os registros que levam o contato ou a mensagem do erro."""
    ditos = [str(r.__dict__) for r in registros]
    return [d for d in ditos if any(valor in d for valor in FORA_DO_LOG)]


@contextmanager
def queda_no_descarte(monkeypatch):
    """O processo morre depois de anotar a página e antes de apagá-la."""

    def cai(*_, **__):
        raise Queda

    with monkeypatch.context() as remendo, pytest.raises(Queda):
        remendo.setattr(ObservacoesSqlite, "descartar_por_exclusao", cai)
        yield


def na_leitura(saida, monkeypatch):
    c, run = preparar(saida)
    with abrir(saida) as arm, queda_no_descarte(monkeypatch):
        ler_dois_sites(arm, c, run, site_que_liga_na_segunda_pagina())
    return c, run


def sem_ler(saida, monkeypatch, *, de_volta_a_fila=False):
    """A investigação que o contato apagado alcança é cancelada sem ler o site de novo."""
    with abrir(saida) as arm:
        c = Cenario(arm, com_ia=False)
        run, *_ = nova_prospeccao(arm, P2, TRES, com_cnpj=(7,))
        s = servico(arm, Cai(B, **{C: SEM_CONTATO}), agora=c.agora)
        iniciar(s, P2, site(7, C, B))
        with pytest.raises(Queda):
            s.executar(run)
        c.agora.avancar(seconds=421)  # o lease da leitura interrompida venceu
        if de_volta_a_fila:
            s = servico(arm, Servidor(), agora=c.agora)
            s.pausar(run)
            s.executar(run)
            assert s.retomar(run).estado == "na_fila"
    apagar(saida, c.alvo)
    with abrir(saida) as arm, queda_no_descarte(monkeypatch):
        servico(arm, Servidor(), agora=c.agora).executar(run)
    return c, run


def na_analise(saida, monkeypatch):
    with abrir(saida) as arm:
        c = Cenario(arm, com_ia=False)
        [run] = nova_prospeccao(arm, P2, (7,), com_cnpj=(7,))
        rede = Servidor(**{B: pagina(telephone=None)})
        s = servico(arm, rede, agora=c.agora, ia_com_limite=True)
        iniciar(s, P2, site(7, B))
        s.executar(run)
    apagar(saida, c.alvo)
    with abrir(saida) as arm, queda_no_descarte(monkeypatch):
        analisar_tudo(arm, c.agora, CNPJ)
    return c, run


# Como se chega à queda, o estado em que a investigação fica e o que ela vira na volta.
SITUACOES = {
    "lendo": (na_leitura, "cancelando", "cancelada"),
    "sem-ler": (sem_ler, "cancelando", "cancelada"),
    "de-volta-a-fila": (
        partial(sem_ler, de_volta_a_fila=True),
        "cancelada",
        "cancelada",
    ),
    "na-analise": (na_analise, "concluida", "concluida"),
}


def voltar(s, run, volta):
    if volta == "direto":
        s.executar(run)
        return
    for _ in range(5):
        if (proxima := s.proxima()) is None:
            return
        s.executar(proxima)
    raise AssertionError("a fila não esvazia")


def nos_arquivos(saida):
    return b"".join(p.read_bytes() for p in pasta_do_banco(saida).iterdir())


def com_o_telefone(arm):
    """Os valores das duas bases, com as páginas abertas, que ainda trazem o telefone."""
    achados = []
    for banco in (arm.tx, arm.snap):
        tabelas = banco.execute("SELECT name FROM sqlite_master WHERE type='table'")
        for (tabela,) in tabelas.fetchall():
            for linha in banco.execute(f'SELECT * FROM "{tabela}"').fetchall():  # noqa: S608
                for valor in tuple(linha):
                    if isinstance(valor, bytes):
                        valor = zlib.decompress(valor).decode()
                    if DIGITOS in re.sub(r"[ .()+\-]", "", str(valor)):
                        achados.append(tabela)
    return achados


@pytest.mark.parametrize("volta", ["pela-fila", "direto"])
@pytest.mark.parametrize("situacao", SITUACOES)
def test_issue_562_o_descarte_e_retomado_quando_a_investigacao_volta(
    tmp_path, monkeypatch, situacao, volta
):
    chegar, na_queda, na_volta = SITUACOES[situacao]
    c, run = chegar(tmp_path, monkeypatch)
    c.agora.avancar(hours=1)
    with abrir(tmp_path) as arm:
        s = servico(arm, Servidor(), agora=c.agora)
        assert s.ler(run).estado == na_queda
        sobra = {
            sha: dados
            for sha, dados in arm.snap.execute("SELECT sha256, dados FROM conteudo")
            if sha in apagadas(arm)
        }
        assert sobra
        voltar(s, run, volta)
        assert not sobra.keys() & guardadas(arm)
        assert not com_o_telefone(arm)
        assert not [d for d in sobra.values() if d in nos_arquivos(tmp_path)]
        assert s.ler(run).estado == na_volta
        antes = estado(arm)
        voltar(s, run, volta)
        assert estado(arm) == antes


def test_issue_562_falha_na_retomada_nao_segura_a_fila_nem_leva_o_contato_ao_log(
    tmp_path, monkeypatch, caplog
):
    c, run = preparar(tmp_path)
    with abrir(tmp_path) as arm:
        [outra] = nova_prospeccao(arm, "p-3", (8,), cnpj=OUTRO_CNPJ)
        antes = guardadas(arm)
        s = servico(arm, Servidor(), agora=c.agora)
        with monkeypatch.context() as remendo:
            remendo.setattr(ObservacoesSqlite, "descartar_por_exclusao", falha)
            with pytest.raises(ErroPersistencia):
                ler_dois_sites(arm, c, run, site_que_liga_na_segunda_pagina())
            [sobra] = guardadas(arm) - antes
            iniciar(s, "p-3", site(8, "example.edu"))
            c.agora.avancar(hours=1)
            with caplog.at_level(logging.WARNING, logger="sift"):
                voltar(s, outra, "pela-fila")
            assert s.ler(outra).estado == "concluida"
            assert sobra in guardadas(arm)
        # Só o aviso da retomada: outro teste pode ter ligado o log de eventos.
        avisos = [
            r
            for r in caplog.records
            if r.getMessage() == "descarte_por_exclusao_pendente"
        ]
        assert {r.__dict__.get("tipo_erro") for r in avisos} == {"ErroPersistencia"}
        # Nem o contato nem a mensagem do erro, que o repete.
        assert not no_log(caplog.records)
        voltar(s, run, "pela-fila")  # a volta seguinte tenta de novo
        assert sobra not in guardadas(arm)


def test_issue_562_exclusao_desfeita_nao_e_retomada(tmp_path, monkeypatch):
    c, run = na_leitura(tmp_path, monkeypatch)
    desfazer_exclusao(tmp_path, WS, c.alvo, autor="Pessoa")
    c.agora.avancar(hours=1)
    with abrir(tmp_path) as arm:
        antes = guardadas(arm)
        assert antes & apagadas(arm)
        voltar(servico(arm, Servidor(), agora=c.agora), run, "pela-fila")
        assert guardadas(arm) == antes


def test_issue_562_a_retomada_deixa_a_pagina_que_serve_a_outro_alvo(
    tmp_path, monkeypatch
):
    de_outro = pagina(
        taxID=None, legalName="Padaria Exemplo", telephone="(11) 5555-0122"
    )
    with abrir(tmp_path) as arm:
        c = Cenario(arm, com_ia=False)
        [y] = nova_prospeccao(arm, "p-y", (8,))
        s = servico(arm, Servidor(**{C: de_outro}), agora=c.agora, ia_com_limite=True)
        iniciar(s, "p-y", site(8, C))
        s.executar(y)
        analisar_tudo(arm, c.agora)
        [do_outro] = do_run(arm, y)
        [do_alvo] = do_run(arm, c.run)
    with monkeypatch.context() as remendo:
        remendo.setattr(ObservacoesSqlite, "descartar_por_exclusao", falha)
        with pytest.raises(ExclusaoIncompleta):
            apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        exclusao = sqlite_exclusao.em_vigor(arm.tx, WS, (c.alvo.tipo, c.alvo.id))
        with escrita(arm.tx):
            sqlite_exclusao.registrar_paginas(arm.tx, WS, exclusao, [do_outro])
        assert {do_alvo, do_outro} <= apagadas(arm) & guardadas(arm)
        voltar(servico(arm, Servidor(), agora=c.agora), y, "pela-fila")
        assert guardadas(arm) & {do_alvo, do_outro} == {do_outro}


def test_issue_562_sem_nada_pendente_a_retomada_nao_le_o_workspace(
    tmp_path, monkeypatch
):
    c, _ = na_leitura(tmp_path, monkeypatch)
    ler, leituras = sqlite_exclusao.ler, []
    monkeypatch.setattr(
        sqlite_exclusao, "ler", lambda *a: leituras.append(a) or ler(*a)
    )
    with abrir(tmp_path) as arm:
        s = servico(arm, Servidor(), agora=c.agora)
        s.proxima()
        assert len(leituras) == 1  # havia o que apagar
        s.proxima()
        assert len(leituras) == 1


@pytest.mark.parametrize("apagamento_seguro", ["como-veio", "desligado"])
def test_issue_562_o_descarte_nao_deixa_a_pagina_no_arquivo(
    tmp_path, monkeypatch, apagamento_seguro
):
    """Com a base ainda aberta: nem no arquivo principal, nem no auxiliar do SQLite."""
    c, run = preparar(tmp_path)
    original, apagados = ObservacoesSqlite.descartar_por_exclusao, []

    def espiar(porta, ws, hashes, agora):
        apagados.extend(
            dados
            for sha, dados in arm.snap.execute("SELECT sha256, dados FROM conteudo")
            if sha in hashes
        )
        return original(porta, ws, hashes, agora)

    monkeypatch.setattr(ObservacoesSqlite, "descartar_por_exclusao", espiar)
    with abrir(tmp_path) as arm:
        if apagamento_seguro == "desligado":
            arm.snap.execute("PRAGMA secure_delete=OFF")
        ler_dois_sites(arm, c, run, site_que_liga_na_segunda_pagina())
        assert apagados
        assert not [d for d in apagados if d in nos_arquivos(tmp_path)]
