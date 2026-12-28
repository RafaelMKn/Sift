"""Cadastro da RFB como prova: uma linha do catálogo vira ocorrência, Snapshot e Claims (#355).

O catálogo entra por uma leitura injetada (`LerCadastro`); nada aqui o abre. O Snapshot é o JSON
canônico de uma lista fechada de campos, e a data da coleta é o mês da fonte, nunca o da leitura.
Contrato: `docs/engenharia/alvo-e-cadastro.md`.

Só entra linha da RFB: o que vem da consulta avulsa à BrasilAPI não é gravado. Nada aqui escreve
CNPJ, nome ou trecho em log, erro ou `repr`.
"""

import hashlib
import json
import logging
import re
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Final

from raio_x.catalogo import (
    TABELA_ESTABELECIMENTO,
    Estabelecimento,
    VersaoCatalogo,
    fonte_rfb,
)
from raio_x.claims_site.registro import tem_contato
from raio_x.empresas import (
    Alvo,
    ResourceIdentity,
    ServicoEmpresas,
    validar_workspace,
)
from raio_x.erros import (
    ContatoApagado,
    ErroSift,
    ExecucaoInvalida,
    ReferenciaInexistente,
)
from raio_x.evidencias import Dimensao, Natureza, ServicoEvidencias, TipoEvidencia
from raio_x.execucao.eventos import agora_utc
from raio_x.mascara_cpf import mascarar_cpf_no_nome
from raio_x.observabilidade import NOME_LOGGER
from raio_x.observacoes import ServicoObservacoes, Snapshot, SourceOccurrence

__all__ = [
    "CAMPOS",
    "PAGINA_DA_FONTE",
    "POLITICA",
    "CadastroIndisponivel",
    "ClaimDoCadastro",
    "LerCadastro",
    "LinhaDoCadastro",
    "ResultadoDoCadastro",
    "SituacaoDoCadastro",
    "consultar",
    "leitura_do_catalogo",
    "registrar",
]

_LOG = logging.getLogger(f"{NOME_LOGGER}.execucao")

FONTE: Final = "rfb"
POLITICA: Final = "Dados abertos RFB/CNPJ"
# A página do conjunto de dados não muda de um mês para o outro: a evidência nova e a antiga do
# mesmo cadastro têm a mesma origem.
PAGINA_DA_FONTE: Final = (
    "https://dados.gov.br/dados/conjuntos-dados/"
    "cadastro-nacional-da-pessoa-juridica---cnpj"
)
VERSAO_EXTRACAO: Final = "cadastro-1"
CAMPOS: Final = (
    "cnpj",
    "razao_social",
    "situacao_cadastral",
    "cnae_principal",
    "uf",
    "municipio_codigo",
    "municipio_nome",
)
_FONTE_DO_CATALOGO: Final = fonte_rfb("").fonte
_MES: Final = re.compile(r"([0-9]{4})-(0[1-9]|1[0-2])")


class CadastroIndisponivel(ErroSift):
    """A leitura injetada falhou. A mensagem é fixa e não traz a exceção original."""

    def __init__(self) -> None:
        super().__init__("A leitura do cadastro falhou; nada foi gravado.")


@dataclass(frozen=True, slots=True)
class LinhaDoCadastro:
    """A linha de um CNPJ e a versão da fonte. Só a fonte da RFB do catálogo é aceita."""

    estabelecimento: Estabelecimento = field(repr=False)
    fonte: str
    versao_fonte: str = field(repr=False)

    def __post_init__(self) -> None:
        if (
            not isinstance(self.estabelecimento, Estabelecimento)
            or self.fonte != _FONTE_DO_CATALOGO
        ):
            raise ExecucaoInvalida(
                "O cadastro só aceita a linha da RFB que está no catálogo."
            )


LerCadastro = Callable[[str], LinhaDoCadastro | None]


class SituacaoDoCadastro(StrEnum):
    REGISTRADO = "registrado"
    NAO_ENCONTRADO = "nao_encontrado"
    VERSAO_DA_FONTE_INVALIDA = "versao_da_fonte_invalida"
    FONTE_RESTRITA = "fonte_restrita"


@dataclass(frozen=True, slots=True)
class ClaimDoCadastro:
    """Um Claim registrado, só com o campo e os ids: nunca o valor."""

    campo: str
    claim_id: str
    evidence_id: str


@dataclass(frozen=True, slots=True)
class ResultadoDoCadastro:
    situacao: SituacaoDoCadastro
    claims: tuple[ClaimDoCadastro, ...] = ()


