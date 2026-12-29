import { appendFileSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

// A Public Suffix List entra na interface como texto e não é pacote do npm: o aviso dela é acrescentado aqui.
const avisoDaListaDeSufixos = (): Plugin => ({
  name: "sift:aviso-da-lista-de-sufixos",
  apply: "build",
  writeBundle: {
    order: "post",
    handler({ dir = "dist" }) {
      const lista = readFileSync(
        new URL("./src/prospeccao/investigacao/sufixos.txt", import.meta.url),
        "utf8",
      );
      const cabecalho = lista
        .split(/\r?\n/)
        .filter((linha) => linha.startsWith("// "))
        .map((linha) => linha.slice(3));
      const versao = cabecalho
        .find((linha) => linha.startsWith("VERSION: "))
        ?.slice("VERSION: ".length);
      const aviso = cabecalho.filter(
        (linha) =>
          !linha.startsWith("VERSION: ") && !linha.startsWith("COMMIT: "),
      );
      const licenca = aviso.join(" ");
      if (
        !versao ||
        !licenca.includes("Mozilla Public License, v. 2.0") ||
        !licenca.includes("https://mozilla.org/MPL/2.0/")
      ) {
        this.error("sufixos.txt sem o cabeçalho de versão e licença");
      }
      appendFileSync(
        resolve(dir, "LICENCAS-DE-TERCEIROS.md"),
        `\n## Public Suffix List - ${versao} (MPL-2.0)\n\n${aviso.join("\n")}\n\n` +
          "Código-fonte: a cópia usada na interface (só as regras compostas, em ordem) está em " +
          "`web/src/prospeccao/investigacao/sufixos.txt`, no repositório https://github.com/RafaelMKn/Sift, " +
          "e vem de https://publicsuffix.org/list/.\n",
      );
    },
  },
});

// Em desenvolvimento, /api vai para o back (raio-x web --porta 8000).
export default defineConfig({
  plugins: [react(), avisoDaListaDeSufixos()],
  // O pacote do release leva os avisos de licença do que entra na interface.
  build: { license: { fileName: "LICENCAS-DE-TERCEIROS.md" } },
  test: {
    environment: "jsdom",
    globals: false,
    css: false,
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["./src/test/setup.ts"],
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx}"],
      exclude: ["src/**/*.test.{ts,tsx}", "src/test/**"],
      reportsDirectory: "../saida/qualidade/web",
      reporter: ["text-summary", "json-summary"],
    },
  },
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000" } },
});
