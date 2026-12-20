"""O planner: executa um QueryPlan sobre adaptadores autorizados e resolve os candidatos.

`Descobridor.descobrir` é só leitura: não grava nada no catálogo nem no Workspace, e o mesmo
plano, a mesma versão do catálogo e o mesmo estado do Workspace dão o mesmo resultado. Os
passos, por adaptador (em ordem do nome) e por página:

1. antes de qualquer consulta, todas as fontes de todos os adaptadores precisam estar
   autorizadas para descoberta pelo manifesto (`fontes.py`); senão, nada é consultado;
2. cada registro vira `Candidato`; exclusões do plano são descartadas; o mesmo candidato
   (mesma identidade) visto de novo é mesclado, nunca duplicado;
3. o candidato novo é resolvido contra as empresas do Workspace; `ambigua` não é promovida
   (fica em `ambiguos`); o escopo do plano separa `nova` de `conhecida`;
4. a leitura para ao juntar `meta` promovíveis ou ao gastar o `orcamento`, que é o máximo do
   total de registros lidos: cada consulta recebe só o saldo (`limite`) e uma página que leu
   mais que o limite é recusada. `orcamento_esgotado` só fica verdadeiro quando a leitura
   parou no orçamento antes de juntar a `meta` e a fonte ainda tinha o que ler.

Não é fusão por nome nem por domínio em nenhum passo.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass

from raio_x.discovery.adaptador import (
    FILTROS_DO_PLANO,
    AdaptadorDescoberta,
    PaginaBruta,
)
from raio_x.discovery.candidato import Candidato
from raio_x.discovery.erros import (
    AdaptadorInvalido,
    CandidatoInvalido,
    CursorInvalido,
    FonteNaoAutorizada,
)
from raio_x.discovery.fontes import exigir_autorizadas
from raio_x.discovery.plano import QueryPlan
from raio_x.discovery.resolucao import (
    CandidatoResolvido,
    ResolvedorDeEmpresas,
)

TAMANHO_LOTE = 200
MAX_PAGINA = 1_000
MAX_RECUSAS = 50
_CURSOR = re.compile(r"([0-9a-f]{16})\.([0-9]{1,9})")


@dataclass(frozen=True, slots=True)
class Recusa:
    """Um registro descartado: `codigo` é estável (`registro_nao_normalizado`, `cnpj_invalido`)."""

    adaptador: str
    codigo: str


@dataclass(frozen=True, slots=True)
class Contagens:
    lidos: int
    unicos: int
    duplicados: int
    excluidos: int
    fora_do_escopo: int
    recusados: int


@dataclass(frozen=True, slots=True)
class PaginaDeCandidatos:
    itens: tuple[CandidatoResolvido, ...]
    proximo: str | None
    total: int


@dataclass(frozen=True, slots=True)
class Descoberta:
    """O resultado congelado de uma descoberta. Só as páginas de `candidatos` são paginadas."""

    plano_sha256: str
    versoes: tuple[tuple[str, str], ...]
    candidatos: tuple[CandidatoResolvido, ...]
    ambiguos: tuple[CandidatoResolvido, ...]
    contagens: Contagens
    recusas: tuple[Recusa, ...]
    avisos: tuple[str, ...]
    orcamento_esgotado: bool

    @property
    def impressao(self) -> str:
        """Resume plano, versões e tudo o que a página devolve de cada item (candidato e
        vínculos); muda se qualquer um deles mudar, inclusive Company e Establishment."""
        corpo = json.dumps(
            [self.plano_sha256, self.versoes, [asdict(c) for c in self.candidatos]],
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(corpo.encode("utf-8")).hexdigest()[:16]

    def pagina(self, tamanho: int, apos: str | None = None) -> PaginaDeCandidatos:
        """Uma página de `candidatos`, na ordem da descoberta. `apos` é o `proximo` anterior."""
        if (
            isinstance(tamanho, bool)
            or not isinstance(tamanho, int)
            or not 1 <= tamanho <= MAX_PAGINA
        ):
            raise CursorInvalido(
                f"`tamanho` deve ser um inteiro entre 1 e {MAX_PAGINA}."
            )
        inicio = self._posicao(apos)
        fim = inicio + tamanho
        itens = self.candidatos[inicio:fim]
        proximo = f"{self.impressao}.{fim}" if fim < len(self.candidatos) else None
        return PaginaDeCandidatos(itens, proximo, len(self.candidatos))

    def _posicao(self, apos: str | None) -> int:
        if apos is None:
            return 0
        achado = _CURSOR.fullmatch(apos) if isinstance(apos, str) else None
        if achado is None:
            raise CursorInvalido("O cursor está malformado.")
        if achado[1] != self.impressao:
            raise CursorInvalido(
                "O cursor é de outro plano, de outra versão do catálogo ou de outro "
                "estado do Workspace; recomece a descoberta."
            )
        posicao = int(achado[2])
        if posicao > len(self.candidatos):
            raise CursorInvalido("O cursor está além do fim do resultado.")
        return posicao


class _Execucao:
    """Estado de uma descoberta em andamento."""

    def __init__(self, plano: QueryPlan, resolvedor: ResolvedorDeEmpresas) -> None:
        self.plano = plano
        self._resolvedor = resolvedor
        self._excluidos = frozenset(plano.exclusoes)
        self.vistos: dict[str, Candidato] = {}
        self.resolvidos: dict[str, CandidatoResolvido] = {}
        self.promovidos: list[str] = []
        self.ambiguos: list[str] = []
        self.versoes: dict[str, str] = {}
        self.avisos: set[str] = set()
        self.recusas: list[Recusa] = []
        self.lidos = 0
        self.chamadas = 0
        self.duplicados = 0
        self.excluidos = 0
        self.fora_do_escopo = 0
        self.recusados = 0
        self.esgotado = False

    @property
    def completo(self) -> bool:
        return len(self.promovidos) >= self.plano.meta

    @property
    def restante(self) -> int:
        return self.plano.orcamento - self.lidos

    def aceitar(self, candidato: Candidato) -> None:
        ident = candidato.identidade
        if ident in self._excluidos:
            self.excluidos += 1
        elif ident in self.vistos:
            self.vistos[ident] = self.vistos[ident].mesclar(candidato)
            self.duplicados += 1
        else:
            self.vistos[ident] = candidato
            self.resolvidos[ident] = CandidatoResolvido(
                candidato, self._resolvedor.resolver(candidato)
            )
            self._classificar(ident)

    def _classificar(self, ident: str) -> None:
        situacao = self.resolvidos[ident].resolucao.situacao
        escopo = self.plano.escopo
        if situacao == "ambigua":
            self.ambiguos.append(ident)
        elif escopo == "ambas" or (escopo == "novas") == (situacao == "nova"):
            self.promovidos.append(ident)
        else:
            self.fora_do_escopo += 1

    def recusar(self, adaptador: str, erro: CandidatoInvalido) -> None:
        """Conta o registro recusado; a mensagem do erro não é guardada, só o código."""
        self.recusados += 1
        if len(self.recusas) < MAX_RECUSAS:
            self.recusas.append(Recusa(adaptador, erro.codigo))

    def resultado(self) -> Descoberta:
        # O mesmo candidato pode ter sido mesclado depois da resolução; use o mesclado.
        def final(ident: str) -> CandidatoResolvido:
            return CandidatoResolvido(
                self.vistos[ident], self.resolvidos[ident].resolucao
            )

        return Descoberta(
            plano_sha256=self.plano.sha256,
            versoes=tuple(sorted(self.versoes.items())),
            candidatos=tuple(final(i) for i in self.promovidos),
            ambiguos=tuple(final(i) for i in self.ambiguos),
            contagens=Contagens(
                self.lidos,
                len(self.vistos),
                self.duplicados,
                self.excluidos,
                self.fora_do_escopo,
                self.recusados,
            ),
            recusas=tuple(self.recusas),
            avisos=tuple(sorted(self.avisos)),
            orcamento_esgotado=self.esgotado,
        )


class Descobridor:
    def __init__(
        self,
        adaptadores: Sequence[AdaptadorDescoberta],
        resolvedor: ResolvedorDeEmpresas,
    ) -> None:
        self._adaptadores = tuple(adaptadores)
        self._resolvedor = resolvedor

    def descobrir(self, plano: QueryPlan) -> Descoberta:
        if not isinstance(plano, QueryPlan):
            raise TypeError("`plano` deve ser um QueryPlan.")
        ordenados = self._autorizar()
        execucao = _Execucao(plano, self._resolvedor)
        for adaptador, nome in ordenados:
            execucao.avisos |= _filtros_nao_aplicados(plano, adaptador, nome)
            if execucao.completo:
                break
            if execucao.restante <= 0:
                execucao.esgotado = True
                break
            self._ler(adaptador, nome, execucao)
        return execucao.resultado()

    def _autorizar(self) -> list[tuple[AdaptadorDescoberta, str]]:
        """Confere as fontes e os nomes de todos os adaptadores antes de consultar um só."""
        for adaptador in self._adaptadores:
            exigir_autorizadas(adaptador.source_policy())
        nomes = [(a, a.capabilities().nome) for a in self._adaptadores]
        if len({nome for _, nome in nomes}) != len(nomes):
            raise AdaptadorInvalido("Dois adaptadores têm o mesmo nome.")
        return sorted(nomes, key=lambda par: par[1])

    def _ler(
        self, adaptador: AdaptadorDescoberta, nome: str, execucao: _Execucao
    ) -> None:
        fontes = set(adaptador.source_policy())
        apos: str | None = None
        while True:
            execucao.chamadas += 1
            if execucao.chamadas > execucao.plano.orcamento:
                raise AdaptadorInvalido("O adaptador não avança nas páginas.")
            limite = min(TAMANHO_LOTE, execucao.restante)
            pagina = adaptador.discover(execucao.plano, limite=limite, apos=apos)
            _conferir_pagina(pagina, nome, apos, limite, execucao)
            self._consumir(adaptador, nome, pagina, fontes, execucao)
            apos = pagina.proximo
            if apos is None or execucao.completo:
                return
            if execucao.restante <= 0:
                execucao.esgotado = True
                return

    @staticmethod
    def _consumir(
        adaptador: AdaptadorDescoberta,
        nome: str,
        pagina: PaginaBruta,
        fontes: set[str],
        execucao: _Execucao,
    ) -> None:
        execucao.lidos += pagina.lidos
        execucao.avisos.update(pagina.avisos)
        for bruto in pagina.itens:
            if execucao.completo:
                return
            try:
                candidato = adaptador.normalize(bruto)
            except CandidatoInvalido as erro:
                execucao.recusar(nome, erro)
                continue
            if any(o.fonte not in fontes for o in candidato.origens):
                raise FonteNaoAutorizada(
                    "O candidato vem de fonte fora da `source_policy` do adaptador."
                )
            execucao.aceitar(candidato)


def _conferir_pagina(
    pagina: PaginaBruta,
    nome: str,
    apos: str | None,
    limite: int,
    execucao: _Execucao,
) -> None:
    if not isinstance(pagina, PaginaBruta) or pagina.lidos < len(pagina.itens):
        raise AdaptadorInvalido("O adaptador devolveu uma página incoerente.")
    if pagina.lidos > limite:
        raise AdaptadorInvalido(
            "O adaptador leu mais registros que o limite pedido; o orçamento do plano "
            "é o máximo do total lido."
        )
    if pagina.proximo is not None and pagina.proximo == apos:
        raise AdaptadorInvalido("O cursor do adaptador não avançou.")
    anterior = execucao.versoes.setdefault(nome, pagina.versao)
    if anterior != pagina.versao:
        raise AdaptadorInvalido(
            "A versão da fonte mudou durante a descoberta; recomece."
        )


def _filtros_nao_aplicados(
    plano: QueryPlan, adaptador: AdaptadorDescoberta, nome: str
) -> set[str]:
    aplica = adaptador.capabilities().filtros
    return {
        f"{nome}:filtro_nao_aplicado:{campo}"
        for campo in FILTROS_DO_PLANO
        if getattr(plano, campo) and campo not in aplica
    }
