"""Limites sugeridos da investigação, lidos de `limites_investigacao.json` (#350).

Os números são hipótese, sem medição (ADR 0009), e o arquivo diz isso em `situacao`. A leitura
recusa JSON inválido, campo repetido, ausente ou desconhecido e número fora da faixa, com o nome do
campo e sem o valor. Mudar um número é um PR que altera o JSON e a `versao`.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from raio_x.erros import ExecucaoInvalida
from raio_x.execucao.investigacao_modelo import MAIOR_LIMITE, OrcamentoDaInvestigacao
from raio_x.execucao.prospeccao_modelo import MAX_SELECIONADOS
from raio_x.site.manifesto import LIMITE_DE_PAGINAS
from raio_x.site.transporte import Limites
from raio_x.orquestracao import ConfiguracaoInvalida
from raio_x.orquestracao.configuracao import conferir_campos, inteiro_positivo, secao

__all__ = ["CAMINHO_PADRAO", "LimitesDaInvestigacao"]

CAMINHO_PADRAO: Final = Path(__file__).with_name("limites_investigacao.json")
_HIPOTESE: Final = "hipotese"


def _inteiro_ou_zero(caminho: str, valor: object) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 0:
        raise ConfiguracaoInvalida(f"{caminho} deve ser um inteiro maior ou igual a 0.")
    return valor


@dataclass(frozen=True, slots=True)
class LimitesDaInvestigacao:
    """Quanto se sugere gastar por candidato e quanto uma leitura de site pode gastar."""

    versao: str
    acoes_por_candidato: int
    tokens_com_teto_de_saida: int
    tokens_sem_teto_de_saida: int
    paginas_por_site: int
    bytes_por_site: int

    def __post_init__(self) -> None:
        # Mesmo na seleção máxima, a sugestão deve caber no INTEGER do banco.
        teto = MAIOR_LIMITE // MAX_SELECIONADOS
        for campo, valor, maximo in (
            ("por_candidato.acoes", self.acoes_por_candidato, teto),
            (
                "por_candidato.tokens_com_teto_de_saida",
                self.tokens_com_teto_de_saida,
                teto,
            ),
            (
                "por_candidato.tokens_sem_teto_de_saida",
                self.tokens_sem_teto_de_saida,
                0,
            ),
            ("por_site.paginas", self.paginas_por_site, LIMITE_DE_PAGINAS),
            ("por_site.bytes", self.bytes_por_site, Limites().max_bytes_por_execucao),
        ):
            if valor > maximo:
                raise ConfiguracaoInvalida(f"{campo} excede o limite.")

    @classmethod
    def carregar(cls, dados: Mapping[str, Any]) -> "LimitesDaInvestigacao":
        dados = secao("limites", dados)
        conferir_campos(
            "limites", dados, ("versao", "situacao", "por_candidato", "por_site")
        )
        versao = dados["versao"]
        if not isinstance(versao, str) or not versao.strip():
            raise ConfiguracaoInvalida("versao deve ser um texto não vazio.")
        if dados["situacao"] != _HIPOTESE:
            raise ConfiguracaoInvalida(f"situacao deve ser {_HIPOTESE}.")
        candidato = secao("por_candidato", dados["por_candidato"])
        com_teto, sem_teto = "tokens_com_teto_de_saida", "tokens_sem_teto_de_saida"
        conferir_campos("por_candidato", candidato, ("acoes", com_teto, sem_teto))
        site = secao("por_site", dados["por_site"])
        conferir_campos("por_site", site, ("paginas", "bytes"))
        return cls(
            versao=versao,
            acoes_por_candidato=inteiro_positivo(
                "por_candidato.acoes", candidato["acoes"]
            ),
            tokens_com_teto_de_saida=_inteiro_ou_zero(
                f"por_candidato.{com_teto}", candidato[com_teto]
            ),
            tokens_sem_teto_de_saida=_inteiro_ou_zero(
                f"por_candidato.{sem_teto}", candidato[sem_teto]
            ),
            paginas_por_site=inteiro_positivo("por_site.paginas", site["paginas"]),
            bytes_por_site=inteiro_positivo("por_site.bytes", site["bytes"]),
        )

    @classmethod
    def ler(cls, caminho: Path = CAMINHO_PADRAO) -> "LimitesDaInvestigacao":
        """Lê os limites de um arquivo JSON (o versionado, por padrão)."""
        try:
            texto = caminho.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            raise ConfiguracaoInvalida(
                "Não foi possível ler o arquivo de limites da investigação."
            ) from None
        try:
            dados = json.loads(texto, object_pairs_hook=_sem_repeticao)
        except (ValueError, RecursionError):
            raise ConfiguracaoInvalida(
                "O arquivo de limites da investigação não é um JSON válido ou repete um campo."
            ) from None
        return cls.carregar(dados)

    def sugestao(
        self, candidatos: int, *, ia_com_teto_de_saida: bool
    ) -> OrcamentoDaInvestigacao:
        """O orçamento sugerido para `candidatos` escolhidos, com um site por candidato."""
        if (
            isinstance(candidatos, bool)
            or not isinstance(candidatos, int)
            or candidatos < 1
        ):
            raise ExecucaoInvalida("candidatos deve ser um inteiro maior ou igual a 1.")
        tokens = (
            self.tokens_com_teto_de_saida
            if ia_com_teto_de_saida
            else self.tokens_sem_teto_de_saida
        )
        return OrcamentoDaInvestigacao(
            acoes=self.acoes_por_candidato * candidatos,
            bytes=self.bytes_por_site * candidatos,
            tokens=tokens * candidatos,
        )


def _sem_repeticao(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    objeto = dict(pares)
    if len(objeto) != len(pares):
        raise ValueError("campo repetido")
    return objeto
