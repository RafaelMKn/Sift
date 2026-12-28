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

#: Endereço escrito com mais caracteres que isto não se confere: conta como contato oculto (#530).
#: É o maior valor que um bloqueio aceita.
_MAIOR_CANDIDATO = 320
#: Arrobas num texto só. Cada uma abre um candidato a e-mail, e quem usa a regra confere os
#: candidatos um a um: acima disto o texto não se confere e conta como contato oculto (#530).
_MAIS_ARROBAS = 5_000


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
        self._sufixos = tuple(f".{d}" for d in self._dominios)
        self._emails = {b.valor for b in ativos if b.tipo is TipoDeBloqueio.EMAIL}
        self._partes = {
            parte
            for b in ativos
            if b.tipo is TipoDeBloqueio.TELEFONE
            for parte in _trechos(b.valor)
        }
        self._sem_contato = not (self._dominios or self._emails or self._partes)

    def em(self, texto: str) -> bool:
        """O texto escreve um telefone, um e-mail ou um endereço de domínio bloqueado."""
        if self._sem_contato:
            return False
        lidas = leituras(texto)
        return lidas is None or self.nas(lidas)

    def nas(self, lidas: tuple[str, ...]) -> bool:
        """O mesmo que `em`, para quem já tem as `leituras` do texto."""
        return not self._sem_contato and any(self._na_leitura(x) for x in lidas)

    def _na_leitura(self, lido: str) -> bool:
        if lido.count("@") > _MAIS_ARROBAS:
            return True
        if (self._emails or self._dominios) and self._no_endereco(lido):
            return True
        # Junto: um telefone só é procurado dentro de uma sequência, nunca entre duas.
        digitos = "|".join(sequencias(lido))
        return bool(digitos) and any(parte in digitos for parte in self._partes)

    def _no_endereco(self, lido: str) -> bool:
        """E-mail ou domínio bloqueado, também com a arroba e o ponto por extenso."""
        escrito = arroba_desfeita(lido)
        junto = f"{lido}\n{escrito}".casefold()
        if any(email in junto for email in self._emails):
            return True
        achados = emails(lido)
        por_extenso = emails(escrito) - achados
        if any(len(e) > _MAIOR_CANDIDATO for e in achados | por_extenso):
            return True
        diretos = {_chave(normalizar_email, e) for e in achados}
        chaves = diretos | {_chave(normalizar_email, e) for e in por_extenso}
        if not self._emails.isdisjoint(chaves):
            return True
        # O que está escrito como e-mail e não se lê conta, havendo domínio bloqueado.
        return bool(self._dominios) and (
            None in diretos or any(self._de_dominio(c) for c in chaves if c)
        )

    def _de_dominio(self, email: str) -> bool:
        """O e-mail normalizado é de um domínio bloqueado."""
        # O domínio registrável é o fim do que está escrito: a consulta, que é cara, só vale
        # quando o fim já confere (#530).
        dominio = email.rsplit("@", 1)[1]
        if dominio not in self._dominios and not dominio.endswith(self._sufixos):
            return False
        return bool(dominio_do_email(email) & self._dominios)
