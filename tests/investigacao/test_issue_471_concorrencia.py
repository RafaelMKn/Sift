"""A leitura da qualificação não segura a gravação nem mistura dois estados (#471).

Duas conexões de verdade no mesmo arquivo. Todos os dados são inventados para o teste.
"""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from duravel_sintetico import WS
from test_analise_duravel import relogio
from test_qualificacao_servico import TELEFONE, Cenario

from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.execucao.analise import ServicoAnalise
from raio_x.execucao.investigacao import ServicoInvestigacao
from raio_x.execucao.qualificacao import ServicoQualificacao
from raio_x.listas import MotivoDoBloqueio, TipoDeBloqueio
from raio_x.listas.servico import ListasGravadas

pytestmark = pytest.mark.integracao


@contextmanager
def outra_conexao(tmp_path):
    outra = ArmazenamentoSqlite.abrir(tmp_path / "dados")
    try:
        yield outra
    finally:
        outra.fechar()


def bloquear(arm, c):
    ListasGravadas(
        arm.listas, vigente=lambda *_: None, contatos=lambda *_: None, agora=c.agora
    ).bloquear(
        WS,
        TipoDeBloqueio.TELEFONE,
        TELEFONE,
        MotivoDoBloqueio.PEDIDO_DO_CONTATO,
        autor="pessoa",
    )


def no_meio_da_leitura(monkeypatch, c, acao):
    """Roda `acao` uma vez, depois de a leitura já ter lido algo do banco."""
    original, feito = ServicoQualificacao._coletar, []

    def coletar(*args):
        if not feito:
            feito.append(True)
            acao()
        return original(*args)

    monkeypatch.setattr(ServicoQualificacao, "_coletar", coletar)
    return feito


def acionaveis(c):
    return c.servico.acionaveis(prospeccao(c)).leads_acionaveis


def prospeccao(c):
    return c.arm.tx.execute(
        "SELECT prospecting_run_id FROM prospecting_run"
    ).fetchone()[0]


def estado_lido(c):
    [oferta] = c.servico.leitura(c.alvo)["ofertas"]
    return oferta["estado"]


def listagem(c):
    """O estado do Lead na listagem de investigações, como a tela a lê."""
    analise = ServicoAnalise(
        c.arm,
        WS,
        ofertas=lambda: c.ofertas,
        fonte_restrita=lambda _: False,
        ia=lambda: None,
        agora=c.agora,
    )
    servico = ServicoInvestigacao(c.arm, WS, analise=analise, agora=c.agora)
    item = servico.listar(prospeccao(c), depois=None, limite=10).itens[0]
    [oferta] = item.qualificacao["ofertas"]
    return oferta["estado"]


LEITURAS = [
    (acionaveis, 1, 0),
    (estado_lido, "actionable", "blocked"),
    (listagem, "actionable", "blocked"),
]


@pytest.mark.parametrize(("ler", "antes", "depois"), LEITURAS)
def test_issue_471_gravar_no_meio_da_leitura_nao_espera_nem_mistura(
    arm, tmp_path, monkeypatch, ler, antes, depois
):
    c = Cenario(arm, icp_antes=True)
    with outra_conexao(tmp_path) as outra:
        outra.tx.execute("PRAGMA busy_timeout = 50")
        feito = no_meio_da_leitura(monkeypatch, c, lambda: bloquear(outra, c))
        assert ler(c) == antes
    assert feito
    assert ler(c) == depois


@pytest.mark.parametrize(("ler", "antes", "depois"), LEITURAS)
def test_issue_471_gravacao_aberta_nao_faz_a_leitura_esperar(
    arm, tmp_path, ler, antes, depois
):
    c = Cenario(arm, icp_antes=True)
    with outra_conexao(tmp_path) as outra:
        arm.tx.execute("PRAGMA busy_timeout = 50")
        with outra.execucao.transacao():
            bloquear(outra, c)
            assert ler(c) == antes
    assert ler(c) == depois


def test_issue_471_a_leitura_ve_uma_foto_so_e_fecha_mesmo_com_erro(arm, tmp_path):
    with (
        outra_conexao(tmp_path) as outra,
        pytest.raises(LookupError),
        arm.execucao.leitura(),
    ):
        antes = arm.listas.listar_bloqueios(WS)
        bloquear(outra, SimpleNamespace(agora=relogio()))
        assert arm.listas.listar_bloqueios(WS) == antes
        raise LookupError("erro no meio da leitura")
    assert not arm.tx.in_transaction
    assert arm.listas.listar_bloqueios(WS) != antes
