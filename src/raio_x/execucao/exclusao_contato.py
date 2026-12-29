"""Apagar, a pedido, os telefones e e-mails de um alvo (#477).

Conta como contato o telefone e o e-mail que o alvo tem como dado e os que aparecem nos textos
dele. A mesma grafia sai de todo alvo do Workspace que a tem, e cada um ganha o registro.

Ordem, para uma queda no meio não deixar nada pela metade:
1. numa transação do transacional: o registro do pedido, os valores, os resumos e a chave;
2. nas snapshots: as páginas com o contato e o conteúdo sem referência;
3. por último o registro é concluído. Repetir o comando retoma de onde parou.

Nada daqui devolve, registra ou levanta o contato, a chave ou um caminho absoluto.
"""

import gzip
import hashlib
import io
import json
import os
import re
import sys
import unicodedata
import zipfile
from collections.abc import Callable, Collection, Iterable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cached_property
from html import unescape
from itertools import batched
from pathlib import Path
from time import thread_time
from typing import Any
from urllib.parse import unquote, urlsplit

from extruct.jsonld import JsonLdExtractor

from raio_x.contatos import _EXT_ARQUIVO, _PADRAO, LIMITE, _limpar, extrair_contatos
from raio_x.db import sqlite_exclusao as banco
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.db.sqlite_analise import AnaliseSqlite
from raio_x.db.sqlite_base import escrita
from raio_x.discovery import PlanoInvalido, QueryPlan
from raio_x.empresas import (
    Alvo,
    IdentidadeInvalida,
    normalizar_cnpj,
    normalizar_recurso,
    validar_workspace,
)
from raio_x.erros import MARCADOR_DE_CONTATO_APAGADO as MARCADOR
from raio_x.erros import (
    ErroPersistencia,
    ErroSift,
    ExclusaoIncompleta,
    ExclusaoRecusada,
)
from raio_x.evidencias.servico import FONTES_SITE
from raio_x.execucao.analise_modelo import Passo
from raio_x.exportar.servico import Exportacoes
from raio_x.exportar.texto import (
    _sem_formatos,
    arroba_desfeita,
    emails,
    legivel,
    leituras,
)
from raio_x.listas.erros import ListaRecusada
from raio_x.listas.normalizacao import (
    dominio_do_email,
    normalizar_email,
    normalizar_telefone,
)
from raio_x.observacoes import ServicoObservacoes
from raio_x.oportunidades.entrada import _sha256
from raio_x.oportunidades.servico import _impressao as _impressao_da_analise
from raio_x.qualificacao.servico import HistoricoDeQualificacoes
from raio_x.qualificacao.servico import _impressao as _impressao_da_qualificacao
from raio_x.site.extracao import (
    ExtracaoInvalida,
    _blocos_json_ld,
    _compactar,
    _Leitura,
    _ler_arvore,
    _pedacos_da_pagina,
    limpar_arvore,
)
from raio_x.site.texto import TextoInvalido, ler_pagina

_TIPOS_DE_ALVO = ("company", "establishment")
_TIPOS_DE_BLOQUEIO = ("telefone", "email")
_MAXIMO_DE_AUTOR = 200
# Dígitos ligados por separadores de telefone, com o `+` e o `(` do começo.
_TRECHO = re.compile(r"\+?\(?[0-9](?:[ .()+_/*·•-]{0,3}[0-9])*")
_GRUPO = re.compile(r"[0-9]+")
# Além de data, CEP, CNPJ e preço, como o export os lê: o CEP sem hífen e o número com milhar.
_OUTRO_NUMERO = re.compile(
    r"\bCEP:? ?[0-9]{2}\.?[0-9]{3}-?[0-9]{3}(?![0-9])"
    r"|(?<![0-9.])[0-9]{1,3}(?:\.[0-9]{3}){2,}(?:,[0-9]{1,2})?(?![0-9])",
    re.IGNORECASE,
)
# CEP escrito sem a palavra; com um DDD antes, o mesmo formato é telefone.
_CEP_SOLTO = re.compile(r"(?<![0-9])[0-9]{2}\.?[0-9]{3}-[0-9]{3}(?![0-9]|[.-][0-9])")
# A escrita de um CNPJ: os 14 dígitos corridos, ou com a raiz separada da filial.
_CNPJ_ESCRITO = re.compile(
    r"[0-9]{14}"
    r"|[0-9]{2}(?: *[.-] *| +)?[0-9]{3}(?: *[.-] *| +)?[0-9]{3}(?: *[/-] *| +)"
    r"[0-9]{4}(?: *- *| +)?[0-9]{2}"
)
# No texto em que se procura o CNPJ (#562), o que não é letra de A a Z nem dígito vira espaço, e
# os espaços seguidos viram um só. A troca é feita em bytes, que é o jeito rápido.
_SINAIS = bytes(b if b < 128 and chr(b).isalnum() else ord(" ") for b in range(256))
_ESPACOS = re.compile(rb"  ++")
# A marca de HTML, do `<` ao `>` seguinte, conta como separador. Lê-se também a marca mais
# curta, do último `<` ao `>`.
_MARCA = re.compile(r"<[^>]*+>")
_MARCA_CURTA = re.compile(r"<[^<>]*+>")
# Um caractere escrito como em JSON e JavaScript. Cada volta tira uma camada de barras.
_ESCAPE = re.compile(
    r"\\(?:u\{([0-9a-fA-F]++)\}|u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2})"
    r"|([nrtbfv])|([0-3][0-7]{0,2}|[4-7][0-7]?)|(.))",
    re.DOTALL,
)
# O endereço como o `escape()` do JavaScript também escreve.
_PORCENTO_U = re.compile(r"%u([0-9a-fA-F]{4})")
_REFERENCIA_DECIMAL = re.compile(r"&#([0-9]++);?")
_CAMADAS = 5  # codificações uma dentro da outra
_DDD_ANTES = re.compile(r"(?:\(0?[1-9][0-9]\) ?|(?<![0-9])0?[1-9][0-9][ -])$")
_DDD_DEPOIS = re.compile(r" ?\(0?([1-9][0-9])\)(?! ?[0-9])")
# O que pode vir antes do número no mesmo grupo de dígitos: país, tronco e operadora.
_PREFIXO = re.compile(r"(?:00)?(?:55)?(?:0(?:[1-9][0-9])?)?")
# Sem DDD conhecido, o número colado vem depois de um DDD qualquer.
_PREFIXO_E_DDD = re.compile(_PREFIXO.pattern + "[1-9]{2}")
_PEDACOS = re.compile(r"[\n;|,]+")
_EXTENSAO = re.compile(r"\.[A-Za-z]{2,5}$")
# O export não lê texto grande demais (#530); uma página ou um arquivo são lidos por partes.
_PARTE = 100_000
_SOBRA = 1_000  # o contato partido na divisa aparece inteiro na parte anterior
# Entre os textos lidos de uma página: nenhum reconhecedor de contato junta o de antes com o de
# depois. O CNPJ com sinais entre os dígitos pode atravessar (#562): só recusa a mais, e só com
# os 14 dígitos dele em ordem.
_ENTRE_TEXTOS = "\n|\n"
# A conferência de uma página tem limite de tempo (#562): a que passa dele conta como dúvida.
_LIMITE_DE_CPU_POR_PAGINA_S = 30
_ACHADOS_POR_OLHADA = 2_000  # na busca, de quantos em quantos achados se olha o limite
AVISO_DO_HISTORICO = (
    "O contato do alvo está no histórico de vendas guardado. Abra o Sift, remova o histórico"
    " de vendas, pare o Sift e repita o comando."
)

_AVISO_DO_CRITERIO = (
    "O contato do alvo está escrito num critério do cliente ideal ({quais}), e o Sift não"
    " reescreve critérios salvos. Nada foi apagado: mantenha o bloqueio e avise quem cuida do"
    " Sift."
)

_AUTOR_COM_CONTATO = (
    "O autor não pode conter o contato do alvo nem outro telefone ou e-mail."
)

