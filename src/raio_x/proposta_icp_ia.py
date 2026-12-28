"""Proposta de critérios de ICP pela IA sobre o histórico contado por regra (#443).

Os candidatos, as contagens e as empresas vêm da regra. A IA só devolve o identificador do
candidato, o papel e uma justificativa curta, no desenho de `raio_x.proposicao_ia`:

- os valores que entram num critério têm formato fechado, e contato só entra como `presente`;
  alvo, Workspace, oferta e dados de identificação da empresa não vão ao contexto;
- qualquer defeito na resposta recusa a proposta inteira, com um código e sem o conteúdo;
- quem chama informa o limite de tokens, o de tentativas e o prazo;
- nada aqui grava nem ativa um ICP.

A leitura do critério é injetada (`atendido`), porque `raio_x.execucao` fica fora do alcance.
Contrato: `docs/engenharia/icp-historico.md`. No servidor, a IA é só simulada nos testes.
"""

import json
import logging
import re
import time
import unicodedata
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from raio_x.icp_historico import (
    Amostra,
    Atendido,
    Avaliacao,
    Contagem,
    Historico,
    Observados,
    avaliar_criterios,
    validar_observados,
    validar_recorte,
    validar_versao,
)

# O filtro de texto e os limites de chamada são os mesmos da proposta de oportunidade (#314).
from raio_x.proposicao_ia import (
    MARGEM_DO_PROVEDOR,
    PROVEDORES_COM_TETO,
    TETO_DE_SAIDA,
    inteiro_positivo,
    prazo_valido,
    texto_aceito,
)
from raio_x.provedores_ia import executar_estruturado
from raio_x.verificacao_evidencia import TIPOS_NEGOCIO

PROMPT_SISTEMA = (Path(__file__).parent / "prompts" / "proposta_icp.md").read_text(
    encoding="utf-8"
)
TAG_ABRE, TAG_FECHA = "<candidatos_do_icp>", "</candidatos_do_icp>"
MAXIMO_DE_CANDIDATOS = 40
MAXIMO_DA_JUSTIFICATIVA = 300

# Só estes formatos de valor viram texto de critério. O que não casa continua contado como
# valor observado, mas não é escrito num candidato e por isso não chega ao prompt.
_FORMATOS = {
    "uf": re.compile(r"[A-Z]{2}"),
    "municipio_codigo": re.compile(r"[0-9]{4}|[0-9]{7}"),
    "cnae_principal": re.compile(r"[0-9]{7}"),
    "tipo_negocio": re.compile("|".join(TIPOS_NEGOCIO)),
}
# Contato e perfil identificam a empresa: o valor nunca é escrito.
_SO_PRESENTE = ("telefone", "email", "perfil_social")
_DIVISAO_CNAE = 2

_LOG = logging.getLogger("sift.proposta_icp_ia")

type Executor = Callable[..., object]

_FECHADO = ConfigDict(extra="forbid", strict=True, revalidate_instances="always")


class Papel(StrEnum):
    OBRIGATORIO = "obrigatorio"
    IMPEDITIVO = "impeditivo"
    OPCIONAL = "opcional"


class Escolha(BaseModel):
    model_config = _FECHADO

    candidato: Annotated[str, Field(min_length=1, max_length=8)]
    papel: Literal["obrigatorio", "impeditivo", "opcional"]
    justificativa: Annotated[
        str, Field(min_length=1, max_length=MAXIMO_DA_JUSTIFICATIVA)
    ]


class RespostaDaPropostaICP(BaseModel):
    """Esquema fechado: não há campo de contagem nem de empresa."""

    model_config = _FECHADO

    criterios: Annotated[list[Escolha], Field(max_length=MAXIMO_DE_CANDIDATOS)]


class CodigoDaPropostaICP(StrEnum):
    PROPOSTA = "proposta"
    SEM_CANDIDATO = "sem_candidato"
    AMOSTRA_INSUFICIENTE = "amostra_insuficiente"
    SEM_PROPOSTA = "sem_proposta"
    PROVEDOR_SEM_TETO = "provedor_sem_teto"
    LIMITE_DE_TOKENS = "limite_de_tokens"
    PRAZO_ESGOTADO = "prazo_esgotado"
    FALHA_DO_PROVEDOR = "falha_do_provedor"
    RESPOSTA_INVALIDA = "resposta_invalida"
    CANDIDATO_DESCONHECIDO = "candidato_desconhecido"
    CANDIDATO_REPETIDO = "candidato_repetido"
    PAPEL_NAO_PERMITIDO = "papel_nao_permitido"
    JUSTIFICATIVA_RECUSADA = "justificativa_recusada"
    CAMPO_REPETIDO = "campo_repetido"
    NENHUM_GANHO_PASSA = "nenhum_ganho_passa"


