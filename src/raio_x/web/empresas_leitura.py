"""Base de empresas (#322): filtro, ordem, página e estado de cada valor, a partir das linhas gravadas.

Funções puras sobre o que a porta `LeitorDeEmpresas` devolve. A `web` não importa `db` nem lê relógio
aqui: a leitura e o `agora` vêm de quem chama. Nenhum valor é deduzido: UF, município e situação só
existem quando há uma leitura gravada com o alvo na empresa ou numa unidade dela.

Estado de um valor (`Estado`), na ordem em que é decidido:

1. sem leitura nem valor gravado: `ausente`;
2. só leituras de fonte restrita: `restrito`, com a fonte e a data, sem o valor;
3. fontes diferentes com valores diferentes: `conflitante`, com todos os valores. Uma leitura nova da
   mesma fonte substitui a anterior dela, então mudança ao longo do tempo não é conflito;
4. leitura mais recente além do prazo de `raio_x.frescor`: `desatualizado`;
5. o resto: `presente`.

O nome sai sempre por `mascarar_cpf_no_nome`, e a ordem e a busca usam o nome já mascarado: procurar um
CPF não confirma que ele está num nome. Com a máscara no nome ou na razão social, ou com uma leitura
restrita vigente de razão social, o endereço de cada unidade sai ausente (#313, #449). O mesmo vale
para o Claim de razão social, que é onde a leitura de site grava (#458). A máscara também protege
textos de contato, fontes e recursos.
"""

import functools
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, Field

from raio_x.contatos import telefone_comercial
from raio_x.empresas import Alvo, IdentidadeInvalida, normalizar_nome
from raio_x.erros import ErroSift
from raio_x.evidencias.servico import FONTES_SITE
from raio_x.frescor import FrescorRecusado, PoliticaFrescor, Situacao
from raio_x.listas.servico import ListasGravadas
from raio_x.mascara_cpf import CPF_MASCARA, mascarar_cpf_no_nome
from raio_x.web.empresas_contatos import (
    CONTATOS,
    TEXTO_BLOQUEADO,
    ContatosBloqueados,
)
from raio_x.web.empresas_dossie import BaseDoDossie

__all__ = [
    "BaseDeEmpresas",
    "CAMPOS_DA_LISTA",
    "CursorInvalido",
    "DetalheDaEmpresa",
    "EmpresaDaLista",
    "Estado",
    "FiltroDeEmpresasInvalido",
    "Filtros",
    "LeitorDeEmpresas",
    "PaginaDeEmpresas",
    "TAMANHO_DA_PAGINA",
    "TAMANHO_MAXIMO_DA_PAGINA",
    "detalhar",
    "empresas_dos_alvos",
    "ler_base",
    "ler_empresa",
    "ler_regras",
    "listar",
    "regras_de_contato",
]

Linha = dict[str, Any]
Linhas = dict[str, list[Linha]]

TAMANHO_DA_PAGINA = 25
TAMANHO_MAXIMO_DA_PAGINA = 100
TAMANHO_MAXIMO_DO_FILTRO = 200

UFS = frozenset((
    "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA",
    "PB", "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO",
))  # fmt: skip
_NOMES = ("nome", "razao_social", "nome_fantasia")
UF, MUNICIPIO, SITUACAO = "uf", "municipio", "situacao_cadastral"
_MUNICIPIO = ("municipio_nome", MUNICIPIO)
_MUNICIPIO_CODIGO = "municipio_codigo"
CAMPOS = (
    *_NOMES,
    "cnpj",
    "endereco",
    "cnae_principal",
    UF,
    *_MUNICIPIO,
    _MUNICIPIO_CODIGO,
    SITUACAO,
    *CONTATOS,
)

# O que o resumo de um Lead das listas lê: nome, município e UF (#461).
CAMPOS_DA_LISTA = (*_NOMES, UF, *_MUNICIPIO, _MUNICIPIO_CODIGO)

ORIGEM_MIGRACAO = "migracao_beta"
ORIGEM_SITE = "site"
# A página do CNPJ no dados.gov.br, de onde vem o cadastro. É a mesma para todas as empresas, então não
# é um recurso delas. Cópia de `execucao.cadastro.PAGINA_DA_FONTE`: a `web` não pode depender do catálogo.
_PAGINA_DO_CADASTRO = "https://dados.gov.br/dados/conjuntos-dados/cadastro-nacional-da-pessoa-juridica---cnpj"
_CODIGO_DE_FONTE = re.compile(r"[a-z][a-z0-9_]*")
_FONTE_SEM_CODIGO = "sem_codigo"
_SO_CNPJ = re.compile(r"[0-9./\-\s]+")


# ---------------------------------------------------------------------- porta e recusas
class LeitorDeEmpresas(Protocol):
    """O que a `web` precisa do armazenamento; toda leitura leva o Workspace."""

    def ler_base(self, workspace_id: str, campos: Sequence[str]) -> Linhas: ...

    def ler_empresa(
        self, workspace_id: str, company_id: str, campos: Sequence[str]
    ) -> Linhas | None: ...


