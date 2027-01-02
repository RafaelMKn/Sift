"""cli.py — Linha de comando do Sift.

    raio-x coletar   entrada.csv saida/     # G1-G6 + coleta HTTP do site + 404 (sem LLM)
    raio-x verificar saida/                 # G19-G21 + verificação de evidência + liberação + análise
    raio-x analisar  saida/                 # só a análise (potencial, segmento e porte, fit) sobre saida/ já verificada
    raio-x rodar     entrada.csv saida/     # coletar e verificar (com análise) em sequência
    raio-x zona      site1 site2 site3 [--web] [--cnpj N] [--offline]
    raio-x db migrar                        # aplica as migrações (DATABASE_URL)
    raio-x db seed [--dados data/]          # kit, produtos, revisores e HIL (idempotente)
    raio-x db importar saida/ [--lote planilha_kit:urls_exemplo.csv]
    raio-x evidencias claim ID --saida saida/ [--prazo-dias N] [--workspace W]   # claim, situação, evidências e revisões (JSON)
    raio-x retencao-paginas --saida saida/ [--workspace W] [--simular]
    raio-x apagar-contato --saida saida/ [--workspace W] --alvo-tipo company|establishment --alvo-id ID
                          --autor NOME [--confirmar]       # apaga telefone e e-mail do alvo (app parado)
    raio-x desfazer-exclusao --saida saida/ [--workspace W] --alvo-tipo T --alvo-id ID --autor NOME
    raio-x backup saida/ destino/           # saida/ -> .tar.gz verificável (feche o app antes)
    raio-x restaurar arquivo.tar.gz saida/ [--substituir]
    raio-x web [--saida saida/] [--host 127.0.0.1] [--porta 8000] [--catalogo RAIZ] [--ler-sites]
                                                           # API + front (extra [web])
    raio-x catalogo importar --raiz R --rfb pasta/ --osm extrato.osm.pbf --versao-rfb V --versao-osm V
    raio-x catalogo reverter|situacao --raiz R
    raio-x catalogo consultar --raiz R [--uf UF] [--municipio COD] [--cnae C] [--tipo-negocio T]
                              [--situacao-cadastral S] [--limite N] [--apos CURSOR]

Também funciona como `python -m raio_x ...`.
O Fit usa o portfólio ativo da saída, lido uma vez no início da execução de análise.
"""

import argparse
import json
import os
import runpy
import sys
from threading import Event, Thread
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any, NoReturn, Self, cast

from raio_x.arquivos import (
    VersaoEsquemaInvalida,
    VersaoEsquemaNaoSuportada,
    conferir_resultado_gravavel,
    ler_json_resultado,
    motivo_versao_recusada,
)
from raio_x.empresas import ServicoEmpresas, validar_workspace
from raio_x.erros import ErroSift, ExclusaoIncompleta, ReferenciaInexistente
from raio_x.migracao_beta import WORKSPACE_BETA
from raio_x.observacoes import ServicoObservacoes
from raio_x.coleta import contar_erros_inesperados, texto_erros_inesperados
from raio_x.pipeline import analisar_pasta, coletar_csv, verificar_pasta
from raio_x.observabilidade import configurar_logging
from raio_x.portfolio import (
    VERSAO_ESQUEMA_PORTFOLIO,
    Portfolio,
    PortfolioVersaoInvalida,
    PortfolioVersaoNaoSuportada,
    par_da_ponte,
)
from raio_x.provedores_ia import (
    VERSAO_ESQUEMA_CONFIG_IA,
    ConfigIA,
    ConfigIACorrompida,
    ConfigIAVersaoNaoSuportada,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from raio_x.execucao.analise_passos import IA
    from datetime import datetime
    from raio_x.execucao.exclusao_contato import Relatorio
    from raio_x.execucao.proposta_icp import HistoricoComProposta
    from raio_x.web.confirmacoes import Confirmacoes
    from raio_x.db.sqlite import ArmazenamentoSqlite
    from raio_x.empresas import Alvo
    from raio_x.web.empresas_contatos import ContatosBloqueados
    from raio_x.web.empresas_dossie import AvaliacaoDoAlvo, PortasDoDossie
    from raio_x.web.empresas_leitura import BaseDeEmpresas
    from raio_x.listas.servico import (
        ContatosAtuais,
        ListasGravadas,
        OrdemDosLeads,
        Prospeccoes,
        Vigente,
    )
    from raio_x.web.estrategia import Estrategia
    from raio_x.web.exportacoes import ExportacoesDaWeb
    from raio_x.web.listas import Listas
    from raio_x.web.lojas_contatos import BloqueiosDasLojas
    from raio_x.web.prospeccoes import FabricaDeProspeccao
    from raio_x.web.tarefas import ExecucaoDuravel

# Arquivo de saída com versão de esquema mais nova que a suportada (#5).
_VERSAO_NAO_SUPORTADA = (
    VersaoEsquemaNaoSuportada,
    ConfigIAVersaoNaoSuportada,
    PortfolioVersaoNaoSuportada,
)
# Versão declarada que não é inteira, em `resultado.json` ou `portfolio.json`: a mensagem
# da exceção já cita só o nome do arquivo (#68).
_VERSAO_INVALIDA = (VersaoEsquemaInvalida, PortfolioVersaoInvalida)
# Recusas de entrada que a CLI mostra sem traceback: versão inválida ou não suportada e
# `config_ia.json` ilegível ou inválido (`ConfigIAVersaoNaoSuportada` é um caso dele).
_RECUSAS = (*_VERSAO_NAO_SUPORTADA, *_VERSAO_INVALIDA, ConfigIACorrompida)
# Arquivo e versão vigente de cada recusa de versão que não carrega o nome (#68).
_ARQUIVO_DA_RECUSA = {
    ConfigIAVersaoNaoSuportada: ("config_ia.json", VERSAO_ESQUEMA_CONFIG_IA),
    PortfolioVersaoNaoSuportada: ("portfolio.json", VERSAO_ESQUEMA_PORTFOLIO),
}


def _motivo_da_recusa(exc: BaseException) -> str:
    """Motivo mostrado na recusa: a versão recebida nunca entra (contrato da #68).

    A mensagem das exceções de versão repete o valor declarado no arquivo; a CLI mostra
    só o nome do arquivo e a versão vigente. As demais recusas têm mensagem fixa.
    """
    for tipo, (nome, suportada) in _ARQUIVO_DA_RECUSA.items():
        if isinstance(exc, tipo):
            return motivo_versao_recusada(exc, nome=nome, suportada=suportada)
    if isinstance(exc, VersaoEsquemaNaoSuportada):
        return motivo_versao_recusada(exc)
    return str(exc)


@dataclass(frozen=True)
class Persistencia:
    """Serviços de domínio já ligados ao armazenamento SQLite (#102). Feche ao terminar."""

    empresas: ServicoEmpresas
    observacoes: ServicoObservacoes
    _armazenamento: "ArmazenamentoSqlite"

    def fechar(self) -> None:
        self._armazenamento.fechar()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        valor: BaseException | None,
        rastro: TracebackType | None,
    ) -> None:
        self.fechar()


def ligar_persistencia(pasta: Path | str) -> Persistencia:
    """Raiz de composição: abre o adaptador SQLite e o injeta nos serviços de domínio.

    As camadas de cima só conhecem as portas (`empresas`, `observacoes`); o `db` é ligado aqui,
    por injeção, sem que `web` nem o domínio importem o adaptador (contrato do .importlinter).
    """
    from raio_x.db.sqlite import ArmazenamentoSqlite

    armazenamento = ArmazenamentoSqlite.abrir(pasta)
    return Persistencia(
        ServicoEmpresas(armazenamento.empresas),
        ServicoObservacoes(armazenamento.observacoes),
        armazenamento,
    )