def leitura_do_catalogo(catalogo: VersaoCatalogo) -> LerCadastro:
    """A leitura de uma linha por CNPJ sobre uma versão aberta, que quem chama abre e fecha."""
    tabela = catalogo.manifesto["tabelas"][TABELA_ESTABELECIMENTO]

    def ler(cnpj: str) -> LinhaDoCadastro | None:
        achada = catalogo.por_cnpj(cnpj)
        if achada is None:
            return None
        return LinhaDoCadastro(achada, tabela["fonte"], tabela["versao_fonte"])

    return ler


def consultar(ler_cadastro: LerCadastro, cnpj: str) -> LinhaDoCadastro | None:
    """Chama a leitura injetada e confere que a linha é do CNPJ pedido."""
    linha = _ler(ler_cadastro, cnpj)
    if linha is None:
        return None
    if not isinstance(linha, LinhaDoCadastro) or linha.estabelecimento.cnpj != cnpj:
        raise ExecucaoInvalida(
            "A leitura do cadastro não devolveu a linha do CNPJ pedido."
        )
    return linha


def _ler(ler_cadastro: LerCadastro, cnpj: str) -> LinhaDoCadastro | None:
    try:
        return ler_cadastro(cnpj)
    except Exception as erro:  # noqa: BLE001 — a mensagem pode trazer o CNPJ ou a linha.
        tipo = type(erro).__name__
    _LOG.warning("leitura_do_cadastro_falhou", extra={"tipo_erro": tipo})
    # Fora do except para não reter o conteúdo da exceção original.
    raise CadastroIndisponivel


