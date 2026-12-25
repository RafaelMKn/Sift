"""Validação do lote antes de gravar: qualquer problema recusa o lote inteiro.

Cada função devolve os registros normalizados e em ordem de chave, ou levanta
`LoteRecusado`. As mensagens citam linha e campo, nunca o valor recebido.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import Any, NamedTuple

from raio_x.catalogo.erros import ContadorProblemas, LoteRecusado, Problema
from raio_x.catalogo.mapa_cnae import classificar_cnae
from raio_x.catalogo.modelo import (
    PRECISOES_GEO,
    TABELA_ESTABELECIMENTO,
    TABELA_PONTO_OSM,
    TIPOS_OBJETO_OSM,
    UFS_RECORTE,
    FonteTabela,
    dominio_osm,
)

CNPJ = re.compile(r"[0-9]{14}")
CNAE = re.compile(r"[0-9]{7}")
Registro = dict[str, Any]


class _Invalido(Exception):  # noqa: N818 — sinal interno, não é um erro do contrato.
    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


class Coleta:
    """Acumula os problemas; guarda só os primeiros e conta todos, por tabela."""

    def __init__(self) -> None:
        self.problemas: list[Problema] = []
        self.total = 0
        self._contador = ContadorProblemas()

    def adicionar(
        self,
        codigo: str,
        tabela: str,
        linha: int | None = None,
        campo: str | None = None,
    ) -> None:
        self.total += 1
        self._contador.somar(codigo, tabela, linha)
        if len(self.problemas) < LoteRecusado.MAX_PROBLEMAS:
            self.problemas.append(Problema(codigo, tabela, linha, campo))

    def exigir_vazia(self) -> None:
        if self.total:
            raise LoteRecusado(self.problemas, self.total, self._contador.contagem())


# ------------------------------------------------------------------ campos


def _texto(obrigatorio: bool) -> Callable[[object], str | None]:
    def validar(valor: object) -> str | None:
        if valor is not None and not isinstance(valor, str):
            raise _Invalido("formato_invalido")
        texto = valor.strip() if valor else ""
        if texto:
            return texto
        if obrigatorio:
            raise _Invalido("campo_obrigatorio_ausente")
        return None

    return validar


def _padrao(
    regex: re.Pattern[str], obrigatorio: bool = True
) -> Callable[[object], str | None]:
    texto = _texto(obrigatorio)

    def validar(valor: object) -> str | None:
        achado = texto(valor)
        if achado is not None and not regex.fullmatch(achado):
            raise _Invalido("formato_invalido")
        return achado

    return validar


def _dominio(
    permitidos: Iterable[str], codigo: str, obrigatorio: bool = True
) -> Callable[[object], str | None]:
    texto = _texto(obrigatorio)
    validos = frozenset(permitidos)

    def validar(valor: object) -> str | None:
        achado = texto(valor)
        if achado is not None and achado not in validos:
            raise _Invalido(codigo)
        return achado

    return validar


def _booleano(valor: object) -> bool:
    if valor is None:
        raise _Invalido("campo_obrigatorio_ausente")
    if not isinstance(valor, bool):
        raise _Invalido("formato_invalido")
    return valor


def _coordenada(limite: float, obrigatoria: bool) -> Callable[[object], float | None]:
    def validar(valor: object) -> float | None:
        if valor is None:
            if obrigatoria:
                raise _Invalido("campo_obrigatorio_ausente")
            return None
        if isinstance(valor, bool) or not isinstance(valor, int | float):
            raise _Invalido("formato_invalido")
        numero = float(valor)
        if not math.isfinite(numero) or abs(numero) > limite:
            raise _Invalido("formato_invalido")
        return numero

    return validar


def _secundarios(valor: object) -> list[str]:
    if valor is None:
        return []
    if not isinstance(valor, list | tuple):
        raise _Invalido("formato_invalido")
    if not all(isinstance(c, str) and CNAE.fullmatch(c) for c in valor):
        raise _Invalido("formato_invalido")
    return sorted(set(valor))


def _inteiro_positivo(valor: object) -> int:
    if valor is None:
        raise _Invalido("campo_obrigatorio_ausente")
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 1:
        raise _Invalido("formato_invalido")
    return valor


def _dominio_osm(valor: object) -> str | None:
    if valor is None:
        return None
    if not isinstance(valor, str) or dominio_osm(valor) != valor:
        raise _Invalido("formato_invalido")
    return valor


def _etiquetas(valor: object) -> str:
    if valor is None:
        raise _Invalido("campo_obrigatorio_ausente")
    if not isinstance(valor, Mapping):
        raise _Invalido("formato_invalido")
    if not all(
        isinstance(k, str) and k and isinstance(v, str) for k, v in valor.items()
    ):
        raise _Invalido("formato_invalido")
    return json.dumps(
        dict(valor), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


Campos = tuple[tuple[str, Callable[[object], Any]], ...]

CAMPOS_ESTABELECIMENTO: Campos = (
    ("cnpj", _padrao(CNPJ)),
    ("nome_empresarial", _texto(True)),
    ("nome_fantasia", _texto(False)),
    ("cnae_principal", _padrao(CNAE)),
    ("cnaes_secundarios", _secundarios),
    ("natureza_juridica", _texto(True)),
    ("empresario_individual", _booleano),
    ("situacao_cadastral", _texto(True)),
    ("uf", _dominio(UFS_RECORTE, "uf_fora_do_recorte")),
    ("municipio_codigo", _texto(True)),
    ("municipio_nome", _texto(True)),
    ("latitude", _coordenada(90.0, False)),
    ("longitude", _coordenada(180.0, False)),
    ("precisao_geo", _dominio(PRECISOES_GEO, "valor_fora_do_dominio")),
    ("tipo_negocio_esperado", _texto(False)),
    ("situacao_decisao_cnae", _texto(True)),
)

CAMPOS_PONTO_OSM: Campos = (
    ("osm_id", _inteiro_positivo),
    ("tipo_objeto", _dominio(TIPOS_OBJETO_OSM, "valor_fora_do_dominio")),
    ("nome", _texto(False)),
    ("etiquetas", _etiquetas),
    ("latitude", _coordenada(90.0, True)),
    ("longitude", _coordenada(180.0, True)),
    ("uf", _dominio(UFS_RECORTE, "uf_fora_do_recorte", obrigatorio=False)),
    ("municipio_codigo", _texto(False)),
    ("municipio_nome", _texto(False)),
    ("dominio", _dominio_osm),
)


def _validar_campos(
    registro: Mapping[str, object],
    campos: Campos,
    coleta: Coleta,
    tabela: str,
    linha: int,
) -> tuple[Registro, set[str]]:
    saida: Registro = {}
    invalidos: set[str] = set()
    for nome, validar in campos:
        try:
            saida[nome] = validar(registro.get(nome))
        except _Invalido as erro:
            coleta.adicionar(erro.codigo, tabela, linha, nome)
            invalidos.add(nome)
    return saida, invalidos


# ------------------------------------------------------ regras entre campos


def _conferir_cnae(
    saida: Registro, invalidos: set[str], coleta: Coleta, linha: int
) -> None:
    if invalidos & {"cnae_principal", "cnaes_secundarios"}:
        return
    tabela = TABELA_ESTABELECIMENTO
    classe = classificar_cnae(saida["cnae_principal"], saida["cnaes_secundarios"])
    if classe is None:
        coleta.adicionar("cnae_fora_do_mapa", tabela, linha, "cnae_principal")
        return
    if "tipo_negocio_esperado" not in invalidos and (
        saida["tipo_negocio_esperado"] != classe.tipo_negocio
    ):
        coleta.adicionar(
            "classificacao_divergente", tabela, linha, "tipo_negocio_esperado"
        )
    if "situacao_decisao_cnae" not in invalidos and (
        saida["situacao_decisao_cnae"] != classe.situacao_decisao
    ):
        coleta.adicionar(
            "classificacao_divergente", tabela, linha, "situacao_decisao_cnae"
        )


def _conferir_geografia(
    saida: Registro, invalidos: set[str], coleta: Coleta, linha: int
) -> None:
    if invalidos & {"precisao_geo", "latitude", "longitude"}:
        return
    tabela = TABELA_ESTABELECIMENTO
    coordenadas = {"latitude": saida["latitude"], "longitude": saida["longitude"]}
    if saida["precisao_geo"] == "indisponivel":
        if any(v is not None for v in coordenadas.values()):
            coleta.adicionar("geografia_incoerente", tabela, linha, "precisao_geo")
        return
    for campo, valor in coordenadas.items():
        if valor is None:
            coleta.adicionar("geografia_incoerente", tabela, linha, campo)


# --------------------------------------------------------------- tabelas


def _percorrer_em_fluxo(
    registros: Iterable[object],
    campos: Campos,
    tabela: str,
    coleta: Coleta,
    conferir: Callable[[Registro, set[str], Coleta, int], None],
) -> Iterator[Registro]:
    """Valida os registros um a um, na ordem de entrada, sem guardar nenhum (#184).

    O que cada registro tem de errado vai para `coleta`; o registro normalizado sai com
    `_linha` (1 = primeiro) e `_valida`. O lote vazio é um problema da tabela, levantado
    quando o fluxo termina.
    """
    lidos = 0
    for linha, registro in enumerate(registros, start=1):
        lidos += 1
        if not isinstance(registro, Mapping):
            coleta.adicionar("registro_invalido", tabela, linha)
            continue
        normalizado, invalidos = _validar_campos(
            registro, campos, coleta, tabela, linha
        )
        conferir(normalizado, invalidos, coleta, linha)
        normalizado["_linha"] = linha
        yield normalizado
    if not lidos:
        coleta.adicionar("lote_vazio", tabela)


def _percorrer(
    registros: Iterable[object],
    campos: Campos,
    tabela: str,
    coleta: Coleta,
    conferir: Callable[[Registro, set[str], Coleta, int], None],
) -> list[Registro]:
    return list(_percorrer_em_fluxo(registros, campos, tabela, coleta, conferir))


def _sem_repeticao(
    registros: list[Registro],
    chave: Callable[[Registro], Any],
    codigo: str,
    campo: str,
    tabela: str,
    coleta: Coleta,
) -> None:
    vistas: set[Any] = set()
    for registro in registros:
        if campo in registro and registro.get("_valida", True):
            valor = chave(registro)
            if valor in vistas:
                coleta.adicionar(codigo, tabela, registro["_linha"], campo)
            vistas.add(valor)


def _conferir_estabelecimento(
    saida: Registro, invalidos: set[str], coleta: Coleta, linha: int
) -> None:
    _conferir_cnae(saida, invalidos, coleta, linha)
    _conferir_geografia(saida, invalidos, coleta, linha)
    saida["_valida"] = "cnpj" not in invalidos


def _conferir_ponto(
    saida: Registro, invalidos: set[str], coleta: Coleta, linha: int
) -> None:
    # Preserve a entrada canônica de versões anteriores (#184). A coluna
    # opcional ausente no NDJSON é lida como NULL pelo esquema do DuckDB.
    if saida.get("dominio") is None:
        saida.pop("dominio", None)
    saida["_valida"] = not invalidos & {"osm_id", "tipo_objeto"}


def _finalizar(
    registros: list[Registro], ordem: Callable[[Registro], Any]
) -> list[Registro]:
    ordenados = sorted(registros, key=ordem)
    for registro in ordenados:
        registro.pop("_linha", None)
        registro.pop("_valida", None)
    return ordenados


def normalizar_estabelecimentos(
    registros: Iterable[object], coleta: Coleta
) -> list[Registro]:
    """Valida e normaliza a tabela da RFB; os problemas vão para `coleta`."""
    tabela = TABELA_ESTABELECIMENTO
    saida = _percorrer(
        registros, CAMPOS_ESTABELECIMENTO, tabela, coleta, _conferir_estabelecimento
    )
    _sem_repeticao(saida, lambda r: r["cnpj"], "cnpj_repetido", "cnpj", tabela, coleta)
    return _finalizar(saida, lambda r: r.get("cnpj", ""))


def normalizar_pontos_osm(
    registros: Iterable[object], coleta: Coleta
) -> list[Registro]:
    """Valida e normaliza a tabela do OSM; os problemas vão para `coleta`."""
    tabela = TABELA_PONTO_OSM
    saida = _percorrer(registros, CAMPOS_PONTO_OSM, tabela, coleta, _conferir_ponto)
    _sem_repeticao(
        saida,
        lambda r: (r["tipo_objeto"], r["osm_id"]),
        "ponto_repetido",
        "osm_id",
        tabela,
        coleta,
    )
    for registro in saida:
        if "etiquetas" in registro:
            registro["etiquetas_json"] = registro.pop("etiquetas")
    return _finalizar(saida, lambda r: (r.get("tipo_objeto", ""), r.get("osm_id", 0)))


class RegistroNormalizado(NamedTuple):
    """Registro validado do fluxo: posição na entrada, chave de ordem e o registro final.

    `chave` é o texto que ordena a tabela (o CNPJ; ou o tipo do objeto e o id, com o id
    preenchido com zeros) e é `None` quando a chave do registro é inválida: um registro
    assim já gerou problema e o lote será recusado.
    """

    linha: int
    chave: str | None
    registro: Registro


def _chave_estabelecimento(registro: Registro) -> str | None:
    return registro["cnpj"] if registro.get("_valida") and "cnpj" in registro else None


def _chave_ponto(registro: Registro) -> str | None:
    if not registro.get("_valida"):
        return None
    return f"{registro['tipo_objeto']}\x00{registro['osm_id']:030d}"


def _final_estabelecimento(registro: Registro) -> Registro:
    return {k: v for k, v in registro.items() if k not in {"_linha", "_valida"}}


def _final_ponto(registro: Registro) -> Registro:
    final = _final_estabelecimento(registro)
    if "etiquetas" in final:
        final["etiquetas_json"] = final.pop("etiquetas")
    return final


_FLUXOS: dict[str, tuple[Campos, Any, Any, Any]] = {
    TABELA_ESTABELECIMENTO: (
        CAMPOS_ESTABELECIMENTO,
        _conferir_estabelecimento,
        _chave_estabelecimento,
        _final_estabelecimento,
    ),
    TABELA_PONTO_OSM: (
        CAMPOS_PONTO_OSM,
        _conferir_ponto,
        _chave_ponto,
        _final_ponto,
    ),
}


def normalizar_em_fluxo(
    tabela: str, registros: Iterable[object], coleta: Coleta
) -> Iterator[RegistroNormalizado]:
    """Valida e normaliza uma tabela registro a registro, sem guardá-la em memória (#184).

    Faz o mesmo que `normalizar_estabelecimentos` e `normalizar_pontos_osm`, com as mesmas
    regras e os mesmos problemas em `coleta`, menos duas coisas que precisam da tabela
    inteira: a ordenação por chave e o registro repetido. Quem consome o fluxo guarda as
    chaves (em disco), ordena e levanta `cnpj_repetido` ou `ponto_repetido` pela linha.
    """
    campos, conferir, chave, final = _FLUXOS[tabela]
    for normalizado in _percorrer_em_fluxo(registros, campos, tabela, coleta, conferir):
        yield RegistroNormalizado(
            normalizado["_linha"], chave(normalizado), final(normalizado)
        )


def validar_estabelecimentos(registros: Iterable[object]) -> list[Registro]:
    """Valida o lote da RFB: devolve os registros ou levanta `LoteRecusado`."""
    coleta = Coleta()
    saida = normalizar_estabelecimentos(registros, coleta)
    coleta.exigir_vazia()
    return saida


def validar_pontos_osm(registros: Iterable[object]) -> list[Registro]:
    """Valida o lote do OSM: devolve os registros ou levanta `LoteRecusado`."""
    coleta = Coleta()
    saida = normalizar_pontos_osm(registros, coleta)
    coleta.exigir_vazia()
    return saida


def validar_fonte(tabela: str, fonte: FonteTabela | None, coleta: Coleta) -> None:
    """A tabela com dados precisa declarar fonte, versão, licença e atribuição."""
    if fonte is None:
        coleta.adicionar("fonte_incompleta", tabela)
        return
    for campo in ("fonte", "versao_fonte", "licenca", "atribuicao"):
        valor = getattr(fonte, campo)
        if not isinstance(valor, str) or not valor.strip():
            coleta.adicionar("fonte_incompleta", tabela, None, campo)
