import { describe, expect, it } from "vitest";
import type { FitProduto } from "../../api";
import {
  CORES_FIT,
  descreverCelula,
  estiloCelula,
  textoCelula,
} from "./escala";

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
    // Nota 0 é nota: cor da faixa baixa. Quem é vermelho é o estado proibido.
    expect(estiloCelula(celula("pontuado", 0)).color).toBe("var(--ds-warning)");
    expect(estiloCelula(celula("proibido", 0)).color).toBe("var(--ds-danger)");
    expect(estiloCelula(celula("revisao", null)).borderStyle).toBe("dashed");
    expect(estiloCelula(celula("sem_dados", null)).color).toBe(
      "var(--ds-text-muted)",
    );
    expect(estiloCelula(null).color).toBe("var(--ds-text-muted)");
  });

  it.each([
    [0, "0–2"],
    [2, "0–2"],
    [3, "3–5"],
    [5, "3–5"],
    [6, "6–8"],
    [8, "6–8"],
    [9, "9–10"],
    [10, "9–10"],
  ] as const)("usa a cor da faixa na nota %i", (nota, faixa) => {
    expect(estiloCelula(celula("pontuado", nota))).toEqual(CORES_FIT[faixa]);
    expect(textoCelula(celula("pontuado", nota))).toBe(String(nota));
  });

  it("separa nota 0, proibido e sem nota pelo estado, também no texto", () => {
    expect(textoCelula(celula("pontuado", 0))).toBe("0");
    expect(textoCelula(celula("proibido", 0))).toBe("proib");
    expect(textoCelula(celula("sem_dados", null))).toBe("—");
    expect(descreverCelula(celula("pontuado", 0))).toBe("nota 0");
    expect(descreverCelula(celula("proibido", 0))).toBe("proibido");
    expect(estiloCelula(celula("proibido", 0))).toEqual(CORES_FIT.proib);
  });

  it("distingue 10 de 7 pela intensidade do fundo", () => {
    expect(estiloCelula(celula("pontuado", 10)).backgroundColor).not.toBe(
      estiloCelula(celula("pontuado", 7)).backgroundColor,
    );
  });
});
