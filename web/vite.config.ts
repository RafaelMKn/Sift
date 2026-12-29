import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Em desenvolvimento, /api vai para o back (raio-x web --porta 8000).
export default defineConfig({
  plugins: [react()],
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