@dataclass(frozen=True, slots=True)
class CriterioProposto:
    """Um critério com as contagens da regra. Com pouca amostra, sai sem papel."""

    avaliacao: Avaliacao
    papel: Papel | None = None
    justificativa: str | None = field(default=None, repr=False)

    @property
    def criterio(self) -> str:
        return self.avaliacao.criterio

    @property
    def aviso(self) -> Literal["insuficiente"] | None:
        return self.avaliacao.aviso

    @property
    def ganhos(self) -> Contagem:
        return self.avaliacao.ganhos

    @property
    def perdidos(self) -> Contagem:
        return self.avaliacao.perdidos


@dataclass(frozen=True, slots=True)
class PropostaICP:
    """Proposta em memória. Não tem estado de ativação."""

    workspace_id: str = field(repr=False)
    oferta: str | None = field(repr=False)
    ganhos: int
    perdidos: int
    criterios: tuple[CriterioProposto, ...]


@dataclass(frozen=True, slots=True)
class ResultadoDaPropostaICP:
    """`proposta` só existe com o código `proposta`; `contagens` não depende da IA.

    `candidatos_omitidos` são os que passaram do limite. `tokens_reservados` soma o máximo que
    cada tentativa feita podia gastar; não é consumo medido.
    """

    codigo: CodigoDaPropostaICP
    contagens: Amostra | None = None
    proposta: PropostaICP | None = None
    candidatos_omitidos: int = 0
    tentativas: int = 0
    tokens_reservados: int = 0


def _textos_do_valor(campo: str, valor: str) -> tuple[str, ...]:
    formato = _FORMATOS.get(campo)
    if formato is None or formato.fullmatch(valor) is None:
        return ()
    textos: tuple[str, ...] = (f"{campo}:um_de:{valor}",)
    if campo == "cnae_principal":
        textos += (f"{campo}:comeca_com:{valor[:_DIVISAO_CNAE]}",)
    return textos


def _textos_dos_campos(campos: Mapping[str, Collection[str]]) -> set[str]:
    textos = {f"{campo}:presente" for campo in _SO_PRESENTE if campos.get(campo)}
    for campo, valores in campos.items():
        for valor in valores:
            textos.update(_textos_do_valor(campo, valor))
    return textos


def _ordem(avaliacao: Avaliacao) -> tuple[bool, int, str]:
    """Com amostra antes, depois os mais observados e por fim o texto."""
    apoio = avaliacao.ganhos.presentes + avaliacao.perdidos.presentes
    return (avaliacao.aviso is not None, -apoio, avaliacao.criterio)


def avaliar_observados(
    historico: Historico,
    observados: Observados,
    atendido: Atendido,
    criterios: tuple[str, ...],
    oferta: str | None,
    minimo_amostra: int,
) -> Amostra:
    """Conta os critérios dados sobre os valores observados nas empresas da oferta."""
    alvos = {r.alvo for r in historico.registros if r.oferta == oferta}
    atributos = {
        alvo: {
            texto: atendido(texto, observados.get(alvo, {}).get(_campo(texto), ()))
            for texto in criterios
        }
        for alvo in alvos
    }
    return avaliar_criterios(
        historico,
        atributos,
        criterios,
        workspace_id=historico.workspace_id,
        minimo_amostra=minimo_amostra,
        oferta=oferta,
    )


@dataclass(frozen=True, slots=True)
class CandidatosDoICP:
    """`contagens` é `None` quando nenhum valor observado vira critério."""

    contagens: Amostra | None = None
    candidatos_omitidos: int = 0


def contar_candidatos(
    historico: Historico,
    observados: Observados,
    *,
    atendido: Atendido,
    oferta: str | None,
    workspace_id: str,
    minimo_amostra: int,
) -> CandidatosDoICP:
    """Candidatos e contagens só por regra, sem provedor, até o limite de candidatos.

    Só entram valores observados nas empresas da oferta. Entrada fora do contrato levanta
    `ErroHistorico`.
    """
    validar_recorte(historico, oferta, workspace_id, minimo_amostra)
    validar_observados(observados)
    textos: set[str] = set()
    for registro in historico.registros:
        if registro.oferta == oferta:
            textos |= _textos_dos_campos(observados.get(registro.alvo, {}))
    if not textos:
        return CandidatosDoICP()
    amostra = avaliar_observados(
        historico,
        observados,
        atendido,
        tuple(sorted(textos)),
        oferta,
        minimo_amostra,
    )
    ordenados = sorted(amostra.criterios, key=_ordem)
    omitidos = max(len(ordenados) - MAXIMO_DE_CANDIDATOS, 0)
    cortada = replace(amostra, criterios=tuple(ordenados[:MAXIMO_DE_CANDIDATOS]))
    return CandidatosDoICP(cortada, omitidos)


