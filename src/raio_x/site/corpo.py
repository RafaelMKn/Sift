"""Corpo da resposta com a expansão limitada: descomprime em passos pequenos (#169).

O `httpx` decodifica o trecho inteiro antes de devolvê-lo, então um corpo de poucos KB que
expande para centenas de MB (bomba de compressão) é alocado de uma vez, antes de qualquer contador
poder parar a leitura. Aqui a leitura vem dos bytes transferidos (`Response.iter_raw`) e cada
chamada ao descompressor devolve no máximo `PASSO` bytes: quem consome conta o que recebe e
interrompe ao esgotar o saldo, e o que ainda não foi expandido nunca é alocado.

Só `gzip` e `deflate` (o pedido anuncia só esses dois). Um `gzip` de vários membros é lido até o
fim (o corpo é a concatenação deles). Qualquer outra codificação, uma lista delas, um fluxo
corrompido ou incompleto, ou dados que sobram depois do fim do fluxo (e não são outro membro
`gzip` válido) levantam `CorpoIlegivel`, sem repetir o conteúdo.
"""

import zlib
from collections.abc import Iterable, Iterator

import httpx

PASSO = 64 * 1024  # saída máxima por chamada ao descompressor.
ACEITAS = "gzip, deflate"  # valor do `Accept-Encoding` do pedido.
IDENTIDADE = "identity"
_JANELAS = {"gzip": 16 + zlib.MAX_WBITS, "deflate": zlib.MAX_WBITS}
_ALIAS = {"x-gzip": "gzip"}


class CorpoIlegivel(ValueError):
    """Codificação que não dá para limitar, ou corpo comprimido corrompido ou incompleto."""


def codificacao(cabecalhos: httpx.Headers) -> str:
    """`gzip`, `deflate` ou `identity`; o resto não se limita e levanta `CorpoIlegivel`."""
    declarado: str = cabecalhos.get("content-encoding", "")
    nomes = [
        _ALIAS.get(n, n)
        for n in (v.strip().lower() for v in declarado.split(","))
        if n and n != IDENTIDADE
    ]
    if not nomes:
        return IDENTIDADE
    if len(nomes) > 1 or nomes[0] not in _JANELAS:
        raise CorpoIlegivel("codificação do corpo não suportada.")
    return nomes[0]


def expandir(brutos: Iterable[bytes], nome: str) -> Iterator[bytes]:
    """Devolve o corpo em pedaços de até `PASSO` bytes (`identity` repassa os pedaços como vêm)."""
    if nome == IDENTIDADE:
        yield from brutos
        return
    descompressor = _Descompressor(nome)
    for dados in brutos:
        yield from descompressor.alimentar(dados)
    descompressor.concluir()


class _Descompressor:
    def __init__(self, nome: str) -> None:
        self._nome = nome
        self._z = zlib.decompressobj(_JANELAS[nome])
        self._recebeu = False
        self._visto = False

    def alimentar(self, dados: bytes) -> Iterator[bytes]:
        self._recebeu = self._recebeu or bool(dados)
        try:
            yield from self._drenar(dados)
        except zlib.error:
            if self._nome != "deflate" or self._visto:
                raise CorpoIlegivel("corpo comprimido corrompido.") from None
            # `deflate` sem o cabeçalho zlib (fluxo cru da RFC 1951): muito servidor manda assim.
            self._z = zlib.decompressobj(-zlib.MAX_WBITS)
            try:
                yield from self._drenar(dados)
            except zlib.error:
                raise CorpoIlegivel("corpo comprimido corrompido.") from None
        self._visto = True

    def _drenar(self, dados: bytes) -> Iterator[bytes]:
        pendente = dados
        while True:
            if self._z.eof:
                if not pendente:
                    return
                self._abrir_outro_membro()
            saida = self._z.decompress(pendente, PASSO)
            if saida:
                yield saida
            pendente = self._z.unused_data if self._z.eof else self._z.unconsumed_tail
            if not self._z.eof and not pendente and len(saida) < PASSO:
                return

    def _abrir_outro_membro(self) -> None:
        """Dados depois do fim de um fluxo: em `gzip`, o próximo membro (RFC 1952, 2.2).

        Um `gzip` pode juntar vários membros e o corpo é a concatenação deles. `deflate` tem um
        fluxo só, e o que sobrar depois do fim dele (ou depois de um membro `gzip`, se não for
        outro membro válido) não é corpo: o leitor devolve `corpo_ilegivel`, não um corpo parcial.
        """
        if self._nome != "gzip":
            raise CorpoIlegivel("dados depois do fim do corpo comprimido.")
        self._z = zlib.decompressobj(_JANELAS["gzip"])

    def concluir(self) -> None:
        """Fluxo que acabou antes do fim do bloco comprimido não passa como corpo válido."""
        if self._recebeu and not self._z.eof:
            raise CorpoIlegivel("corpo comprimido incompleto.")
