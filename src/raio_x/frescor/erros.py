"""Recusas da política de frescor. Nenhuma mensagem repete o valor recebido."""

from raio_x.erros import ErroSift

_MOTIVOS = {
    "fonte_desconhecida": "A política da fonte não está na tabela de origens.",
    "campo_fora_do_formato": "O campo precisa estar no formato [a-z][a-z0-9_]*.",
    "fonte_fora_do_formato": "A fonte precisa estar no formato [a-z][a-z0-9_]*.",
    "instante_invalido": "A coleta e o agora precisam ser data e hora.",
    "instante_sem_fuso": "A coleta e o agora precisam ter fuso horário.",
    "instante_fora_do_intervalo": "O instante ou o vencimento sai do intervalo de datas.",
    "coleta_no_futuro": "A coleta não pode ser posterior ao agora.",
}


class ConfiguracaoDeFrescorInvalida(ErroSift, ValueError):
    """Configuração recusada; a mensagem nomeia o campo."""


class FrescorRecusado(ErroSift, ValueError):
    """Pedido recusado; `codigo` é fixo e faz parte do contrato."""

    def __init__(self, codigo: str) -> None:
        super().__init__(_MOTIVOS[codigo])
        self.codigo = codigo
