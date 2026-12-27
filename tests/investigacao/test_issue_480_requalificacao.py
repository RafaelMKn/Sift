"""Requalificar todas as prospecções, e não só a primeira (#480).

Todos os dados são inventados para o teste.
"""

import threading
from datetime import timedelta
from types import SimpleNamespace

import pytest
from duravel_sintetico import WS
from prospeccao_sintetica import (
    Contador,
    dados_do_candidato,
    gravar_prospeccao,
    novo_servico,
)
from test_investigacao_servico import A, P, Servidor, servico, site
from test_qualificacao_execucao import analise_de, correr_todas
from test_qualificacao_servico import CNPJ, Cenario, pagina

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.qualificacao import QualificationPolicy

pytestmark = pytest.mark.integracao

PROSPECCOES = (P, "p-2", "p-3")


def _outra_prospeccao(c, run_id):
    """Mais uma prospecção analisada, com o mesmo alvo do cenário."""
    candidato = dados_do_candidato(1)
    candidato["candidato"].update(cnpj=CNPJ, dominio=A)
    gravar_prospeccao(
        c.arm, WS, run_id=run_id, candidatos=[("osm:node:1", candidato)], ambiguos=[]
    )
    [(_, run)] = (
        novo_servico(c.arm, None, WS, gerar_id=Contador(run_id))
        .selecionar(run_id, modo="automatica", identidades=None)
        .execucoes
    )
    s = servico(c.arm, Servidor(**{A: pagina()}), agora=c.agora, ia_com_limite=True)
    s.iniciar(run_id, orcamento=s.consultar(run_id).sugestao, sites=[site(1, A)])
    s.executar(run)
    analise_de(c).executar(run)


def _tres_analisadas(arm):
    """Três prospecções analisadas, sem nada por fazer."""
    c = Cenario(arm, icp_antes=True)
    for run_id in PROSPECCOES[1:]:
        _outra_prospeccao(c, run_id)
    correr_todas(analise_de(c))
    return c


def _mudar_o_contexto(c, versao=1):
    nome = f"da-pessoa-{versao}"
    c.historico.gravar_politica(QualificationPolicy(WS, nome, 1, 10))
    c.historico.ativar_politica(WS, nome, 1, autor="pessoa")


def _requalificacoes(arm):
    """(execução, prospecção, estado) das requalificações, na ordem de criação."""
    return [
        tuple(linha)
        for linha in arm.tx.execute(
            "SELECT investigation_run_id,prospecting_run_id,estado FROM investigation_run"
            " WHERE investigation_run_id GLOB 'req-*' ORDER BY rowid"
        )
    ]


def _requalificar_tudo(c, analise):
    """Conduz o que há, com o relógio andando entre uma execução e outra."""
    feitas = []
    for _ in range(10):
        if (run := analise.pendente()) is None:
            return feitas
        analise.executar(run)
        feitas.append(run)
        c.agora.avancar(seconds=1)
    raise AssertionError("a requalificação não termina")


def _por_prospeccao(arm, runs):
    donos = {
        run: (prospeccao, estado) for run, prospeccao, estado in _requalificacoes(arm)
    }
    return sorted(donos[run] for run in runs)


UMA_CADA = [(p, "concluida") for p in PROSPECCOES]


def test_issue_480_requalificacao_concluida_nao_e_refeita_com_o_relogio_adiante(arm):
    c = Cenario(arm, icp_antes=True)
    analise = analise_de(c)
    correr_todas(analise)
    _mudar_o_contexto(c)
    correr_todas(analise)
    antes = _requalificacoes(arm)
    assert antes and {estado for *_, estado in antes} == {"concluida"}
    c.agora.avancar(seconds=1)
    assert analise.pendente() is None
    assert _requalificacoes(arm) == antes


def test_issue_480_contexto_novo_requalifica_as_tres_uma_vez_cada(arm):
    c = _tres_analisadas(arm)
    analise = analise_de(c)
    _mudar_o_contexto(c)
    primeiras = _requalificar_tudo(c, analise)
    assert _por_prospeccao(arm, primeiras) == UMA_CADA
    # Par oposto: outra mudança requalifica as três de novo, em execuções novas.
    _mudar_o_contexto(c, versao=2)
    segundas = _requalificar_tudo(c, analise)
    assert _por_prospeccao(arm, segundas) == UMA_CADA
    assert not set(primeiras) & set(segundas)


