"""Contato bloqueado escrito dentro de um texto (#467, #468).

A regra nasceu no CSV da fila, que desde a #489 não leva contato; hoje quem a usa é a ficha e o
dossiê (#431). Nada daqui vai para log ou erro.
"""

from collections.abc import Callable, Iterable
from typing import Any

from raio_x.exportar.texto import (
    arroba_desfeita,
    emails,
    leituras,
    sequencias,
)
from raio_x.listas.bloqueio import Bloqueio, TipoDeBloqueio, conferir_bloqueios
from raio_x.listas.erros import ListaRecusada
from raio_x.listas.normalizacao import dominio_do_email, normalizar_email

__all__ = ["BloqueadosNoTexto"]


def _chave(normalizar: Callable[[str], str], valor: Any) -> str | None:
    try:
        return normalizar(valor)
    except ListaRecusada:
        return None


def _trechos(numero: str) -> set[str]:
    """O que, achado nos dígitos de um texto, denuncia o telefone bloqueado."""
    digitos = "".join(c for c in numero if c.isdigit())
    if not numero.startswith("+55"):
        return {digitos.lstrip("0")}
    nacional = digitos[2:]
    # O número local já cobre as grafias com DDD e país; o de oito, o link sem o nono.
    local = nacional[2:]
    return {local, nacional[:2] + local[1:]} if len(local) == 9 else {local}


class BloqueadosNoTexto:
    """Os bloqueios ativos do Workspace, preparados uma vez para conferir vários textos.

    Bloqueio de outro Workspace recusa a montagem.
    """

    def __init__(self, bloqueios: Iterable[Bloqueio], workspace_id: str) -> None:
        ativos = [b for b in conferir_bloqueios(bloqueios, workspace_id) if b.ativo]
        self._dominios = {b.valor for b in ativos if b.tipo is TipoDeBloqueio.DOMINIO}
        self._emails = {b.valor for b in ativos if b.tipo is TipoDeBloqueio.EMAIL}
        self._partes = {
            parte
            for b in ativos
            if b.tipo is TipoDeBloqueio.TELEFONE
            for parte in _trechos(b.valor)
        }

    def em(self, texto: str) -> bool:
        """O texto escreve um telefone, um e-mail ou um endereço de domínio bloqueado."""
        if not (self._dominios or self._emails or self._partes):
            return False
        lidas = leituras(texto)
        return lidas is None or any(self._na_leitura(lido) for lido in lidas)

    def _na_leitura(self, lido: str) -> bool:
        if (self._emails or self._dominios) and self._no_endereco(lido):
            return True
        return any(p in d for d in sequencias(lido) for p in self._partes)

    def _no_endereco(self, lido: str) -> bool:
        """E-mail ou domínio bloqueado, também com a arroba e o ponto por extenso."""
        escrito = arroba_desfeita(lido)
        junto = f"{lido}\n{escrito}".casefold()
        if any(email in junto for email in self._emails):
            return True
        diretos = {_chave(normalizar_email, e) for e in emails(lido)}
        chaves = diretos | {_chave(normalizar_email, e) for e in emails(escrito)}
        if not self._emails.isdisjoint(chaves):
            return True
        # O que está escrito como e-mail e não se lê conta, havendo domínio bloqueado.
        return bool(self._dominios) and (
            None in diretos
            or any(dominio_do_email(c) & self._dominios for c in chaves if c)
        )
