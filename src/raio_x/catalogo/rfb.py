"""Importador do recorte RJ dos dados abertos do CNPJ (#33, parte 2; #113).

Lê, em lotes, os arquivos da RFB no layout publicado em
`https://www.gov.br/receitafederal/dados/cnpj-metadados.pdf` (empresas,
estabelecimentos e as tabelas de domínio de CNAEs, municípios e naturezas
jurídicas), aplica o recorte do Beta e entrega o lote ao `publicar` do catálogo.

- O quadro de sócios não é lido: nenhuma função daqui recebe ou abre esse arquivo.
- Filtro: UF do recorte e CNAE do mapa (`classificar_cnae`: principal `principal` ou
  `ambos`; secundário só `ambos`). Toda situação cadastral é importada e gravada.
- Arquivo malformado ou com codificação inesperada recusa a importação inteira com
  `LoteRecusado`, antes de qualquer escrita no catálogo. NUL e UTF-8 válido recusam em
  qualquer campo. O caractere de controle C1 só recusa quando está num campo que o
  importador lê (#160): onde a leitura acessa a coluna é que decide, sem uma lista à
  parte; em campo não lido ele é ignorado e contado em `RecorteRfb.c1_em_coluna_nao_usada`.
- Geolocalização indisponível até a #111 decidir a fonte dos centroides (P9).
- LGPD (#129): no nome empresarial e no nome fantasia do empresário individual (natureza
  2135), o CPF (11 dígitos, com ou sem pontuação; `mascarar_cpf_no_nome`) é trocado por
  uma máscara fixa antes de o registro chegar ao `publicar`. Só o que é CPF pelo formato
  muda: o resto do nome sai como entrou.

Memória: cada arquivo é lido em lotes de `tamanho_lote` registros. O que fica na
memória é o recorte (estabelecimentos que passaram no filtro e as empresas deles) e
as tabelas de domínio; o `publicar` recebe o recorte inteiro de uma vez.
"""

from __future__ import annotations

