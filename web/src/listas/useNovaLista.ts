import { useRef, useState } from "react";
import { api, ErroDeListas, novoId } from "./fonte";
import type { Lista } from "./tipos";

export interface ErroDaCriacao {
  texto: string;
  vez: number;
  /** A lista que uma tentativa anterior já tinha gravado. */
  lista?: Lista;
}

interface Pedido {
  list_id: string;
  nome: string;
  oferta_id: string;
}

/** A tentativa anterior gravou com outro nome ou outra oferta. */
async function jaGravada(erro: unknown, id: string): Promise<Lista | null> {
  if (!(erro instanceof ErroDeListas) || erro.codigo !== "lista_ja_existe")
    return null;
  return api.lista(id).catch(() => null);
}

/**
 * Cria uma lista sem duplicar: um envio por vez, e o `list_id` só muda depois de
 * o servidor confirmar o que foi gravado, mesmo que o nome mude entre um envio e
 * outro. Se a rede caiu depois da gravação, o servidor recusa o nome novo e a
 * tela mostra a lista que já existe.
 */
export function useNovaLista<L extends Lista = Lista>(
  aoCriar: (lista: L) => void,
  aoAchar: () => void,
  gravar: (pedido: Pedido) => Promise<L> = api.criar as (
    pedido: Pedido,
  ) => Promise<L>,
  descrever: (erro: Error) => string = (e) => e.message,
) {
  const tentativa = useRef<string | null>(null);
  const emCurso = useRef(false);
  const [criando, setCriando] = useState(false);
  const [erro, setErro] = useState<ErroDaCriacao | null>(null);

  async function criar(nome: string, oferta_id: string) {
    if (emCurso.current) return;
    emCurso.current = true;
    setCriando(true);
    setErro(null);
    tentativa.current ??= novoId();
    const list_id = tentativa.current;
    try {
      const lista = await gravar({ list_id, nome, oferta_id });
      tentativa.current = null;
      aoCriar(lista);
    } catch (e) {
      const lista = await jaGravada(e, list_id);
      if (lista) {
        tentativa.current = null;
        aoAchar();
      }
      const texto = lista
        ? "A tentativa anterior já tinha criado uma lista, e nada novo foi criado. Para criar outra, envie de novo."
        : descrever(e as Error);
      setErro((antes) => ({
        texto,
        vez: (antes?.vez ?? 0) + 1,
        lista: lista ?? undefined,
      }));
    } finally {
      emCurso.current = false;
      setCriando(false);
    }
  }

  return { criar, criando, erro };
}
