"""Contato bloqueado na fila, na loja, no conteúdo coletado e na matriz de fit (#530).

A regra é a da ficha e do dossiê (`empresas_contatos.ContatosBloqueados`). A loja é um site: o
bloqueio vale pelo próprio valor, pelo domínio do site e pela empresa ou unidade ligada a esse
domínio, a mesma ligação da entrega de lista (`docs/engenharia/exportacao.md`). O endereço
continua visível, porque identifica o registro, a não ser que traga contato bloqueado. Nada
daqui vai para log ou erro.
"""

import re
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from raio_x.erros import BancoOcupado, ErroSift
from raio_x.exportar import BloqueadosNoTexto
from raio_x.exportar.texto import leituras
from raio_x.listas.bloqueio import Bloqueio, TipoDeBloqueio
from raio_x.listas.erros import ListaRecusada
from raio_x.listas.normalizacao import normalizar_dominio
from raio_x.web import dados
from raio_x.web.empresas import ErroDeEmpresas
from raio_x.web.empresas_contatos import TEXTO_BLOQUEADO, ContatosBloqueados
from raio_x.web.listas import Listas

__all__ = [
    "RECUSAS",
    "BloqueiosDasLojas",
    "ListasDaWeb",
    "conteudo_sem_bloqueados",
    "ler_bloqueios",
    "sem_bloqueados",
]

#: A loja sem empresa na base é conferida só pelo site e pelos próprios valores.
_SEM_EMPRESA = "loja:sem-empresa"
_ENDERECOS = ("url_bruta", "url_limpa", "url_final")
#: O que guarda endereço, no registro e nas provas: sai como está, ou não sai se trouxer contato
#: bloqueado.
_ENDERECADAS = frozenset(_ENDERECOS) | {"dominio", "fonte"}
#: Identificador, estado e carimbo, que o sistema escreve: não são texto livre.
_INTACTAS = {
    "id",
    "status",
    "status_coleta",
    "decisao_guardrail",
    "coletado_em",
    "rodada",
    "estado",
    "gravidade",
    "origem",
}
#: Trecho de prova cita o próprio site: menção de domínio não o esconde (como no dossiê).
_TRECHOS = frozenset({"trecho", "trecho_original", "trechos", "segmento_porte_trecho"})
_CAMPOS_DO_TELEFONE = ("numero", "e164", "whatsapp", "celular")
_CAMPOS_DO_EMAIL = ("email", "mailto")
_NUMERO_DO_ZAP = re.compile(r"(?:wa\.me/|phone=)\+?([0-9]{8,15})")
#: Tamanho do pedaço que passa pela busca de candidatos e quanto ele repete do anterior. O valor
#: bloqueado é procurado antes no texto inteiro, sem corte.
_PEDACO, _SOBRA = 350, 50
#: Quanto a conferência da página passa do limite: acha o contato que o limite cortaria no meio.
_FOLGA = 100
#: Sinais que entram num endereço ou num número, além de letras, algarismos e espaços.
_DE_CONTATO = frozenset("_.@()-")

#: `content` explícito: com `model`, o FastAPI publicaria o erro da rota de texto como texto.
#: O esquema já está no documento pelas rotas de empresas.
_ERRO = {
    "application/json": {
        "schema": {"$ref": "#/components/schemas/RespostaDeErroDeEmpresas"}
    }
}
RECUSAS: dict[int | str, dict[str, Any]] = {
    500: {
        "description": "Os bloqueios de contato não puderam ser lidos (`leitura_falhou`).",
        "content": _ERRO,
    },
    503: {"description": "Banco ocupado (`banco_ocupado`).", "content": _ERRO},
}


@dataclass(frozen=True)
class _DaLoja:
    """O que se sabe da loja para conferir os textos e os contatos dela."""

    regra: ContatosBloqueados
    #: A loja inteira está bloqueada: pelo site, pela empresa ou por uma unidade dela.
    bloqueada: bool = False
    unidades: tuple[str, ...] = ()


