"""Requalificação: nova tentativa e mudança do Portfólio (#499).

Todos os dados são inventados para o teste.
"""

import json
import sqlite3
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest
from duravel_sintetico import WS
from test_acionaveis_api import Varios
from test_analise_duravel import OFERTAS
from test_atualizacao_analise import ANTES, COM_IA, SEM_TOKENS, atualizar, investigacoes
from test_atualizacao_analise import analise_de as analise_da_atualizacao
from test_investigacao_servico import A, P, Servidor, servico, site
from test_issue_471_leitura_em_lote import copiar_para_outro_workspace
from test_issue_480_requalificacao import _tres_analisadas
from test_qualificacao_execucao import (
    DUAS_OFERTAS,
    IaDeDuas,
    _meta_ja_alcancada,
    analise_de,
    correr_todas,
)
from test_qualificacao_servico import TELEFONE, Cenario, pagina

from raio_x.cli import _ofertas_do_portfolio, _qualificacao_das_listas
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.db.sqlite_analise import AnaliseSqlite
from raio_x.db.sqlite_posse import PosseSqlite
from raio_x.erros import BancoOcupado
from raio_x.execucao.analise import ServicoAnalise
from raio_x.execucao.eventos import instante_iso
from raio_x.portfolio import PortfolioCorrompido
from raio_x.qualificacao import (
    Estado,
    Gate,
    MotivoDeStale,
    QualificationPolicy,
    Resultado,
)

pytestmark = pytest.mark.integracao

ALTERADA = (replace(OFERTAS[0], descricao="Ordenar entregas"),)
REMOVIDA = ()
MUDANCAS = pytest.mark.parametrize(
    "mudadas", [ALTERADA, REMOVIDA], ids=["alterada", "removida"]
)


@pytest.fixture
def saida(tmp_path):
    return tmp_path / "saida"


@pytest.fixture
def arm(saida):
    armazenamento = ArmazenamentoSqlite.abrir(pasta_do_banco(saida))
    yield armazenamento
    armazenamento.fechar()


def _tres_prontos(arm):
    """Três alvos acionáveis, já requalificados e sem nada por fazer."""
    c = Varios(arm)
    c.ativar_icp("uf:um_de:RJ,SP")
    c.analisar()
    assert c.analisador().acionaveis(P) == (3, 3)
    return c


def _mudar_a_politica(c, versao=1):
    """Um contexto novo que não tira ninguém: o que vale fica vencido até requalificar."""
    nome = f"da-pessoa-{versao}"
    c.historico.gravar_politica(QualificationPolicy(WS, nome, 1, 1))
    c.historico.ativar_politica(WS, nome, 1, autor="pessoa")


def _falhando(monkeypatch, analise, falha):
    """`falha(alvo, oferta_id)` dá o erro a levantar, ou None; devolve os pares pedidos."""
    pedidos = []
    qualificar = analise._qualificacao.qualificar

    def com_falha(alvo, oferta_id, **resto):
        pedidos.append((alvo, oferta_id))
        if (erro := falha(alvo, oferta_id)) is not None:
            raise erro
        return qualificar(alvo, oferta_id, **resto)

    monkeypatch.setattr(analise._qualificacao, "qualificar", com_falha)
    return pedidos


def _uma_vez(erro):
    fila = [erro]
    return lambda *_: fila.pop() if fila else None


def _ocupado():
    return BancoOcupado("O banco está ocupado.")


def _executar(analise):
    """Executa a próxima requalificação e devolve o id dela."""
    run = analise.pendente()
    assert run is not None and run.startswith("req-")
    analise.executar(run)
    return run


def _analises(arm):
    """Execuções que não são requalificação: uma análise nova acrescenta uma."""
    return arm.tx.execute(
        "SELECT count(*) FROM investigation_run"
        " WHERE investigation_run_id NOT GLOB 'req-*'"
    ).fetchone()[0]


def _sem_ia(*args, **kwargs):
    raise AssertionError("requalificar não chama a IA")


def _apos(c, analise, segundos):
    c.agora.avancar(seconds=segundos)
    return analise.pendente()


def _fim(arm, run):
    linha = arm.execucao.obter_execucao(WS, run)
    return linha["estado"], linha["motivo"]


def _eventos(arm, run):
    return arm.execucao.listar_eventos(WS, "investigation_run", run)


def _falhas(arm, run):
    return [
        e["carga"] for e in _eventos(arm, run) if e["evento"] == "requalificacao_falhou"
    ]


