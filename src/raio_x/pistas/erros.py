"""Erros do contrato de pistas (#150). As mensagens não repetem o valor recusado."""

from raio_x.erros import ErroSift


class PistaInvalida(ErroSift, ValueError):
    """Tipo, aresta, pista ou ação fora do contrato de `raio_x.pistas`."""


class ManifestoInvalido(PistaInvalida):
    """Manifesto de adaptador recusado na carga; a mensagem aponta o campo."""


class ResultadoInvalido(PistaInvalida):
    """Resultado que um adaptador não poderia ter produzido pelo contrato."""
