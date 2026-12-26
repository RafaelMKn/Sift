"""tarefas.py — Execução em segundo plano do pipeline para o front.

Uma tarefa por vez (um único buscador HTTP do conector de site, sem navegador). Dois tipos:
  - lote:     processa a planilha em `saida/lotes/<lote_id>/` e ativa o lote ao concluir;
  - consulta: uma URL avulsa, gravada em `saida/consultas/<id>/` sem tocar na fila.

Com o provedor de IA ativo indisponível, a verificação de evidência é pulada e a linha fica
`aguardando_verificacao`, com o motivo explícito. Depois da verificação roda a análise
(potencial, segmento, porte e fit por produto) nas linhas com dimensão liberada.
Cada tarefa captura o portfólio ativo da saída raiz antes da coleta.

Duas formas de guardar as tarefas, a mesma API:
  - em memória (sem `execucao`): as tarefas somem com o processo, como sempre;
  - duráveis (com `execucao`, ligada pela `cli`): cada tarefa é uma InvestigationRun avulsa com
    WorkItems (`raio_x.web.tarefas_duraveis`). Sobrevivem ao reinício, e só nesta forma valem
    pausar, cancelar e retomar. Os campos de cada tarefa, os códigos HTTP e o histórico de lotes
    são os mesmos nas duas.
"""

import contextvars
import logging
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from dataclasses import replace
from datetime import datetime, UTC
from functools import partial
from pathlib import Path
from typing import Any, TYPE_CHECKING

from raio_x.coleta import contar_erros_inesperados, texto_erros_inesperados
from raio_x.lotes import LIMITE_BYTES, HistoricoLotes, PlanilhaLida, ler_csv_leads
from raio_x.pipeline import _gravar, salvar_coleta
from raio_x.observabilidade import contexto_log, rodada_medida
from raio_x.web.investigacoes import InvestigacoesDuraveis
from raio_x.web.processamento import (
    avaliar_itens,
    configurar_verificacao,
    preparar_processamento,
    texto_da_falha,
    verificar_linha,
)
from raio_x.web.lotes_duraveis import HistoricoDuravel
from raio_x.web.tarefas_duraveis import (
    MENSAGEM_LOTE_EM_ANDAMENTO,
    MENSAGEM_NAO_ENCONTRADA,
    MENSAGEM_SEM_DETALHE,
    MENSAGEM_SEM_EXECUCAO,
    ExecucaoDuravel,
    RelatorioSubida,
    TarefasDuraveis,
)
from raio_x.web.tarefas_detalhe import ler_eventos, ler_itens
from raio_x.web.tarefas_erros import AcaoRecusada, LoteEmAndamento, TarefaNaoEncontrada

if TYPE_CHECKING:
    from raio_x.site.conector import BuscadorSite

__all__ = [
    "AcaoRecusada",
    "ExecucaoDuravel",
    "LoteEmAndamento",
    "RelatorioSubida",
    "TarefaNaoEncontrada",
    "Tarefas",
    "buscador_padrao",
]

_LOG = logging.getLogger("sift.tarefas")

type _Registro = dict[str, Any]
type _Buscar = Callable[[str], _Registro]
type _EtapaIA = Callable[[_Registro], _Registro]


def _agora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class _LoteSemSiteLido(Exception):
    """Todos os sites acessados do lote caíram em erro inesperado; a mensagem é para quem usa."""


def _motivo_da_falha(erro: Exception) -> str:
    if isinstance(erro, _LoteSemSiteLido):
        return str(erro)
    return texto_da_falha(erro)


def buscador_padrao() -> "BuscadorSite":
    from raio_x.site.conector import BuscadorSite

    return BuscadorSite()