class BloqueiosDasLojas:
    """Os bloqueios ativos e a ligação entre site, empresa e unidade, lidos uma vez por pedido."""

    def __init__(
        self,
        workspace_id: str,
        bloqueios: tuple[Bloqueio, ...],
        dominios: Mapping[str, tuple[str, ...]] | None = None,
        unidades: Mapping[str, str] | None = None,
    ) -> None:
        """`dominios` são os de cada empresa; `unidades` diz a empresa de cada unidade."""
        self._workspace_id = workspace_id
        self._bloqueios = bloqueios
        self._dominios = dict(dominios or {})
        self._empresas: dict[str, set[str]] = {}
        for empresa, deles in self._dominios.items():
            for dominio in deles:
                self._empresas.setdefault(dominio, set()).add(empresa)
        donas = unidades or {}
        self._unidades: dict[str, list[str]] = {}
        for bloqueio in bloqueios:
            dona = donas.get(bloqueio.valor)
            if bloqueio.tipo is TipoDeBloqueio.ESTABLISHMENT and dona is not None:
                self._unidades.setdefault(dona, []).append(bloqueio.valor)
        self._livre = self._regra(_SEM_EMPRESA, ())
        self._valores = BloqueadosNoTexto(bloqueios, workspace_id)
        #: O mesmo pedaço de texto se repete numa página e entre as lojas de um pedido.
        self._vistos: dict[tuple[bool, bool, str], bool] = {}

    def _regra(self, empresa: str, dominios: tuple[str, ...]) -> ContatosBloqueados:
        return ContatosBloqueados(
            self._workspace_id, empresa, self._bloqueios, dominios=dominios
        )

    def _da_loja(self, loja: Mapping[str, Any]) -> _DaLoja:
        sites = _sites(loja)
        empresas = sorted({e for d in sites for e in self._empresas.get(d, ())})
        regras = [
            self._regra(e, tuple(sorted(sites | set(self._dominios[e]))))
            for e in empresas
        ] or [self._regra(_SEM_EMPRESA, tuple(sorted(sites)))]
        for regra in regras:
            unidades = tuple(self._unidades.get(regra.company_id, ()))
            if regra.do_alvo(None) or any(regra.do_alvo(u) for u in unidades):
                return _DaLoja(regra, True, unidades)
        return _DaLoja(regras[0])

    def _oculto(self, texto: str, da_loja: _DaLoja | None, *, dominios: bool) -> bool:
        """O texto sai trocado. Sem `da_loja`, vale só o que está escrito nele."""
        # O texto inteiro primeiro: o corte em pedaços não pode partir um endereço longo, e o
        # que não se lê por inteiro não se confere em pedaços.
        if len(texto) > _PEDACO:
            lidas = leituras(texto)
            if lidas is None or self._valores.nas(lidas):
                return True
        bloqueada = da_loja is not None and da_loja.bloqueada
        # Só a loja bloqueada muda a regra: fora dela, vale o que está escrito no texto.
        vale = da_loja if da_loja and da_loja.bloqueada else _DaLoja(self._livre)
        for pedaco in _pedacos(texto):
            # Entre lojas bloqueadas o resultado é o mesmo: qualquer contato no texto esconde.
            chave = (bloqueada, dominios, pedaco)
            if chave not in self._vistos:
                self._vistos[chave] = vale.regra.no_texto(
                    _sem_link_aberto(pedaco), dominios=dominios, unidades=vale.unidades
                )
            if self._vistos[chave]:
                return True
        return False

    def _sem_texto_bloqueado(self, valor: Any, chave: str, da_loja: _DaLoja) -> Any:
        if isinstance(valor, str):
            endereco = chave in _ENDERECADAS
            oculto = self._oculto(
                valor,
                # O nome da oferta é do Workspace, não da loja.
                None if chave == "produto" else da_loja,
                # O trecho de prova e o endereço citam o próprio site.
                dominios=not (endereco or chave in _TRECHOS),
            )
            if not oculto:
                return valor
            # As telas aceitam o endereço vazio; o informado fica texto, porque a busca o lê.
            return None if endereco and chave != "url_bruta" else TEXTO_BLOQUEADO
        if isinstance(valor, dict):
            return {
                k: v if k in _INTACTAS else self._sem_texto_bloqueado(v, k, da_loja)
                for k, v in valor.items()
            }
        if isinstance(valor, list):
            return [self._sem_texto_bloqueado(v, chave, da_loja) for v in valor]
        return valor

    def loja(self, loja: dict[str, Any]) -> dict[str, Any]:
        """A loja como pode sair; o registro recebido não muda."""
        da_loja = self._da_loja(loja)
        sem_texto = {
            k: v
            if k in _INTACTAS or k == "contatos"
            else self._sem_texto_bloqueado(v, k, da_loja)
            for k, v in loja.items()
        }
        return sem_texto | {"contatos": _contatos(loja.get("contatos"), da_loja)}

    def pagina(self, loja: Mapping[str, Any], conteudo: str, limite: int) -> str:
        """O conteúdo coletado até `limite`, ou o texto de substituição no lugar da página."""
        conferido = conteudo[: limite + _FOLGA]
        if self._oculto(conferido, self._da_loja(loja), dominios=False):
            return TEXTO_BLOQUEADO
        return conteudo[:limite]


def _sites(loja: Mapping[str, Any]) -> set[str]:
    """Os domínios do site da loja, nos endereços que o registro guarda."""
    achados = set()
    for chave in _ENDERECOS:
        endereco = str(loja.get(chave) or "").strip()
        if "://" not in endereco:
            endereco = f"https://{endereco}"
        try:
            achados.add(normalizar_dominio(urlsplit(endereco).hostname))
        except (ValueError, ListaRecusada):
            continue
    return achados


