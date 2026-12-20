"""tarefas.py — Execução em segundo plano do pipeline para o front.

Uma tarefa por vez (um único buscador HTTP do conector de site, sem navegador). Dois tipos:
  - lote:     processa a planilha em `saida/lotes/<lote_id>/` e ativa o lote ao concluir;
  - consulta: uma URL avulsa, gravada em `saida/consultas/<id>/` sem tocar na fila.

Com o provedor de IA ativo indisponível, a verificação de evidência é pulada e a linha fica
`aguardando_verificacao`, com o motivo explícito. Depois da verificação roda a análise
(potencial, segmento, porte e fit por produto) nas linhas com dimensão liberada.
Cada tarefa captura o portfólio ativo da saída raiz antes da coleta.
"""

import contextvars
import logging
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from datetime import datetime, UTC
from functools import partial
from pathlib import Path
from typing import Any, TYPE_CHECKING

from raio_x.arquivos import conferir_resultado_gravavel
from raio_x.erros import ErroSift
from raio_x.lotes import LIMITE_BYTES, HistoricoLotes, PlanilhaLida, ler_csv_leads
from raio_x.pipeline import (
    _gravar,
    analisar_registro,
    nova_rodada,
    salvar_coleta,
    verificar_registro,
)
from raio_x.portfolio import Portfolio
from raio_x.provedores_ia import ConfigIA
from raio_x.observabilidade import contexto_log, etapa, rodada_medida

if TYPE_CHECKING:
    from raio_x.site.conector import BuscadorSite

_LOG = logging.getLogger("sift.tarefas")

type _Registro = dict[str, Any]
type _Buscar = Callable[[str], _Registro]
type _EtapaIA = Callable[[_Registro], _Registro]


def _agora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def buscador_padrao() -> "BuscadorSite":
    from raio_x.site.conector import BuscadorSite

    return BuscadorSite()