def _falha_do_alvo(motivo, alvo):
    return {"motivo": motivo, "alvo_tipo": alvo.tipo, "alvo_id": alvo.id}


def _estado(c, alvo, oferta="oferta"):
    return c.servico.situacao_vigente(alvo, oferta).estado


# ------------------------------------------------------------------ nova tentativa


def test_issue_499_falha_passageira_nao_impede_os_outros_alvos_e_e_refeita(
    arm, monkeypatch
):
    c = _tres_prontos(arm)
    _mudar_a_politica(c)
    analise = c.analisador()
    pedidos = _falhando(monkeypatch, analise, _uma_vez(_ocupado()))
    run = _executar(analise)
    falhou = pedidos[0][0]
    assert len(pedidos) == 3
    assert _fim(arm, run) == ("falhou", "tempo_esgotado")
    assert _falhas(arm, run) == [_falha_do_alvo("tempo_esgotado", falhou)]
    assert [_estado(c, a) for a in c.alvos] == [
        Estado.STALE if a == falhou else Estado.ACTIONABLE for a in c.alvos
    ]
    # A nova tentativa só vem depois da espera.
    assert analise.pendente() is None
    assert _apos(c, analise, 29) is None
    c.agora.avancar(seconds=1)
    nova = _executar(analise)
    assert nova != run
    assert _fim(arm, nova) == ("concluida", None)
    assert analise.acionaveis(P) == (3, 3)
    assert _apos(c, analise, 86_400) is None


def test_issue_499_sao_no_maximo_tres_tentativas_com_espera_de_30s_e_2min(
    arm, monkeypatch
):
    c = _tres_prontos(arm)
    _mudar_a_politica(c)
    analise = c.analisador()
    ruim = c.alvos[0]
    pedidos = _falhando(
        monkeypatch, analise, lambda a, _: _ocupado() if a == ruim else None
    )
    runs = [_executar(analise)]
    for espera in (30, 120):
        assert _apos(c, analise, espera - 1) is None
        c.agora.avancar(seconds=1)
        runs.append(_executar(analise))
    assert len(set(runs)) == 3
    assert [_fim(arm, r) for r in runs] == [("falhou", "tempo_esgotado")] * 3
    assert sum(alvo == ruim for alvo, _ in pedidos) == 3
    assert len(pedidos) == 9
    assert _apos(c, analise, 86_400) is None
    # Um contexto novo é outro pedido, com as tentativas de volta.
    _mudar_a_politica(c, 2)
    _executar(analise)
    assert _apos(c, analise, 30) is not None


def test_issue_499_queda_na_espera_nao_perde_o_alvo_nem_antecipa_a_tentativa(
    arm, saida, monkeypatch
):
    c = _tres_prontos(arm)
    _mudar_a_politica(c)
    analise = c.analisador()
    _falhando(monkeypatch, analise, _uma_vez(_ocupado()))
    _executar(analise)
    outro = ArmazenamentoSqlite.abrir(pasta_do_banco(saida))
    try:
        c.arm = outro
        depois = c.analisador()
        assert _apos(c, depois, 29) is None
        c.agora.avancar(seconds=1)
        _executar(depois)
        assert depois.acionaveis(P) == (3, 3)
        assert _apos(c, depois, 86_400) is None
    finally:
        c.arm = arm
        outro.fechar()


def test_issue_499_falha_permanente_deixa_os_outros_terminarem_e_grava_so_o_codigo(
    arm, monkeypatch, caplog
):
    c = _tres_prontos(arm)
    _mudar_a_politica(c)
    analise = c.analisador()
    erro = ValueError("maria@empresa.example")
    pedidos = _falhando(monkeypatch, analise, _uma_vez(erro))
    run = _executar(analise)
    falhou = pedidos[0][0]
    assert len(pedidos) == 3
    assert _fim(arm, run) == ("falhou", "erro_interno")
    assert _falhas(arm, run) == [_falha_do_alvo("erro_interno", falhou)]
    assert analise.acionaveis(P) == (2, 2)
    assert "maria@" not in json.dumps(_eventos(arm, run)) + caplog.text
    assert _apos(c, analise, 86_400) is None