@dataclass(frozen=True, slots=True)
class BaseDeEmpresas:
    """O Workspace, que é do servidor, e uma função que abre um leitor por pedido."""

    workspace_id: str
    abrir: Callable[[], AbstractContextManager[LeitorDeEmpresas]]
    dossie: BaseDoDossie | None = None
    #: A regra de contato bloqueado das empresas pedidas; sem ela, o nome sai como gravado.
    regras_das_empresas: (
        Callable[[str, Sequence[str]], Mapping[str, ContatosBloqueados]] | None
    ) = None

    def __post_init__(self) -> None:
        """O dossiê decide o endereço com o mesmo leitor e a mesma regra da página (#457)."""
        if self.dossie is not None:
            ligado = replace(self.dossie, oculta_endereco=self._oculta_endereco)
            object.__setattr__(self, "dossie", ligado)

    def _oculta_endereco(
        self, company_id: str, politica: PoliticaFrescor, agora: datetime
    ) -> bool:
        linhas = ler_empresa(self, company_id)
        if linhas is None:
            return True
        (empresa,) = _empresas(linhas, _Relogio(agora, politica)).values()
        return empresa.oculta_endereco()


class FiltroDeEmpresasInvalido(ErroSift, ValueError):
    """Filtro recusado; a mensagem não repete o valor recebido."""


class CursorInvalido(ErroSift, ValueError):
    """Tamanho ou cursor recusado; a mensagem não repete o valor recebido."""


@dataclass(frozen=True, slots=True)
class Filtros:
    """Filtros já conferidos; vazio (ou só espaços) é o mesmo que ausente. Combinam com E."""

    q: str = ""
    uf: str = ""
    municipio: str = ""
    situacao: str = ""
    origem: str = ""

    def __post_init__(self) -> None:
        for nome in ("q", "uf", "municipio", "situacao", "origem"):
            valor = (getattr(self, nome) or "").strip()
            if len(valor) > TAMANHO_MAXIMO_DO_FILTRO:
                raise FiltroDeEmpresasInvalido(
                    f"`{nome}` passa de {TAMANHO_MAXIMO_DO_FILTRO} caracteres."
                )
            object.__setattr__(self, nome, valor)
        if self.uf and self.uf.upper() not in UFS:
            raise FiltroDeEmpresasInvalido(
                "`uf` precisa ser a sigla de um estado ou do DF."
            )


# ---------------------------------------------------------------------- respostas
class Estado(StrEnum):
    PRESENTE = "presente"
    AUSENTE = "ausente"
    RESTRITO = "restrito"
    CONFLITANTE = "conflitante"
    DESATUALIZADO = "desatualizado"


class Leitura(BaseModel):
    valor: str | None = Field(
        description="`null` quando a fonte é restrita ou o contato está bloqueado."
    )
    fonte: str | None = Field(
        description="Código ou endereço da fonte; `null`: o banco não guarda a fonte."
    )
    lido_em: str | None = Field(
        description="Quando a fonte foi lida; `null` quando só há a data de gravação."
    )
    gravado_em: str
    desatualizada: bool


class Campo(BaseModel):
    estado: Estado
    leituras: list[Leitura] = Field(
        description="Vazia só quando `ausente`; mais de uma quando há mais de um valor."
    )


class ResumoDaEmpresa(BaseModel):
    company_id: str
    nome: Leitura
    cnpj_raiz: Campo
    uf: Campo
    municipio: Campo
    situacao: Campo
    origens: list[str]
    total_de_unidades: int


class EmpresaDaLista(BaseModel):
    """De quem é um Lead ou um bloqueio (#461), com as regras de `ResumoDaEmpresa`.

    Numa unidade, `company_id` e `nome` são da empresa dona; `municipio` e `uf`, da unidade.
    """

    company_id: str
    nome: Leitura
    municipio: Campo
    uf: Campo


class OpcoesDeFiltro(BaseModel):
    """Os valores que existem na base inteira do Workspace, em ordem alfabética."""

    ufs: list[str]
    municipios: list[str]
    situacoes: list[str]
    origens: list[str]


class PaginaDeEmpresas(BaseModel):
    itens: list[ResumoDaEmpresa]
    proximo: str | None
    total: int = Field(description="Empresas que atendem aos filtros.")
    total_na_base: int = Field(description="Empresas do Workspace, sem filtro.")
    opcoes: OpcoesDeFiltro


class UnidadeDaEmpresa(BaseModel):
    establishment_id: str
    cnpj: Campo
    endereco: Campo
    uf: Campo
    municipio: Campo
    situacao: Campo


class ApelidoDaEmpresa(BaseModel):
    nome: str
    origem: str
    gravado_em: str
    establishment_id: str | None


class RecursoDaEmpresa(BaseModel):
    tipo: str
    valor: str
    fonte: str
    lido_em: str | None
    gravado_em: str


class ContatoDaEmpresa(BaseModel):
    campo: str
    estado: Estado
    leitura: Leitura
    establishment_id: str | None
    bloqueado: bool = Field(
        default=False, description="Há contato bloqueado aqui; o valor não sai."
    )


class DetalheDaEmpresa(ResumoDaEmpresa):
    razao_social: Campo
    nome_fantasia: Campo
    cnae_principal: Campo
    unidades: list[UnidadeDaEmpresa]
    apelidos: list[ApelidoDaEmpresa]
    recursos: list[RecursoDaEmpresa]
    contatos: list[ContatoDaEmpresa]


# ---------------------------------------------------------------------- valores
def _so_digitos(valor: str) -> str:
    return re.sub(r"[^0-9]", "", valor)


def _texto(valor: str) -> str:
    """Sem acento, sem caixa, espaços colapsados; um texto sem nenhum caractere base vira vazio."""
    try:
        return normalizar_nome(valor)
    except IdentidadeInvalida:
        return ""


