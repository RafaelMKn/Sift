"""Campos extraídos e comparação com o gabarito (sem dependências opcionais)."""


class ExtracaoFalhou(ValueError):
    """O corpo não pôde ser lido como HTML."""


CAMPOS = ("titulo", "descricao", "nome", "email", "telefone", "tipo_schema", "nome_og")


def normalizar(valor: object) -> str:
    return " ".join(str(valor).split())


def comparar(
    extraido: dict[str, list[str]], gabarito: dict[str, list[str]]
) -> tuple[int, int, int]:
    """(acertos, extraídos nos campos do gabarito, itens do gabarito)."""
    esperados = {
        (c, normalizar(v).casefold()) for c, vs in gabarito.items() for v in vs
    }
    obtidos = {
        (c, normalizar(v).casefold()) for c in gabarito for v in extraido.get(c, [])
    }
    return len(esperados & obtidos), len(obtidos), len(esperados)
