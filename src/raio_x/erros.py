"""Base comum para as falhas esperadas do Sift, independente do transporte."""


class ErroSift(Exception):
    """Falha reconhecida pelo Sift; cada interface decide como apresentá-la."""


class ErroPersistencia(ErroSift):
    """Falha do armazenamento transacional. A mensagem nunca traz caminho nem valor gravado."""


class ConteudoVencido(ErroSift):
    """O descarte foi comprovado. Reanalisar depende de outra coleta."""

    codigo = "conteudo_vencido"


class ConteudoAusente(ErroPersistencia):
    codigo = "conteudo_ausente"


class ConteudoApagado(ConteudoAusente):
    """A página saiu por exclusão a pedido (#477). Não é um vencimento: ninguém relê por isso."""


class ConteudoIlegivel(ErroPersistencia):
    codigo = "conteudo_ilegivel"


class ConteudoAlterado(ErroPersistencia):
    codigo = "conteudo_alterado"


MARCADOR_DE_CONTATO_APAGADO = "[contato apagado]"
"""Entra no lugar do contato apagado a pedido (#477). A migração 0020 só aceita este texto."""

RESUMO_APAGADO = "0" * 48
"""Começo dos resumos apagados junto com o contato (#477); os gatilhos da 0020 só aceitam este."""

TRECHO_APAGADO = RESUMO_APAGADO + "0" * 16
"""Resumo do trecho que o pedido tirou de uma Evidence que era aberta. Ela fica restrita sem contar
para a fonte inteira (#200): quem a fechou foi o pedido, não a política."""


class ContatoApagado(ConteudoAusente):
    """O alvo teve os contatos apagados a pedido (#477): não aceita leitura nova nem contato.

    Herda de `ConteudoAusente` para o passo da análise encerrar com o código daqui.
    """

    codigo = "contato_apagado"


class ExclusaoRecusada(ErroSift, ValueError):
    """Exclusão ou liberação recusada antes de gravar. A mensagem não repete contato nem chave."""


class ExclusaoIncompleta(ErroPersistencia):
    """Parte já foi apagada e o resto falta: repetir o comando termina (#477, item 9)."""


class ReferenciaInexistente(ErroPersistencia):
    """A gravação aponta para uma entidade que não existe no Workspace informado."""


class ConflitoDeIdentidade(ErroPersistencia):
    """A chave já existe com outro conteúdo; o registro anterior foi preservado."""


class RegistroImutavel(ConflitoDeIdentidade):
    """Tentativa de reescrever um registro que só se acrescenta (por exemplo, FieldObservation)."""


class BancoOcupado(ErroPersistencia):
    """Outro escritor segurou o banco além do `busy_timeout`; nada foi gravado."""


class ErroBackup(ErroSift):
    """Backup ou restauração recusados; nada foi alterado no destino."""


class ExecucaoInvalida(ErroSift, ValueError):
    """Entrada recusada pelo contrato das execuções duráveis. A mensagem não repete o valor recebido."""


class TransicaoInvalida(ExecucaoInvalida):
    """O par de estados não está no contrato da máquina de estados da execução; nada foi gravado."""


class EstadoAnteriorDivergente(ErroPersistencia):
    """O estado gravado já não é o esperado por quem pediu a transição; nada foi gravado."""


class LeaseInvalido(ErroPersistencia):
    """Quem pediu não é o dono vigente do item: lease vencido, outro dono ou tentativa antiga; nada foi gravado."""
