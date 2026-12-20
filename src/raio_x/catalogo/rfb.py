"""Importador do recorte RJ dos dados abertos do CNPJ (#33, parte 2; #113).

Lê, em lotes, os arquivos da RFB no layout publicado em
`https://www.gov.br/receitafederal/dados/cnpj-metadados.pdf` (empresas,
estabelecimentos e as tabelas de domínio de CNAEs, municípios e naturezas
jurídicas), aplica o recorte do Beta e entrega o lote ao `publicar` do catálogo.

- O quadro de sócios não é lido: nenhuma função daqui recebe ou abre esse arquivo.
- Filtro: UF do recorte e CNAE do mapa (`classificar_cnae`: principal `principal` ou
  `ambos`; secundário só `ambos`). Toda situação cadastral é importada e gravada.
- Arquivo malformado ou com codificação inesperada recusa a importação inteira com
  `LoteRecusado`, antes de qualquer escrita no catálogo.
- Codificação (#160): NUL, UTF-8 válido com acento e caractere de controle C1 são
  verificados por campo, e só nos campos que a leitura acessa (sem lista de colunas à
  parte). Em campo não lido a linha segue e o problema é contado; em campo lido a linha é
  descartada e contada, e a carga segue. Um teto recusa o arquivo na codificação errada
  (`codificacao_inesperada`): mais de 0,01% das linhas de uma tabela descartadas, ou NUL
  ou UTF-8 nas primeiras 1.000 linhas de um arquivo. O relatório só traz contagens.
- Geolocalização indisponível até a #111 decidir a fonte dos centroides (P9).
- LGPD (#129, #213): no nome empresarial e no nome fantasia do empresário individual
  (natureza 2135), a sequência de 9, 10 ou 11 dígitos (contígua ou com `.`, `-`, espaço ou
  `/` entre os dígitos; `mascarar_cpf_no_nome`) é trocada por uma máscara fixa antes de o
  registro chegar ao `publicar`. O resto do nome sai como entrou: de 1 a 8 dígitos, o CNPJ
  e o número de 12 dígitos ou mais não mudam, salvo as duas exceções da #129 para o CPF no
  formato antigo (`<CPF>-5` e o CPF separado do vizinho por espaço), descritas em
  `mascarar_cpf_no_nome`.

Memória (#184): cada arquivo é lido em lotes de `tamanho_lote` registros e o que a leitura
acha vai para um banco SQLite temporário em disco (`disco.py`), em lotes, sem acumular
listas nem dicionários do arquivo inteiro. Na memória ficam só o lote da vez, as tabelas de
domínio (milhares de linhas), dois mapas de bits de tamanho fixo (os CNPJ básicos do
recorte e as empresas já aceitas) e as contagens. A etapa devolve um `RecorteEmDisco`, que
entrega os registros um a um para o `publicar`; a pasta temporária some quando o recorte é
fechado. `ler_recorte_rfb` continua devolvendo o recorte inteiro em memória, para entradas
pequenas e para os testes.
"""

from __future__ import annotations

import csv
import json
import re
import sqlite3
import zipfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from functools import partial
from itertools import islice
from pathlib import Path
from typing import IO, Any, NamedTuple

from raio_x.catalogo import disco
from raio_x.catalogo.erros import LoteRecusado, ParametroInvalido, Problema
from raio_x.catalogo.mapa_cnae import MAPA_CNAE, Classificacao, classificar_cnae
from raio_x.catalogo.modelo import UFS_RECORTE, fonte_rfb
from raio_x.catalogo.publicacao import ResultadoPublicacao, publicar
from raio_x.catalogo.validacao import CNAE, Coleta

TAMANHO_LOTE_PADRAO = 50_000

# Natureza jurídica "Empresário (Individual)" da tabela de naturezas jurídicas.
NATUREZA_EMPRESARIO_INDIVIDUAL = "2135"

# Máscara fixa do CPF no nome empresarial (#129): nenhum dígito, então nada do número
# original sobrevive nem somado a outro campo.
CPF_MASCARA = "***.***.***-**"

# Dígito é só `[0-9]` (ASCII): a decodificação ISO-8859-1 não produz outros algarismos
# decimais, e `¹ ² ³` (nem dígito de outro sistema) não formam um número. Cadeia é uma
# sequência de dígitos unidos, dois a dois, por no máximo um separador (`.`, `-`, espaço ou
# `/`). A cadeia vale INTEIRA, nas duas pontas: de 9 a 11 dígitos vira a máscara; de 12 em
# diante fica como está, inteira (#213). A ordem das alternativas importa: o CNPJ (14
# dígitos, com ou sem pontuação) é reconhecido antes, para não ser tratado como número
# pessoal. Depois dele:
# - `cpf`: o CPF no formato antigo da #129 (11 dígitos 3-3-3-2). Para ele, só `.`, `-` e
#   `/` colam um número vizinho à cadeia; o espaço separa dois números, como na #129
#   (rótulo `0001 <CPF>`, `<CPF> <CNPJ>`), então um vizinho por espaço não o protege. Com
#   vizinho colado, ele fica inteiro (L-051). Exceção histórica: `<CPF>-5` (hífen e UM
#   dígito isolado) sai mascarado e o `-5` fica;
# - `numero`: de 9 a 11 dígitos, contíguos ou com um separador (inclusive espaço) entre
#   dois dígitos quaisquer, em qualquer posição do nome e colados ou não a letras, sem
#   dígito nem `<separador><dígito>` nas pontas. Deixa de fora o número de 12 dígitos ou
#   mais e o de 8 ou menos (série, lote, protocolo, ano, "24 Horas").
_SEPARADOR = r"[. /\-]"
_COLA = r"[./-]"
_FIM_DA_CADEIA = rf"(?![0-9])(?!{_SEPARADOR}[0-9])"
_NUMERO_NO_NOME = re.compile(
    r"(?P<cnpj>(?<![0-9])[0-9]{2}\.?[0-9]{3}\.?[0-9]{3}/?[0-9]{4}-?[0-9]{2}(?![0-9]))"
    rf"|(?P<cpf>(?<![0-9])(?<![0-9]{_COLA})"
    r"[0-9]{3}[. ]?[0-9]{3}[. ]?[0-9]{3}[-. ]?[0-9]{2}"
    rf"(?![0-9])(?:(?!{_COLA}[0-9])|(?=-[0-9](?![0-9])(?!{_COLA}[0-9]))))"
    rf"|(?P<numero>(?<![0-9])(?<![0-9]{_SEPARADOR})"
    rf"(?:[0-9]{_SEPARADOR}?){{8,10}}[0-9]{_FIM_DA_CADEIA})"
)

