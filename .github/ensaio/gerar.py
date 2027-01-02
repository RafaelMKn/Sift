"""Gera, com o código da versão anterior, um banco com análises antigas (IA falsa dos testes).

Uso: python gerar.py CODIGO SAIDA TRABALHO [CATALOGO]

CODIGO é a pasta do código da versão anterior (com src/ e tests/) e o app tem de estar parado.
É o mesmo mundo falso de tests/e2e/servidor_app.py --jornada: sites, DNS, IA e catálogo
sintéticos, sem chave e sem rede externa. Sem CATALOGO, publica o catálogo em
TRABALHO/catalogo (isso só funciona em Linux e macOS).
"""

import os
import socket
import sys
from pathlib import Path


def principal(argumentos: list[str]) -> int:
    codigo, saida, trabalho = (Path(a).resolve() for a in argumentos[:3])
    catalogo = Path(argumentos[3]).resolve() if len(argumentos) > 3 else None
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.path[:0] = [str(codigo / pasta) for pasta in ("tests", "src", "experiments")]
    os.chdir(codigo)
    import analises
    import jornada_completa_suporte as suporte

    import raio_x

    print("código usado:", Path(raio_x.__file__).resolve().parent)
    vigiar = suporte._vigiar_endereco

    def vigiar_o_que_existe(mp, externas, nome, endereco_de):
        if hasattr(socket.socket, nome):  # o Windows não tem sendmsg
            vigiar(mp, externas, nome, endereco_de)

    suporte._vigiar_endereco = vigiar_o_que_existe
    trabalho.mkdir(parents=True, exist_ok=True)
    with suporte.mundo(trabalho, catalogo) as fora, suporte.app(fora, saida) as c:
        suporte.configurar(c)
        p = suporte.prospectar(c)
        suporte.selecionar(c, p)
        suporte.confirmar_investigacao(c, p)
        suporte.esperar_investigacoes(c, fora, p)
        retrato = analises.coletar(lambda caminho: suporte.pedir(c, "GET", caminho))
        assert not fora.externas, fora.externas
    for linha in retrato:
        print(
            f"  {linha['nome']}: fit {linha['fit_estado']}, nota {linha['fit_nota']}"
        )
    analises.primeira_pontuada(retrato)
    print(f"banco gerado em {saida}: {len(retrato)} análise(s)")
    return 0


if __name__ == "__main__":
    sys.exit(principal(sys.argv[1:]))