def _comparavel(campo: str, valor: str) -> str:
    if campo in ("cnpj", "telefone"):
        return _so_digitos(valor) or _texto(valor)
    return _texto(valor)


def _publicar(
    campo: str, valor: str, mascarar: Callable[[str], str] = mascarar_cpf_no_nome
) -> str:
    if campo == "telefone" and telefone_comercial(valor):
        return valor
    valor = mascarar(valor)
    if campo == UF:
        return valor.strip().upper()
    if campo == SITUACAO:
        return valor.strip().lower()
    return _so_digitos(valor) or valor if campo == "cnpj" else valor


def _instante(texto: str) -> datetime:
    lido = datetime.fromisoformat(texto)
    return lido if lido.tzinfo is not None else lido.replace(tzinfo=UTC)


def _origem(fonte: str) -> str:
    """O código da fonte; uma fonte gravada como endereço é a página lida, `site`."""
    return ORIGEM_SITE if fonte.startswith(("http://", "https://")) else fonte


@dataclass(frozen=True, slots=True)
class _Relogio:
    """O `agora` do pedido e a política de frescor."""

    agora: datetime
    politica: PoliticaFrescor

    def venceu(self, linha: Linha) -> bool:
        fonte = _origem(linha["fonte"])
        if not _CODIGO_DE_FONTE.fullmatch(fonte):
            fonte = _FONTE_SEM_CODIGO  # vale o prazo do campo
        try:
            avaliacao = self.politica.avaliar(
                linha["campo"],
                fonte,
                coletado_em=_instante(linha["lido_em"]),
                agora=self.agora,
            )
        except FrescorRecusado:
            return False  # leitura com data adiante do relógio não está vencida
        return avaliacao.situacao is Situacao.VENCIDO

    def leitura(self, linha: Linha) -> Leitura:
        valor = linha["valor"]
        return Leitura(
            valor=None if valor is None else _publicar(linha["campo"], valor),
            fonte=mascarar_cpf_no_nome(linha["fonte"]),
            lido_em=linha["lido_em"],
            gravado_em=linha["registrado_em"],
            desatualizada=self.venceu(linha),
        )


def _mais_recentes_por_fonte(linhas: Iterable[Linha]) -> list[Linha]:
    """De cada fonte, só as leituras do instante mais recente (podem ser várias, se divergem)."""
    por_fonte: dict[str, list[Linha]] = {}
    for linha in linhas:
        por_fonte.setdefault(linha["fonte"], []).append(linha)
    atuais: list[Linha] = []
    for grupo in por_fonte.values():
        ultima = max(_instante(x["lido_em"]) for x in grupo)
        atuais += [x for x in grupo if _instante(x["lido_em"]) == ultima]
    return atuais


def _um_por_valor(linhas: Iterable[Linha]) -> list[Linha]:
    """Valores distintos, cada um com a leitura mais recente, da mais nova para a mais antiga."""
    unicas: dict[str, Linha] = {}
    ordenadas = sorted(linhas, key=lambda x: _instante(x["lido_em"]), reverse=True)
    for linha in ordenadas:
        unicas.setdefault(_comparavel(linha["campo"], linha["valor"]), linha)
    return list(unicas.values())


def _mesma_origem(livre: Linha, restrita: Linha) -> bool:
    """Nas fontes de site vale a página; nas outras, ou sem a página, a fonte."""
    paginas = livre["pagina"], restrita["pagina"]
    fontes = livre["fonte"], restrita["fonte"]
    if all(paginas) and all(x in FONTES_SITE for x in fontes):
        return bool(paginas[0] == paginas[1])
    return bool(fontes[0] == fontes[1])


def _vigentes(linhas: Sequence[Linha]) -> list[Linha]:
    """As leituras de **um** alvo e campo que ainda valem (#442).

    A leitura livre sai quando há uma restrita da mesma origem, com data igual ou mais nova. É a
    única regra: contatos, campos, filtros, opções e a fonte do nome partem daqui.
    """
    restritas = [x for x in linhas if x["restrita"]]
    return [
        x
        for x in linhas
        if x["restrita"]
        or not any(
            _mesma_origem(x, r) and _instante(r["lido_em"]) >= _instante(x["lido_em"])
            for r in restritas
        )
    ]


def _tem_restrita_vigente(linhas: Sequence[Linha]) -> bool:
    """Se há uma restrita que nenhuma aberta mais nova da mesma origem substituiu (#449).

    `linhas` já passaram por `_vigentes`: a aberta que sobra é mais nova que as restritas da origem
    dela. O valor restrito não sai do banco, então decide a existência da leitura.
    """
    abertas = [x for x in linhas if not x["restrita"]]
    return any(
        r["restrita"] and not any(_mesma_origem(x, r) for x in abertas) for r in linhas
    )


def _tem_cpf(linha: Linha) -> bool:
    return CPF_MASCARA in mascarar_cpf_no_nome(linha["valor"] or "")


def _visiveis(linhas: Iterable[Linha]) -> list[Linha]:
    """O que se mostra de **um** alvo: os valores atuais de cada fonte, sem os restritos."""
    livres = [x for x in linhas if not x["restrita"]]
    if len(livres) < 2:
        return livres
    return _um_por_valor(_mais_recentes_por_fonte(livres))