def ligar_prospeccao(
    pasta_do_banco: Path | str,
    raiz_do_catalogo: Path | str,
    workspace_id: str = "beta",
) -> "FabricaDeProspeccao":
    """Raiz de composição da ProspectingRun (#154): uma porta nova por pedido, no mesmo Workspace.

    A conexão do SQLite é de uma thread só e o FastAPI roda cada rota numa thread do pool; por isso
    a `web` recebe esta fábrica, não um serviço já aberto. O banco e o catálogo são abertos aqui, e a
    `web` nunca os importa (contratos `web-sem-db` e `web-sem-catalogo` do .importlinter). O catálogo
    é aberto só quando a descoberta precisa dele: sem versão publicada, a recusa é `fonte_indisponivel`.
    """
    from contextlib import contextmanager

    from raio_x.catalogo import abrir as abrir_catalogo
    from raio_x.db.sqlite import ArmazenamentoSqlite
    from raio_x.discovery import AdaptadorCatalogo, Descobridor, ResolvedorDeEmpresas
    from raio_x.execucao.prospeccao import ServicoProspeccao

    @contextmanager
    def porta():
        armazenamento = ArmazenamentoSqlite.abrir(pasta_do_banco)

        @contextmanager
        def descobridor():
            with abrir_catalogo(raiz_do_catalogo) as versao:
                yield Descobridor(
                    [AdaptadorCatalogo(versao)],
                    ResolvedorDeEmpresas(armazenamento.empresas, workspace_id),
                )

        try:
            yield ServicoProspeccao(
                workspace_id=workspace_id,
                execucao=armazenamento.execucao,
                prospeccao=armazenamento.prospeccao,
                fabrica=descobridor,
            )
        finally:
            armazenamento.fechar()

    return porta


def _coletar(entrada, saida):
    # Antes do buscador: uma falha dele não esconde a recusa de versão (#5).
    conferir_resultado_gravavel(Path(saida) / "resultado.json")
    from raio_x.site.conector import BuscadorSite  # HTTP, sem navegador (#171)

    with BuscadorSite() as buscador:
        return coletar_csv(entrada, saida, buscador)


def _zona(args):
    sys.argv = ["raio_x.zona_abertura", *args]
    runpy.run_module("raio_x.zona_abertura", run_name="__main__")
    return 0


DADOS_PADRAO = Path(__file__).resolve().parents[2] / "data"


BACKUP_DB_PADRAO = Path.home() / ".sift" / "backups"


def _migrar(conn, url, a) -> int:
    """Forward-only: confere checksums, faz pg_dump se o banco já existia e só então migra."""
    from raio_x.db import migracoes

    try:
        if (
            migracoes.pendentes(conn)
            and migracoes.banco_inicializado(conn)
            and not a.sem_backup
        ):
            dump = migracoes.fazer_dump(url, a.backup_dir)
            print("Backup do banco:", dump)
        aplicadas = migracoes.migrar(conn)
        print("Migrações aplicadas:", aplicadas or "nenhuma pendente")
    except migracoes.BackupIndisponivel as exc:
        print(
            f"{exc} Instale o cliente PostgreSQL ou, assumindo o risco, use --sem-backup.",
            file=sys.stderr,
        )
        return 2
    except (migracoes.MigracaoAlterada, migracoes.BackupFalhou) as exc:
        print(f"Migração recusada: {exc}", file=sys.stderr)
        return 1
    return 0


def _conferir_importacao(saida) -> int | None:
    """Lê `resultado.json` antes de conectar: arquivo recusado não chega ao banco.

    Devolve `None` quando o arquivo é legível (versão vigente ou legado sem envelope) e
    o código de saída da recusa (1) quando não é, com o motivo no stderr, sem traceback.
    """
    try:
        ler_json_resultado(Path(saida) / "resultado.json")
    except FileNotFoundError:
        print("Execução recusada: resultado.json não encontrado.", file=sys.stderr)
        return 1
    except (json.JSONDecodeError, UnicodeDecodeError):
        print("Execução recusada: resultado.json: JSON inválido.", file=sys.stderr)
        return 1
    except ValueError as exc:  # inclui VersaoEsquemaNaoSuportada
        print(f"Execução recusada: {_motivo_da_recusa(exc)}", file=sys.stderr)
        return 1
    return None


def _db(a) -> int:
    if a.acao == "importar":
        recusa = _conferir_importacao(a.saida)
        if recusa is not None:
            return recusa
    url = os.environ.get("DATABASE_URL")
    if not url:
        print(
            "Defina DATABASE_URL (veja .env.example e db/docker-compose.yml).",
            file=sys.stderr,
        )
        return 2
    import psycopg
    from raio_x.db import importar, seed

    with psycopg.connect(url, autocommit=True) as conn:
        if a.acao == "migrar":
            return _migrar(conn, url, a)
        elif a.acao == "seed":
            d = Path(a.dados)
            print(
                "Kit:",
                seed.seed_kit(conn, d / "urls_exemplo.csv"),
                "| produtos:",
                seed.seed_produtos(conn, d / "portfolio_padrao.csv"),
                "| revisores:",
                seed.seed_revisores(conn, d / "revisores.csv"),
                "| HIL:",
                seed.seed_hil(
                    conn, d / "aprovacoes_hitl.csv", d / "evidencias_hitl.csv"
                ),
            )
        else:
            tipo, _, descricao = a.lote.partition(":")
            print(
                "Registros importados:",
                importar.importar_pasta(conn, a.saida, lote=(tipo, descricao)),
            )
    return 0


def _backup(a) -> int:
    from raio_x import db

    try:
        arquivo = db.criar_backup(a.saida, a.destino)
    except db.ErroBackup as exc:
        print(f"Backup recusado: {exc}", file=sys.stderr)
        return 1
    print("Backup criado:", arquivo)
    return 0


def _restaurar(a) -> int:
    from raio_x import db

    try:
        saida = db.restaurar_backup(a.arquivo, a.saida, substituir=a.substituir)
    except db.ErroBackup as exc:
        print(f"Restauração recusada: {exc}", file=sys.stderr)
        return 1
    print("Restaurado em:", saida)
    return 0


def _dias(texto: str) -> int:
    """Inteiro de dias; a recusa não repete o valor recebido."""
    try:
        return int(texto)
    except ValueError:
        raise argparse.ArgumentTypeError(
            "precisa ser um número inteiro de dias"
        ) from None


def _sem_escrita(_politica: str) -> bool:
    raise ErroSift("Este comando só lê: não registra Evidence.")


def _evidencias_do_claim(
    servico, ws: str, claim_id: str, prazo_dias: int | None
) -> dict:
    """O Claim, a situação, as evidências e as revisões, só do Workspace (JSON-serializável)."""
    from datetime import timedelta

    if prazo_dias is None:
        from raio_x.frescor import PoliticaFrescor

        politica = PoliticaFrescor.ler()
        situacao = servico.situacao_por_politica(ws, claim_id, politica=politica)
        prazo = situacao.prazo
        validade = {
            "prazo_dias": prazo.dias if prazo else None,
            "regra": prazo.regra if prazo else None,
            "versao": politica.versao,
            "politica": situacao.politica,
            "vence_em": situacao.vence_em.isoformat() if situacao.vence_em else None,
        }
    else:
        situacao = servico.situacao(ws, claim_id, prazo=timedelta(days=prazo_dias))
        validade = {"prazo_dias": prazo_dias}
    claim = situacao.claim
    return {
        "workspace_id": ws,
        "claim": {
            "claim_id": claim.claim_id,
            "alvo": {"tipo": claim.alvo.tipo, "id": claim.alvo.id},
            "campo": claim.campo,
            "valor": claim.valor,
            "dimensao": claim.dimensao.value,
            "natureza": claim.natureza.value,
            "criado_em": claim.criado_em,
        },
        "situacao": {
            "estado": situacao.estado.value,
            "valor_vigente": situacao.valor_vigente,
            **validade,
        },
        # Fonte restrita: `trecho` e `valor_evidenciado` são `null`; ficam a referência e o hash.
        "evidencias": [
            {
                "evidence_id": e.evidencia.evidence_id,
                "snapshot_id": e.evidencia.snapshot_id,
                "observation_id": e.evidencia.observation_id,
                "url_origem": e.evidencia.url_origem,
                "coletada_em": e.evidencia.coletada_em,
                "tipo": e.evidencia.tipo.value,
                "restrita": e.evidencia.restrita,
                "trecho": e.evidencia.trecho,
                "trecho_sha256": e.evidencia.trecho_sha256,
                "relevancia": e.ref.relevancia.value,
                "metodo": e.ref.metodo.value,
                "valor_evidenciado": e.ref.valor_evidenciado,
                "valor_sha256": e.ref.valor_sha256,
            }
            for e in situacao.evidencias
        ],
        "historico": [
            {
                "versao": v.versao,
                "valor": v.valor,
                "revisor": v.revisor,
                "motivo": v.motivo,
                "em": v.em,
            }
            for v in servico.historico(ws, claim_id)
        ],
    }


