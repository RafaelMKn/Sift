"""Leitura da `saida/` do Beta e plano da migração (#104). Só lê: nada aqui escreve em disco.

`inventariar` lê os JSON (histórico de lotes, `resultado.json` de cada origem e portfólio) e recusa,
antes de qualquer efeito, o que o plano manda recusar: versão de esquema desconhecida, arquivo
corrompido, registro sem `id` e `(origem, id)` repetido. `classificar` lê o markdown de um Lead e
decide, com motivo, o que vira entidade e o que fica só no registro legado. O dry-run e a carga
usam as mesmas funções, para que as contagens previstas e as gravadas venham da mesma regra.
"""

import hashlib
import json
import os
import re
import stat
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from raio_x.arquivos import (
    VersaoEsquemaInvalida,
    VersaoEsquemaNaoSuportada,
    ler_json_resultado,
    motivo_versao_recusada,
)
from raio_x.contatos import extrair_contatos
from raio_x.db.sqlite import consultar_lotes_sem_tocar, pasta_do_banco
from raio_x.empresas import IdentidadeInvalida, normalizar_recurso
from raio_x.erros import BancoOcupado, ErroPersistencia, ErroSift
from raio_x.lotes import HistoricoCorrompido, HistoricoLotes
from raio_x.portfolio import (
    VERSAO_ESQUEMA_PORTFOLIO,
    Portfolio,
    PortfolioCorrompido,
    PortfolioVersaoInvalida,
    PortfolioVersaoNaoSuportada,
)
from raio_x.verificacao_evidencia import (
    _textos_pagina,
    trecho_na_pagina,
)  # mesma regra do G22

WORKSPACE_BETA = (
    "beta"  # o Workspace único do Beta (#104); a carga e o histórico em banco usam este
)
TIPO_LOTE = "lote"
TIPO_CONSULTA = "consulta"
TIPO_RAIZ = "raiz"
ORIGEM_RAIZ = "raiz"
TIPOS_DE_EVIDENCE = ("observado", "estimado")  # ADR 0010
_ID_DE_CONSULTA = re.compile(r"[A-Za-z0-9_-]{1,64}")
_ID_DE_LOTE = re.compile(r"L[0-9]{14}[0-9a-f]{4}")  # o de `HistoricoLotes`


class MigracaoRecusada(ErroSift):
    """A migração não começou: a entrada tem um problema que o plano manda recusar. Nada foi alterado."""


@dataclass(frozen=True)
class LoteLido:
    lote_id: str
    registro: str  # o lote como está em historico.json (sem o campo `ativo`, derivado do índice)
    ativo: bool


@dataclass(frozen=True)
class OfertaLida:
    oferta_id: str
    registro: str


@dataclass(frozen=True)
class RegistroDeOrigem:
    tipo_origem: str
    origem: str
    id_legado: str
    lote_id: str | None
    pasta: Path
    registro: dict[str, Any]
    texto: str  # JSON do registro, a cópia fiel
    sha256: str  # do `texto` em UTF-8


@dataclass(frozen=True)
class Inventario:
    lotes: tuple[LoteLido, ...]
    ofertas: tuple[OfertaLida, ...]
    registros: tuple[RegistroDeOrigem, ...]
    pastas_de_lote_fora_do_historico: int
    registros_extras_de_consulta: int


@dataclass(frozen=True)
class LeadPlanejado:
    """O que um registro vira. `conteudo` e as listas só existem quando há Snapshot."""

    origem: RegistroDeOrigem
    dominio_legado: str | None
    arquivo_markdown: str | None
    layout: str | None  # "md" ou "direto", pelo caminho que o registro informa
    markdown_presente: bool  # o arquivo existe na pasta, vire ou não Snapshot
    rodada_id: str | None
    iniciada_em: str | None
    versao_codigo: str | None
    fonte: (
        str | None
    )  # URL da página lida (`coleta.evidencia.fonte`), quando há ocorrência
    recurso: str | None  # domínio canônico, quando há ocorrência
    capturado_em: datetime | None
    conteudo: bytes | None  # os bytes do markdown, quando há Snapshot
    evidencias: tuple[tuple[str, str], ...] = ()  # (tipo, trecho)
    contatos: tuple[tuple[str, str], ...] = ()  # (campo, valor)
    nao_migra: Counter[str] = field(default_factory=Counter)


