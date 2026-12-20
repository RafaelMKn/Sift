"""Erros tipados do pacote de evidências. Nenhuma mensagem repete o valor recebido."""

from raio_x.erros import ErroSift


class EvidenciaInvalida(ErroSift, ValueError):
    """Entrada recusada pelo contrato de evidências: campo ausente, fora do domínio ou malformado."""


class TrechoNaoEncontrado(EvidenciaInvalida):
    """O trecho não está literalmente no conteúdo do Snapshot (ou é curto demais); nada foi gravado."""


class ConteudoDivergente(ErroSift):
    """O conteúdo lido do Snapshot não confere com o SHA-256 registrado; nada foi gravado."""


class VereditoInvalido(ErroSift):
    """O `ValidadorSemantico` devolveu algo que não é um `Veredito`; a relevância falha fechada e nada foi gravado."""