def _estado_dos_visiveis(leituras: list[Leitura], *, conflito: bool) -> Estado:
    if conflito:
        return Estado.CONFLITANTE
    if all(x.desatualizada for x in leituras):
        return Estado.DESATUALIZADO
    return Estado.PRESENTE


def _campo(
    linhas: Sequence[Linha],
    relogio: _Relogio,
    *,
    coluna: tuple[str, str | None, str] | None = None,
) -> Campo:
    """O campo de **um** alvo. `coluna` é `(campo, valor, gravado_em)` do que está na própria entidade.

    O valor da entidade não tem fonte gravada. Se uma leitura mostra o mesmo valor, vale a fonte e a
    data dela. O endereço gravado não aparece quando o alvo só tem leitura restrita de endereço
    (#449): pode ser o mesmo que a fonte fechou.
    """
    visiveis = _visiveis(linhas)
    leituras = [relogio.leitura(x) for x in visiveis]
    nome, valor, gravado_em = coluna or ("", None, "")
    so_restritas = bool(linhas) and not visiveis
    if valor is not None and not (nome == "endereco" and so_restritas):
        igual = _comparavel(nome, valor)
        if all(_comparavel(x["campo"], x["valor"]) != igual for x in visiveis):
            leituras.append(_sem_fonte(nome, valor, gravado_em))
    if leituras:
        estado = _estado_dos_visiveis(leituras, conflito=len(leituras) > 1)
        return Campo(estado=estado, leituras=leituras)
    restritas = {x["fonte"]: x for x in _mais_recentes_por_fonte(linhas)}
    if restritas:
        return Campo(
            estado=Estado.RESTRITO,
            leituras=[relogio.leitura(x) for x in restritas.values()],
        )
    return Campo(estado=Estado.AUSENTE, leituras=[])


def _sem_fonte(
    campo: str, valor: str, gravado_em: str, fonte: str | None = None
) -> Leitura:
    return Leitura(
        valor=_publicar(campo, valor),
        fonte=fonte,
        lido_em=None,
        gravado_em=gravado_em,
        desatualizada=False,
    )


def _reunir(campos: Sequence[Campo]) -> Campo:
    """O campo da empresa a partir do dela e do de cada unidade.

    Unidades com valores diferentes não são conflito: a empresa tem os dois. O conflito de uma delas
    aparece no conjunto.
    """
    visiveis: dict[str, Leitura] = {}
    for leitura in (x for c in campos for x in c.leituras if x.valor is not None):
        chave = _texto(leitura.valor or "")
        atual = visiveis.get(chave)
        if atual is None or (leitura.lido_em or "") > (atual.lido_em or ""):
            visiveis[chave] = leitura
    if visiveis:
        leituras = list(visiveis.values())
        conflito = any(c.estado is Estado.CONFLITANTE for c in campos)
        return Campo(
            estado=_estado_dos_visiveis(leituras, conflito=conflito), leituras=leituras
        )
    restrito = next((c for c in campos if c.estado is Estado.RESTRITO), None)
    return restrito or Campo(estado=Estado.AUSENTE, leituras=[])


