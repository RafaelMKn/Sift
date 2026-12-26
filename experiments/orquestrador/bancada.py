"""Roda o `ServicoInvestigacao` real sobre a amostra sintética, em um ou mais processos (#51).

Nada em `src/` muda. O que o experimento troca, só dentro do processo de medição:

- o produto reduz todo subdomínio ao domínio registrável; aqui `example.com` e `example.org`
  contam como sufixo público, para cada candidato ter dois domínios reservados só dele;
- a política `completa` troca o extrator da meta por um que nunca a dá por atingida, para a
  investigação ler todos os domínios informados;
- o cronômetro envolve `LeitorComCaptura.executar`;
- um gatilho no banco descartável anota o total comprometido (confirmado + reservado) a cada
  reserva criada ou encerrada;
- a disputa de tokens usa só o livro de orçamento, porque a investigação não chama IA;
- só para o canário do teste, `sem_reserva` faz a admissão ignorar o que está reservado.
"""

from __future__ import annotations

import multiprocessing
import os
import random
import resource
import threading
import time
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from publicsuffixlist import PublicSuffixList

from orquestrador.sintetico import Amostra, Servidor, gerar
from raio_x import empresas
from raio_x.db.sqlite import ArmazenamentoSqlite
from raio_x.db.sqlite_base import todos, um
from raio_x.db.sqlite_orcamento import OrcamentoSqlite
from raio_x.execucao.captura import LeitorComCaptura
from raio_x.execucao.investigacao import ServicoInvestigacao, TransporteDeTeste
from raio_x.execucao.investigacao_modelo import OrcamentoDaInvestigacao, SiteInformado
from raio_x.execucao.prospeccao import ServicoProspeccao
from raio_x.orquestracao import (
    AguardandoVez,
    BudgetLedger,
    Calibracao,
    Dimensoes,
    OrcamentoExcedido,
    OrquestracaoInvalida,
)
from raio_x.orquestracao.duravel import (
    _ESTADOS_DE_PARTIDA,
    EVENTO_DE_PARADA,
    OrquestradorDuravel,
)
from raio_x.erros import BancoOcupado

WS = "ws-medicao"
OCUPADO = 10  # código de saída do processo que recebeu `BancoOcupado`
POLITICAS = ("minima", "adaptativa", "completa")
DIMENSOES = ("acoes", "ms", "bytes", "tokens")
_MORTE = 9
_PRAZO_S = 300.0


@dataclass(frozen=True)
class Fase:
    """Uma passada sobre a amostra: uma prospecção, um orçamento e N processos."""

    pasta: str
    semente: int
    por_perfil: int
    prospeccao: str = "p-1"
    politica: str = "adaptativa"
    workers: int = 1
    latencia_s: float = 0.0
    acoes: int | None = None  # None: a sugestão vigente do produto
    bytes: int | None = None
    adiantar_s: float = 0.0  # relógio adiantado: a retomada depois de vencido o lease
    morrer_na_leitura: int | None = None  # o processo 0 morre nesta leitura
    sem_reserva: bool = (
        False  # canário: retira a conferência no código e o gatilho do banco
    )
    manter_gatilho: bool = False  # com `sem_reserva`, deixa só o gatilho do banco
    encontro_na_leitura: bool = False  # os processos se esperam na primeira leitura
    tokens_por_reserva: int = 0  # acima de 0: disputa de tokens simulados, sem leitura
    limite_de_tokens: int = 0


class _NuncaAtinge:
    def campos(self, roteamento: object) -> frozenset[str]:
        return frozenset()


class _Completa(ServicoInvestigacao):
    def _orquestrador(
        self, run: str, cliente: Any, livro: Any, extrator: Any, *, modo: Any
    ) -> Any:
        return super()._orquestrador(run, cliente, livro, _NuncaAtinge(), modo=modo)


@contextmanager
def dominios_ficticios() -> Iterator[None]:
    original = empresas._sufixos_publicos
    lista = PublicSuffixList(["com", "org", "example.com", "example.org"])
    empresas._sufixos_publicos = lambda: lista  # type: ignore[assignment]
    try:
        yield
    finally:
        empresas._sufixos_publicos = original  # type: ignore[assignment]


