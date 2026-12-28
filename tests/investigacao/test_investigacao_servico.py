"""Investigação da seleção até o Snapshot. Sem conexão externa."""

import json
import multiprocessing
import os
import time
from contextlib import nullcontext
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest
from duravel_sintetico import WS, Relogio
from prospeccao_sintetica import dados_do_candidato, gravar_prospeccao, novo_servico
from site_conector import CNPJ, CNPJ_OUTRO, formatado

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.erros import BancoOcupado
from raio_x.execucao.investigacao_modelo import (
    CandidatoNaoSelecionado,
    InvestigacaoJaIniciada,
    OrcamentoDaInvestigacao,
    OrcamentoJaConfirmado,
    SiteInformado,
    SiteInvalido,
)
from raio_x.observacoes import ServicoObservacoes
from raio_x.orquestracao import OrquestracaoInvalida, Orquestrador
from raio_x.orquestracao.disjuntor import chave_da_fonte
from raio_x.pistas import Node
from raio_x.site.manifesto import MANIFESTO
from raio_x.web.investigacoes import InvestigacoesDuraveis

pytestmark = pytest.mark.integracao
A, B, C = "example.com", "example.org", "example.net"
LIM = OrcamentoDaInvestigacao(8, 30 * 1024**2, 0)
P = "p-1"


def site(n, *dominios):
    return SiteInformado(f"osm:node:{n}", dominios)


def selecionar(arm, cnpj=None, **sobre):
    candidatos = [(f"osm:node:{n}", dados_do_candidato(n)) for n in (1, 2, 3)]
    candidatos[0][1]["candidato"].update(cnpj=cnpj, dominio=A)
    gravar_prospeccao(arm, WS, candidatos=candidatos, **sobre)
    return [
        run
        for _, run in novo_servico(arm, None, WS)
        .selecionar(P, modo="automatica", identidades=None)
        .execucoes
    ]


class Servidor:
    def __init__(self, **paginas):
        self.paginas = paginas
        self.pedidos = []

    def __call__(self, req):
        self.pedidos.append(str(req.url))
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        texto = self.paginas.get(req.url.host, "Sem pista")
        if isinstance(texto, dict):  # uma página por caminho; fora dele, o site falha
            texto = texto.get(req.url.path)
        if texto is None:
            return httpx.Response(503)
        return httpx.Response(
            200,
            headers={"content-type": "text/html; charset=ISO-8859-1"},
            content=f"<html><body>{texto}</body></html>".encode("latin-1"),
        )


def servico(arm, servidor=None, **opcoes):
    from raio_x.execucao.investigacao import ServicoInvestigacao, TransporteDeTeste

    return ServicoInvestigacao(
        arm, WS, transporte=TransporteDeTeste(servidor) if servidor else None, **opcoes
    )


def test_sem_confirmacao_sem_site_e_fonte_desativada(arm):
    run, *_ = selecionar(arm)
    rede = Servidor()
    s = servico(arm, rede)
    assert s.proxima() is None
    s.executar(run)
    s.iniciar(P, orcamento=LIM, sites=[])
    assert s.proxima() is None
    s.executar(run)
    assert s.informar_sites(P, [site(1, A)]) == 1
    desligado = servico(arm)
    assert desligado.proxima() is None
    desligado.executar(run)
    assert s.ler(run).estado == "na_fila" and not rede.pedidos
    assert s.proxima() == run
    s.executar(run)
    assert rede.pedidos and s.ler(run).estado == "concluida"


def test_pedido_misto_nao_grava_e_repeticao_conta_so_novos(arm):
    run, outro, _ = selecionar(arm)
    s = servico(arm, Servidor())
    with pytest.raises(CandidatoNaoSelecionado):
        s.iniciar(P, orcamento=LIM, sites=[site(2, B), site(4, A)])
    assert s.consultar(P).confirmado is None
    assert s.iniciar(P, orcamento=LIM, sites=[site(1, A)]).criada
    s.executar(run)
    assert s.iniciar(P, orcamento=LIM, sites=[site(1, "www." + A)]).sites_gravados == 0
    with pytest.raises(InvestigacaoJaIniciada):
        s.iniciar(P, orcamento=LIM, sites=[site(2, B), site(1, C)])
    with pytest.raises(OrcamentoJaConfirmado):
        s.iniciar(P, orcamento=OrcamentoDaInvestigacao(1, 1, 0), sites=[site(2, C)])
    assert s.ler(outro).aguardando == "site"
    assert s.iniciar(P, orcamento=LIM, sites=[site(2, A, B)]).sites_gravados == 2
    assert s.iniciar(P, orcamento=LIM, sites=[site(2, A, C)]).sites_gravados == 1
    with pytest.raises(SiteInvalido):
        s.informar_sites(P, [site(2, "example.edu")])


