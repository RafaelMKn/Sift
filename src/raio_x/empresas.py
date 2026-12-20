"""Empresas, unidades, apelidos e identidade de recursos de um Workspace (ADR 0010, #102).

Camada de Domínio: só regras e tipos, sem SQL. O armazenamento entra por injeção como
`ArmazenamentoEmpresas` (uma porta); a ligação a um adaptador é feita pela `cli`.

Regras de identidade (ADR 0010, Aceita desde 19/12/2026):
- o CNPJ raiz relaciona Companies (`companies_da_mesma_raiz`); não as funde;
- o CNPJ completo identifica a unidade e é único por Workspace;
- um domínio compartilhado é uma só ResourceIdentity e não funde unidades; a chave do tipo
  domínio é o domínio registrável (eTLD+1), de modo que `loja.example.com` e `example.com`
  dão a mesma chave;
- nome igual gera, no máximo, um Alias por titular; não há regra de fusão.

Chaves naturais da gravação idempotente: Company por `company_id` (o Sift gera o id; o CNPJ
raiz não é chave), Establishment por `cnpj_completo` (ou por `establishment_id` sem CNPJ),
Alias por `(alvo, nome_normalizado, origem)`, ResourceIdentity por `(tipo, valor_canonico)`.
Reenviar a mesma entrada devolve a linha existente e não grava nada.
"""

import ipaddress
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from typing import Any, Protocol
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from publicsuffixlist import PublicSuffixList

from raio_x.erros import ConflitoDeIdentidade, ErroSift, ReferenciaInexistente

TIPOS_DE_ALVO = ("company", "establishment")
TIPOS_DE_RECURSO = ("dominio", "url_canonica", "perfil_plataforma")

Linha = dict[str, Any]

_WORKSPACE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_ROTULO_DNS = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_PERFIL = re.compile(r"[a-z0-9_.-]+/[a-z0-9_.-]+")
_PESOS_12 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
_PESOS_13 = (6, *_PESOS_12)


class IdentidadeInvalida(ErroSift, ValueError):
    """Entrada recusada pelas regras de identidade. A mensagem não repete o valor recebido."""


@dataclass(frozen=True, slots=True)
class Alvo:
    """Par de tipo e id de uma Company ou de uma Establishment (ADR 0010, "Alvo")."""

    tipo: str
    id: str


@dataclass(frozen=True, slots=True)
class Company:
    workspace_id: str
    company_id: str
    nome: str
    cnpj_raiz: str | None
    criado_em: str


@dataclass(frozen=True, slots=True)
class Establishment:
    workspace_id: str
    establishment_id: str
    company_id: str
    cnpj_completo: str | None
    endereco: str | None
    criado_em: str


@dataclass(frozen=True, slots=True)
class Alias:
    workspace_id: str
    alias_id: str
    alvo: Alvo
    nome: str
    nome_normalizado: str
    origem: str
    criado_em: str


@dataclass(frozen=True, slots=True)
class ResourceIdentity:
    workspace_id: str
    tipo: str
    valor_canonico: str
    criado_em: str


@dataclass(frozen=True, slots=True)
class Gravacao[T]:
    """Resultado de uma gravação idempotente: a entidade e se esta chamada a criou."""

    entidade: T
    criada: bool


# ---------------------------------------------------------------------- normalização
def validar_workspace(valor: str) -> str:
    if not isinstance(valor, str) or not _WORKSPACE.fullmatch(valor):
        raise IdentidadeInvalida(
            "workspace_id inválido: use de 1 a 64 caracteres ASCII (letras, dígitos, '.', '_', '-')."
        )
    return valor


def _digito(base: str, pesos: tuple[int, ...]) -> str:
    resto = sum(int(d) * p for d, p in zip(base, pesos, strict=True)) % 11
    return "0" if resto < 2 else str(11 - resto)


