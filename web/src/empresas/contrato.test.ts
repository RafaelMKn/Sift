import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, it } from "vitest";
import { CAMPOS_DO_DOSSIE } from "./dossie";
import { CAMPOS_POR_MODELO } from "./leitores";
import { ESTADOS, NOMES_DOS_FILTROS } from "./tipos";

const openapi = JSON.parse(
  readFileSync(resolve("..", "docs", "api", "openapi.json"), "utf8"),
);
const modelos = openapi.components.schemas;

it.each(Object.entries({ ...CAMPOS_POR_MODELO, ...CAMPOS_DO_DOSSIE }))(
  "a tela confere todos os campos de %s, e só eles",
  (modelo, campos) => {
    expect([...campos].sort()).toEqual(
      Object.keys(modelos[modelo].properties).sort(),
    );
  },
);

it("os estados e os filtros são os do contrato", () => {
  expect([...ESTADOS].sort()).toEqual([...modelos.Estado.enum].sort());
  const parametros = openapi.paths["/api/empresas"].get.parameters.map(
    (p: { name: string }) => p.name,
  );
  expect([...NOMES_DOS_FILTROS, "tamanho", "apos"].sort()).toEqual(
    parametros.sort(),
  );
});
