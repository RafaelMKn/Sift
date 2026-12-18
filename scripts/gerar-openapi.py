#!/usr/bin/env python3
"""Gera ou verifica os contratos versionados do Sift sem iniciar o servidor."""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

RAIZ = Path(__file__).resolve().parents[1]
SNAPSHOT = RAIZ / "docs/api/openapi.json"
SCHEMAS = RAIZ / "src/raio_x/schemas"
EXEMPLOS = RAIZ / "tests/engenharia/fixtures/ef_13/exemplos"
FIXTURES = RAIZ / "tests/fixtures"


def gerar_openapi() -> str:
    from raio_x.web.app import criar_app

    with TemporaryDirectory() as pasta:
        base = Path(pasta)
        spec = criar_app(saida=base / "saida", dist=base / "dist").openapi()
    return json.dumps(spec, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def lidar_com_snapshot(snapshot: Path, checar: bool) -> int:
    conteudo = gerar_openapi().encode("utf-8")
    if not checar:
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        snapshot.write_bytes(conteudo)
        print(f"OpenAPI gerado: {snapshot}")
        return 0
    if snapshot.is_file() and snapshot.read_bytes() == conteudo:
        print(f"Snapshot OpenAPI atualizado: {snapshot}")
        return 0
    print(
        f"Snapshot OpenAPI ausente ou desatualizado: {snapshot}. "
        "Atualize com `.venv/bin/python scripts/gerar-openapi.py` "
        "e versione docs/api/openapi.json.",
        file=sys.stderr,
    )
    return 1


def ler_json(caminho: Path):
    return json.loads(caminho.read_text(encoding="utf-8"))


def carregar_validadores():
    from jsonschema.validators import validator_for
    from referencing import Registry

    validadores = {}
    for caminho in sorted(SCHEMAS.glob("*.json")):
        schema = ler_json(caminho)
        classe = validator_for(schema)
        classe.check_schema(schema)
        # Sem recuperação implícita de referências externas pela rede.
        validadores[caminho.stem] = classe(schema, registry=Registry())
    if not validadores:
        raise ValueError(f"Nenhum JSON Schema em {SCHEMAS}")
    return validadores


def validar_fixtures(raizes: list[Path]) -> int:
    from jsonschema.exceptions import SchemaError, ValidationError

    try:
        validadores = carregar_validadores()
        for raiz in raizes or [FIXTURES, EXEMPLOS]:
            if not raiz.is_dir():
                raise ValueError(f"Diretório de fixtures inexistente: {raiz}")
            for caminho in sorted(raiz.rglob("*.json")):
                relativo = caminho.relative_to(raiz)
                validador = validadores.get(relativo.parts[0])
                if validador is None:
                    raise ValueError(
                        f"{caminho}: use o subdiretório com o nome do schema"
                    )
                try:
                    validador.validate(ler_json(caminho))
                except ValidationError as erro:
                    raise ValueError(
                        f"{caminho}: {erro.json_path}: {erro.message}"
                    ) from erro
                print(f"Fixture válida: {caminho}")
    except (OSError, ValueError, SchemaError) as erro:
        print(f"Falha nos JSON Schemas: {erro}", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modo = parser.add_mutually_exclusive_group()
    modo.add_argument("--check", action="store_true", help="verifica sem gravar")
    modo.add_argument("--validar-fixtures", nargs="*", type=Path, metavar="DIRETÓRIO")
    parser.add_argument("--snapshot", type=Path, default=SNAPSHOT)
    args = parser.parse_args()
    if args.validar_fixtures is not None:
        return validar_fixtures(args.validar_fixtures)
    return lidar_com_snapshot(args.snapshot, args.check)


if __name__ == "__main__":
    raise SystemExit(main())