def normalizar_cnpj(valor: str) -> str:
    """CNPJ completo só com os 14 dígitos, com dígitos verificadores conferidos."""
    texto = re.sub(r"[.\-/\s]", "", valor) if isinstance(valor, str) else ""
    if not re.fullmatch(r"[0-9]{14}", texto) or len(set(texto)) == 1:
        raise IdentidadeInvalida(
            "CNPJ inválido: informe 14 dígitos com dígitos verificadores corretos."
        )
    d1 = _digito(texto[:12], _PESOS_12)
    d2 = _digito(texto[:12] + d1, _PESOS_13)
    if texto[12:] != d1 + d2:
        raise IdentidadeInvalida(
            "CNPJ inválido: informe 14 dígitos com dígitos verificadores corretos."
        )
    return texto


def normalizar_cnpj_raiz(valor: str) -> str:
    """CNPJ raiz: os 8 primeiros dígitos (sem dígito verificador próprio)."""
    texto = re.sub(r"[.\-/\s]", "", valor) if isinstance(valor, str) else ""
    if not re.fullmatch(r"[0-9]{8}", texto):
        raise IdentidadeInvalida("CNPJ raiz inválido: informe 8 dígitos.")
    return texto


def cnpj_raiz_de(cnpj_completo: str) -> str:
    return normalizar_cnpj(cnpj_completo)[:8]


def normalizar_nome(valor: str) -> str:
    """Nome para comparar Aliases: sem acento, sem caixa, espaços colapsados."""
    texto = unicodedata.normalize("NFKD", valor if isinstance(valor, str) else "")
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = " ".join(texto.casefold().split())
    if not texto:
        raise IdentidadeInvalida(
            "Nome vazio: informe um nome com ao menos um caractere."
        )
    return texto


@cache
def _sufixos_publicos() -> PublicSuffixList:
    """Lista de sufixos públicos do pacote `publicsuffixlist`: versionada no `uv.lock`, lida do disco.

    Nenhuma consulta de rede, nem em execução nem nos testes. A lista inclui a seção privada
    (hospedagens compartilhadas), de modo que clientes distintos de uma mesma hospedagem não
    dividem a chave. Sufixo fora da lista é recusado em vez de aceito como "desconhecido".
    """
    return PublicSuffixList(accept_unknown=False)


def _eh_ip(texto: str) -> bool:
    try:
        ipaddress.ip_address(texto.removeprefix("[").removesuffix("]"))
    except ValueError:
        return False
    return True


def _dominio(valor: str) -> str:
    """Domínio registrável (eTLD+1) do host, em minúsculas e em ASCII (ADR 0010).

    `www.example.com`, `loja.example.com` e `example.com` dão `example.com`;
    `loja.example.com.br` dá `example.com.br`. Recusa IP, porta, esquema, caminho, credencial,
    rótulo malformado, sufixo desconhecido e valor que seja só um sufixo público.
    """
    texto = valor.strip().lower().rstrip(".")
    if _eh_ip(texto):
        raise IdentidadeInvalida(
            "Domínio inválido: um endereço IP não é um domínio; informe o nome de domínio."
        )
    try:
        ascii_ = texto.encode("idna").decode("ascii")
    except UnicodeError:
        ascii_ = ""
    rotulos = ascii_.split(".")
    if not all(_ROTULO_DNS.fullmatch(r) for r in rotulos) or len(ascii_) > 253:
        raise IdentidadeInvalida(
            "Domínio inválido: informe só o nome de domínio, sem esquema, caminho nem credencial."
        )
    sufixos = _sufixos_publicos()
    if sufixos.publicsuffix(ascii_) is None:
        raise IdentidadeInvalida(
            "Domínio inválido: sufixo público desconhecido; o domínio precisa terminar num sufixo da lista pública."
        )
    registravel = sufixos.privatesuffix(ascii_)
    if registravel is None:
        raise IdentidadeInvalida(
            "Domínio inválido: o valor é só um sufixo público; informe o domínio registrável."
        )
    return registravel


