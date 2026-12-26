import { useRef, useState } from "react";

/** Um pedido por vez: o segundo clique, antes da resposta, não envia nada. */
export function useEnvio() {
  const ocupado = useRef(false);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  async function enviar(pedido: () => Promise<void>) {
    if (ocupado.current) return;
    ocupado.current = true;
    setEnviando(true);
    setErro(null);
    try {
      await pedido();
    } catch (e) {
      setErro((e as Error).message);
    } finally {
      ocupado.current = false;
      setEnviando(false);
    }
  }
  return { enviar, enviando, erro, setErro };
}
