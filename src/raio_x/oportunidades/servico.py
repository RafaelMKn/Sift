"""Grava e relê as análises de oportunidade, com histórico (#315, parte 3 da #44).

A gravação monta a oportunidade pelas regras, em vez de aceitar uma pronta, e confere cada Claim
recebido com o que está gravado. A leitura refaz os objetos pelas mesmas regras: o valor de um fato
vem do Claim, achado pela marca no histórico de correções. Linha que não confere é recusada.
Contrato: `docs/engenharia/oportunidades.md`.
"""

import json
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import uuid4

from raio_x.empresas import Alvo, validar_workspace
from raio_x.erros import ConflitoDeIdentidade, ErroSift, ReferenciaInexistente
from raio_x.evidencias import (
    Claim,
    EstadoClaim,
    ServicoEvidencias,
    SituacaoDoClaim,
)
from raio_x.observacoes import Linha
from raio_x.oportunidades.armazenamento import (
    ArmazenamentoOportunidades,
    LinhasDaAnalise,
)
from raio_x.oportunidades.briefing import (
    Briefing,
    Edicao,
    Hipotese,
    HistoricoDoBriefing,
    Pergunta,
    editar_briefing,
    iniciar_historico,
    montar_briefing,
)
from raio_x.oportunidades.entrada import (
    VERSAO_REGRAS,
    EntradaDaAnalise,
    FitDaOferta,
    OfertaAnalisada,
    RegistroDoFit as RegistroDoFit,
    ResultadoDoCriterio,
    _conferir_oferta,
    _sha256,
    chave_conferida,
    conferir_alvo,
    conferir_claims,
    conferir_entrada,
    identidade_da_oferta,
    marca_do_claim,
    recusar,
    texto,
)
from raio_x.oportunidades.erros import CodigoDeRecusa
from raio_x.oportunidades.regras import (
    Contraindicacao,
    ContraindicacaoSustentada,
    EstadoDaOportunidade,
    Lacuna,
    MotivoDaLacuna,
    MotivoDoEstado,
    Oportunidade,
    Proposicao,
    Sinal,
    _decidir,
    montar_oportunidade,
)

SEM_IA = "sem_ia"
# Os códigos de quem recebeu resposta da IA: só eles usam a chave dela.
CODIGOS_COM_RESPOSTA = frozenset({"proposta", "sem_proposta"})
_FORMA_DE_SHA256 = re.compile(r"[0-9a-f]{64}")
_CODIGO = re.compile(r"[a-z][a-z0-9_]{0,59}")
_DIGITOS_DE_TELEFONE = 8


class CodigoDaGravacao(StrEnum):
    CODIGO_INVALIDO = "codigo_invalido"
    CHAVE_INVALIDA = "chave_invalida"
    CLAIM_DIFERE_DO_GRAVADO = "claim_difere_do_gravado"
    CITACAO_FORA_DA_ENTRADA = "citacao_fora_da_entrada"
    CONTATO_NO_TEXTO = "contato_no_texto"
    FIT_SEM_EVIDENCIA = "fit_sem_evidencia"
    PROPOSTA_SEM_IA = "proposta_sem_ia"
    CODIGO_DIFERE_DA_CHAVE = "codigo_difere_da_chave"
    MARCA_FORA_DO_HISTORICO = "marca_fora_do_historico"
    LINHA_ADULTERADA = "linha_adulterada"


_MENSAGENS: dict[CodigoDaGravacao, str] = {
    CodigoDaGravacao.CODIGO_INVALIDO: "O código do resultado precisa ter só minúsculas, números e sublinhado.",
    CodigoDaGravacao.CHAVE_INVALIDA: "A chave precisa ser um SHA-256; a da IA também aceita `sem_ia`.",
    CodigoDaGravacao.CLAIM_DIFERE_DO_GRAVADO: "Um Claim recebido não é o que está gravado; leia de novo.",
    CodigoDaGravacao.CITACAO_FORA_DA_ENTRADA: "A proposição cita um Claim que não está na entrada.",
    CodigoDaGravacao.CONTATO_NO_TEXTO: "O texto da proposição repete um valor de Claim.",
    CodigoDaGravacao.FIT_SEM_EVIDENCIA: "O Fit tem nota, mas nenhuma evidência a sustenta.",
    CodigoDaGravacao.PROPOSTA_SEM_IA: "A chave `sem_ia` só vale para a proposição vazia.",
    CodigoDaGravacao.CODIGO_DIFERE_DA_CHAVE: "A chave da IA só vale para `proposta` e `sem_proposta`; os demais códigos usam `sem_ia`.",
    CodigoDaGravacao.MARCA_FORA_DO_HISTORICO: "A marca de um Claim citado não está no histórico dele.",
    CodigoDaGravacao.LINHA_ADULTERADA: "A análise gravada não confere com o próprio conteúdo ou com as regras.",
}


