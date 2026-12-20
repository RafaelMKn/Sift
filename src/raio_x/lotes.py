"""Leitura de planilhas de leads e histórico local de lotes."""

import csv
import json
import re
import unicodedata
from codecs import BOM_UTF8
from dataclasses import dataclass
from datetime import UTC, datetime
from io import StringIO
from itertools import count
from pathlib import Path, PureWindowsPath
from threading import Lock
from uuid import uuid4

from raio_x.erros import ErroSift
from raio_x.arquivos import gravar_json_atomico


LIMITE_BYTES = 5 * 1024 * 1024
LIMITE_URLS = 1000
_CSV_LOCK = Lock()
COLUNAS_URL = ("url", "url_bruta", "site", "website", "dominio", "link")


@dataclass(frozen=True)
class PlanilhaLida:
    itens: list[dict]
    coluna_url: str
    colunas: list[str]
    encoding: str
    delimitador: str
    ignoradas: int
    ids_gerados: bool
    previa: list[dict]


class ErroPlanilha(ErroSift):
    """Planilha rejeitada; `erros` descreve os problemas por linha."""

    def __init__(self, erros: list[dict], colunas: list[str] | None = None):
        self.erros = erros
        self.colunas = colunas
        super().__init__("CSV inválido; nenhuma URL foi importada.")


def _erro(linha: int, erro: str) -> dict:
    return {"linha": linha, "erro": erro}


def _decodificar(conteudo: bytes) -> tuple[str, str]:
    encoding = "utf-8-sig" if conteudo.startswith(BOM_UTF8) else "utf-8"
    try:
        return conteudo.decode(encoding), encoding
    except UnicodeDecodeError:
        return conteudo.decode("latin-1"), "latin-1"


def _normalizar(cabecalho: str) -> str:
    return "".join(
        c
        for c in unicodedata.normalize("NFKD", cabecalho.strip().lower())
        if not unicodedata.category(c).startswith("M")
    )


def ler_csv_leads(conteudo: bytes, coluna_url: str | None = None) -> PlanilhaLida:
    """Lê as URLs e a prévia da planilha, preservando os cabeçalhos originais."""
    if len(conteudo) > LIMITE_BYTES:
        raise ErroPlanilha([_erro(1, "O CSV excede o limite de 5 MB.")])
    texto, encoding = _decodificar(conteudo)
    # O limite de campo do módulo csv é global; restaure-o após a leitura.
    with _CSV_LOCK:
        limite_anterior = csv.field_size_limit(LIMITE_BYTES)
        try:
            return _ler_csv(texto, encoding, coluna_url)
        finally:
            csv.field_size_limit(limite_anterior)