# Código da situação cadastral do layout (01, 2, 3, 4, 08) → situação gravada.
SITUACOES_RFB = {
    1: "nula",
    2: "ativa",
    3: "suspensa",
    4: "inapta",
    8: "baixada",
}

# Nome da tabela nos problemas (`Problema.tabela`), um por arquivo do layout.
T_EMPRESAS = "rfb_empresas"
T_ESTABELECIMENTOS = "rfb_estabelecimentos"
T_CNAES = "rfb_cnaes"
T_MUNICIPIOS = "rfb_municipios"
T_NATUREZAS = "rfb_naturezas"

# Posição dos campos usados (layout da RFB; as demais colunas são ignoradas).
N_COLUNAS_EMPRESAS = 7
E_BASICO, E_RAZAO, E_NATUREZA = 0, 1, 2
N_COLUNAS_ESTABELECIMENTOS = 30
S_BASICO, S_ORDEM, S_DV, S_FANTASIA, S_SITUACAO = 0, 1, 2, 4, 5
S_CNAE_PRINCIPAL, S_CNAE_SECUNDARIA, S_UF, S_MUNICIPIO = 11, 12, 19, 20
N_COLUNAS_DOMINIO = 2

# Conjunto fechado do layout da RFB para a UF do estabelecimento: as 27 UFs e `EX`
# (exterior). Sigla fora dele é campo corrompido, não "UF fora do recorte".
UFS_RFB = frozenset(
    [
        "AC",
        "AL",
        "AM",
        "AP",
        "BA",
        "CE",
        "DF",
        "ES",
        "GO",
        "MA",
        "MG",
        "MS",
        "MT",
        "PA",
        "PB",
        "PE",
        "PI",
        "PR",
        "RJ",
        "RN",
        "RO",
        "RR",
        "RS",
        "SC",
        "SE",
        "SP",
        "TO",
        "EX",
    ]
)

Caminhos = Path | str | Sequence[Path | str]

# Teto de descarte (#160): a carga é recusada se as linhas descartadas por problema de
# codificação passarem de 1 em cada 10.000 linhas lidas da tabela (0,01%). A conta é com
# inteiros: `descartadas * 10_000 > lidas * TETO_DESCARTE_POR_10_MIL`. Tabela com menos de
# 10.000 linhas não tolera nenhum descarte.
TETO_DESCARTE_POR_10_MIL = 1
# Nas primeiras linhas de cada arquivo, qualquer NUL ou UTF-8 válido com acento recusa a
# carga: é o sinal de arquivo inteiro na codificação errada.
LINHAS_DA_AMOSTRA = 1000

# Motivos do problema de codificação num campo, na ordem de precedência.
M_NUL, M_UTF8, M_C1 = "nul", "utf8", "c1"

# Linha que merece olhar campo a campo: NUL, caractere C1 ou um par que pode ser UTF-8
# (byte de abertura e byte de continuação). Texto ISO-8859-1 comum quase nunca casa.
_SUSPEITA = re.compile("[\x00\x80-\x9f]|[\xc2-\xf4][\x80-\xbf]")
_C1 = re.compile("[\x80-\x9f]")


class _Recusa(Exception):  # noqa: N818 — sinal interno, vira `LoteRecusado`.
    def __init__(self, codigo: str, tabela: str, linha: int | None = None) -> None:
        super().__init__(codigo)
        self.problema = Problema(codigo, tabela, linha)


class OcorrenciaCodificacao(NamedTuple):
    """Campos com problema de codificação: só a contagem, nunca o conteúdo.

    `coluna` é a posição a partir de 0, a mesma das constantes `E_*` e `S_*`; `motivo` é
    `nul`, `utf8` ou `c1`; `total` conta campos dessa tabela, coluna e motivo.
    """

    tabela: str
    coluna: int
    motivo: str
    total: int


@dataclass(frozen=True)
class RecorteRfb:
    """O recorte lido: registros prontos para `publicar` e contagens da leitura.

    `nomes_mascarados` conta os campos de nome (empresarial e fantasia) em que a máscara
    do CPF foi aplicada; cada campo conta uma vez. Codificação (#160):
    `codificacao_ignorada` traz os campos com problema que a leitura não usou (a linha
    segue); `codificacao_descartada` traz, por linha descartada, o campo que a descartou
    (um por linha); `estabelecimentos_sem_empresa_descartada` conta os estabelecimentos
    do recorte que saíram porque a linha da empresa foi descartada.
    """

    estabelecimentos: tuple[dict[str, Any], ...]
    estabelecimentos_lidos: int
    lotes_lidos: int
    maior_lote: int
    nomes_mascarados: int = 0
    codificacao_ignorada: tuple[OcorrenciaCodificacao, ...] = ()
    codificacao_descartada: tuple[OcorrenciaCodificacao, ...] = ()
    estabelecimentos_sem_empresa_descartada: int = 0


class _CampoRuim(Exception):  # noqa: N818 — sinal interno de descarte da linha.
    def __init__(self, coluna: int, motivo: str) -> None:
        super().__init__(motivo)
        self.coluna = coluna
        self.motivo = motivo
        self.chave: str | None = None


class _RegistroComProblema:
    """Registro com problema de codificação em algum campo.

    Ler um campo com problema levanta `_CampoRuim` e a linha é descartada. A recusa fica
    no acesso, então o conjunto de campos verificados é o dos que o código lê, e não uma
    lista paralela. Só registros com problema usam esta classe; os demais seguem como
    `list[str]`. Os campos com problema que ninguém leu são os ignorados.
    """

    __slots__ = ("_campos", "problemas")

    def __init__(self, campos: list[str], problemas: dict[int, str]) -> None:
        self._campos = campos
        self.problemas = problemas

    def __len__(self) -> int:
        return len(self._campos)

    def __getitem__(self, indice: int) -> str:
        motivo = self.problemas.get(indice)
        if motivo is not None:
            raise _CampoRuim(indice, motivo)
        return self._campos[indice]


_Campos = list[str] | _RegistroComProblema


