"""Ler (#502), confirmar e desfazer a confirmação de um site sem CNPJ (#372), no formato das
rotas de bloqueio. Nome e motivo não vão a log nem voltam numa recusa.

No `GET`, a permissão vem do serviço que o `POST` usa; o texto e a URL de cada trecho vêm do
dossiê (`empresas_dossie.montar`), casados por `evidence_id`, para valer a mesma regra de
privacidade. Os nomes e o motivo que o `GET` e o desfazer devolvem passam pela regra do texto
livre do dossiê (`empresas_dossie.texto_livre`), como no detalhe da investigação (#499). São
leituras em momentos diferentes: a palavra final é do `POST`."""

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import FastAPI, Path, Query
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from raio_x.execucao.confirmacao_de_site_modelo import (
    Confirmacao,
    ConfirmacaoRecusada,
    LeituraParaConfirmar,
    PortaDeConfirmacao,
)
from raio_x.frescor import PoliticaFrescor
from raio_x.web import empresas_dossie
from raio_x.web.empresas_leitura import BaseDeEmpresas
from raio_x.web.listas import ErroDasListas, _erros, _recusas

__all__ = [
    "CONFIRMACOES",
    "Confirmacoes",
    "eh_rota_de_confirmacoes",
    "registrar_confirmacoes",
    "texto_do_dossie",
]

CONFIRMACOES = "/api/confirmacoes-de-site"
_ID = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,199}$"
_MAX_TRECHOS = 20
_SEM_REGRA = "Texto oculto."
# No log, a falha de banco destas rotas não é uma falha das listas; o código ao cliente não muda.
_NO_LOG = "confirmacao_de_site_falhou"
Impedimento = Literal[
    "confirmacao_ja_existe",
    "empresa_sem_cnpj",
    "site_nao_lido",
    "site_com_cnpj",
    "cnpj_corrigido",
    "leitura_vencida",
    "sem_trecho",
]
_RECUSAS = {
    "pedido_invalido": (422, "O pedido não tem a forma esperada."),
    "lead_inexistente": (404, "A unidade não existe."),
    "trecho_inexistente": (404, "O trecho não está na leitura atual do site."),
    "confirmacao_inexistente": (404, "A confirmação não existe."),
    "confirmacao_nao_permitida": (409, "Este site não permite confirmação."),
    "confirmacao_ja_existe": (409, "Já há uma confirmação vigente."),
}


@dataclass(frozen=True)
class Confirmacoes:
    """Uma conexão por uso, no Workspace do servidor."""

    abrir: Callable[[], AbstractContextManager[PortaDeConfirmacao]]


class PedidoDeConfirmacao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alvo_id: StrictStr = Field(pattern=_ID)
    evidence_id: StrictStr = Field(pattern=_ID)
    nome: StrictStr
    motivo: StrictStr


class PedidoDeAnulacao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nome: StrictStr
    motivo: StrictStr


class ConfirmacaoDeSite(BaseModel):
    id: str
    alvo_id: str
    dominio: str
    evidence_id: str
    confirmado_por: str
    motivo: str
    em: str
    desfeita_em: str | None
    desfeita_por: str | None


class ConfirmacaoAtual(ConfirmacaoDeSite):
    trecho: str | None = Field(
        description="Nulo quando a regra de privacidade do dossiê o esconde."
    )
    vence_em: str


class TrechoParaConfirmar(BaseModel):
    evidence_id: str
    trecho: str
    url: str
    lido_em: str


class SituacaoParaConfirmar(BaseModel):
    alvo_id: str
    dominio: str | None
    pode_confirmar: bool = Field(
        description="Verdadeiro só quando o `POST` aceitaria agora um dos `trechos`."
    )
    impedimento: Impedimento | None = Field(
        description="Nulo quando pode confirmar. Com mais de um motivo, sai o primeiro"
        " na ordem do enum."
    )
    confirmacao: ConfirmacaoAtual | None
    trechos: list[TrechoParaConfirmar] = Field(
        max_length=_MAX_TRECHOS, description="Da leitura mais nova para a mais antiga."
    )
    trechos_total: int = Field(description="Quantos há antes do corte.")