# ---------------------------------------------------------------------- empresa
class _Empresa:
    """As linhas de uma Company, separadas por alvo e por campo."""

    def __init__(
        self, company: Linha, relogio: _Relogio, mascarar: Callable[[str], str]
    ) -> None:
        self.company = company
        self.mascarar = mascarar
        self.unidades: list[Linha] = []
        self.apelidos: list[Linha] = []
        self.leituras: list[Linha] = []
        #: Claims dos campos pedidos, com a prova; só a decisão de endereço os usa (#458).
        self.claims: list[Linha] = []
        self._relogio = relogio
        self._por_alvo: dict[tuple[str | None, str], list[Linha]] | None = None
        self.nome = mascarar(company["nome"])
        self.chave = (_texto(self.nome), str(company["company_id"]))
        #: A regra de contato bloqueado, quando há bloqueio ativo (#529).
        self._regra: ContatosBloqueados | None = None
        self._nome_bloqueado = False

    def aplicar(self, regra: ContatosBloqueados) -> None:
        """Nome com contato bloqueado sai pelo texto de substituição, que passa a ordenar."""
        self._regra = regra
        self._nome_bloqueado = self.esconde(self.nome)
        if self._nome_bloqueado:
            self.chave = (_texto(TEXTO_BLOQUEADO), self.chave[1])

    def esconde(self, *textos: str) -> bool:
        """Se a regra aplicada esconde algum dos textos desta empresa."""
        if self._regra is None:
            return False
        unidades = tuple(x["establishment_id"] for x in self.unidades)
        return _tem_bloqueado(self._regra, unidades, *textos)

    def linhas(self, unidade: str | None, *campos: str) -> list[Linha]:
        if self._por_alvo is None:
            gravadas: dict[tuple[str | None, str], list[Linha]] = {}
            for x in self.leituras:
                gravadas.setdefault((_unidade_de(x), x["campo"]), []).append(x)
            self._por_alvo = {k: _vigentes(v) for k, v in gravadas.items()}
        return [x for c in campos for x in self._por_alvo.get((unidade, c), ())]

    def _do_campo(self, unidade: str | None, campo: str) -> list[Linha]:
        """As leituras de um campo da tela; o município sem nenhum nome lido usa o código."""
        if campo != MUNICIPIO:
            return self.linhas(unidade, campo)
        nomes = self.linhas(unidade, *_MUNICIPIO)
        return nomes or self.linhas(unidade, _MUNICIPIO_CODIGO)

    def _alvos(self) -> list[str | None]:
        """A própria empresa (`None`) e cada unidade."""
        return [None, *(x["establishment_id"] for x in self.unidades)]

    def campo(self, unidade: str | None, campo: str) -> Campo:
        return _campo(self._do_campo(unidade, campo), self._relogio)

    def reunido(self, campo: str) -> Campo:
        """O campo da empresa e das unidades juntas."""
        return _reunir([self.campo(x, campo) for x in self._alvos()])

    def valores(self, campo: str) -> dict[str, str]:
        """Os valores que `reunido` mostra, pela forma comparável: é o que o filtro e as opções usam."""
        publicados = (
            _publicar(x["campo"], x["valor"], self.mascarar)
            for alvo in self._alvos()
            for x in _visiveis(self._do_campo(alvo, campo))
        )
        return {_texto(valor): valor for valor in publicados}

    def origens(self) -> list[str]:
        fontes = {self.mascarar(_origem(x["fonte"])) for x in self.leituras}
        return sorted(
            fontes | ({ORIGEM_MIGRACAO} if self.company["migrada"] else set())
        )

    def apelidos_visiveis(self) -> list[Linha]:
        """Sem o apelido cuja fonte, na leitura de nome mais nova do mesmo alvo, é restrita (#449)."""
        return [x for x in self.apelidos if not self._fechou(x)]

    def _fechou(self, apelido: Linha) -> bool:
        # O apelido não tem página: vale a fonte, juntando os campos de nome.
        nomes = [
            {**x, "pagina": None}
            for x in self.linhas(_unidade_de(apelido), *_NOMES)
            if x["fonte"] == apelido["origem"]
        ]
        return bool(nomes) and all(x["restrita"] for x in _vigentes(nomes))

    def razao_social_fechada(self) -> bool:
        """A empresa ou uma unidade tem leitura restrita vigente de razão social (#449)."""
        return any(
            _tem_restrita_vigente(self.linhas(alvo, "razao_social"))
            for alvo in self._alvos()
        )

    def razao_social_do_claim_fechada(self) -> bool:
        """Um Claim de razão social de prova restrita, ou com CPF, ainda vale (#458).

        A leitura de site só liga a empresa ao Claim. Para a vigência da #449, o valor com CPF
        conta como restrito, e só uma leitura aberta, sem CPF, da mesma origem o substitui. Aberta
        que não sustenta o Claim não substitui nada.
        """
        for alvo in self._alvos():
            claims = [
                {**x, "restrita": bool(x["restrita"]) or _tem_cpf(x)}
                for x in self.claims
                if x["campo"] == "razao_social" and _unidade_de(x) == alvo
            ]
            claims = [x for x in claims if x["restrita"] or x["sustenta"]]
            if not claims:
                continue
            abertas = [
                x
                for x in self.linhas(alvo, "razao_social")
                if not x["restrita"] and not _tem_cpf(x)
            ]
            if _tem_restrita_vigente(_vigentes([*claims, *abertas])):
                return True
        return False

    def oculta_endereco(self) -> bool:
        """Se o endereço de todas as unidades some: a página e o dossiê decidem por aqui.

        CPF mascarado no nome ou na razão social exibida (#313), razão social restrita
        vigente (#449), ou Claim de razão social restrito ou com CPF (#458).
        """
        razao = self.reunido("razao_social").leituras
        return (
            CPF_MASCARA in self.nome
            or any(CPF_MASCARA in (x.valor or "") for x in razao)
            or self.razao_social_fechada()
            or self.razao_social_do_claim_fechada()
        )

    def nome_com_fonte(self) -> Leitura:
        """O nome gravado, com a fonte da leitura que mostra o mesmo nome, se houver."""
        nome, igual = self.company["nome"], _texto(self.company["nome"])
        iguais = [
            x
            for alvo in self._alvos()
            for x in self.linhas(alvo, *_NOMES)
            if not x["restrita"] and _texto(x["valor"]) == igual
        ]
        if iguais:
            leitura = self._relogio.leitura(_um_por_valor(iguais)[0])
            return leitura.model_copy(update={"valor": self.nome})
        fonte = ORIGEM_MIGRACAO if self.company["migrada"] else None
        return _sem_fonte("nome", nome, self.company["criado_em"], fonte)

    def nome_na_resposta(self) -> Leitura:
        """O nome com a fonte; o bloqueado sai pelo texto de substituição."""
        nome = self.nome_com_fonte()
        if self._nome_bloqueado:
            return nome.model_copy(update={"valor": TEXTO_BLOQUEADO})
        return nome

    def resumo(self) -> ResumoDaEmpresa:
        coluna = ("cnpj_raiz", self.company["cnpj_raiz"], self.company["criado_em"])
        return ResumoDaEmpresa(
            company_id=self.company["company_id"],
            nome=self.nome_na_resposta(),
            cnpj_raiz=_campo((), self._relogio, coluna=coluna),
            uf=self.reunido(UF),
            municipio=self.reunido(MUNICIPIO),
            situacao=self.reunido(SITUACAO),
            origens=self.origens(),
            total_de_unidades=len(self.unidades),
        )

    def unidade(self, linha: Linha, *, ocultar_endereco: bool) -> UnidadeDaEmpresa:
        id_, gravada = linha["establishment_id"], linha["criado_em"]

        def da_entidade(campo: str, valor: str | None) -> Campo:
            coluna = (campo, valor, gravada)
            return _campo(self.linhas(id_, campo), self._relogio, coluna=coluna)

        return UnidadeDaEmpresa(
            establishment_id=id_,
            cnpj=da_entidade("cnpj", linha["cnpj_completo"]),
            endereco=Campo(estado=Estado.AUSENTE, leituras=[])
            if ocultar_endereco
            else da_entidade("endereco", linha["endereco"]),
            uf=self.campo(id_, UF),
            municipio=self.campo(id_, MUNICIPIO),
            situacao=self.campo(id_, SITUACAO),
        )

    def contatos(self) -> list[ContatoDaEmpresa]:
        """Cada contato distinto do alvo, com a leitura mais recente; o restrito sai sem o valor."""
        saida: list[ContatoDaEmpresa] = []
        for campo in CONTATOS:
            for unidade in self._alvos():
                linhas = self.linhas(unidade, campo)
                visiveis = _um_por_valor(x for x in linhas if not x["restrita"])
                restritas = _mais_recentes_por_fonte(x for x in linhas if x["restrita"])
                unicas = {x["fonte"]: x for x in restritas}
                saida += [
                    self._contato(unidade, x) for x in (*visiveis, *unicas.values())
                ]
        return saida

    def _contato(self, unidade: str | None, linha: Linha) -> ContatoDaEmpresa:
        leitura = self._relogio.leitura(linha)
        estado = (
            Estado.RESTRITO
            if linha["restrita"]
            else _estado_dos_visiveis([leitura], conflito=False)
        )
        return ContatoDaEmpresa(
            campo=linha["campo"],
            estado=estado,
            leitura=leitura,
            establishment_id=unidade,
        )