def _motivo_do_campo(campo: str) -> str | None:
    """Motivo do problema de codificação no campo (lido como ISO-8859-1), se houver."""
    if "\x00" in campo:
        return M_NUL
    if campo.isascii():
        return None
    try:
        campo.encode("iso-8859-1").decode("utf-8")
    except UnicodeDecodeError:
        return M_C1 if _C1.search(campo) else None
    return M_UTF8


def _problemas_do_registro(campos: list[str]) -> dict[int, str]:
    problemas: dict[int, str] = {}
    for coluna, campo in enumerate(campos):
        motivo = _motivo_do_campo(campo)
        if motivo is not None:
            problemas[coluna] = motivo
    return problemas


class _Contagem:
    def __init__(self, tamanho_lote: int) -> None:
        self.tamanho_lote = tamanho_lote
        self.lotes = 0
        self.maior_lote = 0
        self.ignoradas: dict[tuple[str, int, str], int] = {}
        self.descartadas: dict[tuple[str, int, str], int] = {}
        self.linhas_descartadas: dict[str, int] = {}

    def lote(self, tamanho: int) -> None:
        self.lotes += 1
        self.maior_lote = max(self.maior_lote, tamanho)

    def ignorar(
        self, tabela: str, registro: _RegistroComProblema, exceto: int | None = None
    ) -> None:
        for coluna, motivo in registro.problemas.items():
            if coluna != exceto:
                chave = (tabela, coluna, motivo)
                self.ignoradas[chave] = self.ignoradas.get(chave, 0) + 1

    def descartar(
        self, tabela: str, registro: _RegistroComProblema, causa: _CampoRuim
    ) -> None:
        chave = (tabela, causa.coluna, causa.motivo)
        self.descartadas[chave] = self.descartadas.get(chave, 0) + 1
        self.linhas_descartadas[tabela] = self.linhas_descartadas.get(tabela, 0) + 1
        self.ignorar(tabela, registro, exceto=causa.coluna)

    def conferir_teto(self, tabela: str, lidas: int) -> None:
        descartadas = self.linhas_descartadas.get(tabela, 0)
        if descartadas * 10_000 > lidas * TETO_DESCARTE_POR_10_MIL:
            raise _Recusa("codificacao_inesperada", tabela)

    @staticmethod
    def _relatorio(
        contagem: dict[tuple[str, int, str], int],
    ) -> tuple[OcorrenciaCodificacao, ...]:
        return tuple(
            OcorrenciaCodificacao(t, c, m, n)
            for (t, c, m), n in sorted(contagem.items())
        )

    def relatorio_ignoradas(self) -> tuple[OcorrenciaCodificacao, ...]:
        return self._relatorio(self.ignoradas)

    def relatorio_descartadas(self) -> tuple[OcorrenciaCodificacao, ...]:
        return self._relatorio(self.descartadas)


class _LinhasSuspeitas:
    """Estado da leitura de um arquivo, compartilhado entre o leitor de linhas e o de registros.

    `total` conta as linhas lidas até agora que pedem olhar campo a campo (para marcar o
    registro). `inicio_do_registro` é a linha física em que começa o registro que o leitor
    de CSV está montando: uma recusa da amostra cita essa linha, não a da continuação.
    """

    def __init__(self) -> None:
        self.total = 0
        self.inicio_do_registro = 1


# ------------------------------------------------------------------ leitura


@contextmanager
def _abrir_binario(caminho: Path, tabela: str) -> Iterator[IO[bytes]]:
    """Abre o arquivo da RFB; `.zip` precisa ter um único arquivo dentro."""
    try:
        if caminho.suffix.lower() == ".zip":
            with zipfile.ZipFile(caminho) as pacote:
                membros = [i for i in pacote.infolist() if not i.is_dir()]
                if len(membros) != 1:
                    raise _Recusa("zip_com_mais_de_um_arquivo", tabela)
                with pacote.open(membros[0]) as interno:
                    yield interno
        else:
            with caminho.open("rb") as aberto:
                yield aberto
    except FileNotFoundError:
        raise _Recusa("arquivo_ausente", tabela) from None
    except (OSError, zipfile.BadZipFile, zipfile.LargeZipFile):
        raise _Recusa("arquivo_ilegivel", tabela) from None


def _decodificar(bruta: bytes, tabela: str, linha: int, inicio: int) -> str:
    """Lê a linha como ISO-8859-1, a codificação dos arquivos publicados.

    Nas primeiras `LINHAS_DA_AMOSTRA` linhas do arquivo, NUL (UTF-16/32) ou UTF-8 válido
    com acento (inclusive com BOM) recusam a carga: é o sinal de arquivo inteiro na
    codificação errada. Depois delas, e para C1, quem decide é o campo (`_CampoRuim`):
    em texto ISO-8859-1 um byte isolado fora do padrão é sujeira do dado, não prova de
    arquivo em outra codificação (#160). `linha` é a linha física (decide se está na
    amostra); a recusa cita `inicio`, a linha em que o registro começa.
    """
    if linha <= LINHAS_DA_AMOSTRA:
        if b"\x00" in bruta:
            raise _Recusa("codificacao_inesperada", tabela, inicio)
        if not bruta.isascii():
            try:
                bruta.decode("utf-8")
            except UnicodeDecodeError:
                pass
            else:
                raise _Recusa("codificacao_inesperada", tabela, inicio)
    return bruta.decode("iso-8859-1")


def _linhas_texto(
    binario: IO[bytes], tabela: str, suspeitas: _LinhasSuspeitas
) -> Iterator[str]:
    for numero, bruta in enumerate(binario, start=1):
        texto = _decodificar(bruta, tabela, numero, suspeitas.inicio_do_registro)
        if (not bruta.isascii() or b"\x00" in bruta) and _SUSPEITA.search(texto):
            suspeitas.total += 1
        yield texto


def _registros(
    leitor: Any, suspeitas: _LinhasSuspeitas, tabela: str
) -> Iterator[_Campos]:
    """Os registros do CSV; o que tem campo com problema de codificação é marcado.

    Nas primeiras `LINHAS_DA_AMOSTRA` linhas, NUL ou UTF-8 em qualquer campo, lido ou não,
    recusa a carga. Um registro entre aspas pode ocupar várias linhas físicas; ele conta
    pela linha em que começa, não pela em que fecha (`leitor.line_num`).
    """
    anterior = suspeitas.total
    fim_anterior = 0
    for registro in leitor:
        inicio, fim_anterior = fim_anterior + 1, leitor.line_num
        suspeitas.inicio_do_registro = fim_anterior + 1
        if suspeitas.total != anterior:
            anterior = suspeitas.total
            problemas = _problemas_do_registro(registro)
            if problemas:
                if inicio <= LINHAS_DA_AMOSTRA and any(
                    m != M_C1 for m in problemas.values()
                ):
                    raise _Recusa("codificacao_inesperada", tabela, inicio)
                yield _RegistroComProblema(registro, problemas)
                continue
        yield registro


