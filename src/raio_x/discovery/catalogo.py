"""Adaptador de descoberta sobre a API de leitura do catálogo (RFB e OSM).

Usa só `VersaoCatalogo` (`estabelecimentos` e `pontos_osm`); não altera o catálogo. Quem
chama abre a versão (`raio_x.catalogo.abrir`) e a fecha: todas as páginas saem do mesmo
objeto, então a versão não muda no meio da descoberta.

Ordem do fluxo: primeiro os estabelecimentos da RFB, por CNPJ; depois os pontos do OSM,
por tipo e id. O cursor é `rfb:<cnpj>`, `osm:` (início do OSM) ou `osm:<tipo>:<id>`.

O catálogo não liga um ponto do OSM a um CNPJ (#114): o ponto é um candidato próprio, sem
CNPJ, e nenhum cruzamento por nome, domínio ou posição é feito. Os pontos do OSM não têm
CNAE: com `cnaes` no plano o OSM não é consultado (aviso `osm_nao_consultado_com_cnae`).
O filtro de Tipo de negócio vale para o OSM pelo tipo esperado das etiquetas.
"""

from __future__ import annotations

import itertools
import re

from raio_x.catalogo import Estabelecimento, Pagina, PontoOsm, VersaoCatalogo
from raio_x.discovery.adaptador import Capacidades, PaginaBruta
from raio_x.discovery.candidato import Candidato
from raio_x.discovery.erros import CandidatoInvalido, CursorInvalido
from raio_x.discovery.plano import QueryPlan

NOME = "catalogo"
AVISO_OSM_SEM_CNAE = "catalogo:osm_nao_consultado_com_cnae"
_CURSOR_RFB = re.compile(r"rfb:(\d{14})")
_CURSOR_OSM = re.compile(r"osm:((?:node|way|relation):[1-9]\d*)?")


def _tipos_do_osm(etiquetas: dict[str, str]) -> tuple[str, ...]:
    from raio_x.catalogo.osm import tipos_esperados  # noqa: PLC0415 — evita carregar o osmium sem precisar.

    return tipos_esperados(etiquetas)


def _combinacoes(*listas: tuple[str, ...]) -> list[tuple[str | None, ...]]:
    return list(itertools.product(*(lista or (None,) for lista in listas)))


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
        if apos is None:
            return self._rfb(plano, limite, None)
        achado = _CURSOR_RFB.fullmatch(apos)
        if achado is not None:
            return self._rfb(plano, limite, achado[1])
        achado = _CURSOR_OSM.fullmatch(apos)
        if achado is None:
            raise CursorInvalido("O cursor não é do adaptador do catálogo.")
        return self._osm(plano, limite, achado[1])

    @staticmethod
    def _usa_osm(plano: QueryPlan) -> bool:
        return not plano.cnaes

    def _rfb(self, plano: QueryPlan, limite: int, apos: str | None) -> PaginaBruta:
        paginas: list[Pagina[Estabelecimento]] = [
            self._catalogo.estabelecimentos(
                uf=uf,
                municipio_codigo=municipio,
                cnae=cnae,
                tipo_negocio=tipo,
                limite=limite,
                apos=apos,
            )
            for uf, municipio, cnae, tipo in _combinacoes(
                plano.ufs, plano.municipios, plano.cnaes, plano.tipos_negocio
            )
        ]
        unicos = sorted(
            {e.cnpj: e for p in paginas for e in p.itens}.values(),
            key=lambda e: e.cnpj,
        )
        itens = unicos[:limite]
        ha_mais = len(unicos) > limite or any(p.proximo for p in paginas)
        proximo: str | None = f"rfb:{itens[-1].cnpj}" if ha_mais and itens else None
        avisos: tuple[str, ...] = ()
        if proximo is None:
            if self._usa_osm(plano):
                proximo = "osm:"
            else:
                avisos = (AVISO_OSM_SEM_CNAE,)
        return PaginaBruta(
            tuple(itens),
            proximo,
            self._catalogo.versao,
            sum(len(p.itens) for p in paginas),
            avisos,
        )

    def _osm(self, plano: QueryPlan, limite: int, apos: str) -> PaginaBruta:
        paginas: list[Pagina[PontoOsm]] = [
            self._catalogo.pontos_osm(
                uf=uf,
                municipio_codigo=municipio,
                limite=limite,
                apos=apos or None,
            )
            for uf, municipio in _combinacoes(plano.ufs, plano.municipios)
        ]
        unicos = sorted(
            {(p.tipo_objeto, p.osm_id): p for pg in paginas for p in pg.itens}.values(),
            key=lambda p: (p.tipo_objeto, p.osm_id),
        )
        varridos = unicos[:limite]
        ha_mais = len(unicos) > limite or any(p.proximo for p in paginas)
        proximo: str | None = None
        if ha_mais and varridos:
            ultimo = varridos[-1]
            proximo = f"osm:{ultimo.tipo_objeto}:{ultimo.osm_id}"
        quer = set(plano.tipos_negocio)
        itens = tuple(
            p for p in varridos if not quer or quer & set(_tipos_do_osm(p.etiquetas))
        )
        return PaginaBruta(
            itens,
            proximo,
            self._catalogo.versao,
            sum(len(p.itens) for p in paginas),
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
                uf=bruto.uf,
                municipio_codigo=bruto.municipio_codigo,
                municipio_nome=bruto.municipio_nome,
                tipo_negocio=tipos[0] if len(tipos) == 1 else None,
                latitude=bruto.latitude,
                longitude=bruto.longitude,
            )
        raise CandidatoInvalido("Registro do catálogo de tipo desconhecido.")
