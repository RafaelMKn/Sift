"""Adaptador de descoberta sobre a API de leitura do catálogo (RFB e OSM).

Usa só `VersaoCatalogo` (`estabelecimentos` e `pontos_osm`); não altera o catálogo. Quem
chama abre a versão (`raio_x.catalogo.abrir`) e a fecha: todas as páginas saem do mesmo
objeto, então a versão não muda no meio da descoberta.

Ordem do fluxo: primeiro os estabelecimentos da RFB, depois os pontos do OSM. Cada fase
percorre as combinações de filtros do plano (UF, município, CNAE e Tipo de negócio, na
ordem canônica do plano), uma de cada vez, e dentro de cada combinação a ordem é por CNPJ
(RFB) ou por tipo e id (OSM). Uma consulta por vez mantém o total de registros lidos dentro
do `limite` pedido, que é o saldo do orçamento do plano. O cursor é
`<fase>:<combinação>:<chave>`, com a chave vazia no início da combinação.

O cursor só aponta para onde há registro: ao terminar uma combinação, uma sondagem de
no máximo um registro por combinação seguinte (o catálogo já lê um a mais por página, pelo
mesmo motivo) acha a próxima que não está vazia. Sem ela, `proximo` é `None`. Assim a
descoberta só sinaliza orçamento esgotado quando ainda há o que ler. A sondagem não devolve
nem processa o registro e não entra em `lidos`.

O catálogo não liga um ponto do OSM a um CNPJ (#114): o ponto é um candidato próprio, sem
CNPJ, e nenhum cruzamento por nome, domínio ou posição é feito. Os pontos do OSM não têm
CNAE: com `cnaes` no plano o OSM não é consultado (aviso `osm_nao_consultado_com_cnae`).
O filtro de Tipo de negócio vale para o OSM pelo tipo esperado das etiquetas.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, replace

from raio_x.catalogo import Estabelecimento, PontoOsm, VersaoCatalogo
from raio_x.discovery.adaptador import Capacidades, PaginaBruta
from raio_x.discovery.candidato import Candidato
from raio_x.discovery.erros import CandidatoInvalido, CursorInvalido
from raio_x.discovery.plano import QueryPlan

NOME = "catalogo"
AVISO_OSM_SEM_MUNICIPIO = "catalogo:osm_nao_consultado_sem_municipio"
AVISO_OSM_SEM_CNAE = "catalogo:osm_nao_consultado_com_cnae"
_CURSOR_RFB = re.compile(r"rfb:([0-9]{1,2}):([0-9]{14})?")
_CURSOR_OSM = re.compile(r"osm:([0-9]{1,2}):((?:node|way|relation):[1-9][0-9]*)?")


def _tipos_do_osm(etiquetas: dict[str, str]) -> tuple[str, ...]:
    from raio_x.catalogo.osm import tipos_esperados  # noqa: PLC0415 — evita carregar o osmium sem precisar.

    return tipos_esperados(etiquetas)


def _combinacoes(*listas: tuple[str, ...]) -> list[tuple[str | None, ...]]:
    return list(itertools.product(*(lista or (None,) for lista in listas)))


@dataclass(frozen=True, slots=True)
class _Posicao:
    """Onde a leitura está: a fase, a combinação de filtros e a última chave lida."""

    fase: str
    indice: int
    apos: str | None = None

    def cursor(self) -> str:
        return f"{self.fase}:{self.indice}:{self.apos or ''}"


class AdaptadorCatalogo:
    def __init__(self, catalogo: VersaoCatalogo) -> None:
        self._catalogo = catalogo

    def capabilities(self) -> Capacidades:
        return Capacidades(
            NOME, frozenset({"ufs", "municipios", "cnaes", "tipos_negocio"})
        )

    def source_policy(self) -> tuple[str, ...]:
        return ("rfb", "osm")

    def discover(
        self, plano: QueryPlan, *, limite: int, apos: str | None
    ) -> PaginaBruta:
        posicao: _Posicao | None = self._posicao(plano, apos)
        while posicao is not None:
            lidos, tem_mais = self._consultar(plano, posicao, limite)
            if lidos:
                return self._pagina(plano, posicao, lidos, tem_mais)
            posicao = self._proxima_com_registro(plano, posicao)
        return PaginaBruta((), None, self._catalogo.versao, 0, self._avisos(plano))

    def _usa_osm(self, plano: QueryPlan) -> bool:
        return not self._avisos(plano)

    def _avisos(self, plano: QueryPlan) -> tuple[str, ...]:
        if plano.cnaes:
            return (AVISO_OSM_SEM_CNAE,)
        if plano.municipios and not self._catalogo.osm_com_municipio:
            return (AVISO_OSM_SEM_MUNICIPIO,)
        return ()

    def _combos(self, plano: QueryPlan, fase: str) -> list[tuple[str | None, ...]]:
        if fase == "rfb":
            return _combinacoes(
                plano.ufs, plano.municipios, plano.cnaes, plano.tipos_negocio
            )
        return _combinacoes(plano.ufs, plano.municipios)

    def _posicao(self, plano: QueryPlan, apos: str | None) -> _Posicao:
        if apos is None:
            return _Posicao("rfb", 0)
        achado = _CURSOR_RFB.fullmatch(apos)
        fase = "rfb"
        if achado is None:
            achado = _CURSOR_OSM.fullmatch(apos)
            fase = "osm"
        if achado is None or (fase == "osm" and not self._usa_osm(plano)):
            raise CursorInvalido("O cursor não é do adaptador do catálogo.")
        indice = int(achado[1])
        if indice >= len(self._combos(plano, fase)):
            raise CursorInvalido("O cursor não é deste plano.")
        return _Posicao(fase, indice, achado[2])

    def _seguinte(self, plano: QueryPlan, posicao: _Posicao) -> _Posicao | None:
        if posicao.indice + 1 < len(self._combos(plano, posicao.fase)):
            return _Posicao(posicao.fase, posicao.indice + 1)
        if posicao.fase == "rfb" and self._usa_osm(plano):
            return _Posicao("osm", 0)
        return None

    def _proxima_com_registro(
        self, plano: QueryPlan, posicao: _Posicao
    ) -> _Posicao | None:
        """A primeira combinação depois de `posicao` que tem registro, ou `None`."""
        seguinte = self._seguinte(plano, posicao)
        while seguinte is not None and not self._consultar(plano, seguinte, 1)[0]:
            seguinte = self._seguinte(plano, seguinte)
        return seguinte

    def _consultar(
        self, plano: QueryPlan, posicao: _Posicao, limite: int
    ) -> tuple[list[Estabelecimento] | list[PontoOsm], bool]:
        """Uma consulta só, de no máximo `limite` registros: o orçamento vale pela soma."""
        combo = self._combos(plano, posicao.fase)[posicao.indice]
        if posicao.fase == "rfb":
            uf, municipio, cnae, tipo = combo
            estabelecimentos = self._catalogo.estabelecimentos(
                uf=uf,
                municipio_codigo=municipio,
                cnae=cnae,
                tipo_negocio=tipo,
                limite=limite,
                apos=posicao.apos,
            )
            return list(estabelecimentos.itens), bool(estabelecimentos.proximo)
        uf, municipio = combo
        pontos = self._catalogo.pontos_osm(
            uf=uf, municipio_codigo=municipio, limite=limite, apos=posicao.apos
        )
        return list(pontos.itens), bool(pontos.proximo)

    def _pagina(
        self,
        plano: QueryPlan,
        posicao: _Posicao,
        lidos: list[Estabelecimento] | list[PontoOsm],
        tem_mais: bool,
    ) -> PaginaBruta:
        seguinte = (
            replace(posicao, apos=_chave(lidos[-1]))
            if tem_mais
            else self._proxima_com_registro(plano, posicao)
        )
        quer = set(plano.tipos_negocio)
        itens = tuple(
            item
            for item in lidos
            if posicao.fase == "rfb"
            or not quer
            or (
                isinstance(item, PontoOsm) and quer & set(_tipos_do_osm(item.etiquetas))
            )
        )
        return PaginaBruta(
            itens,
            None if seguinte is None else seguinte.cursor(),
            self._catalogo.versao,
            len(lidos),
            self._avisos(plano),
        )

    def normalize(self, bruto: object) -> Candidato:
        if isinstance(bruto, Estabelecimento):
            return Candidato(
                fonte="rfb",
                chave=bruto.cnpj,
                nome=bruto.nome_fantasia or bruto.nome_empresarial,
                cnpj=bruto.cnpj,
                uf=bruto.uf,
                municipio_codigo=bruto.municipio_codigo,
                municipio_nome=bruto.municipio_nome,
                cnae_principal=bruto.cnae_principal,
                tipo_negocio=bruto.tipo_negocio_esperado,
                latitude=bruto.latitude,
                longitude=bruto.longitude,
            )
        if isinstance(bruto, PontoOsm):
            tipos = _tipos_do_osm(bruto.etiquetas)
            return Candidato(
                fonte="osm",
                chave=f"{bruto.tipo_objeto}:{bruto.osm_id}",
                nome=bruto.nome,
                dominio=bruto.dominio,
                uf=bruto.uf,
                municipio_codigo=bruto.municipio_codigo,
                municipio_nome=bruto.municipio_nome,
                tipo_negocio=tipos[0] if len(tipos) == 1 else None,
                latitude=bruto.latitude,
                longitude=bruto.longitude,
            )
        raise CandidatoInvalido("Registro do catálogo de tipo desconhecido.")


def _chave(item: Estabelecimento | PontoOsm) -> str:
    if isinstance(item, Estabelecimento):
        return item.cnpj
    return f"{item.tipo_objeto}:{item.osm_id}"