Grupos = list[tuple[str, int, int]]
"""(dígitos, começo, fim) de cada grupo de um trecho."""


def _agora() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class Relatorio:
    """Só contagens, alvos e caminhos relativos: nunca o contato."""

    confirmado: bool
    registros: int
    paginas: int
    outros_alvos: tuple[Alvo, ...]
    bloqueios: int
    arquivos: tuple[str, ...]
    sem_alvo: int = 0
    """Dos `registros`, as observações sem alvo vindas do próprio lead (carga do Beta antigo)."""
    ja_excluido: bool = False
    retomada: bool = False
    """Uma exclusão incompleta deste alvo foi terminada antes das contagens."""
    incompletas: tuple[Alvo, ...] = ()
    """Os alvos do Workspace cuja exclusão não terminou: a queda é vista aqui, sem SQL."""
    no_historico: bool = False
    """O contato está no histórico de vendas (#543): com `confirmar`, o comando recusa."""
    no_criterio: tuple[int, ...] = ()
    """As versões salvas do cliente ideal com o contato: com `confirmar`, o comando recusa."""
    nao_lidos: tuple[str, ...] = ()
    """Arquivos e pastas de `saida/` que não abriram: conferir à mão."""
    sem_bloqueio: bool = False
    """Algum contato do alvo não tem bloqueio ativo (item 8): depois, o valor não está no Sift."""

    @property
    def impedimento(self) -> str | None:
        """Por que o comando não apaga este alvo."""
        if self.no_historico:
            return AVISO_DO_HISTORICO
        return _aviso_do_criterio(self.no_criterio) if self.no_criterio else None


def _aviso_do_criterio(versoes: tuple[int, ...]) -> str:
    *antes, ultima = map(str, versoes)
    quais = f"versões {', '.join(antes)} e {ultima}" if antes else f"versão {ultima}"
    return _AVISO_DO_CRITERIO.format(quais=quais)


# ---------------------------------------------------------------------------- o que é o contato
def _inicio(texto: str, posicao: int) -> int:
    while posicao and texto[posicao - 1] in "+(":
        posicao -= 1
    return posicao


def _com_prefixo(digitos: str, a: int) -> int:
    """Recua sobre o código do país ou o zero de tronco que vem antes do número."""
    if digitos[:a].endswith("55"):
        return a - 4 if digitos[: a - 2].endswith("00") else a - 2
    return a - 1 if digitos[:a].endswith("0") else a


def _outro_ddd(grupo: str, ddd: str) -> bool:
    if len(grupo) == 3 and grupo.startswith("0"):
        grupo = grupo[1:]
    return len(grupo) == 2 and grupo != ddd


def _cnpj(digitos: str) -> bool:
    try:
        normalizar_cnpj(digitos)
    except IdentidadeInvalida:
        return False
    return True


def _so_cnpj(escrito: str, digitos: str) -> bool:
    """Confere, está escrito como CNPJ e o produto não lê telefone no trecho."""
    return bool(
        _CNPJ_ESCRITO.fullmatch(escrito.lstrip("("))
        and _cnpj(digitos)
        and not extrair_contatos(escrito)["telefones"]
    )


def _barras(achado: re.Match[str]) -> str:
    return "|" * len(achado[0])


def _sem_outros_numeros(texto: str) -> str:
    """O texto, no mesmo tamanho, sem os números que não são telefone."""
    tapado = _OUTRO_NUMERO.sub(_barras, _sem_formatos(texto))

    def cep(achado: re.Match[str]) -> str:
        cabeca = max(0, achado.start() - 8)
        com_ddd = _DDD_ANTES.search(achado.string, cabeca, achado.start())
        return achado[0] if com_ddd else _barras(achado)

    return _CEP_SOLTO.sub(cep, tapado)


def _sem_o_nono(local: str) -> str | None:
    """A grafia antiga do celular, só quando o projeto a iguala (`normalizar_telefone`)."""
    if len(local) == 9 and local[0] == "9":
        with suppress(ListaRecusada):
            if normalizar_telefone(f"11{local[1:]}") == f"+5511{local}":
                return local[1:]
    return None


def _de_outro(texto: str, fim: int, ddd: str, lido: str, anterior: str) -> bool:
    """O DDD escrito depois é outro, ou o 9 solto antes faz do número um celular."""
    depois = _DDD_DEPOIS.match(texto, fim)
    if ddd and depois and depois[1] != ddd:
        return True
    return anterior == "9" and len(lido) == 8 and lido[0] not in "6789"


def _partes(texto: str) -> Iterator[str]:
    for i in range(0, max(len(texto), 1), _PARTE):
        yield texto[i : i + _PARTE + _SOBRA]


def _json(texto: str) -> object:
    """O JSON de um texto que é um objeto ou uma lista; `None` se não for."""
    if texto.lstrip()[:1] not in ("{", "["):
        return None
    try:
        return json.loads(texto)
    except (ValueError, RecursionError):
        return None


def _valores(dados: object) -> Iterator[str]:
    """As chaves, os textos e os números, também os do JSON guardado dentro de um texto."""
    pilha = [dados]
    while pilha:
        no = pilha.pop()
        if isinstance(no, dict):
            pilha += [*no.keys(), *no.values()]
        elif isinstance(no, list):
            pilha += no
        elif isinstance(no, str) and (dentro := _json(no)) is not None:
            pilha.append(dentro)
        elif isinstance(no, (str, int, float)):
            yield str(no)


def _folhas(texto: str) -> Iterator[str]:
    """Os `_valores` de um texto que é JSON, já sem o escape."""
    if (dados := _json(texto)) is not None:
        yield from _valores(dados)


def _em_lotes(texto: str) -> Iterator[str]:
    """Trechos com no máximo `LIMITE` achados: `extrair_contatos` para depois deles."""
    achados = list(_PADRAO.finditer(texto))
    inicio = 0
    for i in range(LIMITE, len(achados), LIMITE):
        yield texto[inicio : achados[i].start()]
        inicio = achados[i - 1].end()
    yield texto[inicio:]


def _lidos_da_pagina(html: str) -> Iterator[str]:
    """O que o produto lê numa página: dados JSON-LD, blocos de texto e o texto da análise."""
    try:
        arvore = _ler_arvore(html, _Leitura())
    except ExtracaoInvalida:
        return
    extrator = JsonLdExtractor()
    for bloco in _blocos_json_ld(arvore, _Leitura()):
        with suppress(ValueError, RecursionError):
            for valor in _valores(extrator.extract_items(bloco)):
                yield valor
                if (junto := _compactar(valor)) != valor:  # o produto lê assim (#562)
                    yield junto
    limpar_arvore(arvore)
    yield from (p.texto for p in _pedacos_da_pagina(arvore, set())[0])
    # A análise lê com espaço entre as marcas; o extrator, sem.
    with suppress(TextoInvalido):
        yield ler_pagina("https://example.invalid/", html).markdown


def _formato(original: str, dados: object) -> dict[str, Any]:
    """As opções de `json.dumps` que reproduzem o texto gravado."""
    for ensure_ascii in (False, True):
        for separadores in ((", ", ": "), (",", ":")):
            for ordenar in (False, True):
                opcoes: dict[str, Any] = {
                    "ensure_ascii": ensure_ascii,
                    "separators": separadores,
                    "sort_keys": ordenar,
                }
                if json.dumps(dados, **opcoes) == original:
                    return opcoes
    return {"ensure_ascii": False}


