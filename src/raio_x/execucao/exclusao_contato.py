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
import re
import zipfile
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from raio_x.contatos import _EXT_ARQUIVO, extrair_contatos
from raio_x.db import sqlite_exclusao as banco
from raio_x.db.sqlite import ArmazenamentoSqlite, pasta_do_banco
from raio_x.db.sqlite_base import escrita
from raio_x.discovery import PlanoInvalido, QueryPlan
from raio_x.empresas import (
    Alvo,
    IdentidadeInvalida,
    normalizar_cnpj,
    validar_workspace,
)
from raio_x.erros import MARCADOR_DE_CONTATO_APAGADO as MARCADOR
from raio_x.erros import ErroPersistencia, ErroSift, ExclusaoRecusada
from raio_x.exportar.texto import arroba_desfeita, emails, legivel, leituras
from raio_x.listas.erros import ListaRecusada
from raio_x.listas.normalizacao import normalizar_email, normalizar_telefone
from raio_x.observacoes import ServicoObservacoes
from raio_x.oportunidades.entrada import _sha256
from raio_x.oportunidades.servico import _impressao as _impressao_da_analise
from raio_x.qualificacao.servico import HistoricoDeQualificacoes
from raio_x.qualificacao.servico import _impressao as _impressao_da_qualificacao

_TIPOS_DE_ALVO = ("company", "establishment")
_TIPOS_DE_BLOQUEIO = ("telefone", "email")
_MAXIMO_DE_AUTOR = 200
# Dígitos ligados por separadores de telefone, com o `+` e o `(` do começo.
_TRECHO = re.compile(r"\+?\(?[0-9](?:[ .()+_/*·•-]{0,3}[0-9])*")
_GRUPO = re.compile(r"[0-9]+")
_PEDACOS = re.compile(r"[\n;|,]+")
_EXTENSAO = re.compile(r"\.[A-Za-z]{2,5}$")
# O export não lê texto grande demais (#530); uma página ou um arquivo são lidos por partes.
_PARTE = 100_000
_SOBRA = 1_000  # o contato partido na divisa aparece inteiro na parte anterior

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


def _partes(texto: str) -> Iterator[str]:
    for i in range(0, max(len(texto), 1), _PARTE):
        yield texto[i : i + _PARTE + _SOBRA]


def _folhas(texto: str) -> Iterator[str]:
    """As chaves, os textos e os números de um JSON, já sem o escape."""
    if texto.lstrip()[:1] not in ("{", "["):
        return
    try:
        pilha = [json.loads(texto)]
    except ValueError:
        return
    while pilha:
        no = pilha.pop()
        if isinstance(no, dict):
            pilha += [*no.keys(), *no.values()]
        elif isinstance(no, list):
            pilha += no
        elif isinstance(no, (str, int, float)):
            yield str(no)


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
            for telefone in extrair_contatos(lido)["telefones"]:
                self._numero_e164(telefone["e164"])
            for email in emails(lido) | emails(arroba_desfeita(lido)):
                email = email.rstrip(".-").casefold()
                dominio = email.rpartition("@")[2]
                sufixo = dominio.rpartition(".")[2]
                alfabetico = "." in dominio and len(sufixo) > 1 and sufixo.isalpha()
                if alfabetico and sufixo not in _EXT_ARQUIVO:
                    self._email(email)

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

    # -------------------------------------------------------------- onde está
    def _numeros_inteiros(self) -> set[str]:
        inteiros = set(self._outros)
        for ddd, local in self._telefones:
            inteiros.add(ddd + local)
            if len(local) == 9:  # a grafia antiga, sem o nono dígito
                inteiros.add(ddd + local[1:])
        return inteiros

    def _inteiros_em(self, texto: str, grupos: Grupos) -> Iterator[tuple[int, int]]:
        digitos = "".join(g for g, _, _ in grupos)
        posicoes = [a + k for g, a, _ in grupos for k in range(len(g))]
        for numero in self._numeros_inteiros():
            i = digitos.find(numero)
            while i >= 0:
                comeco = posicoes[_com_prefixo(digitos, i)]
                yield _inicio(texto, comeco), posicoes[i + len(numero) - 1] + 1
                i = digitos.find(numero, i + 1)

    def _locais_em(self, texto: str, grupos: Grupos) -> Iterator[tuple[int, int]]:
        """O número sem DDD, em grupos inteiros; depois de outro DDD, é outro telefone."""
        for ddd, local in self._telefones:
            formas = {local, local[1:]} if len(local) == 9 else {local}
            for i, (_, comeco, _) in enumerate(grupos):
                if ddd and i and _outro_ddd(grupos[i - 1][0], ddd):
                    continue
                lido = ""
                for grupo, _, fim in grupos[i:]:
                    lido += grupo
                    if lido in formas:
                        yield _inicio(texto, comeco), fim
                    if len(lido) >= len(local):
                        break

    def _telefones_em(self, texto: str) -> Iterator[tuple[int, int]]:
        for trecho in _TRECHO.finditer(texto):
            grupos = [
                (g[0], trecho.start() + g.start(), trecho.start() + g.end())
                for g in _GRUPO.finditer(trecho[0])
            ]
            digitos = "".join(g for g, _, _ in grupos)
            if len(digitos) == 14 and _cnpj(digitos):
                continue
            yield from self._inteiros_em(texto, grupos)
            yield from self._locais_em(texto, grupos)

    def _trechos(self, texto: str) -> list[tuple[int, int]]:
        achados = [m.span() for p in self._padroes.values() for m in p.finditer(texto)]
        if self._telefones or self._outros:
            achados += self._telefones_em(texto)
        return achados

    def tem(self, texto: str) -> bool:
        """Lê como o export lê (#463). O que não dá para ler conta como contato."""
        if not self:
            return False
        for parte in _partes(texto):
            lidas = leituras(parte)
            if lidas is None or self._em_alguma(lidas):
                return True
        return self._em_alguma(map(legivel, _folhas(texto)))

    def _em_alguma(self, lidas: Iterable[str]) -> bool:
        return any(self._trechos(c) or self._trechos(arroba_desfeita(c)) for c in lidas)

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
            return self._em_texto(no) if self.tem(no) else no
        if isinstance(no, (int, float)) and self.tem(str(no)):
            return MARCADOR
        return no

    def apagar(self, texto: str) -> str:
        """O texto sem o contato. Num JSON, troca dentro e mantém o formato."""
        dados = None
        if texto.lstrip()[:1] in ("{", "["):
            with suppress(ValueError):
                dados = json.loads(texto)
        if dados is None:
            return self._em_texto(texto)
        formato = _formato(texto, dados)
        novo = self._no(dados)
        saida = json.dumps(novo, **formato)
        if self.tem(saida):
            inteiro = {"apagado": MARCADOR} if isinstance(novo, dict) else [MARCADOR]
            return json.dumps(inteiro, **formato)
        return saida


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


