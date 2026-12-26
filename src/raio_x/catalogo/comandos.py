"""Subcomandos `raio-x catalogo ...` (#33, parte 4): importar, reverter, situacao e consultar.

A CLI liga o que o pacote já tem: `recorte_rfb_em_disco`, `ler_extrato`, `publicar`, `reverter`,
`versao_atual` e `abrir`. Ela não lê arquivo da RFB ou do OSM por conta própria.

Recusa no padrão da CLI: `Execução recusada: <motivo>` no stderr, código de saída 1, sem
traceback. O motivo é um texto fixo ou um código do catálogo, sem o valor recebido
(argumento, campo de arquivo) e sem caminho. Uso incorreto da linha de comando (opção
desconhecida, faltando ou inválida) também sai como recusa, com o texto fixo de `USO`,
porque o argparse repetiria o valor.

Cada execução emite uma linha de log `catalogo_metrica` (logger `sift.catalogo`, stderr),
no sucesso e na recusa e em qualquer `SIFT_LOG_NIVEL`: tempo por etapa e, por fonte, linhas
lidas e aceitas, problemas e linhas recusadas, e problemas por motivo. O stdout traz só o
resultado em JSON, sem tempo, para a mesma consulta devolver o mesmo texto.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sqlite3
import sys
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from time import perf_counter
from typing import Any, NoReturn

from raio_x.catalogo.consulta import LIMITE_MAXIMO, LIMITE_PADRAO, abrir
from raio_x.catalogo.erros import (
    CatalogoIndisponivel,
    ContagemTabela,
    ErroCatalogo,
    LoteRecusado,
    ParametroInvalido,
    PublicacaoFalhou,
    ReversaoImpossivel,
    SemVersaoAtual,
    VersaoIncompleta,
)
from raio_x.catalogo.modelo import (
    TABELA_ESTABELECIMENTO,
    TABELA_PONTO_OSM,
    fonte_osm,
    fonte_rfb,
)
from raio_x.catalogo.osm import ExtratoInvalido, ler_extrato
from raio_x.catalogo.publicacao import publicar, reverter_versoes
from raio_x.catalogo import rfb as modulo_rfb
from raio_x.catalogo.rfb import (
    SITUACOES_RFB,
    RecorteEmDisco,
    RecorteRfb,
    recorte_rfb_em_disco,
)
from raio_x.observabilidade import NOME_LOGGER
from raio_x.observabilidade import etapa as etapa_do_log

PREFIXO = "Execução recusada: "
USO = (
    "uso inválido; veja `raio-x catalogo --help` e o `--help` de cada subcomando "
    "(importar, reverter, situacao, consultar)."
)
SITUACOES_CADASTRAIS = tuple(SITUACOES_RFB.values())
# Grupos de arquivos da RFB que a pasta precisa trazer. O quadro de sócios não está aqui
# e nunca é aberto.
GRUPOS_RFB = ("empresas", "estabelecimentos", "cnaes", "municipios", "naturezas")
EXTENSOES_RFB = (".csv", ".zip")

_LOG = logging.getLogger(f"{NOME_LOGGER}.catalogo")
# A métrica é parte do contrato da execução: o nível do logger `sift` (`SIFT_LOG_NIVEL`)
# não pode filtrá-la. O logger filho tem nível próprio; o handler continua o do `sift`.
_LOG.setLevel(logging.INFO)
_NUMERO = re.compile(r"[0-9]+")
_FALHAS = {
    SemVersaoAtual: ("sem_versao_atual", "não há versão publicada neste catálogo."),
    ReversaoImpossivel: (
        "reversao_impossivel",
        "não há versão anterior válida para reverter; a vigente continua valendo.",
    ),
    VersaoIncompleta: (
        "versao_incompleta",
        "a versão do catálogo não passou na conferência do manifesto.",
    ),
    CatalogoIndisponivel: (
        "catalogo_indisponivel",
        "esta plataforma não oferece a trava de arquivo (fcntl.flock) que a escrita exige.",
    ),
    # Os bancos temporários da importação (#184) ficam em TMPDIR: disco cheio ou arquivo
    # que sumiu aparecem como erro do SQLite, não como `OSError`.
    sqlite3.Error: (
        "erro_temporario",
        "falha nos arquivos temporários da importação; confira o espaço livre em TMPDIR.",
    ),
}


class _Recusa(Exception):  # noqa: N818 — sinal interno, vira a mensagem da CLI.
    def __init__(self, codigo: str, motivo: str) -> None:
        super().__init__(motivo)
        self.codigo = codigo
        self.motivo = motivo


@dataclass
class Metrica:
    """Uma execução: etapas em segundos e linhas por fonte (`rfb`, `osm`)."""

    comando: str
    etapas: dict[str, float] = field(default_factory=dict)
    linhas: dict[str, dict[str, Any]] = field(default_factory=dict)
    resultado: str = "ok"
    recusa: str | None = None

    @contextmanager
    def etapa(self, nome: str) -> Iterator[None]:
        inicio = perf_counter()
        try:
            with etapa_do_log(f"catalogo_{nome}"):
                yield
        finally:
            gasto = perf_counter() - inicio
            self.etapas[nome] = round(self.etapas.get(nome, 0.0) + gasto, 6)

    def fonte(self, nome: str, **valores: Any) -> None:
        self.linhas.setdefault(nome, {}).update(valores)

    def recusar(self, fonte: str, contagem: ContagemTabela, amostra: int) -> None:
        """Recusa de uma fonte: `problemas` e `recusadas_por_motivo` (problemas por código) e
        `recusadas` (linhas) são a contagem completa; `diagnosticos_na_amostra`, só quantos
        problemas a amostra de diagnósticos do erro guarda."""
        self.fonte(
            fonte,
            problemas=contagem.problemas,
            recusadas=contagem.linhas,
            recusadas_por_motivo=dict(contagem.por_codigo),
            diagnosticos_na_amostra=amostra,
        )

    def emitir(self) -> None:
        _LOG.info(
            "catalogo_metrica",
            extra={
                "comando": self.comando,
                "resultado": self.resultado,
                "recusa": self.recusa,
                "etapas_s": self.etapas,
                "linhas": self.linhas,
            },
        )


class _Parser(argparse.ArgumentParser):
    """Uso incorreto vira recusa com texto fixo: o argparse repetiria o valor recebido."""

    def error(self, message: str) -> NoReturn:
        raise _Recusa("uso_invalido", USO)


def _parser() -> _Parser:
    p = _Parser(
        prog="raio-x catalogo",
        description="Catálogo regional em Parquet versionado (RFB e OSM).",
        allow_abbrev=False,
    )
    sub = p.add_subparsers(dest="acao", required=True)
    pasta = "pasta do catálogo (raiz das versões)"
    i = sub.add_parser(
        "importar",
        help="importa a RFB e o OSM e publica uma versão só",
        allow_abbrev=False,
    )
    i.add_argument("--raiz", help=pasta)
    i.add_argument(
        "--rfb",
        help="pasta com os arquivos da RFB (Empresas*, Estabelecimentos*, Cnaes*, "
        "Municipios*, Naturezas*; .csv ou .zip)",
    )
    i.add_argument("--osm", help="extrato regional do OSM (.osm.pbf ou .osm)")
    i.add_argument("--versao-rfb", help="extração da RFB (por exemplo, o mês)")
    i.add_argument("--versao-osm", help="data do extrato do OSM")
    r = sub.add_parser(
        "reverter",
        help="aponta o ATUAL para a versão anterior válida",
        allow_abbrev=False,
    )
    r.add_argument("--raiz", help=pasta)
    s = sub.add_parser(
        "situacao", help="versão ATUAL, fontes e contagens", allow_abbrev=False
    )
    s.add_argument("--raiz", help=pasta)
    c = sub.add_parser(
        "consultar",
        help="estabelecimentos da versão ATUAL, em JSON paginado",
        allow_abbrev=False,
    )
    c.add_argument("--raiz", help=pasta)
    c.add_argument("--uf")
    c.add_argument("--municipio", help="código do município")
    c.add_argument("--cnae", help="CNAE de 7 dígitos do mapa")
    c.add_argument("--tipo-negocio", help="Tipo de negócio esperado")
    c.add_argument("--situacao-cadastral", help="/".join(SITUACOES_CADASTRAIS))
    c.add_argument("--limite", help=f"1 a {LIMITE_MAXIMO} (padrão {LIMITE_PADRAO})")
    c.add_argument("--apos", help="cursor `proximo` da página anterior")
    return p


# ------------------------------------------------------------------ argumentos


def _exigir(args: argparse.Namespace, *nomes: str) -> None:
    for nome in nomes:
        valor = getattr(args, nome)
        if not isinstance(valor, str) or not valor.strip():
            opcao = "--" + nome.replace("_", "-")
            raise _Recusa("argumento_ausente", f"{opcao} é obrigatório.")


def _limite(texto: str | None) -> int:
    if texto is None:
        return LIMITE_PADRAO
    if _NUMERO.fullmatch(texto):
        # A faixa é conferida pelo tamanho do texto: `int()` recusa, com `ValueError`,
        # texto com mais de 4300 dígitos, e esse erro não é recusa da CLI.
        digitos = texto.lstrip("0")
        if (
            0 < len(digitos) <= len(str(LIMITE_MAXIMO))
            and int(digitos) <= LIMITE_MAXIMO
        ):
            return int(digitos)
    raise _Recusa(
        "limite_invalido", f"--limite deve ser um inteiro de 1 a {LIMITE_MAXIMO}."
    )


def _arquivos_rfb(pasta: Path) -> dict[str, list[Path]]:
    """Arquivos de cada grupo, por nome (`Empresas0.zip`, `Cnaes.csv`...); o resto é ignorado."""
    if not pasta.is_dir():
        raise _Recusa(
            "pasta_rfb_ausente", "a pasta da RFB não existe ou não é uma pasta."
        )
    achados: dict[str, list[Path]] = {grupo: [] for grupo in GRUPOS_RFB}
    for caminho in sorted(pasta.iterdir()):
        grupo = _grupo_rfb(caminho)
        if grupo is None:
            continue
        if caminho.is_symlink() or not caminho.is_file():
            raise _Recusa(
                "arquivo_rfb_invalido",
                f"arquivo de {grupo} da RFB é um link ou não é um arquivo comum.",
            )
        achados[grupo].append(caminho)
    for grupo, caminhos in achados.items():
        if not caminhos:
            raise _Recusa(
                "arquivo_rfb_ausente", f"a pasta da RFB não traz arquivo de {grupo}."
            )
    return achados


def _grupo_rfb(caminho: Path) -> str | None:
    if caminho.suffix.lower() not in EXTENSOES_RFB:
        return None
    nome = caminho.stem.lower()
    for grupo in GRUPOS_RFB:
        resto = nome.removeprefix(grupo)
        if resto != nome and (resto == "" or resto.isdigit()):
            return grupo
    return None


# --------------------------------------------------------------------- recusas


def _fonte_do_problema(tabela: str) -> str:
    """Tabela do problema → fonte da métrica.

    O leitor da RFB nomeia o problema pelo grupo de arquivo (`estabelecimentos`,
    `cnaes`...) e a validação, pela tabela do catálogo; só `ponto_osm` é do OSM.
    """
    return "osm" if tabela == TABELA_PONTO_OSM else "rfb"


def _somar_contagens(contagens: Sequence[ContagemTabela]) -> ContagemTabela:
    motivos: Counter[str] = Counter()
    for contagem in contagens:
        motivos.update(contagem.por_codigo)
    return ContagemTabela(
        problemas=sum(c.problemas for c in contagens),
        linhas=sum(c.linhas for c in contagens),
        por_codigo=dict(sorted(motivos.items())),
    )


def _contar_problemas(erro: LoteRecusado, metrica: Metrica) -> None:
    """Cada fonte recebe a própria contagem completa; a amostra de diagnósticos só informa
    quantos dos problemas dela o erro guarda."""
    por_fonte: dict[str, list[ContagemTabela]] = {}
    for tabela, contagem in erro.contagem.items():
        por_fonte.setdefault(_fonte_do_problema(tabela), []).append(contagem)
    amostra = Counter(_fonte_do_problema(p.tabela) for p in erro.problemas)
    for fonte, contagens in por_fonte.items():
        metrica.recusar(fonte, _somar_contagens(contagens), amostra[fonte])


def _recusa_com_dados(erro: BaseException, metrica: Metrica) -> _Recusa | None:
    """Recusas cuja mensagem vem do erro (códigos e etapas, nunca o valor recebido)."""
    if isinstance(erro, LoteRecusado):
        _contar_problemas(erro, metrica)
        return _Recusa("lote_recusado", str(erro))
    if isinstance(erro, ExtratoInvalido):
        # O extrato inteiro é recusado por um motivo: um problema, sem linha.
        metrica.recusar("osm", ContagemTabela(1, 0, {erro.motivo: 1}), 1)
        return _Recusa("extrato_invalido", str(erro))
    if isinstance(erro, PublicacaoFalhou):
        motivo = f"a publicação falhou na etapa {erro.etapa}; o ATUAL anterior foi preservado."
        if erro.restos:
            motivo += f" {len(erro.restos)} item(ns) criado(s) por ela não puderam ser removidos."
        return _Recusa("publicacao_falhou", motivo)
    if isinstance(erro, ParametroInvalido):
        return _Recusa("parametro_invalido", str(erro))
    return None


def _traduzir(erro: BaseException, metrica: Metrica) -> _Recusa | None:
    """Recusa conhecida do catálogo → texto seguro; `None` para o que não é recusa."""
    if isinstance(erro, _Recusa):
        return erro
    recusa = _recusa_com_dados(erro, metrica)
    if recusa is not None:
        return recusa
    for tipo, (codigo, motivo) in _FALHAS.items():
        if isinstance(erro, tipo):
            return _Recusa(codigo, motivo)
    if isinstance(erro, ErroCatalogo):
        return _Recusa("catalogo_recusou", "o catálogo recusou a operação.")
    if isinstance(erro, OSError):
        return _Recusa(
            "erro_de_es", "falha de leitura ou escrita ao acessar o catálogo."
        )
    return None


# -------------------------------------------------------------------- comandos


def _importar(args: argparse.Namespace, metrica: Metrica) -> dict[str, Any]:
    _exigir(args, "raiz", "rfb", "osm", "versao_rfb", "versao_osm")
    versao_rfb, versao_osm = args.versao_rfb.strip(), args.versao_osm.strip()
    extrato = Path(args.osm)
    if not extrato.is_file():
        raise _Recusa(
            "extrato_ausente", "o extrato do OSM não existe ou não é um arquivo."
        )
    arquivos = _arquivos_rfb(Path(args.rfb))
    with ExitStack() as pilha:
        # O recorte da RFB fica num banco temporário em disco (#184) até o fim da
        # importação: a memória de cada etapa não depende do tamanho da entrada.
        with metrica.etapa("leitura_rfb"):
            recorte = pilha.enter_context(
                recorte_rfb_em_disco(
                    empresas=arquivos["empresas"],
                    estabelecimentos=arquivos["estabelecimentos"],
                    cnaes=arquivos["cnaes"],
                    municipios=arquivos["municipios"],
                    naturezas=arquivos["naturezas"],
                    tamanho_lote=modulo_rfb.TAMANHO_LOTE_PADRAO,
                )
            )
        metrica.fonte(
            "rfb",
            lidas=recorte.estabelecimentos_lidos,
            aceitas=recorte.total,
            recusadas=0,
            problemas=0,
            recusadas_por_motivo={},
            diagnosticos_na_amostra=0,
        )
        with metrica.etapa("leitura_osm"):
            leitura = ler_extrato(extrato, estabelecimentos=recorte.registros())
        pontos, relatorio = leitura.pontos, leitura.relatorio
        # O leitor do OSM só devolve os objetos aceitos: o total lido não é informado (null).
        metrica.fonte(
            "osm",
            lidas=None,
            aceitas=len(pontos),
            recusadas=0,
            problemas=0,
            recusadas_por_motivo={},
            diagnosticos_na_amostra=0,
        )
        with metrica.etapa("publicacao"):
            resultado = publicar(
                args.raiz,
                estabelecimentos=recorte.registros(),
                fonte_estabelecimentos=fonte_rfb(versao_rfb),
                pontos_osm=pontos,
                fonte_pontos_osm=fonte_osm(versao_osm),
            )
        return {
            "versao": resultado.versao,
            "gravou": resultado.gravou,
            "versao_anterior": resultado.versao_anterior,
            "entrada_sha256": resultado.entrada_sha256,
            "linhas": {
                TABELA_ESTABELECIMENTO: recorte.total,
                TABELA_PONTO_OSM: len(pontos),
            },
            # Só contagens (#165): nenhum id, etiqueta nem coordenada de objeto do extrato.
            "relatorio_osm": {
                "pontos_com_site": relatorio.pontos_com_site,
                "sites_descartados": relatorio.sites_descartados,
                "pontos_com_sites_divergentes": relatorio.pontos_com_sites_divergentes,
                "pontos_sem_municipio": relatorio.pontos_sem_municipio,
                "relacoes_descartadas_incompletas": relatorio.relacoes_descartadas_incompletas,
                "relacoes_ignoradas_fora_do_recorte": relatorio.relacoes_ignoradas_fora_do_recorte,
            },
            "codificacao": _codificacao(recorte),
        }


def _codificacao(recorte: RecorteRfb | RecorteEmDisco) -> dict[str, Any]:
    """Contagens de codificação da leitura da RFB (#160): tabela, coluna, motivo e total,
    nunca o conteúdo de um campo."""
    return {
        "ignoradas": [o._asdict() for o in recorte.codificacao_ignorada],
        "descartadas": [o._asdict() for o in recorte.codificacao_descartada],
        "estabelecimentos_sem_empresa_descartada": (
            recorte.estabelecimentos_sem_empresa_descartada
        ),
    }


def _reverter(args: argparse.Namespace, metrica: Metrica) -> dict[str, Any]:
    _exigir(args, "raiz")
    with metrica.etapa("reversao"):
        # As duas versões vêm da mesma operação, sob a trava: uma publicação que entre
        # antes dela não faz `versao` e `revertida` descreverem trocas diferentes.
        revertida, vigente = reverter_versoes(args.raiz)
    return {"versao": vigente, "revertida": revertida}


def _tabela_da_situacao(dados: dict[str, Any]) -> dict[str, Any]:
    campos = ("linhas", "fonte", "versao_fonte", "licenca", "atribuicao", "herdada_de")
    return {campo: dados.get(campo) for campo in campos}


def _situacao(args: argparse.Namespace, metrica: Metrica) -> dict[str, Any]:
    _exigir(args, "raiz")
    with metrica.etapa("leitura"), abrir(args.raiz) as catalogo:
        manifesto = catalogo.manifesto
        tabelas = {
            nome: _tabela_da_situacao(dados)
            for nome, dados in sorted(manifesto["tabelas"].items())
        }
    metrica.fonte("catalogo", lidas=sum(t["linhas"] or 0 for t in tabelas.values()))
    return {
        "versao": manifesto["versao"],
        "versao_anterior": manifesto["versao_anterior"],
        "versao_esquema": manifesto["versao_esquema"],
        "entrada_sha256": manifesto["entrada_sha256"],
        "tabelas": tabelas,
    }


def _filtros(args: argparse.Namespace) -> dict[str, str | None]:
    situacao = args.situacao_cadastral
    if situacao is not None and situacao not in SITUACOES_CADASTRAIS:
        raise _Recusa(
            "situacao_invalida",
            "--situacao-cadastral deve ser " + ", ".join(SITUACOES_CADASTRAIS) + ".",
        )
    return {
        "uf": args.uf,
        "municipio_codigo": args.municipio,
        "cnae": args.cnae,
        "tipo_negocio": args.tipo_negocio,
        "situacao_cadastral": situacao,
    }


def _consultar(args: argparse.Namespace, metrica: Metrica) -> dict[str, Any]:
    _exigir(args, "raiz")
    limite = _limite(args.limite)
    filtros = _filtros(args)
    with metrica.etapa("consulta"), abrir(args.raiz) as catalogo:
        pagina = catalogo.estabelecimentos(**filtros, limite=limite, apos=args.apos)
    metrica.fonte("rfb", devolvidas=len(pagina.itens))
    return {
        "versao": pagina.versao,
        "itens": [asdict(item) for item in pagina.itens],
        "proximo": pagina.proximo,
    }


_COMANDOS: dict[str, Callable[[argparse.Namespace, Metrica], dict[str, Any]]] = {
    "importar": _importar,
    "reverter": _reverter,
    "situacao": _situacao,
    "consultar": _consultar,
}


def _recusar(recusa: _Recusa, metrica: Metrica) -> int:
    metrica.resultado, metrica.recusa = "recusada", recusa.codigo
    print(f"{PREFIXO}{recusa.motivo}", file=sys.stderr)
    return 1


def executar(argv: Sequence[str]) -> int:
    """Roda `raio-x catalogo <argv>`: JSON no stdout, métrica no log, 0 ou 1."""
    try:
        args = _parser().parse_args(list(argv))
    except _Recusa as uso:
        metrica = Metrica("catalogo")
        codigo = _recusar(uso, metrica)
        metrica.emitir()
        return codigo
    metrica = Metrica(args.acao)
    try:
        resultado = _COMANDOS[args.acao](args, metrica)
    except Exception as erro:  # noqa: BLE001 — só o que `_traduzir` reconhece vira recusa.
        recusa = _traduzir(erro, metrica)
        if recusa is None:
            metrica.resultado, metrica.recusa = "falhou", type(erro).__name__
            metrica.emitir()
            raise
        codigo = _recusar(recusa, metrica)
        metrica.emitir()
        return codigo
    metrica.emitir()
    print(json.dumps(resultado, ensure_ascii=False, sort_keys=True))
    return 0