class _Contatos:
    """Os contatos conhecidos do alvo e as grafias em que um texto pode trazê-los.

    Sem `dataclass`: o `repr` padrão não mostra o que está guardado.
    """

    def __init__(self) -> None:
        self._telefones: set[tuple[str, str]] = set()  # (DDD ou "", número local)
        self._outros: set[str] = set()  # 0800 e internacionais, só dígitos
        self._padroes: dict[str, re.Pattern[str]] = {}  # e-mails e valores literais

    def __bool__(self) -> bool:
        return bool(self._telefones or self._outros or self._padroes)

    # -------------------------------------------------------------- o que entra
    def juntar(self, campo: str, valor: str) -> None:
        """O valor de um dado de telefone ou e-mail, mesmo que fora do formato."""
        try:
            if campo == "email":
                self._email(normalizar_email(valor))
                self._literal(valor.strip())
            else:
                self._numero(normalizar_telefone(valor))
        except ListaRecusada:
            self.extrair(valor)
            digitos = "".join(c for c in legivel(valor) if c.isdigit())
            if campo == "telefone" and len(digitos) in (8, 9):
                self._telefones.add(("", digitos))  # sem DDD, vale o de qualquer um
            elif "@" in valor or len(digitos) >= 8:
                self._literal(valor.strip())

    def extrair(self, texto: str) -> None:
        """Telefones com DDD e e-mails que aparecem num texto livre."""
        for pedaco in [*_folhas(texto)] or _PEDACOS.split(texto):
            lido = legivel(pedaco)
            for lote in _em_lotes(_limpar(lido)):
                for telefone in extrair_contatos(lote)["telefones"]:
                    self._numero_e164(telefone["e164"])
            for email in emails(lido) | emails(arroba_desfeita(lido)):
                email = email.rstrip(".-").casefold()
                dominio = email.rpartition("@")[2]
                sufixo = dominio.rpartition(".")[2]
                alfabetico = "." in dominio and len(sufixo) > 1 and sufixo.isalpha()
                if alfabetico and sufixo not in _EXT_ARQUIVO:
                    self._email(email)

    def extrair_da_pagina(self, html: str) -> None:
        """Os contatos que o produto lê numa página."""
        for texto in _lidos_da_pagina(html):
            self.extrair(texto)

    def _numero(self, normalizado: str) -> None:
        if normalizado.startswith("+55"):
            self._telefones.add((normalizado[3:5], normalizado[5:]))
        else:
            self._outros.add(normalizado.lstrip("+0"))

    def _numero_e164(self, e164: str) -> None:
        if len(e164) in (12, 13) and e164.startswith("55"):
            self._telefones.add((e164[2:4], e164[4:]))
        else:
            self._outros.add(e164.lstrip("0"))

    def _email(self, email: str) -> None:
        padrao = rf"(?<![\w.+-]){re.escape(email)}(?![\w-]|\.[\w-])"
        self._padroes.setdefault(email, re.compile(padrao, re.IGNORECASE))

    def _literal(self, texto: str) -> None:
        if texto:
            padrao = re.compile(re.escape(texto), re.IGNORECASE)
            self._padroes.setdefault(texto.casefold(), padrao)

    def sem_bloqueio(self, bloqueios: Iterable[dict[str, Any]]) -> bool:
        """Se algum contato não está coberto por um bloqueio ativo de telefone, e-mail ou domínio."""
        ativos: dict[str, set[str]] = {
            t: set() for t in ("telefone", "email", "dominio")
        }
        for bloqueio in bloqueios:
            if bloqueio["tipo"] in ativos:
                ativos[bloqueio["tipo"]].add(bloqueio["valor"])
        numeros = ativos["telefone"]
        cobertos = (
            self._outros <= {n.lstrip("+0") for n in numeros}
            and all(
                _numero_coberto(ddd, local, numeros) for ddd, local in self._telefones
            )
            and all(_padrao_coberto(chave, ativos) for chave in self._padroes)
        )
        return not cobertos

    # -------------------------------------------------------------- onde está
    def _numeros_inteiros(self) -> Iterator[tuple[str, re.Pattern[str]]]:
        """Cada número completo e o que pode vir antes dele no mesmo grupo de dígitos."""
        for numero in self._outros:
            yield numero, _PREFIXO
        for ddd, local in self._telefones:
            for forma in {local, _sem_o_nono(local) or local}:
                yield ddd + forma, _PREFIXO if ddd else _PREFIXO_E_DDD

    def _inteiros_em(self, texto: str, grupos: Grupos) -> Iterator[tuple[int, int]]:
        """O número completo, até o fim de um grupo: dentro de outro número ele não conta."""
        digitos = "".join(g for g, _, _ in grupos)
        posicoes = [a + k for g, a, _ in grupos for k in range(len(g))]
        inicios: list[int] = []  # onde começa o grupo de cada dígito
        fins: set[int] = set()
        for grupo, _, _ in grupos:
            inicios += [len(inicios)] * len(grupo)
            fins.add(len(inicios))
        for numero, prefixo in self._numeros_inteiros():
            i = digitos.find(numero)
            while i >= 0:
                if i + len(numero) in fins and prefixo.fullmatch(
                    digitos, inicios[i], i
                ):
                    comeco = posicoes[_com_prefixo(digitos, i)]
                    yield _inicio(texto, comeco), posicoes[i + len(numero) - 1] + 1
                i = digitos.find(numero, i + 1)

    def _locais_em(self, texto: str, grupos: Grupos) -> Iterator[tuple[int, int]]:
        """O número sem DDD, em grupos inteiros; com outro DDD ao lado, é outro telefone."""
        for ddd, local in self._telefones:
            formas = {local, _sem_o_nono(local) or local}
            for i, (_, comeco, _) in enumerate(grupos):
                anterior = grupos[i - 1][0] if i else ""
                if ddd and _outro_ddd(anterior, ddd):
                    continue
                lido = ""
                for grupo, _, fim in grupos[i:]:
                    lido += grupo
                    if lido in formas and not _de_outro(
                        texto, fim, ddd, lido, anterior
                    ):
                        yield _inicio(texto, comeco), fim
                    if len(lido) >= len(local):
                        break

    def _telefones_em(self, texto: str) -> Iterator[tuple[int, int]]:
        for trecho in _TRECHO.finditer(_sem_outros_numeros(texto)):
            grupos = [
                (g[0], trecho.start() + g.start(), trecho.start() + g.end())
                for g in _GRUPO.finditer(trecho[0])
            ]
            digitos = "".join(g for g, _, _ in grupos)
            # Nenhum telefone conhecido tem menos de 8 dígitos; um CNPJ não é telefone.
            if len(digitos) < 8 or _so_cnpj(trecho[0], digitos):
                continue
            yield from self._inteiros_em(texto, grupos)
            yield from self._locais_em(texto, grupos)

    def _trechos(self, texto: str) -> list[tuple[int, int]]:
        achados = [m.span() for p in self._padroes.values() for m in p.finditer(texto)]
        if self._telefones or self._outros:
            achados += self._telefones_em(texto)
        return achados

    def tem(self, texto: str) -> bool:
        """Lê como o export lê (#463) e como o extrator lê (#562).

        O que não dá para ler conta como contato.
        """
        if not self:
            return False
        for parte in _partes(texto):
            lidas = leituras(parte)
            if lidas is None or self._em_alguma(lidas) or self._o_extrator_le(parte):
                return True
        folhas = [*_folhas(texto)]
        return self._em_alguma(map(legivel, folhas)) or any(
            map(self._o_extrator_le, folhas)
        )

    def _em_alguma(self, lidas: Iterable[str]) -> bool:
        return any(self._trechos(c) or self._trechos(arroba_desfeita(c)) for c in lidas)

    def _o_extrator_le(self, texto: str) -> bool:
        """O extrator do produto, no texto como está, devolve um contato do alvo."""
        # O texto inteiro é a leitura do produto; os lotes passam do limite dela.
        for lote in dict.fromkeys((texto, *_em_lotes(_limpar(texto)))):
            achados = extrair_contatos(lote)
            if any(self._e_telefone(t["e164"]) for t in achados["telefones"]):
                return True
            if any(e["email"] in self._padroes for e in achados["emails"]):
                return True
        return False

    def _e_telefone(self, e164: str) -> bool:
        """O número que o extrator devolve é um dos telefones do alvo."""
        if len(e164) in (12, 13) and e164.startswith("55"):
            ddd, local = e164[2:4], e164[4:]
            return any(
                dele in ("", ddd) and local in {numero, _sem_o_nono(numero) or numero}
                for dele, numero in self._telefones
            )
        return e164.lstrip("0") in self._outros

    # -------------------------------------------------------------- tirar
    def _trocar(self, texto: str) -> str:
        juntos: list[tuple[int, int]] = []
        for a, b in sorted(self._trechos(texto)):
            if juntos and a <= juntos[-1][1]:
                juntos[-1] = (juntos[-1][0], max(juntos[-1][1], b))
            else:
                juntos.append((a, b))
        for a, b in reversed(juntos):
            texto = texto[:a] + MARCADOR + texto[b:]
        return texto

    def _em_texto(self, texto: str) -> str:
        """Troca no texto como está; se ainda se lê o contato, no texto já decodificado."""
        novo = self._trocar(texto)
        if self.tem(novo):
            lidas = leituras(novo)
            novo = self._trocar(lidas[-1] if lidas else novo)
        if self.tem(novo):
            novo = self._trocar(arroba_desfeita(novo))
        return MARCADOR if self.tem(novo) or MARCADOR not in novo else novo

    def _no(self, no: object) -> object:
        if isinstance(no, dict):
            saida: dict[str, object] = {}
            for chave, valor in no.items():
                nova = base = self._em_texto(chave) if self.tem(chave) else chave
                n = 1
                while nova in saida:
                    n += 1
                    nova = f"{base}~{n}"
                saida[nova] = self._no(valor)
            return saida
        if isinstance(no, list):
            return [self._no(v) for v in no]
        if isinstance(no, str):
            return self.apagar(no) if self.tem(no) else no
        if isinstance(no, (int, float)) and self.tem(str(no)):
            return MARCADOR
        return no

    def apagar(self, texto: str) -> str:
        """O texto sem o contato. Num JSON, troca dentro e mantém o formato."""
        if (dados := _json(texto)) is None:
            return self._em_texto(texto)
        formato = _formato(texto, dados)
        novo = self._no(dados)
        saida = json.dumps(novo, **formato)
        if self.tem(saida):
            inteiro = {"apagado": MARCADOR} if isinstance(novo, dict) else [MARCADOR]
            return json.dumps(inteiro, **formato)
        return saida