def _unidade_de(linha: Linha) -> str | None:
    return linha["alvo_id"] if linha["alvo_tipo"] == "establishment" else None


def _empresas(linhas: Linhas, relogio: _Relogio) -> dict[str, _Empresa]:
    # A máscara é pura, e os mesmos textos (fonte, UF, município, nome) se repetem pela base:
    # a memória vale só para este pedido e morre com ele.
    mascarar = functools.cache(mascarar_cpf_no_nome)
    empresas = {
        x["company_id"]: _Empresa(x, relogio, mascarar) for x in linhas["companies"]
    }
    for x in linhas["unidades"]:
        empresas[x["company_id"]].unidades.append(x)
    for x in linhas["apelidos"]:
        empresas[x["company_id"]].apelidos.append(x)
    for x in linhas["leituras"]:
        empresas[x["company_id"]].leituras.append(x)
    for x in linhas["claims"]:
        # O Claim de um alvo que não existe não tem Company (#459): fica fora.
        if x["company_id"] in empresas:
            empresas[x["company_id"]].claims.append(x)
    return empresas


def _aplicar_regras(
    empresas: Mapping[str, _Empresa],
    bloqueados: Mapping[str, ContatosBloqueados] | None,
) -> None:
    """Uma conferência de nome por empresa, mesmo com vários alvos dela."""
    for id_, regra in (bloqueados or {}).items():
        if id_ in empresas:
            empresas[id_].aplicar(regra)


def empresas_dos_alvos(
    linhas: Linhas,
    alvos: Iterable[tuple[str, str]],
    *,
    politica: PoliticaFrescor,
    agora: datetime,
    bloqueados: Mapping[str, ContatosBloqueados] | None = None,
) -> dict[tuple[str, str], EmpresaDaLista]:
    """A empresa de cada alvo `(tipo, id)`; o alvo que não é do Workspace não entra.

    `bloqueados` (`company_id` -> regra da empresa) esconde o nome com contato bloqueado.
    """
    empresas = _empresas(linhas, _Relogio(agora, politica))
    _aplicar_regras(empresas, bloqueados)
    donas = {x["establishment_id"]: x["company_id"] for x in linhas["unidades"]}
    saida: dict[tuple[str, str], EmpresaDaLista] = {}
    for tipo, id_ in set(alvos):
        unidade = id_ if tipo == "establishment" else None
        empresa = empresas.get(donas.get(id_, "") if unidade else id_)
        if empresa is None:
            continue
        # A empresa junta o dela e o das unidades; a unidade mostra só o dela.
        municipio, uf = (
            (empresa.reunido(MUNICIPIO), empresa.reunido(UF))
            if unidade is None
            else (empresa.campo(unidade, MUNICIPIO), empresa.campo(unidade, UF))
        )
        saida[tipo, id_] = EmpresaDaLista(
            company_id=empresa.company["company_id"],
            nome=empresa.nome_na_resposta(),
            municipio=municipio,
            uf=uf,
        )
    return saida


# ---------------------------------------------------------------------- listagem
def _no_apelido(empresa: _Empresa, palavras: list[str]) -> bool:
    """A regra é conferida só no apelido que casa; o que a ficha esconde não é procurado."""
    for x in empresa.apelidos_visiveis():
        nome = empresa.mascarar(x["nome"])
        casa = all(p in _texto(nome) for p in palavras)
        if casa and not empresa.esconde(nome, empresa.mascarar(x["origem"])):
            return True
    return False