def _lotes_do_arquivo(
    caminho: Path, tabela: str, colunas: int, tamanho_lote: int
) -> Iterator[list[_Campos]]:
    with _abrir_binario(caminho, tabela) as binario:
        suspeitas = _LinhasSuspeitas()
        leitor = csv.reader(
            _linhas_texto(binario, tabela, suspeitas),
            delimiter=";",
            quotechar='"',
            strict=True,
        )
        registros = _registros(leitor, suspeitas, tabela)
        try:
            while lote := list(islice(registros, tamanho_lote)):
                lote = [linha for linha in lote if linha]
                if any(len(linha) != colunas for linha in lote):
                    raise _Recusa("colunas_inesperadas", tabela)
                yield lote
        except csv.Error:
            raise _Recusa("formato_invalido", tabela) from None


def _caminhos(valor: Caminhos) -> list[Path]:
    if isinstance(valor, str | Path):
        return [Path(valor)]
    return [Path(c) for c in valor]


def _lotes(
    arquivos: Caminhos, tabela: str, colunas: int, contagem: _Contagem
) -> Iterator[tuple[int, list[_Campos]]]:
    """Lotes de no máximo `tamanho_lote` registros e o número do primeiro deles."""
    caminhos = _caminhos(arquivos)
    if not caminhos:
        raise _Recusa("arquivo_ausente", tabela)
    lidos = 0
    for caminho in caminhos:
        for lote in _lotes_do_arquivo(caminho, tabela, colunas, contagem.tamanho_lote):
            contagem.lote(len(lote))
            yield lidos + 1, lote
            lidos += len(lote)


def _tentar(
    colunas: _Campos,
    tabela: str,
    contagem: _Contagem,
    coleta: Coleta,
    funcao: Callable[[Coleta], Any],
) -> tuple[Any, _CampoRuim | None]:
    """Roda `funcao` sobre o registro; problema de codificação num campo lido o descarta.

    Um registro com problema roda com uma coleta própria: se a linha é descartada, os
    problemas que ela já tivesse levantado somem com ela (a linha não chega ao catálogo);
    se não, eles passam para a coleta da carga. Devolve o resultado e a causa do descarte.
    """
    if not isinstance(colunas, _RegistroComProblema):
        return funcao(coleta), None
    propria = Coleta()
    try:
        resultado = funcao(propria)
    except _CampoRuim as causa:
        contagem.descartar(tabela, colunas, causa)
        return None, causa
    contagem.ignorar(tabela, colunas)
    for p in propria.problemas:
        coleta.adicionar(p.codigo, p.tabela, p.linha, p.campo)
    return resultado, None


# ------------------------------------------------------------------ domínio


def _tabela_de_dominio(
    arquivos: Caminhos, tabela: str, tamanho_codigo: int, contagem: _Contagem
) -> dict[str, str]:
    saida: dict[str, str] = {}
    for primeiro, lote in _lotes(arquivos, tabela, N_COLUNAS_DOMINIO, contagem):
        for deslocamento, registro in enumerate(lote):
            linha = primeiro + deslocamento
            try:
                codigo, descricao = registro[0].strip(), registro[1]
            except _CampoRuim:
                # Tabela de domínio não tolera descarte: a linha é um código de que o
                # resto da carga depende.
                raise _Recusa("codificacao_inesperada", tabela, linha) from None
            if len(codigo) != tamanho_codigo or not codigo.isdigit():
                raise _Recusa("formato_invalido", tabela, linha)
            if codigo in saida:
                raise _Recusa("codigo_repetido", tabela, linha)
            saida[codigo] = descricao.strip()
    return saida


def _conferir_cnaes_do_mapa(cnaes: dict[str, str]) -> None:
    if any(codigo not in cnaes for codigo in MAPA_CNAE):
        raise _Recusa("cnae_do_mapa_ausente_na_tabela", T_CNAES)


# ----------------------------------------------------------- estabelecimentos


def _secundarios(texto: str) -> list[str]:
    codigos = [c.strip() for c in texto.split(",") if c.strip()]
    if not all(CNAE.fullmatch(c) for c in codigos):
        raise ValueError
    return sorted(set(codigos))


def _cnpj(colunas: _Campos) -> str:
    basico, ordem, dv = (colunas[i].strip() for i in (S_BASICO, S_ORDEM, S_DV))
    cnpj = basico + ordem + dv
    if not (cnpj.isdigit() and (len(basico), len(ordem), len(dv)) == (8, 4, 2)):
        raise ValueError
    return cnpj


def _situacao(codigo: str) -> str:
    return SITUACOES_RFB[int(codigo.strip())]


def _estabelecimento_do_recorte(
    colunas: _Campos, linha: int, municipios: dict[str, str], coleta: Coleta
) -> dict[str, Any] | None:
    """Registro parcial (sem os dados da empresa) ou `None` se fora do recorte."""
    uf = colunas[S_UF].strip()
    if uf not in UFS_RFB:
        coleta.adicionar("formato_invalido", T_ESTABELECIMENTOS, linha, "uf")
        return None
    if uf not in UFS_RECORTE:
        return None
    principal = colunas[S_CNAE_PRINCIPAL].strip()
    try:
        secundarios = _secundarios(colunas[S_CNAE_SECUNDARIA])
    except ValueError:
        coleta.adicionar(
            "formato_invalido", T_ESTABELECIMENTOS, linha, "cnae_secundarios"
        )
        return None
    if not CNAE.fullmatch(principal):
        coleta.adicionar(
            "formato_invalido", T_ESTABELECIMENTOS, linha, "cnae_principal"
        )
        return None
    classe = classificar_cnae(principal, secundarios)
    if classe is None:
        return None
    return _completar_estabelecimento(
        colunas, linha, municipios, coleta, principal, secundarios, classe
    )