def test_issue_480_banco_reaberto_entre_requalificacoes(tmp_path):
    pasta = tmp_path / "dados"
    with ArmazenamentoSqlite.abrir(pasta) as arm:
        c = _tres_analisadas(arm)
        _mudar_o_contexto(c)
        analise = analise_de(c)
        primeira = analise.pendente()
        analise.executar(primeira)
    feitas = [primeira]
    for _ in range(10):
        c.agora.avancar(seconds=1)
        with ArmazenamentoSqlite.abrir(pasta) as outro:
            c.arm = outro
            analise = analise_de(c)
            if (run := analise.pendente()) is None:
                assert _por_prospeccao(outro, feitas) == UMA_CADA
                return
            analise.executar(run)
            feitas.append(run)
    raise AssertionError("a requalificação não termina")


def test_issue_480_requalificacao_que_falhou_nao_volta_nem_trava_as_outras(
    arm, monkeypatch
):
    c = _tres_analisadas(arm)
    analise = analise_de(c)
    _mudar_o_contexto(c)
    original = analise._qualificacao.ranquear
    chamadas = []

    def falhar_na_primeira(oferta_id):
        chamadas.append(oferta_id)
        if len(chamadas) == 1:
            raise RuntimeError("falha sintética")
        return original(oferta_id)

    monkeypatch.setattr(analise._qualificacao, "ranquear", falhar_na_primeira)
    feitas = _requalificar_tudo(c, analise)
    assert _por_prospeccao(arm, feitas) == [
        (P, "falhou"),
        ("p-2", "concluida"),
        ("p-3", "concluida"),
    ]
    assert analise.pendente() is None
    # A mudança seguinte volta a incluir a que falhou.
    _mudar_o_contexto(c, versao=2)
    assert _por_prospeccao(arm, _requalificar_tudo(c, analise)) == UMA_CADA


def test_issue_480_duas_conexoes_criam_uma_requalificacao_por_prospeccao(
    tmp_path, monkeypatch
):
    """A segunda procura enquanto a primeira está entre olhar e gravar, em outro instante."""
    pasta = tmp_path / "dados"
    with ArmazenamentoSqlite.abrir(pasta) as arm:
        c = _tres_analisadas(arm)
        _mudar_o_contexto(c)
        antes = {run for run, *_ in _requalificacoes(arm)}
    olhou, respondeu = threading.Event(), threading.Event()
    criadas, erros = {}, []

    def procurar(nome):
        try:
            with ArmazenamentoSqlite.abrir(pasta) as outro:
                agora = c.agora.agora
                if nome == "segunda":  # relógio próprio, adiante do da primeira
                    agora += timedelta(seconds=1)
                condutor = {**vars(c), "arm": outro, "agora": lambda: agora}
                analise = analise_de(SimpleNamespace(**condutor))
                if nome == "primeira":
                    original = outro.execucao.obter_execucao

                    def olhar_e_esperar(ws, run):
                        linha = original(ws, run)
                        if not olhou.is_set():
                            olhou.set()
                            # Com a trava, a segunda não responde: o prazo acaba.
                            respondeu.wait(timeout=1)
                        return linha

                    monkeypatch.setattr(
                        outro.execucao, "obter_execucao", olhar_e_esperar
                    )
                else:
                    assert olhou.wait(timeout=10)
                criadas[nome] = analise.pendente()
                respondeu.set()
        except Exception as erro:  # noqa: BLE001 — a thread devolve a falha ao teste
            erros.append(erro)
            olhou.set()
            respondeu.set()

    threads = [
        threading.Thread(target=procurar, args=(nome,))
        for nome in ("primeira", "segunda")
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not erros, erros
    assert criadas["primeira"] != criadas["segunda"]
    with ArmazenamentoSqlite.abrir(pasta) as outro:
        c.arm = outro
        _requalificar_tudo(c, analise_de(c))
        todas = [run for run, *_ in _requalificacoes(outro) if run not in antes]
        assert set(criadas.values()) <= set(todas)
        assert _por_prospeccao(outro, todas) == UMA_CADA