def _ler_csv(texto: str, encoding: str, coluna_url: str | None) -> PlanilhaLida:
    entrada = StringIO(texto, newline="")
    cabecalho = entrada.readline()
    delimitador = ";" if cabecalho.count(";") > cabecalho.count(",") else ","
    entrada.seek(0)
    leitor = csv.reader(entrada, delimiter=delimitador)
    try:
        colunas = next(leitor, [])
    except csv.Error as exc:
        raise ErroPlanilha(
            [_erro(1, "Não foi possível ler o cabeçalho do CSV.")]
        ) from exc
    normalizadas = [_normalizar(coluna) for coluna in colunas]
    nao_vazias = [c for c in normalizadas if c]
    if len(set(nao_vazias)) != len(nao_vazias):
        raise ErroPlanilha([_erro(1, "Há colunas duplicadas no cabeçalho.")], colunas)
    if not any(normalizadas):
        raise ErroPlanilha([_erro(1, "O CSV está vazio ou sem cabeçalho.")])
    candidatas = COLUNAS_URL if coluna_url is None else (_normalizar(coluna_url),)
    escolhida = next((c for c in candidatas if c in normalizadas), None)
    if escolhida is None:
        raise ErroPlanilha([_erro(1, "Coluna de URL não encontrada.")], colunas)
    indice_url = normalizadas.index(escolhida)

    indice_id = normalizadas.index("id") if "id" in normalizadas else None
    ids_vistos = set()
    erros = []
    itens: list[dict] = []
    previa: list[dict] = []
    ignoradas = total_urls = 0
    for linha in count(2):
        try:
            valores = next(leitor, None)
        except csv.Error as exc:
            raise ErroPlanilha(
                [_erro(linha, "Não foi possível ler a linha do CSV.")], colunas
            ) from exc
        if valores is None:
            break
        if len(previa) < 5:
            previa.append(
                {
                    coluna: valores[i] if i < len(valores) else ""
                    for i, coluna in enumerate(colunas)
                }
            )
        url = valores[indice_url].strip() if indice_url < len(valores) else ""
        if not url:
            ignoradas += 1
            continue
        total_urls += 1
        if total_urls == LIMITE_URLS + 1:
            erros.append(_erro(linha, "O CSV excede o limite de 1000 URLs."))
        if indice_id is None:
            id_lead = str(len(itens) + 1)
        else:
            id_lead = valores[indice_id] if indice_id < len(valores) else ""
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", id_lead):
                erros.append(
                    _erro(
                        linha,
                        "ID inválido: use 1 a 64 letras ASCII, números, hífens ou sublinhados.",
                    )
                )
                continue
            if id_lead in ids_vistos:
                erros.append(_erro(linha, f"ID duplicado: {id_lead}."))
                continue
            ids_vistos.add(id_lead)
        if total_urls <= LIMITE_URLS:
            itens.append({"id": id_lead, "url_bruta": url})
    if not total_urls:
        erros.append(_erro(1, "O CSV não contém nenhuma URL."))
    if erros:
        raise ErroPlanilha(erros, colunas)
    return PlanilhaLida(
        itens,
        colunas[indice_url],
        colunas,
        encoding,
        delimitador,
        ignoradas,
        indice_id is None,
        previa,
    )


_HISTORICO_LOCK = Lock()  # Compartilhado entre instâncias no mesmo processo.


class LoteNaoEncontrado(ErroSift):
    """O lote não consta no histórico."""


class LoteNaoAtivavel(ErroSift):
    """Apenas lotes concluídos podem ser ativados manualmente."""


class HistoricoCorrompido(ErroSift):
    """O índice existente não corresponde ao formato do histórico."""


VERSAO_ESQUEMA_HISTORICO = 1  # historico.json; sem o campo = legado, lido como 1
_ESTADOS = ("na_fila", "rodando", "concluido", "falhou")
_CAMPOS_ATUALIZAVEIS = {"estado", "erro", "terminado_em", "tarefa_id"}


def _agora_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _com_ativo(lote: dict, ativo: str | None) -> dict:
    return {**lote, "ativo": lote["lote_id"] == ativo}


