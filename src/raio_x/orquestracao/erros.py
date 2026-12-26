"""Erros do orquestrador (#196). As mensagens nomeiam o campo e não repetem o valor recusado."""

from raio_x.erros import ErroSift


class OrquestracaoInvalida(ErroSift, ValueError):
    """Entrada ou configuração fora do contrato de `raio_x.orquestracao`."""


class ConfiguracaoInvalida(OrquestracaoInvalida):
    """Calibração recusada na carga; a mensagem aponta o campo, nunca o valor."""


class ReservaInvalida(OrquestracaoInvalida):
    """Reserva que não é deste orçamento ou que já foi confirmada ou liberada."""


class OrcamentoRecusado(ErroSift):
    """A reserva foi recusada (falha fechada). Nada foi reservado."""


class OrcamentoExcedido(OrcamentoRecusado):
    """Alguma dimensão passaria do limite; `dimensoes` lista as que não cabem."""

    def __init__(self, dimensoes: tuple[str, ...]) -> None:
        super().__init__(f"Orçamento insuficiente em: {', '.join(dimensoes)}.")
        self.dimensoes = dimensoes


class AdmissaoFechada(OrcamentoRecusado):
    """Um gasto acima do reservado fechou a admissão de trabalho novo."""

    def __init__(self) -> None:
        super().__init__("Admissão fechada: houve gasto acima do reservado.")


class AguardandoVez(ErroSift):
    """O rodízio do orçamento compartilhado deu a vez a outra execução (#215).

    Não é recusa por falta de saldo: nada foi reservado, e quem pediu tenta de novo depois. Por isso
    não herda de `OrcamentoRecusado`, que o laço trata como "esta Action não cabe".
    """

    def __init__(self) -> None:
        super().__init__("Outra execução espera há mais passos; aguarde a sua vez.")


class PartidaRecusada(OrquestracaoInvalida):
    """A execução não está em estado de partida na hora da posse (#424). Nada foi gravado."""

    codigo = "partida_recusada"

    def __init__(self) -> None:
        super().__init__("A execução terminou ou está pausada; nada foi executado.")


class ExecucaoComOrquestrador(OrquestracaoInvalida):
    """Outro orquestrador está ativo na execução (#257). Nada foi gravado."""

    codigo = "execucao_com_orquestrador"

    def __init__(self) -> None:
        super().__init__("A execução já tem um orquestrador ativo; nada foi gravado.")


class PosseDoOrquestradorPerdida(OrquestracaoInvalida):
    """O prazo venceu e outro orquestrador assumiu a execução: este para sem gravar."""

    codigo = "posse_perdida"

    def __init__(self) -> None:
        super().__init__("Outro orquestrador assumiu a execução.")


class RetomadaDivergente(OrquestracaoInvalida):
    """O grafo gravado não se reconstrói com os adaptadores e a política atuais."""

    codigo = "retomada_divergente"
