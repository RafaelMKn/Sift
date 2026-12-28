"""Leitura do site com captura: guarda cada página lida e devolve as mesmas pistas (#350).

`LeitorComCaptura` é o adaptador do grafo de pistas que a investigação usa no lugar de
`ConectorSite`. Sem reuso, chama o mesmo `ler_site` e grava, para cada página 2xx em HTML legível, a
SourceOccurrence e o Snapshot, sem os quais a análise não teria o que ler. É também o estimador e o
medidor da ação. Contrato: `docs/engenharia/investigacao.md`.

Nada aqui escreve domínio, URL, CNPJ ou nome em log, erro ou `repr`.
"""

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager, suppress
from datetime import UTC, datetime
from typing import Final

from raio_x.claims_site import CAMPOS_PROPOSTOS
from raio_x.empresas import ServicoEmpresas, validar_workspace
from raio_x.erros import ContatoApagado, ExecucaoInvalida
from raio_x.execucao.eventos import Eventos, agora_utc
from raio_x.execucao.grafo import recurso_do_item
from raio_x.execucao.investigacao_limites import LimitesDaInvestigacao
from raio_x.execucao.modelo import WorkItem
from raio_x.observabilidade import NOME_LOGGER, contexto_log
from raio_x.observacoes import ServicoObservacoes
from raio_x.orquestracao import Dimensoes
from raio_x.pistas import (
    Action,
    Manifesto,
    Node,
    PistaInvalida,
    Result,
    ResultadoInvalido,
)
from raio_x.site import reuso
from raio_x.site.conector import (
    LeituraDoSite,
    _arestas,
    _html_de,
    falha_da_leitura,
    ler_site,
)
from raio_x.site.manifesto import ACAO_LER, ADAPTADOR, FONTE_SITES, MANIFESTO
from raio_x.site.transporte import Limites, Pagina, Transporte

__all__ = [
    "LeitorComCaptura",
    "conteudo_para_snapshot",
    "limites_do_transporte",
    "registrar_leitura",
]

_LOG = logging.getLogger(f"{NOME_LOGGER}.execucao")
_Chave = tuple[str, Node, str]
_FALHA: Final = "A leitura do site falhou; nenhuma página foi gravada."


def conteudo_para_snapshot(pagina: Pagina) -> bytes:
    """O HTML da página, decodificado como a extração o decodificou e regravado em UTF-8.

    Quem lê o Snapshot o decodifica como UTF-8. Guardar os bytes crus de uma página em outra
    codificação faria o trecho citado não aparecer nele. O que a página diz de si em `<meta
    charset>` continua no texto e não vale para o Snapshot.
    """
    # Um charset exótico pode decodificar em meio par substituto, que o UTF-8 não representa; a
    # leitura da página também o troca por `?`.
    return _html_de(pagina).encode("utf-8", errors="replace")


def registrar_leitura(
    eventos: Eventos,
    workspace_id: str,
    execucao: str,
    codigo: str,
    motivo: reuso.Motivo | None = None,
    lidas: int = 0,
    falhas: int = 0,
    captura: datetime | None = None,
) -> None:
    """Grava o evento `leitura_do_site` da execução, só com os campos do contrato."""
    # Eventos.registrar acrescentaria os IDs do contexto à carga fechada.
    with contexto_log(request_id=None, rodada_id=None):
        eventos.registrar(
            workspace_id,
            execucao,
            "leitura_do_site",
            {
                "codigo": codigo,
                "motivo": motivo,
                "paginas_lidas": lidas,
                "paginas_com_falha": falhas,
                "capturado_em": captura.astimezone(UTC).isoformat()
                if captura
                else None,
            },
        )


def limites_do_transporte(limites: LimitesDaInvestigacao) -> Limites:
    """Limites do transporte de uma leitura: páginas e bytes por site; o resto é o padrão dele."""
    return Limites(
        max_paginas_por_host=limites.paginas_por_site,
        max_paginas_por_execucao=limites.paginas_por_site,
        max_bytes_por_execucao=limites.bytes_por_site,
    )


