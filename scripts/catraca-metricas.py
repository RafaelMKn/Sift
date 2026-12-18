"""Aplica os pisos de qualidade aos relatórios gerados pelos plugins."""

import argparse
import json
from decimal import ROUND_DOWN, Decimal
from importlib import import_module
from pathlib import Path

comum = import_module("catraca-comum")
WEB = ("lines", "statements", "functions", "branches")


def percentual(cobertas, total):
    if not 0 <= cobertas <= total or not total:
        raise ValueError("relatório sem contagem válida de linhas")
    return (Decimal(100) * cobertas / total).quantize(
        Decimal("0.01"), rounding=ROUND_DOWN
    )


def medidas(formato, relatorio):
    if formato == "python":
        totais = relatorio["totals"]
        return {
            "Cobertura Python": percentual(
                totais["covered_lines"], totais["num_statements"]
            )
        }
    totais = relatorio["total"]
    return {
        nome: percentual(totais[nome]["covered"], totais[nome]["total"]) for nome in WEB
    }


def pisos(formato, texto):
    if formato == "python":
        return {"Cobertura Python": Decimal(texto.strip())}
    pares = dict(linha.split("=") for linha in texto.splitlines())
    return {nome: Decimal(pares[nome]) for nome in WEB}


def verificar(nome, medido, piso):
    resumo = f"{nome}: {medido}% (piso: {piso}%)."
    if medido < piso:
        print("Cobertura abaixo do piso.")
    if medido > piso:
        print("Cobertura melhorou: suba o piso.")
    return resumo


def cobertura(formato, relatorio, arquivo, base_git):
    limites = pisos(formato, arquivo.read_text(encoding="utf-8"))
    historico = comum.anterior(base_git, arquivo)
    medidas_atuais = medidas(formato, relatorio)
    if historico is not None:
        for nome, piso_anterior in pisos(formato, historico).items():
            if limites[nome] < piso_anterior:
                print(
                    f"{nome}: piso reduzido de {piso_anterior}% para {limites[nome]}%."
                )
                return 1
    resumo = [
        verificar(nome, medido, limites[nome])
        for nome, medido in medidas_atuais.items()
    ]
    comum.publicar(f"cobertura_{formato}", " ".join(resumo))
    return int(any(medido < limites[nome] for nome, medido in medidas_atuais.items()))


def duplicacao(relatorio, config, base_git):
    teto = json.loads(config.read_text(encoding="utf-8"))["threshold"]
    total = relatorio["statistics"]["total"]
    comum.publicar(
        "jscpd",
        f"jscpd: {total['percentage']:.4f}% ({total['duplicatedLines']}/{total['lines']} linhas); teto {teto:.4f}%.",
    )
    historico = comum.anterior(base_git, config)
    if historico is not None and teto > json.loads(historico)["threshold"]:
        print("O teto de duplicação não pode subir.")
        return 1
    return int(total["percentage"] > teto)


def linhas_alteradas(relatorio):
    total = relatorio["total_num_lines"]
    if total:
        percentual_diff = relatorio["total_percent_covered"]
        cobertas = total - relatorio["total_num_violations"]
        comum.publicar(
            "diff",
            f"diff-cover: {percentual_diff:.2f}% ({cobertas}/{total} linhas); mínimo 80%.",
        )
        # O relatório arredonda o percentual; o gate compara as contagens exatas.
        if 100 * cobertas < 80 * total:
            print("Cobertura das linhas alteradas abaixo de 80%.")
            return 1
    else:
        comum.publicar(
            "diff", "diff-cover: sem linhas Python alteradas com dados de cobertura."
        )
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("formato", choices=["python", "web", "diff", "jscpd"])
    parser.add_argument("relatorio", type=Path)
    parser.add_argument("limite", type=Path, nargs="?")
    parser.add_argument("--base-git")
    args = parser.parse_args()
    relatorio = json.loads(args.relatorio.read_text(encoding="utf-8"))
    if args.formato == "diff":
        return linhas_alteradas(relatorio)
    if args.limite is None:
        parser.error("informe o arquivo de limite")
    if args.formato == "jscpd":
        return duplicacao(relatorio, args.limite, args.base_git)
    return cobertura(args.formato, relatorio, args.limite, args.base_git)


if __name__ == "__main__":
    raise SystemExit(main())
