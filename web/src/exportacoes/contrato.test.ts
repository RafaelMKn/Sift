// As telas de exportação contra o contrato publicado da API.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, it } from "vitest";
import { RECUSAS } from "./fonte";
import { CAMPOS_POR_MODELO } from "./leitores";
import { FINALIDADES, MOTIVOS_DE_EXCLUSAO, MOTIVOS_DE_OMISSAO } from "./tipos";

const openapi = JSON.parse(
  readFileSync(resolve("..", "docs", "api", "openapi.json"), "utf8"),
);
const modelos = openapi.components.schemas;

it.each(Object.entries(CAMPOS_POR_MODELO))(
  "a tela confere todos os campos de %s, e só eles",
  (modelo, campos) => {
    expect([...campos].sort()).toEqual(
      Object.keys(modelos[modelo].properties).sort(),
    );
  },
);

it.each([
  ["Finalidade", FINALIDADES],
  ["MotivoDeExclusao", MOTIVOS_DE_EXCLUSAO],
  ["MotivoDoCampo", MOTIVOS_DE_OMISSAO],
])("os códigos de %s com rótulo são os do contrato", (modelo, rotulos) => {
  expect(Object.keys(rotulos).sort()).toEqual([...modelos[modelo].enum].sort());
});

it("toda recusa das rotas de exportação tem o que dizer na tela", () => {
  const documentados = Object.entries<Record<string, unknown>>(openapi.paths)
    .filter(([rota]) => rota.startsWith("/api/exportacoes"))
    .flatMap(([, metodos]) => Object.values(metodos))
    .flatMap((operacao) =>
      Object.entries(
        (operacao as { responses: Record<string, { description: string }> })
          .responses,
      ),
    )
    .filter(([status]) => Number(status) >= 400)
    .flatMap(([, r]) => r.description.match(/(?<=`)[a-z_]+(?=`)/g) ?? []);

  expect([...new Set(documentados)].sort()).toEqual(
    Object.keys(RECUSAS).sort(),
  );
});