def _url_canonica(valor: str) -> str:
    try:
        partes = urlsplit(valor.strip())
        host = partes.hostname
        porta = partes.port
    except ValueError:
        host, porta, partes = None, None, urlsplit("")
    if (
        partes.scheme.lower() not in ("http", "https")
        or not host
        or "@" in partes.netloc
    ):
        raise IdentidadeInvalida(
            "URL inválida: use http ou https, com host e sem credencial."
        )
    rede = _dominio_de_host(host) + (f":{porta}" if porta else "")
    return urlunsplit((partes.scheme.lower(), rede, partes.path, partes.query, ""))


def _dominio_de_host(host: str) -> str:
    try:
        return host.lower().encode("idna").decode("ascii")
    except UnicodeError as erro:
        raise IdentidadeInvalida(
            "URL inválida: use http ou https, com host e sem credencial."
        ) from erro


def _perfil(valor: str) -> str:
    texto = valor.strip().lower()
    if not _PERFIL.fullmatch(texto):
        raise IdentidadeInvalida("Perfil inválido: use 'plataforma/handle'.")
    return texto


_NORMALIZADORES_DE_RECURSO: dict[str, Callable[[str], str]] = {
    "dominio": _dominio,
    "url_canonica": _url_canonica,
    "perfil_plataforma": _perfil,
}


def normalizar_recurso(tipo: str, valor: str) -> str:
    """Valor canônico de um recurso externo, conforme o tipo. Tipo desconhecido é recusado."""
    normalizador = (
        _NORMALIZADORES_DE_RECURSO.get(tipo) if isinstance(tipo, str) else None
    )
    if normalizador is None:
        raise IdentidadeInvalida(
            f"Tipo de recurso desconhecido; use um de: {', '.join(TIPOS_DE_RECURSO)}."
        )
    if not isinstance(valor, str) or not valor.strip():
        raise IdentidadeInvalida("Valor do recurso vazio.")
    return normalizador(valor)


def texto_obrigatorio(nome: str, valor: str | None) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise IdentidadeInvalida(f"{nome} é obrigatório.")
    return valor.strip()


def alvo_valido(alvo: Alvo) -> Alvo:
    if alvo.tipo not in TIPOS_DE_ALVO:
        raise IdentidadeInvalida(
            f"Tipo de alvo desconhecido; use um de: {', '.join(TIPOS_DE_ALVO)}."
        )
    texto_obrigatorio("id do alvo", alvo.id)
    return alvo


# ---------------------------------------------------------------------- porta
class ArmazenamentoEmpresas(Protocol):
    """Porta de persistência. Toda operação leva `workspace_id`; `inserir_*` não sobrescreve.

    Os `inserir_*` devolvem True quando criaram a linha e False quando a chave natural já
    existia (nenhuma linha é alterada). O adaptador não aplica regra de domínio.
    """

    def inserir_company(
        self,
        workspace_id: str,
        company_id: str,
        nome: str,
        cnpj_raiz: str | None,
        criado_em: str,
    ) -> bool: ...

    def obter_company(self, workspace_id: str, company_id: str) -> Linha | None: ...

    def listar_companies_da_raiz(
        self, workspace_id: str, cnpj_raiz: str
    ) -> list[Linha]: ...

    def inserir_estabelecimento(
        self,
        workspace_id: str,
        establishment_id: str,
        company_id: str,
        cnpj_completo: str | None,
        endereco: str | None,
        criado_em: str,
    ) -> bool: ...

    def obter_estabelecimento(
        self, workspace_id: str, establishment_id: str
    ) -> Linha | None: ...

    def obter_estabelecimento_por_cnpj(
        self, workspace_id: str, cnpj_completo: str
    ) -> Linha | None: ...

    def listar_estabelecimentos(
        self, workspace_id: str, company_id: str
    ) -> list[Linha]: ...

    def inserir_alias(
        self,
        workspace_id: str,
        alias_id: str,
        alvo_tipo: str,
        alvo_id: str,
        nome: str,
        nome_normalizado: str,
        origem: str,
        criado_em: str,
    ) -> bool: ...

    def obter_alias(
        self,
        workspace_id: str,
        alvo_tipo: str,
        alvo_id: str,
        nome_normalizado: str,
        origem: str,
    ) -> Linha | None: ...

    def listar_aliases(
        self, workspace_id: str, alvo_tipo: str, alvo_id: str
    ) -> list[Linha]: ...

    def inserir_recurso(
        self, workspace_id: str, tipo: str, valor_canonico: str, criado_em: str
    ) -> bool: ...

    def obter_recurso(
        self, workspace_id: str, tipo: str, valor_canonico: str
    ) -> Linha | None: ...


