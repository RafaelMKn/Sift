import { readFileSync } from "node:fs";
import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  assinarTema,
  bootstrapTema,
  definirTema,
  lerTema,
  useTema,
} from "./tema";

afterEach(() => {
  delete document.documentElement.dataset.theme;
  localStorage.clear();
});

describe("bootstrap do tema", () => {
  it.each([
    [null, "preto"],
    ["inválido", "preto"],
    ["preto", "preto"],
    ["claro", "claro"],
  ])(
    "aplica a preferência %s antes de carregar o React",
    (preferencia, esperado) => {
      const html = readFileSync("index.html", "utf8");
      const pagina = new DOMParser().parseFromString(html, "text/html");
      expect.soft(pagina.documentElement.dataset.theme).toBe("preto");

      const script = pagina.head.querySelector(
        "script:not([src]):not([type]):not([async]):not([defer])",
      );
      if (!script?.textContent)
        throw new Error("Bootstrap inline síncrono não encontrado no head");
      expect(script.textContent.trim()).toBe(bootstrapTema);
      if (preferencia !== null) localStorage.setItem("sift-tema", preferencia);

      new Function("document", "localStorage", script.textContent)(
        pagina,
        localStorage,
      );
      expect(pagina.documentElement.dataset.theme).toBe(esperado);

      delete pagina.documentElement.dataset.theme;
      new Function("document", "localStorage", bootstrapTema)(
        pagina,
        localStorage,
      );
      expect(pagina.documentElement.dataset.theme).toBe(esperado);
    },
  );
});

describe("tema", () => {
  it.each([undefined, "inválido"])(
    "usa o tema preto quando o documento informa %s",
    (valor) => {
      if (valor === undefined) delete document.documentElement.dataset.theme;
      else document.documentElement.dataset.theme = valor;
      expect(lerTema()).toBe("preto");
    },
  );

  it("rerenderiza quem usa o tema ao alternar de claro para preto e de volta", () => {
    document.documentElement.dataset.theme = "claro";
    const { result } = renderHook(useTema);
    expect(result.current.tema).toBe("claro");

    act(() => result.current.alternar());
    expect(result.current.tema).toBe("preto");

    act(() => result.current.alternar());
    expect(result.current.tema).toBe("claro");
  });

  it("atualiza o tema desta aba quando a preferência muda em outra", () => {
    const onChange = vi.fn(lerTema);
    const cancelar = assinarTema(onChange);
    function emitir(key: string | null, newValue: string | null) {
      window.dispatchEvent(
        new StorageEvent("storage", {
          key,
          newValue,
          storageArea: localStorage,
        }),
      );
    }
    try {
      emitir("outra-preferencia", "preto");
      expect(onChange).not.toHaveBeenCalled();

      emitir("sift-tema", "preto");
      expect(onChange).toHaveReturnedWith("preto");
      expect(document.documentElement.dataset.theme).toBe("preto");
      expect(localStorage.getItem("sift-tema")).toBeNull();

      emitir(null, null);
      expect(onChange).toHaveLastReturnedWith("preto");

      cancelar();
      emitir("sift-tema", "preto");
      definirTema("claro");
      expect(onChange).toHaveBeenCalledTimes(2);
    } finally {
      cancelar();
    }
  });

  it("troca o tema mesmo quando o armazenamento recusa a gravação", () => {
    const gravar = vi
      .spyOn(Storage.prototype, "setItem")
      .mockImplementation(() => {
        throw new DOMException("Armazenamento indisponível", "SecurityError");
      });
    const onChange = vi.fn();
    const cancelar = assinarTema(onChange);
    try {
      definirTema("preto");
      expect(lerTema()).toBe("preto");
      expect(onChange).toHaveBeenCalledOnce();
    } finally {
      cancelar();
      gravar.mockRestore();
    }
  });

  it("aplica e persiste o tema preto antes de notificar os assinantes", () => {
    const onChange = vi.fn(() => [
      lerTema(),
      localStorage.getItem("sift-tema"),
    ]);
    const cancelar = assinarTema(onChange);
    try {
      definirTema("preto");

      expect(document.documentElement.dataset.theme).toBe("preto");
      expect(onChange).toHaveBeenCalledTimes(1);
      expect(onChange).toHaveReturnedWith(["preto", "preto"]);
    } finally {
      cancelar();
    }
  });
});
