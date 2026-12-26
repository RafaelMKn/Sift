"""Leitor local do CSV sintético do CNES (#304). Sem adaptador, carga ou descoberta."""

import csv
import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date

from raio_x.catalogo.erros import ParametroInvalido
from raio_x.empresas import IdentidadeInvalida, normalizar_cnpj

_OBRIGATORIAS = (
    "CO_CNES",
    "NU_CNPJ",
    "NU_CNPJ_MANTENEDORA",
    "NO_RAZAO_SOCIAL",
    "NO_FANTASIA",
    "TP_UNIDADE",
    "CO_IBGE",
    "CO_UF",
    "CO_NATUREZA_JUR",
)
_CONJUNTO = "https://dados.gov.br/dados/conjuntos-dados/cnes-cadastro-nacional-de-estabelecimentos-de-saude"


@dataclass(frozen=True, slots=True)
class EstabelecimentoCNES:
    """Códigos como texto para preservar zeros. Os nomes dependem da natureza jurídica."""

    codigo_cnes: str | None
    cnpj: str
    razao_social: str | None
    nome_fantasia: str | None
    tipo_unidade: str | None
    municipio: str | None
    uf: str | None
    natureza_juridica: str | None
    data_arquivo: date
    credito: str = field(init=False, default="Fonte: CNES, Ministério da Saúde")
    link: str = field(init=False, default=_CONJUNTO)


def _colunas(linha: bytes) -> list[str]:
    # Uma linha física por registro. Aspas abertas não consomem a linha seguinte.
    return next(csv.reader([linha.decode("utf-8")], delimiter=";", strict=True))


def _cabecalho(linha: bytes) -> tuple[int, dict[str, int]]:
    try:
        nomes = _colunas(linha.removeprefix(b"\xef\xbb\xbf"))
    except (UnicodeDecodeError, csv.Error):
        nomes = []
    if any(nomes.count(c) != 1 for c in _OBRIGATORIAS):
        raise ParametroInvalido("Cabeçalho do CNES inválido ou incompleto.")
    return len(nomes), {c: nomes.index(c) for c in _OBRIGATORIAS}


def _cnpj(proprio: str, mantenedora: str, descartes: Counter[str]) -> str | None:
    if not proprio:
        descartes["so_mantenedora" if mantenedora else "cnpj_ausente"] += 1
        return None
    try:
        return normalizar_cnpj(proprio)
    except IdentidadeInvalida:
        numero = re.sub(r"[.\s/-]", "", proprio)
        descartes["cpf" if re.fullmatch(r"[0-9]{11}", numero) else "cnpj_invalido"] += 1
        return None


def _codigo(valor: str, limite: int) -> str | None:
    if len(valor) <= limite and valor.isascii() and valor.isdecimal():
        return valor
    return None


def _nome(valor: str, natureza: str | None) -> str | None:
    # Só a limitada é reconhecida como não individual neste recorte sintético.
    # Um contato ou CPF deslocado para uma coluna de nome também não pode sair.
    if natureza != "2062" or "@" in valor or sum(c.isdecimal() for c in valor) >= 8:
        return None
    return valor or None


def _registro(
    campos: dict[str, str], cnpj: str, data_arquivo: date
) -> EstabelecimentoCNES:
    natureza = campos["CO_NATUREZA_JUR"]
    codigo = (
        natureza.replace("-", "")
        if re.fullmatch(r"[0-9]{3}-?[0-9]", natureza)
        else None
    )
    return EstabelecimentoCNES(
        codigo_cnes=_codigo(campos["CO_CNES"], 7),
        cnpj=cnpj,
        razao_social=_nome(campos["NO_RAZAO_SOCIAL"], codigo),
        nome_fantasia=_nome(campos["NO_FANTASIA"], codigo),
        tipo_unidade=_codigo(campos["TP_UNIDADE"], 2),
        municipio=_codigo(campos["CO_IBGE"], 7),
        uf=_codigo(campos["CO_UF"], 2),
        natureza_juridica=codigo,
        data_arquivo=data_arquivo,
    )


def ler_cnes(
    linhas: Iterable[bytes], *, data_arquivo: date, descartes: Counter[str]
) -> Iterator[EstabelecimentoCNES]:
    """Consome um CSV binário UTF-8, uma linha por vez, sem fechar o arquivo do chamador.

    Na primeira iteração, data ou cabeçalho inválido levanta ParametroInvalido.
    Depois, cada recusa incrementa um único código em descartes, sem guardar a linha.
    """
    if type(data_arquivo) is not date:
        raise ParametroInvalido("Data do arquivo do CNES inválida.")
    arquivo = iter(linhas)
    largura, posicoes = _cabecalho(next(arquivo, b""))
    for linha in arquivo:
        try:
            valores = _colunas(linha)
        except UnicodeDecodeError:
            descartes["codificacao_invalida"] += 1
            continue
        except csv.Error:
            descartes["linha_invalida"] += 1
            continue
        if len(valores) != largura:
            descartes["linha_invalida"] += 1
            continue
        campos = {nome: valores[i].strip() for nome, i in posicoes.items()}
        cnpj = _cnpj(campos["NU_CNPJ"], campos["NU_CNPJ_MANTENEDORA"], descartes)
        if cnpj:
            yield _registro(campos, cnpj, data_arquivo)
