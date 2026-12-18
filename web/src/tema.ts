import { useSyncExternalStore } from "react";

export type Tema = "claro" | "preto";

export const CHAVE_TEMA = "sift-tema";
export const EVENTO_TEMA = "sift:tema";

// Mantenha idêntico ao script síncrono no <head> do index.html.
export const bootstrapTema = `try {
  document.documentElement.dataset.theme = localStorage.getItem(${JSON.stringify(CHAVE_TEMA)}) === "claro" ? "claro" : "preto";
} catch {
  document.documentElement.dataset.theme = "preto";
}`;

function normalizarTema(valor: string | null | undefined): Tema {
  return valor === "claro" ? "claro" : "preto";
}

export function lerTema(): Tema {
  return normalizarTema(document.documentElement.dataset.theme);
}

export function definirTema(tema: Tema): void {
  document.documentElement.dataset.theme = tema;
  try {
    localStorage.setItem(CHAVE_TEMA, tema);
  } catch {
    // A preferência ainda vale para este documento se o armazenamento estiver bloqueado.
  }
  window.dispatchEvent(new Event(EVENTO_TEMA));
}

export function alternarTema(): Tema {
  const novoTema = lerTema() === "preto" ? "claro" : "preto";
  definirTema(novoTema);
  return novoTema;
}

export function assinarTema(cb: () => void): () => void {
  function aoArmazenar(evento: StorageEvent) {
    if (evento.key !== CHAVE_TEMA && evento.key !== null) return;
    document.documentElement.dataset.theme = normalizarTema(evento.newValue);
    cb();
  }

  window.addEventListener(EVENTO_TEMA, cb);
  window.addEventListener("storage", aoArmazenar);
  return () => {
    window.removeEventListener(EVENTO_TEMA, cb);
    window.removeEventListener("storage", aoArmazenar);
  };
}

function alternar(): void {
  alternarTema();
}

export function useTema(): { tema: Tema; alternar: () => void } {
  const tema = useSyncExternalStore(assinarTema, lerTema);
  return { tema, alternar };
}
