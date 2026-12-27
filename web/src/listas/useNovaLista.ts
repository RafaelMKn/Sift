import { useRef, useState } from "react";
import { api, novoId } from "./fonte";
import type { Lista } from "./tipos";

/**
 * Cria uma lista sem duplicar: um envio por vez, e a mesma tentativa (nome e
 * oferta) reusa o `list_id`, mesmo depois de a rede cair.
 */
export function useNovaLista(aoCriar: (lista: Lista) => void) {
  const tentativa = useRef<{ chave: string; id: string } | null>(null);
  const emCurso = useRef(false);
  const [criando, setCriando] = useState(false);
  const [erro, setErro] = useState<{ texto: string; vez: number } | null>(null);

  async function criar(nome: string, oferta_id: string) {
    if (emCurso.current) return;
    emCurso.current = true;
    setCriando(true);
    setErro(null);
    const chave = JSON.stringify([nome, oferta_id]);
    if (tentativa.current?.chave !== chave)
      tentativa.current = { chave, id: novoId() };
    try {
      const lista = await api.criar({
        list_id: tentativa.current.id,
        nome,
        oferta_id,
      });
      tentativa.current = null;
      aoCriar(lista);
    } catch (e) {
      setErro((antes) => ({
        texto: (e as Error).message,
        vez: (antes?.vez ?? 0) + 1,
      }));
    } finally {
      emCurso.current = false;
      setCriando(false);
    }
  }

  return { criar, criando, erro };
}