# ---------------------------------------------------------------------- inventário
def _recusa(mensagem: str) -> MigracaoRecusada:
    return MigracaoRecusada(mensagem)


def _resultado(pasta: Path, nome: str) -> list[Any]:
    arquivo = pasta / "resultado.json"
    if not arquivo.is_file():
        return []
    try:
        return ler_json_resultado(arquivo)
    except (VersaoEsquemaNaoSuportada, VersaoEsquemaInvalida) as erro:
        raise _recusa(f"{nome}: {motivo_versao_recusada(erro)}") from None
    except (ValueError, OSError):
        raise _recusa(f"{nome}: resultado.json ilegível ou inválido.") from None


def _como_registro(
    tipo: str, origem: str, id_legado: str, lote_id: str | None, pasta: Path, bruto: Any
) -> RegistroDeOrigem:
    texto = json.dumps(bruto, ensure_ascii=False)
    return RegistroDeOrigem(
        tipo, origem, id_legado, lote_id, pasta, bruto, texto,
        hashlib.sha256(texto.encode("utf-8")).hexdigest(),
    )  # fmt: skip


def _id_do_registro(bruto: Any, origem: str) -> str:
    if not isinstance(bruto, dict):
        raise _recusa(
            f"{origem}: há um registro de resultado.json que não é um objeto."
        )
    id_ = bruto.get("id")
    if id_ is None or isinstance(id_, bool) or str(id_) == "":
        raise _recusa(f"{origem}: há um registro de resultado.json sem id.")
    return str(id_)


def _registros_da_pasta(
    tipo: str, origem: str, lote_id: str | None, pasta: Path
) -> Iterator[RegistroDeOrigem]:
    for bruto in _resultado(pasta, origem):
        yield _como_registro(
            tipo, origem, _id_do_registro(bruto, origem), lote_id, pasta, bruto
        )


def _ler_lotes(saida: Path) -> list[dict[str, Any]]:
    """Os lotes da origem: o banco, quando é ele a fonte (#195); senão o JSON.

    Com o histórico já importado para o banco, o `lotes/historico.json` é só derivado e pode estar
    atrás dele (a regravação depois do COMMIT é de melhor esforço): ler o arquivo perderia lote
    confirmado. Sem banco, sem as tabelas de lote ou antes da importação, a fonte é o arquivo.
    A leitura do banco não cria nem altera nada na pasta (vale no dry-run).
    """
    try:
        do_banco = consultar_lotes_sem_tocar(pasta_do_banco(saida), WORKSPACE_BETA)
    except BancoOcupado:
        raise _recusa(
            "O banco de lotes estava em uso durante a leitura; nada foi feito. Tente de novo."
        ) from None
    except ErroPersistencia:
        raise _recusa("O banco de lotes (saida/banco) não pôde ser lido.") from None
    if do_banco is not None:
        return do_banco
    try:
        return HistoricoLotes(saida).listar()
    except HistoricoCorrompido:
        raise _recusa(
            "O histórico de lotes (lotes/historico.json) está corrompido."
        ) from None
    except OSError:
        raise _recusa(
            "O histórico de lotes (lotes/historico.json) está ilegível."
        ) from None


def _ler_ofertas(saida: Path) -> list[dict[str, Any]]:
    """Lê `workspace/portfolio.json` sem instanciar o portfólio no caminho normal: o construtor
    grava o portfólio-semente quando o arquivo falta, e o dry-run não pode criar arquivo."""
    arquivo = saida / "workspace" / "portfolio.json"
    if not arquivo.is_file():
        return []
    leitor = object.__new__(
        Portfolio
    )  # só a leitura validada, sem o efeito do construtor
    leitor._arquivo = arquivo
    try:
        return leitor._ler()
    except (PortfolioVersaoNaoSuportada, PortfolioVersaoInvalida) as erro:
        motivo = motivo_versao_recusada(
            erro, nome=arquivo.name, suportada=VERSAO_ESQUEMA_PORTFOLIO
        )  # nunca repete a versão declarada no arquivo (#68)
        raise _recusa(motivo) from None
    except PortfolioCorrompido:  # a mensagem dele cita o caminho: não a repita
        raise _recusa("workspace/portfolio.json corrompido.") from None
    except OSError:
        raise _recusa("workspace/portfolio.json ilegível.") from None