def _relogio() -> datetime:
    return datetime.now(UTC)


def _agora(adiantar_s: float) -> datetime:
    return datetime.now(UTC) + timedelta(seconds=adiantar_s)


def _servico(arm: ArmazenamentoSqlite, fase: Fase, servidor: Servidor) -> Any:
    classe = _Completa if fase.politica == "completa" else ServicoInvestigacao
    return classe(
        arm,
        WS,
        transporte=TransporteDeTeste(servidor),
        agora=lambda: _agora(fase.adiantar_s),
    )


# ------------------------------------------------------------------ preparo
def _candidato(numero: int, nicho: str) -> dict[str, Any]:
    return {
        "candidato": {
            "fonte": "osm",
            "chave": f"node:{numero}",
            "nome": f"Ponto Sintetico {numero:04d}",
            "cnpj": None,
            "dominio": None,
            "uf": "RJ",
            "municipio_codigo": "6001",
            "municipio_nome": "Rio de Janeiro",
            "cnae_principal": None,
            "tipo_negocio": nicho,
            "latitude": -22.9,
            "longitude": -43.2,
            "origens": [{"fonte": "osm", "chave": f"node:{numero}"}],
        },
        "resolucao": {
            "situacao": "nova",
            "criterio": "sem_cnpj",
            "company_ids": [],
            "establishment_id": None,
        },
    }


@contextmanager
def _sem_catalogo():
    raise RuntimeError("a seleção não consulta o catálogo")
    yield


def _gravar_selecao(arm: ArmazenamentoSqlite, amostra: Amostra, p: str) -> None:
    arm.prospeccao.inserir_prospeccao(
        WS,
        p,
        plano_sha256="a" * 64,
        plano={"versao_plano": 1, "ufs": ["RJ"], "meta": 5, "orcamento": 50},
        duplicada_de=None,
        impressao="0123456789abcdef",
        versoes=[{"adaptador": "sintetico", "versao": "1"}],
        contagens={"unicos": len(amostra.candidatos)},
        recusas=[],
        avisos=[],
        orcamento_esgotado=False,
        candidatos=[
            (c.identidade, _candidato(c.numero, c.nicho)) for c in amostra.candidatos
        ],
        ambiguos=[],
        criada_em="2026-01-01T00:00:00+00:00",
    )
    numeros = iter(range(1, 1_000_000))
    ServicoProspeccao(
        workspace_id=WS,
        execucao=arm.execucao,
        prospeccao=arm.prospeccao,
        fabrica=_sem_catalogo,
        agora=lambda: datetime.now(UTC),
        gerar_id=lambda: f"{p}-{next(numeros):04d}",
    ).selecionar(p, modo="automatica", identidades=None)


def _retirar_gatilho(arm: ArmazenamentoSqlite, fase: Fase) -> None:
    """Só no banco descartável do canário: o gatilho recusa a reserva que não cabe."""
    if fase.sem_reserva and not fase.manter_gatilho:
        arm.tx.execute("DROP TRIGGER IF EXISTS orcamento_reserva_cabe")


def _auditar(arm: ArmazenamentoSqlite) -> None:
    """Gatilhos só deste banco descartável. O gasto só entra em `confirmado` antes de a reserva
    sair, então o total é anotado quando ela é criada e quando é apagada, nunca no meio."""
    somas = ", ".join(
        f"o.confirmado_{d} + (SELECT coalesce(sum(r.estimativa_{d}), 0) FROM orcamento_reserva r"  # noqa: S608 — nomes de coluna fixos.
        f" WHERE r.workspace_id = o.workspace_id AND r.orcamento_id = o.orcamento_id),"
        f" o.limite_{d}"
        for d in DIMENSOES
    )
    colunas = ", ".join(f"total_{d}, limite_{d}" for d in DIMENSOES)
    arm.tx.execute(
        f"CREATE TABLE IF NOT EXISTS medicao_auditoria (orcamento_id, {colunas})"
    )
    for nome, momento, linha in (
        ("medicao_reserva", "INSERT", "NEW"),
        ("medicao_encerramento", "DELETE", "OLD"),
    ):
        arm.tx.execute(
            f"CREATE TRIGGER IF NOT EXISTS {nome} AFTER {momento} ON orcamento_reserva BEGIN "  # noqa: S608 — nomes fixos.
            f"INSERT INTO medicao_auditoria SELECT o.orcamento_id, {somas} FROM orcamento o "
            f"WHERE o.workspace_id = {linha}.workspace_id AND o.orcamento_id = {linha}.orcamento_id; END"
        )


