"""Adapta uma leitura do conector à busca transitória, sem transportar a pista."""

from collections.abc import Callable
from urllib.parse import urlsplit

from raio_x.empresas import normalizar_cnpj, normalizar_recurso
from raio_x.site.conector import TIPOS_HTML, LeituraDoSite, PaginaDoSite
from raio_x.site.extracao import DadosDoSite


def _elegivel(item: PaginaDoSite, dados: DadosDoSite, dominio: str) -> bool:
    pagina, lida = item.pagina, item.lida
    if (
        pagina.motivo is not None
        or pagina.status != 200
        or pagina.tipo_midia not in TIPOS_HTML
        or not pagina.corpo
        or pagina.bytes_lidos != len(pagina.corpo)
        or item.erro
    ):
        return False
    if lida is None or lida.precisa_renderizar:
        return False
    url = pagina.url_final
    partes = urlsplit(url)
    return (
        dados.identidade_completa is True
        and dados.url == lida.url == url
        and normalizar_recurso("url_canonica", url) == url
        and partes.scheme == "https"
        and normalizar_recurso("dominio", partes.hostname or "") == dominio
    )


def _inicial(leitura: LeituraDoSite, dominio: str) -> DadosDoSite | None:
    if not leitura.paginas:
        return None
    identidades: set[str] = set()
    for item in leitura.paginas:
        dados = item.dados
        if dados is None or not _elegivel(item, dados, dominio):
            return None
        for campo in (
            *dados.cnpjs,
            *(c for c in dados.json_ld if c.rotulo.endswith(".taxID")),
        ):
            if campo.origem.url != dados.url:
                return None
            identidades.add(normalizar_cnpj(campo.valor))
    if len(identidades) > 1:
        return None
    # Mesmo sem CNPJ na inicial, nunca copiar campos de uma prioritária.
    return leitura.inicial.dados


def leitor_busca(
    ler: Callable[[str], LeituraDoSite],
) -> Callable[[str], DadosDoSite | None]:
    """Recebe ler_site já ligado ao transporte. A busca aprova o domínio e decide o vínculo."""

    def ler_dominio(dominio: str) -> DadosDoSite | None:
        try:
            if normalizar_recurso("dominio", dominio) != dominio:
                return None
            return _inicial(ler(f"https://{dominio}/"), dominio)
        except Exception:  # noqa: BLE001 — leitura interrompida, sem expor a mensagem da fonte.
            return None

    return ler_dominio