def _recusar_repetidos(registros: list[RegistroDeOrigem]) -> None:
    vistos: set[tuple[str, str]] = set()
    repetidos: list[tuple[str, str]] = []
    for r in registros:
        chave = (r.origem, r.id_legado)
        if chave in vistos and chave not in repetidos:
            repetidos.append(chave)
        vistos.add(chave)
    if repetidos:
        amostra = ", ".join(f"({o}, {i!r})" for o, i in repetidos[:5])
        raise _recusa(
            f"{len(repetidos)} par(es) (origem, id) repetido(s) na saida: {amostra}. "
            "Corrija o resultado.json antes de migrar."
        )


def _conferir_confinamento(saida: Path) -> None:
    """Recusa link simbólico e arquivo especial em qualquer ponto de `saida`, antes de ler algo.

    É a política do backup (`raio_x.db`): um link na árvore, inclusive num diretório intermediário,
    levaria a leitura para fora da pasta. Vale para o dry-run também, que só lê.
    """
    for atual, subpastas, nomes in os.walk(saida):  # não segue link
        base = Path(atual)
        for nome in sorted([*subpastas, *nomes]):
            modo = (base / nome).lstat().st_mode
            if not (stat.S_ISDIR(modo) or stat.S_ISREG(modo)):
                rel = (base / nome).relative_to(saida).as_posix()
                raise _recusa(
                    f"{rel}: link simbólico ou arquivo especial não é suportado na saída."
                )


def inventariar(saida: Path | str) -> Inventario:
    """Lê os JSON de `saida` e devolve o que existe, ou recusa com o motivo (nada é escrito)."""
    saida = Path(saida)
    if not saida.is_dir():
        raise _recusa("A pasta de saída informada não existe ou não é uma pasta.")
    saida = saida.resolve()
    _conferir_confinamento(saida)
    lidos = _ler_lotes(saida)
    if not all(
        isinstance(lote.get("lote_id"), str) and _ID_DE_LOTE.fullmatch(lote["lote_id"])
        for lote in lidos
    ):  # o id vira caminho (`lotes/<id>`): confira o formato antes de usá-lo
        raise _recusa(
            "O histórico de lotes (lotes/historico.json) tem um identificador de lote fora do formato."
        )
    lotes = tuple(
        LoteLido(
            lote["lote_id"],
            json.dumps(
                {k: v for k, v in lote.items() if k != "ativo"}, ensure_ascii=False
            ),
            bool(lote["ativo"]),
        )
        for lote in sorted(lidos, key=lambda x: x["lote_id"])
    )
    registros: list[RegistroDeOrigem] = []
    for lote in lotes:
        registros.extend(
            _registros_da_pasta(
                TIPO_LOTE, lote.lote_id, lote.lote_id, saida / "lotes" / lote.lote_id
            )
        )
    extras = 0
    consultas = saida / "consultas"
    if consultas.is_dir():
        for pasta in sorted(p for p in consultas.iterdir() if p.is_dir()):
            if not _ID_DE_CONSULTA.fullmatch(pasta.name):
                continue
            da_consulta = list(
                _registros_da_pasta(TIPO_CONSULTA, pasta.name, None, pasta)
            )
            if (
                da_consulta
            ):  # a rota serve só o primeiro registro da consulta (`_achar`)
                registros.append(
                    _como_registro(
                        TIPO_CONSULTA,
                        pasta.name,
                        pasta.name,
                        None,
                        pasta,
                        da_consulta[0].registro,
                    )
                )
                extras += len(da_consulta) - 1
    registros.extend(_registros_da_pasta(TIPO_RAIZ, ORIGEM_RAIZ, None, saida))
    _recusar_repetidos(registros)
    ofertas = tuple(
        OfertaLida(o["id"], json.dumps(o, ensure_ascii=False))
        for o in _ler_ofertas(saida)
    )
    return Inventario(
        lotes,
        ofertas,
        tuple(registros),
        _pastas_fora_do_historico(saida, lotes),
        extras,
    )


def _pastas_fora_do_historico(saida: Path, lotes: tuple[LoteLido, ...]) -> int:
    pasta = saida / "lotes"
    if not pasta.is_dir():
        return 0
    conhecidos = {lote.lote_id for lote in lotes}
    return sum(1 for p in pasta.iterdir() if p.is_dir() and p.name not in conhecidos)