def _conteudos(caminho: Path) -> Iterator[str]:
    dados = caminho.read_bytes()
    if zipfile.is_zipfile(io.BytesIO(dados)):
        with zipfile.ZipFile(io.BytesIO(dados)) as pacote:
            for nome in pacote.namelist():
                yield _decodificar(pacote.read(nome))
        return
    if dados[:2] == b"\x1f\x8b":
        dados = gzip.decompress(dados)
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


def _arquivos(saida: Path, contatos: _Contatos) -> tuple[str, ...]:
    """Os arquivos de `saida/`, fora os bancos, que ainda têm o contato. Não apaga nenhum."""
    if not contatos:
        return ()
    bancos, achados = pasta_do_banco(saida), []
    for caminho in sorted(saida.rglob("*")):
        if caminho.is_symlink() or not caminho.is_file() or bancos in caminho.parents:
            continue
        relativo = caminho.relative_to(saida)
        if _no_nome(contatos, relativo.as_posix()) or any(
            contatos.tem(texto) for texto in _conteudos(caminho)
        ):
            achados.append(_nome_sem_contato(contatos, relativo))
    return tuple(achados)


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


def _posicoes(tabelas: banco.Tabelas, nome: str) -> dict[tuple[Any, ...], int]:
    tabela = tabelas[nome]
    return {
        tuple(linha[c] for c in tabela.pk): i for i, linha in enumerate(tabela.linhas)
    }


def _gravar_tudo(
    arm: ArmazenamentoSqlite, ws: str, tabelas: banco.Tabelas, trocas: banco.Trocas
) -> None:
    """Grava as trocas e refaz as impressões das linhas que abriam antes delas."""
    _marcas_do_briefing(tabelas, trocas)
    _resumos_da_prospeccao(tabelas, trocas)
    calculadas = _impressoes(arm, ws, tabelas)
    integras = {
        (nome, chave)
        for (nome, chave), resumo in calculadas.items()
        if tabelas[nome].linhas[_posicoes(tabelas, nome)[chave]]["conteudo_sha256"]
        == resumo
    }
    banco.gravar(arm.tx, ws, tabelas, trocas)
    depois = banco.ler(arm.tx, ws)
    refeitas: banco.Trocas = {}
    for (nome, chave), resumo in _impressoes(arm, ws, depois).items():
        if (nome, chave) not in integras:
            continue
        i = _posicoes(depois, nome)[chave]
        if depois[nome].linhas[i]["conteudo_sha256"] != resumo:
            refeitas[nome, i] = {"conteudo_sha256": resumo}
    banco.gravar(arm.tx, ws, depois, refeitas)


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
    if hashes:
        arm.observacoes.descartar_por_exclusao(ws, hashes, agora())
    ServicoObservacoes(arm.observacoes, agora=agora).coletar_conteudo_sem_referencia(
        ws, prazo_minimo=timedelta(0)
    )
    banco.compactar(arm.snap)
    banco.compactar(arm.tx)
    with escrita(arm.tx) as tx:
        banco.concluir(tx, ws, agora().isoformat())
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
        if contatos.tem(autor):  # o autor fica gravado no registro
            raise ExclusaoRecusada("O autor não pode conter o contato do alvo.")
        referidas = {x["sha256"] for x in tabelas["snapshot"].linhas}
        achadas = [
            sha
            for sha, conteudo in banco.paginas(arm.snap, ws)
            if contatos.tem(_decodificar(conteudo))
        ]
        paginas = [sha for sha in achadas if sha in referidas]
        plano = banco.planejar(tabelas, contatos, pedido, paginas)
        pendentes = banco.pendentes(arm.tx, ws)
        faltam = set(pendentes.get(pedido, []))
        ja = pedido in arm.evidencias.listar_alvos_apagados(ws)
        nada = not (plano.trocas or achadas or pedido in pendentes)
        relatorio = Relatorio(
            confirmado=confirmar,
            registros=len(plano.trocas),
            paginas=len(faltam | set(achadas)),
            outros_alvos=tuple(Alvo(*a) for a in sorted(plano.alvos - {pedido})),
            bloqueios=sum(
                1
                for b in arm.listas.listar_bloqueios(ws, so_ativos=True)
                if b["tipo"] in _TIPOS_DE_BLOQUEIO and contatos.tem(b["valor"])
            ),
            arquivos=_arquivos(saida, contatos),
            sem_alvo=plano.sem_alvo,
            ja_excluido=ja and nada and pedido not in retomados,
            retomada=pedido in retomados,
            incompletas=tuple(Alvo(*a) for a in sorted(pendentes)),
        )
        mostrar(relatorio)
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
