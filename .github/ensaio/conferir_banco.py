"""Confere os bancos SQLite de uma pasta de dados, só para leitura.

Uso: python conferir_banco.py SAIDA [antes]

"antes": banco da versão anterior (migração 0021 aplicada, 0022 não).
Sem "antes": exige a 0022 aplicada.
"""

import sqlite3
import sys
from pathlib import Path


def principal(argumentos: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    pasta = Path(argumentos[0]).resolve() / "banco"
    antes = "antes" in argumentos[1:]
    falhas = []
    versoes: list[str] = []
    bancos = sorted(pasta.glob("*.sqlite3"))
    for banco in bancos:
        conexao = sqlite3.connect(banco.as_uri() + "?mode=ro", uri=True)
        try:
            integridade = [
                linha[0] for linha in conexao.execute("PRAGMA integrity_check")
            ]
            chaves = conexao.execute("PRAGMA foreign_key_check").fetchall()
            print(
                f"{banco.name}: integrity_check = {'; '.join(integridade)}; "
                f"foreign_key_check = {len(chaves)} linha(s)"
            )
            if integridade != ["ok"] or chaves:
                falhas.append(f"{banco.name} com problema")
            if banco.name == "sift.sqlite3":
                versoes = [
                    v
                    for (v,) in conexao.execute(
                        "SELECT versao FROM schema_migracao ORDER BY versao"
                    )
                ]
        finally:
            conexao.close()
    ultimas = ", ".join(versoes[-2:]) or "nenhuma"
    print(f"migrações em sift.sqlite3: {len(versoes)}; últimas: {ultimas}")
    tem = {v[:4] for v in versoes}
    if antes:
        if "0021" not in tem or "0022" in tem:
            falhas.append("esperado banco na migração 0021, sem a 0022")
    elif "0022" not in tem:
        falhas.append("a migração 0022 não consta como aplicada")
    if falhas:
        print("FALHOU:", "; ".join(falhas))
        return 1
    print("OK: banco íntegro e na migração " + ("0021" if antes else "0022"))
    return 0


if __name__ == "__main__":
    sys.exit(principal(sys.argv[1:]))