def _numero_coberto(ddd: str, local: str, bloqueados: set[str]) -> bool:
    if not ddd:  # sem DDD conhecido, serve o bloqueio do número com qualquer um
        return any(n.startswith("+55") and n.endswith(local) for n in bloqueados)
    with suppress(ListaRecusada):
        return normalizar_telefone(f"+55{ddd}{local}") in bloqueados
    return False


def _padrao_coberto(chave: str, ativos: dict[str, set[str]]) -> bool:
    """Um e-mail, ou um valor gravado como está: o que se lê dentro dele é conferido à parte."""
    with suppress(ListaRecusada):
        if "@" in chave:
            email = normalizar_email(chave)
            return email in ativos["email"] or bool(
                dominio_do_email(email) & ativos["dominio"]
            )
        return normalizar_telefone(chave) in ativos["telefone"]
    dentro = _Contatos()
    dentro.extrair(chave)
    return bool(dentro)


def _na_pagina(contatos: _Contatos, pagina: str) -> bool:
    """O contato como está escrito na página ou como o produto o lê nela."""
    if contatos.tem(pagina):
        return True
    return contatos.tem(_ENTRE_TEXTOS.join(_lidos_da_pagina(pagina)))


def _separando_invisiveis(texto: str) -> str:
    """O texto com um espaço no lugar de cada caractere invisível."""
    invisiveis = (c for c in set(texto) if unicodedata.category(c) == "Cf")
    return texto.translate({ord(c): " " for c in invisiveis})


def _caractere(achado: re.Match[str]) -> str:
    """O que um `_ESCAPE` escreve."""
    if hexa := achado[1] or achado[2] or achado[3]:
        numero = int(hexa, 16)
        return chr(numero) if numero <= sys.maxunicode else " "
    if achado[4]:  # \n, \r, \t, \b, \f e \v só separam
        return " "
    return chr(int(achado[5], 8)) if achado[5] else achado[6]


def _sem_entidades(texto: str) -> str:
    try:
        return unescape(texto)
    except ValueError:  # uma referência com dígitos demais para virar número
        curtas = _REFERENCIA_DECIMAL.sub(
            lambda r: f"&#{r[1].lstrip('0')[:8] or 0};", texto
        )
        return unescape(curtas)


def _em_inteiros(texto: str) -> str:
    """O JSON escreve alguns caracteres em duas metades, que aqui voltam a ser um só."""
    return texto.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _sem_endereco(texto: str) -> str:
    texto = _PORCENTO_U.sub(lambda achado: chr(int(achado[1], 16)), texto)
    return _em_inteiros(unquote(texto))


def _sem_barras(texto: str) -> str:
    return _em_inteiros(_ESCAPE.sub(_caractere, texto))


def _voltas(texto: str) -> Iterator[str]:
    """O texto como está e depois de desfazer, em cada volta, cada codificação.

    São as de endereço, de HTML e de JSON e JavaScript, mesmo uma dentro da outra.
    """
    yield texto
    for _ in range(_CAMADAS):
        antes = texto
        for desfazer in (_sem_endereco, _sem_entidades, _sem_barras):
            if (novo := desfazer(texto)) != texto:
                texto = novo
                yield texto
        if texto == antes:
            return


def _com_e_sem_marcas(texto: str) -> Iterable[str]:
    """O texto como está e com um espaço no lugar das marcas de HTML."""
    # Só há marca até o último `>`; o que vem depois entra como está.
    fim = texto.rfind(">") + 1
    marcado, resto = texto[:fim], texto[fim:]
    sem = (marca.sub(" ", marcado) + resto for marca in (_MARCA, _MARCA_CURTA))
    return dict.fromkeys((texto, *sem))


def _arvore_de(raizes: set[str]) -> str:
    """O padrão das raízes, com os começos iguais escritos uma vez só."""
    ramos = []
    for digito in sorted({raiz[0] for raiz in raizes if raiz}):
        resto = _arvore_de({raiz[1:] for raiz in raizes if raiz[:1] == digito})
        ramos.append(f"{digito} ?{resto}" if resto else digito)
    return f"(?:{'|'.join(ramos)})" if ramos else ""


def _cnpj_das_raizes(raizes: set[str]) -> re.Pattern[bytes]:
    """Um CNPJ de uma dessas raízes num texto lido, a partir de qualquer grupo de dígitos.

    Os 14 dígitos em ordem, sem letra de A a Z nem outro dígito entre eles, com quaisquer outros
    caracteres no meio, em qualquer quantidade: juntados os sinais, no máximo um espaço.
    """
    # Começar por um dos primeiros dígitos deixa saltar depressa o resto do texto. Dali o padrão
    # volta um caractere e lê o CNPJ sem o consumir, para achar também os sobrepostos.
    primeiros = "".join(sorted({raiz[0] for raiz in raizes}))
    padrao = (
        rf"[{primeiros}](?<![0-9].)"
        rf"(?<=(?=({_arvore_de(raizes)}(?: ?[0-9]){{6}})(?![0-9])).)"
    )
    return re.compile(padrao.encode())


class PrazoDaConferenciaVencido(Exception):
    """A página não pôde ser conferida dentro do limite de tempo."""


def _prazo_da_pagina() -> Callable[[], None]:
    """Começa a contar o limite de uma página; o que devolve olha se ele venceu."""
    inicio = thread_time()  # tempo de CPU desta thread, e não de relógio

    def olhar() -> None:
        if thread_time() - inicio > _LIMITE_DE_CPU_POR_PAGINA_S:
            raise PrazoDaConferenciaVencido

    return olhar