def exigir(linha: Linha | None) -> Linha:
    """A linha que acabou de ser gravada (ou que já existia); só some se o banco mudou por fora."""
    if linha is None:
        raise ReferenciaInexistente("Registro não encontrado depois da gravação.")
    return linha


def _agora() -> datetime:
    return datetime.now(UTC)


def _novo_id() -> str:
    return uuid4().hex


def _company(linha: Linha) -> Company:
    return Company(**linha)


def _estabelecimento(linha: Linha) -> Establishment:
    return Establishment(**linha)


def _alias(linha: Linha) -> Alias:
    campos = {k: v for k, v in linha.items() if k not in ("alvo_tipo", "alvo_id")}
    return Alias(alvo=Alvo(linha["alvo_tipo"], linha["alvo_id"]), **campos)


class ServicoEmpresas:
    """Casos de uso de identidade de empresas. O relógio e o gerador de ids são injetáveis."""

    def __init__(
        self,
        armazenamento: ArmazenamentoEmpresas,
        *,
        agora: Callable[[], datetime] = _agora,
        novo_id: Callable[[], str] = _novo_id,
    ) -> None:
        self._arm = armazenamento
        self._agora = agora
        self._novo_id = novo_id

    def _instante(self) -> str:
        return self._agora().astimezone(UTC).isoformat()

    # ------------------------------------------------------------------ Company
    def registrar_company(
        self,
        workspace_id: str,
        nome: str,
        *,
        cnpj_raiz: str | None = None,
        company_id: str | None = None,
    ) -> Gravacao[Company]:
        ws = validar_workspace(workspace_id)
        nome = texto_obrigatorio("nome", nome)
        raiz = normalizar_cnpj_raiz(cnpj_raiz) if cnpj_raiz is not None else None
        cid = (
            texto_obrigatorio("company_id", company_id)
            if company_id is not None
            else self._novo_id()
        )
        criada = self._arm.inserir_company(ws, cid, nome, raiz, self._instante())
        existente = _company(exigir(self._arm.obter_company(ws, cid)))
        if not criada and (existente.nome, existente.cnpj_raiz) != (nome, raiz):
            raise ConflitoDeIdentidade(
                "company_id já existe com outro nome ou CNPJ raiz; nada foi alterado."
            )
        return Gravacao(existente, criada)

    def obter_company(self, workspace_id: str, company_id: str) -> Company | None:
        linha = self._arm.obter_company(validar_workspace(workspace_id), company_id)
        return _company(linha) if linha else None

    def companies_da_mesma_raiz(
        self, workspace_id: str, company_id: str
    ) -> list[Company]:
        """Outras Companies do Workspace com o mesmo CNPJ raiz (relação `mesma_raiz`; sem fusão)."""
        ws = validar_workspace(workspace_id)
        atual = self._arm.obter_company(ws, company_id)
        if not atual or not atual["cnpj_raiz"]:
            return []
        irmas = self._arm.listar_companies_da_raiz(ws, atual["cnpj_raiz"])
        return [_company(c) for c in irmas if c["company_id"] != company_id]

    # ------------------------------------------------------------------ Establishment
    def registrar_estabelecimento(
        self,
        workspace_id: str,
        company_id: str,
        *,
        cnpj_completo: str | None = None,
        endereco: str | None = None,
        establishment_id: str | None = None,
    ) -> Gravacao[Establishment]:
        ws = validar_workspace(workspace_id)
        cid = texto_obrigatorio("company_id", company_id)
        cnpj = normalizar_cnpj(cnpj_completo) if cnpj_completo is not None else None
        self._conferir_raiz(ws, cid, cnpj)
        eid = (
            texto_obrigatorio("establishment_id", establishment_id)
            if establishment_id
            else self._novo_id()
        )
        criada = self._arm.inserir_estabelecimento(
            ws, eid, cid, cnpj, endereco, self._instante()
        )
        if criada:
            return Gravacao(
                _estabelecimento(exigir(self._arm.obter_estabelecimento(ws, eid))),
                True,
            )
        existente = (
            self._arm.obter_estabelecimento_por_cnpj(ws, cnpj) if cnpj else None
        ) or self._arm.obter_estabelecimento(ws, eid)
        unidade = _estabelecimento(exigir(existente))
        if (unidade.company_id, unidade.cnpj_completo) != (cid, cnpj) or (
            establishment_id and unidade.establishment_id != eid
        ):
            raise ConflitoDeIdentidade(
                "A unidade já existe com outra Company ou outro CNPJ; nada foi alterado."
            )
        return Gravacao(unidade, False)

    def _conferir_raiz(self, ws: str, company_id: str, cnpj: str | None) -> None:
        if cnpj is None:
            return
        company = self._arm.obter_company(ws, company_id)
        if company and company["cnpj_raiz"] and company["cnpj_raiz"] != cnpj[:8]:
            raise IdentidadeInvalida(
                "O CNPJ da unidade tem raiz diferente da raiz da Company."
            )

    def obter_estabelecimento(
        self, workspace_id: str, establishment_id: str
    ) -> Establishment | None:
        linha = self._arm.obter_estabelecimento(
            validar_workspace(workspace_id), establishment_id
        )
        return _estabelecimento(linha) if linha else None

    def estabelecimentos_da_company(
        self, workspace_id: str, company_id: str
    ) -> list[Establishment]:
        linhas = self._arm.listar_estabelecimentos(
            validar_workspace(workspace_id), company_id
        )
        return [_estabelecimento(linha) for linha in linhas]

    # ------------------------------------------------------------------ Alias
    def registrar_alias(
        self, workspace_id: str, alvo: Alvo, nome: str, origem: str
    ) -> Gravacao[Alias]:
        ws = validar_workspace(workspace_id)
        alvo = alvo_valido(alvo)
        nome = texto_obrigatorio("nome", nome)
        origem = texto_obrigatorio("origem", origem)
        normalizado = normalizar_nome(nome)
        criada = self._arm.inserir_alias(
            ws,
            self._novo_id(),
            alvo.tipo,
            alvo.id,
            nome,
            normalizado,
            origem,
            self._instante(),
        )
        linha = exigir(
            self._arm.obter_alias(ws, alvo.tipo, alvo.id, normalizado, origem)
        )
        return Gravacao(_alias(linha), criada)

    def aliases_do_alvo(self, workspace_id: str, alvo: Alvo) -> list[Alias]:
        linhas = self._arm.listar_aliases(
            validar_workspace(workspace_id), alvo.tipo, alvo.id
        )
        return [_alias(linha) for linha in linhas]

    # ------------------------------------------------------------------ ResourceIdentity
    def registrar_recurso(
        self, workspace_id: str, tipo: str, valor: str
    ) -> Gravacao[ResourceIdentity]:
        ws = validar_workspace(workspace_id)
        canonico = normalizar_recurso(tipo, valor)
        criada = self._arm.inserir_recurso(ws, tipo, canonico, self._instante())
        linha = exigir(self._arm.obter_recurso(ws, tipo, canonico))
        return Gravacao(ResourceIdentity(**linha), criada)