def _completar_estabelecimento(
    colunas: _Campos,
    linha: int,
    municipios: dict[str, str],
    coleta: Coleta,
    principal: str,
    secundarios: list[str],
    classe: Classificacao,
) -> dict[str, Any] | None:
    municipio = colunas[S_MUNICIPIO].strip()
    campos: dict[str, Any] = {
        "cnpj": _converter(_cnpj, colunas, "cnpj", linha, coleta),
        "situacao_cadastral": _converter(
            lambda c: _situacao(c[S_SITUACAO]),
            colunas,
            "situacao_cadastral",
            linha,
            coleta,
        ),
        "municipio_nome": municipios.get(municipio),
    }
    if campos["municipio_nome"] is None:
        coleta.adicionar(
            "municipio_desconhecido", T_ESTABELECIMENTOS, linha, "municipio"
        )
    if any(v is None for v in campos.values()):
        return None
    return {
        **campos,
        "_basico": colunas[S_BASICO].strip(),
        "_linha": linha,
        "nome_fantasia": colunas[S_FANTASIA].strip() or None,
        "cnae_principal": principal,
        "cnaes_secundarios": secundarios,
        "uf": colunas[S_UF].strip(),
        "municipio_codigo": municipio,
        "latitude": None,
        "longitude": None,
        "precisao_geo": "indisponivel",
        "tipo_negocio_esperado": classe.tipo_negocio,
        "situacao_decisao_cnae": classe.situacao_decisao,
    }


def _converter(
    funcao: Callable[[_Campos], Any],
    colunas: _Campos,
    campo: str,
    linha: int,
    coleta: Coleta,
) -> Any:
    try:
        return funcao(colunas)
    except (ValueError, KeyError):
        coleta.adicionar("formato_invalido", T_ESTABELECIMENTOS, linha, campo)
        return None


# Tabelas dos bancos temporários da leitura (#184): o registro parcial de cada
# estabelecimento do recorte, a empresa de cada CNPJ básico e o registro final.
#
# Minimização (L-089): o nome do empresário individual traz o CPF e só se sabe que a empresa
# é individual lendo o arquivo de empresas. Por isso a leitura faz uma primeira passada nas
# empresas (`_ler_naturezas`) antes dos estabelecimentos e guarda, num conjunto de memória
# fixa, quais CNPJ básicos têm empresa que não é individual. Só o nome fantasia dessas
# empresas, que é publicado como veio, entra no banco sem máscara; o de qualquer outro
# estabelecimento entra já mascarado, e a razão social do individual também. Nenhum texto é
# guardado em memória por registro (L-097): o texto original nunca precisa ser lembrado.
# `mascarada` do parcial diz se a máscara mudou o nome fantasia.
ESQUEMA_PARCIAL = (
    "CREATE TABLE parcial (seq INTEGER PRIMARY KEY, basico TEXT NOT NULL, "
    "linha INTEGER NOT NULL, mascarada INTEGER NOT NULL, dados TEXT NOT NULL)"
)
ESQUEMA_EMPRESA = (
    "CREATE TABLE empresa (basico TEXT PRIMARY KEY, razao TEXT NOT NULL, "
    "natureza TEXT NOT NULL, linha INTEGER NOT NULL, mascarada INTEGER NOT NULL) "
    "WITHOUT ROWID"
)
ESQUEMA_REGISTRO = (
    "CREATE TABLE registro (seq INTEGER PRIMARY KEY, dados TEXT NOT NULL)"
)


class _Basicos:
    """Conjunto de CNPJ básicos em memória fixa (#184): um bit por número de 8 dígitos.

    São 12,5 MB, quantos forem os básicos. Um básico que não é de 8 algarismos ASCII
    (campo corrompido que a leitura deixou passar) só tem lugar onde o conjunto é do
    recorte (`com_reserva`): vai para um conjunto à parte, que cresce com o recorte e não
    com o arquivo. Sem reserva (a primeira passada, que lê todas as empresas, inclusive as
    de fora do recorte) esse básico é ignorado: não entra, e `in` o dá como ausente.
    """

    _TAMANHO = 10**8 // 8

    def __init__(self, *, com_reserva: bool = True) -> None:
        self._bits = bytearray(self._TAMANHO)
        self._com_reserva = com_reserva
        self._outros: set[str] = set()

    @staticmethod
    def _numero(basico: str) -> int | None:
        if len(basico) == 8 and basico.isascii() and basico.isdigit():
            return int(basico)
        return None

    def adicionar(self, basico: str) -> None:
        numero = self._numero(basico)
        if numero is None:
            if self._com_reserva:
                self._outros.add(basico)
        else:
            self._bits[numero >> 3] |= 1 << (numero & 7)

    def retirar(self, basico: str) -> None:
        numero = self._numero(basico)
        if numero is None:
            self._outros.discard(basico)
        else:
            self._bits[numero >> 3] &= ~(1 << (numero & 7))

    def __contains__(self, basico: str) -> bool:
        numero = self._numero(basico)
        if numero is None:
            return basico in self._outros
        return bool(self._bits[numero >> 3] & (1 << (numero & 7)))


def _mascarar_fantasia(parcial: dict[str, Any], publicada_como_veio: bool) -> int:
    """Põe no registro parcial o nome fantasia que vai para o banco; devolve 1 se mudou.

    Só a empresa que se sabe não ser individual publica o nome como veio. Em qualquer outro
    caso o nome já entra mascarado, e o original não fica em lugar nenhum.
    """
    fantasia = parcial["nome_fantasia"]
    if fantasia is None or publicada_como_veio:
        return 0
    mascarada = mascarar_cpf_no_nome(fantasia)
    parcial["nome_fantasia"] = mascarada
    return int(mascarada != fantasia)