class GravacaoRecusada(ErroSift, ValueError):
    """Nada foi gravado, ou a linha lida não foi aceita. A mensagem não repete valor."""

    def __init__(self, codigo: CodigoDaGravacao) -> None:
        self.codigo = codigo
        super().__init__(_MENSAGENS[codigo])


@dataclass(frozen=True, slots=True)
class RegistroDaProposicao:
    """A proposta, vazia no caso sem IA ou recusado, o código e os Claims que ela cita."""

    codigo: str
    proposicao: Proposicao = field(default=Proposicao(), repr=False)
    claim_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class FatoLido:
    """O valor é o da época da análise. Corrigido depois, ele não é o valor atual do Claim."""

    claim_id: str
    campo: str
    valor: str = field(repr=False)
    evidence_ids: tuple[str, ...]
    contraindica: bool
    corrigido_depois: bool

    @property
    def texto(self) -> str:
        aviso = " (valor da época; corrigido depois)" if self.corrigido_depois else ""
        return f"{self.campo}: {self.valor}{aviso}"


@dataclass(frozen=True, slots=True)
class BriefingLido:
    """A versão 1 é a das regras; cada edição acrescenta uma, na ordem."""

    versao: int
    criado_em: str
    fatos: tuple[FatoLido, ...]
    hipoteses: tuple[Hipotese, ...] = field(repr=False)
    perguntas: tuple[Pergunta, ...] = field(repr=False)
    edicoes: tuple[Edicao, ...] = field(repr=False)


@dataclass(frozen=True, slots=True)
class AnaliseGravada:
    """Uma análise relida e conferida."""

    oportunidade: Oportunidade = field(repr=False)
    fit: RegistroDoFit
    codigo_da_proposicao: str
    claims_da_proposicao: tuple[str, ...]
    chave_da_ia: str
    oferta_sha256: str
    briefing: BriefingLido

    @property
    def proposicao(self) -> RegistroDaProposicao:
        """O que foi gravado da resposta, para registrá-la de novo sem chamar a IA."""
        lida = self.oportunidade
        contraindicacoes = tuple(
            Contraindicacao(c.descricao, tuple(s.claim_id for s in c.citacoes))
            for c in lida.contraindicacoes
        )
        return RegistroDaProposicao(
            self.codigo_da_proposicao,
            Proposicao(lida.hipotese, lida.pergunta, lida.condicoes, contraindicacoes),
            self.claims_da_proposicao,
        )


@dataclass(frozen=True, slots=True)
class Registro:
    """`criada` é falso quando a mesma entrada, com a mesma IA, já estava gravada."""

    analise: AnaliseGravada
    criada: bool


@dataclass(frozen=True, slots=True)
class OfertaMudada:
    """Análise vigente feita com outro conteúdo da oferta."""

    oportunidade_id: str
    alvo: Alvo
    oferta_id: str


def _agora() -> datetime:
    return datetime.now(UTC)


def _novo_id() -> str:
    return uuid4().hex


def _json(conteudo: object) -> str:
    return json.dumps(conteudo, ensure_ascii=False, sort_keys=True)


def _sha_da_oferta(oferta: OfertaAnalisada) -> str:
    return _sha256(identidade_da_oferta(oferta))


def _impressao(linhas: LinhasDaAnalise) -> str:
    """SHA-256 de todas as linhas da análise, fora a própria impressão; a ordem não conta.

    A tabela dos critérios, mais nova que as outras (#584), só conta quando tem linha: a análise
    gravada antes dela continua com a mesma impressão.
    """
    return _sha256(
        {
            tabela: sorted(
                _json({c: v for c, v in linha.items() if c != "conteudo_sha256"})
                for linha in lista
            )
            for tabela, lista in linhas.items()
            if lista or tabela != "oportunidade_fit_criterio"
        }
    )


