import { useEffect, useRef } from "react";

/** A leitura que falhou, com o caminho para tentar de novo. */
export function Falhou({ erro, tentar }: { erro: string; tentar: () => void }) {
  return (
    <div role="alert" className="est-erro">
      <p>{erro}</p>
      <button className="btn ghost" type="button" onClick={tentar}>
        Tentar de novo
      </button>
    </div>
  );
}

/** A recusa de um pedido recebe o foco: o que o causou some da tela (L-127). */
export function AlertaComFoco({ texto }: { texto: string }) {
  const caixa = useRef<HTMLParagraphElement>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: um texto novo pede o foco de novo
  useEffect(() => caixa.current?.focus(), [texto]);
  return (
    <p ref={caixa} tabIndex={-1} role="alert" className="est-erro">
      {texto}
    </p>
  );
}