def _ler_estabelecimentos(
    arquivos: Caminhos,
    municipios: dict[str, str],
    contagem: _Contagem,
    coleta: Coleta,
    parciais: sqlite3.Connection,
    basicos: _Basicos,
    nao_individuais: _Basicos,
) -> int:
    """Grava no banco, em ordem de leitura, os estabelecimentos que passam no filtro.

    Devolve quantos estabelecimentos leu. O banco guarda o registro parcial (sem os dados
    da empresa) em JSON. O nome fantasia sai mascarado, salvo o de quem está em
    `nao_individuais`, que é publicado como veio. `basicos` recebe o CNPJ básico de cada um.
    """
    lidos = 0
    seq = 0
    for primeiro, lote in _lotes(
        arquivos, T_ESTABELECIMENTOS, N_COLUNAS_ESTABELECIMENTOS, contagem
    ):
        lidos += len(lote)
        achados: list[tuple[int, str, int, int, str]] = []
        for deslocamento, colunas in enumerate(lote):
            linha = primeiro + deslocamento
            parcial, _ = _tentar(
                colunas,
                T_ESTABELECIMENTOS,
                contagem,
                coleta,
                partial(_estabelecimento_do_recorte, colunas, linha, municipios),
            )
            if parcial is not None:
                basico = parcial.pop("_basico")
                parcial.pop("_linha")
                basicos.adicionar(basico)
                seq += 1
                mascarada = _mascarar_fantasia(parcial, basico in nao_individuais)
                achados.append((seq, basico, linha, mascarada, json.dumps(parcial)))
        disco.gravar(
            parciais,
            "INSERT INTO parcial (seq, basico, linha, mascarada, dados) "
            "VALUES (?, ?, ?, ?, ?)",
            achados,
        )
    contagem.conferir_teto(T_ESTABELECIMENTOS, lidos)
    return lidos


# ---------------------------------------------------------------- CPF no nome


def mascarar_cpf_no_nome(nome: str) -> str:
    """Troca por `CPF_MASCARA` a sequência de 9 a 11 dígitos do nome (#129, #213).

    - Sequência de 9, 10 ou 11 dígitos ASCII (`[0-9]`), contígua ou com um separador
      (`.`, `-`, espaço ou `/`) entre dois dígitos, em qualquer posição do nome e colada
      ou não a letras. A cadeia INTEIRA de dígitos e separadores, nas duas pontas, precisa
      ter de 9 a 11 dígitos: o dígito que vem depois de um separador faz parte da cadeia.
      Duas exceções, ambas da #129 e ambas só para o CPF de 11 dígitos no formato 3-3-3-2:
      (1) `<CPF>-5` (hífen e um único dígito isolado) sai mascarado e o `-5` fica; (2) só
      `.`, `-` e `/` colam um vizinho, e o espaço separa dois números (`0001 <CPF>`,
      `<CPF> <CNPJ>`): o CPF é mascarado e o vizinho vale como número próprio (9 a 11
      dígitos mascara; 8 ou menos e 12 ou mais ficam). Preservar o CPF inteiro nesse caso
      deixaria um CPF visível, contra a #111.
    - Todo o resto fica como está: CNPJ (14 dígitos, com ou sem pontuação), números de 1
      a 8 dígitos (ano, "24 Horas", série curta), cadeias de 12 dígitos ou mais (inteiras,
      com qualquer separador, em qualquer borda, salvo quando trazem um CPF no formato
      antigo separado do vizinho por espaço, as duas exceções acima), e dígitos que não
      são ASCII (`²`, arábico-índico, largura total). A segunda aplicação da máscara não
      muda o resultado.
    """

    def trocar(achado: re.Match[str]) -> str:
        return CPF_MASCARA if achado.lastgroup in ("cpf", "numero") else achado.group()

    # Repete até estabilizar: trocar uma sequência pode deixar a vizinha como cadeia própria
    # (`<CPF> <9 dígitos>`), e a segunda aplicação da máscara não pode mudar o resultado.
    # Cada volta troca dígitos por `*`, então o laço termina.
    while (mascarado := _NUMERO_NO_NOME.sub(trocar, nome)) != nome:
        nome = mascarado
    return nome


# ------------------------------------------------------------------- empresas


def _empresa_do_recorte(
    colunas: _Campos,
    linha: int,
    basicos: _Basicos,
    aceitas: _Basicos,
    coleta: Coleta,
) -> tuple[str, tuple[str, str, int, int]] | None:
    """Razão social, natureza, linha e se a máscara mudou a razão, da empresa do recorte.

    Só entra a empresa que tem estabelecimento no recorte. A razão do empresário
    individual sai já mascarada (L-089): o CPF não chega ao banco temporário.
    """
    basico = colunas[E_BASICO].strip()
    if basico not in basicos:
        return None
    if basico in aceitas:
        coleta.adicionar("empresa_repetida", T_EMPRESAS, linha, "cnpj_basico")
    try:
        razao, natureza = colunas[E_RAZAO].strip(), colunas[E_NATUREZA].strip()
    except _CampoRuim as causa:
        causa.chave = basico  # a chave de quem perde a empresa por causa do descarte
        raise
    mascarada = 0
    if natureza == NATUREZA_EMPRESARIO_INDIVIDUAL:
        sem_cpf = mascarar_cpf_no_nome(razao)
        mascarada, razao = int(sem_cpf != razao), sem_cpf
    return basico, (razao, natureza, linha, mascarada)


def _ler_naturezas(arquivos: Caminhos, tamanho_lote: int) -> _Basicos:
    """CNPJ básicos das empresas que não são empresário individual (primeira passada).

    A decisão de mascarar o nome fantasia é tomada ao ler o estabelecimento, e a natureza
    jurídica está no arquivo de empresas: esta passada o lê antes e guarda um bit por
    número de 8 dígitos (12,5 MB, quantas forem as empresas). Vale a mesma regra da leitura
    que grava as empresas: a última linha aceita (sem campo com problema de codificação em
    básico, razão ou natureza) decide. O que esta passada conta ou recusa não vale: a
    contagem e as recusas vêm da leitura seguinte, que lê os mesmos arquivos, na ordem de
    sempre; por isso uma recusa aqui só interrompe a passada.

    Um básico que não é de 8 algarismos ASCII não é guardado (a passada lê as empresas de
    fora do recorte, e guardá-lo faria a memória crescer com o arquivo, L-098): o
    estabelecimento dele não é conhecido como de empresa não individual, então o nome
    fantasia sai mascarado, o lado seguro (L-089).
    """
    nao_individuais = _Basicos(com_reserva=False)
    try:
        for _, lote in _lotes(
            arquivos, T_EMPRESAS, N_COLUNAS_EMPRESAS, _Contagem(tamanho_lote)
        ):
            for colunas in lote:
                try:
                    # A razão só é lida para a linha valer como vale na leitura seguinte.
                    basico, _razao, natureza = (
                        colunas[E_BASICO].strip(),
                        colunas[E_RAZAO],
                        colunas[E_NATUREZA].strip(),
                    )
                except _CampoRuim:
                    continue
                if natureza == NATUREZA_EMPRESARIO_INDIVIDUAL:
                    nao_individuais.retirar(basico)
                else:
                    nao_individuais.adicionar(basico)
    except _Recusa:
        pass
    return nao_individuais


