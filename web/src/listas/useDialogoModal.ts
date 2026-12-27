import { type RefObject, useEffect, useRef } from "react";

export type Destino = RefObject<HTMLElement | null>;

/**
 * Abre o `<dialog>` como modal, foca o botão `inicial` e, ao fechar, devolve o
 * foco a quem abriu. O foco vai ao `destino` se quem abriu sumiu numa releitura
 * ou se a ação foi marcada como `concluiu`.
 */
export function useDialogoModal(destino: Destino) {
  const dialogo = useRef<HTMLDialogElement>(null);
  const inicial = useRef<HTMLButtonElement>(null);
  const concluiu = useRef(false);
  const alvo = useRef(destino);
  alvo.current = destino;

  useEffect(() => {
    const d = dialogo.current;
    const abriu = document.activeElement as HTMLElement | null;
    if (d && !d.open) {
      if (typeof d.showModal === "function") d.showModal();
      else d.setAttribute("open", "");
    }
    inicial.current?.focus();
    return () => {
      if (d?.open && typeof d.close === "function") d.close();
      const volta =
        !concluiu.current && abriu?.isConnected ? abriu : alvo.current.current;
      volta?.focus({ preventScroll: true });
    };
  }, []);

  return { dialogo, inicial, concluiu };
}