def _visiveis(
    base: BaseDeEmpresas | None, company_id: str, politica: PoliticaFrescor
) -> dict[str, tuple[str, str]]:
    """Trecho e URL que o dossiê mostra, por `evidence_id`. Sem o dossiê, nenhum."""
    if base is None or base.dossie is None:
        return {}
    lido = empresas_dossie.montar(
        base.dossie,
        base.workspace_id,
        company_id,
        politica=politica,
        agora=lambda: datetime.now(UTC),
    )
    if lido is None:
        return {}
    return {
        e.evidence_id: (e.trecho, e.endereco)
        for afirmacao in lido.afirmacoes
        for e in afirmacao.evidencias
        if not e.restrita and e.trecho and e.endereco
    }


def texto_do_dossie(
    base: BaseDeEmpresas | None, company_id: str | None, politica: PoliticaFrescor
) -> Callable[[str], str]:
    """A regra do texto livre do dossiê para a Company; sem ela, o texto sai oculto."""
    regra = None
    if company_id is not None and base is not None and base.dossie is not None:
        regra = empresas_dossie.texto_livre(
            base.dossie,
            base.workspace_id,
            company_id,
            politica=politica,
            agora=lambda: datetime.now(UTC),
        )
    return (lambda _: _SEM_REGRA) if regra is None else regra


def _pela_regra_do_dossie(
    base: BaseDeEmpresas | None,
    company_id: str,
    politica: PoliticaFrescor,
    saida: ConfirmacaoDeSite,
) -> ConfirmacaoDeSite:
    """Nomes e motivo são texto livre: passam pela regra do dossiê. Sem ela, não saem."""
    texto = texto_do_dossie(base, company_id, politica)
    return saida.model_copy(
        update={
            "confirmado_por": texto(saida.confirmado_por),
            "motivo": texto(saida.motivo),
            "desfeita_por": None
            if saida.desfeita_por is None
            else texto(saida.desfeita_por),
        }
    )


def _situacao(
    alvo_id: str,
    lida: LeituraParaConfirmar,
    base: BaseDeEmpresas | None,
    politica: PoliticaFrescor,
) -> SituacaoParaConfirmar:
    visiveis = (
        _visiveis(base, lida.company_id, politica)
        if lida.trechos or lida.confirmacao
        else {}
    )
    trechos = [
        TrechoParaConfirmar(
            evidence_id=t.evidence_id,
            trecho=visiveis[t.evidence_id][0],
            url=visiveis[t.evidence_id][1],
            lido_em=t.lido_em.isoformat(),
        )
        for t in lida.trechos
        if t.evidence_id in visiveis
    ]
    # O serviço só conhece os códigos do enum; o pydantic recusa qualquer outro.
    impedimento = lida.impedimento or (None if trechos else "sem_trecho")
    atual = None
    if lida.confirmacao is not None and lida.vence_em is not None:
        visivel = visiveis.get(lida.confirmacao.evidence_id)
        aberta = _pela_regra_do_dossie(
            base, lida.company_id, politica, _saida(lida.confirmacao)
        )
        atual = ConfirmacaoAtual(
            **aberta.model_dump(),
            trecho=visivel[0] if visivel else None,
            vence_em=lida.vence_em.isoformat(),
        )
    return SituacaoParaConfirmar.model_validate(
        {
            "alvo_id": alvo_id,
            "dominio": lida.dominio,
            "pode_confirmar": impedimento is None,
            "impedimento": impedimento,
            "confirmacao": atual,
            "trechos": trechos[:_MAX_TRECHOS],
            "trechos_total": len(trechos),
        }
    )


def _saida(c: Confirmacao) -> ConfirmacaoDeSite:
    return ConfirmacaoDeSite(
        id=c.confirmacao_id,
        alvo_id=c.establishment_id,
        dominio=c.dominio,
        evidence_id=c.evidence_id,
        confirmado_por=c.confirmado_por,
        motivo=c.motivo,
        em=c.criado_em,
        desfeita_em=c.desfeita_em,
        desfeita_por=c.desfeito_por,
    )


def eh_rota_de_confirmacoes(caminho: str) -> bool:
    return caminho == CONFIRMACOES or caminho.startswith(CONFIRMACOES + "/")


