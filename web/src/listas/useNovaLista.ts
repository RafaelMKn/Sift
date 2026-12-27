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

const jaExiste = (erro: unknown) =>
  erro instanceof ErroDeListas && erro.codigo === "lista_ja_existe";

/** A tentativa anterior gravou com outro nome ou outra oferta. */
async function jaGravada(erro: unknown, id: string): Promise<Lista | null> {
  if (!jaExiste(erro)) return null;
  return api.lista(id).catch(() => null);
}

/** Sem a releitura, a pessoa ainda precisa saber o que fazer. */
function textoDaRecusa(
  erro: Error,
  lista: Lista | null,
  descrever: (erro: Error) => string,
): string {
  if (lista)
    return "A tentativa anterior já tinha criado uma lista, e nada novo foi criado. Para criar outra, envie de novo.";
  if (jaExiste(erro))
    return "A tentativa anterior já tinha criado esta lista, mas não foi possível lê-la agora. Confira em Listas; se ela não aparecer, envie de novo em instantes.";
  return descrever(erro);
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
      const texto = textoDaRecusa(e as Error, lista, descrever);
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
