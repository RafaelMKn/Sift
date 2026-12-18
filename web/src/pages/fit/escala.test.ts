import { describe, expect, it } from "vitest";
import type { FitProduto } from "../../api";
import { CORES_FIT, estiloCelula } from "./escala";

const celula = (
  estado: FitProduto["estado"],
  nota: FitProduto["nota"],
): FitProduto => ({ produto: "Automação", estado, nota });

describe("escala de cor do fit", () => {
  it("usa só tokens --ds-* (sem cor literal, sem roxo)", () => {
    const valores = Object.values(CORES_FIT).flatMap((estilo) =>
      Object.values(estilo).map(String),
    );
    const cores = valores.filter((v) => /^(var\(|color-mix\()/.test(v));
    expect(cores.length).toBeGreaterThanOrEqual(7 * 3);
    for (const v of cores) {
      expect(v).not.toMatch(/#[\da-f]{3,8}\b|rgba?\(|hsla?\(|oklch\(/i);
      expect(
        [...v.matchAll(/var\((--[\w-]+)/g)].every(([, nome]) =>
          nome.startsWith("--ds-"),
        ),
      ).toBe(true);
      expect(v).not.toMatch(/accent/);
    }
  });

  it("mapeia o estado da célula para o token de status esperado", () => {
    expect(estiloCelula(celula("pontuado", 10)).color).toBe(
      "var(--ds-success)",
    );
    expect(estiloCelula(celula("pontuado", 7)).color).toBe("var(--ds-success)");
    expect(estiloCelula(celula("pontuado", 3)).color).toBe("var(--ds-info)");
    expect(estiloCelula(celula("pontuado", 1)).color).toBe("var(--ds-warning)");
    expect(estiloCelula(celula("pontuado", 0)).color).toBe("var(--ds-danger)");
    expect(estiloCelula(celula("proibido", null)).color).toBe(
      "var(--ds-danger)",
    );
    expect(estiloCelula(celula("revisao", null)).borderStyle).toBe("dashed");
    expect(estiloCelula(celula("sem_dados", null)).color).toBe(
      "var(--ds-text-muted)",
    );
    expect(estiloCelula(null).color).toBe("var(--ds-text-muted)");
  });

  it("distingue 10 de 7 pela intensidade do fundo", () => {
    expect(estiloCelula(celula("pontuado", 10)).backgroundColor).not.toBe(
      estiloCelula(celula("pontuado", 7)).backgroundColor,
    );
  });
});