def _conferir_forma(
    padrao: re.Pattern[str], valor: object, codigo: CodigoDaGravacao
) -> str:
    if not isinstance(valor, str) or padrao.fullmatch(valor) is None:
        raise GravacaoRecusada(codigo)
    return valor


def _ids(valores: object) -> tuple[str, ...]:
    if not isinstance(valores, tuple):
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    return tuple(sorted({texto(v) for v in valores}))


def _conferir_fit(fit: object, nota: int | None) -> RegistroDoFit:
    """Nota sem evidência é recusada, como na trava 4 de `raio_x.analise`."""
    if not isinstance(fit, RegistroDoFit):
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    conferido = RegistroDoFit(
        _conferir_forma(
            _FORMA_DE_SHA256, fit.chave_do_fit, CodigoDaGravacao.CHAVE_INVALIDA
        ),
        _conferir_forma(_CODIGO, fit.codigo, CodigoDaGravacao.CODIGO_INVALIDO),
        _ids(fit.evidence_ids),
    )
    if nota is not None and not conferido.evidence_ids:
        raise GravacaoRecusada(CodigoDaGravacao.FIT_SEM_EVIDENCIA)
    return conferido


def _entrada_com_fit(
    entrada: EntradaDaAnalise, fit: RegistroDoFit
) -> tuple[EntradaDaAnalise, RegistroDoFit]:
    conferida = conferir_entrada(entrada)
    registro = _conferir_fit(fit, conferida.fit.nota)
    origem = conferida.registro_do_fit
    if origem is not None and _conferir_fit(origem, conferida.fit.nota) != registro:
        raise recusar(CodigoDeRecusa.FIT_INVALIDO)
    return replace(conferida, registro_do_fit=registro), registro


def _palavras(valor: str) -> str:
    """Uniformiza caixa, acentos, espaços e pontuação sem juntar palavras vizinhas."""
    decomposto = unicodedata.normalize("NFKD", valor.casefold())
    limpo = "".join(
        c for c in decomposto if unicodedata.category(c) not in {"Mn", "Cf"}
    )
    return " ".join(re.findall(r"[^\W_]+", limpo))


def _repete_valor(textos: list[str], valores: Iterable[str]) -> bool:
    if not textos:
        return False
    juntos = " ".join(textos)
    palavras = f" {_palavras(juntos)} "
    digitos = re.sub(r"\D", "", palavras)
    literal = juntos.casefold()
    for valor in valores:
        termo = _palavras(valor)
        # Expressões completas continuam identificáveis mesmo coladas a um prefixo.
        # Uma palavra isolada exige limites para não confundir "Ana" com "canal".
        busca = termo if " " in termo else f" {termo} "
        if termo and busca in palavras:
            return True
        if (not termo or "@" in valor) and valor.strip().casefold() in literal:
            return True
        numero = re.sub(r"\D", "", termo)
        if (
            len(numero) >= _DIGITOS_DE_TELEFONE
            and numero[-_DIGITOS_DE_TELEFONE:] in digitos
        ):
            return True
    return False


def _conferir_proposicao(
    registro: RegistroDaProposicao,
    entrada: EntradaDaAnalise,
    chave_da_ia: str,
    evidencias: ServicoEvidencias,
) -> RegistroDaProposicao:
    """O conteúdo da `Proposicao` é conferido por `montar_oportunidade`, antes desta função."""
    codigo = _conferir_forma(_CODIGO, registro.codigo, CodigoDaGravacao.CODIGO_INVALIDO)
    proposta = registro.proposicao
    citados = {*_ids(registro.claim_ids)}
    if (codigo in CODIGOS_COM_RESPOSTA) != (chave_da_ia != SEM_IA):
        raise GravacaoRecusada(CodigoDaGravacao.CODIGO_DIFERE_DA_CHAVE)
    if chave_da_ia == SEM_IA and (citados or proposta != Proposicao()):
        raise GravacaoRecusada(CodigoDaGravacao.PROPOSTA_SEM_IA)
    citados.update(i for c in proposta.contraindicacoes for i in c.claim_ids)
    if citados - {s.claim.claim_id for s in entrada.claims}:
        raise GravacaoRecusada(CodigoDaGravacao.CITACAO_FORA_DA_ENTRADA)
    textos = [t for t in (proposta.hipotese, proposta.pergunta) if t is not None]
    textos += [*proposta.condicoes, *(c.descricao for c in proposta.contraindicacoes)]
    valores = (
        versao.valor
        for situacao in entrada.claims
        for versao in evidencias.historico(
            entrada.workspace_id, situacao.claim.claim_id
        )
    )
    if _repete_valor(textos, valores):
        raise GravacaoRecusada(CodigoDaGravacao.CONTATO_NO_TEXTO)
    return RegistroDaProposicao(codigo, proposta, tuple(sorted(citados)))


