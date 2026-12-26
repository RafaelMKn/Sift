"""O pedido de reanálise (#326), como texto do escopo do primeiro item de cada execução.

A execução criada por um pedido não tem investigação própria: o escopo diz de que análise vêm as
páginas e os Claims, quais ofertas refazer e de qual pedido é o orçamento.
"""

import hashlib
import json
from dataclasses import asdict, dataclass

from raio_x.empresas import Alvo
from raio_x.oportunidades import OfertaAnalisada

_PREFIXO = "reanalise:"


@dataclass(frozen=True, slots=True, repr=False)
class Pedido:
    origem: str
    pedido: str
    alvo: Alvo
    ofertas: dict[str, str]  # oferta_id -> marca do conteúdo pedido


def marca(oferta: OfertaAnalisada) -> str:
    """Muda quando qualquer campo da oferta muda."""
    return hashlib.sha256(json.dumps(asdict(oferta)).encode()).hexdigest()


def orcamento_id(pedido: str) -> str:
    return _PREFIXO + pedido


def escrever_escopo(
    origem: str, pedido: str, alvo: Alvo, ofertas: dict[str, str]
) -> str:
    return _PREFIXO + json.dumps(
        [origem, pedido, alvo.tipo, alvo.id, ofertas], sort_keys=True
    )


def ler_escopo(escopo: str) -> Pedido | None:
    """`None` para o escopo da análise de uma investigação, que é o id dela."""
    if not escopo.startswith(_PREFIXO):
        return None
    origem, pedido, tipo, alvo_id, ofertas = json.loads(escopo[len(_PREFIXO) :])
    return Pedido(origem, pedido, Alvo(tipo, alvo_id), ofertas)