class HistoricoLotes:
    """Índice persistente dos lotes de uma saída."""

    def __init__(self, saida: Path):
        self._saida = saida.resolve()
        self._arquivo = self._saida / "lotes" / "historico.json"
        # O ativo que o último `concluir` desta instância encontrou, lido na mesma escrita.
        self.ativo_encontrado: str | None = None

    def _ler(self) -> dict:
        try:
            dados = json.loads(self._arquivo.read_text(encoding="utf-8"))
            _validar_historico(dados)
            return dados
        except FileNotFoundError:
            return {"ativo": None, "lotes": []}
        except (ValueError, KeyError, RecursionError) as exc:
            raise HistoricoCorrompido(
                f"Histórico de lotes corrompido: {self._arquivo}."
            ) from exc

    def _gravar(self, dados: dict) -> None:
        _validar_historico(dados)
        gravar_json_atomico(
            self._arquivo, dados, versao_esquema=VERSAO_ESQUEMA_HISTORICO
        )

    def ler_arquivo(self) -> dict:
        """O histórico como está no arquivo (`{"ativo": ..., "lotes": [...]}`), validado.

        Arquivo ausente é um histórico vazio; arquivo ilegível ou fora do formato é
        `HistoricoCorrompido`. A importação para o banco (#195) é quem lê por aqui.
        """
        with _HISTORICO_LOCK:
            return self._ler()

    def registrar(
        self, arquivo_original: str, total_urls: int, ignoradas: int, coluna_url: str
    ) -> dict:
        with _HISTORICO_LOCK:
            dados = self._ler()
            agora = datetime.now(UTC)
            ids = {lote["lote_id"] for lote in dados["lotes"]}
            while True:
                lote_id = f"L{agora:%Y%m%d%H%M%S}{uuid4().hex[:4]}"
                pasta = f"lotes/{lote_id}"
                if lote_id not in ids and not (self._saida / pasta).exists():
                    break
            lote = {
                "lote_id": lote_id,
                "arquivo_original": PureWindowsPath(arquivo_original).name,
                "criado_em": agora.isoformat(timespec="seconds"),
                "terminado_em": None,
                "total_urls": total_urls,
                "ignoradas": ignoradas,
                "coluna_url": coluna_url,
                "estado": "na_fila",
                "erro": None,
                "tarefa_id": None,
                "pasta": pasta,
            }
            (self._saida / pasta).mkdir(parents=True)
            dados["lotes"].append(lote)
            try:
                self._gravar(dados)
            except (OSError, ValueError):
                (self._saida / pasta).rmdir()
                raise
            return _com_ativo(lote, dados["ativo"])

    def atualizar(self, lote_id: str, **campos) -> dict:
        with _HISTORICO_LOCK:
            dados = self._ler()
            lote = _exigir_lote(dados, lote_id)
            proibidos = campos.keys() - _CAMPOS_ATUALIZAVEIS
            if proibidos:
                raise ValueError(
                    f"Campos não permitidos: {', '.join(sorted(proibidos))}."
                )
            lote.update(campos)
            self._gravar(dados)
            return _com_ativo(lote, dados["ativo"])

    def concluir(self, lote_id: str) -> dict:
        """Marca o lote `concluido` e o torna o ativo, numa escrita só.

        Idempotente (#148): um lote que já consta `concluido` fica como está, com o `terminado_em` e o
        ponteiro de quem o concluiu primeiro. Duas instâncias podem terminar a mesma execução (adoção
        na subida depois do último item): a que chega depois não tem direito de tomar o ponteiro de
        volta, nem sobre uma ativação manual feita no meio. O ativo que a chamada encontrou, lido na
        mesma escrita, fica em `ativo_encontrado` para quem precisar desfazer a conclusão.
        """
        with _HISTORICO_LOCK:
            dados = self._ler()
            lote = _exigir_lote(dados, lote_id)
            self.ativo_encontrado = dados["ativo"]
            if lote["estado"] != "concluido":
                lote.update(estado="concluido", terminado_em=_agora_iso())
                dados["ativo"] = lote_id
                self._gravar(dados)
            return _com_ativo(lote, dados["ativo"])

    def desfazer_conclusao(self, lote_id: str, ativo_anterior: str | None) -> dict:
        """Volta o lote a `rodando` e, se ele ainda for o ativo, o ponteiro ao que era antes de `concluir`.

        Quem concluiu o lote antes de a execução terminar de fato (#148) desfaz a conclusão quando a
        transição durável falha ou perde para um pedido de outro app. Um ponteiro que outro lote
        já tomou nesse meio-tempo fica como está.
        """
        with _HISTORICO_LOCK:
            dados = self._ler()
            lote = _exigir_lote(dados, lote_id)
            lote.update(estado="rodando", terminado_em=None)
            if dados["ativo"] == lote_id:
                dados["ativo"] = ativo_anterior
            self._gravar(dados)
            return _com_ativo(lote, dados["ativo"])

    def falhar(self, lote_id: str, erro: str) -> dict:
        """Marca o lote `falhou`. Um lote que falhou nunca fica como o ativo."""
        with _HISTORICO_LOCK:
            dados = self._ler()
            lote = _exigir_lote(dados, lote_id)
            lote.update(estado="falhou", terminado_em=_agora_iso(), erro=erro)
            if dados["ativo"] == lote_id:
                dados["ativo"] = None
            self._gravar(dados)
            return _com_ativo(lote, dados["ativo"])

    def ativar(self, lote_id: str) -> dict:
        with _HISTORICO_LOCK:
            dados = self._ler()
            lote = _exigir_lote(dados, lote_id)
            if lote["estado"] != "concluido":
                raise LoteNaoAtivavel(f"O lote {lote_id} ainda não está concluído.")
            dados["ativo"] = lote_id
            self._gravar(dados)
            return _com_ativo(lote, lote_id)

    def listar(self) -> list[dict]:
        with _HISTORICO_LOCK:
            dados = self._ler()
        ordenados = sorted(
            dados["lotes"],
            key=lambda lote: (lote["criado_em"], lote["lote_id"]),
            reverse=True,
        )
        return [_com_ativo(lote, dados["ativo"]) for lote in ordenados]

    def obter(self, lote_id: str) -> dict | None:
        with _HISTORICO_LOCK:
            dados = self._ler()
        lote = _encontrar(dados, lote_id)
        return None if lote is None else _com_ativo(lote, dados["ativo"])

    def ativo(self) -> dict | None:
        with _HISTORICO_LOCK:
            dados = self._ler()
        lote = _encontrar(dados, dados["ativo"])
        return None if lote is None else _com_ativo(lote, dados["ativo"])

    def pasta(self, lote_id: str) -> Path:
        with _HISTORICO_LOCK:
            lote = _exigir_lote(self._ler(), lote_id)
        return self._saida / lote["pasta"]


