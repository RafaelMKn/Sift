import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, it } from "vitest";
import { CAMPOS_POR_MODELO } from "./leitores";
import {
  MOTIVOS_DE_ENTRADA,
  MOTIVOS_DE_SAIDA,
  MOTIVOS_DO_BLOQUEIO,
  MOTIVOS_DO_LEAD_BLOQUEADO,
  TIPOS_DE_BLOQUEIO,
} from "./tipos";

const openapi = JSON.parse(
  readFileSync(resolve("..", "docs", "api", "openapi.json"), "utf8"),
);
const modelos = openapi.components.schemas;

it.each(Object.entries(CAMPOS_POR_MODELO))(
  "a tela confere todos os campos de %s, e só eles",
  (modelo, campos) => {
    // Na #461, `LeadDaLista` passa a se chamar `LeadComEmpresa`.
    const doModelo = modelos[modelo] ?? modelos.LeadDaLista;
    const doContrato = Object.keys(doModelo.properties);
    // `empresa` chega com a #461; até lá o contrato não a tem.
    const lidos = campos.filter(
      (c) => c !== "empresa" || doContrato.includes(c),
    );
    expect(lidos.sort()).toEqual(doContrato.sort());
  },
);

it("os códigos oferecidos são os do contrato", () => {
  expect(
    [
      ...Object.keys(MOTIVOS_DE_ENTRADA),
      ...Object.keys(MOTIVOS_DE_SAIDA),
    ].sort(),
  ).toEqual([...modelos.MotivoDoHistorico.enum].sort());
  expect(Object.keys(MOTIVOS_DO_BLOQUEIO).sort()).toEqual(
    [...modelos.MotivoDoBloqueio.enum].sort(),
  );
  expect(Object.keys(MOTIVOS_DO_LEAD_BLOQUEADO).sort()).toEqual(
    [...modelos.MotivoDoLeadBloqueado.enum].sort(),
  );
  expect(Object.keys(TIPOS_DE_BLOQUEIO).sort()).toEqual(
    [...modelos.TipoDeBloqueio.enum].sort(),
  );
});