def _achados_no_texto(
    escrita: re.Pattern[bytes], texto: bytes, olhar_o_prazo: Callable[[], None]
) -> Iterator[str]:
    """Os CNPJs escritos num texto lido, com o limite olhado a cada lote de achados."""
    for lote in batched(escrita.finditer(texto), _ACHADOS_POR_OLHADA):
        olhar_o_prazo()
        yield from (a[1].replace(b" ", b"").decode() for a in lote)


def cnpjs_da_pagina(pagina: str, raizes: Collection[str]) -> set[str]:
    """Os CNPJs dessas raízes escritos em qualquer parte de uma página, como está e sem as
    codificações. Sem raiz, nada é procurado. Passando do limite de tempo, levanta
    `PrazoDaConferenciaVencido`.
    """
    if not raizes:
        return set()
    olhar_o_prazo = _prazo_da_pagina()  # conta desde o começo da chamada
    escrita = _cnpj_das_raizes(set(raizes))
    achados: set[str] = set()
    procurados: set[bytes] = set()  # o resumo de cada texto já procurado, nunca o texto

    def procurar(lido: str) -> None:
        olhar_o_prazo()
        # Cada caractere fora do ASCII vira `?`, que é um sinal como os outros.
        texto = _ESPACOS.sub(b" ", lido.encode("ascii", "replace").translate(_SINAIS))
        resumo = hashlib.blake2b(texto, digest_size=16).digest()
        if resumo not in procurados:
            procurados.add(resumo)
            achados.update(_achados_no_texto(escrita, texto, olhar_o_prazo))

    como_o_export: dict[str, None] = {}  # o que também se lê como o export lê
    for origem in (pagina, _ENTRE_TEXTOS.join(_lidos_da_pagina(pagina))):
        for texto in _voltas(origem):
            # Inteiro, sem partir: entre os dígitos cabe uma sequência de qualquer tamanho.
            for lido in _com_e_sem_marcas(texto):
                procurar(lido)
        como_o_export[origem] = como_o_export[_compactar(texto)] = None
    # O export também lê os dígitos escritos de outra forma, por partes.
    for texto in dict.fromkeys(
        lido for t in como_o_export for lido in _com_e_sem_marcas(t)
    ):
        # O invisível vira espaço, em vez de sumir: não cola o CNPJ ao número do lado.
        for parte in _partes(_separando_invisiveis(texto)):
            olhar_o_prazo()
            for lido in leituras(parte) or ():
                procurar(lido)
    return {d for d in achados if _cnpj(d)}


def _contatos_de(tabelas: banco.Tabelas, alvo: banco.Alvo) -> _Contatos:
    contatos = _Contatos()
    for campo, valor in banco.valores_de_contato(tabelas, alvo):
        contatos.juntar(campo, valor)
    for texto in banco.textos_do_alvo(tabelas, alvo):
        contatos.extrair(texto)
    return contatos


# ---------------------------------------------------------------------------- fora do banco
def _decodificar(dados: bytes) -> str:
    utf16 = dados[:2] in (b"\xff\xfe", b"\xfe\xff")
    return dados.decode("utf-16" if utf16 else "utf-8", errors="replace")


def _do_zip(dados: bytes) -> Iterator[str | None]:
    """Cada membro do pacote; um que não abre não esconde os outros."""
    try:
        pacote = zipfile.ZipFile(io.BytesIO(dados))
    except Exception:  # noqa: BLE001 — um índice estragado falha de várias formas.
        yield None
        yield _decodificar(dados)  # o que não foi comprimido ainda se lê
        return
    with pacote:
        for membro in pacote.infolist():
            try:
                conteudo = pacote.read(membro)
            except Exception:  # noqa: BLE001 — senha, compressão ou dado estragado.
                yield None
            else:
                yield _decodificar(conteudo)


def _conteudos(caminho: Path) -> Iterator[str | None]:
    """O texto de cada parte do arquivo; `None` no lugar do que não deu para ler."""
    try:
        dados = caminho.read_bytes()
    except OSError:
        yield None
        return
    # A assinatura vale também para o pacote cortado, que perdeu o índice do fim.
    if dados[:4] == b"PK\x03\x04" or zipfile.is_zipfile(io.BytesIO(dados)):
        yield from _do_zip(dados)
        return
    if dados[:2] == b"\x1f\x8b":
        try:
            dados = gzip.decompress(dados)
        except Exception:  # noqa: BLE001 — cortado ou estragado, de várias formas.
            yield None
    yield _decodificar(dados)


def _no_nome(contatos: _Contatos, nome: str) -> bool:
    """O nome inteiro e sem as extensões: `contato.txt` também conta."""
    cortes = [i for i, c in enumerate(nome) if c == "."]
    return any(contatos.tem(nome[:i]) for i in [*cortes, len(nome)])


def _nome_sem_contato(contatos: _Contatos, relativo: Path) -> str:
    """O caminho para o relatório: a parte com o contato vira o marcador."""
    partes = []
    for parte in relativo.parts:
        if _no_nome(contatos, parte):
            extensao = _EXTENSAO.search(parte)
            parte = MARCADOR + (extensao[0] if extensao else "")
        partes.append(parte)
    nome = "/".join(partes)
    return MARCADOR if _no_nome(contatos, nome) else nome


def _listar(saida: Path) -> tuple[list[Path], list[Path]]:
    """Os arquivos de `saida/`, fora os bancos, e as pastas que não abrem."""
    bancos, arquivos, fechadas = pasta_do_banco(saida), [], []

    def anotar(erro: OSError) -> None:
        fechadas.append(Path(erro.filename))

    for raiz, pastas, nomes in os.walk(saida, onerror=anotar):
        pastas[:] = [p for p in pastas if Path(raiz, p) != bancos]
        arquivos += [Path(raiz, n) for n in nomes]
    return sorted(arquivos), fechadas


