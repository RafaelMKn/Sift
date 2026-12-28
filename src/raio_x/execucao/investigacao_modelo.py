"""Tipos, erros e a porta da investigação de uma prospecção (#350, parte A da #325).

Camada de Aplicação, sem importar `raio_x.discovery`, `raio_x.site`, `raio_x.db` nem
`raio_x.catalogo`: é o único módulo da investigação que a `web` vai importar. O serviço que cumpre
`PortaInvestigacao` é da parte B e chega por injeção. Contrato: `docs/engenharia/investigacao.md`.

O domínio, a identidade e o nome da empresa ficam fora do `repr`. Cada erro tem um `codigo` estável
e uma mensagem fixa da classe: o construtor não recebe texto, então não há como repetir um valor.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any, ClassVar, Final, Protocol

from raio_x.empresas import IdentidadeInvalida, normalizar_recurso
from raio_x.erros import ErroSift

__all__ = [
    "LIMITE_DE_DOMINIOS",
    "MAIOR_LIMITE",
    "NATUREZA_POR_CODIGO",
    "Aguardando",
    "AlvoComContatoApagado",
    "CandidatoDaInvestigacao",
    "CandidatoNaoSelecionado",
    "ConflitoAtualizacao",
    "ConsultaDaInvestigacao",
    "ExecucaoDaReanalise",
    "ReanaliseDaProspeccao",
    "ResumoDaMeta",
    "ErroInvestigacao",
    "InicioDaAtualizacao",
    "InicioDaInvestigacao",
    "Investigacao",
    "InvestigacaoIndisponivel",
    "InvestigacaoInexistente",
    "InvestigacaoJaIniciada",
    "MetaDaInvestigacao",
    "NaturezaDaParada",
    "OrcamentoDaInvestigacao",
    "OrcamentoInvalido",
    "OrcamentoJaConfirmado",
    "PaginaDeInvestigacoes",
    "ParadaDaInvestigacao",
    "PortaInvestigacao",
    "ProspeccaoNaoSelecionada",
    "SiteInformado",
    "SiteInvalido",
    "UsoDaDimensao",
    "UsoDoOrcamento",
    "id_da_atualizacao",
]

LIMITE_DE_DOMINIOS: Final = 3
# O teto do INTEGER do SQLite, onde o orçamento fica gravado.
MAIOR_LIMITE: Final = 2**63 - 1


# ------------------------------------------------------------------------------- erros
class ErroInvestigacao(ErroSift):
    """Base das recusas da investigação. `codigo` vai para a API; a mensagem é a da classe.

    A prospecção que não existe neste Workspace é `prospeccao_modelo.ProspeccaoInexistente`.
    """

    codigo: ClassVar[str] = "erro_de_investigacao"
    mensagem: ClassVar[str] = "A investigação não pôde ser feita."

    def __init__(self) -> None:
        super().__init__(self.mensagem)


class InvestigacaoInexistente(ErroInvestigacao):
    codigo = "investigacao_inexistente"
    mensagem = "Investigação original não encontrada."


class ConflitoAtualizacao(ErroInvestigacao):
    codigo = "conflito_atualizacao"
    mensagem = "A investigação não permite esta atualização com os limites informados."


class ProspeccaoNaoSelecionada(ErroInvestigacao):
    """Ainda não há candidatos escolhidos: não existe execução a começar."""

    codigo = "prospeccao_nao_selecionada"
    mensagem = "Escolha as empresas da prospecção antes de começar a investigação."


class OrcamentoJaConfirmado(ErroInvestigacao):
    """O orçamento da prospecção já foi confirmado com outros limites, e limites não mudam."""

    codigo = "orcamento_ja_confirmado"
    mensagem = (
        "O orçamento desta prospecção já foi confirmado com outros limites; "
        "nada foi alterado."
    )


class OrcamentoInvalido(ErroInvestigacao, ValueError):
    """Um limite falta, não é inteiro ou está fora da faixa."""

    codigo = "orcamento_invalido"
    mensagem = (
        "Orçamento inválido: informe ações e bytes a partir de 1 e tokens a partir de 0, "
        "em números inteiros."
    )


class SiteInvalido(ErroInvestigacao, ValueError):
    """Falta a identidade, há domínio inválido ou a quantidade está fora de 1 a 3."""

    codigo = "site_invalido"
    mensagem = "Site inválido: informe a empresa e de 1 a 3 domínios, sem caminho nem credencial."


class CandidatoNaoSelecionado(ErroInvestigacao, ValueError):
    """O site foi informado para quem não está entre os escolhidos da prospecção."""

    codigo = "candidato_nao_selecionado"
    mensagem = "Há site para uma empresa que não foi escolhida nesta prospecção."


class AlvoComContatoApagado(ErroInvestigacao):
    """Pediram para ler o site de um alvo com exclusão de contato em vigor (#477)."""

    codigo = "contato_apagado"
    mensagem = (
        "Uma empresa pedida teve os contatos apagados a pedido; "
        "desfaça a exclusão antes de ler o site de novo."
    )


class InvestigacaoJaIniciada(ErroInvestigacao):
    """Site novo para uma execução que já saiu de `na_fila`."""

    codigo = "investigacao_ja_iniciada"
    mensagem = "A investigação desta empresa já começou; o site não pode mais mudar."


class InvestigacaoIndisponivel(ErroInvestigacao):
    """Esta instância do app não tem a investigação ligada."""

    codigo = "investigacao_indisponivel"
    mensagem = "A investigação não está disponível nesta instalação."


# -------------------------------------------------------------------- o que a pessoa informa
def _limite(valor: object, minimo: int) -> None:
    if (
        isinstance(valor, bool)
        or not isinstance(valor, int)
        or not minimo <= valor <= MAIOR_LIMITE
    ):
        raise OrcamentoInvalido


@dataclass(frozen=True, slots=True)
class OrcamentoDaInvestigacao:
    """Os limites que a pessoa confirma, somados para a prospecção inteira.

    Não é o `orcamento` do QueryPlan, que conta registros lidos do catálogo. Zero ação ou zero
    byte é recusado: os limites não mudam depois de confirmados, e nada poderia ser lido.
    """

    acoes: int
    bytes: int
    tokens: int

    def __post_init__(self) -> None:
        _limite(self.acoes, 1)
        _limite(self.bytes, 1)
        _limite(self.tokens, 0)

    def como_dict(self) -> dict[str, int]:
        return {"acoes": self.acoes, "bytes": self.bytes, "tokens": self.tokens}


@dataclass(frozen=True, slots=True)
class SiteInformado:
    """O site de um candidato: a `identidade` dele na prévia e de 1 a 3 domínios.

    Cada domínio vira o registrável (`www.empresa.example` e `empresa.example` são o mesmo), e o
    repetido entra uma vez, na ordem em que apareceu.
    """

    identidade: str = field(repr=False)
    dominios: tuple[str, ...] = field(repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.identidade, str) or not self.identidade.strip():
            raise SiteInvalido
        if isinstance(self.dominios, str) or not isinstance(self.dominios, Sequence):
            raise SiteInvalido
        if not 1 <= len(self.dominios) <= LIMITE_DE_DOMINIOS:
            raise SiteInvalido
        try:
            dominios = [normalizar_recurso("dominio", d) for d in self.dominios]
        except IdentidadeInvalida:
            raise SiteInvalido from None
        object.__setattr__(self, "dominios", tuple(dict.fromkeys(dominios)))


@dataclass(frozen=True, slots=True)
class InicioDaInvestigacao:
    """`criada` indica apenas se o orçamento é novo."""

    prospecting_run_id: str
    orcamento: OrcamentoDaInvestigacao
    criada: bool
    sites_gravados: int = 0


def id_da_atualizacao(workspace_id: str, original: str, n: int) -> str:
    partes = json.dumps(
        [workspace_id, original, n], separators=(",", ":"), ensure_ascii=True
    )
    return "atu-" + hashlib.sha256(partes.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class InicioDaAtualizacao:
    prospecting_run_id: str
    investigation_run_id: str
    orcamento: OrcamentoDaInvestigacao
    criada: bool


@dataclass(frozen=True, slots=True)
class ExecucaoDaReanalise:
    investigation_run_id: str
    estado: str
    ofertas: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ReanaliseDaProspeccao:
    """`criada` diz se este pedido criou execução; as já abertas voltam na lista (#326)."""

    prospecting_run_id: str
    criada: bool
    execucoes: tuple[ExecucaoDaReanalise, ...]


@dataclass(frozen=True, slots=True)
class ConsultaDaInvestigacao:
    candidatos: int
    sugestao: OrcamentoDaInvestigacao
    ia_com_limite: bool
    confirmado: OrcamentoDaInvestigacao | None
    leitura_ativa: bool


def _exigir(condicao: bool) -> None:
    if not condicao:
        raise ValueError("Valor inválido no monitor da investigação.")


def _textos(*valores: object) -> bool:
    return all(isinstance(v, str) or v is None for v in valores)


# ----------------------------------------------------------------------------- o monitor
class Aguardando(StrEnum):
    """Por que a execução na fila não roda."""

    SITE = "site"
    CONFIRMACAO = "confirmacao"


class NaturezaDaParada(StrEnum):
    """Que tipo de fim foi. Nenhum deles reprova o Lead."""

    FIM_NORMAL = "fim_normal"
    LIMITE = "limite"
    PRECISA_DE_ACAO = "precisa_de_acao"
    PEDIDO = "pedido"
    ERRO = "erro"
    DESCONHECIDA = "desconhecida"


# As chaves são valores de `raio_x.orquestracao.CodigoDeParada`. `gate_impeditivo` fica de fora: o
# objetivo da investigação não tem gates, então esse código não ocorre aqui.
NATUREZA_POR_CODIGO: Final[Mapping[str, NaturezaDaParada]] = MappingProxyType(
    {
        "meta_atingida": NaturezaDaParada.FIM_NORMAL,
        "sem_pistas": NaturezaDaParada.FIM_NORMAL,
        "orcamento": NaturezaDaParada.LIMITE,
        "limite_de_passos": NaturezaDaParada.LIMITE,
        "fonte_indisponivel": NaturezaDaParada.PRECISA_DE_ACAO,
        "site_nao_respondeu": NaturezaDaParada.PRECISA_DE_ACAO,
        "nome_nao_resolvido": NaturezaDaParada.PRECISA_DE_ACAO,
        "reserva_expirada": NaturezaDaParada.PRECISA_DE_ACAO,
        "lease_expirado": NaturezaDaParada.PRECISA_DE_ACAO,
        "pausada": NaturezaDaParada.PEDIDO,
        "cancelada": NaturezaDaParada.PEDIDO,
        "erro": NaturezaDaParada.ERRO,
    }
)


@dataclass(frozen=True, slots=True)
class ParadaDaInvestigacao:
    """O código gravado na parada e a natureza dele; código novo é `desconhecida`, sem erro."""

    codigo: str

    def __post_init__(self) -> None:
        _exigir(isinstance(self.codigo, str))

    @property
    def natureza(self) -> NaturezaDaParada:
        return NATUREZA_POR_CODIGO.get(self.codigo, NaturezaDaParada.DESCONHECIDA)

    def como_dict(self) -> dict[str, str]:
        return {"codigo": self.codigo, "natureza": self.natureza.value}


@dataclass(frozen=True, slots=True)
class CandidatoDaInvestigacao:
    nome: str | None = field(repr=False)
    uf: str | None = field(repr=False)
    municipio: str | None = field(repr=False)
    identidade: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        _exigir(_textos(self.nome, self.uf, self.municipio, self.identidade))

    def como_dict(self) -> dict[str, str | None]:
        dados = {"nome": self.nome, "uf": self.uf, "municipio": self.municipio}
        if self.identidade is not None:
            dados["identidade"] = self.identidade
        return dados


@dataclass(frozen=True, slots=True)
class MetaDaInvestigacao:
    """Os campos do objetivo. `atingida` é `None` antes de a execução começar."""

    campos: tuple[str, ...]
    atingida: bool | None

    def __post_init__(self) -> None:
        _exigir(
            isinstance(self.campos, tuple)
            and all(isinstance(c, str) for c in self.campos)
        )
        _exigir(self.atingida is None or isinstance(self.atingida, bool))

    def como_dict(self) -> dict[str, Any]:
        return {"campos": list(self.campos), "atingida": self.atingida}


@dataclass(frozen=True, slots=True)
class UsoDaDimensao:
    """Uma dimensão do orçamento da prospecção; `gasto_desta` é a parte desta execução."""

    limite: int
    gasto: int
    gasto_desta: int
    reservado: int

    def __post_init__(self) -> None:
        _exigir(
            all(
                type(n) is int and n >= 0
                for n in (self.limite, self.gasto, self.gasto_desta, self.reservado)
            )
        )

    @property
    def restante(self) -> int:
        """Nunca negativo: um gasto acima do limite mostra zero."""
        return max(self.limite - self.gasto - self.reservado, 0)

    def como_dict(self) -> dict[str, int]:
        return {
            "limite": self.limite,
            "gasto": self.gasto,
            "gasto_desta": self.gasto_desta,
            "reservado": self.reservado,
            "restante": self.restante,
        }


@dataclass(frozen=True, slots=True)
class UsoDoOrcamento:
    """O uso por dimensão. O tempo não é cobrado: sai como `null`, "não medido"."""

    acoes: UsoDaDimensao
    bytes: UsoDaDimensao
    tokens: UsoDaDimensao
    fechado: bool

    def __post_init__(self) -> None:
        _exigir(
            all(
                isinstance(v, UsoDaDimensao)
                for v in (self.acoes, self.bytes, self.tokens)
            )
        )
        _exigir(isinstance(self.fechado, bool))

    def como_dict(self) -> dict[str, Any]:
        return {
            "acoes": self.acoes.como_dict(),
            "bytes": self.bytes.como_dict(),
            "tokens": self.tokens.como_dict(),
            "ms": None,
            "fechado": self.fechado,
        }


@dataclass(frozen=True, slots=True)
class Investigacao:
    """Uma InvestigationRun de origem `prospeccao`, como o monitor a mostra."""

    investigation_run_id: str
    prospecting_run_id: str
    estado: str
    candidato: CandidatoDaInvestigacao
    aguardando: Aguardando | None
    meta: MetaDaInvestigacao
    orcamento: UsoDoOrcamento | None
    parada: ParadaDaInvestigacao | None
    criada_em: str | None = None
    iniciada_em: str | None = None
    terminada_em: str | None = None
    analise: "AnaliseDoMonitor | None" = None
    # Estados e códigos fixos (#327); quem monta é `execucao.qualificacao`.
    qualificacao: Mapping[str, Any] | None = field(default=None, repr=False)
    # A meta da prospecção segura esta investigação na fila (#327).
    meta_atingida: bool = False

    def __post_init__(self) -> None:
        _exigir(
            all(
                isinstance(v, str)
                for v in (
                    self.investigation_run_id,
                    self.prospecting_run_id,
                    self.estado,
                )
            )
        )
        _exigir(_textos(self.criada_em, self.iniciada_em, self.terminada_em))
        _exigir(isinstance(self.candidato, CandidatoDaInvestigacao))
        _exigir(isinstance(self.meta, MetaDaInvestigacao))
        _exigir(isinstance(self.aguardando, Aguardando | None))
        _exigir(isinstance(self.meta_atingida, bool))
        _exigir(isinstance(self.orcamento, UsoDoOrcamento | None))
        _exigir(isinstance(self.parada, ParadaDaInvestigacao | None))
        _exigir(self.analise is None or hasattr(self.analise, "como_dict"))

    def como_dict(self) -> dict[str, Any]:
        """O bloco `investigacao` do contrato da #325; o id e o estado vão fora dele."""
        return {
            "candidato": self.candidato.como_dict(),
            "aguardando": None if self.aguardando is None else self.aguardando.value,
            "meta": self.meta.como_dict(),
            "orcamento": None if self.orcamento is None else self.orcamento.como_dict(),
            "parada": None if self.parada is None else self.parada.como_dict(),
            "analise": None if self.analise is None else self.analise.como_dict(),
            "qualificacao": None
            if self.qualificacao is None
            else dict(self.qualificacao),
            "meta_atingida": self.meta_atingida,
        }


@dataclass(frozen=True, slots=True)
class ResumoDaMeta:
    """A meta da prospecção contra o que está acionável agora (#327)."""

    meta: int
    unidades_acionaveis: int
    leads_acionaveis: int

    @property
    def atingida(self) -> bool:
        return self.unidades_acionaveis >= self.meta

    def como_dict(self) -> dict[str, Any]:
        return {
            "meta": self.meta,
            "unidades_acionaveis": self.unidades_acionaveis,
            "leads_acionaveis": self.leads_acionaveis,
            "atingida": self.atingida,
        }


@dataclass(frozen=True, slots=True)
class PaginaDeInvestigacoes:
    """Uma página da lista. `proximo` é o `depois` da página seguinte, ou `None` na última."""

    itens: tuple[Investigacao, ...]
    proximo: str | None
    total: int
    resumo_da_meta: ResumoDaMeta | None = None

    def __post_init__(self) -> None:
        _exigir(
            isinstance(self.itens, tuple)
            and all(isinstance(i, Investigacao) for i in self.itens)
        )
        _exigir(
            _textos(self.proximo)
            and type(self.total) is int
            and self.total >= len(self.itens)
        )


# -------------------------------------------------------------------------------- porta
class AnaliseDoMonitor(Protocol):
    """A projeção pública da análise (`analise_modelo.Analise`); este modelo só importa o núcleo."""

    def como_dict(self) -> dict[str, object]: ...


class PortaDaAnalise(Protocol):
    """A análise que a investigação concluída ganha (#414), conduzida pelo mesmo executor."""

    def pendente(self) -> str | None: ...

    def executar(self, run_id: str) -> None: ...

    def ler(self, investigation_run_id: str) -> AnaliseDoMonitor | None: ...

    def em_lote(self, investigacoes: Sequence[str]) -> "PortaDaAnalise":
        """A mesma porta, com as análises destas investigações já lidas, para uma leitura só."""
        ...

    def qualificacao_de(self, investigation_run_id: str) -> Mapping[str, Any]: ...

    def acionaveis(self, prospecting_run_id: str) -> tuple[int, int]: ...

    def reanalisar(
        self, prospecting_run_id: str, *, tokens: int
    ) -> ReanaliseDaProspeccao: ...


class PortaInvestigacao(Protocol):
    """O que a borda HTTP e o executor usam do serviço. Tudo vale para o Workspace do serviço."""

    def a_ler(self) -> int:
        """Investigações confirmadas, com site, que o consumidor vai ler."""
        ...

    def consultar(self, prospecting_run_id: str) -> ConsultaDaInvestigacao: ...

    def iniciar(
        self,
        prospecting_run_id: str,
        *,
        orcamento: OrcamentoDaInvestigacao,
        sites: Sequence[SiteInformado],
    ) -> InicioDaInvestigacao:
        """Confirma o orçamento e grava os sites; repetir com os mesmos limites não cria nada."""
        ...

    def reanalisar(
        self, prospecting_run_id: str, *, tokens: int
    ) -> ReanaliseDaProspeccao:
        """Cria a análise só das ofertas mudadas, sem rede; repetir não cria nada."""
        ...

    def atualizar(
        self,
        prospecting_run_id: str,
        investigation_run_id: str,
        *,
        orcamento: OrcamentoDaInvestigacao,
    ) -> InicioDaAtualizacao: ...

    def informar_sites(
        self, prospecting_run_id: str, sites: Sequence[SiteInformado]
    ) -> int:
        """Grava o site de execuções ainda `na_fila`; devolve quantos domínios novos entraram."""
        ...

    def listar(
        self, prospecting_run_id: str, *, depois: str | None, limite: int
    ) -> PaginaDeInvestigacoes: ...

    def ler(self, investigation_run_id: str) -> Investigacao | None: ...

    def pausar(self, investigation_run_id: str) -> Investigacao: ...

    def cancelar(self, investigation_run_id: str) -> Investigacao: ...

    def retomar(self, investigation_run_id: str) -> Investigacao: ...

    def proxima(self) -> str | None:
        """O id da próxima execução que pode rodar, ou `None`."""
        ...

    def executar(self, investigation_run_id: str) -> None: ...
