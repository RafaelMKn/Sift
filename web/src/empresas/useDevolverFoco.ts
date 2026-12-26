import { type RefObject, useEffect, useRef } from "react";

/**
 * O botão que some depois de usado (última página, erro resolvido) levaria o foco
 * para o corpo da página. `marcar` na ação; quando a leitura que ela pediu termina e
 * o foco se perdeu, ele vai para o alvo, uma vez e sem rolar.
 */
export function useDevolverFoco(ocupado: boolean): {
  alvo: RefObject<HTMLElement | null>;
  marcar: () => void;
} {
  const alvo = useRef<HTMLElement>(null);
  const etapa = useRef<"nada" | "marcada" | "lendo">("nada");
  useEffect(() => {
    if (etapa.current === "nada") return;
    if (ocupado) {
      etapa.current = "lendo";
      return;
    }
    // Marcada e ainda sem leitura: o pedido sai só no próximo ciclo.
    if (etapa.current === "marcada") return;
    etapa.current = "nada";
    if (document.activeElement === document.body)
      alvo.current?.focus({ preventScroll: true });
  });
  return {
    alvo,
    marcar: () => {
      etapa.current = "marcada";
    },
  };
}