@contextmanager
def _recusada() -> Iterator[None]:
    try:
        yield
    except ConfirmacaoRecusada as exc:
        status, mensagem = _RECUSAS[exc.codigo]
        raise ErroDasListas(status, exc.codigo, mensagem) from exc


@contextmanager
def _falha_propria() -> Iterator[None]:
    """Erro de banco (`listas_falharam`) com uma mensagem que fala da confirmação."""
    try:
        yield
    except ErroDasListas as exc:
        if exc.codigo != "listas_falharam":
            raise
        raise ErroDasListas(
            exc.status,
            exc.codigo,
            "Não foi possível ler ou gravar a confirmação do site.",
        ) from exc


_SEM_BANCO = (
    "Sem banco ligado nesta instância (`confirmacoes_indisponiveis`) ou banco ocupado"
    " (`banco_ocupado`)."
)


def registrar_confirmacoes(
    app: FastAPI,
    base: Confirmacoes | None,
    empresas: BaseDeEmpresas | None = None,
) -> None:
    """`ErroDasListas` é respondido pelo tratador que `registrar_listas` registra."""

    def ligada() -> Confirmacoes:
        if base is None:
            raise ErroDasListas(
                503,
                "confirmacoes_indisponiveis",
                "As confirmações não estão ligadas nesta instância: inicie com"
                " `raio-x web`.",
            )
        return base

    politica = PoliticaFrescor.ler()

    @app.get(
        CONFIRMACOES,
        response_model=SituacaoParaConfirmar,
        responses=_erros(
            e503=_SEM_BANCO,
            e404="A unidade não existe neste Workspace (`lead_inexistente`).",
            e422="`alvo_id` ausente ou fora da forma esperada (`pedido_invalido`).",
        ),
    )
    def ler_para_confirmar(
        alvo_id: Annotated[str, Query(pattern=_ID)],
    ) -> SituacaoParaConfirmar:
        """Só leitura: o que dá para confirmar agora. A palavra final é do `POST`."""
        confirmacoes = ligada()
        with _falha_propria(), _recusas(no_log=_NO_LOG), _recusada():
            with confirmacoes.abrir() as servico:
                lida = servico.ler(alvo_id)
            return _situacao(alvo_id, lida, empresas, politica)

    @app.post(
        CONFIRMACOES,
        response_model=ConfirmacaoDeSite,
        responses=_erros(
            e503=_SEM_BANCO,
            e404="A unidade ou o trecho não existe (`lead_inexistente`,"
            " `trecho_inexistente`).",
            e409="`confirmacao_nao_permitida` ou `confirmacao_ja_existe`.",
            e422="O pedido não tem a forma esperada (`pedido_invalido`).",
        ),
    )
    def confirmar_site(pedido: PedidoDeConfirmacao) -> ConfirmacaoDeSite:
        confirmacoes = ligada()
        with (
            _falha_propria(),
            _recusas(no_log=_NO_LOG),
            _recusada(),
            confirmacoes.abrir() as servico,
        ):
            return _saida(
                servico.confirmar(
                    pedido.alvo_id,
                    pedido.evidence_id,
                    nome=pedido.nome,
                    motivo=pedido.motivo,
                )
            )

    @app.post(
        CONFIRMACOES + "/{confirmacao_id}/desfazer",
        response_model=ConfirmacaoDeSite,
        responses=_erros(
            e503=_SEM_BANCO,
            e404="A confirmação não existe (`confirmacao_inexistente`).",
            e422="O pedido não tem a forma esperada (`pedido_invalido`).",
        ),
    )
    def desfazer_confirmacao(
        confirmacao_id: Annotated[str, Path(pattern=_ID)], pedido: PedidoDeAnulacao
    ) -> ConfirmacaoDeSite:
        confirmacoes = ligada()
        with _falha_propria(), _recusas(no_log=_NO_LOG), _recusada():
            with confirmacoes.abrir() as servico:
                feita = servico.desfazer(
                    confirmacao_id, nome=pedido.nome, motivo=pedido.motivo
                )
                # A leitura da unidade diz a Company, cuja regra vale para o texto.
                company_id = servico.ler(feita.establishment_id).company_id
            return _pela_regra_do_dossie(empresas, company_id, politica, _saida(feita))
