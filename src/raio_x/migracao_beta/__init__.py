"""Migração dos JSON e Lotes do Beta para o banco (#104, passos 1 a 4 de `docs/engenharia/migracao-beta.md`).

Três entradas públicas, todas sobre uma pasta `saida/`:

- `dry_run(saida)`: lê e conta o que a migração criaria. Não escreve nada.
- `migrar(saida, backup=...)`: faz o backup (`.tar.gz`), carrega o banco numa transação só (tudo ou
  nada) e confere as contagens. Reexecutar não cria linha nova, e Company com os contatos apagados a
  pedido (#477) não recebe nada. Os JSON e o markdown de origem não são alterados.
- `reverter(saida, backup)`: devolve a pasta ao estado do backup (o estado migrado fica guardado
  ao lado, em `<saida>.anterior-...`).

Esta etapa não troca a fonte das rotas: elas continuam lendo os JSON.
"""

from dataclasses import dataclass
from pathlib import Path

from raio_x.db import criar_backup, restaurar_backup
from raio_x.db.sqlite import (
    ArmazenamentoSqlite,
    consultar_migracao_sem_tocar,
    pasta_do_banco,
)
from raio_x.empresas import ServicoEmpresas
from raio_x.erros import BancoOcupado, ErroPersistencia
from raio_x.migracao_beta.carga import (
    POLITICA_FONTE,
    MigracaoFalhou,
    carregar,
    conferir_sem_divergencia,
)
from raio_x.migracao_beta.leitura import (
    WORKSPACE_BETA,
    Inventario,
    MigracaoRecusada,
    inventariar,
)
from raio_x.migracao_beta.relatorio import RelatorioMigracao, planejar
from raio_x.observacoes import ServicoObservacoes

__all__ = [
    "POLITICA_FONTE",
    "WORKSPACE_BETA",
    "MigracaoFalhou",
    "MigracaoRecusada",
    "RelatorioMigracao",
    "ResultadoMigracao",
    "dry_run",
    "migrar",
    "reverter",
]

SUFIXO_BACKUP = ".tar.gz"


@dataclass(frozen=True)
class ResultadoMigracao:
    plano: RelatorioMigracao  # o que o dry-run previu
    criados: dict[str, int]  # linhas novas nesta execução
    existentes: dict[str, int]  # linhas que já estavam no banco
    no_banco: dict[
        str, int
    ]  # contagens lidas do banco, na transação, antes da confirmação
    backup: Path


def dry_run(saida: Path | str) -> RelatorioMigracao:
    """Conta o que seria migrado. Não cria arquivo, pasta, banco nem portfólio."""
    return planejar(inventariar(saida))


def _validar_backup(saida: Path, backup: Path) -> Path:
    destino = Path(backup).absolute()
    if not destino.name.endswith(SUFIXO_BACKUP):
        raise MigracaoRecusada(
            f"O backup precisa ser um arquivo terminado em {SUFIXO_BACKUP}."
        )
    if destino.exists():
        raise MigracaoRecusada("O arquivo de backup já existe; ele não é sobrescrito.")
    if destino.resolve().is_relative_to(saida.resolve()):
        raise MigracaoRecusada("O backup não pode ficar dentro da pasta de saída.")
    return destino


def _recusar_divergencia_antes_do_efeito(pasta: Path, inventario: Inventario) -> None:
    """Se um item já migrado mudou na origem, recusa agora: sem backup e sem tocar o banco."""
    try:
        with consultar_migracao_sem_tocar(pasta_do_banco(pasta)) as porta:
            if porta is not None:
                conferir_sem_divergencia(inventario, WORKSPACE_BETA, porta)
    except BancoOcupado as erro:
        raise MigracaoRecusada(
            "O banco que já existe em saida/banco estava em uso durante a conferência prévia "
            "(mudou enquanto era lido); nada foi feito. Tente de novo quando nenhum outro "
            "processo estiver gravando nele."
        ) from erro
    except ErroPersistencia as erro:
        raise MigracaoRecusada(
            "O banco que já existe em saida/banco não pôde ser lido; nada foi feito."
        ) from erro