def _tem_texto(empresa: _Empresa, q: str) -> bool:
    """Todas as palavras no nome ou num mesmo apelido; só dígitos também procura o começo do CNPJ.

    Nome com contato bloqueado só é achado pelo texto de substituição (#529).
    """
    palavras = _texto(q).split()
    nome = empresa.chave[0]
    if palavras and (
        all(p in nome for p in palavras) or _no_apelido(empresa, palavras)
    ):
        return True
    digitos = _so_digitos(q) if _SO_CNPJ.fullmatch(q) else ""
    cnpjs = [empresa.company["cnpj_raiz"]]
    cnpjs += [x["cnpj_completo"] for x in empresa.unidades]
    return bool(digitos) and any(c and c.startswith(digitos) for c in cnpjs)


@dataclass(frozen=True, slots=True)
class _Valores:
    """Os valores filtráveis de uma empresa, pela forma comparável; não dependem do relógio."""

    ufs: dict[str, str]
    municipios: dict[str, str]
    situacoes: dict[str, str]
    origens: list[str]

    @classmethod
    def de(cls, empresa: _Empresa) -> "_Valores":
        return cls(
            empresa.valores(UF),
            empresa.valores(MUNICIPIO),
            empresa.valores(SITUACAO),
            empresa.origens(),
        )


def _atende(empresa: _Empresa, valores: _Valores, filtros: Filtros) -> bool:
    return (
        (not filtros.uf or _texto(filtros.uf) in valores.ufs)
        and (not filtros.municipio or _texto(filtros.municipio) in valores.municipios)
        and (not filtros.situacao or _texto(filtros.situacao) in valores.situacoes)
        and (not filtros.origem or filtros.origem in valores.origens)
        and (not filtros.q or _tem_texto(empresa, filtros.q))
    )


def _opcoes(todos: Sequence[_Valores]) -> OpcoesDeFiltro:
    def em_ordem(dicionarios: Iterable[dict[str, str]]) -> list[str]:
        juntos: dict[str, str] = {}
        for d in dicionarios:
            juntos.update(d)
        return [juntos[chave] for chave in sorted(juntos)]

    return OpcoesDeFiltro(
        ufs=em_ordem(x.ufs for x in todos),
        municipios=em_ordem(x.municipios for x in todos),
        situacoes=em_ordem(x.situacoes for x in todos),
        origens=sorted({o for x in todos for o in x.origens}),
    )


def _conferir_tamanho(tamanho: int) -> None:
    if not 1 <= tamanho <= TAMANHO_MAXIMO_DA_PAGINA:
        raise CursorInvalido(
            f"`tamanho` precisa ser um inteiro de 1 a {TAMANHO_MAXIMO_DA_PAGINA}."
        )


def listar(
    linhas: Linhas,
    filtros: Filtros,
    *,
    tamanho: int,
    apos: str | None,
    politica: PoliticaFrescor,
    agora: datetime,
    bloqueados: Mapping[str, ContatosBloqueados] | None = None,
) -> PaginaDeEmpresas:
    """Uma página, por nome (sem acento nem caixa) e `company_id`.

    `apos` é o `company_id` do último item já entregue: a página seguinte começa depois da posição dele
    na ordem, não de uma contagem. Uma empresa incluída no meio não repete nem pula as que já existiam.
    Com `bloqueados`, o nome com contato bloqueado sai, ordena e é procurado já substituído (#529).
    """
    _conferir_tamanho(tamanho)
    empresas = _empresas(linhas, _Relogio(agora, politica))
    _aplicar_regras(empresas, bloqueados)
    if apos is not None and apos not in empresas:
        raise CursorInvalido(
            "O cursor não é desta base: recomece pela primeira página."
        )
    valores = {id_: _Valores.de(e) for id_, e in empresas.items()}
    atendem = sorted(
        (e for id_, e in empresas.items() if _atende(e, valores[id_], filtros)),
        key=lambda e: e.chave,
    )
    depois = (
        atendem
        if apos is None
        else [e for e in atendem if e.chave > empresas[apos].chave]
    )
    pagina = [e.resumo() for e in depois[:tamanho]]
    return PaginaDeEmpresas(
        itens=pagina,
        proximo=pagina[-1].company_id if len(depois) > tamanho else None,
        total=len(atendem),
        total_na_base=len(empresas),
        opcoes=_opcoes(list(valores.values())),
    )


def _recursos(linhas: Iterable[Linha]) -> list[RecursoDaEmpresa]:
    """Cada recurso uma vez, com a ocorrência gravada por último, na ordem em que apareceu.

    A página do cadastro fica fora: é a origem do dado, não um site da empresa.
    """
    unicos: dict[tuple[str, str], Linha] = {}
    for x in linhas:
        if x["valor"] != _PAGINA_DO_CADASTRO:
            unicos[(x["tipo"], x["valor"])] = x
    return [
        RecursoDaEmpresa(
            tipo=x["tipo"],
            valor=mascarar_cpf_no_nome(x["valor"]),
            fonte=mascarar_cpf_no_nome(x["fonte"]),
            lido_em=x["lido_em"],
            gravado_em=x["criado_em"],
        )
        for x in unicos.values()
    ]


def regras_de_contato(
    servico: ListasGravadas, ws: str, empresas: Iterable[str]
) -> dict[str, ContatosBloqueados]:
    """A regra de contato bloqueado de cada empresa: ficha, listas, listagem e prévia usam esta.

    Sem bloqueio ativo, nada além dele é lido; com ele, os domínios das empresas vêm em lote.
    """
    ativos = servico.bloqueios_ativos(ws)
    if not ativos:
        return {}
    lidos = servico.contatos_dos(ws, [Alvo("company", c) for c in empresas])
    return {
        alvo.id: ContatosBloqueados(ws, alvo.id, ativos, contatos.dominios)
        for alvo, (_, contatos) in lidos.items()
    }


