"""Sobe o app, confirma a investigação e para no meio de uma etapa (#56).

Roda em processo próprio, que o teste mata: a queda não passa por nenhum `finally`.
"""

import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import jornada_completa_suporte as suporte  # noqa: E402

# Onde cada etapa para: no pedido da página inicial da 2ª empresa ou no Fit dela.
PARADAS = ("leitura", "fit")


def _parar_em(fora: suporte.Mundo, etapa: str, marca: Path) -> None:
    def parar() -> None:
        visto = {"pedidos": list(fora.pedidos), "ia": [t for t, _ in fora.ia.pedidos]}
        parcial = marca.with_suffix(".parcial")
        parcial.write_text(json.dumps(visto), encoding="utf-8")
        parcial.replace(marca)
        threading.Event().wait()

    if etapa == "leitura":

        class Pedidos(list):
            def append(self, pedido):
                super().append(pedido)
                if pedido == (suporte.DOMINIO[suporte.REPROVADA], "/"):
                    parar()

        fora.site.pedidos = Pedidos()
        return
    fit, chamadas = fora._fit, []

    def parar_no_segundo(sistema: str, usuario: str) -> str:
        chamadas.append(1)
        if len(chamadas) == 2:
            parar()
        return fit(sistema, usuario)

    fora._fit = parar_no_segundo


def main(etapa: str, pasta: str, catalogo: str, saida: str, p: str, marca: str) -> None:
    with suporte.mundo(Path(pasta), Path(catalogo)) as fora:
        _parar_em(fora, etapa, Path(marca))
        with suporte.app(fora, Path(saida)) as c:
            suporte.confirmar_investigacao(c, p)
            suporte.esperar_investigacoes(c, fora, p)
    sys.exit("a investigação terminou sem parar")


if __name__ == "__main__":
    main(*sys.argv[1:])