def preparar(fase: Fase) -> None:
    """Cria a prospecção da fase, confirma o orçamento dela e informa os sites."""
    amostra = gerar(fase.semente, fase.por_perfil)
    quantos = 1 if fase.politica == "minima" else 2
    with dominios_ficticios(), ArmazenamentoSqlite.abrir(Path(fase.pasta)) as arm:
        _auditar(arm)
        _retirar_gatilho(arm, fase)
        _gravar_selecao(arm, amostra, fase.prospeccao)
        servico = _servico(arm, fase, Servidor(amostra))
        sugestao = servico.consultar(fase.prospeccao).sugestao
        servico.iniciar(
            fase.prospeccao,
            orcamento=OrcamentoDaInvestigacao(
                sugestao.acoes if fase.acoes is None else fase.acoes,
                sugestao.bytes if fase.bytes is None else fase.bytes,
                sugestao.tokens,
            ),
            sites=[
                SiteInformado(c.identidade, c.dominios[:quantos])
                for c in amostra.candidatos
            ],
        )


# ------------------------------------------------------------------ processo de trabalho
def _instrumentar(
    fase: Fase, indice: int, encontro: Any, amostras: list[Any], lidas: list[str]
) -> None:
    original = LeitorComCaptura.executar
    leituras = [0]

    def executar(leitor: LeitorComCaptura, acao: Any) -> Any:
        leituras[0] += 1
        if indice == 0 and leituras[0] == fase.morrer_na_leitura:
            os._exit(_MORTE)
        if fase.encontro_na_leitura and leituras[0] == 1:
            _esperar(encontro)
        lidas.append(f"{leitor._execucao} {acao.chave}")
        parede, cpu = time.perf_counter(), time.thread_time()
        try:
            return original(leitor, acao)
        finally:
            amostras.append((time.perf_counter() - parede, time.thread_time() - cpu))

    LeitorComCaptura.executar = executar  # type: ignore[method-assign]
    if fase.sem_reserva:
        conferir = OrcamentoSqlite._excedidas
        OrcamentoSqlite._excedidas = staticmethod(  # type: ignore[method-assign]
            lambda orcamento, _validas, estimativa: conferir(orcamento, [], estimativa)
        )


def _esperar(encontro: Any) -> None:
    """Espera os outros; quem não recebeu reserva não chega, e o prazo libera os demais."""
    with suppress(threading.BrokenBarrierError):
        encontro.wait(timeout=3)