def _ler_empresas(
    arquivos: Caminhos,
    basicos: _Basicos,
    contagem: _Contagem,
    coleta: Coleta,
    empresas: sqlite3.Connection,
) -> set[str]:
    """Grava no banco só as empresas com estabelecimento no recorte (a última vale).

    Guarda razão social (mascarada, se for individual), natureza jurídica e linha. Devolve
    os CNPJ básicos do recorte cuja linha foi descartada por codificação.
    """
    aceitas = _Basicos()
    descartadas: set[str] = set()
    lidos = 0
    for primeiro, lote in _lotes(arquivos, T_EMPRESAS, N_COLUNAS_EMPRESAS, contagem):
        lidos += len(lote)
        achadas: list[tuple[str, str, str, int, int]] = []
        for deslocamento, colunas in enumerate(lote):
            linha = primeiro + deslocamento
            achada, causa = _tentar(
                colunas,
                T_EMPRESAS,
                contagem,
                coleta,
                partial(_empresa_do_recorte, colunas, linha, basicos, aceitas),
            )
            if causa is not None and causa.chave is not None:
                descartadas.add(causa.chave)
            elif achada is not None:
                aceitas.adicionar(achada[0])
                achadas.append((achada[0], *achada[1]))
        disco.gravar(
            empresas,
            "INSERT OR REPLACE INTO empresa (basico, razao, natureza, linha, mascarada) "
            "VALUES (?, ?, ?, ?, ?)",
            achadas,
        )
    contagem.conferir_teto(T_EMPRESAS, lidos)
    return descartadas


class _Juncao:
    """Contas da junção entre os estabelecimentos e as empresas do recorte."""

    def __init__(self) -> None:
        self.mascarados = 0
        self.sem_empresa = 0
        self.total = 0


def _registro_final(
    parcial: dict[str, Any],
    empresa: tuple[str, str, int],
    fantasia_mascarada: int,
    juncao: _Juncao,
) -> dict[str, Any]:
    """Registro publicável: os dois nomes já vêm do banco como serão publicados.

    A razão social do individual veio mascarada, o nome fantasia vem mascarado ou, para a
    empresa que não é individual, como veio (`_mascarar_fantasia`). Conta todo campo em que
    a máscara mudou o texto, inclusive o nome fantasia de empresa que não é individual mas
    cujo CNPJ básico a primeira passada não guarda (sai mascarado por precaução).
    """
    razao, natureza, razao_mascarada = empresa
    individual = natureza == NATUREZA_EMPRESARIO_INDIVIDUAL
    juncao.mascarados += razao_mascarada + fantasia_mascarada
    return {
        **parcial,
        "nome_empresarial": razao,
        "natureza_juridica": natureza,
        "empresario_individual": individual,
    }


def _juntar(
    parciais: sqlite3.Connection,
    empresas: sqlite3.Connection,
    naturezas: dict[str, str],
    coleta: Coleta,
    empresas_descartadas: set[str],
    registros: sqlite3.Connection,
) -> _Juncao:
    """Junta cada parcial com a empresa dele e grava o registro final, na ordem de leitura."""
    juncao = _Juncao()
    cursor = parciais.execute(
        "SELECT basico, linha, mascarada, dados FROM parcial ORDER BY seq"
    )
    for lote in disco.lotes(cursor):
        finais: list[tuple[str]] = []
        for basico, linha, mascarada, dados in lote:
            empresa = empresas.execute(
                "SELECT razao, natureza, linha, mascarada FROM empresa WHERE basico = ?",
                (basico,),
            ).fetchone()
            if empresa is None and basico in empresas_descartadas:
                # A linha da empresa foi descartada por codificação (contada): o
                # estabelecimento sai com ela, contado, e não é "empresa ausente" no arquivo.
                juncao.sem_empresa += 1
                continue
            if empresa is None:
                coleta.adicionar(
                    "empresa_ausente", T_ESTABELECIMENTOS, linha, "cnpj_basico"
                )
                continue
            razao, natureza, linha_empresa, razao_mascarada = empresa
            if natureza not in naturezas:
                coleta.adicionar(
                    "natureza_desconhecida",
                    T_EMPRESAS,
                    linha_empresa,
                    "natureza_juridica",
                )
                continue
            final = _registro_final(
                json.loads(dados),
                (razao, natureza, razao_mascarada),
                mascarada,
                juncao,
            )
            finais.append((json.dumps(final),))
        juncao.total += len(finais)
        disco.gravar(registros, "INSERT INTO registro (dados) VALUES (?)", finais)
    return juncao


# ------------------------------------------------------------------- entrada


@dataclass(frozen=True)
class RecorteEmDisco:
    """O recorte lido e guardado em disco (#184): os mesmos números de `RecorteRfb`.

    `registros()` devolve, um a um e na ordem de leitura, os registros prontos para
    `publicar`; `total` é quantos são. O banco e a pasta temporária valem só dentro do
    `with` de `recorte_rfb_em_disco`.
    """

    total: int
    estabelecimentos_lidos: int
    lotes_lidos: int
    maior_lote: int
    nomes_mascarados: int
    codificacao_ignorada: tuple[OcorrenciaCodificacao, ...]
    codificacao_descartada: tuple[OcorrenciaCodificacao, ...]
    estabelecimentos_sem_empresa_descartada: int
    _registros: sqlite3.Connection

    def registros(self) -> Iterator[dict[str, Any]]:
        cursor = self._registros.execute("SELECT dados FROM registro ORDER BY seq")
        for lote in disco.lotes(cursor):
            for (dados,) in lote:
                registro: dict[str, Any] = json.loads(dados)
                yield registro


def _conferir_lote(tamanho_lote: object) -> int:
    if (
        isinstance(tamanho_lote, bool)
        or not isinstance(tamanho_lote, int)
        or tamanho_lote < 1
    ):
        raise ParametroInvalido("tamanho_lote deve ser um inteiro a partir de 1.")
    return tamanho_lote


