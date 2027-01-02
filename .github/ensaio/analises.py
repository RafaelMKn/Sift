"""Lê pela API as análises de cada empresa e compara dois retratos.

Uso: python analises.py coletar URL RETRATO.json [EMPRESA.txt]
     python analises.py comparar ANTES.json DEPOIS.json
"""

import json
import sys
import urllib.request
from pathlib import Path
from urllib.parse import quote


def coletar(ler) -> list[dict]:
    """`ler(caminho)` devolve o JSON da API."""
    retrato = []
    for item in ler("/api/empresas")["itens"]:
        empresa = item["company_id"]
        nome = item.get("nome")
        nome = nome.get("valor") if isinstance(nome, dict) else nome
        dossie = ler(f"/api/empresas/{quote(empresa, safe=':')}/dossie")
        for oferta in dossie["ofertas"]:
            for analise in oferta["analises"]:
                retrato.append(
                    {
                        "empresa": empresa,
                        "nome": nome,
                        "oferta": oferta["oferta_id"],
                        "analise": analise["oportunidade_id"],
                        "fit_estado": analise["fit_estado"],
                        "fit_nota": analise["fit_nota"],
                    }
                )
    return sorted(retrato, key=lambda r: (r["empresa"], r["oferta"], r["analise"]))


def primeira_pontuada(retrato: list[dict]) -> dict:
    pontuadas = [
        r for r in retrato if r["fit_estado"] == "pontuado" and r["fit_nota"] == 7
    ]
    assert pontuadas, f"nenhuma análise com nota 7: {retrato}"
    return pontuadas[0]


def pela_http(url: str):
    def ler(caminho: str):
        with urllib.request.urlopen(url + caminho, timeout=60) as resposta:
            return json.load(resposta)

    return ler


def principal(argumentos: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if argumentos[0] == "coletar":
        retrato = coletar(pela_http(argumentos[1]))
        Path(argumentos[2]).write_text(
            json.dumps(retrato, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        for r in retrato:
            print(
                f"  {r['nome']}: análise {r['analise']}, fit {r['fit_estado']}, "
                f"nota {r['fit_nota']}"
            )
        escolhida = primeira_pontuada(retrato)
        print(f"{len(retrato)} análise(s); a tela conferida é a de {escolhida['nome']}")
        if len(argumentos) > 3:
            Path(argumentos[3]).write_text(escolhida["empresa"], encoding="utf-8")
        return 0
    antes, depois = (
        json.loads(Path(a).read_text(encoding="utf-8")) for a in argumentos[1:3]
    )
    if antes != depois:
        print("FALHOU: as análises mudaram")
        print("antes:", json.dumps(antes, ensure_ascii=False))
        print("depois:", json.dumps(depois, ensure_ascii=False))
        return 1
    primeira_pontuada(depois)
    print(
        f"OK: as mesmas {len(depois)} análise(s), com o mesmo número, estado e nota"
    )
    return 0


if __name__ == "__main__":
    sys.exit(principal(sys.argv[1:]))