def _fim_do_pedaco(texto: str, de: int, ate: int) -> int:
    """Onde cortar entre `de` e `ate` sem partir um contato; sem lugar assim, em `ate`.

    Serve o que não entra num endereço nem num número, e o espaço encostado numa letra.
    """
    for i in range(ate - 1, de - 1, -1):
        sinal = texto[i]
        if sinal.isspace():
            if texto[i - 1].isalpha() or texto[i + 1].isalpha():
                return i + 1
        elif not (sinal.isalnum() or sinal in _DE_CONTATO):
            return i + 1
    return ate


def _pedacos(texto: str) -> Iterator[str]:
    """O texto em pedaços que se sobrepõem: o custo de cada busca fica limitado."""
    inicio = 0
    while len(texto) - inicio > _PEDACO:
        fim = _fim_do_pedaco(texto, inicio + 2 * _SOBRA, inicio + _PEDACO)
        yield texto[inicio:fim]
        inicio = fim - _SOBRA
    yield texto[inicio:]


def _sem_link_aberto(pedaco: str) -> str:
    """Só o link completo é lido como link; o resto é texto solto."""
    fim = pedaco.rfind(")") + 1
    return pedaco[:fim] + pedaco[fim:].replace("](", "] (")


def _contatos(contatos: Any, da_loja: _DaLoja) -> dict[str, Any] | None:
    if contatos is None:
        return None
    if da_loja.bloqueada or not isinstance(contatos, dict):
        return {"telefones": [], "emails": []}
    telefones = (_telefone(da_loja.regra, t) for t in contatos.get("telefones") or [])
    emails = (_email(da_loja.regra, e) for e in contatos.get("emails") or [])
    return {
        "telefones": [t for t in telefones if t is not None],
        "emails": [e for e in emails if e is not None],
    }


def _livres(regra: ContatosBloqueados, campo: str, escritos: list[str]) -> bool:
    """Há o que conferir e nada disso é bloqueado nem ilegível."""
    return bool(escritos) and not any(regra.contato(None, campo, e) for e in escritos)


def _telefone(regra: ContatosBloqueados, item: Any) -> dict[str, Any] | None:
    """O telefone como pode sair; o WhatsApp dele é conferido à parte."""
    if not isinstance(item, dict):
        return None
    escritos = [str(item["numero"])] if item.get("numero") else []
    if e164 := str(item.get("e164") or ""):
        # O registro guarda o número sem o `+`; o 0800 é local.
        escritos.append(e164 if e164.startswith(("+", "0")) else f"+{e164}")
    if not _livres(regra, "telefone", escritos):
        return None
    saida = {k: item[k] for k in _CAMPOS_DO_TELEFONE if k in item}
    if saida.get("whatsapp") is not None:
        achado = _NUMERO_DO_ZAP.search(str(saida["whatsapp"]))
        if achado is None or not _livres(regra, "telefone", [f"+{achado[1]}"]):
            saida["whatsapp"] = None
    return saida


def _email(regra: ContatosBloqueados, item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    link = str(item.get("mailto") or "").removeprefix("mailto:").split("?")[0]
    escritos = [str(v) for v in (item.get("email"), link) if v]
    if not _livres(regra, "email", escritos):
        return None
    return {k: item[k] for k in _CAMPOS_DO_EMAIL if k in item}


@dataclass(frozen=True)
class ListasDaWeb(Listas):
    """As listas com a leitura que protege as rotas de lojas: quem liga uma liga a outra."""

    bloqueios_das_lojas: Callable[[], BloqueiosDasLojas | None] = field(kw_only=True)


def ler_bloqueios(listas: Listas | None) -> BloqueiosDasLojas | None:
    """Os bloqueios a aplicar no pedido; `None` sem o serviço de listas ou sem bloqueio ativo.

    Se a leitura falha, o pedido é recusado: sem os bloqueios, nenhum contato sai.
    """
    if not isinstance(listas, ListasDaWeb):
        return None
    try:
        return listas.bloqueios_das_lojas()
    except BancoOcupado as exc:
        raise ErroDeEmpresas(
            503, "banco_ocupado", "O banco está ocupado. Tente de novo."
        ) from exc
    except (ErroSift, OSError, ValueError, sqlite3.Error) as exc:
        raise ErroDeEmpresas(
            500, "leitura_falhou", "Não foi possível ler a base de empresas."
        ) from exc


def sem_bloqueados(
    listas: Listas | None, lojas: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """As lojas como podem sair, com uma leitura de bloqueios por pedido."""
    regra = ler_bloqueios(listas)
    return lojas if regra is None else [regra.loja(x) for x in lojas]


def conteudo_sem_bloqueados(
    listas: Listas | None, reg: dict[str, Any], conteudo: str, limite: int
) -> str:
    """O conteúdo coletado até `limite`, ou o texto de substituição no lugar da página."""
    regra = ler_bloqueios(listas)
    if regra is None:
        return conteudo[:limite]
    return regra.pagina(dados.montar_loja(reg), conteudo, limite)