def test_issue_499_passageira_junto_de_permanente_ainda_volta(arm, monkeypatch):
    c = _tres_prontos(arm)
    _mudar_a_politica(c)
    analise = c.analisador()
    permanente, passageiro = c.alvos[0], c.alvos[1]
    uma = _uma_vez(_ocupado())

    def falha(alvo, _):
        if alvo == permanente:
            return ValueError("dado")
        return uma() if alvo == passageiro else None

    _falhando(monkeypatch, analise, falha)
    run = _executar(analise)
    assert _fim(arm, run) == ("falhou", "tempo_esgotado")
    assert sorted(f["motivo"] for f in _falhas(arm, run)) == [
        "erro_interno",
        "tempo_esgotado",
    ]
    c.agora.avancar(seconds=30)
    assert _fim(arm, _executar(analise)) == ("falhou", "erro_interno")
    assert _apos(c, analise, 86_400) is None


def test_issue_499_duas_falhas_no_mesmo_alvo_valem_a_passageira(arm, monkeypatch):
    c = Cenario(arm, ofertas=DUAS_OFERTAS, ia=IaDeDuas(), icp_antes=True)
    correr_todas(analise_de(c))
    _mudar_a_politica(c)
    analise = analise_de(c)
    erros = {"oferta": _ocupado(), "outra": ValueError("dado")}
    _falhando(monkeypatch, analise, lambda _, oferta: erros.pop(oferta, None))
    run = _executar(analise)
    assert _fim(arm, run) == ("falhou", "tempo_esgotado")
    assert _falhas(arm, run) == [_falha_do_alvo("tempo_esgotado", c.alvo)]


def test_issue_499_falha_passageira_no_ranking_tambem_volta(arm, monkeypatch):
    c = _tres_prontos(arm)
    _mudar_a_politica(c)
    analise = c.analisador()
    uma = _uma_vez(_ocupado())
    ranquear = analise._qualificacao.ranquear

    def com_falha(oferta_id):
        if (erro := uma()) is not None:
            raise erro
        return ranquear(oferta_id)

    monkeypatch.setattr(analise._qualificacao, "ranquear", com_falha)
    run = _executar(analise)
    assert _fim(arm, run) == ("falhou", "tempo_esgotado")
    assert _falhas(arm, run) == [{"motivo": "tempo_esgotado"}]
    c.agora.avancar(seconds=30)
    assert _fim(arm, _executar(analise)) == ("concluida", None)


def test_issue_499_falha_passageira_antes_dos_alvos_tambem_volta(arm, monkeypatch):
    c = _tres_prontos(arm)
    _mudar_a_politica(c)
    analise = c.analisador()
    conexoes = analise._db._c
    uma = _uma_vez(sqlite3.OperationalError("database is locked"))

    def executar(sql, *args):
        # A leitura das análises, fora de transação, com o banco ocupado uma vez.
        if "i.estado,a.escopo,a.resultado_parcial" in sql and (erro := uma()):
            raise erro
        return conexoes.tx.execute(sql, *args)

    monkeypatch.setattr(
        analise._db,
        "_c",
        SimpleNamespace(tx=SimpleNamespace(execute=executar), snap=conexoes.snap),
    )
    run = _executar(analise)
    assert _fim(arm, run) == ("falhou", "tempo_esgotado")
    c.agora.avancar(seconds=30)
    assert _fim(arm, _executar(analise)) == ("concluida", None)


def test_issue_499_banco_ocupado_na_renovacao_da_posse_tambem_volta(arm, monkeypatch):
    c = _tres_prontos(arm)
    _mudar_a_politica(c)
    analise = c.analisador()
    uma = _uma_vez(sqlite3.OperationalError("database is locked"))
    renovar = PosseSqlite.renovar

    def com_falha(posse, *args):
        if (erro := uma()) is not None:
            raise erro
        return renovar(posse, *args)

    # A renovação da posse levanta o erro do SQLite como veio, sem tradução.
    monkeypatch.setattr(PosseSqlite, "renovar", com_falha)
    run = _executar(analise)
    assert _fim(arm, run) == ("falhou", "tempo_esgotado")
    c.agora.avancar(seconds=30)
    assert _fim(arm, _executar(analise)) == ("concluida", None)


def test_issue_499_espera_de_uma_prospeccao_nao_segura_as_outras(arm, monkeypatch):
    c = _tres_analisadas(arm)
    _mudar_a_politica(c)
    analise = analise_de(c)
    _falhando(monkeypatch, analise, _uma_vez(_ocupado()))
    runs = [_executar(analise) for _ in range(3)]
    assert analise.pendente() is None
    assert sorted(_fim(arm, r)[0] for r in runs) == [
        "concluida",
        "concluida",
        "falhou",
    ]
    c.agora.avancar(seconds=30)
    assert _fim(arm, _executar(analise)) == ("concluida", None)