def _evidencias(a) -> int:
    """`raio-x evidencias claim ID`: consulta o banco transacional existente."""
    from datetime import UTC, date, datetime

    from raio_x.db.sqlite import (
        consultar_evidencias_sem_tocar,
        pasta_do_banco,
    )
    from raio_x.evidencias import ServicoEvidencias
    from raio_x.frescor import FrescorRecusado

    try:
        maximo = (date.max - datetime.now(UTC).date()).days
        if a.prazo_dias is not None and not 1 <= a.prazo_dias <= maximo:
            raise ValueError(
                f"O prazo precisa estar no intervalo de 1 a {maximo} dias."
            )
        with consultar_evidencias_sem_tocar(pasta_do_banco(a.saida)) as (
            evidencias,
            observacoes,
        ):
            servico = ServicoEvidencias(
                evidencias,
                observacoes,
                fonte_restrita=_sem_escrita,
            )
            saida = _evidencias_do_claim(servico, a.workspace, a.claim_id, a.prazo_dias)
    except FrescorRecusado as exc:
        print(f"Leitura recusada: {exc.codigo} — {exc}", file=sys.stderr)
        return 1
    except ReferenciaInexistente:
        print("Leitura recusada: o Claim não existe neste Workspace.", file=sys.stderr)
        return 1
    except (ErroSift, ValueError) as exc:
        print(f"Leitura recusada: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(saida, ensure_ascii=False, indent=2))
    return 0


def ligar_execucao_web(saida: Path | str) -> "ExecucaoDuravel":
    """Raiz de composição das tarefas da web (#148): o armazenamento SQLite da saída, por injeção.

    A `web` não importa o `db` (contrato do .importlinter): recebe só esta ligação, que abre uma
    conexão a cada uso e a fecha em seguida, porque a conexão do SQLite não passa de uma thread
    para outra. O Workspace é o do Beta, o mesmo da migração dos JSON. Abre uma vez já aqui, para
    que um banco ilegível ou de versão mais nova falhe antes do servidor subir.
    """
    from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
    from raio_x.migracao_beta import WORKSPACE_BETA
    from raio_x.web.tarefas import ExecucaoDuravel

    pasta = pasta_do_banco(Path(saida).resolve())

    @contextmanager
    def abrir() -> Iterator[Any]:
        with ArmazenamentoSqlite.abrir(pasta) as armazenamento:
            yield armazenamento.execucao

    with abrir():
        pass
    return ExecucaoDuravel(WORKSPACE_BETA, abrir)


def ligar_empresas(
    saida: Path | str,
    workspace_id: str = WORKSPACE_BETA,
    *,
    fonte_restrita: Callable[[str], bool] | None = None,
) -> "BaseDeEmpresas":
    """Raiz de composição da base de empresas (#322): um leitor novo por pedido, no Workspace do servidor.

    Mesma razão de `ligar_execucao_web`: a `web` não importa o `db`, e a conexão do SQLite não passa de
    uma thread para outra.
    """
    from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
    from raio_x.db.sqlite_empresas import EmpresasSqlite
    from raio_x.execucao.analise import fonte_restrita_por_politica
    from raio_x.web.empresas_dossie import BaseDoDossie
    from raio_x.web.empresas_leitura import BaseDeEmpresas

    raiz = Path(saida).resolve()
    pasta = pasta_do_banco(raiz)
    restrita = fonte_restrita or fonte_restrita_por_politica

    @contextmanager
    def abrir() -> Iterator[Any]:
        with ArmazenamentoSqlite.abrir(pasta) as armazenamento:
            yield EmpresasSqlite(armazenamento, restrita)

    @contextmanager
    def abrir_dossie() -> Iterator[Any]:
        with ArmazenamentoSqlite.abrir(pasta) as armazenamento:
            yield armazenamento

    # A edição do briefing fica desligada até a prova de eliminação do texto livre (#328).
    dossie = BaseDoDossie(
        abrir_dossie,
        lambda: Portfolio(raiz).listar(True),
        restrita,
        avaliar=_avaliacao_do_dossie(raiz, workspace_id, restrita),
        bloqueados=_bloqueados_da_empresa(abrir_dossie),
        investigacoes=_investigacoes_do_dossie(),
    )
    return BaseDeEmpresas(
        workspace_id, abrir, dossie, _regras_das_empresas(abrir_dossie)
    )


class _SoDaEmpresa:
    """O armazenamento do pedido sem as leituras do Workspace inteiro (#431).

    A qualificação lê as análises vigentes, para saber se a oferta mudou, e o ranking da oferta.
    O dossiê recebe só as vigentes dos alvos abertos e nenhum ranking, que ele não mostra.
    """

    def __init__(self, armazenamento: Any, alvos: "list[Alvo]", ofertas: list[str]):
        self._armazenamento = armazenamento
        self.oportunidades = _VigentesDosAlvos(
            armazenamento.oportunidades, alvos, ofertas
        )
        self.rankings = _SemRanking(armazenamento.rankings)

    def __getattr__(self, nome: str) -> Any:
        return getattr(self._armazenamento, nome)


class _VigentesDosAlvos:
    def __init__(self, porta: Any, alvos: "list[Alvo]", ofertas: list[str]):
        self._porta = porta
        self._alvos = alvos
        self._ofertas = ofertas

    def __getattr__(self, nome: str) -> Any:
        return getattr(self._porta, nome)

    def listar_vigentes(self, workspace_id: str) -> list[dict[str, Any]]:
        saida = []
        for alvo in self._alvos:
            for oferta_id in self._ofertas:
                ids = self._porta.listar_analises(
                    workspace_id, alvo.tipo, alvo.id, oferta_id
                )
                if ids:
                    linhas = self._porta.obter_analise(workspace_id, ids[-1])
                    saida.append(linhas["oportunidade"][0])
        return saida


class _SemRanking:
    def __init__(self, porta: Any):
        self._porta = porta

    def __getattr__(self, nome: str) -> Any:
        return getattr(self._porta, nome)

    def listar_rankings(self, workspace_id: str, oferta_id: str) -> list[str]:
        return []


def _avaliacao_do_dossie(
    saida: Path, workspace_id: str, restrita: Callable[[str], bool]
) -> "Callable[[PortasDoDossie, str, list[Alvo], datetime], list[AvaliacaoDoAlvo]]":
    """Os gates vigentes e o tipo de negócio gravado de cada alvo (#431). Não grava."""
    from raio_x.db.sqlite_analise import AnaliseSqlite
    from raio_x.execucao.analise_modelo import Passo
    from raio_x.execucao.qualificacao import ServicoQualificacao
    from raio_x.web.empresas_dossie import AvaliacaoDoAlvo

    def avaliar(
        armazenamento: "PortasDoDossie",
        ws: str,
        alvos: "list[Alvo]",
        agora: "datetime",
    ) -> "list[AvaliacaoDoAlvo]":
        arm = cast("ArmazenamentoSqlite", armazenamento)
        ofertas = _ofertas_do_portfolio(saida, workspace_id)()
        servico = ServicoQualificacao(
            cast(
                "ArmazenamentoSqlite",
                _SoDaEmpresa(arm, alvos, [o.oferta_id for o in ofertas]),
            ),
            ws,
            ofertas=lambda: ofertas,
            fonte_restrita=restrita,
            agora=lambda: agora,
        )
        preparacoes = AnaliseSqlite(arm, ws)
        lidas = []
        for alvo in alvos:
            preparada = preparacoes.ultima_preparacao(
                Passo.PREPARAR, alvo.tipo, alvo.id
            )
            if preparada is not None:
                conteudo = preparada[3]["conteudo"]
                dominios = preparacoes.dominios_dos_snapshots(
                    conteudo.get("snapshot_ids") or []
                )
                lidas.append(
                    AvaliacaoDoAlvo(
                        alvo,
                        servico.leitura(alvo),
                        conteudo.get("tipo_negocio"),
                        tuple(dominios),
                    )
                )
        return lidas

    return avaliar


def _investigacoes_do_dossie() -> (
    "Callable[[PortasDoDossie, str, str, list[str]], tuple[int, list[dict[str, Any]]]]"
):
    """As investigações da empresa, no armazenamento aberto do pedido (#511)."""
    from raio_x.db.sqlite_dossie_investigacoes import investigacoes_da_empresa
    from raio_x.execucao.investigacao_modelo import id_da_atualizacao

    def investigacoes(
        armazenamento: "PortasDoDossie",
        ws: str,
        company_id: str,
        snapshot_ids: list[str],
    ) -> tuple[int, list[dict[str, Any]]]:
        return investigacoes_da_empresa(
            cast("ArmazenamentoSqlite", armazenamento),
            ws,
            company_id,
            snapshot_ids,
            id_da_atualizacao=id_da_atualizacao,
        )

    return investigacoes


def _listas_dos_nomes(armazenamento: Any) -> "ListasGravadas":
    """A leitura de bloqueios e domínios da regra de contato bloqueado; não lê qualificação."""
    from raio_x.exportar import Exportacoes
    from raio_x.listas.servico import ListasGravadas

    return ListasGravadas(
        armazenamento.listas.para_bloqueio(Exportacoes.de_plataforma),
        vigente=_sem_qualificacao,
    )


def _regras_das_empresas(
    abrir: Callable[[], Any],
) -> "Callable[[str, Sequence[str]], Mapping[str, ContatosBloqueados]]":
    """A regra de contato bloqueado das empresas da listagem, num pedido só (#529)."""
    from raio_x.web.empresas_leitura import regras_de_contato

    def regras(
        ws: str, empresas: "Sequence[str]"
    ) -> "Mapping[str, ContatosBloqueados]":
        with abrir() as armazenamento:
            return regras_de_contato(_listas_dos_nomes(armazenamento), ws, empresas)

    return regras


def _bloqueados_da_empresa(
    abrir: Callable[[], Any],
) -> "Callable[[str, str], ContatosBloqueados | None]":
    """Os bloqueios ativos e os domínios que valem para a empresa aberta (#431)."""
    from raio_x.web.empresas_leitura import regras_de_contato

    def bloqueados(ws: str, company_id: str) -> "ContatosBloqueados | None":
        with abrir() as armazenamento:
            listas = _listas_dos_nomes(armazenamento)
            regras = regras_de_contato(listas, ws, [company_id])
            if (
                not regras
                or armazenamento.empresas.ler_empresa(ws, company_id, ()) is None
            ):
                return None
            return regras[company_id]

    return bloqueados


def _bloqueados_das_lojas(
    pasta: Path, workspace_id: str
) -> "Callable[[], BloqueiosDasLojas | None]":
    """Os bloqueios ativos e a ligação entre site, empresa e unidade da base (#530)."""
    from raio_x.db.sqlite import ArmazenamentoSqlite
    from raio_x.exportar import Exportacoes
    from raio_x.listas.servico import ListasGravadas
    from raio_x.web.lojas_contatos import BloqueiosDasLojas

    def bloqueados() -> "BloqueiosDasLojas | None":
        with ArmazenamentoSqlite.abrir(pasta) as armazenamento:
            listas = ListasGravadas(armazenamento.listas, vigente=_sem_qualificacao)
            ativos = tuple(
                g.bloqueio
                for g in listas.historico_de_bloqueios(workspace_id)
                if g.bloqueio.ativo
            )
            if not ativos:
                return None
            base = armazenamento.empresas.ler_base(workspace_id, ())
            dominios = armazenamento.empresas.dominios_para_bloqueio(
                workspace_id,
                [c["company_id"] for c in base["companies"]],
                Exportacoes.de_plataforma,
            )
            unidades = {
                u["establishment_id"]: u["company_id"] for u in base["unidades"]
            }
            return BloqueiosDasLojas(workspace_id, ativos, dominios, unidades)

    return bloqueados


def ligar_estrategia(
    saida: Path | str, workspace_id: str = WORKSPACE_BETA
) -> "Estrategia":
    """Raiz de composição da estratégia (#329): uma conexão por uso, no Workspace do servidor."""
    from datetime import UTC, datetime

    from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
    from raio_x.web.estrategia import Estrategia, completar_previa

    pasta = pasta_do_banco(Path(saida).resolve())

    @contextmanager
    def abrir() -> Iterator[Any]:
        with ArmazenamentoSqlite.abrir(pasta) as armazenamento:
            yield armazenamento

    def previa(armazenamento, **rascunho):
        from raio_x.execucao.analise import fonte_restrita_por_politica
        from raio_x.execucao.qualificacao import ServicoQualificacao

        ofertas = _ofertas_do_portfolio(Path(saida), workspace_id)
        servico = ServicoQualificacao(
            armazenamento,
            workspace_id,
            ofertas=ofertas,
            fonte_restrita=fonte_restrita_por_politica,
        )
        return completar_previa(
            armazenamento,
            workspace_id,
            servico.previa_de_rascunho(**rascunho),
            ofertas=ofertas(),
            agora=datetime.now(UTC),
            nomes=_listas_dos_nomes(armazenamento),
        )

    return Estrategia(workspace_id, abrir, previa=previa)


def _ofertas_do_portfolio(saida: Path, workspace_id: str):
    """As ofertas do Portfólio, na forma que a análise e a qualificação leem."""
    from raio_x.oportunidades import OfertaAnalisada

    def ofertas():
        return [
            OfertaAnalisada(
                workspace_id,
                o["id"],
                o["nome"],
                o["categoria"],
                o["descricao"],
                versao_matriz=o["versao_matriz"],
                **par_da_ponte(o["criterios"]),
            )
            for o in Portfolio(saida).listar()
        ]

    return ofertas


def _raiz_do_catalogo(a) -> str | None:
    """A raiz do catálogo que liga a prospecção: `--catalogo` vence `SIFT_CATALOGO_RAIZ`."""
    return a.catalogo or os.environ.get("SIFT_CATALOGO_RAIZ") or None


def _ia_da_analise(saida: Path) -> "IA | None":
    """A IA da análise e da proposta de cliente ideal; `None` se não há como usá-la."""
    from raio_x.analise import cliente_anthropic
    from raio_x.execucao.analise_passos import IA
    from raio_x.provedores_ia import executar_estruturado

    ajustes = ConfigIA(saida)
    config = ajustes.ler()
    if config["provedor_ativo"] != "anthropic":
        return None  # só a Anthropic tem teto de tokens
    if not ajustes.status_ia()["configurado"]:
        return None
    modelo = config["modelos"]["anthropic"]["analise"]
    return IA("anthropic", modelo, cliente_anthropic(), executar_estruturado)


def _analise_de(saida: Path, catalogo: str | None, workspace_id: str):
    """O que a análise durável precisa da composição: ofertas, cadastro e IA (#414)."""
    from raio_x.execucao.analise import ServicoAnalise, fonte_restrita_por_politica

    ofertas = _ofertas_do_portfolio(saida, workspace_id)

    @contextmanager
    def cadastro():
        from raio_x.catalogo import abrir as abrir_catalogo
        from raio_x.execucao.cadastro import leitura_do_catalogo

        if catalogo is None:
            yield lambda _cnpj: None
            return
        try:
            versao = abrir_catalogo(catalogo)
        except ErroSift as erro:
            falha = erro

            def indisponivel(_cnpj):
                raise falha  # o passo falha; sem catálogo não é "não encontrado"

            yield indisponivel
            return
        with versao:
            yield leitura_do_catalogo(versao)

    def montar(arm):
        return ServicoAnalise(
            arm,
            workspace_id,
            ofertas=ofertas,
            fonte_restrita=fonte_restrita_por_politica,
            ler_cadastro=cadastro,
            ia=partial(_ia_da_analise, saida),
        )

    return montar


def ligar_investigacao(
    saida: Path | str,
    workspace_id: str = WORKSPACE_BETA,
    *,
    transporte=None,
    catalogo: str | None = None,
):
    """Uma conexão por uso. Sem `transporte`, nenhuma investigação é lida."""
    from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
    from raio_x.db.sqlite_posse import PosseSqlite
    from raio_x.execucao.investigacao import (
        TRANSPORTES_PERMITIDOS,
        ServicoInvestigacao,
    )
    from raio_x.web.investigacoes import FabricaDeInvestigacao

    if transporte is not None and type(transporte) not in TRANSPORTES_PERMITIDOS:
        raise ValueError("Transporte de investigação não permitido.")
    pasta = pasta_do_banco(Path(saida).resolve())
    analise = _analise_de(Path(saida), catalogo, workspace_id)

    def com_teto():
        return ConfigIA(Path(saida)).ler()["provedor_ativo"] == "anthropic"

    @contextmanager
    def abrir():
        with ArmazenamentoSqlite.abrir(pasta) as arm:
            yield ServicoInvestigacao(
                arm,
                workspace_id,
                transporte=transporte,
                ia_com_limite=com_teto,
                analise=analise(arm),
            )

    def posse_de(porta, ws):
        return PosseSqlite(porta._c, workspace_id=ws)

    return FabricaDeInvestigacao(abrir, posse_de, transporte is not None)


def _ler_sites(a) -> bool:
    """`--ler-sites` ou `SIFT_LER_SITES=1`; outro valor da variável recusa a subida (#447)."""
    valor = os.environ.get("SIFT_LER_SITES")
    if valor not in (None, "1"):
        raise ErroSift(
            "SIFT_LER_SITES aceita só o valor 1. "
            "Apague a variável para deixar a leitura de sites desligada."
        )
    return valor == "1" or getattr(a, "ler_sites", False)


def _transporte_de_leitura(a):
    if not _ler_sites(a):
        return None
    from raio_x.execucao.investigacao import TransporteReal

    return TransporteReal()


def _avisar_fila_de_leitura(saida) -> None:
    """Só a contagem: nem domínio nem empresa."""
    with ligar_investigacao(saida).abrir() as porta:
        n = porta.a_ler()
    print(
        "Leitura de sites ligada. "
        f"Investigações confirmadas na fila que serão lidas: {n}.",
        flush=True,
    )


def _sem_qualificacao(*_args: object) -> NoReturn:
    raise RuntimeError("A qualificação não está ligada nesta instância.")


def ligar_listas(
    saida: Path | str,
    workspace_id: str = WORKSPACE_BETA,
    qualificacao: "Callable[[Any], tuple[Vigente, ContatosAtuais | None]] | None" = None,
    ordem: "Callable[[Any], OrdemDosLeads] | None" = None,
    prospeccoes: "Callable[[Any], Prospeccoes] | None" = None,
) -> "Listas":
    """Raiz de composição das listas (#451): uma conexão por uso, no Workspace do servidor.

    `qualificacao` recebe o armazenamento aberto e devolve a qualificação vigente e os contatos
    atuais; sem contatos, as listas os leem do próprio banco, a mesma regra da pesquisa. `ordem`
    dá a posição de cada alvo no ranking. O `web` informa os dois (`_qualificacao_das_listas`).
    """
    from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
    from raio_x.exportar import Exportacoes
    from raio_x.listas.servico import ListasGravadas
    from raio_x.web.lojas_contatos import ListasDaWeb

    pasta = pasta_do_banco(Path(saida).resolve())

    @contextmanager
    def abrir() -> Iterator[ListasGravadas]:
        with ArmazenamentoSqlite.abrir(pasta) as armazenamento:
            vigente, contatos = (
                (_sem_qualificacao, None)
                if qualificacao is None
                else qualificacao(armazenamento)
            )
            yield ListasGravadas(
                armazenamento.listas.para_bloqueio(Exportacoes.de_plataforma),
                vigente=vigente,
                contatos=contatos,
                ordem=None if ordem is None else ordem(armazenamento),
                prospeccoes=None if prospeccoes is None else prospeccoes(armazenamento),
            )

    return ListasDaWeb(
        workspace_id,
        abrir,
        qualificada=qualificacao is not None,
        bloqueios_das_lojas=_bloqueados_das_lojas(pasta, workspace_id),
    )


def ligar_exportacoes(
    saida: Path | str,
    workspace_id: str = WORKSPACE_BETA,
    *,
    agora: "Callable[[], datetime] | None" = None,
) -> "ExportacoesDaWeb":
    """Raiz de composição das exportações (#504): uma conexão por uso.

    A qualificação é a mesma dos acionáveis, com `stale` e bloqueio conferidos no instante e com a
    leitura em lote da #471: cada avaliação lê de uma vez o que os alvos pedidos consultam (#509).
    """
    from collections.abc import Sequence
    from dataclasses import fields
    from datetime import UTC, datetime

    from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
    from raio_x.db.sqlite_em_lote import ArmazenamentoEmLote
    from raio_x.empresas import Alvo
    from raio_x.evidencias import ServicoEvidencias
    from raio_x.execucao.analise import fonte_restrita_por_politica
    from raio_x.execucao.qualificacao import ServicoQualificacao
    from raio_x.exportar import Exportacoes, Unidade, colocacoes_do_ranking
    from raio_x.frescor import PoliticaFrescor
    from raio_x.listas.servico import ListasGravadas
    from raio_x.oportunidades import ServicoOportunidades
    from raio_x.qualificacao import (
        MotivoDeStale,
        Qualification,
        StaleQualification,
    )
    from raio_x.ranking.servico import HistoricoDeRankings
    from raio_x.web.exportacoes import ExportacoesDaWeb

    pasta = pasta_do_banco(Path(saida).resolve())
    frescor = PoliticaFrescor.ler()
    relogio = agora or (lambda: datetime.now(UTC))

    @contextmanager
    def abrir() -> Iterator[Exportacoes]:
        with ArmazenamentoSqlite.abrir(pasta) as arm:
            # Lidos uma vez por pedido, como nos acionáveis.
            ofertas = _ofertas_do_portfolio(Path(saida), workspace_id)()
            # Os bloqueios saem sempre do banco: a geração os relê antes de gravar.
            listas = ListasGravadas(
                arm.listas.para_bloqueio(Exportacoes.de_plataforma),
                vigente=_sem_qualificacao,
            )

            def montar(
                lido: Any,
                alvos: Sequence[Alvo] = (),
                em_lote: Callable[[Sequence[Unidade]], Exportacoes] | None = None,
            ) -> Exportacoes:
                """A exportação sobre `lido`; com `alvos`, o que eles consultam já vem lido."""
                qualificacao = ServicoQualificacao(
                    lido,
                    workspace_id,
                    ofertas=lambda: ofertas,
                    fonte_restrita=fonte_restrita_por_politica,
                    agora=relogio,
                )
                if alvos:
                    qualificacao = qualificacao.em_lote(alvos)
                lidos: list[Any] = []
                evidencias = ServicoEvidencias(
                    lido.evidencias,
                    lido.observacoes,
                    fonte_restrita=fonte_restrita_por_politica,
                    agora=relogio,
                )

                def vigente(ws, alvo, oferta):
                    # A regra dos acionáveis, na transação da própria exportação: a avaliação
                    # só lê, sem tomar a trava de escrita.
                    if not lidos:
                        lidos.append(qualificacao._bloqueios())
                    lida = qualificacao._situacao(alvo, oferta, lidos[0])
                    if lida is None:
                        return None
                    gravada = lida.qualificacao
                    if lida.estado is gravada.estado:
                        return gravada
                    # O que se vê agora não é o que foi qualificado: não sai como acionável.
                    # Contato e Lead bloqueados a exportação já recusa antes, por conta própria.
                    return StaleQualification(
                        **{
                            f.name: getattr(gravada, f.name)
                            for f in fields(Qualification)
                        },
                        motivos_de_stale=(MotivoDeStale.REFERENCIA_MUDOU,),
                    )

                return Exportacoes(
                    arm.exportacoes,
                    empresas=arm.empresas,
                    evidencias=evidencias,
                    frescor=frescor,
                    fonte_restrita=fonte_restrita_por_politica,
                    vigente=vigente,
                    analise=ServicoOportunidades(
                        lido.oportunidades, evidencias
                    ).vigente,
                    bloqueios=lambda ws: [
                        g.bloqueio for g in listas.historico_de_bloqueios(ws)
                    ],
                    colocacoes=colocacoes_do_ranking(
                        HistoricoDeRankings(lido.rankings, agora=relogio)
                    ),
                    agora=relogio,
                    em_lote=em_lote,
                )

            def em_lote(unidades: Sequence[Unidade]) -> Exportacoes:
                lido = ArmazenamentoEmLote(arm, workspace_id)
                return montar(lido, [u.alvo for u in unidades])

            yield montar(arm, em_lote=em_lote)

    return ExportacoesDaWeb(ligar_listas(saida, workspace_id), abrir)


def ligar_confirmacoes(
    saida: Path | str, workspace_id: str = WORKSPACE_BETA
) -> "Confirmacoes":
    """Raiz de composição das confirmações de site (#372): uma conexão por uso."""
    from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
    from raio_x.execucao.analise import fonte_restrita_por_politica
    from raio_x.execucao.confirmacao_de_site import ServicoDeConfirmacao
    from raio_x.execucao.qualificacao import ServicoQualificacao
    from raio_x.web.confirmacoes import Confirmacoes

    pasta = pasta_do_banco(Path(saida).resolve())

    @contextmanager
    def abrir() -> Iterator[ServicoDeConfirmacao]:
        with ArmazenamentoSqlite.abrir(pasta) as arm:
            qualificacao = ServicoQualificacao(
                arm,
                workspace_id,
                ofertas=lambda: (),
                fonte_restrita=fonte_restrita_por_politica,
            )
            yield ServicoDeConfirmacao(
                arm,
                workspace_id,
                site_lido=qualificacao.site_lido,
                fonte_restrita=fonte_restrita_por_politica,
            )

    return Confirmacoes(abrir)


def ligar_historico(
    saida: Path | str,
    workspace_id: str = WORKSPACE_BETA,
    *,
    catalogo: str | None = None,
) -> "HistoricoComProposta":
    """Raiz de composição do histórico de ganhos e perdidos (#543, #544): uma conexão por uso."""
    from raio_x.catalogo import abrir as abrir_catalogo
    from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
    from raio_x.execucao.proposta_icp import HistoricoComProposta
    from raio_x.exportar import Exportacoes

    raiz = Path(saida).resolve()
    pasta = pasta_do_banco(raiz)

    def ia_configurada() -> bool:
        # A mesma regra da análise: só a Anthropic tem teto de tokens.
        status = ConfigIA(raiz).status_ia()
        return status["provedor_ativo"] == "anthropic" and status["configurado"]

    return HistoricoComProposta(
        workspace_id=workspace_id,
        ia=partial(_ia_da_analise, raiz),
        abrir=lambda: ArmazenamentoSqlite.abrir(pasta),
        de_plataforma=Exportacoes.de_plataforma,
        ofertas=_ofertas_do_portfolio(raiz, workspace_id),
        catalogo=None if catalogo is None else lambda: abrir_catalogo(catalogo),
        ia_configurada=ia_configurada,
    )


def _qualificacao_das_listas(
    saida: Path | str,
    workspace_id: str = WORKSPACE_BETA,
    *,
    agora: "Callable[[], datetime] | None" = None,
) -> dict[str, Any]:
    """O que liga os acionáveis (#481): a qualificação vigente e a ordem do ranking."""
    from datetime import UTC, datetime

    from raio_x.execucao.analise import fonte_restrita_por_politica
    from raio_x.execucao.qualificacao import ServicoQualificacao
    from raio_x.ranking.servico import HistoricoDeRankings

    relogio = {} if agora is None else {"agora": agora}

    def qualificacao(arm):
        # Lido uma vez por pedido: oferta que mudou vence a oportunidade.
        ofertas = _ofertas_do_portfolio(Path(saida), workspace_id)()
        servico = ServicoQualificacao(
            arm,
            workspace_id,
            ofertas=lambda: ofertas,
            fonte_restrita=fonte_restrita_por_politica,
            **relogio,
        )
        # Os bloqueios são lidos uma vez por pedido, como `ServicoQualificacao.acionaveis` faz;
        # este armazenamento dura um pedido.
        lidos: list[Any] = []
        lote = [servico]

        def vigente(_ws, alvo, oferta):
            with arm.execucao.leitura():
                if not lidos:
                    lidos.append(servico._bloqueios())
                return lote[0]._situacao(alvo, oferta, lidos[0])

        def adiantar(_ws, alvos, _oferta):
            with arm.execucao.leitura():
                lote[0] = servico.em_lote(alvos)

        vigente.adiantar = adiantar  # type: ignore[attr-defined]
        return vigente, None

    class Ordem:
        def __init__(self, arm) -> None:
            self.lendo = arm.execucao.leitura
            self._rankings = HistoricoDeRankings(
                arm.rankings, agora=agora or (lambda: datetime.now(UTC))
            )

        def posicoes(self, ws, oferta_id, vigentes):
            ranking = self._rankings.vigente(ws, oferta_id)
            if ranking is None:
                return {}
            # Posição de uma qualificação que já não é a vigente não vale.
            return {
                c.unidade.alvo: c.posicao
                for c in ranking.resultado.ordem
                if (lida := vigentes.get(c.unidade.alvo)) is not None
                and ranking.qualificacoes.get(c.unidade.alvo)
                == lida.qualificacao.qualification_id
            }

    class Congeladas:
        def __init__(self, arm) -> None:
            self.transacao = arm.execucao.transacao
            self._arm = arm

        def ler(self, ws, prospecting_run_id, oferta_id):
            relogio = agora or (lambda: datetime.now(UTC))
            lida = _prospeccao_congelada(
                self._arm, ws, prospecting_run_id, oferta_id, relogio
            )
            return _com_a_requalificacao(
                lida, self._arm, saida, ws, prospecting_run_id, relogio
            )

    return {"qualificacao": qualificacao, "ordem": Ordem, "prospeccoes": Congeladas}


def _prospeccao_congelada(arm, ws, p, oferta_id, agora):
    """A prospecção vista pela lista (#481). Só lê; `None` se ela não existe.

    Concluída é: seleção feita e nenhuma investigação, análise ou requalificação aberta.
    """
    from raio_x.db.sqlite_analise import AnaliseSqlite
    from raio_x.execucao.analise import _plano_de
    from raio_x.execucao.analise_modelo import Passo
    from raio_x.execucao.modelo import ESTADOS_TERMINAIS
    from raio_x.listas.servico import ProspeccaoCongelada
    from raio_x.qualificacao.servico import HistoricoDeQualificacoes

    prospeccao = arm.prospeccao.obter_prospeccao(ws, p)
    if prospeccao is None:
        return None
    db = AnaliseSqlite(arm, ws)
    historico = HistoricoDeQualificacoes(
        arm.qualificacoes, lambda _ws, r: r, agora=agora
    )
    selecionados = {
        str(x["investigation_run_id"])
        for x in arm.prospeccao.listar_selecionados(ws, p)
    }
    abertas = not selecionados.isdisjoint(db.investigacoes_sem_analise(Passo.PREPARAR))
    antes_de = None
    while not abertas:
        pagina = arm.execucao.listar_execucoes(
            ws, tipo_origem="prospeccao", antes_de=antes_de
        )
        if not pagina:
            break
        abertas = any(
            x["prospecting_run_id"] == p and x["estado"] not in ESTADOS_TERMINAIS
            for x in pagina
        )
        antes_de = (pagina[-1]["criada_em"], pagina[-1]["investigation_run_id"])

    alvos = tuple(
        dict.fromkeys(
            q.alvo
            for q in historico.vigentes_da_prospeccao(ws, p)
            if q.oferta_id == oferta_id
        )
    )
    # O alvo de cada análise, lido como a requalificação o lê.
    analisados: set[Any] = set()
    com_alvo: set[str] = set()
    for analise in db.analises_da_prospeccao(p, Passo.PREPARAR):
        if analise["resultado_parcial"] is None:
            continue
        conteudo = json.loads(analise["resultado_parcial"])["conteudo"]
        alvo = _plano_de(conteudo).resolucao.alvo
        if alvo is not None:
            analisados.add(alvo)
            com_alvo.add(str(analise["escopo"]))
    return ProspeccaoCongelada(
        concluida=prospeccao["estado"] == "selecionada" and not abertas,
        alvos=alvos,
        sem_qualificacao=len(analisados - set(alvos)) + len(selecionados - com_alvo),
    )


def _com_a_requalificacao(lida, arm, saida, ws, p, agora):
    """A prospecção só está concluída sem requalificação por criar (#499). Só lê.

    Falta uma quando o contexto ou uma oferta mudou, ou quando a nova tentativa ainda vem.
    """
    from raio_x.db.sqlite_analise import AnaliseSqlite
    from raio_x.execucao.analise import requalificacao_devida
    from raio_x.execucao.analise_modelo import Passo
    from raio_x.qualificacao.servico import HistoricoDeQualificacoes

    if lida is None or not lida.concluida:
        return lida
    historico = HistoricoDeQualificacoes(
        arm.qualificacoes, lambda _ws, r: r, agora=agora
    )
    if historico.icp_ativo(ws) is None:
        return lida
    if p not in AnaliseSqlite(arm, ws).prospeccoes_analisadas(Passo.PREPARAR):
        return lida
    ofertas = _ofertas_do_portfolio(Path(saida), ws)()
    if requalificacao_devida(arm, ws, p, ofertas) is None:
        return lida
    return replace(lida, concluida=False)


def _app_da_web(a, execucao):
    """O app que o servidor entrega; com catálogo configurado, a API de prospecção vem ligada."""
    from raio_x.web.app import criar_app

    raiz = _raiz_do_catalogo(a)
    empresas = ligar_empresas(a.saida)
    investigacao = ligar_investigacao(
        a.saida, catalogo=raiz, transporte=_transporte_de_leitura(a)
    )
    if raiz is None:
        return criar_app(
            a.saida,
            host=a.host,
            execucao=execucao,
            empresas=empresas,
            estrategia=ligar_estrategia(a.saida),
            listas=ligar_listas(a.saida, **_qualificacao_das_listas(a.saida)),
            exportacoes=ligar_exportacoes(a.saida),
            confirmacoes=ligar_confirmacoes(a.saida),
            historico_icp=ligar_historico(a.saida),
            investigacao=investigacao,
        )
    from raio_x.db.sqlite import pasta_do_banco

    return criar_app(
        a.saida,
        host=a.host,
        prospeccao=ligar_prospeccao(pasta_do_banco(a.saida), raiz),
        investigacao=investigacao,
        execucao=execucao,
        empresas=empresas,
        estrategia=ligar_estrategia(a.saida),
        listas=ligar_listas(a.saida, **_qualificacao_das_listas(a.saida)),
        exportacoes=ligar_exportacoes(a.saida),
        confirmacoes=ligar_confirmacoes(a.saida),
        historico_icp=ligar_historico(a.saida, catalogo=raiz),
    )


def _reter_paginas(saida: Path | str, ws: str, *, simular: bool) -> int:
    from raio_x.db.backup_sqlite import localizar
    from raio_x.db.sqlite import pasta_do_banco
    from raio_x.db.sqlite_observacoes import simular_retencao

    validar_workspace(ws)
    pasta = Path(saida).resolve()
    bancos = localizar(pasta)
    if not bancos:
        raise ErroSift("Banco ausente na saída.")
    if simular:
        return simular_retencao(pasta / bancos[0], pasta / bancos[1], ws)
    with ligar_persistencia(pasta_do_banco(pasta)) as p:
        return p.observacoes.expirar_paginas(ws, simular=False)


def _retencao(a: argparse.Namespace) -> int:
    try:
        n = _reter_paginas(a.saida, a.workspace, simular=a.simular)
    except ErroSift as exc:
        print(f"Retenção recusada: {exc}", file=sys.stderr)
        return 1
    print(f"elegiveis={n} removidos={0 if a.simular else n}")
    return 0


def _retencao_diaria(saida, esperar) -> None:
    while not esperar(24 * 60 * 60):
        try:
            _reter_paginas(saida, WORKSPACE_BETA, simular=False)
        except (ErroSift, OSError):
            print(
                "Falha na retenção diária de páginas. Confira o banco.", file=sys.stderr
            )


def _web(a) -> int:
    import uvicorn

    try:
        ler = _ler_sites(a)
        execucao = ligar_execucao_web(a.saida)
        _reter_paginas(a.saida, WORKSPACE_BETA, simular=False)
    except ErroSift as exc:
        print(f"Servidor recusado: {exc}", file=sys.stderr)
        return 1
    app = _app_da_web(a, execucao)
    if ler:
        _avisar_fila_de_leitura(a.saida)
    print(
        f"Sift em http://{a.host}:{a.porta}  (saída: {Path(a.saida).resolve()})",
        flush=True,
    )
    parar = Event()
    rotina = Thread(
        target=_retencao_diaria, args=(a.saida, parar.wait), name="retencao-paginas"
    )
    rotina.start()
    try:
        uvicorn.run(app, host=a.host, port=a.porta, log_level="warning")
    finally:
        parar.set()
        rotina.join()
    return 0


def _resumo_coleta(registros) -> bool:
    """Resume a coleta; falso quando todos os sites acessados falharam por erro inesperado."""
    print("Coleta:", dict(Counter(r["status_coleta"] for r in registros)))
    falhas, acessados = contar_erros_inesperados(registros)
    if falhas:
        print(texto_erros_inesperados(falhas, acessados))
    return not falhas or falhas < acessados


def _resumo_verificacao(resultados):
    print(
        "Chamam a IA:",
        sum(r["liberacao"]["chamar_ia"] for r in resultados),
        "| HIL:",
        sum(r["hil"] for r in resultados),
        "| total:",
        len(resultados),
    )
    _resumo_analise(resultados)


def _resumo_analise(resultados):
    analises = [r["analise"] for r in resultados if r.get("analise")]
    if analises:
        print(
            "Análise: com nota:",
            sum(a.get("erro") is None for a in analises),
            "| com erro:",
            sum(a.get("erro") is not None for a in analises),
        )


# Exclusão de contato (#477): `main` os atende antes do parse geral.
_COMANDOS_DE_EXCLUSAO = {
    "apagar-contato": "apaga telefones e e-mails de um alvo (sem --confirmar, só conta)",
    "desfazer-exclusao": "libera leitura nova do alvo; não recupera o que foi apagado",
}


class _ParserSemEco(argparse.ArgumentParser):
    """O erro padrão do argparse repete o valor recebido, que pode ser um contato."""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(2, "Exclusão recusada: argumentos inválidos.\n")


def _argumentos_da_exclusao(comando: str, args: list[str]) -> argparse.Namespace:
    p = _ParserSemEco(
        prog=f"sift {comando}",
        description=_COMANDOS_DE_EXCLUSAO[comando],
        allow_abbrev=False,
    )
    p.add_argument("--saida", required=True, help="pasta de saída com o banco")
    p.add_argument(
        "--workspace", default=WORKSPACE_BETA, help="Workspace (padrão: o do Beta)"
    )
    p.add_argument("--alvo-tipo", required=True, help="company ou establishment")
    p.add_argument("--alvo-id", required=True, help="identificador do alvo")
    p.add_argument("--autor", required=True, help="quem pede; fica no registro")
    if comando == "apagar-contato":
        p.add_argument(
            "--confirmar", action="store_true", help="apaga (com a aplicação parada)"
        )
    return p.parse_args(args)


def _imprimir_exclusao(r: "Relatorio") -> None:
    """Só contagens, alvos e caminhos relativos: nunca o contato."""
    if r.retomada:
        print(
            "Uma exclusão incompleta deste alvo foi terminada agora;"
            " as contagens são só do que ainda faltava."
        )
    print(
        f"registros={r.registros} sem_alvo={r.sem_alvo} paginas={r.paginas}"
        f" outros_alvos={len(r.outros_alvos)} bloqueios={r.bloqueios}"
    )
    for alvo in r.outros_alvos:
        print(f"outro alvo com o mesmo contato: {alvo.tipo} {alvo.id}")
    for alvo in r.incompletas:
        print(f"exclusão incompleta: {alvo.tipo} {alvo.id}")
    if r.incompletas:
        print("Para terminar, repita com --confirmar no alvo listado.")
    for arquivo in r.arquivos:
        print(f"arquivo com o contato, não apagado: {arquivo}")
    for nome in r.nao_lidos:
        print(f"não lido, confira à mão: {nome}")
    if r.bloqueios:
        print("O bloqueio desse contato continua valendo e guarda o valor.")
    if r.sem_bloqueio and not r.confirmado:
        print(
            "Há contato do alvo sem bloqueio ativo: bloqueie antes de confirmar,"
            " porque depois o valor não está mais no Sift."
        )
    sys.stdout.flush()  # a lista sai antes da primeira troca, mesmo num log


def _exclusao(comando: str, args: list[str]) -> int:
    from raio_x.empresas import Alvo
    from raio_x.execucao import exclusao_contato

    a = _argumentos_da_exclusao(comando, args)
    saida, alvo = Path(a.saida), Alvo(a.alvo_tipo, a.alvo_id)
    try:
        if comando == "desfazer-exclusao":
            exclusao_contato.desfazer_exclusao(saida, a.workspace, alvo, autor=a.autor)
            print("Exclusão desfeita: o alvo aceita leitura nova. O apagado não volta.")
            return 0
        relatorio = exclusao_contato.apagar_contato(
            saida,
            a.workspace,
            alvo,
            autor=a.autor,
            confirmar=a.confirmar,
            mostrar=_imprimir_exclusao,
        )
    except ExclusaoIncompleta as exc:
        print(f"Exclusão incompleta: {exc}", file=sys.stderr)
        return 1
    except ErroSift as exc:
        print(f"Exclusão recusada: {exc}", file=sys.stderr)
        return 1
    if relatorio.impedimento:  # com --confirmar, o comando já recusou
        print(f"Simulação: nada mudou. {relatorio.impedimento}")
    elif relatorio.ja_excluido:
        print("O alvo já está excluído: nada mudou.")
    elif relatorio.confirmado:
        print("Exclusão concluída.")
    else:
        print("Simulação: nada mudou. Para apagar, repita com --confirmar.")
    return 0


# Comandos que recebem o Namespace inteiro (os demais seguem em `main`).
_COMANDOS_DIRETOS = {
    "db": _db,
    "web": _web,
    "retencao-paginas": _retencao,
    "backup": _backup,
    "restaurar": _restaurar,
    "evidencias": _evidencias,
}


def _console_em_utf8() -> None:
    for fluxo in (sys.stdout, sys.stderr):  # console do Windows não é UTF-8 por padrão
        if hasattr(fluxo, "reconfigure"):
            fluxo.reconfigure(encoding="utf-8")


def main(argv=None) -> int:
    from dotenv import load_dotenv

    load_dotenv()
    configurar_logging()  # JSON em stderr; nível por SIFT_LOG_NIVEL (padrão INFO)
    _console_em_utf8()
    argumentos = sys.argv[1:] if argv is None else list(argv)
    if argumentos[:1] == ["catalogo"]:
        # Antes do argparse: ele repetiria no erro o valor recebido (contrato da #115).
        from raio_x.catalogo.comandos import executar

        return executar(argumentos[1:])
    if argumentos and argumentos[0] in _COMANDOS_DE_EXCLUSAO:
        # Também antes do argparse, pelo mesmo motivo (#477).
        return _exclusao(argumentos[0], argumentos[1:])

    p = argparse.ArgumentParser(
        description="Sift: coleta, guardrails e verificação de evidência"
    )
    sub = p.add_subparsers(dest="comando", required=True)
    c = sub.add_parser("coletar", help="G1-G6 + coleta HTTP do site (sem LLM)")
    c.add_argument("entrada")
    c.add_argument("saida")
    ajuda_saida = "pasta de resultados e do portfólio ativo da saída"
    v = sub.add_parser("verificar", help="G19-G21 + verificação + liberação + análise")
    v.add_argument("saida", help=ajuda_saida)
    an = sub.add_parser(
        "analisar",
        help="potencial, segmento, porte e fit por produto sobre saida/ já verificada",
    )
    an.add_argument("saida", help=ajuda_saida)
    r = sub.add_parser("rodar", help="coletar, verificar e analisar em sequência")
    r.add_argument("entrada")
    r.add_argument("saida", help=ajuda_saida)
    z = sub.add_parser("zona", help="zona de abertura ao vivo (até 3 sites)")
    z.add_argument("args", nargs=argparse.REMAINDER)
    d = sub.add_parser("db", help="banco Postgres (ADR 0003)")
    dsub = d.add_subparsers(dest="acao", required=True)
    dm = dsub.add_parser("migrar", help="aplica as migrações pendentes (com backup)")
    dm.add_argument(
        "--backup-dir",
        default=str(BACKUP_DB_PADRAO),
        help="onde guardar o pg_dump feito antes de migrar um banco existente",
    )
    dm.add_argument(
        "--sem-backup",
        action="store_true",
        help="migra sem pg_dump (por sua conta e risco)",
    )
    ds = dsub.add_parser("seed", help="kit, produtos, revisores e HIL")
    ds.add_argument("--dados", default=str(DADOS_PADRAO))
    di = dsub.add_parser("importar", help="importa saida/resultado.json")
    di.add_argument("saida")
    di.add_argument(
        "--lote",
        default="planilha_kit:urls_exemplo.csv",
        help="tipo:descrição",
    )
    bk = sub.add_parser("backup", help="copia saida/ para um .tar.gz verificável")
    bk.add_argument("saida")
    bk.add_argument("destino", help="pasta (nome automático) ou caminho .tar.gz")
    rs = sub.add_parser("restaurar", help="restaura saida/ a partir de um backup")
    rs.add_argument("arquivo")
    rs.add_argument("saida")
    rs.add_argument(
        "--substituir",
        action="store_true",
        help="se saida/ não estiver vazia, guarda a atual como saida.anterior-<data>",
    )
    ev = sub.add_parser(
        "evidencias", help="claims e evidências persistidos (só leitura)"
    )
    evsub = ev.add_subparsers(dest="acao", required=True)
    evc = evsub.add_parser(
        "claim", help="o Claim, a situação, as evidências e o histórico de revisões"
    )
    evc.add_argument("claim_id")
    evc.add_argument("--saida", required=True, help="pasta de saída com o banco")
    evc.add_argument(
        "--prazo-dias",
        type=_dias,
        help="prazo único em dias (padrão: política por campo e fonte)",
    )
    evc.add_argument(
        "--workspace", default=WORKSPACE_BETA, help="Workspace (padrão: o do Beta)"
    )
    cg = sub.add_parser(
        "catalogo", help="catálogo regional: importar, reverter, situacao, consultar"
    )
    cg.add_argument("args", nargs=argparse.REMAINDER)  # `main` o atende antes do parse
    rp = sub.add_parser(
        "retencao-paginas", help="Remove páginas após 90 dias da última coleta"
    )
    rp.add_argument("--saida", required=True, help="pasta de saída com o banco")
    rp.add_argument("--workspace", default=WORKSPACE_BETA)
    rp.add_argument("--simular", action="store_true", help="só conta, sem apagar")
    # Só para o `--help`: `main` atende os dois antes do parse.
    sub.add_parser("apagar-contato", help=_COMANDOS_DE_EXCLUSAO["apagar-contato"])
    sub.add_parser("desfazer-exclusao", help=_COMANDOS_DE_EXCLUSAO["desfazer-exclusao"])
    w = sub.add_parser("web", help="API e front do Sift")
    w.add_argument("--saida", default="saida")
    w.add_argument("--host", default="127.0.0.1")
    w.add_argument("--porta", type=int, default=8000)
    w.add_argument(
        "--catalogo",
        default=None,
        metavar="RAIZ",
        help="raiz do catálogo regional que a prospecção (/api/prospeccoes) lê; "
        "sem ela a variável SIFT_CATALOGO_RAIZ; sem nenhuma, a API responde 503",
    )
    w.add_argument(
        "--ler-sites",
        action="store_true",
        help="liga a leitura dos sites na investigação (desligada por padrão); "
        "o mesmo que SIFT_LER_SITES=1",
    )

    a = p.parse_args(argv)
    if a.comando == "zona":
        return _zona(a.args)
    if a.comando in _COMANDOS_DIRETOS:
        return _COMANDOS_DIRETOS[a.comando](a)
    try:
        if a.comando == "rodar":
            # Antes da coleta: configuração recusada não pode vir depois da rede (#68).
            ConfigIA(Path(a.saida)).ler()
        if a.comando in ("coletar", "rodar") and not _resumo_coleta(
            _coletar(a.entrada, a.saida)
        ):
            return 1  # sem verificação: os arquivos da coleta ficam gravados
        if a.comando in ("verificar", "rodar"):
            _resumo_verificacao(verificar_pasta(a.saida))
        if a.comando == "analisar":
            _resumo_analise(analisar_pasta(a.saida))
    except _RECUSAS as exc:
        print(f"Execução recusada: {_motivo_da_recusa(exc)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