def _campo(texto: str) -> str:
    return texto.partition(":")[0]


def _papeis_permitidos(avaliacao: Avaliacao) -> tuple[Papel, ...]:
    papeis = []
    # A estratégia não aceita `tipo_negocio` obrigatório (`tipo_negocio_obrigatorio`).
    sem_obrigatorio = _campo(avaliacao.criterio) == "tipo_negocio"
    if avaliacao.pode_ser_obrigatorio and not sem_obrigatorio:
        papeis.append(Papel.OBRIGATORIO)
    if avaliacao.pode_ser_impeditivo:
        papeis.append(Papel.IMPEDITIVO)
    return (*papeis, Papel.OPCIONAL)


def _contagem(contagem: Contagem) -> dict[str, int]:
    return {
        "presentes": contagem.presentes,
        "ausentes": contagem.ausentes,
        "desconhecidos": contagem.desconhecidos,
    }


def mensagem(amostra: Amostra, ids: Mapping[str, Avaliacao]) -> str:
    """Mensagem do usuário: um bloco JSON delimitado, só com critérios e contagens."""
    dados = {
        "ganhos": amostra.ganhos,
        "perdidos": amostra.perdidos,
        "candidatos": [
            {
                "id": identificador,
                "criterio": a.criterio,
                "ganhos": _contagem(a.ganhos),
                "perdidos": _contagem(a.perdidos),
                "papeis_permitidos": [p.value for p in _papeis_permitidos(a)],
            }
            for identificador, a in ids.items()
        ],
    }
    # Os formatos de `_FORMATOS` não admitem `<` nem `>`: o bloco não pode ser fechado cedo.
    corpo = json.dumps(dados, ensure_ascii=False, indent=2)
    return f"Candidatos do ICP, contados por regra:\n{TAG_ABRE}\n{corpo}\n{TAG_FECHA}"


def reserva_por_tentativa(usuario: str) -> int:
    """Máximo de tokens de uma tentativa: um por byte do texto e do esquema, folga e teto de saída."""
    esquema = json.dumps(RespostaDaPropostaICP.model_json_schema(), ensure_ascii=False)
    enviado = len((PROMPT_SISTEMA + usuario + esquema).encode("utf-8"))
    return enviado + MARGEM_DO_PROVEDOR + TETO_DE_SAIDA


def _justificativa_aceita(texto: str) -> bool:
    """Texto simples e sem número: a contagem é só a da regra."""
    return texto_aceito(texto) and not any(
        unicodedata.category(c).startswith("N") for c in texto
    )


def _validada(resposta: object) -> RespostaDaPropostaICP | None:
    if not isinstance(resposta, RespostaDaPropostaICP):
        return None
    try:
        return RespostaDaPropostaICP.model_validate(resposta)
    except ValidationError:
        return None


def _recusa(
    escolhas: list[Escolha], ids: Mapping[str, Avaliacao]
) -> CodigoDaPropostaICP | None:
    citados = [e.candidato for e in escolhas]
    if any(c not in ids for c in citados):
        return CodigoDaPropostaICP.CANDIDATO_DESCONHECIDO
    if len(set(citados)) != len(citados):
        return CodigoDaPropostaICP.CANDIDATO_REPETIDO
    if any(
        Papel(e.papel) not in _papeis_permitidos(ids[e.candidato]) for e in escolhas
    ):
        return CodigoDaPropostaICP.PAPEL_NAO_PERMITIDO
    if not all(_justificativa_aceita(e.justificativa) for e in escolhas):
        return CodigoDaPropostaICP.JUSTIFICATIVA_RECUSADA
    return None


type Recontar = Callable[[str], Avaliacao]
type PassaGanho = Callable[[list[CriterioProposto]], bool]


@dataclass(frozen=True, slots=True)
class _Regras:
    """O que a leitura da resposta pergunta ao histórico."""

    recontar: Recontar
    passa_ganho: PassaGanho