import csv
import re
import zipfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import IO, Any, NamedTuple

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
# decimais, e `¹ ² ³` não formam um número. A ordem das alternativas importa: o CNPJ
# (14 dígitos, com ou sem pontuação) é reconhecido antes, para não ser tratado como CPF.
# CPF é só o formato de 11 dígitos, com ou sem pontuação, sem dígito vizinho: um número de
# outro tamanho (série, lote, protocolo) não é CPF e fica como está (#129, L-051).
_NUMERO_NO_NOME = re.compile(
    r"(?P<cnpj>(?<![0-9])[0-9]{2}\.?[0-9]{3}\.?[0-9]{3}/?[0-9]{4}-?[0-9]{2}(?![0-9]))"
    r"|(?P<cpf>(?<![0-9])[0-9]{3}[. ]?[0-9]{3}[. ]?[0-9]{3}[-. ]?[0-9]{2}(?![0-9]))"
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

# Caractere de controle C1 (U+0080 a U+009F): em ISO-8859-1 é o byte 0x80 a 0x9F.
_C1 = re.compile("[\x80-\x9f]")


class _Recusa(Exception):  # noqa: N818 — sinal interno, vira `LoteRecusado`.
    def __init__(self, codigo: str, tabela: str, linha: int | None = None) -> None:
        super().__init__(codigo)
        self.problema = Problema(codigo, tabela, linha)


class OcorrenciaC1(NamedTuple):
    """Campos com byte C1 que o importador não lê: só a contagem, nunca o conteúdo.

    `coluna` é a posição a partir de 0, a mesma das constantes `E_*` e `S_*`; `total` conta
    os campos dessa tabela e coluna com ao menos um byte C1.
    """

    tabela: str
    coluna: int
    total: int


@dataclass(frozen=True)
class RecorteRfb:
    """O recorte lido: registros prontos para `publicar` e contagens da leitura.

    `nomes_mascarados` conta os campos de nome (empresarial e fantasia) em que a máscara
    do CPF foi aplicada; cada campo conta uma vez. `c1_em_coluna_nao_usada` traz, por
    tabela e coluna, os campos com byte C1 que a leitura não usou (#160).
    """

    estabelecimentos: tuple[dict[str, Any], ...]
    estabelecimentos_lidos: int
    lotes_lidos: int
    maior_lote: int
    nomes_mascarados: int = 0
    c1_em_coluna_nao_usada: tuple[OcorrenciaC1, ...] = ()


class _RegistroComC1:
    """Registro com byte C1 em algum campo: o acesso a esse campo recusa o arquivo.

    A recusa fica no acesso, então o conjunto de colunas verificadas é o das colunas que o
    código lê, e não uma lista paralela. Só registros com C1 usam esta classe; os demais
    seguem como `list[str]`. Os campos com C1 que ninguém acessou são os contados.
    """

    __slots__ = ("_campos", "_linha", "_tabela", "colunas_c1")

    def __init__(self, campos: list[str], tabela: str, linha: int) -> None:
        self._campos = campos
        self._tabela = tabela
        self._linha = linha
        self.colunas_c1 = frozenset(i for i, c in enumerate(campos) if _C1.search(c))

    def __len__(self) -> int:
        return len(self._campos)

    def __getitem__(self, indice: int) -> str:
        if indice in self.colunas_c1:
            raise _Recusa("codificacao_inesperada", self._tabela, self._linha)
        return self._campos[indice]


_Campos = list[str] | _RegistroComC1


class _Contagem:
    def __init__(self, tamanho_lote: int) -> None:
        self.tamanho_lote = tamanho_lote
        self.lotes = 0
        self.maior_lote = 0
        self.c1: dict[tuple[str, int], int] = {}

    def lote(self, tamanho: int) -> None:
        self.lotes += 1
        self.maior_lote = max(self.maior_lote, tamanho)

    def campos_c1_nao_lidos(self, tabela: str, registro: _RegistroComC1) -> None:
        for coluna in registro.colunas_c1:
            self.c1[(tabela, coluna)] = self.c1.get((tabela, coluna), 0) + 1

    def ocorrencias_c1(self) -> tuple[OcorrenciaC1, ...]:
        return tuple(OcorrenciaC1(t, c, n) for (t, c), n in sorted(self.c1.items()))


class _LinhasComC1:
    """Quantas linhas lidas até agora tinham byte C1 (para marcar o registro que as usa)."""

    def __init__(self) -> None:
        self.total = 0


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


def _decodificar(bruta: bytes, tabela: str, linha: int) -> str:
    """ISO-8859-1, a codificação dos arquivos publicados; qualquer outra é recusada.

    Recusa NUL (UTF-16/32) e UTF-8 válido com acento (inclusive com BOM), em qualquer
    campo da linha. Os caracteres de controle C1 não são recusados aqui: quem decide é a
    leitura do campo (`_RegistroComC1`), porque em texto ISO-8859-1 um C1 isolado é sujeira
    do dado, não prova de arquivo em outra codificação (#160).
    """
    if b"\x00" in bruta:
        raise _Recusa("codificacao_inesperada", tabela, linha)
    if bruta.isascii():
        return bruta.decode("ascii")
    try:
        bruta.decode("utf-8")
    except UnicodeDecodeError:
        pass
    else:
        raise _Recusa("codificacao_inesperada", tabela, linha)
    return bruta.decode("iso-8859-1")


def _linhas_texto(
    binario: IO[bytes], tabela: str, com_c1: _LinhasComC1
) -> Iterator[str]:
    for numero, bruta in enumerate(binario, start=1):
        texto = _decodificar(bruta, tabela, numero)
        if not bruta.isascii() and _C1.search(texto):
            com_c1.total += 1
        yield texto


def _registros(
    leitor: Any, com_c1: _LinhasComC1, tabela: str, colunas: int, todas_lidas: bool
) -> Iterator[_Campos]:
    """Os registros do CSV; o que tem byte C1 vira `_RegistroComC1`.

    Com `todas_lidas` (tabelas de domínio, que gravam os dois campos), ou quando o número
    de colunas está errado e não há como saber qual campo é qual, o C1 recusa na hora.
    """
    anterior = com_c1.total
    for registro in leitor:
        if com_c1.total != anterior:
            anterior = com_c1.total
            if todas_lidas or len(registro) != colunas:
                raise _Recusa("codificacao_inesperada", tabela, leitor.line_num)
            yield _RegistroComC1(registro, tabela, leitor.line_num)
        else:
            yield registro


def _lotes_do_arquivo(
    caminho: Path, tabela: str, colunas: int, tamanho_lote: int, todas_lidas: bool
) -> Iterator[list[_Campos]]:
    with _abrir_binario(caminho, tabela) as binario:
        com_c1 = _LinhasComC1()
        leitor = csv.reader(
            _linhas_texto(binario, tabela, com_c1),
            delimiter=";",
            quotechar='"',
            strict=True,
        )
        registros = _registros(leitor, com_c1, tabela, colunas, todas_lidas)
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
    arquivos: Caminhos,
    tabela: str,
    colunas: int,
    contagem: _Contagem,
    *,
    todas_lidas: bool = False,
) -> Iterator[tuple[int, list[_Campos]]]:
    """Lotes de no máximo `tamanho_lote` registros e o número do primeiro deles.

    O consumidor lê o lote inteiro antes de pedir o próximo; só então os campos com byte C1
    que ele não leu entram na contagem (`todas_lidas` recusa qualquer C1 no registro).
    """
    caminhos = _caminhos(arquivos)
    if not caminhos:
        raise _Recusa("arquivo_ausente", tabela)
    lidos = 0
    for caminho in caminhos:
        for lote in _lotes_do_arquivo(
            caminho, tabela, colunas, contagem.tamanho_lote, todas_lidas
        ):
            contagem.lote(len(lote))
            yield lidos + 1, lote
            for registro in lote:
                if isinstance(registro, _RegistroComC1):
                    contagem.campos_c1_nao_lidos(tabela, registro)
            lidos += len(lote)


