"""Reuso integral da última leitura do domínio pedido, antes de abrir transporte."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol

from raio_x.erros import BancoOcupado, ErroPersistencia
from raio_x.frescor import PoliticaFrescor, Situacao
from raio_x.site.conector import LeituraDoSite, PaginaDoSite, pagina_do_site
from raio_x.site.manifesto import FONTE_SITES, MANIFESTO
from raio_x.site.transporte import Pagina

Modo = Literal["normal", "atualizar"]
Motivo = Literal[
    "sem_leitura", "vencida", "pedido_de_atualizacao", "ilegivel", "relogio_anterior"
]


class LeiturasGuardadas(Protocol):
    """Metadados em ordem de gravação. A URL de origem é a final, após redireções."""

    def ultima(
        self, workspace_id: str, dominio: str, *, fonte: str, politica: str
    ) -> Sequence[Mapping[str, str]]: ...


@dataclass(frozen=True, slots=True)
class Decisao:
    motivo: Motivo | None
    leitura: LeituraDoSite | None = field(default=None, repr=False)
    capturado_em: datetime | None = None


def _pagina(url: str, corpo: bytes | None) -> PaginaDoSite | None:
    if not corpo:
        return None
    # O Snapshot já foi recodificado. Recusar bytes inválidos antes de a
    # extração de páginas da rede substituir caracteres por aproximações.
    corpo.decode("utf-8")
    pagina = pagina_do_site(
        Pagina(url, 200, "text/html; charset=utf-8", 0, None, corpo=corpo)
    )
    return pagina if pagina.dados is not None else None


def _remontar(
    ws: str,
    linhas: Sequence[Mapping[str, str]],
    ler: Callable[[str, str], bytes | None],
) -> LeituraDoSite | None:
    paginas = []
    try:
        for linha in linhas:
            pagina = _pagina(
                linha["referencia_de_origem"], ler(ws, linha["snapshot_id"])
            )
            if pagina is None:
                return None
            paginas.append(pagina)
    except BancoOcupado:
        raise
    except (ErroPersistencia, ValueError):
        # Ausência ou integridade recusada pelo repositório invalida o conjunto.
        return None
    return LeituraDoSite(tuple(paginas))


def obter(
    workspace_id: str,
    dominio: str,
    *,
    modo: Modo,
    agora: datetime,
    leituras: LeiturasGuardadas | None,
    ler_conteudo: Callable[[str, str], bytes | None],
    campos: Sequence[str],
) -> Decisao:
    if modo == "atualizar":
        return Decisao("pedido_de_atualizacao")
    if leituras is None:
        return Decisao("sem_leitura")
    linhas = leituras.ultima(
        workspace_id, dominio, fonte=FONTE_SITES, politica=MANIFESTO.politica
    )
    if not linhas:
        return Decisao("sem_leitura")
    try:
        datas = [datetime.fromisoformat(linha["capturado_em"]) for linha in linhas]
        if max(datas) > agora:
            return Decisao("relogio_anterior")
    except (TypeError, ValueError):
        return Decisao("ilegivel")
    inicio = min(datas)
    politica = PoliticaFrescor.ler()
    if any(
        politica.avaliar(campo, "site", coletado_em=inicio, agora=agora).situacao
        is Situacao.VENCIDO
        for campo in campos
    ):
        return Decisao("vencida")
    leitura = _remontar(workspace_id, linhas, ler_conteudo)
    if leitura is None:
        return Decisao("ilegivel")
    return Decisao(None, leitura, inicio)
