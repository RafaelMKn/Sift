"""Erros tipados das rubricas. Nenhuma mensagem repete o valor recebido."""

from raio_x.erros import ErroSift


class RubricaInvalida(ErroSift, ValueError):
    """A configuração da rubrica foi recusada: campo ausente, extra, repetido ou fora do domínio."""


class EntradaInvalida(ErroSift, ValueError):
    """A entrada da avaliação foi recusada inteira; não há resultado parcial."""


class MisturaDeWorkspace(EntradaInvalida):
    """A entrada traz registros de mais de um Workspace."""


class MisturaDeAlvo(EntradaInvalida):
    """A entrada traz Claims de mais de um alvo."""
