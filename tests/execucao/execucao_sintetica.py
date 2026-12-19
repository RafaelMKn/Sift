"""Constantes e atalhos sintéticos das execuções duráveis (#145). Sem rede e sem dado real."""

WS_A = "ws-a"
WS_B = "ws-b"
AGORA = "2026-12-01T12:00:00+00:00"
DEPOIS = "2026-12-01T12:05:00+00:00"

# Caminho mais curto, pelo contrato, da fila até cada estado: (estado, motivo) de cada passo.
CAMINHOS = {
    "na_fila": [],
    "rodando": [("rodando", None)],
    "pausando": [("rodando", None), ("pausando", None)],
    "pausada": [("pausada", None)],
    "cancelando": [("rodando", None), ("cancelando", None)],
    "cancelada": [("cancelada", "pedido do operador")],
    "concluida": [("rodando", None), ("concluida", None)],
    "falhou": [("rodando", None), ("falhou", "falha sintetica")],
}


def levar_a(arm, ws, run_id, estado):
    """Cria a execução avulsa e a leva ao estado pedido pelo caminho do contrato."""
    arm.execucao.inserir_execucao(ws, run_id, "avulsa", None, AGORA)
    atual = "na_fila"
    for proximo, motivo in CAMINHOS[estado]:
        arm.execucao.transicionar_execucao(
            ws,
            run_id,
            estado_anterior=atual,
            estado_novo=proximo,
            em=DEPOIS,
            motivo=motivo,
        )
        atual = proximo
    return atual
