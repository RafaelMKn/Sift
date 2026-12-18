"""Verifica inventário, configuração efetiva e crescimento da lista estrita."""

import argparse
import os
import subprocess
import sys
from io import StringIO
from pathlib import Path

from mypy.main import process_options

RAIZ = Path(__file__).resolve().parents[1]
LISTA = Path("qualidade/mypy-estritos.txt")
# Inventário fechado de módulos que já existiam na implantação do EF.05.
LEGADOS = frozenset(
    f"raio_x{nome}"
    for nome in (
        "",
        ".__main__",
        ".analise",
        ".cli",
        ".coleta",
        ".contatos",
        ".db",
        ".db.importar",
        ".db.migracoes",
        ".db.seed",
        ".exportar",
        ".guardrails_crawl",
        ".guardrails_lead",
        ".guardrails_url",
        ".lotes",
        ".pipeline",
        ".portfolio",
        ".verificacao_evidencia",
        ".zona_abertura",
    )
)


def modulos(texto: str) -> set[str]:
    nomes = [
        linha for raw in texto.splitlines() if (linha := raw.split("#", 1)[0].strip())
    ]
    if len(nomes) != len(set(nomes)) or any(
        not nome.startswith("raio_x.")
        and nome != "raio_x"
        or not all(parte.isidentifier() for parte in nome.split("."))
        for nome in nomes
    ):
        raise ValueError(
            "Liste nomes completos de módulos de raio_x, sem curingas ou duplicatas."
        )
    return set(nomes)


def lista_da_main() -> set[str] | None:
    resultado = subprocess.run(  # noqa: S603 — argumentos fixos e ref local; sem rede.
        ["git", "show", f"origin/main:{LISTA.as_posix()}"],  # noqa: S607 — Git vem do PATH.
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    return modulos(resultado.stdout) if resultado.returncode == 0 else None


def verificar_config(config: Path, estritos: set[str]) -> list[str]:
    diagnosticos = StringIO()
    # Usa a interpretação do próprio mypy, inclusive a prioridade dos overrides.
    fontes, opcoes = process_options(
        ["--config-file", str(config), "src/raio_x"],
        stderr=diagnosticos,
        stdout=diagnosticos,
    )
    if mensagem := diagnosticos.getvalue().strip():
        return [mensagem]
    _, strict = process_options(["--config-file=", "--strict", "-c", "pass"])
    _, gradual = process_options(["--config-file=", "-c", "pass"])
    flags = (
        "disallow_any_generics",
        "disallow_subclassing_any",
        "disallow_untyped_calls",
        "disallow_untyped_defs",
        "disallow_incomplete_defs",
        "check_untyped_defs",
        "disallow_untyped_decorators",
        "warn_redundant_casts",
        "warn_unused_ignores",
        "warn_return_any",
        "implicit_reexport",
        "strict_equality",
        "extra_checks",
    )
    erros = []
    if "pydantic.mypy" not in opcoes.plugins:
        erros.append("Ative o plugin pydantic.mypy.")
    if opcoes.exclude:
        erros.append("Não exclua módulos do pacote no mypy.ini.")
    for nome in sorted({fonte.module for fonte in fontes} - estritos - LEGADOS):
        erros.append(f"Módulo novo fora da lista estrita: {nome}")
    for nome in sorted(estritos):
        modulo = opcoes.clone_for_module(nome)
        divergencias = [
            flag for flag in flags if getattr(modulo, flag) != getattr(strict, flag)
        ]
        divergencias += [
            flag
            for flag in (
                "ignore_errors",
                "ignore_missing_imports",
                "follow_imports",
                "strict_optional",
                "disabled_error_codes",
            )
            if getattr(modulo, flag) != getattr(gradual, flag)
        ]
        if divergencias:
            erros.append(
                f"Configuração não estrita para {nome}: {', '.join(divergencias)}"
            )
    return erros


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lista", type=Path, default=LISTA)
    parser.add_argument(
        "--referencia", type=Path, help="Compara somente com esta lista anterior."
    )
    parser.add_argument("--config", type=Path, default=Path("mypy.ini"))
    args = parser.parse_args()
    os.chdir(RAIZ)
    try:
        atuais = modulos(args.lista.read_text(encoding="utf-8"))
        anteriores = (
            modulos(args.referencia.read_text(encoding="utf-8"))
            if args.referencia
            else lista_da_main()
        )
        if anteriores is None:
            print(f"Bootstrap: origin/main ainda não tem {LISTA}; sem lista anterior.")
            anteriores = set()
        erros = [
            f"Módulo removido da lista estrita: {nome}"
            for nome in sorted(anteriores - atuais)
        ]
        # Uma remoção já tem diagnóstico; não a apresente como módulo novo.
        erros.extend(verificar_config(args.config, atuais | anteriores))
    except (ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    for erro in erros:
        print(erro, file=sys.stderr)
    if erros:
        return 1
    print(f"Lista estrita preservada: {len(atuais)} módulos.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
