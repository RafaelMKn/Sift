"""Recusa tipada das listas, com código fixo. Nenhuma mensagem repete o valor recebido."""

from enum import StrEnum

from raio_x.erros import ErroSift


class CodigoDeRecusa(StrEnum):
    ENTRADA_INVALIDA = "entrada_invalida"
    DATA_INVALIDA = "data_invalida"
    TELEFONE_INVALIDO = "telefone_invalido"
    EMAIL_INVALIDO = "email_invalido"
    DOMINIO_INVALIDO = "dominio_invalido"
    WORKSPACE_DIVERGENTE = "workspace_divergente"
    LISTA_DIVERGENTE = "lista_divergente"
    OFERTA_DIVERGENTE = "oferta_divergente"
    ID_REPETIDO = "id_repetido"
    VINCULO_AUSENTE = "vinculo_ausente"
    SITUACAO_DIVERGENTE = "situacao_divergente"
    LEAD_BLOQUEADO = "lead_bloqueado"


_MENSAGENS: dict[CodigoDeRecusa, str] = {
    CodigoDeRecusa.ENTRADA_INVALIDA: "A entrada não segue o contrato.",
    CodigoDeRecusa.DATA_INVALIDA: "A data precisa ter fuso e não pode voltar no tempo.",
    CodigoDeRecusa.TELEFONE_INVALIDO: "Telefone inválido: informe o número com DDD ou com + e o país.",
    CodigoDeRecusa.EMAIL_INVALIDO: "E-mail inválido.",
    CodigoDeRecusa.DOMINIO_INVALIDO: "Domínio inválido: informe só o nome de domínio.",
    CodigoDeRecusa.WORKSPACE_DIVERGENTE: "A entrada traz registros de mais de um Workspace.",
    CodigoDeRecusa.LISTA_DIVERGENTE: "O registro é de outra lista.",
    CodigoDeRecusa.OFERTA_DIVERGENTE: "A oferta não é a da lista.",
    CodigoDeRecusa.ID_REPETIDO: "Este id já é de outro registro.",
    CodigoDeRecusa.VINCULO_AUSENTE: "O alvo não está na lista.",
    CodigoDeRecusa.SITUACAO_DIVERGENTE: "O mesmo alvo e oferta vieram com situações diferentes.",
    CodigoDeRecusa.LEAD_BLOQUEADO: "Há Lead bloqueado no pedido; nenhuma entrega foi registrada.",
}


class MotivoDoLeadBloqueado(StrEnum):
    BLOQUEIO_ATIVO = "bloqueio_ativo"
    CONTATO_NAO_CONFERIDO = "contato_nao_conferido"


class ListaRecusada(ErroSift, ValueError):
    """A operação foi recusada inteira; não há resultado parcial."""

    def __init__(self, codigo: CodigoDeRecusa) -> None:
        self.codigo = codigo
        super().__init__(_MENSAGENS[codigo])


class LeadsBloqueados(ListaRecusada):
    """Entrega recusada. `leads` são `(tipo, id, escopo, motivo)`, sem contato nem bloqueio."""

    def __init__(
        self, leads: tuple[tuple[str, str, str, MotivoDoLeadBloqueado], ...]
    ) -> None:
        super().__init__(CodigoDeRecusa.LEAD_BLOQUEADO)
        self.leads = leads