def _arquivos(
    saida: Path, contatos: _Contatos
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Em `saida/`, fora os bancos: o que ainda tem o contato e o que não abriu. Nada é apagado."""
    if not contatos:
        return (), ()
    caminhos, fechados = _listar(saida)
    achados: list[str] = []
    for caminho in caminhos:
        try:
            if caminho.is_symlink() or not caminho.is_file():
                continue
        except OSError:  # a pasta lista o nome, mas não deixa abrir
            fechados.append(caminho)
            continue
        relativo = caminho.relative_to(saida)
        achou, ilegivel = _no_nome(contatos, relativo.as_posix()), False
        for texto in () if achou else _conteudos(caminho):
            if texto is None:
                ilegivel = True
            elif contatos.tem(texto):
                achou = True
                break
        if achou:
            achados.append(_nome_sem_contato(contatos, relativo))
        elif ilegivel:
            fechados.append(caminho)
    nao_lidos = (  # o nome da própria `saida` é vazio
        _nome_sem_contato(contatos, c.relative_to(saida)) or "."
        for c in sorted(fechados)
    )
    return tuple(achados), tuple(nao_lidos)


# ---------------------------------------------------------------------------- resumos refeitos
def _historicos(tabelas: banco.Tabelas, trocas: banco.Trocas) -> dict[str, list[Any]]:
    """O valor de cada Claim e o de cada revisão, na ordem, com as trocas por cima."""

    def lido(nome: str, i: int, coluna: str) -> Any:
        return trocas.get((nome, i), {}).get(coluna, tabelas[nome].linhas[i][coluna])

    valores = {
        linha["claim_id"]: [lido("claim", i, "valor")]
        for i, linha in enumerate(tabelas["claim"].linhas)
    }
    revisoes = sorted(
        enumerate(tabelas["claim_revision"].linhas), key=lambda x: x[1]["versao"]
    )
    for i, linha in revisoes:
        valores[linha["claim_id"]].append(lido("claim_revision", i, "valor_corrigido"))
    return valores


def _marcas_do_briefing(tabelas: banco.Tabelas, trocas: banco.Trocas) -> None:
    """A análise guarda a impressão do valor que usou: ela acompanha o valor novo."""
    antes, depois = _historicos(tabelas, {}), _historicos(tabelas, trocas)
    campos = {x["claim_id"]: x["campo"] for x in tabelas["claim"].linhas}
    for i, linha in enumerate(tabelas["oportunidade_claim"].linhas):
        claim = linha["claim_id"]
        for velho, novo in zip(antes[claim], depois[claim], strict=True):
            if _sha256([campos[claim], velho]) == linha["marca"]:
                marca = _sha256([campos[claim], novo])
                if marca != linha["marca"]:
                    trocas.setdefault(("oportunidade_claim", i), {})["marca"] = marca
                break


def _resumos_da_prospeccao(tabelas: banco.Tabelas, trocas: banco.Trocas) -> None:
    mudadas: set[str] = set()
    for nome, i in list(trocas):
        if nome == "prospecting_candidate":
            mudadas.add(tabelas[nome].linhas[i]["prospecting_run_id"])
        plano = trocas[nome, i].get("plano") if nome == "prospecting_run" else None
        if plano is not None:
            try:
                sha = QueryPlan.de_dict(json.loads(plano)).sha256
            except (PlanoInvalido, ValueError):
                sha = hashlib.sha256(plano.encode()).hexdigest()
            trocas[nome, i]["plano_sha256"] = sha
    for i, linha in enumerate(tabelas["prospecting_run"].linhas):
        if linha["prospecting_run_id"] in mudadas:
            trocas.setdefault(("prospecting_run", i), {})["impressao"] = "0" * 16


def _impressoes(
    arm: ArmazenamentoSqlite, ws: str, tabelas: banco.Tabelas
) -> dict[tuple[str, tuple[Any, ...]], str]:
    """A impressão que cada análise, edição e qualificação deve ter com as linhas de agora."""
    calculadas: dict[tuple[str, tuple[Any, ...]], str] = {}
    for linha in tabelas["oportunidade"].linhas:
        oid = linha["oportunidade_id"]
        analise = arm.oportunidades.obter_analise(ws, oid) or {}
        calculadas["oportunidade", (oid,)] = _impressao_da_analise(analise)
    for linha in tabelas["briefing_versao"].linhas:
        chave = (linha["oportunidade_id"], linha["versao"])
        edicao = {c: linha[c] for c in ("autor", "motivo", "em", "texto_da_pessoa")}
        calculadas["briefing_versao", chave] = _sha256([ws, *chave, edicao])
    historico = HistoricoDeQualificacoes(
        arm.qualificacoes, lambda _ws, _refs: (), agora=_agora
    )
    for linha in tabelas["qualification"].linhas:
        qid = linha["qualification_id"]
        calculadas["qualification", (qid,)] = _impressao_da_qualificacao(
            arm.qualificacoes.obter_qualificacao(ws, qid) or {},
            historico._icp(ws, linha["icp_id"], linha["icp_versao"]),
            historico._politica(ws, linha["policy_id"], linha["policy_versao"]),
        )
    return calculadas


def _posicoes(
    tabelas: banco.Tabelas, chaves: Iterable[tuple[str, tuple[Any, ...]]]
) -> dict[tuple[str, tuple[Any, ...]], int]:
    """A posição de cada linha pela chave, com uma passada em cada tabela pedida."""
    return {
        (nome, tuple(linha[c] for c in tabelas[nome].pk)): i
        for nome in {nome for nome, _ in chaves}
        for i, linha in enumerate(tabelas[nome].linhas)
    }


def _gravar_tudo(
    arm: ArmazenamentoSqlite, ws: str, tabelas: banco.Tabelas, trocas: banco.Trocas
) -> None:
    """Grava as trocas e refaz as impressões das linhas que abriam antes delas."""
    _marcas_do_briefing(tabelas, trocas)
    _resumos_da_prospeccao(tabelas, trocas)
    calculadas = _impressoes(arm, ws, tabelas)
    onde = _posicoes(tabelas, calculadas)
    integras = {
        (nome, chave)
        for (nome, chave), resumo in calculadas.items()
        if tabelas[nome].linhas[onde[nome, chave]]["conteudo_sha256"] == resumo
    }
    banco.gravar(arm.tx, ws, tabelas, trocas)
    depois = banco.ler(arm.tx, ws)
    recalculadas = _impressoes(arm, ws, depois)
    onde = _posicoes(depois, recalculadas)
    refeitas: banco.Trocas = {}
    for (nome, chave), resumo in recalculadas.items():
        if (nome, chave) not in integras:
            continue
        i = onde[nome, chave]
        if depois[nome].linhas[i]["conteudo_sha256"] != resumo:
            refeitas[nome, i] = {"conteudo_sha256": resumo}
    banco.gravar(arm.tx, ws, depois, refeitas)


# ---------------------------------------------------------------------------- leitura nova
def _site(endereco: str) -> str | None:
    """O domínio próprio de um endereço; `None` se não há um, ou se é de plataforma."""
    try:
        if "://" in endereco:
            endereco = urlsplit(endereco).hostname or ""
        dominio = normalizar_recurso("dominio", endereco)
    except (IdentidadeInvalida, ValueError):
        return None
    return None if Exportacoes.de_plataforma(f"https://{dominio}/") else dominio


def _cnpj_do_candidato(dados: str) -> str | None:
    try:
        return normalizar_cnpj(json.loads(dados)["candidato"].get("cnpj"))
    except (IdentidadeInvalida, KeyError, ValueError):
        return None


def _site_do_cadastro(dados: str) -> str | None:
    try:
        return _site(json.loads(dados)["candidato"].get("dominio") or "")
    except (KeyError, ValueError):
        return None


def _mesmo_cnpj(alvo: banco.Alvo, do_alvo: str | None, cnpj: str) -> bool:
    """Se o CNPJ é o do alvo. Numa `company`, ou com só a raiz de um lado, vale a raiz."""
    if do_alvo is None:
        return False
    if alvo[0] == "company" or len(cnpj) == 8:
        return cnpj[:8] == do_alvo[:8]
    return cnpj == do_alvo


@dataclass(frozen=True, slots=True, repr=False)
class Ligacao:
    """Como uma leitura de um candidato se liga aos alvos com exclusão em vigor."""

    diretos: frozenset[banco.Alvo]
    outros: dict[banco.Alvo, tuple[str | None, frozenset[str]]]
    """CNPJ e sites dos alvos que ainda podem ser os da leitura."""

    def alvos(
        self, enderecos: Iterable[str], cnpjs: Collection[str] = ()
    ) -> set[banco.Alvo]:
        """Os alvos a que se liga uma leitura desses endereços, com esses CNPJs nas páginas."""
        sites = {_site(e) for e in enderecos}
        achados = set(self.diretos)
        for alvo, (do_alvo, dele) in self.outros.items():
            if dele & sites or any(_mesmo_cnpj(alvo, do_alvo, c) for c in cnpjs):
                achados.add(alvo)
        return achados


class Reconhecedor:
    """A que alvos com exclusão em vigor uma leitura se liga (#477, item 7).

    Ligam direto o CNPJ do candidato e o alvo que uma análise já resolveu para a mesma
    identidade. O site do alvo, lido ou trazido pelo cadastro (#562), e o CNPJ dele numa
    página ligam também, menos quando os CNPJs provam que são empresas diferentes ou quando
    a da leitura foi liberada com o `desfazer`.
    """

    def __init__(
        self,
        arm: ArmazenamentoSqlite,
        ws: str,
        identidade_do_run: Callable[[str], str | None],
        dominios_do_run: Callable[[str], list[str]],
    ) -> None:
        self.arm, self.ws = arm, ws
        self._identidade = identidade_do_run
        self._dominios = dominios_do_run
        self.apagados = frozenset(arm.evidencias.listar_alvos_apagados(ws))
        self._preparados: dict[banco.Alvo, list[tuple[str, str, Any]]] = {}

    def candidato(self, linha: dict[str, Any]) -> Ligacao:
        """A ligação de um candidato, pela linha dele na prospecção."""
        if not self.apagados:
            return Ligacao(frozenset(), {})
        cnpj = _cnpj_do_candidato(linha["dados"])
        da_leitura = self._pelo_cnpj(cnpj) | self._pela_identidade(linha["identidade"])
        diretos = frozenset(da_leitura & self.apagados)
        if da_leitura & banco.liberados(self.arm.tx, self.ws):
            return Ligacao(diretos, {})
        proprios = {cnpj} if cnpj else {c for a in da_leitura if (c := self._cnpj(a))}
        outros = {}
        for alvo in self.apagados - diretos:
            do_alvo = self._cnpj(alvo)
            comparavel = do_alvo and proprios  # sem CNPJ de um lado, na dúvida liga
            if not comparavel or any(_mesmo_cnpj(alvo, do_alvo, c) for c in proprios):
                outros[alvo] = (do_alvo, self._sites[alvo])
        do_cadastro = _site_do_cadastro(linha["dados"])
        diretos |= {a for a, (_, sites) in outros.items() if do_cadastro in sites}
        return Ligacao(diretos, outros)

    def _preparacoes(self, alvo: banco.Alvo) -> list[tuple[str, str, Any]]:
        if alvo not in self._preparados:
            analises = AnaliseSqlite(self.arm, self.ws)
            self._preparados[alvo] = analises.preparacoes_do_alvo(Passo.PREPARAR, *alvo)
        return self._preparados[alvo]

    def _pelo_cnpj(self, cnpj: str | None) -> set[banco.Alvo]:
        if cnpj is None:
            return set()
        empresas = self.arm.empresas
        achados = {
            ("company", c["company_id"])
            for c in empresas.listar_companies_da_raiz(self.ws, cnpj[:8])
        }
        if unidade := empresas.obter_estabelecimento_por_cnpj(self.ws, cnpj):
            achados.add(("establishment", unidade["establishment_id"]))
            achados.add(("company", unidade["company_id"]))
        return achados

    def _pela_identidade(self, identidade: str) -> set[banco.Alvo]:
        conhecidos = self.apagados | banco.liberados(self.arm.tx, self.ws)
        return {
            alvo
            for alvo in conhecidos
            if any(
                self._identidade(run) == identidade
                for _, run, _ in self._preparacoes(alvo)
            )
        }

    def _cnpj(self, alvo: banco.Alvo) -> str | None:
        """O CNPJ da unidade, ou a raiz da empresa."""
        tipo, alvo_id = alvo
        if tipo == "company":
            linha = self.arm.empresas.obter_company(self.ws, alvo_id)
            return linha["cnpj_raiz"] if linha else None
        linha = self.arm.empresas.obter_estabelecimento(self.ws, alvo_id)
        return linha["cnpj_completo"] if linha else None

    @cached_property
    def _sites(self) -> dict[banco.Alvo, frozenset[str]]:
        """Os domínios de cada alvo: lidos para ele, informados para ele e do cadastro."""
        tabelas = banco.ler(self.arm.tx, self.ws)
        lidas = {
            alvo: [
                sid
                for _, _, resultado in self._preparacoes(alvo)
                for sid in resultado["conteudo"]["snapshot_ids"]
            ]
            for alvo in self.apagados
        }
        enderecos = banco.sites_dos_alvos(tabelas, lidas, FONTES_SITE)
        for alvo in self.apagados:
            runs = {run for _, run, _ in self._preparacoes(alvo)}
            do_alvo = self._cnpj(alvo)
            for linha in tabelas["prospecting_candidate"].linhas:
                cnpj = _cnpj_do_candidato(linha["dados"])
                if cnpj and _mesmo_cnpj(alvo, do_alvo, cnpj):
                    dados = json.loads(linha["dados"])["candidato"]
                    enderecos[alvo].add(dados.get("dominio") or "")
                    runs.add(linha["investigation_run_id"] or "")
            for run in runs - {""}:
                enderecos[alvo].update(self._dominios(run))
        return {
            alvo: frozenset(s for e in lista if (s := _site(e)))
            for alvo, lista in enderecos.items()
        }


def descartar_lidas(
    arm: ArmazenamentoSqlite,
    ws: str,
    alvos: Collection[banco.Alvo],
    investigacao: str,
    *,
    agora: Callable[[], datetime],
    reaproveitadas: Collection[str] = (),
    anotar: Callable[[], object] = lambda: None,
) -> None:
    """Anota na exclusão de cada alvo e apaga as páginas que a investigação guardou ou reaproveitou.

    Fica a que também sustenta um alvo sem exclusão. A anotação é gravada antes de apagar, para o
    `apagar-contato` terminar uma queda no meio. `anotar` grava junto com ela. Chame fora de
    qualquer transação.
    """
    tabelas = banco.ler(arm.tx, ws)
    apagados = arm.evidencias.listar_alvos_apagados(ws)
    candidatas = banco.paginas_do_run(arm.tx, ws, investigacao, tuple(FONTES_SITE))
    candidatas |= {
        s["sha256"]
        for s in tabelas["snapshot"].linhas
        if s["snapshot_id"] in reaproveitadas
    }
    sobra = _so_de_apagados(candidatas, tabelas, apagados)
    # Pela porta da execução: eventos e ciclo só entram numa transação aberta por ela.
    with arm.execucao.transacao():
        for alvo in sorted(alvos):
            exclusao = banco.em_vigor(arm.tx, ws, alvo)
            banco.registrar_paginas(arm.tx, ws, exclusao, sobra)
        anotar()
    _apagar_paginas(arm, ws, sobra, agora)


def retomar_descarte(
    arm: ArmazenamentoSqlite, ws: str, *, agora: Callable[[], datetime]
) -> None:
    """Apaga as páginas já anotadas numa exclusão em vigor que continuam guardadas (#562).

    Parte da anotação, seja qual for o estado da investigação que a gravou. Fica a que também
    sustenta um alvo sem exclusão. Sem página anotada e guardada, para na consulta das anotadas,
    sem ler o Workspace. Chame fora de qualquer transação.
    """
    pendentes = banco.anotadas_guardadas(arm.tx, arm.snap, ws)
    if not pendentes:
        return
    apagados = arm.evidencias.listar_alvos_apagados(ws)
    sobra = _so_de_apagados(pendentes, banco.ler(arm.tx, ws), apagados)
    _apagar_paginas(arm, ws, sobra, agora)


def _so_de_apagados(
    hashes: set[str], tabelas: banco.Tabelas, apagados: frozenset[banco.Alvo]
) -> list[str]:
    """As páginas que não sustentam nenhum alvo sem exclusão."""
    donos = banco.donos_das_paginas(tabelas)
    return sorted(sha for sha in hashes if not donos.get(sha, set()) - apagados)


def _apagar_paginas(
    arm: ArmazenamentoSqlite,
    ws: str,
    hashes: list[str],
    agora: Callable[[], datetime],
) -> None:
    if hashes:
        arm.observacoes.descartar_por_exclusao(ws, hashes, agora())
        banco.zerar_wal(arm.snap)


# ---------------------------------------------------------------------------- comandos
@contextmanager
def _protegido() -> Iterator[None]:
    """Erro de fora do Sift pode trazer o valor lido: só o nome do tipo sai."""
    try:
        yield
    except ErroSift:
        raise
    except Exception as erro:  # noqa: BLE001 — qualquer mensagem pode repetir o contato.
        raise ErroPersistencia(
            f"A exclusão falhou ({type(erro).__name__}). Repita o comando."
        ) from None


def _entradas(workspace_id: str, alvo: Alvo, autor: str) -> tuple[str, banco.Alvo, str]:
    ws = validar_workspace(workspace_id)
    nome = autor.strip() if isinstance(autor, str) else ""
    if not nome or len(nome) > _MAXIMO_DE_AUTOR:
        raise ExclusaoRecusada(
            f"Informe o autor, com até {_MAXIMO_DE_AUTOR} caracteres."
        )
    escrito = _Contatos()
    escrito.extrair(nome)
    if escrito:  # o autor fica gravado no registro
        raise ExclusaoRecusada(_AUTOR_COM_CONTATO)
    if alvo.tipo not in _TIPOS_DE_ALVO or not alvo.id:
        raise ExclusaoRecusada("Alvo inválido: o tipo é company ou establishment.")
    return ws, (alvo.tipo, alvo.id), nome


def _conferir(arm: ArmazenamentoSqlite, ws: str, alvo: banco.Alvo) -> None:
    banco.conferir_migracoes(arm)
    tipo, alvo_id = alvo
    buscar = (
        arm.empresas.obter_company
        if tipo == "company"
        else arm.empresas.obter_estabelecimento
    )
    if buscar(ws, alvo_id) is None:
        raise ExclusaoRecusada("Alvo não encontrado neste Workspace.")


def _terminar(
    arm: ArmazenamentoSqlite, ws: str, agora: Callable[[], datetime]
) -> set[banco.Alvo]:
    """O que falta de todo pedido incompleto: as páginas, a compactação dos bancos e a conclusão."""
    pendentes = banco.pendentes(arm.tx, ws)
    if not pendentes:
        return set()
    hashes = sorted({sha for lista in pendentes.values() for sha in lista})
    try:
        if hashes:
            arm.observacoes.descartar_por_exclusao(ws, hashes, agora())
        ServicoObservacoes(
            arm.observacoes, agora=agora
        ).coletar_conteudo_sem_referencia(ws, prazo_minimo=timedelta(0))
        banco.compactar(arm.snap)
        banco.compactar(arm.tx)
        with escrita(arm.tx) as tx:
            banco.concluir(tx, ws, agora().isoformat())
    except Exception as erro:  # noqa: BLE001 — qualquer mensagem pode repetir o contato.
        motivo = erro if isinstance(erro, ErroSift) else type(erro).__name__
        raise ExclusaoIncompleta(
            f"Parte já foi apagada e o resto falta ({motivo}). Corrija a causa e repita"
            " o apagar-contato com --confirmar."
        ) from None
    return set(pendentes)


def _excluir(
    arm: ArmazenamentoSqlite,
    ws: str,
    pedido: banco.Alvo,
    plano: banco.Plano,
    tabelas: banco.Tabelas,
    paginas: list[str],
    autor: str,
    em: str,
) -> None:
    """Registro, valores, resumos e chaves numa transação só."""
    ja = arm.evidencias.listar_alvos_apagados(ws)
    with escrita(arm.tx) as tx:
        registros = [banco.registrar(tx, ws, pedido, autor, em)]
        registros += [
            banco.em_vigor(tx, ws, outro)
            if outro in ja
            else banco.registrar(tx, ws, outro, autor, em)
            for outro in sorted(plano.alvos - {pedido})
        ]
        # A página fica presa a cada alvo que perdeu o contato: desfazer um não a solta.
        for exclusao_id in registros:
            banco.registrar_paginas(tx, ws, exclusao_id, paginas)
        _gravar_tudo(arm, ws, tabelas, dict(plano.trocas))
        for tipo, alvo_id in sorted(plano.alvos):
            arm.chaves_de_marca.apagar(ws, tipo, alvo_id)


def apagar_contato(
    saida: Path,
    workspace_id: str,
    alvo: Alvo,
    *,
    autor: str,
    confirmar: bool = False,
    agora: Callable[[], datetime] = _agora,
    mostrar: Callable[[Relatorio], None] = lambda _relatorio: None,
) -> Relatorio:
    """Sem `confirmar`, só conta. A aplicação precisa estar parada.

    `mostrar` recebe o relatório antes da primeira troca: depois dela, o contato já saiu do banco
    e uma repetição não teria mais como listar os outros alvos e os arquivos.
    """
    ws, pedido, autor = _entradas(workspace_id, alvo, autor)
    with _protegido(), banco.abrir_exclusivo(pasta_do_banco(saida)) as arm:
        _conferir(arm, ws, pedido)
        retomados = _terminar(arm, ws, agora) if confirmar else set()
        tabelas = banco.ler(arm.tx, ws)
        contatos = _contatos_de(tabelas, pedido)
        if contatos.tem(autor):  # o contato gravado fora do formato também
            raise ExclusaoRecusada(_AUTOR_COM_CONTATO)
        referidas = {x["sha256"] for x in tabelas["snapshot"].linhas}
        com_conteudo: set[str] = set()
        achadas = []
        # Para o aviso de bloqueio: também o que só se lê nas páginas que vão sair.
        que_saem = _contatos_de(tabelas, pedido)
        for sha, conteudo in banco.paginas(arm.snap, ws):
            com_conteudo.add(sha)
            html = _decodificar(conteudo)
            if _na_pagina(contatos, html):
                achadas.append(sha)
                que_saem.extrair_da_pagina(html)
        paginas = [sha for sha in achadas if sha in referidas]
        plano = banco.planejar(tabelas, contatos, pedido, paginas)
        pendentes = banco.pendentes(arm.tx, ws)
        faltam = set(pendentes.get(pedido, []))
        ja = pedido in arm.evidencias.listar_alvos_apagados(ws)
        # Página anotada que ficou: a recusa de uma leitura caiu antes de apagá-la.
        anotadas = banco.anotadas(arm.tx, ws, pedido) if ja else set()
        restantes = anotadas & com_conteudo & referidas
        nada = not (plano.trocas or achadas or restantes or pedido in pendentes)
        arquivos, nao_lidos = _arquivos(saida, contatos)
        relatorio = Relatorio(
            confirmado=confirmar,
            registros=len(plano.trocas),
            paginas=len(faltam | restantes | set(achadas)),
            outros_alvos=tuple(Alvo(*a) for a in sorted(plano.alvos - {pedido})),
            bloqueios=sum(
                1
                for b in arm.listas.listar_bloqueios(ws, so_ativos=True)
                if b["tipo"] in _TIPOS_DE_BLOQUEIO and que_saem.tem(b["valor"])
            ),
            arquivos=arquivos,
            sem_alvo=plano.sem_alvo,
            ja_excluido=ja and nada and pedido not in retomados,
            retomada=pedido in retomados,
            incompletas=tuple(Alvo(*a) for a in sorted(pendentes)),
            no_historico=any(map(contatos.tem, banco.textos_do_historico(tabelas))),
            no_criterio=tuple(
                sorted(
                    {
                        tabelas[nome].linhas[i]["versao"]
                        for nome, i in plano.trocas
                        if nome == "icp"
                    }
                )
            ),
            nao_lidos=nao_lidos,
            sem_bloqueio=que_saem.sem_bloqueio(
                arm.listas.listar_bloqueios(ws, so_ativos=True)
            ),
        )
        mostrar(relatorio)
        if confirmar and relatorio.impedimento:
            raise ExclusaoRecusada(relatorio.impedimento)
        if confirmar and not (ja and nada):
            _excluir(
                arm,
                ws,
                pedido,
                plano,
                tabelas,
                paginas,
                autor,
                agora().isoformat(),
            )
            _terminar(arm, ws, agora)
        return relatorio


def desfazer_exclusao(
    saida: Path,
    workspace_id: str,
    alvo: Alvo,
    *,
    autor: str,
    agora: Callable[[], datetime] = _agora,
) -> None:
    """Libera o alvo para leitura nova. Não recupera o que foi apagado."""
    ws, pedido, autor = _entradas(workspace_id, alvo, autor)
    with _protegido(), banco.abrir_exclusivo(pasta_do_banco(saida)) as arm:
        _conferir(arm, ws, pedido)
        if pedido in banco.pendentes(arm.tx, ws):
            raise ExclusaoRecusada(
                "A exclusão do alvo está incompleta. Repita o apagar-contato antes."
            )
        with escrita(arm.tx) as tx:
            if not banco.desfazer(tx, ws, pedido, autor, agora().isoformat()):
                raise ExclusaoRecusada("O alvo não tem exclusão para desfazer.")
