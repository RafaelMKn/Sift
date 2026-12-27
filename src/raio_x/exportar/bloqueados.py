"""Contato bloqueado escrito dentro de um texto (#467, #468).

A regra nasceu no CSV da fila, que desde a #489 não leva contato; hoje quem a usa é a ficha e o
dossiê (#431). Nada daqui vai para log ou erro.
"""

from collections.abc import Callable, Iterable
from typing import Any

from raio_x.exportar.texto import EMAIL, legivel, sequencias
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
        lido = legivel(texto)
        if any(email in lido.casefold() for email in self._emails):
            return True
        if self._dominios and any(
            (chave := _chave(normalizar_email, achado.rstrip("."))) is None
            or dominio_do_email(chave) & self._dominios
            for achado in EMAIL.findall(lido)
        ):
            return True
        return any(p in d for d in sequencias(lido) for p in self._partes)
