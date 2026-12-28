"""#477: a página apagada a pedido não volta com os mesmos bytes nem quebra a empresa.

Só dados sintéticos, sem rede.
"""

import pytest
from duravel_sintetico import WS
from test_confirmacao_de_site import cenario, confirmacoes, confirmar, evidencia
from test_investigacao_servico import A, Servidor, servico, site
from test_issue_477_porta import P2, abrir, apagar, iniciar, nova_prospeccao
from test_qualificacao_servico import OUTRO_CNPJ, TRECHO, Cenario, pagina

from raio_x.execucao.exclusao_contato import desfazer_exclusao
from raio_x.execucao.qualificacao import ServicoQualificacao

pytestmark = pytest.mark.integracao


def apagadas(arm):
    consulta = "SELECT sha256 FROM exclusao_de_contato_pagina WHERE workspace_id=?"
    return {sha for (sha,) in arm.tx.execute(consulta, (WS,))}


def guardadas(arm):
    consulta = "SELECT sha256 FROM conteudo WHERE workspace_id=?"
    return {sha for (sha,) in arm.snap.execute(consulta, (WS,))}


def capturas(arm):
    return arm.tx.execute("SELECT COUNT(*) FROM snapshot").fetchone()[0]


def preparar(saida):
    """O alvo lido e um candidato novo sem CNPJ, que a porta não reconhece como ele."""
    with abrir(saida) as arm:
        c = Cenario(arm, com_ia=False)
        # Outro CNPJ: sem ele, o site de um alvo apagado nem é lido.
        [run] = nova_prospeccao(arm, P2, (7,), cnpj=OUTRO_CNPJ)
        lidas = guardadas(arm)
    apagar(saida, c.alvo)
    return c, run, lidas


def ler_o_mesmo_site(arm, c, run):
    s = servico(arm, Servidor(**{A: pagina()}), agora=c.agora)
    iniciar(s, P2, site(7, A))
    s.executar(run)
    eventos = arm.execucao.listar_eventos(WS, "investigation_run", run)
    [leitura] = [e["carga"] for e in eventos if e["evento"] == "leitura_do_site"]
    return s.ler(run).estado, leitura


def test_issue_477_pagina_com_os_mesmos_bytes_nao_volta(tmp_path):
    c, run, lidas = preparar(tmp_path)
    with abrir(tmp_path) as arm:
        fora = apagadas(arm)
        assert fora and fora <= lidas and not fora & guardadas(arm)
        antes = capturas(arm)
        estado, leitura = ler_o_mesmo_site(arm, c, run)
        assert not fora & guardadas(arm)
        assert capturas(arm) == antes
        assert leitura["codigo"] == "falhou" and leitura["paginas_com_falha"] >= 1
        assert estado == "concluida"


def test_issue_477_pagina_com_os_mesmos_bytes_volta_depois_de_desfazer(tmp_path):
    c, run, _ = preparar(tmp_path)
    desfazer_exclusao(tmp_path, WS, c.alvo, autor="Pessoa")
    with abrir(tmp_path) as arm:
        fora = apagadas(arm)
        _, leitura = ler_o_mesmo_site(arm, c, run)
        assert fora <= guardadas(arm)
        assert leitura["codigo"] == "nova"


def test_issue_477_pagina_apagada_nao_quebra_a_leitura_da_empresa(tmp_path):
    with abrir(tmp_path) as arm:
        c = cenario(arm)
        confirmar(c, evidencia(c, TRECHO))
    apagar(tmp_path, c.alvo)
    with abrir(tmp_path) as arm:
        assert apagadas(arm) and not apagadas(arm) & guardadas(arm)
        lida = confirmacoes(c, arm).ler(c.alvo.id)
        assert (lida.confirmacao, lida.impedimento) == (None, "site_nao_lido")
        qualificacao = ServicoQualificacao(
            arm,
            WS,
            ofertas=lambda: c.ofertas,
            fonte_restrita=lambda _: False,
            agora=c.agora,
        )
        assert "confirmacao" not in qualificacao.leitura(c.alvo)