def _json(valor: Mapping[str, str | None]) -> str:
    return json.dumps(valor, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _id(*partes: str) -> str:
    return "cadastro-" + hashlib.sha256(json.dumps(partes).encode()).hexdigest()


def _id_do_registro(
    evidencias: ServicoEvidencias,
    ws: str,
    alvo: Alvo,
    campo: str,
    valor: str,
    partes: tuple[str, ...],
    gravado: Callable[[str], bool],
) -> str:
    """Com telefone ou e-mail no valor, o id é calculado com a chave do alvo (#477).

    O registro sem chave que já existe com o mesmo conteúdo continua valendo, para a repetição
    não criar outro.
    """
    sem_chave = _id(*partes)
    if not tem_contato(campo, (valor,)) or gravado(sem_chave):
        return sem_chave
    return "cadastro-" + evidencias.resumo_com_chave(ws, alvo, partes)


def _data_da_fonte(versao_fonte: object, agora: datetime) -> datetime | None:
    """Primeiro dia do mês da fonte, em UTC; `None` se não é um `AAAA-MM` que já começou."""
    mes = _MES.fullmatch(versao_fonte) if isinstance(versao_fonte, str) else None
    if mes is None or mes[1] == "0000":
        return None
    data = datetime(int(mes[1]), int(mes[2]), 1, tzinfo=UTC)
    return data if data <= agora else None


def _campos(e: Estabelecimento) -> dict[str, str | None]:
    """Os campos da lista fechada. Campo vazio fica `null` no Snapshot e não vira Claim."""
    valores = (
        e.cnpj,
        mascarar_cpf_no_nome(e.nome_empresarial or ""),
        e.situacao_cadastral,
        e.cnae_principal,
        e.uf,
        e.municipio_codigo,
        e.municipio_nome,
    )
    return {
        campo: (valor or "").strip() or None
        for campo, valor in zip(CAMPOS, valores, strict=True)
    }


def _cnpj_da_unidade(empresas: ServicoEmpresas, ws: str, alvo: Alvo) -> str:
    if not isinstance(alvo, Alvo) or alvo.tipo != "establishment":
        raise ExecucaoInvalida("O cadastro só é registrado para uma unidade.")
    unidade = empresas.obter_estabelecimento(ws, alvo.id)
    if unidade is None:
        raise ReferenciaInexistente(
            "A unidade não existe neste Workspace; nada foi gravado."
        )
    if unidade.cnpj_completo is None:
        raise ExecucaoInvalida("O cadastro só é registrado para uma unidade com CNPJ.")
    return unidade.cnpj_completo


@dataclass(frozen=True, slots=True)
class _Origem:
    ws: str
    alvo: Alvo
    recurso: ResourceIdentity
    ocorrencia: SourceOccurrence
    snapshot: Snapshot
    coletado_em: datetime


def _gravar_claim(
    campo: str,
    valor: str,
    origem: _Origem,
    observacoes: ServicoObservacoes,
    evidencias: ServicoEvidencias,
) -> ClaimDoCadastro:
    """Observação, Claim, Evidence e vínculo de um campo. Os ids derivam do conteúdo."""
    ws, alvo, snapshot_id = origem.ws, origem.alvo, origem.snapshot.snapshot_id

    def observado(oid: str) -> bool:
        gravada = observacoes.obter_observacao(ws, oid)
        return gravada is not None and gravada.valor == valor

    def afirmado(cid: str) -> bool:
        gravado = evidencias.obter_claim(ws, cid)
        return gravado is not None and gravado.valor == valor

    partes: tuple[str, ...] = ("observacao", snapshot_id, campo, valor)
    oid = _id_do_registro(evidencias, ws, alvo, campo, valor, partes, observado)
    observacoes.registrar_observacao(
        ws,
        snapshot=origem.snapshot,
        ocorrencia=origem.ocorrencia,
        recurso=origem.recurso,
        campo=campo,
        valor=valor,
        versao_extracao=VERSAO_EXTRACAO,
        lido_em=origem.coletado_em,
        alvo=alvo,
        observation_id=oid,
    )
    partes = ("claim", alvo.tipo, alvo.id, campo, valor)
    claim_id = _id_do_registro(evidencias, ws, alvo, campo, valor, partes, afirmado)
    evidencias.registrar_claim(
        ws,
        alvo=alvo,
        campo=campo,
        valor=valor,
        dimensao=Dimensao.RISCO,
        natureza=Natureza.FATO,
        claim_id=claim_id,
    )
    evidence_id = _id("evidencia", oid)
    evidencias.registrar_evidencia(
        ws,
        snapshot_id=snapshot_id,
        # O par `"campo":"valor"` como está no JSON do Snapshot, sem as chaves de fora.
        trecho=_json({campo: valor})[1:-1],
        url_origem=PAGINA_DA_FONTE,
        tipo=TipoEvidencia.OBSERVADO,
        observation_id=oid,
        evidence_id=evidence_id,
    )
    evidencias.vincular(ws, claim_id, evidence_id)
    return ClaimDoCadastro(campo, claim_id, evidence_id)


def registrar(
    *,
    workspace_id: str,
    alvo: Alvo,
    execucao: str,
    ler_cadastro: LerCadastro,
    empresas: ServicoEmpresas,
    observacoes: ServicoObservacoes,
    evidencias: ServicoEvidencias,
    fonte_restrita: Callable[[str], bool],
    transacao: Callable[[], AbstractContextManager[None]],
    agora: Callable[[], datetime] = agora_utc,
) -> ResultadoDoCadastro:
    """Registra o cadastro da unidade `alvo`. Repetir na mesma execução não duplica.

    `fonte_restrita` é a mesma política dada ao `ServicoEvidencias`; só um `False` explícito libera
    a gravação. A leitura e as conferências vêm antes da transação, que grava tudo ou nada.
    """
    ws = validar_workspace(workspace_id)
    cnpj = _cnpj_da_unidade(empresas, ws, alvo)
    if evidencias.contato_apagado(ws, alvo):
        raise ContatoApagado(
            "O contato deste alvo foi apagado a pedido; nada foi gravado."
        )
    linha = consultar(ler_cadastro, cnpj)
    if linha is None:
        return ResultadoDoCadastro(SituacaoDoCadastro.NAO_ENCONTRADO)
    coletado_em = _data_da_fonte(linha.versao_fonte, agora())
    if coletado_em is None:
        return ResultadoDoCadastro(SituacaoDoCadastro.VERSAO_DA_FONTE_INVALIDA)
    if fonte_restrita(POLITICA) is not False:
        return ResultadoDoCadastro(SituacaoDoCadastro.FONTE_RESTRITA)
    campos = _campos(linha.estabelecimento)
    conteudo = _json({**campos, "versao_fonte": linha.versao_fonte}).encode()
    with transacao():
        recurso = empresas.registrar_recurso(ws, "url_canonica", PAGINA_DA_FONTE)
        ocorrencia = observacoes.registrar_ocorrencia(
            ws,
            recurso.entidade,
            fonte=FONTE,
            referencia_de_origem=f"cnpj-sha256:{hashlib.sha256(cnpj.encode()).hexdigest()}",
            execucao=execucao,
            politica_fonte=POLITICA,
        )
        snapshot = observacoes.registrar_snapshot(
            ws, ocorrencia.entidade, conteudo, capturado_em=coletado_em
        )
        origem = _Origem(
            ws,
            alvo,
            recurso.entidade,
            ocorrencia.entidade,
            snapshot.entidade,
            coletado_em,
        )
        claims = tuple(
            _gravar_claim(campo, valor, origem, observacoes, evidencias)
            for campo, valor in campos.items()
            if valor is not None
        )
    return ResultadoDoCadastro(SituacaoDoCadastro.REGISTRADO, claims)