class LeitorComCaptura:
    """Adaptador, estimador e medidor da leitura de site de uma InvestigationRun.

    `abrir` cria o transporte de uma leitura com os `limites` recebidos: cada site tem os próprios,
    e o gasto de um não encurta o do outro. Quem liga passa o mesmo `EstadoPorDominio` a todos, para
    voltar a um domínio não zerar o ritmo nem reabrir o que foi encerrado. `transacao` agrupa as
    gravações de uma página (`Eventos.transacao`, na mesma conexão dos dois serviços).

    `recusar(dominio, leitura, reaproveitada)` roda antes de qualquer página ser gravada ou usada.
    Com `True`, quem recusou já cuidou do que precisava: nada é gravado e a ação não dá pistas.
    """

    manifesto: Manifesto = MANIFESTO

    def __init__(
        self,
        *,
        workspace_id: str,
        investigation_run_id: str,
        abrir: Callable[[Limites], Transporte],
        limites: Limites,
        empresas: ServicoEmpresas,
        observacoes: ServicoObservacoes,
        transacao: Callable[[], AbstractContextManager[None]],
        agora: Callable[[], datetime] = agora_utc,
        leituras: reuso.LeiturasGuardadas | None = None,
        eventos: Eventos | None = None,
        modo: reuso.Modo = "normal",
        recusar: Callable[[str, LeituraDoSite | None, bool], bool] | None = None,
    ) -> None:
        self._ws = validar_workspace(workspace_id)
        if not isinstance(investigation_run_id, str) or not investigation_run_id:
            raise ExecucaoInvalida("investigation_run_id é obrigatório.")
        if not isinstance(limites, Limites):
            raise ExecucaoInvalida("limites deve ser um Limites do transporte.")
        self._execucao = investigation_run_id
        self._abrir = abrir
        self._limites = limites
        self._empresas = empresas
        self._observacoes = observacoes
        self._transacao = transacao
        self._agora = agora
        self._leituras = leituras
        self._eventos = eventos
        self._modo = modo
        self._recusar = recusar
        self._lidos: dict[_Chave, int] = {}
        self._tentativa: WorkItem | None = None
        self._captura: tuple[WorkItem, list[str]] | None = None

    def _iniciar_tentativa(self, item: WorkItem) -> None:
        self._captura = None
        self._tentativa = item

    def _retirar_ids(self, item: WorkItem) -> list[str]:
        captura, self._captura = self._captura, None
        self._tentativa = None
        if captura is None:
            return []
        origem, ids = captura
        # O lease foi renovado após a leitura. Seu prazo pode ter mudado.
        if (
            origem.workspace_id,
            origem.work_item_id,
            origem.tentativas,
            origem.dono,
        ) != (item.workspace_id, item.work_item_id, item.tentativas, item.dono):
            raise ExecucaoInvalida("A captura pertence a outra tentativa.")
        return ids

    # ------------------------------------------------------------------ adaptador
    def executar(self, acao: Action) -> Result:
        """Lê o site, grava as páginas e devolve o resultado que `ConectorSite` devolveria.

        A data da captura é a do começo da leitura: nenhuma página fica com data posterior à da
        busca. Se a gravação de uma página falha, as anteriores ficam e o erro do banco sobe; ler
        de novo não duplica as que já estão lá.
        """
        item, self._tentativa = self._tentativa, None
        self._captura = None
        self._conferir(acao, item)
        inicio = self._agora()
        decisao = reuso.obter(
            self._ws,
            acao.recurso.valor,
            modo=self._modo,
            agora=inicio,
            leituras=self._leituras,
            ler_conteudo=self._observacoes.ler_conteudo,
            campos=CAMPOS_PROPOSTOS,
        )
        if decisao.leitura is not None:
            if self._recusada(acao, decisao.leitura, True):
                return Result(acao, ())
            resultado = Result(acao, _arestas(acao, decisao.leitura))
            self._lidos[acao.chave] = 0
            self._evento(
                "reaproveitada",
                None,
                len(decisao.leitura.paginas),
                0,
                decisao.capturado_em,
            )
            return resultado
        try:
            leitura, resultado = self._ler(acao)
        except ResultadoInvalido:
            # A leitura falhou, mas pode ter sido levada a um site recusado.
            if self._recusada(acao, None, False):
                return Result(acao, ())
            self._evento("falhou", decisao.motivo, 0, 1, None)
            raise
        if self._recusada(acao, leitura, False):
            return Result(acao, ())
        ids = []
        for pagina in leitura.paginas:
            # Só há `dados` em resposta 2xx, de tipo HTML e que a extração conseguiu ler.
            if pagina.dados is not None:
                # Página apagada a pedido (#477): não é gravada e conta como falha.
                with suppress(ContatoApagado):
                    ids.append(self._gravar(acao.recurso, pagina.pagina, inicio))
        lidas = len(ids)
        self._evento(
            "nova" if lidas else "falhou",
            decisao.motivo,
            lidas,
            len(leitura.paginas) - lidas,
            inicio if lidas else None,
        )
        if item is not None and ids:
            # Redireções podem repetir o mesmo Snapshot. Só o vínculo usa a
            # primeira posição de cada ID. O gasto e o evento contam toda a leitura.
            self._captura = (item, list(dict.fromkeys(ids)))
        return resultado

    def _conferir(self, acao: Action, item: WorkItem | None) -> None:
        if item is not None and (
            item.workspace_id != self._ws
            or item.investigation_run_id != self._execucao
            or item.acao != acao.acao
            or item.recurso != recurso_do_item(acao.recurso)
            or item.escopo != acao.escopo
        ):
            raise ExecucaoInvalida("A ação não corresponde ao item da captura.")
        if (
            acao.acao != ACAO_LER
            or acao.adaptador != ADAPTADOR
            or acao.recurso.tipo != "dominio"
        ):
            raise PistaInvalida("Ação fora do que o leitor de site executa.")

    def _recusada(
        self, acao: Action, leitura: LeituraDoSite | None, reaproveitada: bool
    ) -> bool:
        if self._recusar is None or not self._recusar(
            acao.recurso.valor, leitura, reaproveitada
        ):
            return False
        # Sem nada gravado, o medidor ainda cobra o que a rede entregou.
        self._lidos.setdefault(acao.chave, 0)
        return True

    def _evento(
        self,
        codigo: str,
        motivo: reuso.Motivo | None,
        lidas: int,
        falhas: int,
        captura: datetime | None,
    ) -> None:
        if self._eventos is None:
            return
        registrar_leitura(
            self._eventos,
            self._ws,
            self._execucao,
            codigo,
            motivo,
            lidas,
            falhas,
            captura,
        )

    def _ler(self, acao: Action) -> tuple[LeituraDoSite, Result]:
        try:
            with self._abrir(self._limites) as transporte:
                leitura = ler_site(transporte, f"https://{acao.recurso.valor}/")
                self._lidos[acao.chave] = transporte.resumo().bytes_lidos
            falha = falha_da_leitura(leitura)
            return leitura, Result(acao, _arestas(acao, leitura), falha)
        except Exception as erro:  # noqa: BLE001 — a mensagem pode trazer endereço ou conteúdo.
            tipo = type(erro).__name__
        _LOG.warning("leitura_do_site_falhou", extra={"tipo_erro": tipo})
        # Fora do except para não reter o conteúdo da exceção original.
        raise ResultadoInvalido(_FALHA)

    def _gravar(self, dominio: Node, pagina: Pagina, capturado_em: datetime) -> str:
        conteudo = conteudo_para_snapshot(pagina)
        with self._transacao():
            recurso = self._empresas.registrar_recurso(
                self._ws, dominio.tipo, dominio.valor
            )
            ocorrencia = self._observacoes.registrar_ocorrencia(
                self._ws,
                recurso.entidade,
                fonte=FONTE_SITES,
                referencia_de_origem=pagina.url_final,
                execucao=self._execucao,
                politica_fonte=MANIFESTO.politica,
            )
            gravacao = self._observacoes.registrar_snapshot(
                self._ws, ocorrencia.entidade, conteudo, capturado_em=capturado_em
            )
            return gravacao.entidade.snapshot_id

    # ------------------------------------------------------------ estimador e medidor
    def estimar(self, acao: Action, manifesto: Manifesto) -> Dimensoes:
        """Uma ação e o teto de bytes do transporte. O tempo não é cobrado: fica em 0."""
        return Dimensoes(acoes=1, bytes=self._limites.max_bytes_por_execucao)

    def medir(self, acao: Action, resultado: Result) -> Dimensoes:
        """Uma ação e os bytes que o transporte leu, até o teto reservado.

        O transporte confere o teto depois de receber cada pedaço, então pode ler um pedaço a mais.
        Esse excesso não é cobrado: gasto acima da reserva fecharia o orçamento da prospecção
        inteira.
        """
        lidos = self._lidos.get(acao.chave)
        if lidos is None:
            raise ExecucaoInvalida("A ação ainda não foi lida por este leitor.")
        return Dimensoes(
            acoes=1, bytes=min(lidos, self._limites.max_bytes_por_execucao)
        )