def _tem_bloqueado(
    bloqueados: ContatosBloqueados, unidades: tuple[str, ...], *textos: str | None
) -> bool:
    return any(
        bloqueados.no_texto(t, unidades=unidades) for t in textos if t is not None
    )


def _sem_bloqueado(
    campo: Campo, bloqueados: ContatosBloqueados, unidades: tuple[str, ...]
) -> Campo:
    leituras = [
        x.model_copy(update={"valor": TEXTO_BLOQUEADO})
        if x.valor and bloqueados.no_texto(x.valor, unidades=unidades)
        else x
        for x in campo.leituras
    ]
    return campo.model_copy(update={"leituras": leituras})


def _nome_sem_bloqueado(
    nome: Leitura, bloqueados: ContatosBloqueados, unidades: tuple[str, ...]
) -> Leitura:
    """O nome segue a regra de contato bloqueado, na ficha."""
    if nome.valor and bloqueados.no_texto(nome.valor, unidades=unidades):
        return nome.model_copy(update={"valor": TEXTO_BLOQUEADO})
    return nome


def _contatos_livres(
    contatos: list[ContatoDaEmpresa], bloqueados: ContatosBloqueados
) -> list[ContatoDaEmpresa]:
    """O bloqueado sai sem valor nem fonte; um aviso só por campo e alvo."""
    saida: list[ContatoDaEmpresa] = []
    avisados: set[tuple[str, str | None]] = set()
    for c in contatos:
        valor = c.leitura.valor
        if valor is None or not bloqueados.contato(c.establishment_id, c.campo, valor):
            saida.append(c)
        elif (c.campo, c.establishment_id) not in avisados:
            avisados.add((c.campo, c.establishment_id))
            leitura = c.leitura.model_copy(update={"valor": None, "fonte": None})
            saida.append(c.model_copy(update={"leitura": leitura, "bloqueado": True}))
    return saida


def _ocultar_contatos(
    detalhe: DetalheDaEmpresa, bloqueados: ContatosBloqueados
) -> DetalheDaEmpresa:
    unidades = tuple(u.establishment_id for u in detalhe.unidades)

    def livre(campo: Campo) -> Campo:
        return _sem_bloqueado(campo, bloqueados, unidades)

    def tem(*textos: str | None) -> bool:
        return _tem_bloqueado(bloqueados, unidades, *textos)

    return detalhe.model_copy(
        update={
            "nome": _nome_sem_bloqueado(detalhe.nome, bloqueados, unidades),
            "razao_social": livre(detalhe.razao_social),
            "nome_fantasia": livre(detalhe.nome_fantasia),
            "unidades": [
                u.model_copy(update={"endereco": livre(u.endereco)})
                for u in detalhe.unidades
            ],
            "apelidos": [
                a.model_copy(update={"nome": TEXTO_BLOQUEADO}) if tem(a.nome) else a
                for a in detalhe.apelidos
                if not tem(a.origem)
            ],
            "recursos": [r for r in detalhe.recursos if not tem(r.valor, r.fonte)],
            "contatos": _contatos_livres(detalhe.contatos, bloqueados),
        }
    )


def detalhar(
    linhas: Linhas,
    *,
    politica: PoliticaFrescor,
    agora: datetime,
    bloqueados: ContatosBloqueados | None = None,
) -> DetalheDaEmpresa:
    (empresa,) = _empresas(linhas, _Relogio(agora, politica)).values()
    ocultar_endereco = empresa.oculta_endereco()
    detalhe = DetalheDaEmpresa(
        **{nome: valor for nome, valor in empresa.resumo()},
        razao_social=empresa.reunido("razao_social"),
        nome_fantasia=empresa.reunido("nome_fantasia"),
        cnae_principal=empresa.reunido("cnae_principal"),
        unidades=[
            empresa.unidade(x, ocultar_endereco=ocultar_endereco)
            for x in empresa.unidades
        ],
        apelidos=[
            ApelidoDaEmpresa(
                nome=mascarar_cpf_no_nome(x["nome"]),
                origem=mascarar_cpf_no_nome(x["origem"]),
                gravado_em=x["criado_em"],
                establishment_id=_unidade_de(x),
            )
            for x in empresa.apelidos_visiveis()
        ],
        recursos=_recursos(linhas["recursos"]),
        contatos=empresa.contatos(),
    )
    return detalhe if bloqueados is None else _ocultar_contatos(detalhe, bloqueados)


def ler_base(base: BaseDeEmpresas) -> Linhas:
    with base.abrir() as leitor:
        return leitor.ler_base(base.workspace_id, CAMPOS)


def ler_regras(
    base: BaseDeEmpresas, linhas: Linhas
) -> Mapping[str, ContatosBloqueados]:
    """A regra de contato bloqueado de cada empresa lida; vazio sem a ligação."""
    if base.regras_das_empresas is None:
        return {}
    ids = [x["company_id"] for x in linhas["companies"]]
    return base.regras_das_empresas(base.workspace_id, ids)


def ler_empresa(base: BaseDeEmpresas, company_id: str) -> Linhas | None:
    with base.abrir() as leitor:
        return leitor.ler_empresa(base.workspace_id, company_id, CAMPOS)