# ------------------------------------------------------------------ domínio


def _tabela_de_dominio(
    arquivos: Caminhos, tabela: str, tamanho_codigo: int, contagem: _Contagem
) -> dict[str, str]:
    saida: dict[str, str] = {}
    for primeiro, lote in _lotes(
        arquivos, tabela, N_COLUNAS_DOMINIO, contagem, todas_lidas=True
    ):
        for deslocamento, registro in enumerate(lote):
            codigo, descricao = registro[0].strip(), registro[1]
            linha = primeiro + deslocamento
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


def _ler_estabelecimentos(
    arquivos: Caminhos,
    municipios: dict[str, str],
    contagem: _Contagem,
    coleta: Coleta,
) -> tuple[list[dict[str, Any]], int]:
    parciais: list[dict[str, Any]] = []
    lidos = 0
    for primeiro, lote in _lotes(
        arquivos, T_ESTABELECIMENTOS, N_COLUNAS_ESTABELECIMENTOS, contagem
    ):
        lidos += len(lote)
        for deslocamento, colunas in enumerate(lote):
            parcial = _estabelecimento_do_recorte(
                colunas, primeiro + deslocamento, municipios, coleta
            )
            if parcial is not None:
                parciais.append(parcial)
    return parciais, lidos


# ---------------------------------------------------------------- CPF no nome


def mascarar_cpf_no_nome(nome: str) -> str:
    """Troca por `CPF_MASCARA` o CPF do nome, e só ele.

    - CPF: 11 dígitos, com ou sem pontuação (pontos, espaços e hífen entre os grupos),
      em qualquer posição do nome e sem dígito vizinho. Só o CPF sai; o que está ao lado
      dele, como um hífen e um dígito, fica.
    - Todo o resto fica como está: CNPJ (14 dígitos, com ou sem pontuação), números
      curtos e qualquer número que não tenha 11 dígitos (série, lote, protocolo, CPF
      com zero à esquerda caído ou com dígito a mais), que o formato não distingue de
      um CPF.
    """

    def trocar(achado: re.Match[str]) -> str:
        return CPF_MASCARA if achado.lastgroup == "cpf" else achado.group()

    return _NUMERO_NO_NOME.sub(trocar, nome)


# ------------------------------------------------------------------- empresas


