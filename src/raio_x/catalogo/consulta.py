"""Consultas determinísticas e paginadas sobre uma versão conferida do catálogo.

`abrir` pina uma versão: confere manifesto e SHA-256 de todos os arquivos, confere as
contagens e passa a segurar uma trava compartilhada (`uso/<versao>.lock`) até `fechar`.
Todas as páginas de uma consulta devem sair do mesmo objeto, para não misturar versões
se o `ATUAL` mudar no meio. A ordem é sempre a da chave (CNPJ; tipo de objeto e id do OSM)
e a paginação é por cursor: `apos` recebe o `proximo` da página anterior.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable, Collection
from functools import cached_property
from pathlib import Path
from types import TracebackType
from typing import IO, Any

import duckdb

from raio_x.catalogo import armazenamento
from raio_x.catalogo.armazenamento import NOME_VERSAO, VersaoValidada
from raio_x.catalogo.erros import ParametroInvalido, SemVersaoAtual, VersaoIncompleta
from raio_x.catalogo.mapa_cnae import MAPA_CNAE
from raio_x.catalogo.modelo import (
    COLUNAS_ESTABELECIMENTO,
    COLUNAS_PONTO_OSM,
    TABELA_ESTABELECIMENTO,
    TABELA_PONTO_OSM,
    TABELAS,
    TIPOS_NEGOCIO,
    Estabelecimento,
    Pagina,
    PontoOsm,
)

LIMITE_PADRAO = 100
LIMITE_MAXIMO = 10_000
TENTATIVAS_DE_ABERTURA = 3
CNPJ = re.compile(r"[0-9]{14}")
CURSOR_OSM = re.compile(r"(node|way|relation):([1-9][0-9]*)")


def _lista_colunas(colunas: tuple[tuple[str, str], ...]) -> str:
    return ", ".join(nome for nome, _ in colunas)


def _texto(nome: str, valor: object) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise ParametroInvalido(f"O filtro `{nome}` deve ser um texto não vazio.")
    return valor


def _limite(valor: object) -> int:
    if (
        isinstance(valor, bool)
        or not isinstance(valor, int)
        or not 1 <= valor <= LIMITE_MAXIMO
    ):
        raise ParametroInvalido(
            f"`limite` deve ser um inteiro entre 1 e {LIMITE_MAXIMO}."
        )
    return valor


def _condicao_cnae(cnae: object) -> tuple[str, list[Any]]:
    """Principal e/ou secundário, conforme a coluna "vale como" do mapa."""
    subclasse = MAPA_CNAE.get(cnae) if isinstance(cnae, str) else None
    if subclasse is None:
        raise ParametroInvalido("O CNAE do filtro não pertence ao mapa do Beta.")
    partes: list[str] = []
    if subclasse.vale_como in ("principal", "ambos"):
        partes.append("cnae_principal = ?")
    if subclasse.vale_como in ("secundario", "ambos"):
        partes.append("list_contains(cnaes_secundarios, ?)")
    return "(" + " OR ".join(partes) + ")", [cnae] * len(partes)


class VersaoCatalogo:
    """Uma versão do catálogo aberta para leitura. Use em `with` ou chame `fechar`.

    Não compartilhe entre threads: cada uma abre a sua.
    """

    def __init__(
        self,
        validada: VersaoValidada,
        conexao: duckdb.DuckDBPyConnection,
        trava: IO[str] | None,
    ) -> None:
        self._validada = validada
        self._conexao: duckdb.DuckDBPyConnection | None = conexao
        self._trava = trava

    @property
    def versao(self) -> str:
        return self._validada.nome

    @property
    def manifesto(self) -> dict[str, Any]:
        """Cópia do manifesto da versão (fontes, licenças, contagens, hash da entrada)."""
        return copy.deepcopy(self._validada.manifesto)

    def fechar(self) -> None:
        if self._conexao is not None:
            self._conexao.close()
            self._conexao = None
        armazenamento.soltar(self._trava)
        self._trava = None

    def __enter__(self) -> VersaoCatalogo:
        return self

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        valor: BaseException | None,
        rastro: TracebackType | None,
    ) -> None:
        self.fechar()

    def _executar(
        self, sql: str, tabela: str, parametros: list[Any]
    ) -> list[tuple[Any, ...]]:
        if self._conexao is None:
            raise ParametroInvalido("A versão do catálogo já foi fechada.")
        arquivos = [str(a) for a in self._validada.arquivos[tabela]]
        try:
            return self._conexao.execute(sql, [arquivos, *parametros]).fetchall()
        except duckdb.Error as erro:
            raise VersaoIncompleta(
                f"{self.versao}: arquivo da versão ilegível ou removido durante a leitura."
            ) from erro

    def _pagina(
        self,
        tabela: str,
        colunas: tuple[tuple[str, str], ...],
        condicoes: list[tuple[str, list[Any]]],
        chave: str,
        limite: int,
        converter: Callable[[tuple[Any, ...]], Any],
        cursor: Callable[[Any], str],
    ) -> Pagina[Any]:
        onde = " AND ".join(c for c, _ in condicoes) or "true"
        parametros = [p for _, ps in condicoes for p in ps]
        # Colunas e `limite` (inteiro validado) são controlados aqui; os valores vão por parâmetro.
        sql = (
            f"SELECT {_lista_colunas(colunas)} FROM read_parquet(?) "  # noqa: S608
            f"WHERE {onde} ORDER BY {chave} LIMIT {limite + 1}"
        )
        linhas = self._executar(sql, tabela, parametros)
        itens = tuple(converter(linha) for linha in linhas[:limite])
        proximo = cursor(itens[-1]) if len(linhas) > limite else None
        return Pagina(itens, proximo, self.versao)

    def estabelecimentos(
        self,
        *,
        uf: str | None = None,
        municipio_codigo: str | None = None,
        cnae: str | None = None,
        tipo_negocio: str | None = None,
        situacao_cadastral: str | None = None,
        limite: int = LIMITE_PADRAO,
        apos: str | None = None,
    ) -> Pagina[Estabelecimento]:
        """Estabelecimentos da RFB, em ordem de CNPJ; os filtros são combinados com E.

        `cnae` segue a coluna "vale como" do mapa: o principal, o secundário ou ambos.
        `situacao_cadastral` compara com o texto gravado (por exemplo `ativa`).
        `apos` é o CNPJ do último item da página anterior.
        """
        limite = _limite(limite)
        condicoes: list[tuple[str, list[Any]]] = []
        if uf is not None:
            condicoes.append(("uf = ?", [_texto("uf", uf)]))
        if municipio_codigo is not None:
            condicoes.append(
                ("municipio_codigo = ?", [_texto("municipio_codigo", municipio_codigo)])
            )
        if cnae is not None:
            condicoes.append(_condicao_cnae(cnae))
        if tipo_negocio is not None:
            if tipo_negocio not in TIPOS_NEGOCIO:
                raise ParametroInvalido(
                    "`tipo_negocio` não é um dos cinco tipos do Beta."
                )
            condicoes.append(("tipo_negocio_esperado = ?", [tipo_negocio]))
        if situacao_cadastral is not None:
            condicoes.append(
                (
                    "situacao_cadastral = ?",
                    [_texto("situacao_cadastral", situacao_cadastral)],
                )
            )
        if apos is not None:
            if not isinstance(apos, str) or not CNPJ.fullmatch(apos):
                raise ParametroInvalido(
                    "`apos` deve ser o CNPJ de 14 dígitos do cursor."
                )
            condicoes.append(("cnpj > ?", [apos]))
        pagina: Pagina[Estabelecimento] = self._pagina(
            TABELA_ESTABELECIMENTO,
            COLUNAS_ESTABELECIMENTO,
            condicoes,
            "cnpj",
            limite,
            _estabelecimento,
            lambda e: e.cnpj,
        )
        return pagina

    def por_cnpj(self, cnpj: str) -> Estabelecimento | None:
        """O estabelecimento da RFB com este CNPJ (14 dígitos), ou `None` se a versão não o tem."""
        if not isinstance(cnpj, str) or not CNPJ.fullmatch(cnpj):
            raise ParametroInvalido("`cnpj` deve ter 14 dígitos.")
        pagina: Pagina[Estabelecimento] = self._pagina(
            TABELA_ESTABELECIMENTO,
            COLUNAS_ESTABELECIMENTO,
            [("cnpj = ?", [cnpj])],
            "cnpj",
            1,
            _estabelecimento,
            lambda e: e.cnpj,
        )
        return pagina.itens[0] if pagina.itens else None

    def por_cnpjs(self, cnpjs: Collection[str]) -> dict[str, Estabelecimento]:
        """Como `por_cnpj` para vários CNPJs, em uma consulta só.

        Devolve só os que a versão tem, indexados pelo CNPJ.
        """
        for cnpj in cnpjs:
            if not isinstance(cnpj, str) or not CNPJ.fullmatch(cnpj):
                raise ParametroInvalido("`cnpj` deve ter 14 dígitos.")
        if not cnpjs:
            return {}
        sql = (
            f"SELECT {_lista_colunas(COLUNAS_ESTABELECIMENTO)} "  # noqa: S608
            "FROM read_parquet(?) WHERE cnpj IN (SELECT unnest(?))"
        )
        linhas = self._executar(sql, TABELA_ESTABELECIMENTO, [sorted(set(cnpjs))])
        achados = (_estabelecimento(linha) for linha in linhas)
        return {e.cnpj: e for e in achados}

    @cached_property
    def osm_sem_municipio(self) -> bool:
        """A versão tem pontos OSM, todos sem código de município?"""
        if not self._validada.manifesto["tabelas"][TABELA_PONTO_OSM]["linhas"]:
            return False
        return not bool(
            self._executar(
                "SELECT 1 FROM read_parquet(?) WHERE municipio_codigo IS NOT NULL LIMIT 1",
                TABELA_PONTO_OSM,
                [],
            )
        )

    @cached_property
    def _colunas_osm(self) -> tuple[tuple[str, str], ...]:
        # O manifesto é o mesmo. A coluna opcional só existe nas cargas novas.
        esquema = self._executar(
            "DESCRIBE SELECT * FROM read_parquet(?)", TABELA_PONTO_OSM, []
        )
        if any(linha[0] == "dominio" for linha in esquema):
            return COLUNAS_PONTO_OSM
        return tuple(c for c in COLUNAS_PONTO_OSM if c[0] != "dominio")

    def pontos_osm(
        self,
        *,
        uf: str | None = None,
        municipio_codigo: str | None = None,
        limite: int = LIMITE_PADRAO,
        apos: str | None = None,
    ) -> Pagina[PontoOsm]:
        """Pontos do OSM, em ordem de (tipo de objeto, id). `apos` tem a forma `tipo:id`."""
        limite = _limite(limite)
        condicoes: list[tuple[str, list[Any]]] = []
        if uf is not None:
            condicoes.append(("uf = ?", [_texto("uf", uf)]))
        if municipio_codigo is not None:
            condicoes.append(
                ("municipio_codigo = ?", [_texto("municipio_codigo", municipio_codigo)])
            )
        if apos is not None:
            achado = CURSOR_OSM.fullmatch(apos) if isinstance(apos, str) else None
            if achado is None:
                raise ParametroInvalido(
                    "`apos` deve ter a forma `tipo:id` de um ponto do OSM."
                )
            condicoes.append(
                ("(tipo_objeto, osm_id) > (?, ?)", [achado[1], int(achado[2])])
            )
        pagina: Pagina[PontoOsm] = self._pagina(
            TABELA_PONTO_OSM,
            self._colunas_osm,
            condicoes,
            "tipo_objeto, osm_id",
            limite,
            _ponto,
            lambda p: f"{p.tipo_objeto}:{p.osm_id}",
        )
        return pagina


def _estabelecimento(linha: tuple[Any, ...]) -> Estabelecimento:
    campos = list(linha)
    campos[4] = tuple(campos[4])
    return Estabelecimento(*campos)


def _ponto(linha: tuple[Any, ...]) -> PontoOsm:
    campos = list(linha)
    campos[3] = json.loads(campos[3])
    return PontoOsm(*campos)


def _conferir_linhas(
    conexao: duckdb.DuckDBPyConnection, validada: VersaoValidada
) -> None:
    for tabela in TABELAS:
        esperado = validada.manifesto["tabelas"][tabela]["linhas"]
        try:
            achado = conexao.execute(
                "SELECT count(*) FROM read_parquet(?)",
                [[str(a) for a in validada.arquivos[tabela]]],
            ).fetchone()
        except duckdb.Error as erro:
            raise VersaoIncompleta(
                f"{validada.nome}: arquivo Parquet ilegível."
            ) from erro
        if achado is None or achado[0] != esperado:
            raise VersaoIncompleta(
                f"{validada.nome}: a contagem de linhas de {tabela} diverge do manifesto."
            )


def _validar_com_conexao(
    raiz: Path, nome: str
) -> tuple[VersaoValidada, duckdb.DuckDBPyConnection]:
    """A conferência do leitor: manifesto, SHA-256 dos arquivos e contagem de linhas."""
    validada = armazenamento.validar_versao(raiz, nome)
    conexao = duckdb.connect()
    try:
        _conferir_linhas(conexao, validada)
    except BaseException:
        conexao.close()
        raise
    return validada, conexao


def conferir_versao(raiz: Path, nome: str) -> None:
    """Levanta `VersaoIncompleta` se o leitor recusaria `nome`; não deixa rastro no disco.

    É a mesma conferência de `abrir`, sem a trava de uso: a reversão a chama sob a trava
    de publicação, que já impede a poda.
    """
    _, conexao = _validar_com_conexao(raiz, nome)
    conexao.close()


def _abrir_versao(raiz: Path, nome: str) -> VersaoCatalogo:
    armazenamento.exigir_pasta_da_versao(raiz, nome)
    trava = armazenamento.travar_uso(raiz, nome)
    try:
        validada, conexao = _validar_com_conexao(raiz, nome)
    except BaseException:
        armazenamento.soltar(trava)
        raise
    return VersaoCatalogo(validada, conexao, trava)


def abrir(raiz: Path | str, versao: str | None = None) -> VersaoCatalogo:
    """Abre a versão vigente (`ATUAL`) ou a `versao` nomeada, depois de conferi-la.

    Versão sem manifesto, com arquivo faltando, sobrando ou alterado, ou com contagem
    diferente da do manifesto levanta `VersaoIncompleta`: nunca devolve dado parcial.
    """
    raiz = Path(raiz)
    if versao is not None:
        if not isinstance(versao, str) or not NOME_VERSAO.fullmatch(versao):
            raise ParametroInvalido("`versao` não é um nome de versão do catálogo.")
        return _abrir_versao(raiz, versao)
    for _ in range(TENTATIVAS_DE_ABERTURA):
        nome = armazenamento.ler_ponteiro(raiz)
        if nome is None:
            raise SemVersaoAtual(
                "Nenhuma versão do catálogo foi publicada nesta pasta."
            )
        try:
            return _abrir_versao(raiz, nome)
        except VersaoIncompleta:
            if armazenamento.ler_ponteiro(raiz) == nome:
                raise
    raise VersaoIncompleta("O ATUAL mudou a cada tentativa de abertura; tente de novo.")