@contextmanager
def recorte_rfb_em_disco(
    *,
    empresas: Caminhos,
    estabelecimentos: Caminhos,
    cnaes: Caminhos,
    municipios: Caminhos,
    naturezas: Caminhos,
    tamanho_lote: int = TAMANHO_LOTE_PADRAO,
) -> Iterator[RecorteEmDisco]:
    """Lê os arquivos da RFB para o disco e entrega o recorte um registro por vez (#184).

    Faz o que `ler_recorte_rfb` faz, com as mesmas recusas (`LoteRecusado` na entrada do
    `with`), mas sem acumular o recorte em memória: a memória da leitura não depende do
    tamanho dos arquivos nem do recorte, e a pasta temporária (em `TMPDIR`) some na saída
    do `with`, também em erro. Não toca o catálogo.
    """
    tamanho_lote = _conferir_lote(tamanho_lote)
    with ExitStack() as pilha:
        pasta = pilha.enter_context(disco.pasta_temporaria("sift-rfb-"))
        yield _ler_para_o_disco(
            pasta,
            pilha,
            _Contagem(tamanho_lote),
            Coleta(),
            {
                "empresas": empresas,
                "estabelecimentos": estabelecimentos,
                "cnaes": cnaes,
                "municipios": municipios,
                "naturezas": naturezas,
            },
        )


def _ler_para_o_disco(
    pasta: Path,
    pilha: ExitStack,
    contagem: _Contagem,
    coleta: Coleta,
    arquivos: dict[str, Caminhos],
) -> RecorteEmDisco:
    registros = pilha.enter_context(disco.banco(pasta / "registros.db"))
    disco.criar(registros, ESQUEMA_REGISTRO)
    try:
        cnaes_rfb = _tabela_de_dominio(arquivos["cnaes"], T_CNAES, 7, contagem)
        _conferir_cnaes_do_mapa(cnaes_rfb)
        nomes_municipios = _tabela_de_dominio(
            arquivos["municipios"], T_MUNICIPIOS, 4, contagem
        )
        nomes_naturezas = _tabela_de_dominio(
            arquivos["naturezas"], T_NATUREZAS, 4, contagem
        )
        with disco.banco(pasta / "parciais.db") as parciais:
            disco.criar(parciais, ESQUEMA_PARCIAL)
            basicos = _Basicos()
            lidos = _ler_estabelecimentos(
                arquivos["estabelecimentos"],
                nomes_municipios,
                contagem,
                coleta,
                parciais,
                basicos,
                _ler_naturezas(arquivos["empresas"], contagem.tamanho_lote),
            )
            with disco.banco(pasta / "empresas.db") as empresas:
                disco.criar(empresas, ESQUEMA_EMPRESA)
                descartadas = _ler_empresas(
                    arquivos["empresas"], basicos, contagem, coleta, empresas
                )
                juncao = _juntar(
                    parciais,
                    empresas,
                    nomes_naturezas,
                    coleta,
                    descartadas,
                    registros,
                )
        # Os bancos da junção não servem depois dela: saem do disco antes das etapas
        # seguintes, que podem durar e ser interrompidas.
        for nome in ("parciais.db", "empresas.db"):
            (pasta / nome).unlink(missing_ok=True)
    except _Recusa as recusa:
        raise LoteRecusado([recusa.problema]) from None
    coleta.exigir_vazia()
    return RecorteEmDisco(
        juncao.total,
        lidos,
        contagem.lotes,
        contagem.maior_lote,
        juncao.mascarados,
        contagem.relatorio_ignoradas(),
        contagem.relatorio_descartadas(),
        juncao.sem_empresa,
        registros,
    )


def ler_recorte_rfb(
    *,
    empresas: Caminhos,
    estabelecimentos: Caminhos,
    cnaes: Caminhos,
    municipios: Caminhos,
    naturezas: Caminhos,
    tamanho_lote: int = TAMANHO_LOTE_PADRAO,
) -> RecorteRfb:
    """Lê os arquivos da RFB e devolve o recorte; não toca o catálogo.

    Cada argumento é um arquivo (`.csv` ou um `.zip` com um só arquivo) ou uma lista
    deles, como a RFB publica em partes. Levanta `LoteRecusado` se algum arquivo estiver
    ausente, ilegível, malformado ou em codificação inesperada, ou se o recorte tiver
    registro inconsistente com as tabelas de domínio; `ParametroInvalido` se
    `tamanho_lote` for menor que 1.

    Devolve o recorte inteiro em memória, o que serve para entradas pequenas. Para a
    carga real, use `recorte_rfb_em_disco`, que não depende do tamanho do recorte.
    """
    with recorte_rfb_em_disco(
        empresas=empresas,
        estabelecimentos=estabelecimentos,
        cnaes=cnaes,
        municipios=municipios,
        naturezas=naturezas,
        tamanho_lote=tamanho_lote,
    ) as recorte:
        return RecorteRfb(
            tuple(recorte.registros()),
            recorte.estabelecimentos_lidos,
            recorte.lotes_lidos,
            recorte.maior_lote,
            recorte.nomes_mascarados,
            recorte.codificacao_ignorada,
            recorte.codificacao_descartada,
            recorte.estabelecimentos_sem_empresa_descartada,
        )


def importar_rfb(
    raiz: Path | str,
    *,
    versao_fonte: str,
    empresas: Caminhos,
    estabelecimentos: Caminhos,
    cnaes: Caminhos,
    municipios: Caminhos,
    naturezas: Caminhos,
    tamanho_lote: int = TAMANHO_LOTE_PADRAO,
) -> ResultadoPublicacao:
    """Importa o recorte da RFB e publica uma versão nova do catálogo em `raiz`.

    `versao_fonte` identifica a extração (por exemplo, o mês). A atribuição e a licença
    são as do manifesto de fontes (`fonte_rfb`, P1). A tabela do OSM é herdada da versão
    vigente. Qualquer recusa acontece antes de a publicação gravar algo: o `ATUAL`
    anterior continua valendo.
    """
    if not isinstance(versao_fonte, str) or not versao_fonte.strip():
        raise ParametroInvalido("versao_fonte deve ser um texto não vazio.")
    with recorte_rfb_em_disco(
        empresas=empresas,
        estabelecimentos=estabelecimentos,
        cnaes=cnaes,
        municipios=municipios,
        naturezas=naturezas,
        tamanho_lote=tamanho_lote,
    ) as recorte:
        return publicar(
            raiz,
            estabelecimentos=recorte.registros(),
            fonte_estabelecimentos=fonte_rfb(versao_fonte.strip()),
        )