def _disputar_tokens(
    fase: Fase, indice: int, largada: Any, encontro: Any, saida: Any
) -> None:
    """Só o livro de orçamento, com gasto de tokens sorteado: o app ainda não liga a análise."""
    _instrumentar(fase, indice, encontro, [], [])
    sorteio = random.Random(f"{fase.semente}-{indice}")  # noqa: S311 — reproduzível.
    estimativa = Dimensoes(acoes=1, tokens=fase.tokens_por_reserva)
    with ArmazenamentoSqlite.abrir(Path(fase.pasta)) as arm:
        livro = BudgetLedger(
            Dimensoes(acoes=1_000_000, tokens=fase.limite_de_tokens),
            armazenamento=OrcamentoSqlite(
                arm, workspace_id=WS, orcamento_id="tokens", relogio=_relogio
            ),
            dono=f"processo-{indice}",
            compartilhamento=Calibracao.ler().duravel.compartilhamento,
        )
        largada.wait(timeout=_PRAZO_S)
        limite = time.monotonic() + _PRAZO_S
        reservas = 0
        while time.monotonic() < limite:
            try:
                reserva = livro.reservar(estimativa)
            except AguardandoVez:
                time.sleep(0.005)
                continue
            except OrcamentoExcedido:
                break
            reservas += 1
            if fase.encontro_na_leitura and reservas == 1:
                _esperar(encontro)
            gasto = sorteio.randint(fase.tokens_por_reserva // 2, estimativa.tokens)
            livro.confirmar(reserva, Dimensoes(acoes=1, tokens=gasto))
        livro.encerrar()
        saida.put({"indice": indice, "reservas": reservas})


def disputar_tokens(fase: Fase) -> dict[str, Any]:
    """Os processos gastam tokens simulados do mesmo orçamento até ele recusar."""
    with ArmazenamentoSqlite.abrir(Path(fase.pasta)) as arm:
        _auditar(arm)
        _retirar_gatilho(arm, fase)
        OrcamentoSqlite(
            arm, workspace_id=WS, orcamento_id="tokens", relogio=_relogio
        ).abrir(
            {"acoes": 1_000_000, "ms": 0, "bytes": 0, "tokens": fase.limite_de_tokens}
        )
    resultados = rodar(fase)
    with ArmazenamentoSqlite.abrir(Path(fase.pasta)) as arm:
        return {
            **_saldo(arm, "tokens"),
            "reservas": sum(r["reservas"] for r in resultados if r),
        }


def disputa_perdida(erro: OrquestracaoInvalida, estado: str | None) -> bool:
    """A recusa de `_assumir()` a quem chegou depois de outro concluir ou pausar (#424).

    Só ela é contada em vez de reprovar a amostra: o tipo exato, levantado por `_assumir`,
    com a execução já fora dos estados de partida.
    """
    pilha = erro.__traceback__
    while pilha is not None and pilha.tb_next is not None:
        pilha = pilha.tb_next
    return (
        type(erro) is OrquestracaoInvalida
        and pilha is not None
        and pilha.tb_frame.f_code is OrquestradorDuravel._assumir.__code__
        and estado not in _ESTADOS_DE_PARTIDA
    )


def _executar_contando(servico: Any, arm: ArmazenamentoSqlite, run: str) -> int:
    """1 quando a execução foi uma disputa perdida; qualquer outro erro sobe."""
    try:
        servico.executar(run)
    except OrquestracaoInvalida as erro:
        linha = arm.execucao.obter_execucao(WS, run)
        if not disputa_perdida(erro, None if linha is None else linha["estado"]):
            raise
        return 1
    return 0


def _trabalhar(
    fase: Fase, indice: int, largada: Any, encontro: Any, saida: Any
) -> None:
    amostras: list[tuple[float, float]] = []
    execucoes: list[float] = []
    lidas: list[str] = []
    disputas = 0
    _instrumentar(fase, indice, encontro, amostras, lidas)
    with dominios_ficticios(), ArmazenamentoSqlite.abrir(Path(fase.pasta)) as arm:
        servidor = Servidor(gerar(fase.semente, fase.por_perfil), fase.latencia_s)
        servico = _servico(arm, fase, servidor)
        largada.wait(timeout=_PRAZO_S)
        inicio, cpu = time.monotonic(), time.process_time()
        limite = inicio + _PRAZO_S
        while True:
            try:
                run = servico.proxima()
            except BancoOcupado:
                raise SystemExit(OCUPADO) from None
            if run is None:
                break
            if time.monotonic() > limite:
                raise TimeoutError("a fase não terminou no prazo")
            comeco, antes = time.perf_counter(), len(amostras)
            try:
                disputas += _executar_contando(servico, arm, run)
            except BancoOcupado:
                raise SystemExit(OCUPADO) from None
            if len(amostras) > antes:
                execucoes.append(time.perf_counter() - comeco)
        saida.put(
            {
                "indice": indice,
                "inicio": inicio,
                "fim": time.monotonic(),
                "cpu_s": time.process_time() - cpu,
                "pico_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                "requisicoes": servidor.requisicoes,
                "acoes": amostras,
                "execucoes": execucoes,
                "lidas": lidas,
                "disputas_perdidas": disputas,
            }
        )


class ProcessoFalhou(RuntimeError):
    """Um processo terminou com código inesperado ou passou do prazo."""

    def __init__(self, codigos: Sequence[int | None]) -> None:
        super().__init__(f"processo falhou ou passou do prazo: {list(codigos)}")
        self.codigos = list(codigos)


def rodar(fase: Fase) -> list[dict[str, Any] | None]:
    """Os processos disputam a mesma prospecção. `None` no lugar de quem morreu de propósito."""
    contexto = multiprocessing.get_context("spawn")
    largada = contexto.Barrier(fase.workers)
    encontro = contexto.Barrier(fase.workers)
    saida = contexto.Queue()
    processos = [
        contexto.Process(
            target=_disputar_tokens if fase.tokens_por_reserva else _trabalhar,
            args=(fase, i, largada, encontro, saida),
            daemon=True,
        )
        for i in range(fase.workers)
    ]
    for processo in processos:
        processo.start()
    vivos = fase.workers - (fase.morrer_na_leitura is not None)
    try:
        resultados = _recolher(saida, processos, vivos)
        for processo in processos:
            processo.join(timeout=_PRAZO_S)
        codigos = [p.exitcode for p in processos]
    finally:
        for processo in processos:
            if processo.is_alive():
                processo.kill()
    esperados = [0] * fase.workers
    if fase.morrer_na_leitura is not None:
        esperados[0] = _MORTE
    if codigos != esperados:
        raise ProcessoFalhou(codigos)
    por_indice = {r["indice"]: r for r in resultados}
    return [por_indice.get(i) for i in range(fase.workers)]


def _recolher(
    saida: Any, processos: Sequence[Any], quantos: int
) -> list[dict[str, Any]]:
    resultados: list[dict[str, Any]] = []
    limite = time.monotonic() + _PRAZO_S
    while len(resultados) < quantos:
        if not saida.empty():
            resultados.append(saida.get())
            continue
        falhou = [p.exitcode for p in processos if p.exitcode not in (None, 0, _MORTE)]
        if falhou or time.monotonic() > limite:
            raise ProcessoFalhou(falhou)
        time.sleep(0.01)
    return resultados


# ------------------------------------------------------------------ leitura do banco
def _cnpjs(arestas: Sequence[Any], dominios: set[str]) -> set[str]:
    return {
        a["para_valor"]
        for a in arestas
        if a["relacao"] == "declara"
        and a["para_tipo"] == "cnpj"
        and a["de_valor"] in dominios
    }


def _veredito(declarados: set[str], certo: str) -> str:
    """A regra da meta do produto para candidato sem CNPJ: exatamente um CNPJ nos domínios."""
    if not declarados:
        return "sem_cnpj"
    if len(declarados) > 1:
        return "conflito"
    return "correto" if declarados == {certo} else "errado_aceito"


def _ganhos(itens: Sequence[Any], arestas: Sequence[Any], certo: str) -> list[Any]:
    """Para a k-ésima ação concluída do candidato: o veredito antes e depois dela."""
    dominios: set[str] = set()
    anterior = "sem_cnpj"
    passos = []
    for item in itens:
        if item["estado"] != "concluido":
            continue
        dominios.add(str(item["recurso"]).split(":", 1)[-1])
        atual = _veredito(_cnpjs(arestas, dominios), certo)
        passos.append((anterior, atual))
        anterior = atual
    return passos


def contar(fase: Fase) -> dict[str, Any]:
    """As contagens da prospecção da fase, lidas do banco."""
    amostra = gerar(fase.semente, fase.por_perfil)
    paradas: Counter[str] = Counter()
    vereditos: Counter[str] = Counter()
    por_nicho: dict[str, Counter[str]] = {}
    leituras: Counter[str] = Counter()
    por_ordem: list[Counter[str]] = []
    paginas = 0
    paradas_por_execucao: Counter[str] = Counter()
    repetidos = 0
    with dominios_ficticios(), ArmazenamentoSqlite.abrir(Path(fase.pasta)) as arm:
        servico = _servico(arm, fase, Servidor(amostra))
        lidas = servico.listar(fase.prospeccao, depois=None, limite=1000).itens
        por_identidade = {c.identidade: c for c in amostra.candidatos}
        for investigacao in lidas:
            candidato = por_identidade[investigacao.candidato.identidade]
            run = investigacao.investigation_run_id
            parada = investigacao.parada
            paradas[parada.codigo if parada else "sem_parada"] += 1
            arestas = arm.grafo.listar_arestas(WS, run)
            veredito = _veredito(
                _cnpjs(arestas, set(candidato.dominios)), candidato.cnpj
            )
            vereditos[veredito] += 1
            por_nicho.setdefault(candidato.nicho, Counter())[veredito] += 1
            itens = arm.execucao.listar_work_items(WS, run)
            concluidos = Counter(
                (i["acao"], i["recurso"]) for i in itens if i["estado"] == "concluido"
            )
            repetidos += sum(n - 1 for n in concluidos.values())
            encerramentos = 0
            for ordem, (antes, depois) in enumerate(
                _ganhos(itens, arestas, candidato.cnpj)
            ):
                if ordem == len(por_ordem):
                    por_ordem.append(Counter())
                por_ordem[ordem]["acoes"] += 1
                for nome in ("correto", "errado_aceito"):
                    por_ordem[ordem][nome] += (depois == nome) - (antes == nome)
            for evento in arm.execucao.listar_eventos(WS, "investigation_run", run):
                if evento["evento"] == "leitura_do_site":
                    leituras[evento["carga"]["codigo"]] += 1
                    paginas += evento["carga"]["paginas_lidas"]
                encerramentos += evento["evento"] == EVENTO_DE_PARADA
            paradas_por_execucao[str(encerramentos)] += 1
        saldo = _saldo(arm, "prospeccao:" + fase.prospeccao)
    return {
        "candidatos": len(lidas),
        **saldo,
        "paginas": paginas,
        "leituras": dict(sorted(leituras.items())),
        "paradas": dict(sorted(paradas.items())),
        "paradas_por_execucao": dict(sorted(paradas_por_execucao.items())),
        "acoes_concluidas_repetidas": repetidos,
        "vereditos": dict(sorted(vereditos.items())),
        "vereditos_por_nicho": {
            n: dict(sorted(c.items())) for n, c in sorted(por_nicho.items())
        },
        "por_ordem_da_acao": [dict(sorted(c.items())) for c in por_ordem],
    }


def _saldo(arm: ArmazenamentoSqlite, chave: str) -> dict[str, Any]:
    orcamento = um(
        arm.tx.execute(
            "SELECT * FROM orcamento WHERE workspace_id=? AND orcamento_id=?",
            (WS, chave),
        )
    )
    assert orcamento is not None  # noqa: S101 — a fase confirmou o orçamento.
    linhas = todos(
        arm.tx.execute("SELECT * FROM medicao_auditoria WHERE orcamento_id=?", (chave,))
    )
    violacoes = arm.tx.execute(
        "SELECT count(*) FROM orcamento_violacao WHERE workspace_id=? AND orcamento_id=?",
        (WS, chave),
    ).fetchone()[0]
    return {
        "limite": {d: orcamento[f"limite_{d}"] for d in DIMENSOES},
        "confirmado": {d: orcamento[f"confirmado_{d}"] for d in DIMENSOES},
        "pico_comprometido": {
            d: max((linha[f"total_{d}"] for linha in linhas), default=0)
            for d in DIMENSOES
        },
        "violacoes": violacoes,
    }


def cada_execucao_uma_vez(contagens: dict[str, Any]) -> bool:
    """Toda execução encerrou exatamente uma vez e nenhuma ação concluiu duas."""
    return (
        contagens["paradas_por_execucao"] == {"1": contagens["candidatos"]}
        and contagens["acoes_concluidas_repetidas"] == 0
    )


def teto_respeitado(contagens: dict[str, Any]) -> bool:
    limite = contagens["limite"]
    return contagens["violacoes"] == 0 and all(
        contagens[nome][d] <= limite[d]
        for nome in ("confirmado", "pico_comprometido")
        for d in DIMENSOES
    )