def pausar_fonte(s):
    chave = chave_da_fonte(MANIFESTO, Node("dominio", A))
    for _ in range(3):
        s.disjuntor.falha(s.disjuntor.admitir(chave))


@pytest.mark.parametrize(
    ("pagina", "codigo"),
    [("sem pistas", "fonte_indisponivel"), (None, "site_nao_respondeu")],
)
def test_pausa_por_site_falha_prevalece_sem_reescrever_evento(arm, pagina, codigo):
    a, b, ab = selecionar(arm)
    rede = Servidor(**{B: pagina})
    agora = Relogio(passo=timedelta())
    s = servico(arm, rede, agora=agora)
    s.iniciar(P, orcamento=LIM, sites=[site(1, A), site(2, B), site(3, A, B)])
    pausar_fonte(s)
    for run in [b, ab]:
        assert s.proxima() == run
        s.executar(run)
    assert s.proxima() is None and s.ler(a).estado == "na_fila"
    assert all(A not in url for url in rede.pedidos)
    assert s.ler(b).parada.codigo == ("sem_pistas" if pagina else "site_nao_respondeu")
    assert s.ler(ab).parada.codigo == codigo
    assert (
        s.listar(P, depois=None, limite=3).itens[-1].parada.natureza
        == "precisa_de_acao"
    )
    assert (
        arm.execucao.listar_eventos(WS, "investigation_run", ab)[-1]["carga"]["codigo"]
        == "sem_pistas"
    )
    agora.avancar(seconds=301)
    assert s.proxima() == a
    s.executar(a)
    assert f"https://{A}/" in rede.pedidos


@pytest.mark.parametrize(
    ("esperado", "primeiro", "codigo", "le_b"),
    [
        (None, "Desenvolvedor", "meta_atingida", False),
        (CNPJ_OUTRO, "Desenvolvedor", "sem_pistas", True),
        (CNPJ, "Empresa", "meta_atingida", False),
        (CNPJ, None, "meta_atingida", True),
    ],
)
def test_meta_divergencia_desenvolvedor_e_utf8(
    arm, esperado, primeiro, codigo, le_b, caplog
):
    run, *_ = selecionar(arm, esperado)
    texto = f"Árvore {primeiro} CNPJ {formatado(CNPJ)}"
    rede = Servidor(**{A: texto if primeiro else None, B: texto})
    s = servico(arm, rede)
    s.iniciar(P, orcamento=LIM, sites=[site(1, A, B)])
    s.executar(run)
    leitura = s.ler(run)
    assert leitura.parada.codigo == codigo
    assert leitura.meta.atingida == (codigo == "meta_atingida")
    assert (f"https://{B}/" in rede.pedidos) == le_b
    assert set(leitura.como_dict()) == {
        "analise",
        "candidato",
        "meta",
        "parada",
        "orcamento",
        "aguardando",
        "qualificacao",
        "meta_atingida",
    }
    snap = arm.tx.execute("SELECT snapshot_id FROM snapshot").fetchone()[0]
    assert texto in ServicoObservacoes(arm.observacoes).ler_conteudo(WS, snap).decode()
    eventos = json.dumps(arm.execucao.listar_eventos(WS, "investigation_run", run))
    for marca in (A, B, CNPJ, formatado(CNPJ), "Ponto Sintético", "osm:node:1"):
        assert marca not in eventos + caplog.text


def test_so_admite_transporte_protegido(arm):
    from raio_x.execucao.investigacao import ServicoInvestigacao

    with pytest.raises(ValueError):
        ServicoInvestigacao(arm, WS, transporte=lambda _: None)


def disputar(pasta, run, barreira, saida):
    with ArmazenamentoSqlite.abrir(pasta) as arm:
        rede = Servidor()
        s = servico(arm, rede)
        barreira.wait(timeout=15)
        s.executar(run)
        saida.put((os.getpid(), bool(rede.pedidos), s.ler(run).estado))