def test_issue_499_requalificacao_registra_a_criacao(arm):
    c = _tres_prontos(arm)
    _mudar_a_politica(c)
    run = c.analisador().pendente()
    assert [e["evento"] for e in _eventos(arm, run)] == ["execucao_criada"]


# ------------------------------------------------------------------ Portfólio é gatilho


@MUDANCAS
def test_issue_499_oferta_mudada_tira_o_lead_na_leitura_e_requalifica_uma_vez(
    arm, mudadas
):
    c = _tres_prontos(arm)
    c.ofertas = mudadas
    analise = c.analisador()
    # Já na leitura seguinte, antes de qualquer requalificação.
    assert [_estado(c, a) for a in c.alvos] == [Estado.STALE] * 3
    lida = c.servico.situacao_vigente(c.alvos[0], "oferta").qualificacao
    assert lida.motivos_de_stale == (MotivoDeStale.REFERENCIA_MUDOU,)
    assert analise.acionaveis(P) == (0, 0)
    run = _executar(analise)
    assert _fim(arm, run) == ("concluida", None)
    for alvo in c.alvos:
        gravada = c.historico.vigente(WS, alvo, "oferta")
        gate = next(g for g in gravada.gates if g.gate is Gate.OPORTUNIDADE)
        assert gate.resultado is not Resultado.PASSOU
    assert analise.acionaveis(P) == (0, 0)
    assert _apos(c, analise, 86_400) is None


@MUDANCAS
def test_issue_499_oferta_que_volta_ao_que_era_e_requalificada_outra_vez(
    arm, mudadas, monkeypatch
):
    c = _tres_prontos(arm)
    monkeypatch.setattr(c.ia.sim, "fit", _sem_ia)
    monkeypatch.setattr(c.ia.sim, "propor", _sem_ia)
    antes = _analises(arm)
    analise = c.analisador()
    c.ofertas = mudadas
    primeira = _executar(analise)
    c.ofertas = OFERTAS
    assert _executar(analise) != primeira
    assert analise.acionaveis(P) == (3, 3)
    assert analise.pendente() is None
    assert _analises(arm) == antes  # nenhuma análise nova (decisão 239)


def test_issue_499_depois_da_reanalise_o_lead_volta_a_acionavel(arm):
    c = _tres_prontos(arm)
    c.ofertas = ALTERADA
    analise = c.analisador()
    _executar(analise)
    assert analise.acionaveis(P) == (0, 0)
    analise.reanalisar(P, tokens=400_000)
    c.analisar()
    assert c.analisador().acionaveis(P) == (3, 3)


def test_issue_499_oferta_que_volta_depois_da_reanalise_espera_nova_analise(arm):
    """A vira B, a pessoa reanalisa e a oferta volta a ser A: a análise gravada é a de B."""
    c = _tres_prontos(arm)
    c.ofertas = ALTERADA
    analise = c.analisador()
    _executar(analise)
    analise.reanalisar(P, tokens=400_000)
    c.analisar()
    assert c.analisador().acionaveis(P) == (3, 3)
    c.ofertas = OFERTAS
    analise = c.analisador()
    assert analise.acionaveis(P) == (0, 0)  # já na leitura, antes de requalificar
    _executar(analise)
    assert analise.pendente() is None
    assert analise.acionaveis(P) == (0, 0)
    analise.reanalisar(P, tokens=400_000)
    c.analisar()
    assert c.analisador().acionaveis(P) == (3, 3)


@MUDANCAS
def test_issue_499_so_a_oferta_mudada_deixa_de_ser_acionavel(arm, mudadas):
    c = Cenario(arm, ofertas=DUAS_OFERTAS, ia=IaDeDuas(), icp_antes=True)
    correr_todas(analise_de(c))
    analise = analise_de(c)
    assert analise.acionaveis(P) == (1, 2)
    outra = DUAS_OFERTAS[1]
    c.ofertas = (
        DUAS_OFERTAS[0],
        *(replace(outra, descricao=o.descricao) for o in mudadas),
    )
    assert analise.acionaveis(P) == (1, 1)
    _executar(analise)
    assert analise.acionaveis(P) == (1, 1)
    assert _estado(c, c.alvo) is Estado.ACTIONABLE
    assert c.historico.vigente(WS, c.alvo, "outra").estado is not Estado.ACTIONABLE