# ---------------------------------------------------------------------- classificação
def _dominio_da_rota(url: str | None) -> str | None:
    """Mesma regra de `web.dados._dominio`: o host em minúsculas, sem `www.`."""
    if not url:
        return None
    try:
        partes = urlparse(url if "://" in url else f"https://{url}")
        _ = partes.port  # A leitura do host por si só não valida a porta.
        host = (partes.hostname or "").lower()
    except ValueError:
        return None
    return host.removeprefix("www.") or None


def _dict(valor: Any) -> dict[str, Any]:
    return valor if isinstance(valor, dict) else {}


def _coleta_de(registro: dict[str, Any]) -> dict[str, Any]:
    coleta = registro.get("coleta")
    return coleta if isinstance(coleta, dict) else registro


def _dominio_legado(registro: dict[str, Any]) -> str | None:
    coleta = _coleta_de(registro)
    ev = _dict(coleta.get("evidencia"))
    tentativas = coleta.get("tentativas") or []
    url_final = ev.get("fonte") or (
        tentativas[0].get("url_final")
        if tentativas and isinstance(tentativas[0], dict)
        else None
    )
    return _dominio_da_rota(
        url_final or coleta.get("url_limpa") or coleta.get("url_bruta")
    )


def _texto(valor: Any) -> str | None:
    return valor if isinstance(valor, str) and valor.strip() else None


def _rodada(registro: dict[str, Any]) -> dict[str, Any]:
    rodada = registro.get("rodada") or _coleta_de(registro).get("rodada")
    return rodada if isinstance(rodada, dict) else {}


def rodada_do_registro(registro: dict[str, Any]) -> str | None:
    """O `rodada_id` do registro, ou None (coleta direta, sem carimbo de rodada)."""
    return _texto(_rodada(registro).get("rodada_id"))


def _ler_markdown(pasta: Path, arquivo: str) -> tuple[bytes | None, str | None]:
    """(bytes, None) ou (None, motivo). O caminho vem do JSON: precisa ficar dentro da pasta."""
    try:
        base = pasta.resolve()
        alvo = (pasta / arquivo).resolve()
    except (OSError, ValueError):
        return None, "markdown_fora_da_pasta"
    if not alvo.is_relative_to(base):
        return None, "markdown_fora_da_pasta"
    try:
        conteudo = alvo.read_bytes() if alvo.is_file() else None
    except OSError:
        conteudo = None
    if conteudo is None:
        return None, "markdown_ausente"
    return (conteudo, None) if conteudo else (None, "markdown_vazio")


def _capturado_em(coleta: dict[str, Any]) -> datetime | None:
    texto = _texto(coleta.get("coletado_em"))
    try:
        data = datetime.fromisoformat(texto) if texto else None
    except ValueError:
        return None
    return data if data is not None and data.tzinfo is not None else None


def _evidencias_do_registro(registro: dict[str, Any]) -> list[tuple[Any, Any]]:
    """(tipo, trecho) de `verificacao.dimensoes[].evidencias[]`, sem repetir o par entre dimensões."""
    ver = _dict(registro.get("verificacao"))
    lib = _dict(registro.get("liberacao"))
    dimensoes = ver.get("dimensoes") or lib.get("dimensoes") or {}
    itens: list[tuple[Any, Any]] = []
    for av in dimensoes.values() if isinstance(dimensoes, dict) else []:
        for e in (av.get("evidencias") if isinstance(av, dict) else None) or []:
            if isinstance(e, dict):
                par = (e.get("tipo"), e.get("trecho"))
                if par not in itens:
                    itens.append(par)
    return itens


def _contatos_do_registro(
    registro: dict[str, Any], conteudo: bytes | None
) -> list[tuple[str, str]]:
    contatos = registro.get("contatos")
    if contatos is None and conteudo is not None:  # como `web.dados._contatos`
        contatos = extrair_contatos(conteudo.decode("utf-8", errors="replace"))
    if not isinstance(contatos, dict):
        return []
    achados: list[tuple[str, str]] = []
    for campo, lista, chave in (
        ("telefone", contatos.get("telefones"), "numero"),
        ("email", contatos.get("emails"), "email"),
    ):
        for item in lista if isinstance(lista, list) else []:
            valor = _texto(item.get(chave)) if isinstance(item, dict) else None
            if valor and (campo, valor) not in achados:
                achados.append((campo, valor))
    return achados