class LoteEmAndamento(ErroSift):
    """Já existe uma tarefa de lote pendente ou em execução."""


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
    ) -> None:
        self.saida = Path(saida)
        self.host = host
        self.fabrica_buscador = fabrica_buscador
        self.verificar_fn = verificar_fn
        self.analisar_fn = analisar_fn
        self._exec = ThreadPoolExecutor(max_workers=1, thread_name_prefix="raio-x")
        self._lock = threading.RLock()
        self._tarefas: dict[str, _Registro] = {}

    # ----------------------------------------------------------- consulta pública
    def listar(self) -> list[_Registro]:
        with self._lock:
            return sorted(
                (dict(t) for t in self._tarefas.values()),
                key=lambda t: t["criada_em"],
                reverse=True,
            )

    def obter(self, id_: str) -> _Registro | None:
        with self._lock:
            t = self._tarefas.get(id_)
            return dict(t) if t else None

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
        with self._lock:
            if any(
                t["tipo"] == "lote" and t["estado"] in ("na_fila", "rodando")
                for t in self._tarefas.values()
            ):
                raise LoteEmAndamento(
                    "Já existe um processamento da planilha em andamento"
                )

    def processar_planilha(self, csv_path: Path) -> _Registro:
        self.exigir_lote_disponivel()
        csv_path = Path(csv_path)
        with csv_path.open("rb") as arquivo:
            conteudo = arquivo.read(LIMITE_BYTES + 1)
        return self.processar_lote(ler_csv_leads(conteudo), csv_path.name, conteudo)

    def processar_lote(
        self, planilha: PlanilhaLida, arquivo_original: str, conteudo: bytes
    ) -> _Registro:
        historico = HistoricoLotes(self.saida)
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
                erro=f"{type(e).__name__}: {e}",
                terminada_em=_agora(),
            )

    # ----------------------------------------------------------- execução
    def _coletar(
        self, id_: str, itens: list[_Registro], rodada: _Registro
    ) -> list[_Registro]:
        from raio_x.coleta import coletar_linha
        from raio_x.guardrails_url import avaliar_lote

        self._atualizar(id_, etapa="Guardrails de URL (G1–G6)", total=len(itens) * 2)
        with etapa("guardrails_url"):
            avaliados = avaliar_lote([i["url_bruta"] for i in itens])
        for n, (a, i) in enumerate(zip(avaliados, itens, strict=False), 1):
            a["id"], a["url_bruta"] = i["id"] or str(n), i["url_bruta"]
        registros = []
        with self.fabrica_buscador() as buscar:
            for n, a in enumerate(avaliados, 1):
                self._atualizar(id_, etapa=f"Coletando {a['url_bruta']}", feitos=n - 1)
                registros.append({**coletar_linha(a, buscar), "rodada": rodada})
        self._atualizar(id_, feitos=len(itens))
        return registros

    def _verificar(
        self,
        id_: str,
        registros: list[_Registro],
        pasta: Path,
        produtos: list[dict[str, str]],
    ) -> list[_Registro]:
        cfg = ConfigIA(self.saida)
        fn, analisar_fn = self.verificar_fn, self.analisar_fn
        if fn is None:
            status = cfg.status_ia(host=self.host)
            provedor = status["provedor_ativo"]
            if not status["configurado"]:
                motivo = (
                    f"Provedor {provedor} indisponível: {status['motivo_indisponivel']}"
                )
                for r in registros:
                    r["motivo_sem_verificacao"] = motivo
                return registros
            from raio_x.verificacao_evidencia import verificar

            modelo_verificacao = status["modelo_verificacao"]
            fn = partial(
                verificar, provedor=provedor, modelo=modelo_verificacao, host=self.host
            )
            if analisar_fn is None:
                from raio_x.analise import analisar

                analisar_fn = partial(
                    analisar,
                    provedor=provedor,
                    modelo=status["modelo_analise"],
                    host=self.host,
                )
        else:
            modelo_verificacao = cfg.modelo_para("verificacao")
        base = len(registros)
        saida = []
        for n, r in enumerate(registros, 1):
            self._atualizar(
                id_,
                etapa=f"Verificando evidência {r['url_bruta']}",
                feitos=base + n - 1,
            )
            reg = verificar_registro(r, pasta, fn, modelo_verificacao)
            if analisar_fn is not None:
                self._atualizar(
                    id_,
                    etapa=f"Analisando potencial, segmento, porte e fit {r['url_bruta']}",
                )
                reg = analisar_registro(reg, pasta, analisar_fn, produtos=produtos)
            saida.append(reg)
        return saida

    def _processar(self, id_: str, itens: list[_Registro], pasta: Path) -> None:
        # Antes de qualquer escrita (portfólio seed, métricas, md/) e da rede (#5).
        conferir_resultado_gravavel(pasta / "resultado.json")
        if self.verificar_fn is None:
            ConfigIA(self.saida).ler()
        produtos = Portfolio(self.saida).produtos_ativos()
        rodada = nova_rodada()
        with rodada_medida(pasta, rodada["rodada_id"]):
            registros = self._coletar(id_, itens, rodada)
            salvar_coleta(registros, pasta)
            resultados = self._verificar(id_, registros, pasta, produtos)
            _gravar(pasta / "resultado.json", resultados)

    def _lote(
        self, id_: str, lote_id: str, pasta: Path, itens: list[_Registro]
    ) -> None:
        historico = HistoricoLotes(self.saida)
        try:
            historico.atualizar(lote_id, estado="rodando")
            self._processar(id_, itens, pasta)
            self._atualizar(id_, feitos=len(itens) * 2)
            historico.concluir(lote_id)
        except Exception as e:
            try:
                historico.falhar(lote_id, f"{type(e).__name__}: {e}")
            except Exception:  # noqa: BLE001 — falha ao gravar histórico não pode substituir a falha original.
                _LOG.exception("historico_do_lote_nao_gravado")
            raise

    def _consulta(self, id_: str, url: str) -> None:
        cid = f"C{datetime.now().strftime('%Y%m%d%H%M%S')}{id_[:4]}"
        pasta = self.saida / "consultas" / cid
        self._processar(id_, [{"id": cid, "url_bruta": url}], pasta)
        self._atualizar(id_, resultado_id=cid, feitos=2)