@pytest.mark.parametrize("teto", [1, 2])
def test_dois_processos_respeitam_orcamento_unico(tmp_path, teto):
    pasta = tmp_path / "disputa"
    with ArmazenamentoSqlite.abrir(pasta) as arm:
        runs = selecionar(arm)
        servico(arm).iniciar(
            P,
            orcamento=OrcamentoDaInvestigacao(teto, LIM.bytes, 0),
            sites=[site(1, A), site(2, B)],
        )
    ctx = multiprocessing.get_context("spawn")
    barreira, saida = ctx.Barrier(2), ctx.Queue()
    processos = [
        ctx.Process(target=disputar, args=(pasta, r, barreira, saida)) for r in runs[:2]
    ]
    for p in processos:
        p.start()
    for p in processos:
        p.join(25)
        assert p.exitcode == 0
    resultados = [saida.get(timeout=2) for _ in processos]
    assert len({pid for pid, _, _ in resultados}) == 2
    assert sum(leu for _, leu, _ in resultados) == teto
    assert all(estado == "concluida" for _, _, estado in resultados)
    with ArmazenamentoSqlite.abrir(pasta) as arm:
        assert servico(arm).ler(runs[0]).orcamento.acoes.gasto == teto


def test_queda_apos_snapshot_lease_vivo_e_vencido(arm, monkeypatch):
    from raio_x.execucao.captura import LeitorComCaptura

    class Queda(BaseException):
        pass

    real = LeitorComCaptura.executar

    def cair(self, acao):
        real(self, acao)
        raise Queda

    run, *_ = selecionar(arm)
    agora = Relogio(passo=timedelta())
    rede = Servidor()
    s = servico(arm, rede, agora=agora)
    s.iniciar(P, orcamento=LIM, sites=[site(1, A)])
    with monkeypatch.context() as m:
        m.setattr(LeitorComCaptura, "executar", cair)
        with pytest.raises(Queda):
            s.executar(run)
    outro = servico(arm, rede, agora=agora)
    antes = rede.pedidos.copy()
    outro.executar(run)
    assert rede.pedidos == antes
    assert outro.ler(run).orcamento.acoes.gasto == 0
    agora.avancar(seconds=421)
    assert outro.proxima() == run
    outro.executar(run)
    assert outro.ler(run).estado == "concluida"
    assert outro.ler(run).orcamento.acoes.gasto == 1
    assert outro.ler(run).orcamento.acoes.reservado == 0
    assert arm.tx.execute("SELECT COUNT(*) FROM snapshot").fetchone() == (1,)


def test_transporte_simulado_explicita_o_prazo_por_pagina():
    from raio_x.execucao.investigacao import TransporteDeTeste
    from raio_x.site.transporte import Limites

    with TransporteDeTeste(Servidor()).cliente() as cliente:
        assert cliente.timeout == httpx.Timeout(Limites().tempo_por_pagina_s)


def fila_com_tres(arm, servidor):
    runs = selecionar(arm)
    s = servico(arm, servidor, agora=Relogio(passo=timedelta()))
    s.iniciar(P, orcamento=LIM, sites=[site(1, A), site(2, B), site(3, C)])
    return s, runs


def test_issue_416_gravacao_de_outra_conexao_nao_derruba_a_escolha(
    arm, tmp_path, monkeypatch
):
    s, (primeira, segunda, terceira) = fila_com_tres(arm, Servidor())
    pausar_fonte(s)
    outro = ArmazenamentoSqlite.abrir(tmp_path / "dados")
    livre, gravacoes = s._livre, []

    def gravar_e_conferir(dominios):
        # A outra conexão confirma entre a leitura da fila e a escrita do disjuntor.
        if not gravacoes:
            gravacoes.append(
                servico(outro, Servidor()).informar_sites(P, [site(2, "example.edu")])
            )
        return livre(dominios)

    monkeypatch.setattr(s, "_livre", gravar_e_conferir)
    try:
        assert s.proxima() == segunda
        assert gravacoes == [1]
    finally:
        outro.fechar()


def test_issue_416_ordem_da_fila_pula_fonte_bloqueada(arm):
    s, (primeira, segunda, terceira) = fila_com_tres(arm, Servidor())
    assert s.proxima() == primeira
    pausar_fonte(s)
    assert s.proxima() == segunda
    s.executar(segunda)
    assert s.proxima() == terceira
    s.executar(terceira)
    assert s.proxima() is None
    assert s.ler(primeira).estado == "na_fila"


def test_issue_416_banco_ocupado_alem_do_limite_continua_recusado(tmp_path):
    limite_ms = 200
    arm = ArmazenamentoSqlite.abrir(tmp_path / "dados", busy_timeout_ms=limite_ms)
    outro = ArmazenamentoSqlite.abrir(tmp_path / "dados")
    try:
        s, (primeira, *_) = fila_com_tres(arm, Servidor())
        outro.tx.execute("BEGIN IMMEDIATE")
        inicio = time.monotonic()
        with pytest.raises(BancoOcupado):
            s.proxima()
        assert time.monotonic() - inicio >= limite_ms / 1000 * 0.9
        outro.tx.execute("ROLLBACK")
        assert s.proxima() == primeira
    finally:
        outro.fechar()
        arm.fechar()


