"""Base comum para as falhas esperadas do Sift, independente do transporte."""


class ErroSift(Exception):
    """Falha reconhecida pelo Sift; cada interface decide como apresentá-la."""


class ErroPersistencia(ErroSift):
    """Falha do armazenamento transacional. A mensagem nunca traz caminho nem valor gravado."""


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