def _uniao(campo: str, criterios: list[str], recontar: Recontar) -> Avaliacao | None:
    """Os `um_de` de um campo num só obrigatório, contado de novo; `None` se não puder."""
    partes = [c.split(":", 2) for c in criterios]
    if any(operador != "um_de" for _, operador, *_ in partes):
        return None
    valores = sorted({v for *_, lista in partes for v in lista.split(",")})
    avaliacao = recontar(f"{campo}:um_de:{','.join(valores)}")
    if Papel.OBRIGATORIO not in _papeis_permitidos(avaliacao):
        return None
    return avaliacao


def _unir_obrigatorios(
    escolhidos: list[CriterioProposto], recontar: Recontar
) -> list[CriterioProposto] | None:
    """Um obrigatório por campo, com a justificativa do primeiro; `None` recusa a resposta."""
    campos: dict[str, list[CriterioProposto]] = {}
    for escolhido in escolhidos:
        if escolhido.papel is Papel.OBRIGATORIO:
            campos.setdefault(_campo(escolhido.criterio), []).append(escolhido)
    unidos = [c for c in escolhidos if c.papel is not Papel.OBRIGATORIO]
    for campo, repetidos in campos.items():
        primeiro = repetidos[0]
        if len(repetidos) > 1:
            avaliacao = _uniao(campo, [c.criterio for c in repetidos], recontar)
            if avaliacao is None:
                return None
            primeiro = replace(primeiro, avaliacao=avaliacao)
        unidos.append(primeiro)
    return unidos


def _interpretar(
    bruta: object,
    ids: Mapping[str, Avaliacao],
    amostra: Amostra,
    regras: _Regras,
) -> tuple[CodigoDaPropostaICP, PropostaICP | None]:
    resposta = _validada(bruta)
    if resposta is None:
        return CodigoDaPropostaICP.RESPOSTA_INVALIDA, None
    if not resposta.criterios:
        return CodigoDaPropostaICP.SEM_PROPOSTA, None
    codigo = _recusa(resposta.criterios, ids)
    if codigo is not None:
        return codigo, None
    unidos = _unir_obrigatorios(
        [
            CriterioProposto(ids[e.candidato], Papel(e.papel), e.justificativa)
            for e in resposta.criterios
        ],
        regras.recontar,
    )
    if unidos is None:
        return CodigoDaPropostaICP.CAMPO_REPETIDO, None
    if not regras.passa_ganho(unidos):
        return CodigoDaPropostaICP.NENHUM_GANHO_PASSA, None
    escolhidos = tuple(sorted(unidos, key=lambda c: _ordem(c.avaliacao)))
    insuficientes = tuple(
        CriterioProposto(a) for a in amostra.criterios if a.aviso is not None
    )
    proposta = PropostaICP(
        amostra.workspace_id,
        amostra.oferta,
        amostra.ganhos,
        amostra.perdidos,
        escolhidos + insuficientes,
    )
    return CodigoDaPropostaICP.PROPOSTA, proposta


@dataclass(frozen=True, slots=True)
class _Consulta:
    provedor: str
    modelo: str | None
    host: str | None
    executar: Executor
    relogio: Callable[[], float]
    limite: int
    tentativas: int
    prazo: float


def _consultar(
    consulta: _Consulta,
    ids: Mapping[str, Avaliacao],
    amostra: Amostra,
    regras: _Regras,
) -> ResultadoDaPropostaICP:
    """Tenta até o limite; limite de tokens e prazo valem para a soma das tentativas."""
    usuario = mensagem(amostra, ids)
    reserva = reserva_por_tentativa(usuario)
    codigo = CodigoDaPropostaICP.LIMITE_DE_TOKENS
    proposta = None
    feitas = reservados = 0
    inicio = consulta.relogio()
    while feitas < consulta.tentativas and reservados + reserva <= consulta.limite:
        restante = consulta.prazo - (consulta.relogio() - inicio)
        if restante <= 0:
            codigo = CodigoDaPropostaICP.PRAZO_ESGOTADO
            break
        feitas += 1
        reservados += reserva
        try:
            resposta = consulta.executar(
                PROMPT_SISTEMA,
                usuario,
                RespostaDaPropostaICP,
                consulta.modelo,
                provedor=consulta.provedor,
                host=consulta.host,
                tentativas=1,
                timeout=restante,
            )
        except Exception:  # noqa: BLE001 — falha fechado: fora do esquema, recusa, tempo ou rede.
            codigo, proposta = CodigoDaPropostaICP.FALHA_DO_PROVEDOR, None
        else:
            codigo, proposta = _interpretar(resposta, ids, amostra, regras)
        if consulta.relogio() - inicio > consulta.prazo:
            codigo, proposta = CodigoDaPropostaICP.PRAZO_ESGOTADO, None
            break
        if codigo in (CodigoDaPropostaICP.PROPOSTA, CodigoDaPropostaICP.SEM_PROPOSTA):
            break
    return ResultadoDaPropostaICP(
        codigo, proposta=proposta, tentativas=feitas, tokens_reservados=reservados
    )