def test_issue_499_oferta_que_muda_durante_a_requalificacao_pede_outra(
    arm, monkeypatch
):
    c = _tres_prontos(arm)
    _mudar_a_politica(c)
    analise = c.analisador()

    def muda_no_segundo(*_):
        if len(pedidos) == 2:
            c.ofertas = ALTERADA

    pedidos = _falhando(monkeypatch, analise, muda_no_segundo)
    primeira = _executar(analise)
    antigo = pedidos[0][0]
    assert _executar(analise) != primeira
    gravada = c.historico.vigente(WS, antigo, "oferta")
    gate = next(g for g in gravada.gates if g.gate is Gate.OPORTUNIDADE)
    assert gate.resultado is not Resultado.PASSOU
    assert analise.acionaveis(P) == (0, 0)
    assert analise.pendente() is None


def test_issue_499_oferta_que_nenhum_lead_usa_nao_refaz_nada(arm):
    c = _tres_prontos(arm)
    analise = c.analisador()
    nova = replace(OFERTAS[0], oferta_id="nova", nome="Nova oferta")
    c.ofertas = (*OFERTAS, nova)
    assert analise.pendente() is None
    c.ofertas = (*OFERTAS, replace(nova, descricao="Outro texto"))
    assert analise.pendente() is None
    c.ofertas = OFERTAS
    assert analise.pendente() is None
    assert analise.acionaveis(P) == (3, 3)


def test_issue_499_portfolio_de_outro_workspace_nao_influencia(arm):
    c = _tres_prontos(arm)
    copiar_para_outro_workspace(arm)
    # O outro Workspace tem oferta e requalificação que este não tem.
    colunas = [x[1] for x in arm.tx.execute("PRAGMA table_info(oportunidade)")]
    trocas = {"oportunidade_id": "'de-la'", "oferta_id": "'oferta-de-la'"}
    arm.tx.execute(
        f"INSERT INTO oportunidade ({', '.join(colunas)})"  # noqa: S608
        f" SELECT {', '.join(trocas.get(k, k) for k in colunas)} FROM oportunidade"
        " WHERE workspace_id = 'ws-zz-outro' LIMIT 1"
    )
    arm.execucao.inserir_execucao(
        "ws-zz-outro", "req-de-la", "prospeccao", P, instante_iso(c.agora())
    )
    analise = c.analisador()
    assert analise.pendente() is None
    assert analise.acionaveis(P) == (3, 3)


def test_issue_499_portfolio_ilegivel_nao_vale_como_portfolio_vazio(arm, saida):
    c = _tres_prontos(arm)
    _mudar_a_politica(c)
    analise = ServicoAnalise(
        arm,
        WS,
        ofertas=_ofertas_do_portfolio(saida, WS),
        fonte_restrita=lambda _: False,
        agora=c.agora,
    )
    arquivo = saida / "workspace" / "portfolio.json"
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_text("{", encoding="utf-8")
    antes = AnaliseSqlite(arm, WS).requalificacoes_da_prospeccao(P)
    with pytest.raises(PortfolioCorrompido):
        analise.pendente()
    assert AnaliseSqlite(arm, WS).requalificacoes_da_prospeccao(P) == antes
    # Sem o arquivo ruim, o ciclo seguinte cria a requalificação.
    arquivo.unlink()
    assert analise.pendente().startswith("req-")


# ------------------------------------------------------------------ análise refeita (R6, #454)


def test_issue_499_analise_refeita_conta_na_prospeccao_com_o_icp_ativado_depois(arm):
    c = Cenario(arm)
    c.ofertas = ALTERADA
    analise = analise_de(c)
    analise.reanalisar(P, tokens=400_000)
    correr_todas(analise)
    c.ativar_icp()
    correr_todas(analise)
    assert analise.acionaveis(P) == (1, 1)


def test_issue_499_refazer_a_analise_nao_empurra_a_validade_sem_referencia(
    arm, monkeypatch
):
    c = Cenario(arm)
    c.ativar_icp()
    montar = c.servico._montar
    monkeypatch.setattr(
        c.servico, "_montar", lambda *a: replace(montar(*a), valida_ate=None)
    )
    antes = c.qualificar().qualificacao.valida_ate
    c.agora.avancar(days=10)  # mais que um período de validade
    c.ofertas = ALTERADA
    analise = analise_de(c)
    analise.reanalisar(P, tokens=400_000)
    correr_todas(analise)
    depois = c.qualificar().qualificacao
    assert depois.valida_ate == antes + timedelta(days=7)