def _data_utc_segundos(valor) -> bool:
    return (
        isinstance(valor, str)
        and bool(
            re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|\+00:00)",
                valor,
            )
        )
        and datetime.fromisoformat(valor).tzinfo == UTC
    )


def validar_historico(dados) -> None:
    """Confere o formato do histórico (o do arquivo e o que o banco deriva dele); `ValueError` se inválido."""
    _validar_historico(dados)


def _validar_historico(dados) -> None:
    if not isinstance(dados, dict) or not isinstance(dados.get("lotes"), list):
        raise ValueError("Estrutura inválida no histórico de lotes.")
    versao = dados.get("versao_esquema", VERSAO_ESQUEMA_HISTORICO)
    if type(versao) is not int or versao != VERSAO_ESQUEMA_HISTORICO:
        raise ValueError("Versão de esquema do histórico não suportada.")
    ativo = dados["ativo"]
    ids = set()
    for lote in dados["lotes"]:
        if not isinstance(lote, dict):
            raise ValueError("Registro de lote inválido.")
        lote_id = lote["lote_id"]
        if (
            not isinstance(lote_id, str)
            or not re.fullmatch(r"L[0-9]{14}[0-9a-f]{4}", lote_id)
            or lote_id in ids
            or lote["pasta"] != f"lotes/{lote_id}"
        ):
            raise ValueError("Identificador ou pasta de lote inválidos.")
        if (
            not all(
                isinstance(lote[c], str) for c in ("arquivo_original", "coluna_url")
            )
            or not all(
                type(lote[c]) is int and lote[c] >= 0
                for c in ("total_urls", "ignoradas")
            )
            or lote["estado"] not in _ESTADOS
            or not _data_utc_segundos(lote["criado_em"])
            or (
                lote["terminado_em"] is not None
                and not _data_utc_segundos(lote["terminado_em"])
            )
            or not all(
                lote[c] is None or isinstance(lote[c], str)
                for c in ("erro", "tarefa_id")
            )
        ):
            raise ValueError("Metadados de lote inválidos.")
        ids.add(lote_id)
    if ativo is not None and (not isinstance(ativo, str) or ativo not in ids):
        raise ValueError("Lote ativo ausente do histórico.")


def _encontrar(dados: dict, lote_id: str | None) -> dict | None:
    return next((lote for lote in dados["lotes"] if lote["lote_id"] == lote_id), None)


def _exigir_lote(dados: dict, lote_id: str) -> dict:
    lote = _encontrar(dados, lote_id)
    if lote is None:
        raise LoteNaoEncontrado(f"Lote não encontrado: {lote_id}.")
    return lote
