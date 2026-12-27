// O arquivo baixado sai da memória do navegador depois do clique (issue 332).
import { afterEach, expect, it, vi } from "vitest";
import { espiarDownloads } from "../test/exportacoes";
import { baixar } from "./baixar";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("libera o arquivo um segundo depois do clique, não na hora", () => {
  vi.useFakeTimers();
  const baixados = espiarDownloads();
  const liberar = vi.spyOn(URL, "revokeObjectURL");

  baixar({ nome: "exportacao-x1.csv", conteudo: "a;b" });

  expect(baixados).toHaveLength(1);
  expect(liberar).not.toHaveBeenCalled();
  vi.advanceTimersByTime(1000);
  expect(liberar).toHaveBeenCalledExactlyOnceWith("blob:sintetico");
});
