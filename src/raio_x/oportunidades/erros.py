"""Recusa tipada das oportunidades, com código fixo. Nenhuma mensagem repete o valor recebido."""

from enum import StrEnum

from raio_x.erros import ErroSift


class CodigoDeRecusa(StrEnum):
    ENTRADA_INVALIDA = "entrada_invalida"
    TEXTO_INVALIDO = "texto_invalido"
    DATA_INVALIDA = "data_invalida"
    FIT_INVALIDO = "fit_invalido"
    CLAIM_INVALIDO = "claim_invalido"
    CLAIM_SEM_EVIDENCIA = "claim_sem_evidencia"
    CLAIM_DIVERGENTE = "claim_divergente"
    CLAIM_FORA_DA_ENTRADA = "claim_fora_da_entrada"
    CLAIM_FORA_DA_OPORTUNIDADE = "claim_fora_da_oportunidade"
    CLAIM_AUSENTE = "claim_ausente"
    CLAIM_ALTERADO = "claim_alterado"
    WORKSPACE_DIVERGENTE = "workspace_divergente"
    ALVO_DIVERGENTE = "alvo_divergente"
    OFERTA_DIVERGENTE = "oferta_divergente"


_MENSAGENS: dict[CodigoDeRecusa, str] = {
    CodigoDeRecusa.ENTRADA_INVALIDA: "A entrada não segue o contrato.",
    CodigoDeRecusa.TEXTO_INVALIDO: "Há um texto ausente, vazio, longo demais ou que não é UTF-8.",
    CodigoDeRecusa.DATA_INVALIDA: "A data precisa ter fuso e não pode voltar no tempo.",
    CodigoDeRecusa.FIT_INVALIDO: "O Fit não segue a escala e os estados do contrato.",
    CodigoDeRecusa.CLAIM_INVALIDO: "Há um Claim ou uma evidência fora do contrato.",
    CodigoDeRecusa.CLAIM_SEM_EVIDENCIA: "Há um Claim observado ou estimado sem evidência que o sustente.",
    CodigoDeRecusa.CLAIM_DIVERGENTE: "O mesmo Claim veio com conteúdos diferentes.",
    CodigoDeRecusa.CLAIM_FORA_DA_ENTRADA: "Há uma citação de Claim que não está na entrada.",
    CodigoDeRecusa.CLAIM_FORA_DA_OPORTUNIDADE: "Há um Claim que a oportunidade não cita.",
    CodigoDeRecusa.CLAIM_AUSENTE: "Falta um Claim que a oportunidade cita.",
    CodigoDeRecusa.CLAIM_ALTERADO: "Um Claim citado mudou desde a oportunidade.",
    CodigoDeRecusa.WORKSPACE_DIVERGENTE: "A entrada traz registros de mais de um Workspace.",
    CodigoDeRecusa.ALVO_DIVERGENTE: "A entrada traz registros de mais de um alvo.",
    CodigoDeRecusa.OFERTA_DIVERGENTE: "O Fit é de outra oferta.",
}


class OportunidadeRecusada(ErroSift, ValueError):
    """A operação foi recusada inteira; não há resultado parcial."""

    def __init__(self, codigo: CodigoDeRecusa) -> None:
        self.codigo = codigo
        super().__init__(_MENSAGENS[codigo])
