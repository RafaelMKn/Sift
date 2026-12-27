import { type ReactNode, useCallback, useState } from "react";

/**
 * Região viva que existe antes da mensagem, para o leitor de tela anunciá-la;
 * a chave nova faz uma mensagem repetida ser anunciada de novo.
 */
export function useAviso() {
  const [atual, setAtual] = useState<{ texto: ReactNode; vez: number }>({
    texto: null,
    vez: 0,
  });
  const avisar = useCallback(
    (texto: ReactNode) => setAtual(({ vez }) => ({ texto, vez: vez + 1 })),
    [],
  );
  const aviso = (
    <p className="listas-aviso" aria-live="polite">
      {atual.texto && <span key={atual.vez}>{atual.texto}</span>}
    </p>
  );
  return { aviso, avisar };
}
