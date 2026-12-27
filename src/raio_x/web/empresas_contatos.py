"""Contato bloqueado na ficha e no dossiê (#431): o que o bloqueio pega não sai na resposta.

As regras são as que já existem: `raio_x.listas.bloqueio.tipos_bloqueados` para saber o que está
bloqueado e, no texto livre, `raio_x.exportar.BloqueadosNoTexto` (#467, #468) e a da exportação,
somadas à busca de candidatos daqui. Nada daqui vai para log ou erro.
"""

import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from raio_x.contatos import extrair_contatos
from raio_x.empresas import Alvo
from raio_x.exportar import BloqueadosNoTexto
from raio_x.exportar.texto import Contatos
from raio_x.listas import ContatosDoAlvo, TipoDeBloqueio, tipos_bloqueados
from raio_x.listas.bloqueio import Bloqueio
from raio_x.listas.erros import ListaRecusada

__all__ = ["CONTATOS", "TEXTO_BLOQUEADO", "ContatosBloqueados"]

#: Os campos de contato da ficha e do dossiê.
CONTATOS = ("telefone", "email", "perfil_social", "canal_de_atendimento")

TEXTO_BLOQUEADO = "Texto oculto: contém contato bloqueado."

_DE_CONTATO = frozenset(
    {TipoDeBloqueio.DOMINIO, TipoDeBloqueio.TELEFONE, TipoDeBloqueio.EMAIL}
)
_NUMERO = re.compile(r"\+?\(?[0-9][0-9\s().\-]{6,}[0-9]")
_EMAIL = re.compile(r"[^\s@<>,;:\"()\[\]/=?&]+@[\w\-]+(?:\.[\w\-]+)+")
_DOMINIO = re.compile(r"(?:[\w\-]+\.)+[^\W0-9_]{2,}")


@dataclass(frozen=True, slots=True)
class ContatosBloqueados:
    """Os bloqueios ativos do Workspace, vistos a partir de uma empresa e dos domínios dela."""

    workspace_id: str
    company_id: str
    bloqueios: tuple[Bloqueio, ...] = field(repr=False)
    dominios: tuple[str, ...] = field(default=(), repr=False)
    #: Montada uma vez por pedido: uma ficha confere vários textos.
    _no_texto: BloqueadosNoTexto = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        regra = BloqueadosNoTexto(self.bloqueios, self.workspace_id)
        object.__setattr__(self, "_no_texto", regra)

    def _alvo(self, unidade: str | None) -> Alvo:
        if unidade is None:
            return Alvo("company", self.company_id)
        return Alvo("establishment", unidade)

    def _pega(
        self,
        unidade: str | None,
        contatos: ContatosDoAlvo | None,
        bloqueios: tuple[Bloqueio, ...],
    ) -> bool:
        return bool(
            tipos_bloqueados(
                bloqueios,
                self.workspace_id,
                self._alvo(unidade),
                company_id=self.company_id,
                contatos=contatos,
            )
        )

    def do_alvo(self, unidade: str | None) -> bool:
        """A empresa (`None`) ou a unidade está bloqueada, por ela ou por um domínio dela."""
        if self._pega(unidade, None, self.bloqueios):
            return True
        for dominio in self.dominios:
            try:
                contato = ContatosDoAlvo(dominios=(dominio,))
                if self._pega(unidade, contato, self.bloqueios):
                    return True
            except ListaRecusada:
                continue
        return False

    def no_gate(
        self,
        unidade: str | None,
        contatos: Iterable[tuple[str, str]],
        dominios: Iterable[str],
    ) -> bool:
        """A conferência do gate de bloqueios (`execucao/gates.py`) com os bloqueios de agora.

        `contatos` são pares `(campo, valor)` de telefone e e-mail do alvo, o valor lido e o
        vigente; `dominios`, os do site da análise. Diferente de `contato`, o ilegível não conta.
        """
        if self.do_alvo(unidade):
            return True
        candidatos = [ContatosDoAlvo(dominios=(d,)) for d in dominios]
        candidatos += [
            ContatosDoAlvo(telefones=(valor,))
            if campo == "telefone"
            else ContatosDoAlvo(emails=(valor,))
            for campo, valor in contatos
        ]
        for contato in candidatos:
            try:
                if self._pega(unidade, contato, self.bloqueios):
                    return True
            except ListaRecusada:
                continue
        return False

    def contato(self, unidade: str | None, campo: str, valor: str) -> bool:
        """O valor de um campo de contato. Telefone ou e-mail ilegível não vale como livre."""
        if self.do_alvo(unidade):
            return True
        if campo not in ("telefone", "email"):
            return self.no_texto(valor)
        um = (valor,)
        contato = (
            ContatosDoAlvo(telefones=um)
            if campo == "telefone"
            else ContatosDoAlvo(emails=um)
        )
        try:
            return self._pega(unidade, contato, self.bloqueios)
        except ListaRecusada:
            return True

    def no_texto(
        self, texto: str, *, dominios: bool = True, unidades: tuple[str, ...] = ()
    ) -> bool:
        """Um texto livre com contato bloqueado dentro.

        Com a empresa ou uma unidade bloqueada, qualquer telefone ou e-mail conta, pela regra
        da exportação (oito dígitos ou mais). `dominios` fica desligado no trecho e no endereço
        da prova, que citam o próprio site.
        """
        achados = extrair_contatos(texto)
        algum = bool(achados["telefones"] or achados["emails"]) or Contatos().em(texto)
        if algum and any(self.do_alvo(u) for u in (None, *unidades)):
            return True
        if self._no_texto.em(texto):
            return True
        de_contato = tuple(b for b in self.bloqueios if b.tipo in _DE_CONTATO)
        for contato in _dentro(texto, achados, dominios=dominios):
            try:
                if self._pega(None, contato, de_contato):
                    return True
            except ListaRecusada:
                continue
        return False


def _dentro(
    texto: str, achados: dict[str, Any], *, dominios: bool
) -> Iterator[ContatosDoAlvo]:
    """Cada candidato a contato do texto, um por vez: o ilegível não esconde os outros."""
    telefones = [t["e164"] for t in achados["telefones"]]
    # NFKC: dígito de largura total vira ASCII antes da busca.
    telefones += _NUMERO.findall(unicodedata.normalize("NFKC", texto))
    yield from (ContatosDoAlvo(telefones=(t,)) for t in telefones)
    emails = [e["email"] for e in achados["emails"]] + _EMAIL.findall(texto)
    yield from (ContatosDoAlvo(emails=(e.rstrip(".-"),)) for e in emails)
    if dominios:
        yield from (ContatosDoAlvo(dominios=(d,)) for d in _DOMINIO.findall(texto))
