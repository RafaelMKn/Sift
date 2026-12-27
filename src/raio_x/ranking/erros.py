"""Recusa tipada do ranking, com código fixo. Nenhuma mensagem repete o valor recebido."""

from enum import StrEnum

from raio_x.erros import ErroSift


class CodigoDeRecusa(StrEnum):
    ENTRADA_INVALIDA = "entrada_invalida"
    VALOR_INVALIDO = "valor_invalido"
    PESOS_INVALIDOS = "pesos_invalidos"
    PESOS_SEM_APLICACAO = "pesos_sem_aplicacao"
    CONFIGURACAO_INVALIDA = "configuracao_invalida"
    COMPONENTE_NAO_APLICAVEL = "componente_nao_aplicavel"
    CANDIDATO_DIVERGENTE = "candidato_divergente"
    VERSAO_DIVERGENTE = "versao_divergente"
    WORKSPACE_DIVERGENTE = "workspace_divergente"
    LINHA_ADULTERADA = "linha_adulterada"


_MENSAGENS: dict[CodigoDeRecusa, str] = {
    CodigoDeRecusa.ENTRADA_INVALIDA: "A entrada não segue o contrato.",
    CodigoDeRecusa.VALOR_INVALIDO: "O valor de um componente precisa ser um Decimal de 0 a 100, com até 4 casas.",
    CodigoDeRecusa.PESOS_INVALIDOS: "Os pesos precisam ser inteiros, não negativos e somar 100.",
    CodigoDeRecusa.PESOS_SEM_APLICACAO: "Nenhum componente com peso se aplica a estes candidatos.",
    CodigoDeRecusa.CONFIGURACAO_INVALIDA: "O arquivo de pesos não segue o contrato.",
    CodigoDeRecusa.COMPONENTE_NAO_APLICAVEL: "Há valor de ICP opcional para um ICP sem critério opcional.",
    CodigoDeRecusa.CANDIDATO_DIVERGENTE: "O mesmo candidato veio com conteúdos diferentes.",
    CodigoDeRecusa.VERSAO_DIVERGENTE: "Há candidatos de versões diferentes do ICP ou da política de qualificação.",
    CodigoDeRecusa.WORKSPACE_DIVERGENTE: "A entrada traz registros de mais de um Workspace.",
    CodigoDeRecusa.LINHA_ADULTERADA: "O que está gravado não confere com o contrato.",
}


class RankingRecusado(ErroSift, ValueError):
    """A operação foi recusada inteira; não há resultado parcial."""

    def __init__(self, codigo: CodigoDeRecusa) -> None:
        self.codigo = codigo
        super().__init__(_MENSAGENS[codigo])


def exigir(
    vale: bool, codigo: CodigoDeRecusa = CodigoDeRecusa.ENTRADA_INVALIDA
) -> None:
    if not vale:
        raise RankingRecusado(codigo)