def _encerrar(
    resultado: ResultadoDaPropostaICP, amostra: Amostra | None, omitidos: int
) -> ResultadoDaPropostaICP:
    # Só o código e as tentativas vão ao log: nem critérios, nem justificativa, nem a falha.
    if resultado.codigo is not CodigoDaPropostaICP.PROPOSTA:
        _LOG.warning(
            "proposta_icp_sem_proposta",
            extra={
                "motivo": resultado.codigo.value,
                "tentativas": resultado.tentativas,
            },
        )
    return replace(resultado, contagens=amostra, candidatos_omitidos=omitidos)


def propor_icp(
    historico: Historico,
    observados: Observados,
    *,
    atendido: Atendido,
    oferta: str | None,
    workspace_id: str,
    minimo_amostra: int,
    limite_de_tokens: int,
    tentativas: int,
    prazo: float,
    provedor: str = "anthropic",
    modelo: str | None = None,
    host: str | None = "127.0.0.1",
    executar: Executor = executar_estruturado,
    relogio: Callable[[], float] = time.monotonic,
) -> ResultadoDaPropostaICP:
    """Propõe os critérios de uma oferta do histórico; `None` são as linhas sem oferta.

    - `observados`: valores por `Alvo` e campo; campo fora da lista do ICP não vira candidato.
    - `atendido(criterio, valores)` responde `True`, `False` ou `None` (desconhecido).
    - `limite_de_tokens`, `tentativas`, `prazo` e `executar` valem como em
      `raio_x.proposicao_ia.propor`.

    Entrada fora do contrato levanta `ErroHistorico` ou `ValueError`, antes de qualquer chamada.
    """
    consulta = _Consulta(
        provedor,
        modelo,
        host,
        executar,
        relogio,
        inteiro_positivo(limite_de_tokens, "limite_de_tokens"),
        inteiro_positivo(tentativas, "tentativas"),
        prazo_valido(prazo),
    )
    candidatos = contar_candidatos(
        historico,
        observados,
        atendido=atendido,
        oferta=oferta,
        workspace_id=workspace_id,
        minimo_amostra=minimo_amostra,
    )
    amostra, omitidos = candidatos.contagens, candidatos.candidatos_omitidos
    if amostra is None:
        codigo = CodigoDaPropostaICP.SEM_CANDIDATO
        return _encerrar(ResultadoDaPropostaICP(codigo), None, 0)

    def recontar(criterio: str) -> Avaliacao:
        return avaliar_observados(
            historico, observados, atendido, (criterio,), oferta, minimo_amostra
        ).criterios[0]

    def passa_ganho(escolhidos: list[CriterioProposto]) -> bool:
        """Obrigatórios e impeditivos juntos: ganho sem dado não conta como quem passa."""
        validacao = validar_versao(
            historico,
            observados,
            atendido=atendido,
            obrigatorios=[
                c.criterio for c in escolhidos if c.papel is Papel.OBRIGATORIO
            ],
            impeditivos=[c.criterio for c in escolhidos if c.papel is Papel.IMPEDITIVO],
            workspace_id=workspace_id,
            minimo_amostra=minimo_amostra,
            topo=1,  # sem `posicoes`, o topo não muda o resultado
            oferta=oferta,
        )
        return validacao.ganhos.passam > 0

    avaliaveis = [a for a in amostra.criterios if a.aviso is None]
    if not avaliaveis:
        codigo = CodigoDaPropostaICP.AMOSTRA_INSUFICIENTE
    elif provedor not in PROVEDORES_COM_TETO:
        codigo = CodigoDaPropostaICP.PROVEDOR_SEM_TETO
    else:
        ids = {f"c{posicao}": a for posicao, a in enumerate(avaliaveis, start=1)}
        resultado = _consultar(consulta, ids, amostra, _Regras(recontar, passa_ganho))
        return _encerrar(resultado, amostra, omitidos)
    return _encerrar(ResultadoDaPropostaICP(codigo), amostra, omitidos)
