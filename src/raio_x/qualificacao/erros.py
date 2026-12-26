"""Recusa tipada da qualificação, com código fixo. Nenhuma mensagem repete o valor recebido."""

from enum import StrEnum

from raio_x.erros import ErroSift


class CodigoDeRecusa(StrEnum):
    ENTRADA_INVALIDA = "entrada_invalida"
    DATA_INVALIDA = "data_invalida"
    FIT_INVALIDO = "fit_invalido"
    ICP_INVALIDO = "icp_invalido"
    POLITICA_INVALIDA = "politica_invalida"
    CRITERIO_FORA_DO_ICP = "criterio_fora_do_icp"
    CRITERIO_DIVERGENTE = "criterio_divergente"
    REFERENCIA_DIVERGENTE = "referencia_divergente"
    WORKSPACE_DIVERGENTE = "workspace_divergente"
    OFERTA_DIVERGENTE = "oferta_divergente"
    MARCA_INVALIDA = "marca_invalida"
    VERSAO_INATIVA = "versao_inativa"
    LINHA_ADULTERADA = "linha_adulterada"


_MENSAGENS: dict[CodigoDeRecusa, str] = {
    CodigoDeRecusa.ENTRADA_INVALIDA: "A entrada não segue o contrato.",
    CodigoDeRecusa.DATA_INVALIDA: "A data precisa ter fuso e a validade não pode ser anterior ao instante.",
    CodigoDeRecusa.FIT_INVALIDO: "O Fit não segue a escala 0, 1, 3, 7 e 10.",
    CodigoDeRecusa.ICP_INVALIDO: "O ICP não segue o contrato.",
    CodigoDeRecusa.POLITICA_INVALIDA: "A política de qualificação não segue o contrato.",
    CodigoDeRecusa.CRITERIO_FORA_DO_ICP: "Há um critério avaliado que o ICP não tem.",
    CodigoDeRecusa.CRITERIO_DIVERGENTE: "O mesmo critério veio com avaliações diferentes.",
    CodigoDeRecusa.REFERENCIA_DIVERGENTE: "A mesma referência veio com marcas diferentes.",
    CodigoDeRecusa.WORKSPACE_DIVERGENTE: "A entrada traz registros de mais de um Workspace.",
    CodigoDeRecusa.OFERTA_DIVERGENTE: "Há um dado de outra oferta.",
    CodigoDeRecusa.MARCA_INVALIDA: "Para gravar, a marca de cada referência precisa ser um SHA-256.",
    CodigoDeRecusa.VERSAO_INATIVA: "O ICP ou a política não é a versão ativa do Workspace.",
    CodigoDeRecusa.LINHA_ADULTERADA: "O que está gravado não confere com as regras ou com o próprio conteúdo.",
}


class QualificacaoRecusada(ErroSift, ValueError):
    """A operação foi recusada inteira; não há resultado parcial."""

    def __init__(self, codigo: CodigoDeRecusa) -> None:
        self.codigo = codigo
        super().__init__(_MENSAGENS[codigo])
