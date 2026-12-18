import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";
import { varrerCss } from "./contrato-css";

function arquivosDoFront(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const caminho = join(dir, e.name);
    if (e.isDirectory()) return arquivosDoFront(caminho);
    return /\.(css|tsx)$/.test(e.name) ? [caminho] : [];
  });
}

describe("contrato CSS do Sift", () => {
  it("nenhum CSS/TSX de web/src viola o contrato (arquivo:linha na falha)", () => {
    const violacoes = arquivosDoFront("src").flatMap((arq) =>
      varrerCss(relative(".", arq), readFileSync(arq, "utf8")),
    );
    expect(
      violacoes.map((v) => `${v.arquivo}:${v.linha} [${v.regra}] ${v.trecho}`),
    ).toEqual([]);
  });

  describe("sensibilidade da varredura", () => {
    it("acusa cores nomeadas em imagens, sombras e propriedades customizadas", () => {
      const css = `.a {
        background-image: linear-gradient(red, blue);
        text-shadow: 0 0 1px red;
        --cor: red;
        color: var(--cor);
      }`;
      expect(
        varrerCss("x.css", css).map(({ linha, regra, trecho }) => [
          linha,
          regra,
          trecho,
        ]),
      ).toEqual([
        [2, "cor-literal", "red"],
        [2, "cor-literal", "blue"],
        [3, "cor-literal", "red"],
        [4, "cor-literal", "red"],
      ]);
    });

    it("aplica a trava de cor às declarações de sombra, filtro, máscara e borda de imagem", () => {
      const css = `.a {
        box-shadow: 0 0 1px red;
        filter: drop-shadow(0 0 1px oklch(60% .2 30));
        mask: linear-gradient(black, transparent);
        mask-image: linear-gradient(transparent, blue);
        border-image: linear-gradient(green, transparent) 1;
        text-decoration: underline solid purple;
      }`;
      expect(
        varrerCss("x.css", css).map(({ linha, regra, trecho }) => [
          linha,
          regra,
          trecho,
        ]),
      ).toEqual([
        [2, "cor-literal", "red"],
        [3, "cor-literal", "oklch("],
        [4, "cor-literal", "black"],
        [5, "cor-literal", "blue"],
        [6, "cor-literal", "green"],
        [7, "cor-literal", "purple"],
      ]);
    });

    it("acusa cores nomeadas apenas nos valores CSS que aceitam cor", () => {
      const css = `.red, [data-cor="red"] {
        /* border-color: red; */
        content: "color: red";
        color: red;
        background: url(/red) linear-gradient(RebeccaPurple, transparent);
        border-top: 1px solid var(--ds-accent, blue);
        outline-color: currentColor;
        fill: inherit; stroke: initial; accent-color: unset;
      }`;
      expect(
        varrerCss("x.css", css).map(({ linha, regra, trecho }) => [
          linha,
          regra,
          trecho,
        ]),
      ).toEqual([
        [4, "cor-literal", "red"],
        [5, "cor-literal", "RebeccaPurple"],
        [6, "cor-literal", "blue"],
      ]);
      expect(varrerCss("x.tsx", '<p className="red">color: red</p>')).toEqual(
        [],
      );
    });

    it("distingue estilo inline e atributos de cor de comentários e texto TSX", () => {
      const tsx = `// <svg fill="red" />
        <svg className="red" fill="blue" style={{ outlineColor: "oklch(60% .2 30)" }}>
          <text>color: red — oklch(60% .2 30)</text>
        </svg>`;
      expect(
        varrerCss("x.tsx", tsx).map(({ linha, regra, trecho }) => [
          linha,
          regra,
          trecho,
        ]),
      ).toEqual([
        [2, "cor-literal", "blue"],
        [2, "cor-literal", "oklch("],
      ]);
    });

    it.each([
      "oklch(60% .2 30)",
      "oklab(.6 .1 .1)",
      "lab(50% 20 30)",
      "lch(50% 30 20)",
      "hwb(120 20% 10%)",
      "color(display-p3 1 0 0)",
    ])("acusa a função de cor %s em valor, não em texto", (valor) => {
      const funcao = `${valor.split("(")[0]}(`;
      expect(
        varrerCss("x.css", `.a { box-shadow: 0 0 2px ${valor}; }`),
      ).toEqual([
        { arquivo: "x.css", linha: 1, regra: "cor-literal", trecho: funcao },
      ]);
      expect(
        varrerCss("x.css", `[data-cor="${valor}"] { content: "${valor}"; }`),
      ).toEqual([]);
    });

    it.each(["none", "0 !important"])(
      "acusa outline: %s sem substituto na regra",
      (valor) => {
        const seletor = ".a:focus-visible";
        expect(
          varrerCss(
            "x.css",
            `${seletor} {\n  outline: ${valor};\n  box-shadow: var(--ds-paper-shadow);\n}`,
          ),
        ).toEqual([
          {
            arquivo: "x.css",
            linha: 2,
            regra: "foco-sem-substituto",
            trecho: `outline: ${valor}`,
          },
        ]);
        expect(
          varrerCss(
            "x.css",
            `${seletor} { outline: ${valor}; box-shadow: var(--ds-glow-focus); }`,
          ),
        ).toEqual([]);
      },
    );

    it("acusa hex literal numa cópia em memória do texto, com a linha certa", () => {
      const original = ".a {\n  color: var(--ds-text-primary);\n}\n";
      expect(varrerCss("x.css", original)).toEqual([]);
      const alterado = original.replace("var(--ds-text-primary)", "#fff");
      expect(varrerCss("x.css", alterado)).toEqual([
        { arquivo: "x.css", linha: 2, regra: "cor-literal", trecho: "#fff" },
      ]);
    });

    it.each([
      ["variavel-antiga", ".a { color: var(--ink); }", "--ink"],
      ["variavel-antiga", ".a { --side-w: 1px; }", "--side-w"],
      ["cor-herdada", ":root {\n  --ds-accent: #9B6AFA;\n}", "#9B6AFA"],
      ["marca", 'export const t = "Loja Appmax";', "Appmax"],
      ["marca", "<h1>Raio-X 360</h1>", "Raio-X 360"],
      [
        "breakpoint-antigo",
        "@media (max-width: 1100px) { .a { top: 0; } }",
        "max-width: 1100px",
      ],
      [
        "breakpoint-antigo",
        "@media (max-width:860px) { .a { top: 0; } }",
        "max-width:860px",
      ],
      [
        "duracao-literal",
        ".a { animation: pulso 1.4s ease infinite; }",
        "1.4s",
      ],
      ["duracao-literal", ".a { transition: opacity 200ms; }", "200ms"],
    ])("acusa %s", (regra, texto, trecho) => {
      expect(varrerCss("x.css", texto)).toEqual([
        { arquivo: "x.css", linha: expect.any(Number), regra, trecho },
      ]);
    });

    it.each([
      "@media (max-width: 768px) { .a { top: 0; } }",
      "@media (max-width: 960px) { .a { top: 0; } }",
      "@media (min-width: 1100px) { .a { top: 0; } }",
      ".a { transition: opacity var(--ds-dur-fast) var(--ds-ease-out); }",
      ".a { animation: pulso var(--ds-dur-pulso) ease infinite; }",
      ".a { transition: none; animation-delay: 0s; }",
      ".a { color: var(--ds-accent); } /* nada de #fff aqui */",
      ".red { } .blue { /* --cor: red; */ }",
      ".a { transition: opacity var(--ds-dur-ui) ease; --ds-x: var(--ds-accent); }",
      ".a { background: none; border: solid currentColor; caret: auto; --cor: transparent; }",
    ])("aceita %s", (texto) => {
      expect(varrerCss("x.css", texto)).toEqual([]);
    });

    it("permite cor literal só dentro dos dois blocos de tokens do global.css", () => {
      const global =
        ':root {\n  --ds-accent: #673ac7;\n}\n:root[data-theme="preto"] {\n  --ds-accent: rgb(1, 2, 3);\n}\n.x { color: #000; }\n';
      expect(
        varrerCss("src/styles/global.css", global).map((v) => v.linha),
      ).toEqual([7]);
      expect(
        varrerCss(
          "src/pages/Fila.css",
          ":root {\n  --ds-accent: #673ac7;\n}\n",
        ).map((v) => v.linha),
      ).toEqual([2]);
    });

    it.each(["#673ac7", "#572daf", "#5930AC"])(
      "identifica o roxo antigo %s fora dos tokens",
      (hex) => {
        const arquivo = "src/pages/Fila.css";
        expect(varrerCss(arquivo, `.fila {\n  color: ${hex};\n}`)).toEqual([
          { arquivo, linha: 2, regra: "cor-herdada", trecho: hex },
        ]);
      },
    );

    it("identifica Georgia fora dos tokens", () => {
      const arquivo = "src/pages/Fila.css";
      expect(
        varrerCss(arquivo, '.fila {\n  font-family: "Georgia", serif;\n}'),
      ).toEqual([
        { arquivo, linha: 2, regra: "fonte-herdada", trecho: "Georgia" },
      ]);
    });

    it("isenta Georgia nos blocos de tokens e ignora comentários", () => {
      const css = `:root { --ds-font-display: Georgia; }
:root[data-theme="preto"] { --ds-font-display: "Georgia"; }
/* Georgia não é usada aqui */
.fila { font-family: var(--ds-font-display); }`;
      expect(varrerCss("src/styles/global.css", css)).toEqual([]);
    });

    it("isenta cores nomeadas e funções modernas apenas nos blocos de tokens", () => {
      const css = `:root { --ds-a: red; }
:root[data-theme="preto"] { --ds-a: oklch(60% .2 30); }
@media (prefers-reduced-motion: reduce) {
  :root { --ds-a: blue; }
}
.a { --ds-a: hwb(120 20% 10%); }`;
      expect(
        varrerCss("src/styles/global.css", css).map(
          ({ linha, regra, trecho }) => [linha, regra, trecho],
        ),
      ).toEqual([
        [4, "cor-literal", "blue"],
        [6, "cor-literal", "hwb("],
      ]);
    });
  });
});
