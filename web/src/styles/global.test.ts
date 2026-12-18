import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

it("mantém os tokens nos dois temas e restringe cores literais à paleta", () => {
  const css = readFileSync("src/styles/global.css", "utf8");
  const regras = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const blocoClaro = /^:root\s*\{([^}]*)\}/m;
  const blocoPreto = /^:root\[data-theme="preto"\]\s*\{([^}]*)\}/m;
  const declaracoes = /(--ds-[\w-]+)\s*:[^;]+;/g;
  const tokens = (bloco: RegExp) =>
    [...(regras.match(bloco)?.[1] ?? "").matchAll(declaracoes)]
      .map(([, nome]) => nome)
      .sort();

  expect.soft(tokens(blocoClaro)).toContain("--ds-bg-canvas");
  expect.soft(tokens(blocoPreto)).toEqual(tokens(blocoClaro));

  const semPaleta = regras
    .replace(blocoClaro, (_, bloco: string) => bloco.replace(declaracoes, ""))
    .replace(blocoPreto, (_, bloco: string) => bloco.replace(declaracoes, ""));
  expect
    .soft(semPaleta.match(/#[\da-f]{3,8}\b|\brgba?\s*\(/gi) ?? [])
    .toEqual([]);
  expect(css).not.toMatch(
    /#(?:9b6afa|7c4df5|673ac7|572daf|5930ac)\b|\bGeorgia\b/i,
  );
});

it("declara a paleta TailAdmin, o preto neutro e Outfit nos dois temas", () => {
  const css = readFileSync("src/styles/global.css", "utf8");
  const claro = css.match(/^:root\s*\{([^}]*)\}/m)?.[1] ?? "";
  const preto =
    css.match(/^:root\[data-theme="preto"\]\s*\{([^}]*)\}/m)?.[1] ?? "";
  expect
    .soft(claro)
    .toMatch(/--ds-bg-canvas:\s*oklch\(98\.5%\s+0?\.002\s+247\.839\);/);
  expect.soft(preto).toMatch(/--ds-bg-canvas:\s*#050505;/i);
  expect.soft(preto).toMatch(/--ds-bg-surface:\s*#0e0e0f;/i);
  expect.soft(preto).toMatch(/--ds-line-default:\s*#1f1f21;/i);
  expect.soft(preto).toMatch(/--ds-text-primary:\s*#fff;/i);
  for (const bloco of [claro, preto]) {
    expect.soft(bloco).toMatch(/--ds-accent:\s*#465fff;/i);
    expect.soft(bloco).toMatch(/--ds-font-sans:\s*Outfit,/);
    expect.soft(bloco).toMatch(/--ds-font-display:\s*var\(--ds-font-sans\);/);
  }
  expect(css).toMatch(/@import[^;]*family=Outfit/);
});

it("escala apenas a área principal acima de 1180px", () => {
  const css = readFileSync("src/styles/global.css", "utf8");
  expect.soft(css).toMatch(/^:root\s*\{[^}]*--u:\s*1px;/m);
  expect
    .soft(css)
    .toMatch(
      /@media\s*\(width\s*>\s*1180px\)\s*\{\s*\.shell-main\s*\{[^}]*--u:\s*1\.3px;/,
    );
  for (const token of ["--ds-text-xs", "--ds-space-4", "--ds-radius-sm"]) {
    expect(css).toMatch(new RegExp(`${token}:\\s*calc\\([^;]*var\\(--u\\)`));
  }
});

it("garante os pontos globais de acessibilidade: 768px, reduced-motion e foco", () => {
  const css = readFileSync("src/styles/global.css", "utf8").replace(
    /\/\*[\s\S]*?\*\//g,
    "",
  );
  expect(css).toMatch(/@media \(max-width: 768px\)/);
  expect(css).toMatch(/:focus-visible[^{]*\{[^}]*var\(--ds-glow-focus\)/);
  const foco = css.match(/^:focus-visible\s*\{([^}]*)\}/m)?.[1] ?? "";
  expect(foco).toMatch(
    /(?:^|;)\s*outline:\s*2px solid var\(--ds-accent-focus\)\s*;/,
  );
  expect(foco).toMatch(/(?:^|;)\s*outline-offset:\s*2px\s*;/);

  const reduzido =
    css.match(
      /@media \(prefers-reduced-motion: reduce\)\s*\{([\s\S]*?)\n\}/,
    )?.[1] ?? "";
  for (const token of [
    "--ds-dur-fast",
    "--ds-dur-ui",
    "--ds-dur-pulso",
    "--ds-dur-pulso-lento",
  ]) {
    expect(reduzido, token).toMatch(new RegExp(`${token}:\\s*0ms`));
  }
  expect(reduzido).toMatch(/animation-iteration-count:\s*1\s*!important/);
});

it("não deixa o token auxiliar do alias legado nem o bloco de aliases", () => {
  const css = readFileSync("src/styles/global.css", "utf8");
  expect(css).not.toMatch(/ALIASES-LEGADO|--ds-legacy-side-width/);
});

it("declara as durações de pulso nos dois temas", () => {
  const css = readFileSync("src/styles/global.css", "utf8");
  expect(css.match(/--ds-dur-pulso:\s*1200ms/g)).toHaveLength(2);
  expect(css.match(/--ds-dur-pulso-lento:\s*1400ms/g)).toHaveLength(2);
});