def _linhas(
    oportunidade: Oportunidade,
    oferta_sha256: str,
    chave_da_ia: str,
    fit: RegistroDoFit,
    proposicao: RegistroDaProposicao,
) -> LinhasDaAnalise:
    chave: Linha = {
        "workspace_id": oportunidade.workspace_id,
        "oportunidade_id": oportunidade.oportunidade_id,
    }
    papeis: dict[str, Linha] = {
        s.claim_id: {"papel": "sinal", "marca": s.marca, "motivo": None}
        for s in oportunidade.sinais
    }
    contra = list(enumerate(oportunidade.contraindicacoes))
    for s in (s for _, c in contra for s in c.citacoes):
        papeis[s.claim_id] = {
            "papel": "contraindicacao",
            "marca": s.marca,
            "motivo": None,
        }
    for lacuna in oportunidade.lacunas:
        papeis[lacuna.claim_id] = {
            "papel": "lacuna",
            "marca": None,
            "motivo": lacuna.motivo.value,
        }
    linhas: LinhasDaAnalise = {
        "oportunidade": [
            {
                **chave,
                "alvo_tipo": oportunidade.alvo.tipo,
                "alvo_id": oportunidade.alvo.id,
                "oferta_id": oportunidade.oferta_id,
                "oferta_sha256": oferta_sha256,
                "chave_de_entrada": oportunidade.chave_de_entrada,
                "chave_da_ia": chave_da_ia,
                "versao_regras": oportunidade.versao_regras,
                "estado": oportunidade.estado.value,
                "motivos": _json([m.value for m in oportunidade.motivos]),
                "criada_em": oportunidade.criada_em,
            }
        ],
        "oportunidade_fit": [
            {
                **chave,
                "estado": oportunidade.fit_estado,
                "nota": oportunidade.fit_nota,
                "chave_do_fit": fit.chave_do_fit,
                "codigo": fit.codigo,
            }
        ],
        "oportunidade_fit_evidencia": [
            {**chave, "evidence_id": e} for e in fit.evidence_ids
        ],
        "oportunidade_fit_criterio": [
            {
                **chave,
                "posicao": p,
                "criterio": c.texto,
                "situacao": c.situacao,
                "evidence_id": c.evidence_id,
            }
            for p, c in enumerate(oportunidade.fit_criterios, start=1)
        ],
        "oportunidade_proposicao": [
            {
                **chave,
                "codigo": proposicao.codigo,
                "hipotese": oportunidade.hipotese,
                "pergunta": oportunidade.pergunta,
                "condicoes": _json(list(oportunidade.condicoes)),
            }
        ],
        "oportunidade_claim": [
            {
                **chave,
                "claim_id": i,
                **papel,
                "citado": int(i in proposicao.claim_ids),
            }
            for i, papel in papeis.items()
        ],
        "oportunidade_claim_evidencia": [
            {**chave, "claim_id": s.claim_id, "evidence_id": e}
            for s in oportunidade.citacoes()
            for e in s.evidence_ids
        ],
        "oportunidade_contraindicacao": [
            {**chave, "posicao": p, "descricao": c.descricao} for p, c in contra
        ],
        "oportunidade_contraindicacao_claim": [
            {**chave, "posicao": p, "claim_id": s.claim_id}
            for p, c in contra
            for s in c.citacoes
        ],
    }
    linhas["oportunidade"][0]["conteudo_sha256"] = _impressao(linhas)
    return linhas


