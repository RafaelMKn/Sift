"""Publicação atômica, reversão e poda do catálogo em Parquet.

Uma publicação grava tudo numa pasta de staging, confere, move a pasta inteira para
`versoes/<sequência>-<hash da entrada>/` e só então troca o ponteiro `ATUAL` com
`os.replace`. Tudo isso acontece sob `fcntl.flock`, e o estado (ponteiro, versões,
mesma entrada já publicada) é lido de novo depois de pegar a trava.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import duckdb

from raio_x.catalogo import armazenamento, consulta, disco
from raio_x.catalogo.armazenamento import (
    ARQUIVO_LICENCAS,
    ARQUIVO_MANIFESTO,
    PASTA_STAGING,
    PASTA_VERSOES,
    trava_publicacao,
)
from raio_x.catalogo.erros import (
    ParametroInvalido,
    PublicacaoFalhou,
    ReversaoImpossivel,
    SemVersaoAtual,
    VersaoIncompleta,
)
from raio_x.catalogo.modelo import (
    COLUNAS_ESTABELECIMENTO,
    COLUNAS_PONTO_OSM,
    TABELA_ESTABELECIMENTO,
    TABELA_PONTO_OSM,
    TABELAS,
    VERSAO_ESQUEMA,
    FonteTabela,
)
from raio_x.catalogo.validacao import Coleta, normalizar_em_fluxo, validar_fonte

ETAPAS = ("staging", "gravacao", "manifesto", "promocao", "ponteiro")
CAMPOS_FONTE = ("fonte", "versao_fonte", "licenca", "atribuicao")
COLUNAS = {
    TABELA_ESTABELECIMENTO: COLUNAS_ESTABELECIMENTO,
    TABELA_PONTO_OSM: COLUNAS_PONTO_OSM,
}
ORDEM = {TABELA_ESTABELECIMENTO: "cnpj", TABELA_PONTO_OSM: "tipo_objeto, osm_id"}
# Código do problema e campo do registro repetido, por tabela.
REPETIDO = {
    TABELA_ESTABELECIMENTO: ("cnpj_repetido", "cnpj"),
    TABELA_PONTO_OSM: ("ponto_repetido", "osm_id"),
}
# Teto de memória do DuckDB ao gravar os Parquet (#184): o que não cabe vai para o disco,
# na pasta de staging. Sem teto, o DuckDB usa até 80% da memória do servidor.
MEMORIA_DUCKDB = "512MB"


@dataclass(frozen=True)
class ResultadoPublicacao:
    """Desfecho de `publicar`. `gravou` é falso quando a entrada já era a vigente."""

    versao: str
    gravou: bool
    entrada_sha256: str
    versao_anterior: str | None


@dataclass(frozen=True)
class ResultadoPoda:
    """Desfecho de `podar`: o que saiu, o que ficou, o que estava em uso e o que falhou."""

    removidas: tuple[str, ...]
    mantidas: tuple[str, ...]
    em_uso: tuple[str, ...]
    falhas: tuple[str, ...]


@dataclass
class _Tabela:
    """Estado final de uma tabela na versão nova (dados novos, herdados ou vazios)."""

    nome: str
    linhas: int
    sha256_conteudo: str
    fonte: dict[str, str | None]
    normalizada: _Normalizada | None = None  # só nas tabelas com dados novos
    herdada_de: str | None = None
    arquivos: list[str] = field(default_factory=list)


@dataclass
class _Contexto:
    raiz: Path
    versao: str
    sequencia: int = 0
    anterior: str | None = None
    entrada: str = ""
    tabelas: dict[str, _Tabela] = field(default_factory=dict)
    atual: armazenamento.VersaoValidada | None = None
    staging: Path | None = None
    promovida: Path | None = None

    @property
    def entrada_dir(self) -> Path:
        return cast(Path, self.staging) / "entrada"

    @property
    def versao_dir(self) -> Path:
        return cast(Path, self.staging) / "versao"


# ---------------------------------------------------------------- validação


def _linha_json(registro: Mapping[str, Any]) -> bytes:
    texto = json.dumps(
        registro, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return texto.encode("utf-8") + b"\n"


class _Normalizada:
    """Tabela validada e guardada em disco, na ordem de gravação (#184).

    Cada registro normalizado vira uma linha NDJSON num banco temporário, com a chave que
    ordena a tabela. Nada da tabela fica em memória: `ndjson()` devolve as linhas por
    chave, uma a uma, quantas vezes for preciso.
    """

    def __init__(self, nome: str, con: sqlite3.Connection) -> None:
        self.nome = nome
        self.con = con
        con.execute(
            "CREATE TABLE registro (linha INTEGER PRIMARY KEY, "
            "chave TEXT NOT NULL, json BLOB NOT NULL)"
        )

    def guardar(self, registros: Iterable[object], coleta: Coleta) -> None:
        """Valida o fluxo e guarda os registros de chave válida; o resto vira problema."""
        lote: list[tuple[int, str, bytes]] = []
        self.con.execute("BEGIN")
        for item in normalizar_em_fluxo(self.nome, registros, coleta):
            if item.chave is None:
                continue
            lote.append((item.linha, item.chave, _linha_json(item.registro)))
            if len(lote) >= disco.LOTE_DE_GRAVACAO:
                self._gravar(lote)
        self._gravar(lote)
        self.con.execute("COMMIT")
        self.con.execute("CREATE INDEX registro_chave ON registro (chave, linha)")
        self._marcar_repetidos(coleta)

    def _gravar(self, lote: list[tuple[int, str, bytes]]) -> None:
        self.con.executemany("INSERT INTO registro VALUES (?, ?, ?)", lote)
        lote.clear()

    def _marcar_repetidos(self, coleta: Coleta) -> None:
        """Um problema por registro cuja chave já apareceu antes, na ordem da entrada."""
        codigo, campo = REPETIDO[self.nome]
        repetidos = self.con.execute(
            "SELECT r.linha FROM registro r WHERE EXISTS "
            "(SELECT 1 FROM registro o WHERE o.chave = r.chave AND o.linha < r.linha) "
            "ORDER BY r.linha"
        )
        for (linha,) in repetidos:
            coleta.adicionar(codigo, self.nome, linha, campo)

    def ndjson(self) -> Iterator[bytes]:
        """As linhas NDJSON da tabela, ordenadas pela chave."""
        cursor = self.con.execute("SELECT json FROM registro ORDER BY chave, linha")
        for lote in disco.lotes(cursor):
            for (linha,) in lote:
                yield linha


@contextlib.contextmanager
def _validar_lote(
    estabelecimentos: Iterable[object] | None,
    fonte_estabelecimentos: FonteTabela | None,
    pontos_osm: Iterable[object] | None,
    fonte_pontos_osm: FonteTabela | None,
    pasta: Path,
) -> Iterator[dict[str, tuple[_Normalizada, FonteTabela]]]:
    """Valida o que veio, em disco e em fluxo; nada é gravado no catálogo.

    Devolve tabela → (registros normalizados, fonte) e fecha os bancos ao sair.
    """
    coleta = Coleta()
    entradas = (
        (TABELA_ESTABELECIMENTO, estabelecimentos, fonte_estabelecimentos),
        (TABELA_PONTO_OSM, pontos_osm, fonte_pontos_osm),
    )
    with contextlib.ExitStack() as pilha:
        lidas: dict[str, tuple[_Normalizada, FonteTabela | None]] = {}
        for tabela, registros, fonte in entradas:
            if registros is not None:
                con = pilha.enter_context(disco.banco(pasta / f"{tabela}.db"))
                normalizada = _Normalizada(tabela, con)
                normalizada.guardar(registros, coleta)
                lidas[tabela] = (normalizada, fonte)
                validar_fonte(tabela, fonte, coleta)
        if not lidas:
            coleta.adicionar("lote_vazio", "catalogo")
        coleta.exigir_vazia()
        yield {
            t: (normalizada, fonte)
            for t, (normalizada, fonte) in lidas.items()
            if fonte is not None
        }


def _tabela_nova(nome: str, normalizada: _Normalizada, fonte: FonteTabela) -> _Tabela:
    resumo, linhas = hashlib.sha256(), 0
    for linha in normalizada.ndjson():
        resumo.update(linha)
        linhas += 1
    return _Tabela(
        nome=nome,
        linhas=linhas,
        sha256_conteudo=resumo.hexdigest(),
        fonte={campo: getattr(fonte, campo) for campo in CAMPOS_FONTE},
        normalizada=normalizada,
    )


def _tabela_herdada(nome: str, atual: armazenamento.VersaoValidada | None) -> _Tabela:
    if atual is None:
        vazia = hashlib.sha256(b"").hexdigest()
        return _Tabela(nome, 0, vazia, dict.fromkeys(CAMPOS_FONTE))
    entrada = atual.manifesto["tabelas"][nome]
    return _Tabela(
        nome=nome,
        linhas=entrada["linhas"],
        sha256_conteudo=entrada["sha256_conteudo"],
        fonte={campo: entrada.get(campo) for campo in CAMPOS_FONTE},
        herdada_de=atual.nome,
        arquivos=list(entrada["arquivos"]),
    )


def _hash_da_entrada(tabelas: dict[str, _Tabela]) -> str:
    corpo = {
        "versao_esquema": VERSAO_ESQUEMA,
        "tabelas": {
            t.nome: {"conteudo": t.sha256_conteudo, "fonte": t.fonte}
            for t in tabelas.values()
        },
    }
    return hashlib.sha256(json.dumps(corpo, sort_keys=True).encode("utf-8")).hexdigest()


# ----------------------------------------------------------- estado sob a trava


def _atual_validada(
    raiz: Path,
) -> tuple[str | None, armazenamento.VersaoValidada | None, Exception | None]:
    """Ponteiro e, se íntegra, a versão vigente; o erro quando ela não confere."""
    nome = armazenamento.ler_ponteiro(raiz)
    if nome is None:
        return None, None, None
    try:
        return nome, armazenamento.validar_versao(raiz, nome), None
    except VersaoIncompleta as erro:
        return nome, None, erro


def _montar_contexto(
    raiz: Path, novas: dict[str, tuple[_Normalizada, FonteTabela]]
) -> _Contexto | ResultadoPublicacao:
    """Relê o estado sob a trava; devolve o contexto da publicação ou o no-op."""
    nome, atual, erro = _atual_validada(raiz)
    if erro is not None and len(novas) < len(TABELAS):
        raise erro  # herdar de uma versão vigente que não confere seria copiar dano
    tabelas: dict[str, _Tabela] = {}
    for tabela in TABELAS:
        if tabela in novas:
            normalizada, fonte = novas[tabela]
            tabelas[tabela] = _tabela_nova(tabela, normalizada, fonte)
        else:
            tabelas[tabela] = _tabela_herdada(tabela, atual)
    entrada = _hash_da_entrada(tabelas)
    if atual is not None and atual.manifesto.get("entrada_sha256") == entrada:
        anterior = atual.manifesto.get("versao_anterior")
        return ResultadoPublicacao(atual.nome, False, entrada, anterior)
    versoes = armazenamento.listar_versoes(raiz)
    sequencia = armazenamento.sequencia(versoes[-1]) + 1 if versoes else 1
    versao = f"{sequencia:06d}-{entrada[:16]}"
    return _Contexto(raiz, versao, sequencia, nome, entrada, tabelas, atual)


# ------------------------------------------------------------------ etapas


def _etapa_staging(ctx: _Contexto) -> None:
    (ctx.raiz / PASTA_STAGING).mkdir(exist_ok=True)
    (ctx.raiz / PASTA_VERSOES).mkdir(exist_ok=True)
    ctx.staging = Path(
        tempfile.mkdtemp(prefix=f"{ctx.versao}-", dir=ctx.raiz / PASTA_STAGING)
    )
    ctx.entrada_dir.mkdir()
    ctx.versao_dir.mkdir()
    for tabela in ctx.tabelas.values():
        with (ctx.entrada_dir / f"{tabela.nome}.ndjson").open("wb") as arquivo:
            if tabela.normalizada is not None:
                arquivo.writelines(tabela.normalizada.ndjson())


def _sql_leitura(tabela: str) -> str:
    colunas = ", ".join(f"'{nome}': '{tipo}'" for nome, tipo in COLUNAS[tabela])
    lista = ", ".join(nome for nome, _ in COLUNAS[tabela])
    # Colunas, tipos e ordem vêm das constantes do modelo; os caminhos vão por parâmetro.
    return (
        f"SELECT {lista} FROM read_json(?, format = 'newline_delimited', "  # noqa: S608
        f"columns = {{{colunas}}}) ORDER BY {ORDEM[tabela]}"
    )


def _conectar(ctx: _Contexto) -> duckdb.DuckDBPyConnection:
    """DuckDB em memória com teto (`MEMORIA_DUCKDB`); o excedente vai para o staging."""
    return duckdb.connect(
        config={
            "memory_limit": MEMORIA_DUCKDB,
            "temp_directory": str(cast(Path, ctx.staging) / "duckdb"),
        }
    )


def _gravar_tabela(
    con: duckdb.DuckDBPyConnection, ctx: _Contexto, tabela: _Tabela
) -> None:
    destino = ctx.versao_dir / tabela.nome
    origem = str(ctx.entrada_dir / f"{tabela.nome}.ndjson")
    opcoes = "FORMAT PARQUET, COMPRESSION ZSTD"
    if tabela.nome == TABELA_ESTABELECIMENTO and tabela.linhas:
        opcoes += ", PARTITION_BY (uf), WRITE_PARTITION_COLUMNS true"
        destino_sql = destino
    else:
        destino.mkdir()
        destino_sql = destino / "parte-0000.parquet"
    con.execute(
        f"COPY ({_sql_leitura(tabela.nome)}) TO ? ({opcoes})",
        [origem, str(destino_sql)],
    )
    tabela.arquivos = sorted(
        p.relative_to(ctx.versao_dir).as_posix() for p in destino.rglob("*.parquet")
    )


def _copiar_herdada(ctx: _Contexto, tabela: _Tabela) -> None:
    origem = cast(armazenamento.VersaoValidada, ctx.atual).pasta
    for relativo in tabela.arquivos:
        destino = ctx.versao_dir / relativo
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origem / relativo, destino)


def _texto_licencas(tabelas: dict[str, _Tabela]) -> str:
    linhas = ["# Fontes, licenças e atribuições desta versão do catálogo", ""]
    for tabela in tabelas.values():
        linhas.append(f"## Tabela {tabela.nome}")
        if tabela.fonte["fonte"] is None:
            linhas.append("- Sem dados nesta versão.")
        else:
            rotulos = (
                ("Fonte", "fonte"),
                ("Versão da fonte", "versao_fonte"),
                ("Licença", "licenca"),
                ("Atribuição", "atribuicao"),
            )
            linhas.extend(
                f"- {rotulo}: {tabela.fonte[campo]}" for rotulo, campo in rotulos
            )
        linhas.append("")
    return "\n".join(linhas)


def _etapa_gravacao(ctx: _Contexto) -> None:
    con = _conectar(ctx)
    try:
        for tabela in ctx.tabelas.values():
            if tabela.herdada_de is not None:
                _copiar_herdada(ctx, tabela)
            else:
                _gravar_tabela(con, ctx, tabela)
    finally:
        con.close()
    (ctx.versao_dir / ARQUIVO_LICENCAS).write_text(
        _texto_licencas(ctx.tabelas), encoding="utf-8"
    )


def _contar(con: duckdb.DuckDBPyConnection, pasta: Path, arquivos: list[str]) -> int:
    lista = [str(pasta / a) for a in arquivos]
    return int(
        con.execute("SELECT count(*) FROM read_parquet(?)", [lista]).fetchall()[0][0]
    )


def _etapa_manifesto(ctx: _Contexto) -> None:
    con = _conectar(ctx)
    try:
        for tabela in ctx.tabelas.values():
            if _contar(con, ctx.versao_dir, tabela.arquivos) != tabela.linhas:
                raise OSError(f"a contagem gravada de {tabela.nome} difere da entrada")
    finally:
        con.close()
    manifesto = {
        "versao_esquema": VERSAO_ESQUEMA,
        "versao": ctx.versao,
        "sequencia": ctx.sequencia,
        "versao_anterior": ctx.anterior,
        "entrada_sha256": ctx.entrada,
        "tabelas": {
            t.nome: {
                "arquivos": t.arquivos,
                "herdada_de": t.herdada_de,
                "linhas": t.linhas,
                "sha256_conteudo": t.sha256_conteudo,
                **t.fonte,
            }
            for t in ctx.tabelas.values()
        },
        "arquivos": armazenamento.hashes_da_pasta(ctx.versao_dir),
    }
    caminho = ctx.versao_dir / ARQUIVO_MANIFESTO
    with caminho.open("w", encoding="utf-8") as arquivo:
        arquivo.write(armazenamento.json_canonico(manifesto))
        arquivo.flush()
        os.fsync(arquivo.fileno())


def _etapa_promocao(ctx: _Contexto) -> None:
    destino = ctx.raiz / PASTA_VERSOES / ctx.versao
    if destino.exists():
        raise OSError(f"a versão {ctx.versao} já existe")
    ctx.versao_dir.rename(destino)
    ctx.promovida = destino


def _etapa_ponteiro(ctx: _Contexto) -> None:
    armazenamento.trocar_ponteiro(ctx.raiz, ctx.versao)


def _remover(caminho: Path | None, restos: list[Path]) -> None:
    if caminho is None or not caminho.exists():
        return
    try:
        shutil.rmtree(caminho)
    except OSError:
        restos.append(caminho)


def _efetivada(ctx: _Contexto) -> bool:
    """O `ATUAL` já aponta para a versão desta publicação (o ponto de efetivação passou).

    Lê o próprio ponteiro em vez de confiar num marcador em memória: a troca pode ter
    acontecido mesmo que a etapa tenha terminado com exceção, inclusive `BaseException`.
    Se o ponteiro não puder ser lido, não dá para provar que não foi efetivada, então
    a versão fica.
    """
    try:
        return armazenamento.ler_ponteiro(ctx.raiz) == ctx.versao
    except VersaoIncompleta:
        return True


def _limpar(ctx: _Contexto, com_versao: bool) -> tuple[Path, ...]:
    """Remove só o que esta publicação criou; devolve o que não conseguiu remover.

    Depois da troca do `ATUAL`, a pasta da versão promovida nunca é apagada.
    """
    restos: list[Path] = []
    if com_versao and not _efetivada(ctx):
        _remover(ctx.promovida, restos)
    _remover(ctx.staging, restos)
    return tuple(restos)


def _rodar_etapa(etapa: str, ctx: _Contexto) -> None:
    funcao = globals()[f"_etapa_{etapa}"]
    try:
        funcao(ctx)
    except (OSError, duckdb.Error) as erro:
        raise PublicacaoFalhou(etapa, erro, _limpar(ctx, com_versao=True)) from erro


def _executar_etapas(ctx: _Contexto) -> None:
    try:
        for etapa in ETAPAS:
            _rodar_etapa(etapa, ctx)
    except PublicacaoFalhou:
        raise
    except BaseException:
        _limpar(ctx, com_versao=True)
        raise
    _limpar(ctx, com_versao=False)


@contextlib.contextmanager
def _sob_trava(raiz: Path) -> Iterator[None]:
    """Cria a pasta e pega a trava; falha de E/S nisso é falha da etapa `staging`."""
    pilha = contextlib.ExitStack()
    try:
        raiz.mkdir(parents=True, exist_ok=True)
        pilha.enter_context(trava_publicacao(raiz))
    except OSError as erro:
        raise PublicacaoFalhou("staging", erro) from erro
    with pilha:
        yield


# --------------------------------------------------------------------- API


def publicar(
    raiz: Path | str,
    *,
    estabelecimentos: Iterable[Mapping[str, object]] | None = None,
    fonte_estabelecimentos: FonteTabela | None = None,
    pontos_osm: Iterable[Mapping[str, object]] | None = None,
    fonte_pontos_osm: FonteTabela | None = None,
) -> ResultadoPublicacao:
    """Publica uma versão nova do catálogo, ou nada.

    Informe uma ou as duas tabelas, cada uma com a sua `FonteTabela`. A tabela omitida
    (`None`) é herdada da versão vigente; sem versão vigente, fica vazia. Lista vazia é
    recusada. A entrada igual à vigente não grava nada (`gravou=False`).
    Levanta `LoteRecusado` antes de tocar o disco, `PublicacaoFalhou` se uma etapa falhar
    (o `ATUAL` anterior continua valendo) e `VersaoIncompleta` se for preciso herdar de
    uma versão vigente que não confere.
    """
    raiz = Path(raiz)
    with (
        disco.pasta_temporaria("sift-publicar-") as pasta,
        _validar_lote(
            estabelecimentos,
            fonte_estabelecimentos,
            pontos_osm,
            fonte_pontos_osm,
            pasta,
        ) as novas,
    ):
        armazenamento.exigir_flock()
        with _sob_trava(raiz):
            contexto = _montar_contexto(raiz, novas)
            if isinstance(contexto, ResultadoPublicacao):
                return contexto
            _executar_etapas(contexto)
            return ResultadoPublicacao(
                contexto.versao, True, contexto.entrada, contexto.anterior
            )


def versao_atual(raiz: Path | str) -> str | None:
    """Nome da versão apontada por `ATUAL`, ou `None` se nada foi publicado."""
    return armazenamento.ler_ponteiro(Path(raiz))


def listar_versoes(raiz: Path | str) -> list[str]:
    """Versões presentes em disco, da mais antiga à mais nova (inclui restos incompletos)."""
    return armazenamento.listar_versoes(Path(raiz))


def _versao_anterior_declarada(raiz: Path, nome: str) -> str | None:
    try:
        manifesto = armazenamento.ler_manifesto(raiz / PASTA_VERSOES / nome)
    except VersaoIncompleta:
        return None
    anterior = manifesto.get("versao_anterior")
    if isinstance(anterior, str) and armazenamento.NOME_VERSAO.fullmatch(anterior):
        return anterior
    return None


def _anterior_valida(raiz: Path, atual: str) -> str:
    nome = atual
    for _ in armazenamento.listar_versoes(raiz):
        anterior = _versao_anterior_declarada(raiz, nome)
        if anterior is None:
            break
        try:
            consulta.conferir_versao(raiz, anterior)
        except VersaoIncompleta:
            nome = anterior
            continue
        return anterior
    raise ReversaoImpossivel(
        "Não há versão anterior válida para onde apontar o ATUAL; "
        "a versão vigente não foi alterada."
    )


def reverter(raiz: Path | str) -> str:
    """Aponta o `ATUAL` para a versão válida anterior e devolve o nome dela.

    A anterior é a que o manifesto da vigente declara (a vigente no momento em que foi
    publicada). O destino passa pela mesma conferência do leitor (`abrir`: manifesto,
    SHA-256 dos arquivos e contagem de linhas), sob a trava; se não confere, segue a
    cadeia. Sem destino válido, levanta `ReversaoImpossivel` e a vigente fica como está.
    Nenhuma versão é apagada.
    """
    return reverter_versoes(raiz)[1]


def reverter_versoes(raiz: Path | str) -> tuple[str, str]:
    """Como `reverter`, mas devolve `(retirada, ativada)`, as duas lidas sob a trava.

    `retirada` é a vigente que a própria operação viu ao trocar o ponteiro; ler a vigente
    fora da trava pode devolver outra, se uma publicação entrar no intervalo.
    """
    raiz = Path(raiz)
    if armazenamento.ler_ponteiro(raiz) is None:
        raise SemVersaoAtual("Não há versão publicada para reverter.")
    with trava_publicacao(raiz):
        atual = armazenamento.ler_ponteiro(raiz)
        if atual is None:
            raise SemVersaoAtual("Não há versão publicada para reverter.")
        destino = _anterior_valida(raiz, atual)
        _rodar_etapa("ponteiro", _Contexto(raiz, destino))
    return atual, destino


def _podar_sob_trava(raiz: Path, atual: str, manter: int) -> ResultadoPoda:
    versoes = armazenamento.listar_versoes(raiz)
    publicadas = [
        v for v in versoes if (raiz / PASTA_VERSOES / v / ARQUIVO_MANIFESTO).is_file()
    ]
    protegidas = {atual, _versao_anterior_declarada(raiz, atual)}
    preservar = set(publicadas[-manter:]) | {v for v in protegidas if v is not None}
    removidas: list[str] = []
    em_uso: list[str] = []
    falhas: list[str] = []
    for nome in versoes:
        if nome in preservar:
            continue
        trava = armazenamento.tentar_trava_exclusiva_de_uso(raiz, nome)
        if trava is None:
            em_uso.append(nome)
            continue
        try:
            shutil.rmtree(raiz / PASTA_VERSOES / nome)
        except OSError:
            falhas.append(nome)
        else:
            removidas.append(nome)
            with contextlib.suppress(OSError):
                (raiz / armazenamento.PASTA_USO / f"{nome}.lock").unlink()
        finally:
            armazenamento.soltar(trava)
    mantidas = tuple(v for v in versoes if v not in removidas)
    return ResultadoPoda(tuple(removidas), mantidas, tuple(em_uso), tuple(falhas))


def podar(raiz: Path | str, *, manter: int) -> ResultadoPoda:
    """Remove versões antigas, mantendo as `manter` mais recentes. Nunca roda sozinha.

    Sempre ficam a vigente (`ATUAL`) e a de rollback que o manifesto dela declara, mesmo
    fora das `manter` mais recentes. Uma versão que algum leitor mantém aberto (trava de
    uso) é pulada e listada em `em_uso`. Só pastas com nome de versão são tocadas; o que
    não é versão fica como está. Resto sem manifesto (publicação interrompida) conta como
    removível. A política de quando podar e quantas manter é da #111.
    """
    if isinstance(manter, bool) or not isinstance(manter, int) or manter < 1:
        raise ParametroInvalido("`manter` deve ser um inteiro maior ou igual a 1.")
    raiz = Path(raiz)
    if armazenamento.ler_ponteiro(raiz) is None:
        raise SemVersaoAtual("Não há versão publicada; nada será podado.")
    with trava_publicacao(raiz):
        atual = armazenamento.ler_ponteiro(raiz)
        if atual is None:
            raise SemVersaoAtual("Não há versão publicada; nada será podado.")
        return _podar_sob_trava(raiz, atual, manter)
