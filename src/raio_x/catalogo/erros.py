"""Erros do catálogo. Nenhuma mensagem repete o valor de um campo recusado."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from raio_x.erros import ErroSift


class ErroCatalogo(ErroSift):
    """Base das falhas esperadas do catálogo."""


class CatalogoIndisponivel(ErroCatalogo):
    """A plataforma não oferece a trava de arquivo (`fcntl.flock`) que a publicação exige."""


class ParametroInvalido(ErroCatalogo, ValueError):
    """Argumento de consulta, poda ou abertura fora do contrato."""


class SemVersaoAtual(ErroCatalogo):
    """Não há ponteiro `ATUAL`: nenhuma versão foi publicada nesta pasta."""


class VersaoIncompleta(ErroCatalogo):
    """A versão não passou na conferência do manifesto; nenhum dado dela é devolvido."""


class ReversaoImpossivel(ErroCatalogo):
    """Não existe versão anterior válida para onde apontar o `ATUAL`."""


@dataclass(frozen=True)
class Problema:
    """Uma recusa do lote: código estável, posição (1 = primeiro registro) e campo."""

    codigo: str
    tabela: str
    linha: int | None = None
    campo: str | None = None

    def __str__(self) -> str:
        onde = f" linha {self.linha}" if self.linha is not None else ""
        campo = f" campo {self.campo}" if self.campo else ""
        return f"{self.tabela}{onde}{campo}: {self.codigo}"


class LoteRecusado(ErroCatalogo):
    """O lote não passou na validação; nada foi gravado.

    `problemas` guarda no máximo `MAX_PROBLEMAS`; `total_de_problemas` conta todos.
    """

    MAX_PROBLEMAS = 50

    def __init__(self, problemas: list[Problema], total: int | None = None) -> None:
        self.problemas = tuple(problemas[: self.MAX_PROBLEMAS])
        self.total_de_problemas = len(problemas) if total is None else total
        resumo = "; ".join(str(p) for p in self.problemas[:10])
        super().__init__(
            f"Lote recusado ({self.total_de_problemas} problema(s)): {resumo}"
        )


class PublicacaoFalhou(ErroCatalogo):
    """Uma etapa da publicação falhou; o `ATUAL` anterior continua valendo.

    `restos` lista o que a limpeza não conseguiu remover (versão incompleta ou
    pasta de staging criadas por esta publicação).
    """

    def __init__(
        self, etapa: str, causa: BaseException, restos: tuple[Path, ...] = ()
    ) -> None:
        self.etapa = etapa
        self.restos = restos
        mensagem = f"Publicação falhou na etapa {etapa}: {causa}. O ATUAL anterior foi preservado."
        if restos:
            lista = ", ".join(str(r) for r in restos)
            mensagem += f" Não foi removido: {lista}."
        super().__init__(mensagem)
