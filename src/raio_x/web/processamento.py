"""processamento.py — As etapas do pipeline que a tarefa da web roda, uma por vez.

Compartilhado pelas duas formas de executar uma tarefa (`raio_x.web.tarefas`): a em memória,
que corre as fases de uma vez, e a durável (`raio_x.web.tarefas_duraveis`), que corre linha por
linha sobre a fila. As duas chamam estas funções, então o resultado de uma linha é o mesmo.

Com o provedor de IA indisponível, a verificação é pulada e a linha fica `aguardando_verificacao`,
com o motivo explícito. Com um provedor, a verificação de evidência vem primeiro e, depois dela,
a análise (potencial, segmento, porte e fit por produto) nas linhas com dimensão liberada.

Aqui também moram as linhas que a tarefa durável monta quando um item gasta as tentativas (#302) e
o texto que as duas formas mostram quando a tarefa falha.
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from raio_x.arquivos import conferir_resultado_gravavel
from raio_x.coleta import coletar_isolada
from raio_x.observabilidade import etapa
from raio_x.pipeline import analisar_registro, nova_rodada, verificar_registro
from raio_x.portfolio import Portfolio
from raio_x.provedores_ia import ConfigIA

type Registro = dict[str, Any]
type EtapaIA = Callable[[Registro], Registro]

__all__ = [
    "ConfigVerificacao",
    "EtapaIA",
    "Registro",
    "avaliar_itens",
    "configurar_verificacao",
    "linha_sem_coleta",
    "linha_sem_verificacao",
    "preparar_processamento",
    "texto_da_falha",
    "verificar_linha",
]

MOTIVO_FALHA_NA_VERIFICACAO = "A verificação desta linha falhou por erro inesperado."


class TentativasEsgotadas(Exception):
    """O item da coleta gastou as tentativas; o nome aparece como `tipo_erro` no log."""


def _sem_tentativa(_url: str) -> Registro:
    raise TentativasEsgotadas


@dataclass(frozen=True, slots=True)
class ConfigVerificacao:
    """O que a verificação usa, decidido uma vez por tarefa: as duas etapas de IA e o modelo.

    `motivo_indisponivel` preenchido quer dizer que não há provedor utilizável: nenhuma linha é
    verificada e todas levam esse motivo.
    """

    verificar: EtapaIA | None
    analisar: EtapaIA | None
    modelo: str | None
    motivo_indisponivel: str | None


def preparar_processamento(
    saida: Path, pasta: Path, verificar_fn: EtapaIA | None
) -> tuple[list[dict[str, str]], Registro]:
    """O que se confere e se captura antes de qualquer escrita (md/, métricas) e da rede (#5).

    Devolve o portfólio ativo da saída raiz e o carimbo da rodada. Recusa, sem tocar em nada,
    um `resultado.json` de versão mais nova e uma configuração de IA ilegível.
    """
    conferir_resultado_gravavel(pasta / "resultado.json")
    if verificar_fn is None:
        ConfigIA(saida).ler()
    return Portfolio(saida).produtos_ativos(), nova_rodada()


def avaliar_itens(itens: list[Registro]) -> list[Registro]:
    """Guardrails de URL (G1–G6) sobre o lote inteiro: a duplicata só se vê olhando todas as linhas."""
    from raio_x.guardrails_url import avaliar_lote

    with etapa("guardrails_url"):
        avaliados = avaliar_lote([i["url_bruta"] for i in itens])
    for n, (a, i) in enumerate(zip(avaliados, itens, strict=False), 1):
        a["id"], a["url_bruta"] = i["id"] or str(n), i["url_bruta"]
    return avaliados


def configurar_verificacao(
    saida: Path,
    host: str,
    verificar_fn: EtapaIA | None,
    analisar_fn: EtapaIA | None,
) -> ConfigVerificacao:
    """Escolhe as etapas de IA da tarefa: as injetadas, ou as do provedor ativo da saída."""
    cfg = ConfigIA(saida)
    if verificar_fn is not None:
        return ConfigVerificacao(
            verificar_fn, analisar_fn, cfg.modelo_para("verificacao"), None
        )
    status = cfg.status_ia(host=host)
    provedor = status["provedor_ativo"]
    if not status["configurado"]:
        motivo = f"Provedor {provedor} indisponível: {status['motivo_indisponivel']}"
        return ConfigVerificacao(None, None, None, motivo)
    from raio_x.verificacao_evidencia import verificar

    verificacao = partial(
        verificar, provedor=provedor, modelo=status["modelo_verificacao"], host=host
    )
    if analisar_fn is None:
        from raio_x.analise import analisar

        analisar_fn = partial(
            analisar, provedor=provedor, modelo=status["modelo_analise"], host=host
        )
    return ConfigVerificacao(
        verificacao, analisar_fn, status["modelo_verificacao"], None
    )


def verificar_linha(
    cfg: ConfigVerificacao,
    registro: Registro,
    pasta: Path,
    produtos: list[dict[str, str]],
    ao_analisar: Callable[[], None] | None = None,
) -> Registro:
    """Verifica e analisa uma linha coletada. Sem provedor, só carimba o motivo e a devolve."""
    if cfg.verificar is None:
        registro["motivo_sem_verificacao"] = cfg.motivo_indisponivel
        return registro
    resultado = verificar_registro(registro, pasta, cfg.verificar, cfg.modelo)
    if cfg.analisar is None:
        return resultado
    if ao_analisar is not None:
        ao_analisar()
    return analisar_registro(resultado, pasta, cfg.analisar, produtos=produtos)


def linha_sem_coleta(avaliado: Registro) -> Registro:
    """A linha do site que gastou as tentativas: a mesma que a coleta isolada grava (#278)."""
    return coletar_isolada(avaliado, _sem_tentativa)


def linha_sem_verificacao(coleta: Registro) -> Registro:
    """A linha cuja verificação gastou as tentativas: o coletado, sem verificação."""
    return {**coleta, "motivo_sem_verificacao": MOTIVO_FALHA_NA_VERIFICACAO}


def texto_da_falha(erro: BaseException) -> str:
    """O erro de uma tarefa para quem usa. A coleta que não começou já traz a frase pronta."""
    from raio_x.site.conector import ColetaNaoIniciada

    if isinstance(erro, ColetaNaoIniciada):
        return str(erro)
    return f"{type(erro).__name__}: {erro}"