def _oportunidade(linhas: LinhasDaAnalise, claims: dict[str, Claim]) -> Oportunidade:
    """Refaz a oportunidade a partir das linhas. O campo da lacuna vem do Claim."""
    (cabeca,) = linhas["oportunidade"]
    (fit,) = linhas["oportunidade_fit"]
    (proposicao,) = linhas["oportunidade_proposicao"]
    evidencias: dict[str, list[str]] = {}
    for linha in linhas["oportunidade_claim_evidencia"]:
        evidencias.setdefault(linha["claim_id"], []).append(linha["evidence_id"])
    por_papel: dict[str, dict[str, Linha]] = {
        "sinal": {},
        "contraindicacao": {},
        "lacuna": {},
    }
    for linha in sorted(linhas["oportunidade_claim"], key=lambda x: x["claim_id"]):
        por_papel[linha["papel"]][linha["claim_id"]] = linha

    def sinal(linha: Linha) -> Sinal:
        claim_id = linha["claim_id"]
        return Sinal(
            claim_id, tuple(sorted(evidencias.get(claim_id, []))), linha["marca"]
        )

    citados: dict[int, list[str]] = {}
    for linha in linhas["oportunidade_contraindicacao_claim"]:
        citados.setdefault(linha["posicao"], []).append(linha["claim_id"])
    return Oportunidade(
        workspace_id=cabeca["workspace_id"],
        oportunidade_id=cabeca["oportunidade_id"],
        alvo=conferir_alvo(Alvo(cabeca["alvo_tipo"], cabeca["alvo_id"])),
        oferta_id=cabeca["oferta_id"],
        fit_estado=fit["estado"],
        fit_nota=fit["nota"],
        estado=EstadoDaOportunidade(cabeca["estado"]),
        motivos=tuple(MotivoDoEstado(m) for m in json.loads(cabeca["motivos"])),
        sinais=tuple(sinal(x) for x in por_papel["sinal"].values()),
        hipotese=proposicao["hipotese"],
        condicoes=tuple(json.loads(proposicao["condicoes"])),
        contraindicacoes=tuple(
            ContraindicacaoSustentada(
                linha["descricao"],
                tuple(
                    sinal(por_papel["contraindicacao"][i])
                    for i in sorted(citados[linha["posicao"]])
                ),
            )
            for linha in sorted(
                linhas["oportunidade_contraindicacao"], key=lambda x: x["posicao"]
            )
        ),
        pergunta=proposicao["pergunta"],
        lacunas=tuple(
            Lacuna(i, claims[i].campo, MotivoDaLacuna(x["motivo"]))
            for i, x in por_papel["lacuna"].items()
        ),
        versao_regras=cabeca["versao_regras"],
        chave_de_entrada=cabeca["chave_de_entrada"],
        criada_em=cabeca["criada_em"],
        fit_criterios=tuple(
            ResultadoDoCriterio(x["criterio"], x["situacao"], x["evidence_id"])
            for x in sorted(
                linhas["oportunidade_fit_criterio"], key=lambda x: x["posicao"]
            )
        ),
    )


def _decisao_confere(oportunidade: Oportunidade) -> bool:
    """Estado e motivos são os que as regras dão. Análise de outra versão das regras não é refeita."""
    if oportunidade.versao_regras != VERSAO_REGRAS:
        return True
    ws, alvo, oferta_id = (
        oportunidade.workspace_id,
        oportunidade.alvo,
        oportunidade.oferta_id,
    )
    # `_decidir` só lê o Fit da entrada.
    entrada = EntradaDaAnalise(
        ws,
        alvo,
        OfertaAnalisada(ws, oferta_id, "", "", "", (), ""),
        FitDaOferta(
            ws, alvo, oferta_id, oportunidade.fit_estado, oportunidade.fit_nota
        ),
        (),
    )
    esperado = _decidir(
        entrada,
        Proposicao(oportunidade.hipotese, oportunidade.pergunta),
        bool(oportunidade.sinais),
        bool(oportunidade.contraindicacoes),
    )
    return esperado == (oportunidade.estado, oportunidade.motivos)


def _dados_da_edicao(briefing: Briefing) -> Linha:
    edicao = briefing.edicao
    if edicao is None:
        raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
    return asdict(edicao)


def _impressao_da_edicao(briefing: Briefing) -> str:
    chave = (briefing.workspace_id, briefing.oportunidade_id, briefing.versao)
    return _sha256([*chave, _dados_da_edicao(briefing)])


