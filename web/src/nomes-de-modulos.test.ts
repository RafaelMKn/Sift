import { readdirSync } from "node:fs";
import { describe, expect, it } from "vitest";

// No Mac e no Windows o disco costuma não diferenciar maiúscula de minúscula: `funil.ts`
// e `Funil.tsx` na mesma pasta disputam o import `./funil` e o `tsc` para (issue 577).
function paresQueSoDiferemNaMaiuscula(caminhos: string[]): string[][] {
  const grupos = new Map<string, string[]>();
  for (const caminho of caminhos) {
    const chave = caminho.replace(/\.tsx?$/, "").toLowerCase();
    grupos.set(chave, [...(grupos.get(chave) ?? []), caminho]);
  }
  return [...grupos.values()].filter((grupo) => grupo.length > 1);
}

describe("test_issue_577_nomes_de_modulos", () => {
  it("acusa dois módulos da mesma pasta que só diferem na maiúscula", () => {
    const par = ["empresas/Dossie.tsx", "empresas/dossie.ts"];
    expect(paresQueSoDiferemNaMaiuscula(par)).toEqual([par]);
  });

  it("aceita o teste ao lado do módulo e o mesmo nome em outra pasta", () => {
    const conformes = [
      "execucoes/funil.ts",
      "execucoes/funil.test.ts",
      "execucoes/FunilDaExecucao.tsx",
      "listas/Funil.tsx",
    ];
    expect(paresQueSoDiferemNaMaiuscula(conformes)).toEqual([]);
  });

  it("não encontra par nos módulos de web/src", () => {
    const modulos = readdirSync("src", {
      recursive: true,
      encoding: "utf8",
    }).filter((caminho) => /\.tsx?$/.test(caminho));
    expect(modulos.length).toBeGreaterThan(0);
    expect(paresQueSoDiferemNaMaiuscula(modulos)).toEqual([]);
  });
});