# ------------------------------------------------------------------ exportação


def test_issue_499_exportacao_espera_a_nova_tentativa_e_a_oferta_mudada(
    arm, saida, monkeypatch
):
    c = _tres_prontos(arm)
    monkeypatch.setattr(
        "raio_x.cli._ofertas_do_portfolio", lambda *_: lambda: list(c.ofertas)
    )
    congeladas = _qualificacao_das_listas(saida, WS, agora=c.agora)["prospeccoes"](arm)

    def concluida():
        return congeladas.ler(WS, P, "oferta").concluida

    assert concluida()
    _mudar_a_politica(c)
    analise = c.analisador()
    _falhando(monkeypatch, analise, _uma_vez(_ocupado()))
    _executar(analise)
    assert not concluida()  # a nova tentativa ainda vem
    c.agora.avancar(seconds=30)
    _executar(analise)
    assert concluida()
    c.ofertas = ALTERADA
    assert not concluida()
    _executar(analise)
    assert concluida()


# ------------------------------------------------------ acionáveis, tokens e meta


def _consumir(s):
    """Tudo o que o consumidor pega, na ordem em que pega."""
    feitas = []
    for _ in range(40):
        if (run := s.proxima()) is None:
            return feitas
        s.executar(run)
        feitas.append(run)
    raise AssertionError("a fila não termina")


def test_issue_499_reanalise_devolve_o_lead_que_saiu_por_falta_de_tokens(arm):
    c = Cenario(arm, pag=ANTES, icp_antes=True)
    analise = analise_da_atualizacao(c)
    assert analise.acionaveis(P) == (1, 1)

    atualizar(c, ANTES, SEM_TOKENS)  # o mesmo site: só faltam os tokens
    assert analise.acionaveis(P) == (0, 0)

    (execucao,) = analise.reanalisar(P, tokens=400_000).execucoes
    assert execucao.investigation_run_id in _consumir(investigacoes(c))
    assert analise.acionaveis(P) == (1, 1)
    assert c.estado() is Estado.ACTIONABLE


def _orcamentos(arm):
    return {
        chave: (tuple(valores[:4]), tuple(valores[4:]))
        for chave, *valores in arm.tx.execute(
            "SELECT orcamento_id, limite_acoes, limite_ms, limite_bytes,"
            " limite_tokens, confirmado_acoes, confirmado_ms, confirmado_bytes,"
            " confirmado_tokens FROM orcamento WHERE workspace_id=?",
            (WS,),
        )
    }


@pytest.mark.parametrize(
    "telefone,atingida",
    [(None, False), (TELEFONE, True)],
    ids=["meta_perdida", "meta_mantida"],
)
def test_issue_499_a_fila_so_volta_a_andar_se_a_atualizacao_desfaz_a_meta(
    arm, telefone, atingida
):
    c, _ = _meta_ja_alcancada(arm)
    s = servico(
        arm,
        Servidor(**{A: pagina(telephone=telefone)}),
        analise=analise_de(c),
        agora=c.agora,
        ia_com_limite=True,
    )
    s.informar_sites(P, [site(2, A), site(3, A)])
    assert c.outras and s.proxima() is None
    limite = _orcamentos(arm)[f"prospeccao:{P}"][0]

    nova = s.atualizar(P, c.run, orcamento=COM_IA).investigation_run_id
    feitas = _consumir(s)

    assert feitas[0] == nova
    meta = s.listar(P, depois=None, limite=10).resumo_da_meta.como_dict()
    assert meta["atingida"] is atingida
    assert set(feitas).isdisjoint(c.outras) is atingida
    estados = {s.ler(run).estado for run in c.outras}
    assert estados == ({"na_fila"} if atingida else {"concluida"})
    # A fila anda no orçamento já confirmado: nenhum limite muda nem é passado.
    orcamentos = _orcamentos(arm)
    assert orcamentos[f"prospeccao:{P}"][0] == limite
    for limites, gastos in orcamentos.values():
        assert all(gasto <= teto for gasto, teto in zip(gastos, limites, strict=True))
    assert not arm.tx.execute("SELECT 1 FROM orcamento_reserva").fetchone()