def _conferir_carga(
    plano: RelatorioMigracao, criados: dict[str, int], existentes: dict[str, int]
) -> None:
    visto = {k: criados[k] + existentes[k] for k in plano.contagens}
    if visto != plano.contagens:
        raise MigracaoFalhou("A carga não bateu com o dry-run.")


def migrar(saida: Path | str, *, backup: Path | str) -> ResultadoMigracao:
    """Faz o backup, carrega o banco numa transação só e confere as contagens contra o dry-run.

    Recusa (`MigracaoRecusada`) antes de qualquer efeito (sem backup e sem tocar o banco) se a
    entrada ou o backup são inválidos ou se um item já migrado mudou na origem; essa conferência
    prévia vê também os commits que estiverem só no WAL. A carga e as conferências que decidem o
    sucesso (divergência, contagens contra o dry-run e as contagens de `no_banco`) rodam dentro da
    transação, antes da confirmação: se algo falha até aí (`MigracaoFalhou`,
    `carga_confirmada=False`), nenhuma linha dela fica no banco, nem conteúdo de Snapshot. Depois
    da confirmação só resta fechar o armazenamento; uma falha aí também levanta `MigracaoFalhou`,
    mas com `carga_confirmada=True` e uma mensagem que diz que a carga ficou gravada. O backup
    continua sendo a recuperação da pasta inteira (`reverter`).
    """
    pasta = Path(saida)
    inventario: Inventario = inventariar(pasta)
    plano = planejar(inventario)
    destino = _validar_backup(pasta, Path(backup))
    _recusar_divergencia_antes_do_efeito(pasta, inventario)
    criar_backup(pasta, destino)
    confirmada = False
    try:
        with ArmazenamentoSqlite.abrir(pasta_do_banco(pasta)) as armazenamento:
            porta = armazenamento.migracao
            with armazenamento.transacao_unica():
                conferir_sem_divergencia(inventario, WORKSPACE_BETA, porta)
                apagados = armazenamento.evidencias.listar_alvos_apagados(
                    WORKSPACE_BETA
                )
                contagem = carregar(
                    inventario,
                    workspace_id=WORKSPACE_BETA,
                    porta=porta,
                    empresas=ServicoEmpresas(armazenamento.empresas),
                    observacoes=ServicoObservacoes(armazenamento.observacoes),
                    excluidas=frozenset(i for tipo, i in apagados if tipo == "company"),
                    paginas_apagadas=armazenamento.observacoes.listar_paginas_apagadas(
                        WORKSPACE_BETA
                    ),
                )
                criados, existentes = (
                    contagem.criados_por_chave(),
                    contagem.existentes_por_chave(),
                )
                _conferir_carga(plano, criados, existentes)
                no_banco = porta.contagens_da_migracao(WORKSPACE_BETA, POLITICA_FONTE)
            confirmada = True
    except MigracaoRecusada:
        raise
    except Exception as erro:
        if confirmada:
            raise MigracaoFalhou(
                "A carga foi confirmada no banco: as linhas dela estão gravadas, e a falha veio "
                "depois, ao encerrar. Rodar migrar de novo não duplica nada. "
                f"O backup de antes dela está em {destino}. "
                "Para devolver a pasta inteira ao estado anterior, chame reverter(saida, backup).",
                carga_confirmada=True,
            ) from erro
        raise MigracaoFalhou(
            "A migração parou e a carga foi desfeita: nenhuma linha dela ficou no banco. "
            f"O backup de antes dela está em {destino}. "
            "Para devolver a pasta inteira ao estado anterior, chame reverter(saida, backup)."
        ) from erro
    return ResultadoMigracao(plano, criados, existentes, no_banco, destino)


def reverter(saida: Path | str, backup: Path | str) -> Path:
    """Devolve `saida` ao estado do backup. O estado atual fica em `<saida>.anterior-...`."""
    return restaurar_backup(backup, saida, substituir=True)