def _repor_edicoes(
    historico: HistoricoDoBriefing, versoes: list[Linha]
) -> HistoricoDoBriefing:
    """Refaz cada edição pelas regras do briefing; a numeração e a impressão têm de bater."""
    for linha in versoes:
        historico = editar_briefing(
            historico,
            autor=linha["autor"],
            motivo=linha["motivo"],
            texto_da_pessoa=linha["texto_da_pessoa"],
            em=datetime.fromisoformat(linha["em"]),
        )
        atual = historico.atual
        if (atual.versao, _impressao_da_edicao(atual)) != (
            linha["versao"],
            linha["conteudo_sha256"],
        ):
            raise GravacaoRecusada(CodigoDaGravacao.LINHA_ADULTERADA)
    return historico


def _briefing_lido(
    historico: HistoricoDoBriefing, corrigidos: set[str]
) -> BriefingLido:
    atual = historico.atual
    return BriefingLido(
        versao=atual.versao,
        criado_em=atual.criado_em,
        fatos=tuple(
            FatoLido(
                f.claim_id,
                f.campo,
                f.valor,
                f.evidence_ids,
                f.contraindica,
                f.claim_id in corrigidos,
            )
            for f in atual.fatos
        ),
        hipoteses=atual.hipoteses,
        perguntas=atual.perguntas,
        edicoes=tuple(b.edicao for b in historico.versoes if b.edicao is not None),
    )