class Tarefas:
    def __init__(
        self,
        saida: Path,
        fabrica_buscador: Callable[
            [], AbstractContextManager[_Buscar]
        ] = buscador_padrao,
        verificar_fn: _EtapaIA | None = None,
        analisar_fn: _EtapaIA | None = None,
        host: str = "127.0.0.1",
        execucao: ExecucaoDuravel | None = None,
    ) -> None:
        self.investigacoes = InvestigacoesDuraveis(None)
        self.saida = Path(saida)
        self.host = host
        self.fabrica_buscador = fabrica_buscador
        self.verificar_fn = verificar_fn
        self.analisar_fn = analisar_fn
        self._exec = ThreadPoolExecutor(max_workers=1, thread_name_prefix="raio-x")
        self._lock = threading.RLock()
        self._tarefas: dict[str, _Registro] = {}
        self._duravel = (
            None
            if execucao is None
            else TarefasDuraveis(
                saida=self.saida,
                host=host,
                execucao=execucao,
                fabrica_buscador=fabrica_buscador,
                verificar_fn=verificar_fn,
                analisar_fn=analisar_fn,
                submeter=self._submeter,
            )
        )

    # ----------------------------------------------------------- consulta pública
    def ligar_investigacoes(self, fila: InvestigacoesDuraveis) -> None:
        self.investigacoes = fila
        if self._duravel and fila.fabrica:
            self._duravel.execucao = replace(
                self._duravel.execucao, posse_de=fila.fabrica.posse_de
            )

    def listar(self) -> list[_Registro]:
        if self._duravel is not None:
            return self._duravel.listar()
        with self._lock:
            return sorted(
                (dict(t) for t in self._tarefas.values()),
                key=lambda t: t["criada_em"],
                reverse=True,
            )

    def obter(self, id_: str, *, com_funil: bool = False) -> _Registro | None:
        """A tarefa. `com_funil` (só na rota de detalhe, #211) acrescenta `funil` à execução durável."""
        if investigacao := self.investigacoes.tarefa(id_):
            return investigacao
        if self._duravel is not None:
            return self._duravel.obter(id_, com_funil=com_funil)
        with self._lock:
            t = self._tarefas.get(id_)
            return dict(t) if t else None

    # ----------------------------------------------------------- execução durável
    def na_subida(self) -> RelatorioSubida | None:
        """Recupera as tarefas de antes do reinício, uma vez. Sem execução durável, não há o que recuperar."""
        return None if self._duravel is None else self._duravel.na_subida()

    @property
    def historico(self) -> "HistoricoLotes | HistoricoDuravel":
        """O histórico dos lotes: no banco com a execução durável (#195), no JSON em memória."""
        if self._duravel is not None:
            return self._duravel.historico
        return HistoricoLotes(self.saida)

    def pausar(self, id_: str) -> _Registro:
        return self._pedido("pausar", id_)

    def cancelar(self, id_: str) -> _Registro:
        return self._pedido("cancelar", id_)

    def retomar(self, id_: str) -> _Registro:
        return self._pedido("retomar", id_)

    def _pedido(self, pedido: str, id_: str) -> _Registro:
        if investigacao := self.investigacoes.tarefa(id_, pedido):
            return investigacao
        if self._duravel is None:
            if self.obter(id_) is None:
                raise TarefaNaoEncontrada(MENSAGEM_NAO_ENCONTRADA)
            raise AcaoRecusada(MENSAGEM_SEM_EXECUCAO)
        tarefa: _Registro = getattr(self._duravel, pedido)(id_)
        return tarefa

    # ----------------------------------------------------------- detalhe (#211)
    def _duravel_de(self, id_: str) -> TarefasDuraveis:
        """A execução durável, para as rotas de detalhe: sem ela, 404 para id desconhecido, senão 409."""
        if self._duravel is None:
            if self.obter(id_) is None:
                raise TarefaNaoEncontrada(MENSAGEM_NAO_ENCONTRADA)
            raise AcaoRecusada(MENSAGEM_SEM_DETALHE)
        return self._duravel

    def eventos(self, id_: str, depois: int, limite: int) -> _Registro:
        return ler_eventos(self._duravel_de(id_), id_, depois, limite)

    def itens(
        self, id_: str, estado: str | None, depois: int, limite: int
    ) -> _Registro:
        return ler_itens(self._duravel_de(id_), id_, estado, depois, limite)

    def duplicar(self, id_: str) -> _Registro:
        if self.investigacoes.tarefa(id_) is not None:
            raise AcaoRecusada("Uma investigação não pode ser duplicada.")
        duravel = self._duravel_de(id_)
        with self._lock:
            # A checagem do lote em aberto e o registro do lote novo são indivisíveis entre dois POST.
            return duravel.duplicar(id_)

    def _nova(self, tipo: str, **extra: object) -> _Registro:
        t: _Registro = {
            "id": uuid.uuid4().hex[:10],
            "tipo": tipo,
            "estado": "na_fila",
            "etapa": "Na fila",
            "feitos": 0,
            "total": 0,
            "criada_em": _agora(),
            "terminada_em": None,
            "erro": None,
            **extra,
        }
        with self._lock:
            self._tarefas[t["id"]] = t
        return t

    def _atualizar(self, id_: str, **campos: object) -> None:
        with self._lock:
            self._tarefas[id_].update(campos)

    # ----------------------------------------------------------- disparo
    def exigir_lote_disponivel(self) -> None:
        if self._duravel is not None:
            self._duravel.exigir_lote_disponivel()
            return
        with self._lock:
            if any(
                t["tipo"] == "lote" and t["estado"] in ("na_fila", "rodando")
                for t in self._tarefas.values()
            ):
                raise LoteEmAndamento(MENSAGEM_LOTE_EM_ANDAMENTO)

    def processar_planilha(self, csv_path: Path) -> _Registro:
        self.exigir_lote_disponivel()
        csv_path = Path(csv_path)
        with csv_path.open("rb") as arquivo:
            conteudo = arquivo.read(LIMITE_BYTES + 1)
        return self.processar_lote(ler_csv_leads(conteudo), csv_path.name, conteudo)

    def processar_lote(
        self, planilha: PlanilhaLida, arquivo_original: str, conteudo: bytes
    ) -> _Registro:
        historico = self.historico
        with self._lock:
            # A checagem e o registro precisam ser indivisíveis entre os dois disparos HTTP.
            self.exigir_lote_disponivel()
            lote = historico.registrar(
                arquivo_original,
                len(planilha.itens),
                planilha.ignoradas,
                planilha.coluna_url,
            )
            lote_id = lote["lote_id"]
            pasta = self.saida / lote["pasta"]
            try:
                (pasta / "entrada.csv").write_bytes(conteudo)
            except OSError as e:
                historico.falhar(lote_id, f"{type(e).__name__}: {e}")
                raise
            if self._duravel is not None:
                with contexto_log(lote_id=lote_id):
                    return self._duravel.criar_lote(lote_id, planilha.itens)
            t = self._nova("lote", arquivo=arquivo_original, lote_id=lote_id)
            historico.atualizar(lote_id, tarefa_id=t["id"])
            with contexto_log(lote_id=lote_id):
                self._submeter(
                    lambda: self._rodar(
                        t["id"], self._lote, lote_id, pasta, planilha.itens
                    )
                )
            return dict(t)

    def consultar_url(self, url: str) -> _Registro:
        if self._duravel is not None:
            return self._duravel.criar_consulta(url)
        t = self._nova("consulta", url=url, resultado_id=None)
        self._submeter(lambda: self._rodar(t["id"], self._consulta, url))
        return dict(t)

    def _submeter(self, trabalho: Callable[[], None]) -> None:
        """Entrega ao executor levando o contexto de log (request_id, lote_id) da thread atual."""
        self._exec.submit(contextvars.copy_context().run, trabalho)

    def _rodar[*Args](
        self, id_: str, fn: Callable[[str, *Args], None], *args: *Args
    ) -> None:
        self._atualizar(id_, estado="rodando")
        try:
            fn(id_, *args)
            self._atualizar(
                id_, estado="concluida", etapa="Concluída", terminada_em=_agora()
            )
        except Exception as e:  # noqa: BLE001 — fronteira da execução: marca a tarefa como falha e preserva a fila.
            _LOG.exception("tarefa_falhou", extra={"tarefa_id": id_})
            self._atualizar(
                id_,
                estado="falhou",
                erro=_motivo_da_falha(e),
                terminada_em=_agora(),
            )

    # ----------------------------------------------------------- execução
    def _coletar(
        self, id_: str, itens: list[_Registro], rodada: _Registro
    ) -> list[_Registro]:
        from raio_x.coleta import coletar_isolada

        self._atualizar(id_, etapa="Guardrails de URL (G1–G6)", total=len(itens) * 2)
        avaliados = avaliar_itens(itens)
        registros = []
        with self.fabrica_buscador() as buscar:
            for n, a in enumerate(avaliados, 1):
                self._atualizar(id_, etapa=f"Coletando {a['url_bruta']}", feitos=n - 1)
                registros.append({**coletar_isolada(a, buscar), "rodada": rodada})
        self._atualizar(id_, feitos=len(itens))
        return registros

    def _verificar(
        self,
        id_: str,
        registros: list[_Registro],
        pasta: Path,
        produtos: list[dict[str, str]],
    ) -> list[_Registro]:
        cfg = configurar_verificacao(
            self.saida, self.host, self.verificar_fn, self.analisar_fn
        )
        if cfg.verificar is None:
            return [verificar_linha(cfg, r, pasta, produtos) for r in registros]
        base = len(registros)
        saida = []
        for n, r in enumerate(registros, 1):
            self._atualizar(
                id_,
                etapa=f"Verificando evidência {r['url_bruta']}",
                feitos=base + n - 1,
            )
            analisando = partial(
                self._atualizar,
                id_,
                etapa=f"Analisando potencial, segmento, porte e fit {r['url_bruta']}",
            )
            saida.append(verificar_linha(cfg, r, pasta, produtos, analisando))
        return saida

    def _processar(
        self, id_: str, itens: list[_Registro], pasta: Path, *, lote: bool = False
    ) -> None:
        # Antes de qualquer escrita (portfólio seed, métricas, md/) e da rede (#5).
        produtos, rodada = preparar_processamento(self.saida, pasta, self.verificar_fn)
        with rodada_medida(pasta, rodada["rodada_id"]):
            registros = self._coletar(id_, itens, rodada)
            salvar_coleta(registros, pasta)
            falhas, acessados = contar_erros_inesperados(registros)
            if falhas:
                texto = texto_erros_inesperados(falhas, acessados)
                if lote and falhas == acessados:
                    raise _LoteSemSiteLido(f"{texto} O lote não foi ativado.")
                self._atualizar(id_, aviso=texto)
            resultados = self._verificar(id_, registros, pasta, produtos)
            _gravar(pasta / "resultado.json", resultados)

    def _lote(
        self, id_: str, lote_id: str, pasta: Path, itens: list[_Registro]
    ) -> None:
        historico = HistoricoLotes(self.saida)
        try:
            historico.atualizar(lote_id, estado="rodando")
            self._processar(id_, itens, pasta, lote=True)
            self._atualizar(id_, feitos=len(itens) * 2)
            historico.concluir(lote_id)
        except Exception as e:
            try:
                historico.falhar(lote_id, _motivo_da_falha(e))
            except Exception:  # noqa: BLE001 — falha ao gravar histórico não pode substituir a falha original.
                _LOG.exception("historico_do_lote_nao_gravado")
            raise

    def _consulta(self, id_: str, url: str) -> None:
        cid = f"C{datetime.now().strftime('%Y%m%d%H%M%S')}{id_[:4]}"
        pasta = self.saida / "consultas" / cid
        self._processar(id_, [{"id": cid, "url_bruta": url}], pasta)
        self._atualizar(id_, resultado_id=cid, feitos=2)
