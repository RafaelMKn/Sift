// Contrato do Biome do projeto: usa o biome.json real em uma raiz temporária,
// para provar as regras sem abrir o escopo do repositório às fixtures canário.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { copyFileSync, mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { after, test } from "node:test";
import { fileURLToPath } from "node:url";

const raiz = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const fixtures = join(raiz, "tests/engenharia/fixtures/ef_04");
const biome = join(raiz, "web/node_modules/.bin/biome");
const temporarios = [];

after(() => {
  for (const pasta of temporarios) rmSync(pasta, { recursive: true, force: true });
});

function arquivosVerificados(r) {
  return Number(/Checked (\d+) files?/.exec(r.stdout + r.stderr)?.[1]);
}

function rodarBiome(arquivos) {
  const pasta = mkdtempSync(join(tmpdir(), "sift-ef04-"));
  temporarios.push(pasta);
  copyFileSync(join(raiz, "biome.json"), join(pasta, "biome.json"));
  for (const [destino, fixture] of Object.entries(arquivos)) {
    mkdirSync(dirname(join(pasta, destino)), { recursive: true });
    copyFileSync(join(fixtures, fixture), join(pasta, destino));
  }
  return spawnSync(biome, ["ci", "--error-on-warnings", "--colors=off"], {
    cwd: pasta,
    encoding: "utf8",
  });
}

test("arquivo conforme passa no biome ci", () => {
  const r = rodarBiome({ "web/src/ok.ts": "biome_ok.ts" });
  assert.equal(r.status, 0, r.stdout + r.stderr);
  assert.ok(arquivosVerificados(r) >= 1, r.stdout + r.stderr);
});

test("biome ci reprova regra de lint com diagnóstico específico", () => {
  const r = rodarBiome({ "web/src/lint.ts": "biome_canario_lint.ts" });
  assert.equal(r.status, 1, r.stdout + r.stderr);
  assert.match(r.stdout + r.stderr, /lint\/suspicious\/noDebugger/);
});

test("biome ci reprova formatação fora do padrão", () => {
  const r = rodarBiome({ "web/src/formato.ts": "biome_canario_formato.ts" });
  assert.equal(r.status, 1, r.stdout + r.stderr);
  assert.match(r.stdout + r.stderr, /formato\.ts format\s/);
});

test("fora do escopo web o biome não varre fixtures canário", () => {
  const base = rodarBiome({ "web/src/ok.ts": "biome_ok.ts" });
  const r = rodarBiome({
    "web/src/ok.ts": "biome_ok.ts",
    "tests/engenharia/fixtures/ef_04/canario.ts": "biome_canario_lint.ts",
  });
  assert.equal(r.status, 0, r.stdout + r.stderr);
  assert.equal(arquivosVerificados(r), arquivosVerificados(base));
  assert.doesNotMatch(r.stdout + r.stderr, /canario\.ts/);
});