def _recurso_da_fonte(fonte: str | None, nao_migra: Counter[str]) -> str | None:
    """O domínio canônico da fonte, ou None (com o motivo contado) quando não há ocorrência."""
    if fonte is None:
        nao_migra["sem_ocorrencia_sem_fonte"] += 1
        return None
    try:
        host = _dominio_da_rota(fonte)
        recurso = normalizar_recurso("dominio", host) if host else None
    except IdentidadeInvalida:
        recurso = None
    if recurso is None:
        nao_migra["sem_ocorrencia_dominio_invalido"] += 1
    return recurso


def _layout_do_arquivo(arquivo: str | None) -> str | None:
    """`md` para `md/<id>.md` e `direto` para `NNN.md` ao lado do resultado; None sem arquivo."""
    if arquivo is None:
        return None
    return "md" if arquivo.startswith("md/") else "direto"


def _markdown_do_snapshot(
    conteudo: bytes | None,
    motivo: str | None,
    capturado: datetime | None,
    arquivo: str | None,
    nao_migra: Counter[str],
) -> bytes | None:
    """Os bytes do markdown que vira Snapshot, ou None com o motivo contado."""
    if arquivo is None:
        nao_migra["sem_snapshot_sem_markdown"] += 1
        return None
    if conteudo is None:
        nao_migra[f"sem_snapshot_{motivo}"] += 1
        return None
    if capturado is None:
        nao_migra["sem_snapshot_sem_data_de_captura"] += 1
        return None
    return conteudo


def _evidencias_aceitas(
    registro: dict[str, Any], conteudo: bytes | None, nao_migra: Counter[str]
) -> list[tuple[str, str]]:
    """Evidence que atende às regras (Snapshot, tipo da ADR, trecho literal); conta as demais."""
    texto_pagina = (
        _textos_pagina(conteudo.decode("utf-8", errors="replace")) if conteudo else None
    )
    aceitas: list[tuple[str, str]] = []
    for tipo, trecho in _evidencias_do_registro(registro):
        if tipo not in TIPOS_DE_EVIDENCE or _texto(trecho) is None:
            nao_migra["evidencia_tipo_invalido"] += 1
        elif texto_pagina is None:
            nao_migra["evidencia_sem_snapshot"] += 1
        elif not trecho_na_pagina(trecho, texto_pagina):
            nao_migra["evidencia_fora_do_markdown"] += 1
        else:
            aceitas.append((tipo, trecho))
    return aceitas


def classificar(origem: RegistroDeOrigem) -> LeadPlanejado:
    """Decide o que o registro vira e conta, por motivo, o que não migra para entidade."""
    registro = origem.registro
    coleta = _coleta_de(registro)
    nao_migra: Counter[str] = Counter()
    evidencia = _dict(coleta.get("evidencia"))
    arquivo = _texto(evidencia.get("arquivo"))
    fonte = _texto(evidencia.get("fonte"))
    rodada = _rodada(registro)
    capturado = _capturado_em(coleta)

    # O inventário de markdown é do arquivo no disco, não do Snapshot: presença e layout valem
    # mesmo quando o registro não tem fonte válida ou data de captura.
    lido, motivo_leitura = (
        _ler_markdown(origem.pasta, arquivo) if arquivo else (None, None)
    )
    presente = arquivo is not None and motivo_leitura in (None, "markdown_vazio")
    recurso = _recurso_da_fonte(fonte, nao_migra)
    conteudo = (
        _markdown_do_snapshot(lido, motivo_leitura, capturado, arquivo, nao_migra)
        if recurso is not None
        else None
    )
    tem_snapshot = conteudo is not None and capturado is not None

    evidencias = _evidencias_aceitas(registro, conteudo, nao_migra)
    contatos = _contatos_do_registro(registro, conteudo)
    if not tem_snapshot:
        nao_migra["contato_sem_snapshot"] += len(contatos)
        contatos = []
    return LeadPlanejado(
        origem=origem,
        dominio_legado=_dominio_legado(registro),
        arquivo_markdown=arquivo,
        layout=_layout_do_arquivo(arquivo),
        markdown_presente=presente,
        rodada_id=_texto(rodada.get("rodada_id")),
        iniciada_em=_texto(rodada.get("iniciada_em")),
        versao_codigo=_texto(rodada.get("versao_codigo")),
        fonte=fonte if recurso is not None else None,
        recurso=recurso,
        capturado_em=capturado if tem_snapshot else None,
        conteudo=conteudo,
        evidencias=tuple(evidencias),
        contatos=tuple(contatos),
        nao_migra=+nao_migra,
    )