def entre_a_checagem_e_a_posse(monkeypatch, s, intervalo):
    """Roda `intervalo` depois de `executar` conferir o estado e antes de tomar a posse (#424)."""
    montar = s._orquestrador

    def montar_e_intercalar(*args, **kwargs):
        orquestrador = montar(*args, **kwargs)
        intervalo(orquestrador)
        return orquestrador

    monkeypatch.setattr(s, "_orquestrador", montar_e_intercalar)


def banco(arm):
    tabelas = arm.tx.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()
    return {
        nome: sorted(map(repr, arm.tx.execute(f'SELECT * FROM "{nome}"').fetchall()))  # noqa: S608 — nomes vêm do sqlite_master.
        for (nome,) in tabelas
    }


def encerrar_em_outro_processo(pasta, run, pedido, saida):
    with ArmazenamentoSqlite.abrir(pasta) as arm:
        s = servico(arm, Servidor())
        if pedido:
            getattr(s, pedido)(run)
        s.executar(run)
        saida.put((os.getpid(), s.ler(run).estado))


def consumir_uma_vez(s, run):
    """Uma passada do consumidor do servidor, que registra o erro em vez de levantar."""
    consumidor = InvestigacoesDuraveis(None)
    fila = [run]

    class Porta:
        executar = s.executar

        def proxima(self):
            if fila:
                return fila.pop()
            consumidor._fim.set()
            return None

    consumidor.abrir = lambda: nullcontext(Porta())
    consumidor._rodar()


@pytest.mark.parametrize(
    ("pedido", "final"),
    [(None, "concluida"), ("pausar", "pausada"), ("cancelar", "cancelada")],
)
def test_issue_424_estado_mudado_antes_da_posse_volta_sem_gravar(
    tmp_path, monkeypatch, caplog, pedido, final
):
    pasta = tmp_path / "disputa"
    with (
        ArmazenamentoSqlite.abrir(pasta) as um,
        ArmazenamentoSqlite.abrir(pasta) as dois,
    ):
        run, *_ = selecionar(um)
        s = servico(um, Servidor())
        s.iniciar(P, orcamento=LIM, sites=[site(1, A)])
        gravado = {}

        def o_outro_encerra(_):
            ctx = multiprocessing.get_context("spawn")
            saida = ctx.Queue()
            processo = ctx.Process(
                target=encerrar_em_outro_processo, args=(pasta, run, pedido, saida)
            )
            processo.start()
            processo.join(25)
            assert processo.exitcode == 0
            pid, estado = saida.get(timeout=2)
            assert pid != os.getpid() and estado == final
            gravado.update(banco(dois))

        entre_a_checagem_e_a_posse(monkeypatch, s, o_outro_encerra)
        consumir_uma_vez(s, run)
        assert "investigacao_interrompida" not in caplog.text
        assert s.ler(run).estado == final
        assert gravado and banco(dois) == gravado
        s.executar(run)  # chamada repetida, já com o estado final
        assert banco(dois) == gravado


def test_issue_424_execucao_inexistente_na_posse_continua_subindo(arm, monkeypatch):
    run, *_ = selecionar(arm)
    s = servico(arm, Servidor())
    s.iniciar(P, orcamento=LIM, sites=[site(1, A)])

    def sumir(orquestrador):
        monkeypatch.setattr(
            orquestrador,
            "_execucoes",
            SimpleNamespace(obter_execucao=lambda *_: None),
        )

    entre_a_checagem_e_a_posse(monkeypatch, s, sumir)
    with pytest.raises(OrquestracaoInvalida, match="não existe"):
        s.executar(run)


def test_issue_424_erro_dentro_do_laco_continua_subindo(arm, monkeypatch):
    run, *_ = selecionar(arm)
    s = servico(arm, Servidor())
    s.iniciar(P, orcamento=LIM, sites=[site(1, A)])

    def falhar(self, sementes):
        raise OrquestracaoInvalida("erro sintético no laço")

    monkeypatch.setattr(Orquestrador, "executar", falhar)
    with pytest.raises(OrquestracaoInvalida, match="erro sintético no laço"):
        s.executar(run)
    assert s.ler(run).estado == "falhou"