class ServicoOportunidades:
    """Análises de um banco. O relógio e os identificadores são injetados nos testes."""

    def __init__(
        self,
        armazenamento: ArmazenamentoOportunidades,
        evidencias: ServicoEvidencias,
        *,
        agora: Callable[[], datetime] = _agora,
        novo_id: Callable[[], str] = _novo_id,
    ) -> None:
        self._arm = armazenamento
        self._evidencias = evidencias
        self._agora = agora
        self._novo_id = novo_id

    # ------------------------------------------------------------------ gravação
    def registrar_analise(
        self,
        entrada: EntradaDaAnalise,
        *,
        fit: RegistroDoFit,
        proposicao: RegistroDaProposicao,
        chave_da_ia: str,
        prazo: timedelta,
    ) -> Registro:
        """Monta e grava a análise. `prazo` é o de frescor com que os Claims foram lidos.

        Uma gravação só, depois da resposta ou da falha da IA. Sem IA, se a entrada já tem análise
        com IA, nada novo é gravado e é ela que volta.

        A oferta é conferida só pela forma e pelo Workspace: o Portfólio não está no banco.
        """
        conferida, do_fit = _entrada_com_fit(entrada, fit)
        if chave_da_ia != SEM_IA:
            _conferir_forma(
                _FORMA_DE_SHA256, chave_da_ia, CodigoDaGravacao.CHAVE_INVALIDA
            )
        if not isinstance(proposicao, RegistroDaProposicao):
            raise recusar(CodigoDeRecusa.ENTRADA_INVALIDA)
        em = self._agora()
        oportunidade = montar_oportunidade(
            conferida, proposicao.proposicao, oportunidade_id=self._novo_id(), em=em
        )
        da_proposicao = _conferir_proposicao(
            proposicao, conferida, chave_da_ia, self._evidencias
        )
        self._conferir_com_o_gravado(conferida, prazo)
        linhas = _linhas(
            oportunidade,
            _sha_da_oferta(conferida.oferta),
            chave_da_ia,
            do_fit,
            da_proposicao,
        )
        ws = conferida.workspace_id
        repetida = self._arm.buscar_analise(ws, linhas["oportunidade"][0])
        if repetida is not None:
            # Lida antes de gravar: a análise adulterada não volta a ser a vigente.
            self._existente(ws, repetida)
        oportunidade_id, criada = self._arm.gravar_analise(
            ws, linhas, oportunidade.criada_em
        )
        return Registro(self._existente(ws, oportunidade_id)[0], criada)

    def _conferir_com_o_gravado(
        self, entrada: EntradaDaAnalise, prazo: timedelta
    ) -> None:
        """Cada Claim, com o estado e as evidências, é o do banco agora."""
        ws = entrada.workspace_id
        gravados = conferir_claims(
            [
                self._evidencias.situacao(ws, s.claim.claim_id, prazo=prazo)
                for s in entrada.claims
            ],
            ws,
            entrada.alvo,
        )
        if gravados != entrada.claims:
            raise GravacaoRecusada(CodigoDaGravacao.CLAIM_DIFERE_DO_GRAVADO)

    def editar_briefing(
        self,
        workspace_id: str,
        oportunidade_id: str,
        *,
        autor: str,
        motivo: str,
        texto_da_pessoa: str,
    ) -> BriefingLido:
        """Acrescenta uma versão ao briefing; a análise e as versões anteriores não mudam."""
        ws = validar_workspace(workspace_id)
        _, historico = self._existente(ws, oportunidade_id)
        novo = editar_briefing(
            historico,
            autor=autor,
            motivo=motivo,
            texto_da_pessoa=texto_da_pessoa,
            em=self._agora(),
        ).atual
        chave = (ws, novo.oportunidade_id, novo.versao)
        dados = {
            **_dados_da_edicao(novo),
            "conteudo_sha256": _impressao_da_edicao(novo),
        }
        if not self._arm.inserir_versao(*chave, dados):
            raise ConflitoDeIdentidade(
                "Outra edição foi gravada ao mesmo tempo; nada foi alterado."
            )
        return self._existente(ws, oportunidade_id)[0].briefing

    # ------------------------------------------------------------------ leitura
    def buscar_resposta(
        self, entrada: EntradaDaAnalise, chave_da_ia: str, *, fit: RegistroDoFit
    ) -> AnaliseGravada | None:
        """A análise desta entrada que esta IA já respondeu; se há uma, não é preciso chamá-la."""
        conferida, _ = _entrada_com_fit(entrada, fit)
        _conferir_forma(_FORMA_DE_SHA256, chave_da_ia, CodigoDaGravacao.CHAVE_INVALIDA)
        ws = conferida.workspace_id
        oportunidade_id = self._arm.buscar_analise(
            ws,
            {
                "alvo_tipo": conferida.alvo.tipo,
                "alvo_id": conferida.alvo.id,
                "oferta_id": conferida.oferta.oferta_id,
                "chave_de_entrada": chave_conferida(conferida),
                "chave_da_ia": chave_da_ia,
            },
        )
        return (
            None if oportunidade_id is None else self._existente(ws, oportunidade_id)[0]
        )

    def obter(self, workspace_id: str, oportunidade_id: str) -> AnaliseGravada | None:
        lida = self._ler(validar_workspace(workspace_id), texto(oportunidade_id))
        return None if lida is None else lida[0]

    def vigente(
        self, workspace_id: str, alvo: Alvo, oferta_id: str
    ) -> AnaliseGravada | None:
        """A última análise gravada do alvo para a oferta, por ordem de gravação."""
        ids = self._ids_de(workspace_id, alvo, oferta_id)
        return self.obter(workspace_id, ids[-1]) if ids else None

    def historico(
        self, workspace_id: str, alvo: Alvo, oferta_id: str
    ) -> tuple[AnaliseGravada, ...]:
        """Todas as análises do alvo para a oferta; a última é a vigente."""
        return tuple(
            self._existente(workspace_id, i)[0]
            for i in self._ids_de(workspace_id, alvo, oferta_id)
        )

    def ofertas_mudadas(
        self, workspace_id: str, ofertas: Iterable[OfertaAnalisada]
    ) -> tuple[OfertaMudada, ...]:
        """Análises vigentes feitas com outro conteúdo das ofertas recebidas.

        Compara só a oferta: Claim que venceu ou mudou não conta. Oferta que não veio em
        `ofertas` não é comparada.
        """
        ws = validar_workspace(workspace_id)
        atuais: dict[str, str] = {}
        for oferta in map(_conferir_oferta, ofertas):
            if oferta.workspace_id != ws:
                raise recusar(CodigoDeRecusa.WORKSPACE_DIVERGENTE)
            sha = _sha_da_oferta(oferta)
            if atuais.setdefault(oferta.oferta_id, sha) != sha:
                raise recusar(CodigoDeRecusa.OFERTA_DIVERGENTE)
        return tuple(
            OfertaMudada(
                v["oportunidade_id"], Alvo(v["alvo_tipo"], v["alvo_id"]), v["oferta_id"]
            )
            for v in self._arm.listar_vigentes(ws)
            if v["oferta_sha256"] != atuais.get(v["oferta_id"], v["oferta_sha256"])
        )

    def _ids_de(self, workspace_id: str, alvo: Alvo, oferta_id: str) -> list[str]:
        ws, conferido = validar_workspace(workspace_id), conferir_alvo(alvo)
        return self._arm.listar_analises(
            ws, conferido.tipo, conferido.id, texto(oferta_id)
        )

    def _existente(
        self, ws: str, oportunidade_id: str
    ) -> tuple[AnaliseGravada, HistoricoDoBriefing]:
        lida = self._ler(ws, texto(oportunidade_id))
        if lida is None:
            raise ReferenciaInexistente(
                "A análise não existe neste Workspace; nada foi gravado."
            )
        return lida

    def _ler(
        self, ws: str, oportunidade_id: str
    ) -> tuple[AnaliseGravada, HistoricoDoBriefing] | None:
        linhas = self._arm.obter_analise(ws, oportunidade_id)
        if linhas is None:
            return None
        versoes = self._arm.listar_versoes(ws, oportunidade_id)
        try:
            return self._refazer(ws, linhas, versoes)
        except GravacaoRecusada:
            raise
        except (KeyError, TypeError, ValueError, ReferenciaInexistente):
            # `from None`: o erro original pode trazer o valor lido.
            raise GravacaoRecusada(CodigoDaGravacao.LINHA_ADULTERADA) from None

    def _refazer(
        self, ws: str, linhas: LinhasDaAnalise, versoes: list[Linha]
    ) -> tuple[AnaliseGravada, HistoricoDoBriefing]:
        (cabeca,), (fit,) = linhas["oportunidade"], linhas["oportunidade_fit"]
        (proposicao,) = linhas["oportunidade_proposicao"]
        claims = {
            i: self._claim(ws, i)
            for i in (linha["claim_id"] for linha in linhas["oportunidade_claim"])
        }
        oportunidade = _oportunidade(linhas, claims)
        if (
            _impressao(linhas) != cabeca["conteudo_sha256"]
            or {c.alvo for c in claims.values()} - {oportunidade.alvo}
            or not _decisao_confere(oportunidade)
        ):
            raise GravacaoRecusada(CodigoDaGravacao.LINHA_ADULTERADA)
        epoca = {
            s.claim_id: self._da_epoca(claims[s.claim_id], s)
            for s in oportunidade.citacoes()
        }
        historico = _repor_edicoes(
            iniciar_historico(
                montar_briefing(
                    oportunidade,
                    [situacao for situacao, _ in epoca.values()],
                    em=datetime.fromisoformat(oportunidade.criada_em),
                )
            ),
            versoes,
        )
        analise = AnaliseGravada(
            oportunidade=oportunidade,
            fit=RegistroDoFit(
                fit["chave_do_fit"],
                fit["codigo"],
                tuple(
                    sorted(
                        e["evidence_id"] for e in linhas["oportunidade_fit_evidencia"]
                    )
                ),
            ),
            codigo_da_proposicao=proposicao["codigo"],
            claims_da_proposicao=tuple(
                sorted(
                    c["claim_id"] for c in linhas["oportunidade_claim"] if c["citado"]
                )
            ),
            chave_da_ia=cabeca["chave_da_ia"],
            oferta_sha256=cabeca["oferta_sha256"],
            briefing=_briefing_lido(
                historico, {i for i, (_, corrigido) in epoca.items() if corrigido}
            ),
        )
        return analise, historico

    def _claim(self, ws: str, claim_id: str) -> Claim:
        claim = self._evidencias.obter_claim(ws, claim_id)
        if claim is None:
            raise GravacaoRecusada(CodigoDaGravacao.LINHA_ADULTERADA)
        return claim

    def _da_epoca(self, claim: Claim, sinal: Sinal) -> tuple[SituacaoDoClaim, bool]:
        """O Claim com o valor e as evidências da análise, e se o valor vigente hoje é outro."""
        ws, claim_id = claim.workspace_id, claim.claim_id
        evidencias = tuple(
            e
            for e in self._evidencias.evidencias_do_claim(ws, claim_id)
            if e.ref.evidence_id in sinal.evidence_ids
        )
        por_marca = {
            marca_do_claim(s): s
            for s in (
                SituacaoDoClaim(claim, EstadoClaim.OBSERVADO, v.valor, evidencias)
                for v in self._evidencias.historico(ws, claim_id)
            )
        }
        if sinal.marca not in por_marca:
            raise GravacaoRecusada(CodigoDaGravacao.MARCA_FORA_DO_HISTORICO)
        situacao = por_marca[sinal.marca]
        vigente = self._evidencias.valor_vigente(ws, claim_id)
        return situacao, situacao.valor_vigente != vigente
