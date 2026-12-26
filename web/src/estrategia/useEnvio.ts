import { useRef, useState } from "react";

/** Um pedido por vez: o segundo clique, antes da resposta, não envia nada. */
export function useEnvio() {
  const ocupado = useRef(false);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [campo, setCampo] = useState<string | undefined>();

  async function enviar(pedido: () => Promise<void>) {
    if (ocupado.current) return;
    ocupado.current = true;
    setEnviando(true);
    setErro(null);
    setCampo(undefined);
    try {
      await pedido();
    } catch (e) {
      setErro((e as Error).message);
      setCampo((e as { campo?: string }).campo);
    } finally {
      ocupado.current = false;
      setEnviando(false);
    }
  }
  return { enviar, enviando, erro, campo, setErro };
}