def _ler_empresas(
    arquivos: Caminhos, basicos: set[str], contagem: _Contagem, coleta: Coleta
) -> dict[str, tuple[str, str, int]]:
    """Razão social, natureza jurídica e linha só das empresas com estabelecimento no recorte."""
    empresas: dict[str, tuple[str, str, int]] = {}
    for primeiro, lote in _lotes(arquivos, T_EMPRESAS, N_COLUNAS_EMPRESAS, contagem):
        for deslocamento, colunas in enumerate(lote):
            basico = colunas[E_BASICO].strip()
            if basico not in basicos:
                continue
            linha = primeiro + deslocamento
            if basico in empresas:
                coleta.adicionar("empresa_repetida", T_EMPRESAS, linha, "cnpj_basico")
            empresas[basico] = (
                colunas[E_RAZAO].strip(),
                colunas[E_NATUREZA].strip(),
                linha,
            )
    return empresas


def _mascarar_nomes(razao: str, fantasia: str | None) -> tuple[str, str | None, int]:
    """Mascara o CPF do nome empresarial e do nome fantasia; conta os campos alterados."""
    razao_mascarada = mascarar_cpf_no_nome(razao)
    fantasia_mascarada = None if fantasia is None else mascarar_cpf_no_nome(fantasia)
    alterados = (razao_mascarada != razao) + (fantasia_mascarada != fantasia)
    return razao_mascarada, fantasia_mascarada, alterados


def _juntar(
    parciais: list[dict[str, Any]],
    empresas: dict[str, tuple[str, str, int]],
    naturezas: dict[str, str],
    coleta: Coleta,
) -> tuple[list[dict[str, Any]], int]:
    saida: list[dict[str, Any]] = []
    mascarados = 0
    for parcial in parciais:
        empresa = empresas.get(parcial.pop("_basico"))
        linha = parcial.pop("_linha")
        if empresa is None:
            coleta.adicionar(
                "empresa_ausente", T_ESTABELECIMENTOS, linha, "cnpj_basico"
            )
            continue
        razao, natureza, linha_empresa = empresa
        if natureza not in naturezas:
            coleta.adicionar(
                "natureza_desconhecida", T_EMPRESAS, linha_empresa, "natureza_juridica"
            )
            continue
        individual = natureza == NATUREZA_EMPRESARIO_INDIVIDUAL
        fantasia = parcial["nome_fantasia"]
        if individual:
            razao, fantasia, alterados = _mascarar_nomes(razao, fantasia)
            mascarados += alterados
        saida.append(
            {
                **parcial,
                "nome_fantasia": fantasia,
                "nome_empresarial": razao,
                "natureza_juridica": natureza,
                "empresario_individual": individual,
            }
        )
    return saida, mascarados


# ------------------------------------------------------------------- entrada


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
    """
    if (
        isinstance(tamanho_lote, bool)
        or not isinstance(tamanho_lote, int)
        or tamanho_lote < 1
    ):
        raise ParametroInvalido("tamanho_lote deve ser um inteiro a partir de 1.")
    contagem = _Contagem(tamanho_lote)
    coleta = Coleta()
    try:
        cnaes_rfb = _tabela_de_dominio(cnaes, T_CNAES, 7, contagem)
        _conferir_cnaes_do_mapa(cnaes_rfb)
        nomes_municipios = _tabela_de_dominio(municipios, T_MUNICIPIOS, 4, contagem)
        nomes_naturezas = _tabela_de_dominio(naturezas, T_NATUREZAS, 4, contagem)
        parciais, lidos = _ler_estabelecimentos(
            estabelecimentos, nomes_municipios, contagem, coleta
        )
        dados = _ler_empresas(
            empresas, {p["_basico"] for p in parciais}, contagem, coleta
        )
    except _Recusa as recusa:
        raise LoteRecusado([recusa.problema]) from None
    registros, mascarados = _juntar(parciais, dados, nomes_naturezas, coleta)
    coleta.exigir_vazia()
    return RecorteRfb(
        tuple(registros),
        lidos,
        contagem.lotes,
        contagem.maior_lote,
        mascarados,
        contagem.ocorrencias_c1(),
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
    recorte = ler_recorte_rfb(
        empresas=empresas,
        estabelecimentos=estabelecimentos,
        cnaes=cnaes,
        municipios=municipios,
        naturezas=naturezas,
        tamanho_lote=tamanho_lote,
    )
    return publicar(
        raiz,
        estabelecimentos=recorte.estabelecimentos,
        fonte_estabelecimentos=fonte_rfb(versao_fonte.strip()),
    )
